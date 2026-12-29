"""Animated sprite classes for GlitchyGames.

This module contains the animated sprite implementation that extends the
basic sprite functionality to support multi-frame animations with flexible
timing and playback control.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import operator
from collections import Counter
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import IO, TYPE_CHECKING, Any, Final, NamedTuple, Self, cast, override

import pygame

from glitchygames.animation import AnimationStateMachine
from glitchygames.checks import required
from glitchygames.collision.bounds import trims_transparent_hitbox
from glitchygames.color import (
    MAGENTA_TRANSPARENCY_KEY,
    MAX_COLOR_CHANNEL_VALUE,
    MAX_PER_PIXEL_ALPHA,
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.file_header import HEADER_TABLE, make_header
from glitchygames.hit_test_rects import note_rect_replaced
from glitchygames.output_files import write_text_whole
from glitchygames.removed_names import RemovedName

from . import sprite_toml
from .animated_interface import AnimatedSpriteInterface
from .constants import DEFAULT_FILE_FORMAT
from .file_format import detect_file_format
from .frame import FrameManager, SharedFrameSurfaces, SpriteFrame
from .frame_plan import FramePlan, frame_from_plan
from .frame_surface import build_frame_surface
from .glyphs import sprite_glyphs
from .pixel_utils import (
    PADDING_GLYPH,
    NormalizedPixelRows,
    extract_pixel_colors,
    frame_pixels_from_rows,
    is_transparency_key_form,
    lookup_pixel_char,
    normalize_pixel_for_color_map,
    normalize_pixel_rows,
    palette_key_problems,
    writes_as_transparency_key,
)
from .root_sprite import RootSprite
from .sprite_file_schema import validate_sprite_file
from .sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    SPRITE_FILE_KIND,
    write_sprite_toml,
)
from .state_copy import AnimatedSpriteStateCopy, AnimationStateCopy, FrameStateCopy
from .tags import TAGS_KEY, normalize_sprite_tags
from .tint import Tint, tinted

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from glitchygames.lighting.pipeline import LightingStages
    from glitchygames.lighting.scene import SpriteLighting
    from glitchygames.sprites.compiled_sprites import CompiledSprite, SpriteKey

# The pixel-block and tags-line writers live in sprite_toml; importable from here for importers
# (the string, key and scalar writers live in glitchygames.toml_text)
toml_pixel_block = sprite_toml.toml_pixel_block
toml_tags_line = sprite_toml.toml_tags_line


# The frame order lives in sprite_toml, shared with split_sprite_text; still importable from here
frame_tables_in_load_order = sprite_toml.frame_tables_in_load_order


class SliceResult[Result]:
    """Where sliced work leaves what it made: the work sets it as it ends, the caller reads it."""

    def __init__(self) -> None:
        """Make an empty holder."""
        self._made: Result | None = None

    def make(self, value: Result) -> None:
        """Keep what the work made."""
        self._made = value

    def was_made(self) -> bool:
        """Say whether the work has set its result.

        Returns:
            False for work that ended without one (a disk read that found no good file).

        """
        return self._made is not None

    def made(self) -> Result:
        """Return what the work made.

        Returns:
            What the work set (it sets it as its last step, so only a finished piece of work has).

        """
        return required(self._made, what='what the sliced work made (it has not finished)')


# What a piece of sliced work costs, as a count of pieces (a count, never a measured time, so the
# slicing is the same on every machine and in every replay): a frame built, or a frame's drawn
# surface made, is one piece; parsing a sprite file's text (``tomllib``, which cannot be cut) is
# the most one slice holds, as measured on the largest shipped sprite file (Zombies' kid: 8.4 ms
# to parse against 0.35 ms for the mean piece)
ONE_PIECE: Final = 1
PIECES_IN_A_PARSE: Final = 12


def run_slices_to_the_end(slices: Generator[int]) -> None:
    """Run a sliced piece of work (a generator yielding between its pieces) to the end.

    The loaders are written once, as slices (``AnimatedSprite.compile_file_in_slices`` runs them
    a few at a time); a load that must not wait for anyone runs them all here.

    Args:
        slices: The work: after each piece it yields what the piece cost (``ONE_PIECE``,
            ``PIECES_IN_A_PARSE``).

    """
    for _ in slices:
        pass


def _as_written_rgba(*, pixel: tuple[int, ...]) -> tuple[int, int, int, int]:
    """Give a pixel the one RGBA form for every way a frame may hold the same written pixel.

    A frame's pixels are RGB or RGBA (an editor may hold a loaded RGB pixel as RGBA); an RGB
    pixel is opaque. The key (``writes_as_transparency_key``) is written with the key's glyph;
    opaque magenta is a color of its own.

    Args:
        pixel: An RGB or RGBA pixel.

    Returns:
        The pixel as (red, green, blue, alpha).

    """
    if writes_as_transparency_key(pixel):
        return TRANSPARENCY_KEY_COLOR
    red, green, blue = pixel[:3]
    alpha = pixel[3] if len(pixel) == RGBA_COMPONENT_COUNT else MAX_COLOR_CHANNEL_VALUE
    return (red, green, blue, alpha)


def _as_written_pixels(*, pixels: Sequence[tuple[int, ...]]) -> list[tuple[int, int, int, int]]:
    """Give every pixel its written RGBA form, working each distinct color out once.

    A frame holds few colors in many pixels, so the form is found per distinct color (the cost
    follows the colors, not the pixels) and taken by pixel from there.

    Args:
        pixels: The frame's RGB or RGBA pixels.

    Returns:
        One written pixel per pixel, in order.

    """
    hashable_pixels = list(map(tuple, pixels))
    written = {pixel: _as_written_rgba(pixel=pixel) for pixel in set(hashable_pixels)}
    return list(map(written.__getitem__, hashable_pixels))


class FrameAnchor(Enum):
    """Which point of every animation frame's hitbox is kept in place when drawn.

    Frames are authored top-left aligned. When their hitboxes differ (a short running frame
    next to a tall idle frame), anchoring moves each frame so the chosen part of its hitbox
    lands on the same part of the reference hitbox: the sprite-level default hitbox, else the
    union of all frames' hitboxes. Edge anchors move only their own axis; CENTER and the
    corners move both. Alternatively, author the art already aligned and keep NONE.

    ============  ==========================  ==========================
    Anchor        Horizontal (x)              Vertical (y)
    ============  ==========================  ==========================
    NONE          as authored                 as authored
    TOP           as authored                 hitbox tops aligned
    BOTTOM        as authored                 hitbox bottoms aligned
    LEFT          hitbox left edges aligned   as authored
    RIGHT         hitbox right edges aligned  as authored
    CENTER        hitbox centres aligned      hitbox centres aligned
    TOP_LEFT      left edges                  tops
    TOP_RIGHT     right edges                 tops
    BOTTOM_LEFT   left edges                  bottoms
    BOTTOM_RIGHT  right edges                 bottoms
    ============  ==========================  ==========================

    Walkers use BOTTOM, spinners and floaters CENTER, hanging things TOP.

    Contract: the sprite's rect must be placed at its world position (through the camera)
    plus AnimatedSprite.draw_offset. The engine does this for world sprites
    (CoordinateSpace.WORLD, e.g. Papyrus's PapyrusPlayer: glitchygames.world.screen_position_for
    adds draw_offset); a game that places an anchored sprite's rect itself must add it.
    hitbox already includes the offset, and the debug overlay
    (glitchygames.debug.panels.screen_rect_for) takes it back out of rect, so a rect placed
    without it shows outlines and collisions that do not match the drawing.
    """

    NONE = 'none'  # Draw frames as authored (default)
    TOP_LEFT = 'top_left'
    TOP = 'top'
    TOP_RIGHT = 'top_right'
    LEFT = 'left'
    CENTER = 'center'
    RIGHT = 'right'
    BOTTOM_LEFT = 'bottom_left'
    BOTTOM = 'bottom'
    BOTTOM_RIGHT = 'bottom_right'


# (horizontal edge, vertical edge) each anchor aligns: 'start', 'center', 'end', or None to
# leave that axis as authored
_FRAME_ANCHOR_EDGES: dict[FrameAnchor, tuple[str | None, str | None]] = {
    FrameAnchor.TOP_LEFT: ('start', 'start'),
    FrameAnchor.TOP: (None, 'start'),
    FrameAnchor.TOP_RIGHT: ('end', 'start'),
    FrameAnchor.LEFT: ('start', None),
    FrameAnchor.CENTER: ('center', 'center'),
    FrameAnchor.RIGHT: ('end', None),
    FrameAnchor.BOTTOM_LEFT: ('start', 'end'),
    FrameAnchor.BOTTOM: (None, 'end'),
    FrameAnchor.BOTTOM_RIGHT: ('end', 'end'),
}


def _doubled_anchor_offset(
    *,
    reference_start: int,
    reference_size: int,
    frame_start: int,
    frame_size: int,
    edge: str | None,
) -> int:
    """Return twice the offset that puts a frame span's edge on the reference span's edge.

    Returns:
        int: The doubled offset (exact for half-pixel centres); 0 when edge is None.

    """
    if edge is None:
        return 0
    return _doubled_edge(reference_start, reference_size, edge) - _doubled_edge(
        frame_start, frame_size, edge
    )


def _doubled_edge(start: int, size: int, edge: str) -> int:
    """Return twice the coordinate of a span's start, centre or end (exact for half pixels).

    Returns:
        int: 2 * start, 2 * start + size, or 2 * (start + size).

    """
    match edge:
        case 'start':
            return 2 * start
        case 'center':
            return 2 * start + size
        case _:
            return 2 * (start + size)


LOG = logging.getLogger('game.sprites.animated')

# Error message templates
ERR_ANIMATION_NOT_FOUND = "Animation '{}' not found"
# The second part of a mirrored frame's cache key: (frame, MIRRORED_CACHE_KEY)
MIRRORED_CACHE_KEY: Final = 'mirrored'
ERR_ANIMATION_NAME_EXISTS = "Animation '{}' already exists"
ERR_ANIMATION_NOT_FOUND_AVAILABLE = "Animation '{}' not found. Available animations: {}"
ERR_NO_ANIMATION_SET = 'No animation is currently set'
ERR_FRAME_INDEX_OUT_OF_RANGE = "Frame index {} out of range for animation '{}'"
ERR_FRAME_INDEX_OUT_OF_RANGE_WITH_BOUNDS = "Frame index {} out of range for animation '{}' (0-{})"
ERR_UNSUPPORTED_FORMAT = 'Unsupported format: {}. Only TOML is currently supported.'
ERR_SPRITE_FILE_NOT_FOUND = 'Sprite file not found: {}'
ERR_TOML_LOAD_FAILED = 'Error loading TOML file {}: {}'
# How long a still picture's one frame shows, in seconds: its file has no frame_interval
STILL_PICTURE_DURATION: Final = 0.5
ERR_TOO_MANY_COLORS = 'Too many colors (max {})'
# The glyph a save gives the transparency key (TRANSPARENCY_KEY_COLOR, magenta at alpha 0) when
# the palette has no key glyph of its own; it is outside SPRITE_GLYPHS. Defined once, in
# sprite_toml (the writer's version 2 conversion needs it too)
TRANSPARENCY_KEY_GLYPH = sprite_toml.TRANSPARENCY_KEY_GLYPH

# What reading or setting the old hitbox_flip_x says (AnimatedSprite.hitbox_flip_x)
_HITBOX_FLIP_X_RENAMED = (
    'AnimatedSprite.hitbox_flip_x is now AnimatedSprite.mirrored: the engine draws the mirror '
    'itself (the image, the hitbox and the lighting follow it), so set mirrored instead of '
    'flipping image'
)
# What reading the old surface names says: their meaning changed (lit when bound) when lighting
# became one step before the repaint, so a caller must choose the unlit or the lit one
_DRAWN_FRAME_SURFACE_RENAMED = (
    'AnimatedSprite.drawn_frame_surface is now unlit_frame_surface (always unlit); the lit frame '
    'is lit_frame_surface'
)
_DRAWN_FRAME_WITH_LOOK_RENAMED = (
    'AnimatedSprite.drawn_frame_with_look is now unlit_frame_with_look (always unlit); the lit '
    'frame with the look is lit_frame_with_look'
)

# The fewest bytes per pixel a frame needs to be lit (lighting.pipeline lights 24- and 32-bit)
_LIT_FRAME_MINIMUM_BYTES_PER_PIXEL = 3


class _LitImageInputs(NamedTuple):
    """What a lit image was built from (AnimatedSprite.apply_lighting), to tell if it is current.

    ``frame_and_look`` is the animation, frame index, mirror, tint and alpha; ``change_key`` the
    binding's lighting change key for that frame (``SpriteLighting.change_key``).
    """

    lighting: SpriteLighting
    frame_and_look: tuple[object, ...]
    change_key: tuple[object, ...]


class AnimatedSprite(AnimatedSpriteInterface, RootSprite):  # ruff: ignore[too-many-public-methods]
    """A prototype Sprite Animation class with proper dirty sprite integration."""

    log = LOG

    # Override pygame's optional property typing — AnimatedSprite always has
    # a valid image and rect after __init__, so the getter return types narrow
    # out None.  Setters keep the parent's wider parameter types to satisfy LSP.

    @property
    @override
    def image(self) -> pygame.Surface:
        """The sprite image (always non-None for AnimatedSprite)."""
        return self._gg_image

    @image.setter
    def image(self, value: pygame.Surface | None) -> None:
        self._gg_image = cast('pygame.Surface', value)

    @property
    @override
    def rect(self) -> pygame.FRect | pygame.Rect:
        """The sprite rect (always non-None for AnimatedSprite)."""
        return self._gg_rect

    @rect.setter
    def rect(self, value: pygame.FRect | pygame.Rect | None) -> None:
        self._gg_rect = cast('pygame.FRect | pygame.Rect', value)
        note_rect_replaced()

    @property
    def default_hitbox(self) -> pygame.Rect | None:
        """The sprite-level default hitbox.

        This is the hitbox defined in [sprite.hitbox] in the TOML file.
        Individual frames may override this with per-frame hitboxes.
        """
        return self._default_hitbox

    @default_hitbox.setter
    def default_hitbox(self, value: pygame.Rect | None) -> None:
        """Set the sprite-level default hitbox."""
        self._default_hitbox = value

    @property
    def scale(self) -> int:
        """The integer factor the sprite is drawn at (1 draws each TOML pixel as one pixel).

        Frame surfaces (and so image and rect), hitboxes and draw_offset are all scaled by it,
        so a game that draws a sprite larger sets this instead of scaling image itself, which
        the next frame change would undo (BUGS.md #144).
        """
        return self._scale

    @scale.setter
    def scale(self, value: int) -> None:
        """Set the draw scale and redraw the current frame at it.

        Raises:
            ValueError: If value is not a positive integer.

        """
        # type() rather than isinstance: a bool is an int, and True would mean a scale of 1
        if type(value) is not int or value < 1:
            message = f'AnimatedSprite.scale must be a positive integer, not {value!r}'
            raise ValueError(message)
        self._scale = value
        # Cached surfaces were drawn at the old scale
        self.clear_surface_cache()
        self._last_drawn_frame = None
        self._update_surface_and_mark_dirty()

    @property
    def hitbox(self) -> pygame.Rect:
        """The effective hitbox for the current frame.

        Hitboxes are in native (TOML) pixels and are multiplied by scale, offset
        and size, for sprites drawn scaled up (Papyrus draws at 2x). When ``mirrored`` is True
        (the engine draws the image mirrored, e.g. facing left) the result is mirrored within
        the drawn frame width: x = drawn_width - (x + width).

        Resolution order:
        1. Current frame's explicit hitbox (per-frame override)
        2. Sprite-level default hitbox ([sprite.hitbox])
        3. The visible pixels of the current frame's image (measured once per
           frame surface, see SpriteFrame.opaque_bounds), or the frame's full
           rect when the sprite sets TRIM_TRANSPARENT_HITBOX = False

        Always returns a valid pygame.Rect — game code never needs null checks.
        """
        current_frame = self.get_current_frame()
        if current_frame is None:
            # No frame: the sprite's own rect is already in drawn pixels, so it is not scaled
            return pygame.Rect(0, 0, self._gg_rect.width, self._gg_rect.height)
        drawn_hitbox = self._drawn_hitbox(
            self._native_frame_hitbox(current_frame), native_frame_width=current_frame.rect.width
        )
        # Anchored frames are drawn at an offset (see draw_offset); the hitbox moves with them
        draw_offset_x, draw_offset_y = self.draw_offset
        drawn_hitbox.move_ip(draw_offset_x, draw_offset_y)
        return drawn_hitbox

    def _frame_anchor_reference(self: Self) -> pygame.Rect:
        """Return the native hitbox every anchored frame is aligned to.

        The sprite-level default hitbox if there is one, else the union of all frames'
        hitboxes (so every anchor point has a well-defined reference). Asked only for one of
        the sprite's own frames (draw_offset, common_hitbox_x_range), so there is always one.

        Returns:
            pygame.Rect: The reference hitbox.

        """
        if self._default_hitbox is not None:
            return self._default_hitbox
        # Cached per frame set: frames are not changed after loading, so the union is built
        # again only when frames are added, removed or replaced. A frame whose hitbox is
        # edited in place keeps the old union (no game does that; Bitmappy does not anchor).
        current_frames = tuple(frame for frames in self._animations.values() for frame in frames)
        cached_entry = self._frame_anchor_reference_cache
        if cached_entry is None or cached_entry[0] != current_frames:
            cached_entry = (current_frames, self._union_of_frame_hitboxes(current_frames))
            self._frame_anchor_reference_cache = cached_entry
        return cached_entry[1].copy()

    def _union_of_frame_hitboxes(self: Self, frames: tuple[SpriteFrame, ...]) -> pygame.Rect:
        """Return the union of the given frames' native hitboxes.

        Returns:
            pygame.Rect: The union.

        Raises:
            ValueError: If no frames are given.

        """
        if not frames:
            message = 'The anchor reference is built only while the sprite has a frame'
            raise ValueError(message)
        frame_hitboxes = [self._native_frame_hitbox(frame) for frame in frames]
        return frame_hitboxes[0].unionall(frame_hitboxes[1:])

    def _frame_draw_offset(self: Self, frame: SpriteFrame) -> tuple[int, int]:
        """Return where a frame is drawn relative to its authored position (see draw_offset).

        Returns:
            tuple[int, int]: (x, y) offset in drawn pixels; (0, 0) for FrameAnchor.NONE.

        """
        if self.frame_anchor is FrameAnchor.NONE:
            return (0, 0)
        reference = self._frame_anchor_reference()
        frame_hitbox = self._native_frame_hitbox(frame)
        horizontal_edge, vertical_edge = _FRAME_ANCHOR_EDGES[self.frame_anchor]
        # Computed in authored (unflipped) native pixels, doubled so centres stay exact
        doubled_offset_x = _doubled_anchor_offset(
            reference_start=reference.x,
            reference_size=reference.width,
            frame_start=frame_hitbox.x,
            frame_size=frame_hitbox.width,
            edge=horizontal_edge,
        )
        doubled_offset_y = _doubled_anchor_offset(
            reference_start=reference.y,
            reference_size=reference.height,
            frame_start=frame_hitbox.y,
            frame_size=frame_hitbox.height,
            edge=vertical_edge,
        )
        drawn_offset_x = doubled_offset_x * self._scale // 2
        drawn_offset_y = doubled_offset_y * self._scale // 2
        if self._mirrored and horizontal_edge is not None:
            # Mirrored with the image. Each frame flips within its own width, so mirror the
            # anchored point against one common axis (the widest frame): frames narrower than
            # it are moved right by the difference, which is exact for differing widths
            widest_frame_width = max(
                (other.rect.width for frames in self._animations.values() for other in frames),
                default=frame.rect.width,
            )
            drawn_offset_x = -drawn_offset_x + (widest_frame_width - frame.rect.width) * (
                self._scale
            )
        return (drawn_offset_x, drawn_offset_y)

    @property
    def draw_offset(self: Self) -> tuple[int, int]:
        """Where the current frame is drawn relative to its authored (top-left) position.

        With a frame_anchor other than NONE, each frame is moved so the anchor point of its
        hitbox (see FrameAnchor) lands on the same point of the reference hitbox, in drawn
        pixels (times scale; computed in authored space and, when ``mirrored``,
        mirrored with the image about the widest frame's width, so frames of differing widths
        stay exact). The engine adds it when placing a world-space sprite's rect
        (glitchygames.world.screen_position_for); a screen-space game adds it itself. hitbox
        includes it, so collisions match the drawing. NONE (the default) is (0, 0).

        Returns:
            tuple[int, int]: (x, y) offset in drawn pixels.

        """
        current_frame = self.get_current_frame()
        if current_frame is None:
            return (0, 0)
        return self._frame_draw_offset(current_frame)

    @staticmethod
    def _parse_frame_anchor(frame_anchor_name: str | None) -> FrameAnchor:
        """Parse the optional [sprite] frame_anchor TOML value.

        Returns:
            FrameAnchor: The anchor; NONE when the key is absent.

        Raises:
            ValueError: If the value names no FrameAnchor.

        """
        if frame_anchor_name is None:
            return FrameAnchor.NONE
        try:
            return FrameAnchor(frame_anchor_name)
        except ValueError:
            valid_names = ', '.join(repr(anchor.value) for anchor in FrameAnchor)
            msg = f'[sprite] frame_anchor must be one of {valid_names}, got {frame_anchor_name!r}'
            raise ValueError(msg) from None

    def common_hitbox_x_range(self: Self) -> tuple[int, int]:
        """Return the horizontal hitbox span shared by every animation frame.

        The intersection of all frames' hitbox x-ranges (drawn pixels, after scale and
        ``mirrored``), relative to the sprite's position. Unlike ``hitbox`` it does not
        change from frame to frame, so games use it for support (standing on ledges and wall
        tops): a wider falling frame then cannot catch a player that just walked off an edge
        with a narrower idle frame, which would make it land, fall and land again forever.

        Returns:
            tuple[int, int]: (left, right) offsets; right is exclusive. Without frames, or if
            the frames share no column, the current hitbox's x-range.

        """
        common_left: int | None = None
        common_right: int | None = None
        for frames in self._animations.values():
            for frame in frames:
                frame_hitbox = self._drawn_hitbox(
                    self._native_frame_hitbox(frame), native_frame_width=frame.rect.width
                )
                frame_hitbox.move_ip(self._frame_draw_offset(frame))
                common_left = (
                    frame_hitbox.left
                    if common_left is None
                    else max(common_left, frame_hitbox.left)
                )
                common_right = (
                    frame_hitbox.right
                    if common_right is None
                    else min(common_right, frame_hitbox.right)
                )
        if common_left is None or common_right is None or common_left >= common_right:
            current_hitbox = self.hitbox
            return (current_hitbox.left, current_hitbox.right)
        return (common_left, common_right)

    def _native_frame_hitbox(self: Self, frame: SpriteFrame) -> pygame.Rect:
        """Return a frame's hitbox in native, unflipped pixels (resolution order of hitbox).

        The visible-pixel fallback is measured on the unflipped frame image; ``mirrored``
        mirrors it (and the TOML hitboxes) afterwards in _drawn_hitbox.

        Returns:
            pygame.Rect: The native hitbox (may be the frame's or the sprite's own rect).

        """
        if frame.has_explicit_hitbox:
            return frame.hitbox
        if self._default_hitbox is not None:
            return self._default_hitbox
        if trims_transparent_hitbox(self):
            return frame.opaque_bounds()
        return frame.rect

    def _drawn_hitbox(
        self: Self, native_hitbox: pygame.Rect, *, native_frame_width: int
    ) -> pygame.Rect:
        """Return a new rect: a native hitbox scaled by scale, mirrored if flipped.

        Args:
            native_hitbox: The hitbox in native frame pixels.
            native_frame_width: The frame's width in native pixels (the mirror span).

        Returns:
            pygame.Rect: The hitbox in drawn pixels (never the caller's rect object).

        """
        drawn_x = native_hitbox.x * self._scale
        drawn_width = native_hitbox.width * self._scale
        if self._mirrored:
            drawn_x = native_frame_width * self._scale - (drawn_x + drawn_width)
        return pygame.Rect(
            drawn_x,
            native_hitbox.y * self._scale,
            drawn_width,
            native_hitbox.height * self._scale,
        )

    def get_hitbox_world_rect(
        self: Self,
        world_x: float,
        world_y: float,
    ) -> pygame.Rect:
        """Return the hitbox positioned in world coordinates.

        Args:
            world_x: The sprite's world X position.
            world_y: The sprite's world Y position.

        Returns:
            A pygame.Rect with the hitbox offset applied to the world position.
        """
        current_hitbox = self.hitbox
        return pygame.Rect(
            round(world_x) + current_hitbox.x,
            round(world_y) + current_hitbox.y,
            current_hitbox.width,
            current_hitbox.height,
        )

    def __init__(
        self: Self,
        filename: str | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the Sprite Animation prototype."""
        self._set_up_without_a_file(groups=groups)
        if filename:
            self.load(filename)

    def _set_up_without_a_file(
        self: Self, *, groups: pygame.sprite.LayeredDirty[Any] | None = None
    ) -> None:
        """Set the sprite up as its constructor does before it loads a file.

        A blank sprite of a class is this and nothing else (``compile_file_in_slices`` compiles on
        one, as the constructor's own load would).
        """
        # A RootSprite (its mouse and keyboard handlers), in the given group, or a group of its
        # own when None
        super().__init__(groups=groups)

        # Animation state
        self.name = 'animated_sprite'  # Default name
        self.description = ''  # Description field for metadata
        # What kind of thing the sprite is ([sprite] tags; sprites/tags.py), in order
        self.tags: list[str] = []
        self._animations: dict[str, list[SpriteFrame]] = {}
        # Each animation's [[animation]] frame_interval and loop as loaded, so a save writes
        # them back (frames without a per-frame override use the animation's frame_interval).
        # set_animation applies the animation's loop flag to is_looping; the animation state
        # machine reads _loop_flags too
        self._animation_frame_intervals: dict[str, float] = {}
        self._loop_flags: dict[str, bool] = {}
        # The loaded animations whose frame tables named no frame_index (the loader plays them in
        # file order): a save leaves it out for them too, writing frames in list order
        self._animations_without_frame_index: set[str] = set()
        # The name nobody chose for the sprite's animation: what the still form's load named it,
        # or what code making a blank sprite did (Bitmappy's 'strip_1' of a new canvas). A still
        # picture's file holds no animation name, so only a name somebody chose is lost in one
        # (_still_form_gives_this_sprite_back). A rename leaves this as it is: renaming back, or
        # undoing the rename, is the unchosen name again
        self.unchosen_animation_name: str | None = None
        self._forget_what_an_editor_noted()
        # The document's top-level tables and values the engine doesn't own (a game's own, such
        # as Drawing Fire's [swatches]), as loaded: a save writes them back unchanged
        self._game_tables: dict[str, Any] = {}
        # The text the last load read (None for a sprite never loaded), one string shared with
        # every sprite of its compile: a save to a new file keeps its comments
        self._loaded_text: str | None = None
        # The [[transition]] tables as loaded (keys and values verbatim, in file order), so a
        # save writes the animation state machine back; transitions games add in code are not
        # part of it
        self.transition_data: list[dict[str, Any]] = []
        # How many of those the last load skipped as incomplete or unparsable (_finish_load): a
        # compile that skipped any is never stored on disk (CompiledSprite.skipped_transitions)
        self._skipped_transition_count = 0
        # What the last load had to repair in its pixel rows, one entry per repair, each
        # '<label>: <repair>' (label 'sprite', '<namespace> frame <frame_index>' or 'palette');
        # see normalize_pixel_rows. Bitmappy shows a notice when it isn't empty
        self.pixel_row_repairs: list[str] = []
        # Names the source in the repair warnings: the file being loaded
        self._pixel_rows_source = '<data>'
        # The file the last load read, resolved once as it was read; None for a load from text
        self._source_path: str | None = None
        self._is_playing: bool = False
        self._is_looping: bool = False
        self._frame_timer: float = 0.0
        # The loaded [colors] table, glyph to color in file order, every entry whether a pixel
        # uses it or not: a save writes all of it back. An RGBA color is translucent (0-254); an
        # explicit alpha = 255 loads as plain RGB and is written without alpha (BUGS.md #200
        # item 4)
        self._color_map: dict[str, tuple[int, ...]] = {}
        # The color glyphs in their file order, so a save keeps the file's layout; None for a
        # sprite never loaded (a save then orders them itself)
        self._color_order: list[str] | None = None

        # Initialize frame manager as the single source of truth
        self.frame_manager = FrameManager(self)

        # Dirty sprite properties
        self.dirty = 1  # Start dirty to ensure initial render
        # The frame the image was last drawn from (the frame itself, not its place: a frame put
        # in or taken out before it changes what is at the place); None forces a redraw
        self._last_drawn_frame: SpriteFrame | None = None
        # Unlit frames as drawn (at scale), by the frame itself (a mirror by (frame, 'mirrored'),
        # a frameless sprite's default surface by 'default_surface'): a surface is its frame's
        # wherever the frame moves, never the frame's once at its place
        self._surface_cache: dict[object, pygame.Surface] = {}
        # The scene's lighting for this sprite, set by the scene's lighting step (set_lighting);
        # None draws the unlit frames, exactly as before lighting existed
        self._lighting: SpriteLighting | None = None
        # The image the lighting step last set (apply_lighting) and what it was built from: the
        # binding, the frame, the look and the lighting change key. None while image is unlit
        self._lit_image: pygame.Surface | None = None
        self._lit_image_inputs: _LitImageInputs | None = None
        # Lit frames as drawn (at scale), by (frame, SpriteLighting.draw_key), for one lighting
        # change key only (the key they were lit for, emptied on a new one)
        self._lit_surface_cache: dict[tuple[object, ...], pygame.Surface] = {}
        self._lit_surface_cache_key: tuple[object, ...] | None = None
        # Lookups in that store since the sprite was made: found, and lit afresh (the scene's
        # lighting step reads them for the debug overlay's Lighting panel)
        self._lit_surface_cache_hits = 0
        self._lit_surface_cache_misses = 0
        # The image a frame or look change built without its tint while the sprite was lit
        # (_frame_logic_image), else None
        self._untinted_logic_image: pygame.Surface | None = None
        # Tinted frames for one tint (the last one drawn), by (frame, mirrored, lit), each with
        # the surface it was tinted from (reused only while that is the same one)
        self._tinted_surface_cache: dict[
            tuple[object, ...], tuple[pygame.Surface, pygame.Surface]
        ] = {}
        self._tinted_surface_cache_tint: Tint | None = None

        # Initialize with default surface
        self._gg_image = pygame.Surface((32, 32))
        self._gg_rect = pygame.Rect(0, 0, 32, 32)

        # Sprite-level default hitbox (loaded from [sprite.hitbox] in TOML)
        self._default_hitbox: pygame.Rect | None = None

        # Integer multiplier from native TOML pixels to drawn pixels (see the scale property):
        # frame surfaces, rect, hitboxes and draw_offset all follow it
        self._scale: int = 1
        # The look the engine gives image after lighting (see mirrored, tint and alpha):
        # mirrored left to right (the hitbox, draw_offset and the lighting follow it), a tint
        # toward one color (a hit flash), and a whole-sprite fade; None draws the frame as it is
        self._mirrored: bool = False
        self._tint: Tint | None = None
        self._alpha: int | None = None
        # How frames of different shapes line up when drawn (see draw_offset); NONE draws
        # each frame as authored. When set, rect must include draw_offset: the engine adds it
        # for world sprites, a game placing rect itself must (see FrameAnchor's contract)
        self.frame_anchor: FrameAnchor = FrameAnchor.NONE
        # The [sprite] color keys (plans/2026-11-25-sprite-cleanup.md, 3b): how many colors one
        # sprite may use and the palette it picks from, kept as read; a save always writes both
        self.color_budget: str | None = None
        self.color_palette: str | None = None
        # (frames it was built from, union of their hitboxes); see _frame_anchor_reference
        self._frame_anchor_reference_cache: tuple[tuple[SpriteFrame, ...], pygame.Rect] | None = (
            None
        )

    def __getitem__(self: Self, animation_name: str) -> SpriteFrame | None:
        """Return the current frame of the specified animation.

        Returns:
            SpriteFrame | None: The item at the given index.

        """
        return self._animations.get(animation_name, [None])[self.frame_manager.current_frame]

    def get_current_frame(self: Self) -> SpriteFrame | None:
        """Return the current frame as a "SpriteFrame".

        Returns:
            SpriteFrame | None: The current frame.

        """
        return self.frame_manager.get_frame_data()

    # Sprite properties - return current frame's surface information
    def _get_current_surface(self: Self, *, mirrored: bool = False) -> pygame.Surface:
        """Get the current frame's unlit surface at the sprite's scale, with caching.

        Args:
            mirrored: Return the frame mirrored left to right. At scale 1 a frame still
                sharing a compile's pixels draws the compile's mirror, made once for every
                sprite (``SharedFrameSurfaces.mirrored_drawn_surface``); otherwise the sprite
                mirrors its own and keeps it in its surface cache.

        Returns:
            pygame.Surface: The current surface.

        """
        frame = self.get_current_frame()
        if not frame:
            # Use cached default surface if available
            cache_key = 'default_surface'
            if cache_key in self._surface_cache:
                return self._surface_cache[cache_key]

            # Create and cache default surface
            surface = pygame.Surface((32, 32))
            self._surface_cache[cache_key] = surface
            return surface

        # Use cached surface if available: the frame's own, wherever it is in its animation
        cache_key: object = (frame, MIRRORED_CACHE_KEY) if mirrored else frame
        if cache_key in self._surface_cache:
            return self._surface_cache[cache_key]

        if mirrored:
            shared = frame.shared_surfaces if self._scale == 1 else None
            shared_mirror = None if shared is None else shared.mirrored_drawn_surface()
            surface = (
                shared_mirror
                if shared_mirror is not None
                else pygame.transform.flip(self._get_current_surface(), flip_x=True, flip_y=False)
            )
            self._surface_cache[cache_key] = surface
            return surface

        # Create and cache surface if not available, drawn at the sprite's scale: a frame still
        # sharing a compile's pixels draws the compile's surface, made once for every sprite
        surface = getattr(frame, 'shared_drawn_surface', None)
        if surface is None:
            surface = self._create_optimized_surface(frame)
        if self._scale > 1:
            surface = pygame.transform.scale(
                surface, (surface.get_width() * self._scale, surface.get_height() * self._scale)
            )
        self._surface_cache[cache_key] = surface
        return surface

    def unlit_frame_surface(self: Self) -> pygame.Surface:
        """Return the current frame's surface as drawn (at scale), unlit, before its look.

        The surface is the sprite's cached one: never change it in place. What image holds depends
        on when it is read (the frame order: docs/architecture/playback/how-a-frame-runs.md):

        - During frame logic (``dt_tick``, event handlers, ``update()``), image is
          ``unlit_frame_with_look()``: this frame with the sprite's look (``mirrored``, ``tint``,
          ``alpha``), unlit, rebuilt by the engine whenever the frame or the look changes (a lit
          sprite's leaves out the tint, which never changes alpha; the step adds it). Hitboxes
          and collision never need the lit image: lighting changes only a pixel's color, never its
          alpha.
        - After the scene's lighting step (``Scene.light_sprites()``, run by the engine after
          ``Scene.update()`` and before the repaint), a sprite its scene lights shows
          ``lit_frame_with_look()``: the lit frame with the same look.

        So a game sets the look rather than flipping, tinting or fading image itself; colors a
        game reads from image or from this surface during frame logic are unlit.

        Returns:
            pygame.Surface: The cached surface for the current frame.

        """
        return self._get_current_surface()

    def unlit_frame_with_look(self: Self) -> pygame.Surface:
        """Return the current frame unlit with its look: mirrored, tinted, then faded.

        What image is during frame logic (see ``unlit_frame_surface``). With no look this is
        ``unlit_frame_surface()`` itself. A mirrored frame is a cached surface, shared by every
        sprite of the compile at scale 1. A tinted or faded frame is a fresh surface on each
        call. Never change the result in place.

        Returns:
            pygame.Surface: The surface image shows during frame logic.

        """
        return self._with_tint_and_alpha(
            self._get_current_surface(mirrored=self._mirrored), lit=False
        )

    def lit_frame_surface(self: Self) -> pygame.Surface:
        """Return the current frame lit (at scale) before its look; unlit when not lit.

        A sprite its scene lights (``lighting``, glitchygames/lighting/scene.py) gets its lit
        frame: lit at native size, then scaled as the unlit frame is. A ``mirrored`` sprite's
        frame is lit with its lights mirrored about the frame's center line (exactly its normals
        flipped), so once the look mirrors it, light falls on the side the light is on. A sprite
        without lighting gets exactly ``unlit_frame_surface()``. Lit frames are cached for the
        current light; never change the result in place.

        Returns:
            pygame.Surface: The lit (or unlit) frame.

        """
        return self._frame_surface(mirrored=False)

    def lit_frame_with_look(self: Self) -> pygame.Surface:
        """Return the current frame lit, then mirrored, tinted and faded: image after lighting.

        What the lighting step (``apply_lighting``) shows for a lit sprite; for a sprite with no
        lighting, ``unlit_frame_with_look()``. The look applies after lighting, so a tint (a hit
        flash) composes on the lit colors. Never change the result in place.

        Returns:
            pygame.Surface: The surface image shows after the lighting step.

        """
        return self._with_tint_and_alpha(
            self._frame_surface(mirrored=self._mirrored), lit=self._lighting is not None
        )

    def _with_tint_and_alpha(
        self: Self, surface: pygame.Surface, *, lit: bool, apply_tint: bool = True
    ) -> pygame.Surface:
        """Return a (mirrored) frame with the rest of the look: the tint, then the fade.

        A tinted frame is cached per (animation, frame, mirror, lit or not) with the surface it
        was tinted from, and reused while that surface is the same object (a new light or a
        cleared cache gives a new one); the cache holds the last tint drawn only.

        Args:
            surface: The (lit or unlit, mirrored when the look says so) frame.
            lit: Whether surface is the lit frame.
            apply_tint: False to leave out the tint (see _frame_logic_image).

        Returns:
            pygame.Surface: The surface itself with neither, else a tinted or faded surface.

        """
        if self._tint is not None and apply_tint:
            surface = self._tinted(surface=surface, tint=self._tint, lit=lit)
        if self._alpha is not None:
            surface = surface.copy()
            surface.set_alpha(self._alpha)
        return surface

    def _tinted(self: Self, *, surface: pygame.Surface, tint: Tint, lit: bool) -> pygame.Surface:
        """Return surface tinted, from the tinted cache when it was tinted from this surface.

        Returns:
            pygame.Surface: The cached tinted surface: never change it in place.

        """
        key = (self.get_current_frame(), self._mirrored, lit)
        if tint != self._tinted_surface_cache_tint:
            # Kept for the last tint only, so a tweened tint never piles up; a flash switched off
            # and on again (tint None between) finds its frames still there
            self._tinted_surface_cache.clear()
            self._tinted_surface_cache_tint = tint
        cached = self._tinted_surface_cache.get(key)
        if cached is not None and cached[0] is surface:
            return cached[1]
        tinted_surface = tinted(surface=surface, tint=tint)
        self._tinted_surface_cache[key] = (surface, tinted_surface)
        return tinted_surface

    def _frame_surface(self: Self, *, mirrored: bool) -> pygame.Surface:
        """Return the current frame, lit when bound, mirrored when asked.

        Returns:
            pygame.Surface: The cached surface.

        """
        if self._lighting is None:
            return self._get_current_surface(mirrored=mirrored)
        return self._lit_frame_surface(lighting=self._lighting, mirrored=mirrored)

    def _lit_frame_surface(
        self: Self, *, lighting: SpriteLighting, mirrored: bool
    ) -> pygame.Surface:
        """Return the current frame lit (see lit_frame_surface), cached per frame and light.

        The lit frame, and its mirror when asked for, are kept in the lit cache, which holds the
        current light key's frames only (``apply_lighting`` empties it on a new key or an
        unbind).
        A frame with no current frame, or one under 24 bits per pixel (the pipeline lights only
        24- and 32-bit frames; every loaded frame is 32-bit), draws unlit.

        Args:
            lighting: The sprite's binding.
            mirrored: Return the lit frame mirrored left to right.

        Returns:
            pygame.Surface: The lit frame at the sprite's scale.

        """
        frame = self.get_current_frame()
        if not frame:
            return self._get_current_surface()
        native_size = frame.read_only_image.get_size()
        # A mirrored sprite is lit with its lights mirrored (lit_frame_surface's docstring)
        flipped = self._mirrored
        cache_key = (frame, *lighting.draw_key(sprite_size=native_size, flipped=flipped))
        mirror_key = (*cache_key, MIRRORED_CACHE_KEY)
        if mirrored and mirror_key in self._lit_surface_cache:
            self._lit_surface_cache_hits += 1
            return self._lit_surface_cache[mirror_key]
        surface = self._lit_surface_cache.get(cache_key)
        if surface is None:
            frame_to_light = self._frame_to_light(frame=frame)
            if frame_to_light is None:
                return self._get_current_surface(mirrored=mirrored)
            self._lit_surface_cache_misses += 1
            native, fingerprint = frame_to_light
            surface = lighting.lit_surface(
                frame_surface=native, frame_fingerprint=fingerprint, flipped=flipped
            )
            if self._scale > 1:
                surface = pygame.transform.scale(
                    surface,
                    (surface.get_width() * self._scale, surface.get_height() * self._scale),
                )
            self._lit_surface_cache[cache_key] = surface
        else:
            self._lit_surface_cache_hits += 1
        if not mirrored:
            return surface
        mirrored_surface = pygame.transform.flip(surface, flip_x=True, flip_y=False)
        self._lit_surface_cache[mirror_key] = mirrored_surface
        return mirrored_surface

    def _frame_to_light(self: Self, *, frame: SpriteFrame) -> tuple[pygame.Surface, str] | None:
        """Return the current frame at native size and its fingerprint, as lighting reads it.

        Args:
            frame: The current frame.

        Returns:
            The native frame and a digest standing for its pixels, or None when the frame has
                under 24 bits per pixel (the pipeline lights only 24- and 32-bit frames).

        """
        # At scale 1 the unlit frame is the native one; at a larger scale, the unscaled frame
        native = (
            self._get_current_surface()
            if self._scale == 1
            else frame.shared_drawn_surface or self._create_optimized_surface(frame)
        )
        if native.get_bytesize() < _LIT_FRAME_MINIMUM_BYTES_PER_PIXEL:
            return None
        # The compile names a shared frame; a frame of the sprite's own is read per relight
        shared = frame.shared_surfaces
        fingerprint = None if shared is None else shared.fingerprint
        if fingerprint is None:
            fingerprint = hashlib.sha256(pygame.image.tobytes(native, 'RGBA')).hexdigest()
        return native, fingerprint

    def lighting_stages(self: Self) -> LightingStages | None:
        """Return every stage map of the current frame as the sprite is lit (the debug panel's).

        The native frame lit with the sprite's own lights, mirrored when the sprite is
        (``SpriteLighting.stages``), so the stages' lit frame scaled up is
        ``lit_frame_surface()``. It costs a moved light's relight (the materials and every
        light's share are recomputed), so ask for it for the one sprite a panel shows.

        Returns:
            The stages, or None for a sprite that is not lit (or has no frame it can light).

        """
        lighting = self._lighting
        frame = self.get_current_frame()
        if lighting is None or frame is None:
            return None
        frame_to_light = self._frame_to_light(frame=frame)
        if frame_to_light is None:
            return None
        native, fingerprint = frame_to_light
        return lighting.stages(
            frame_surface=native, frame_fingerprint=fingerprint, flipped=self._mirrored
        )

    @property
    def lit_surface_store_traffic(self: Self) -> tuple[int, int]:
        """The lookups in the sprite's store of lit frames as drawn: (hits, misses) so far.

        A miss lights the frame (from the process caches when it can); the scene's lighting
        step subtracts two readings to report each frame's.
        """
        return (self._lit_surface_cache_hits, self._lit_surface_cache_misses)

    @property
    def lit_surface_store_size(self: Self) -> tuple[int, int]:
        """The sprite's store of lit frames as drawn: (entries, pixel bytes), for the debug panel.

        It holds the current lighting change key's frames only, each at the sprite's scale, and
        their mirrors when drawn mirrored.
        """
        surfaces = self._lit_surface_cache.values()
        return (
            len(self._lit_surface_cache),
            sum(
                surface.get_width() * surface.get_height() * surface.get_bytesize()
                for surface in surfaces
            ),
        )

    @property
    def mirrored(self: Self) -> bool:
        """Whether the engine draws the sprite mirrored left to right (facing left, say).

        Part of the sprite's look, applied to image after lighting; the hitbox, draw_offset and
        the lighting's normals follow it, so a game sets this one value instead of flipping
        image. Setting a new value rebuilds image once (unlit; the lighting step relights a lit
        sprite) and marks the sprite dirty; rect is never changed by it.
        """
        return self._mirrored

    @mirrored.setter
    def mirrored(self: Self, value: bool) -> None:
        """Set the mirror, rebuilding image once when it changes (checked by set_look)."""
        self.set_look(mirrored=value, tint=self._tint, alpha=self._alpha)

    # Removed names, each a signpost raising on read and write with the new name; a signpost is
    # not state, so the AI's introspection leaves them out (glitchygames.removed_names). Setting
    # hitbox_flip_x is refused loudly, so a game setting it never silently draws unmirrored
    hitbox_flip_x = RemovedName(new_name='mirrored', message=_HITBOX_FLIP_X_RENAMED)
    # The frame is always unlit now (lighting is a later step)
    drawn_frame_surface = RemovedName(
        new_name='unlit_frame_surface', message=_DRAWN_FRAME_SURFACE_RENAMED
    )
    # image during frame logic, always unlit
    drawn_frame_with_look = RemovedName(
        new_name='unlit_frame_with_look', message=_DRAWN_FRAME_WITH_LOOK_RENAMED
    )

    @property
    def alpha(self: Self) -> int | None:
        """The whole sprite's opacity, 0 (invisible) to 255, or None: drawn as the frame is.

        Part of the sprite's look, applied to image after lighting, the mirror and the tint (a
        copy of the frame with that surface alpha, as ``Surface.set_alpha`` draws it). Setting a
        new value rebuilds image once and marks the sprite dirty; it never changes rect or
        visible.
        """
        return self._alpha

    @alpha.setter
    def alpha(self: Self, value: int | None) -> None:
        """Set the fade, rebuilding image once when it changes (checked by set_look)."""
        self.set_look(mirrored=self._mirrored, tint=self._tint, alpha=value)

    @property
    def tint(self: Self) -> Tint | None:
        """A color every visible pixel moves toward (``Tint``: a hit flash, a glow), or None.

        Part of the sprite's look, applied to image after lighting and the mirror, before the
        fade (glitchygames/sprites/tint.py): a lit sprite is tinted from its lit colors. It
        changes only colors, never alpha, so the hitbox stays the frame's. Setting a new value
        rebuilds image once and marks the sprite dirty; it never changes rect or visible.
        """
        return self._tint

    @tint.setter
    def tint(self: Self, value: Tint | None) -> None:
        """Set the tint, rebuilding image once when it changes (checked by set_look)."""
        self.set_look(mirrored=self._mirrored, tint=value, alpha=self._alpha)

    def set_look(self: Self, *, mirrored: bool, tint: Tint | None, alpha: int | None) -> None:
        """Set the whole look at once, rebuilding image once when any part changes.

        What ``mirrored``, ``tint`` and ``alpha`` set one at a time (each setter calls this), so a
        game changing several in one frame (a flash ending as a fade starts) rebuilds once.
        Every value is checked before any is set.

        Args:
            mirrored: Draw the frame mirrored left to right.
            tint: The tint (a hit flash), or None.
            alpha: The fade, 0 to 255, or None.

        Raises:
            TypeError: If mirrored is not a bool, or tint is not None or a Tint.
            ValueError: If alpha is not None or an int from 0 to 255.

        """
        if type(mirrored) is not bool:
            message = f'AnimatedSprite.mirrored must be a bool, not {mirrored!r}'
            raise TypeError(message)
        # Checked at run time: a game may pass a bare color tuple, which must not draw untinted
        if tint is not None and not isinstance(cast('object', tint), Tint):
            message = f'AnimatedSprite.tint must be None or a Tint, not {tint!r}'
            raise TypeError(message)
        if alpha is not None and (
            type(alpha) is not int or not 0 <= alpha <= MAX_COLOR_CHANNEL_VALUE
        ):
            message = f'AnimatedSprite.alpha must be None or an int from 0 to 255, not {alpha!r}'
            raise ValueError(message)
        if (mirrored, tint, alpha) == (self._mirrored, self._tint, self._alpha):
            return
        self._mirrored = mirrored
        self._tint = tint
        self._alpha = alpha
        self._apply_look()

    def _apply_look(self: Self) -> None:
        """Rebuild image unlit from the current frame with the new look and mark it dirty.

        The scene's lighting step relights a lit sprite before the repaint (``apply_lighting``).
        A sprite with no current frame keeps its image. rect is left alone: a look never changes
        the frame's size.
        """
        if self.get_current_frame() is None:
            return
        self.image = self._frame_logic_image()
        # A sprite pinned at dirty 2 stays pinned
        mark_dirty_for_redraw(self)

    def _frame_logic_image(self: Self) -> pygame.Surface:
        """Return the image a frame or look change shows during frame logic.

        ``unlit_frame_with_look()``, except that a sprite its scene lights skips the tint: the
        lighting step replaces this image with the lit, tinted one before the repaint, and a tint
        changes only colors, so the visible pixels (alpha, hence hitboxes and masks) are the same
        with or without it.

        Returns:
            pygame.Surface: The image.

        """
        surface = self._get_current_surface(mirrored=self._mirrored)
        skip_tint = self._lighting is not None and self._tint is not None
        image = self._with_tint_and_alpha(surface, lit=False, apply_tint=not skip_tint)
        # Remembered, so a sprite unbound before the step gets its tint back (_show_unlit_image)
        self._untinted_logic_image = image if skip_tint else None
        return image

    @property
    def lighting(self: Self) -> SpriteLighting | None:
        """The scene's lighting for this sprite (set by the lighting step), or None: unlit."""
        return self._lighting

    def set_lighting(self: Self, *, lighting: SpriteLighting | None) -> None:
        """Take the scene's lighting for this sprite (None: unlit); image is left alone.

        ``apply_lighting``, the next part of the scene's lighting step, shows it.

        Args:
            lighting: The binding, or None to draw unlit.

        """
        self._lighting = lighting

    def apply_lighting(self: Self) -> bool:
        """Show the sprite's lighting in image, once per change: the scene's lighting step.

        Called by ``SceneLighting.light_sprites`` after all of the frame's logic and movement,
        just before the repaint. A bound sprite whose binding, frame, look and image are those
        it was last lit with does no work at all. Otherwise its lighting change key (the
        quantized light key and settings, ``SpriteLighting.change_key``) decides: unchanged, with
        image still the lit one, only the new binding is noted (a light moving within its
        bands); else image becomes ``lit_frame_with_look()``, computed once, and the sprite is
        marked dirty (a sprite at dirty 2 stays at 2). A sprite whose lighting was taken away
        while image was lit gets its unlit image back. rect and visible are never written.

        Returns:
            bool: True when image was rebuilt.

        """
        frame = self.get_current_frame()
        lighting = self._lighting
        if lighting is None or frame is None:
            return self._show_unlit_image()
        frame_and_look = (
            self.frame_manager.current_animation,
            self.frame_manager.current_frame,
            self._mirrored,
            self._tint,
            self._alpha,
        )
        last = self._lit_image_inputs
        unchanged_lit_image = (
            last is not None
            and self._lit_image is not None
            and self.image is self._lit_image
            and last.frame_and_look == frame_and_look
        )
        if unchanged_lit_image and last is not None and last.lighting is lighting:
            return False
        change_key = lighting.change_key(sprite_size=frame.read_only_image.get_size())
        inputs = _LitImageInputs(
            lighting=lighting, frame_and_look=frame_and_look, change_key=change_key
        )
        if unchanged_lit_image and last is not None and last.change_key == change_key:
            # A new binding lit alike (a light moving within its bands): image stays
            self._lit_image_inputs = inputs
            return False
        if change_key != self._lit_surface_cache_key:
            self._lit_surface_cache.clear()
            self._lit_surface_cache_key = change_key
        image = self.lit_frame_with_look()
        self.image = image
        self._lit_image = image
        self._lit_image_inputs = inputs
        self._mark_dirty_for_redraw()
        return True

    def _show_unlit_image(self: Self) -> bool:
        """Put the unlit image back when image is the lit one, or one built without its tint.

        Forgets the lit frames.

        Returns:
            bool: True when image was rebuilt.

        """
        untinted = (
            self._untinted_logic_image is not None and self.image is self._untinted_logic_image
        )
        self._untinted_logic_image = None
        if self._lit_image is None and not untinted:
            return False
        rebuilt = (
            untinted or self.image is self._lit_image
        ) and self.get_current_frame() is not None
        if rebuilt:
            self.image = self.unlit_frame_with_look()
            self._mark_dirty_for_redraw()
        self._lit_image = None
        self._lit_image_inputs = None
        self._lit_surface_cache.clear()
        self._lit_surface_cache_key = None
        return rebuilt

    def _mark_dirty_for_redraw(self: Self) -> None:
        """Mark a shown sprite for the group to redraw, keeping one pinned at dirty 2 there.

        A hidden sprite is left unmarked: a hidden sprite at dirty 1 costs one needless repaint
        of its area (the group clears a 1 whether or not the sprite is shown); only one at dirty
        2 repaints every frame. Showing it again (pygame's visible setter) marks it.
        """
        if self.visible:
            mark_dirty_for_redraw(self)

    @staticmethod
    def _create_optimized_surface(frame: SpriteFrame) -> pygame.Surface:
        """Create the sprite image for a frame (cached per frame by _get_current_surface).

        A frame with a pixels list (every TOML frame) is drawn from its pixels, which may be
        ahead of the frame's image while a Bitmappy drag paints it (its picture is rebuilt once
        a frame, AnimatedCanvasSprite.rebuild_frame_painted_by_drag), in a format that draws its
        transparency (see frame_surface.build_frame_surface). A frame
        without pixels (built in code) is drawn as a copy of its own image.

        Returns:
            pygame.Surface: The result.

        """
        if frame.read_only_pixels:
            width, height = frame.read_only_image.get_size()
            return build_frame_surface(width=width, height=height, pixels=frame.read_only_pixels)

        # Fallback to frame's existing surface
        return frame.read_only_image.copy()

    @staticmethod
    def freeze_frame_for_compile(frame: SpriteFrame) -> pygame.Surface:
        """Make a compile's frame read-only and return its drawn surface at scale 1.

        The one step every compile takes per frame, whether the loader made the frame from the
        text or the disk layer made it from a file (``sprites/disk_cache.py``): the drawn surface
        (``_create_optimized_surface``) is made from the frame's pixels, then the pixels become a
        tuple (a compile's templates hold them so, shared by every sprite loaded from it).

        Args:
            frame: A frame built by ``frame_plan.frame_from_plan``, its pixels set.

        Returns:
            The frame's drawn surface; the frame's pixels are now a tuple.
        """
        drawn_surface = AnimatedSprite._create_optimized_surface(frame)
        frame.pixels = tuple(frame.read_only_pixels)
        return drawn_surface

    @property
    def source_name(self: Self) -> str:
        """What the sprite's text was loaded from, as the load was given it (its file name).

        The name its compile was keyed by (``compiled_sprites.sprite_key``), so lighting keys a
        game's glow by it; ``'<data>'`` for a sprite never loaded from text.
        """
        return self._pixel_rows_source

    @property
    def source_path(self: Self) -> str | None:
        """The file the sprite was loaded from: its resolved absolute path, in forward slashes.

        Taken once, as the load read the file, so every spelling of one file's path gives the
        same value; None for a sprite loaded from text (``load_text``: the console, a spawned
        sprite) or never loaded. ``source_name`` stays the name the load was given.
        """
        return self._source_path

    # Animation state properties (read-only)
    @property
    @override
    def current_animation(self: Self) -> str:
        """The current animation name."""
        return self.frame_manager.current_animation

    @property
    @override
    def current_frame(self: Self) -> int:
        """The current frame index."""
        return self.frame_manager.current_frame

    @property
    @override
    def is_playing(self: Self) -> bool:
        """Whether animation is currently playing."""
        return self._is_playing

    @property
    @override
    def is_looping(self: Self) -> bool:
        """Whether current animation loops."""
        return self._is_looping

    @property
    @override
    def frames(self: Self) -> dict[str, list[SpriteFrame]]:
        """All frames for all animations."""
        return self._animations.copy()

    @property
    @override
    def animations(self: Self) -> dict[str, list[SpriteFrame]]:
        """Animation frames for all animations."""
        return self._animations.copy()

    @property
    def animation_data(self: Self) -> dict[str, list[SpriteFrame]]:
        """Direct access to animation frame data for internal components like FrameManager."""
        return self._animations

    @animation_data.setter
    def animation_data(self: Self, value: dict[str, list[SpriteFrame]]) -> None:
        """Set animation frame data directly."""
        self._animations = value

    @property
    def animation_order(self: Self) -> list[str]:
        """The order of the animations: the one order the sprite has, that of ``animation_data``.

        A loaded file's animations are in the file's order; an animation added, removed,
        renamed or put back changes it as it changes the animations, because there is no
        second list to keep in step (the saved file lists the animations in this order too).
        """
        return list(self._animations)

    @property
    @override
    def frame_interval(self: Self) -> float:
        """The frame interval for the current animation."""
        if not self.frame_manager.current_animation:
            return 0.5  # Default frame interval

        frames = self._animations.get(self.frame_manager.current_animation, [])
        if not frames or self.frame_manager.current_frame >= len(frames):
            return 0.5  # Default frame interval

        frame = frames[self.frame_manager.current_frame]
        return frame.duration if frame else 0.5  # Default frame interval

    @property
    @override
    def loop(self: Self) -> bool:
        """Whether the current animation loops."""
        return self._is_looping

    # Animation metadata properties (read-only)
    @property
    def animation_count(self: Self) -> int:
        """The number of animations."""
        return len(self._animations)

    @property
    def current_animation_frame_count(self: Self) -> int:
        """The number of frames in the current animation."""
        if not self.frame_manager.current_animation:
            return 0
        return len(self._animations.get(self.frame_manager.current_animation, []))

    @property
    def current_animation_total_duration(self: Self) -> float:
        """The total duration of the current animation."""
        if not self.frame_manager.current_animation:
            return 0.0
        frames = self._animations.get(self.frame_manager.current_animation, [])
        return sum(f.duration for f in frames)

    @property
    def animation_names(self: Self) -> list[str]:
        """List of animation names."""
        return list(self._animations.keys())

    # Animation metadata properties (read/write)
    @is_looping.setter
    def is_looping(self: Self, value: bool) -> None:
        """Set whether animations loop."""
        self._is_looping = value

    @property
    def frame_count(self: Self) -> int:
        """The number of frames in the current animation."""
        return self.frame_manager.get_frame_count()

    @property
    def next_animation(self: Self) -> str:
        """The next animation in the sequence."""
        if not self._animations:
            return ''
        animation_names = list(self._animations.keys())
        current_index = (
            animation_names.index(self.frame_manager.current_animation)
            if self.frame_manager.current_animation in animation_names
            else -1
        )
        next_index = (current_index + 1) % len(animation_names)
        return animation_names[next_index]

    # Animation control methods
    @override
    def play(self: Self, animation_name: str | None = None) -> None:
        """Start an animation from its first frame, or resume the current one.

        Args:
            animation_name: The animation to start from its first frame, even when it is the one
                already showing (so a finished one-shot plays again). None resumes the current
                animation on the frame it was paused or stopped on.

        """
        if animation_name:
            self.set_animation(animation_name)
            # set_animation rewinds only when the name changes; replaying the same name rewinds too
            self.frame_manager.current_frame = 0
            self._update_surface_and_mark_dirty()
        self._is_playing = True
        self._frame_timer = 0.0

    def play_animation(self: Self, animation_name: str | None = None) -> None:
        """Alias for play method for backwards compatibility."""
        self.play(animation_name)

    @override
    def pause(self: Self) -> None:
        """Pause the current animation."""
        self._is_playing = False

    @override
    def stop(self: Self) -> None:
        """Stop the current animation and reset to frame 0."""
        self._is_playing = False
        self.frame_manager.current_frame = 0
        self._frame_timer = 0.0

    @override
    def set_frame(self: Self, frame_index: int) -> None:
        """Set the current frame index.

        Raises:
            ValueError: If no animation is currently set.
            IndexError: If the frame index is out of range.

        """
        if not self.frame_manager.current_animation:
            raise ValueError(ERR_NO_ANIMATION_SET)

        if not self.frame_manager.set_frame(frame_index):
            frames = self._animations.get(self.frame_manager.current_animation, [])
            raise IndexError(
                ERR_FRAME_INDEX_OUT_OF_RANGE_WITH_BOUNDS.format(
                    frame_index,
                    self.frame_manager.current_animation,
                    len(frames) - 1,
                ),
            )

        self._frame_timer = 0.0
        self._update_surface_and_mark_dirty()

    @override
    def set_animation(self: Self, animation_name: str) -> None:
        """Set the current animation.

        Raises:
            ValueError: If the animation name is not found.

        """
        if animation_name not in self._animations:
            available = list(self._animations.keys())
            raise ValueError(
                ERR_ANIMATION_NOT_FOUND_AVAILABLE.format(animation_name, available),
            )

        # The name was validated above (the frame manager validates against the same
        # animations), so set it directly
        self.frame_manager.current_animation = animation_name

        self._apply_animation_loop_flag(animation_name)
        self._frame_timer = 0.0
        self._update_surface_and_mark_dirty()

    # Animation data methods
    @override
    def add_animation(
        self: Self,
        name: str,
        frames: list[SpriteFrame],
        metadata: dict[str, object] | None = None,
    ) -> None:
        """Add a new animation."""
        self._animations[name] = frames.copy()
        if not self.frame_manager.current_animation:
            self.frame_manager.current_animation = name

    @override
    def remove_animation(self: Self, name: str) -> None:
        """Remove an animation and the transitions from or to it."""
        if name in self._animations:
            del self._animations[name]
            self.remove_transitions_for_animation(name)
            self.forget_animation_settings(name)
            if self.frame_manager.current_animation == name:
                # Switch to first available animation
                if self._animations:
                    self.frame_manager.current_animation = next(iter(self._animations.keys()))
                    self.frame_manager.current_frame = 0
                else:
                    self.frame_manager.current_animation = ''
                    self.frame_manager.current_frame = 0

    def rename_animation(self: Self, *, old_name: str, new_name: str) -> None:
        """Rename an animation and move everything stored under its name.

        The animation keeps its frame list object, under the new name: Bitmappy's undo and redo
        tell an animation by that list, so a rename's undo does not count as another animation.
        The frames keep their place in the animation order; the animation's loop flag and
        frame interval, the transitions from or to it and, when it is the current animation,
        the frame manager's current animation (keeping the current frame) follow the new
        name. Cached surfaces for either name are dropped.

        Args:
            old_name (str): The animation's current name.
            new_name (str): The name to give it.

        Raises:
            ValueError: If old_name is not an animation, or new_name already is one.

        """
        if old_name not in self._animations:
            raise ValueError(ERR_ANIMATION_NOT_FOUND.format(old_name))
        if new_name != old_name and new_name in self._animations:
            raise ValueError(ERR_ANIMATION_NAME_EXISTS.format(new_name))

        self._animations = {
            (new_name if name == old_name else name): frames
            for name, frames in self._animations.items()
        }
        if old_name in self._loop_flags:
            self._loop_flags[new_name] = self._loop_flags.pop(old_name)
        if old_name in self._animations_without_frame_index:
            self._animations_without_frame_index.remove(old_name)
            self._animations_without_frame_index.add(new_name)
        if old_name in self._animation_frame_intervals:
            self._animation_frame_intervals[new_name] = self._animation_frame_intervals.pop(
                old_name
            )
        self.rename_animation_in_transitions(old_name=old_name, new_name=new_name)

        # Cached surfaces are keyed by frame, not by animation name: a rename keeps them

        if self.frame_manager.current_animation == old_name:
            current_frame = self.frame_manager.current_frame
            # Setting the animation resets the frame to 0, so restore it afterwards
            self.frame_manager.current_animation = new_name
            self.frame_manager.current_frame = current_frame

    def copy_animation_state(self: Self) -> AnimatedSpriteStateCopy:
        """Copy the animation state a history step can change (Bitmappy's undo and redo).

        Frame objects and frame lists are kept as they are (a film strip shares the lists); what
        is copied is each frame's pixels, duration and explicit hitbox, the names and order, the
        loop flags, the frame intervals, the transitions and the current animation and frame.

        Returns:
            AnimatedSpriteStateCopy: The copy, for ``put_animation_state_back``.

        """
        return AnimatedSpriteStateCopy(
            animations=tuple(
                AnimationStateCopy(
                    name=name,
                    frame_list=frames,
                    frames=tuple(
                        FrameStateCopy(
                            frame=frame,
                            pixels=list(frame.read_only_pixels),
                            # A frame with no pixel list is its surface: nothing is read off it
                            surface=None
                            if frame.read_only_pixels
                            else frame.read_only_image.copy(),
                            duration=frame.duration,
                            hitbox=frame.hitbox.copy() if frame.has_explicit_hitbox else None,
                        )
                        for frame in frames
                    ),
                )
                for name, frames in self._animations.items()
            ),
            loop_flags=dict(self._loop_flags),
            frame_intervals=dict(self._animation_frame_intervals),
            animations_without_frame_index=set(self._animations_without_frame_index),
            transition_data=copy.deepcopy(self.transition_data),
            unchosen_animation_name=self.unchosen_animation_name,
            current_animation=self.frame_manager.current_animation,
            current_frame=self.frame_manager.current_frame,
        )

    def put_animation_state_back(self: Self, state: AnimatedSpriteStateCopy) -> None:
        """Put the animation state copied by ``copy_animation_state`` back, as it was.

        Each frame list is refilled in place with the frames it had (a frame a step added is out,
        one it deleted is back), each frame gets its pixels, duration and hitbox again, and the
        animations are in the order they had.
        """
        restored: dict[str, list[SpriteFrame]] = {}
        for animation in state.animations:
            animation.frame_list[:] = [frame_copy.frame for frame_copy in animation.frames]
            for frame_copy in animation.frames:
                self._put_frame_state_back(frame_copy)
            restored[animation.name] = animation.frame_list
        self._animations = restored
        self._loop_flags = dict(state.loop_flags)
        self._animation_frame_intervals = dict(state.frame_intervals)
        self._animations_without_frame_index = set(state.animations_without_frame_index)
        self.transition_data = copy.deepcopy(state.transition_data)
        self.unchosen_animation_name = state.unchosen_animation_name
        self.frame_manager.current_animation = state.current_animation
        self.frame_manager.current_frame = state.current_frame
        self.clear_surface_cache()
        # The frame shown has new pixels: draw it again, though it is the same frame object
        self._last_drawn_frame = None
        self._update_surface_and_mark_dirty()
        mark_dirty_for_redraw(self)

    @staticmethod
    def _put_frame_state_back(frame_copy: FrameStateCopy) -> None:
        """Put one frame back, writing its pixels only when they differ from the copy.

        A frame the step left alone is not written, so one that shared a compiled sprite's
        pixels and surface keeps sharing them.
        """
        frame = frame_copy.frame
        if frame_copy.surface is None:
            if list(frame.read_only_pixels) != frame_copy.pixels:
                frame.set_pixel_data(frame_copy.pixels)
        elif frame.read_only_pixels or (
            pygame.image.tobytes(frame.read_only_image, 'RGBA')
            != pygame.image.tobytes(frame_copy.surface, 'RGBA')
        ):
            frame.image = frame_copy.surface.copy()
            frame.pixels = []
        if frame.duration != frame_copy.duration:
            frame.duration = frame_copy.duration
        copied_hitbox = frame_copy.hitbox
        if (copied_hitbox is None) != (not frame.has_explicit_hitbox) or (
            copied_hitbox is not None and frame.hitbox != copied_hitbox
        ):
            frame.hitbox = None if copied_hitbox is None else copied_hitbox.copy()

    def rename_animation_in_transitions(self: Self, *, old_name: str, new_name: str) -> None:
        """Rename an animation in transition_data, wherever it is a transition's from or to."""
        for transition in self.transition_data:
            for end_key in ('from', 'to'):
                if transition.get(end_key) == old_name:
                    transition[end_key] = new_name

    def remove_transitions_for_animation(self: Self, animation_name: str) -> None:
        """Drop the transitions from or to a deleted animation, logging each (undo restores)."""
        kept_transitions: list[dict[str, Any]] = []
        for transition in self.transition_data:
            if animation_name in {transition.get('from'), transition.get('to')}:
                self.log.info(
                    "Dropping transition %s: animation '%s' was removed", transition, animation_name
                )
            else:
                kept_transitions.append(transition)
        self.transition_data = kept_transitions

    def transitions_for_animation(
        self: Self, animation_name: str
    ) -> list[tuple[int, dict[str, Any]]]:
        """Return a copy of each transition from or to an animation, with its index.

        Bitmappy captures them before deleting the animation so an undo can put them back with
        restore_transitions.

        Args:
            animation_name (str): The animation's name.

        Returns:
            list[tuple[int, dict[str, Any]]]: (index in transition_data, transition copy) pairs,
            in transition order.

        """
        return [
            (index, dict(transition))
            for index, transition in enumerate(self.transition_data)
            if animation_name in {transition.get('from'), transition.get('to')}
        ]

    def restore_transitions(
        self: Self, indexed_transitions: list[tuple[int, dict[str, Any]]]
    ) -> None:
        """Put transitions back at the indices transitions_for_animation reported.

        Inserting in ascending index order rebuilds the original order, provided transition_data
        is otherwise as it was when they were removed.

        Args:
            indexed_transitions (list[tuple[int, dict[str, Any]]]): (index, transition) pairs.

        """
        for index, transition in sorted(indexed_transitions, key=operator.itemgetter(0)):
            self.transition_data.insert(index, dict(transition))

    def forget_animation_settings(self: Self, animation_name: str) -> None:
        """Drop a removed animation's loop flag, frame interval and place in the order.

        Otherwise a later animation given the same name would inherit them, and animation_order
        would still list it.

        Args:
            animation_name (str): The removed animation's name.

        """
        self._loop_flags.pop(animation_name, None)
        self._animation_frame_intervals.pop(animation_name, None)
        self._animations_without_frame_index.discard(animation_name)

    def restore_animation_settings(
        self: Self,
        animation_name: str,
        *,
        position: int,
        loop_flag: bool | None,
        frame_interval: float | None,
    ) -> None:
        """Put a restored animation back in its place, with its loop flag and frame interval.

        The animation's frames must already be in the sprite (Bitmappy's undo re-adds them).

        Args:
            animation_name (str): The restored animation's name.
            position (int): Its index in the animation order before it was removed.
            loop_flag (bool | None): Its loop flag, or None if it had none.
            frame_interval (float | None): Its frame interval, or None if it had none.

        """
        frames = self._animations.pop(animation_name)
        names = list(self._animations)
        names.insert(position, animation_name)
        self._animations = {
            name: (frames if name == animation_name else self._animations[name]) for name in names
        }
        if loop_flag is not None:
            self._loop_flags[animation_name] = loop_flag
        if frame_interval is not None:
            self._animation_frame_intervals[animation_name] = frame_interval

    def copy_transitions_from(self: Self, source: AnimatedSprite) -> None:
        """Copy another sprite's transition_data (Bitmappy builds derived sprites to save).

        Args:
            source (AnimatedSprite): The sprite whose transitions to copy.

        """
        self.transition_data = [dict(transition) for transition in source.transition_data]

    def _forget_what_an_editor_noted(self: Self) -> None:
        """Clear what an editor noted about the opened sprite's looping: a new sprite, or a load.

        Both notes decide only what a save writes (_animation_loop_for_save). Bitmappy makes them
        when it opens a sprite (animated_canvas.py, _setup_animation_state).
        """
        # What a save writes as the loop of a one-frame animation that holds no loop flag; None
        # writes is_looping. Bitmappy loops every sprite it previews, so it keeps here what the
        # opened one did
        self.looping_to_save: bool | None = None
        # Whether the opened sprite had one frame: with more than one now, a save writes its
        # animations as looping, even from loop = false. Only an editor says so
        self.was_one_frame: bool = False

    def copy_sprite_metadata_from(self: Self, source: AnimatedSprite) -> None:
        """Copy every sprite-level field the TOML writers save from another sprite.

        name, description, tags, frame_anchor, color_budget, color_palette, the sprite-level default
        hitbox, the transitions, the animation name nobody chose, the game's own top-level tables
        (Drawing Fire's ``[swatches]``), the loaded text (a save to a new file keeps its comments),
        and the loaded color glyphs and their order (so a save reuses the source file's
        characters).
        For code that builds a new sprite to save from a loaded one.

        Args:
            source (AnimatedSprite): The sprite whose metadata to copy.

        """
        self.name = source.name
        self.description = source.description
        self.tags = list(source.tags)
        self.frame_anchor = source.frame_anchor
        self.color_budget = source.color_budget
        self.color_palette = source.color_palette
        self.default_hitbox = (
            None if source.default_hitbox is None else source.default_hitbox.copy()
        )
        self.copy_transitions_from(source)
        self.unchosen_animation_name = source.unchosen_animation_name
        self.looping_to_save = source.looping_to_save
        self.was_one_frame = source.was_one_frame
        self._game_tables = copy.deepcopy(source._game_tables)
        self._loaded_text = source._loaded_text
        self._color_map = dict(source._color_map)
        # A source never loaded has no color order: the copy gets an empty one
        self._color_order = list(source._color_order) if source._color_order is not None else []

    @override
    def get_frame(self: Self, animation_name: str, frame_index: int) -> SpriteFrame:
        """Get a specific frame from a specific animation.

        Returns:
            'SpriteFrame': The frame.

        Raises:
            ValueError: If the animation name is not found.
            IndexError: If the frame index is out of range.

        """
        if animation_name not in self._animations:
            raise ValueError(ERR_ANIMATION_NOT_FOUND.format(animation_name))
        frames = self._animations[animation_name]
        if not 0 <= frame_index < len(frames):
            raise IndexError(
                ERR_FRAME_INDEX_OUT_OF_RANGE.format(frame_index, animation_name),
            )
        return frames[frame_index]

    def add_frame(self: Self, animation_name: str, frame: SpriteFrame, index: int = -1) -> None:
        """Add a frame to an animation.

        The animation's frame list is edited in place, never rebuilt: Bitmappy's undo and redo
        tell an animation by that list, so a frame added by a step does not count as another
        animation.
        """
        if animation_name not in self._animations:
            self._animations[animation_name] = []

        frames = self._animations[animation_name]

        # Check if this animation had only 1 frame before adding the new frame
        # If so, we should start the animation since it now has multiple frames
        was_single_frame = len(frames) == 1

        if index == -1:
            frames.append(frame)
        else:
            frames.insert(index, frame)

        # If this was a single-frame animation and we just added a second frame,
        # start the animation to make it play
        multi_frame_threshold = 2
        if was_single_frame and len(frames) == multi_frame_threshold:
            self.log.info("Animation '%s' now has 2 frames, starting animation", animation_name)
            self._is_playing = True
            self._is_looping = True  # Enable looping for multi-frame animations

        # Update surface if this is the current animation
        if self.frame_manager.current_animation == animation_name:
            self._update_surface_and_mark_dirty()

    def remove_frame(self: Self, animation_name: str, frame_index: int) -> None:
        """Remove a frame from an animation.

        The animation's frame list is edited in place, never rebuilt (see ``add_frame``).

        Raises:
            ValueError: If the animation name is not found.
            IndexError: If the frame index is out of range.

        """
        if animation_name not in self._animations:
            raise ValueError(ERR_ANIMATION_NOT_FOUND.format(animation_name))

        frames = self._animations[animation_name]
        if not 0 <= frame_index < len(frames):
            raise IndexError(
                ERR_FRAME_INDEX_OUT_OF_RANGE.format(frame_index, animation_name),
            )

        # Its cached surfaces go with it (keyed by the frame, they would never be drawn)
        self.forget_frame_surfaces(frames.pop(frame_index))

        # Adjust current frame if needed
        if (
            self.frame_manager.current_animation == animation_name
            and self.frame_manager.current_frame >= len(frames)
        ):
            self.frame_manager.current_frame = max(0, len(frames) - 1)
            self._update_surface_and_mark_dirty()

    def get_animation_metadata(self: Self, animation_name: str) -> dict[str, object]:
        """Get metadata for a specific animation.

        Returns:
            dict: The animation metadata.

        Raises:
            ValueError: If the animation name is not found.

        """
        if animation_name not in self._animations:
            raise ValueError(ERR_ANIMATION_NOT_FOUND.format(animation_name))

        frames = self._animations[animation_name]
        return {
            'frame_count': len(frames),
            'total_duration': sum(f.duration for f in frames),
            # The animation's own loop flag; the runtime flag for one without a loaded flag
            'is_looping': self._loop_flags.get(animation_name, self._is_looping),
        }

    def animation_loop_flag(self: Self, animation_name: str) -> bool | None:
        """Return an animation's own ``loop`` flag, or None when it has none.

        Unlike ``get_animation_metadata``'s ``is_looping``, which falls back to the runtime
        flag, this says whether the animation (its ``[[animation]]`` table) set one at all.

        Args:
            animation_name: The animation.

        Returns:
            bool | None: The flag, or None for an animation with no flag of its own.

        Raises:
            ValueError: If the animation name is not found.

        """
        if animation_name not in self._animations:
            raise ValueError(ERR_ANIMATION_NOT_FOUND.format(animation_name))
        return self._loop_flags.get(animation_name)

    def set_animation_metadata(
        self: Self,
        animation_name: str,
        metadata: dict[str, object],
    ) -> None:
        """Set metadata for a specific animation.

        Raises:
            ValueError: If the animation name is not found.

        """
        if animation_name not in self._animations:
            raise ValueError(ERR_ANIMATION_NOT_FOUND.format(animation_name))

        # Update this animation's loop flag (and is_looping if it is the current animation)
        if 'is_looping' in metadata:
            self._loop_flags[animation_name] = bool(metadata['is_looping'])
            if self.frame_manager.current_animation == animation_name:
                self._apply_animation_loop_flag(animation_name)

    # File I/O methods
    @override
    def load(self: Self, filename: str, *, require_sprite_content: bool = False) -> None:
        """Load animated sprite from a file.

        Currently only supports TOML format. To add new formats:
        1. Add format detection in glitchygames.sprites.file_format.detect_file_format()
        2. Add load logic here (e.g., _load_json(), _load_xml())
        3. Add save methods in save()
        4. Update tests
        See LOADER_README.md for detailed implementation guide.

        Raises:
            ValueError: If the file format is not supported.

        """
        file_format = detect_file_format(filename)

        if file_format == 'toml':
            self._load_toml(filename, require_sprite_content=require_sprite_content)
        else:
            raise ValueError(ERR_UNSUPPORTED_FORMAT.format(file_format))

    def _apply_animation_loop_flag(self: Self, animation_name: str) -> None:
        """Make is_looping follow the animation's own [[animation]] loop flag, when it has one.

        Animations without a loaded flag (built in code or in Bitmappy) leave is_looping as
        it is. Setting is_looping afterwards still overrides it until the next animation is set.
        """
        loop_flag = self._loop_flags.get(animation_name)
        if loop_flag is not None:
            self._is_looping = loop_flag

    def _set_initial_animation(self: Self) -> None:
        """Set the initial animation and frame."""
        if self._animations:
            # Use the first animation as it appears in the file
            initial_animation = next(iter(self._animations))
            self.frame_manager.current_animation = initial_animation
            self._apply_animation_loop_flag(initial_animation)
            self.log.debug(
                "Set initial animation to first animation in file: '%s' with %s frames",
                initial_animation,
                len(self._animations[initial_animation]),
            )
            self.frame_manager.current_frame = 0
        else:
            self.frame_manager.current_animation = ''
            self.frame_manager.current_frame = 0
            self.log.debug('No animations available, set to empty')

    @staticmethod
    def _read_sprite_text(filename: str) -> str:
        """Read a sprite file's text, as every load does.

        Returns:
            str: The text.

        Raises:
            FileNotFoundError: If the sprite file does not exist.
            ValueError: If the file is not UTF-8 text.

        """
        try:
            # Text mode: CRLF and a lone CR read as LF, whatever OS saved the file
            return Path(filename).read_text(encoding='utf-8')
        except FileNotFoundError as e:
            raise FileNotFoundError(ERR_SPRITE_FILE_NOT_FOUND.format(filename)) from e
        except UnicodeDecodeError as e:
            raise ValueError(ERR_TOML_LOAD_FAILED.format(filename, e)) from e

    def _load_toml(self: Self, filename: str, *, require_sprite_content: bool = False) -> None:
        """Load animated sprite from TOML file: read the file's text and load the text.

        A file that is missing, or not UTF-8 text, or whose TOML cannot be loaded, raises as
        ``_read_sprite_text`` and ``load_text`` document.
        """
        text = self._read_sprite_text(filename)
        source_path = Path(filename).resolve().as_posix()
        self.load_text(
            text=text,
            source_name=filename,
            require_sprite_content=require_sprite_content,
            source_path=source_path,
        )
        # After load_text, which clears it: the file this text was read from
        self._source_path = source_path

    def load_text(
        self: Self,
        *,
        text: str,
        source_name: str,
        require_sprite_content: bool = False,
        source_path: str | None = None,
    ) -> None:
        """Load animated sprite from the text of a sprite file.

        The one path a sprite loads by: a file's load reads its text and calls this, so a sprite
        from text and from a file are the same sprite.

        A text compiles once per process and class (glitchygames/sprites/compiled_sprites.py):
        every sprite of this class loaded from it, by the same source, gets frames of its own
        that share the compile's surfaces and pixels, copied on their first public read
        (SpriteFrame), and its own copies of everything else the load set. The compile is the
        loader run on the first such sprite, so a subclass's loader overrides run as they always
        did. A text the loader refuses raises every time and is never kept.

        Between the memory cache and the compile is the disk layer (glitchygames/sprites/
        disk_cache.py): a launch after the first reads the compile from the running game's cache
        folder, then the engine's, and a fresh compile is written to one of them, unless the
        class overrides a loader step or the compile logged anything the file could not repeat.

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from (a file name, a console); it names the text in
                an error and in the warnings about pixel rows the loader repaired.
            require_sprite_content: Refuse text that is not one static or animated sprite
                (``sprite_toml.is_one_sprite``), as SpriteFactory does: checked on the
                compile's parse, before the loader validates the text, and kept with the
                compile, so a cached load checks without parsing.
            source_path: The real path of the file the text was read from, for a load from a
                file (information about the text: a file inside the engine package's directory
                is stored in the engine's cache folder); None for a text with no file.

        Raises:
            ValueError: If require_sprite_content and the text holds no sprite, or a static
                sprite and animations both.

        """
        # A load from text came from no file; _load_toml sets the file's path after this returns
        self._source_path = None
        # Imported here: compiled_sprites imports this module (its compile runs this loader)
        from glitchygames.sprites.compiled_sprites import (
            ENGINE_SPRITE_CACHE,
            compile_sprite_text,
            sprite_key,
        )
        from glitchygames.sprites.disk_cache import disk_layers_for

        key = sprite_key(text=text, source_name=source_name, sprite_class=type(self))
        compiled = ENGINE_SPRITE_CACHE.compiled(key=key)
        if compiled is None:
            layers = disk_layers_for(sprite_class=type(self))
            compiled = (
                None
                if layers is None
                else layers.read(text=text, source_name=source_name, sprite_class=type(self))
            )
            if compiled is None:
                compiled = ENGINE_SPRITE_CACHE.keep(
                    key=key,
                    compiled=compile_sprite_text(
                        sprite=self,
                        text=text,
                        source_name=source_name,
                        require_sprite_content=require_sprite_content,
                    ),
                )
                if layers is not None:
                    layers.store(
                        text=text,
                        sprite_class=type(self),
                        compiled=compiled,
                        source_path=source_path,
                    )
            else:
                compiled = ENGINE_SPRITE_CACHE.keep(key=key, compiled=compiled)
        # A compile kept by a load that did not require a sprite is not one for a load that does
        if require_sprite_content and not compiled.is_one_sprite:
            raise ValueError(sprite_toml.INVALID_SPRITE_FILE_ERROR)
        # Even the sprite that compiled takes sharing frames: the templates stay the cache's
        self._apply_compiled_sprite(compiled, key=key)

    def compile_text_by_loading(
        self: Self, *, text: str, source_name: str, require_sprite_content: bool = False
    ) -> CompiledSprite:
        """Load text into this sprite, uncached, and return what the load set as a compile.

        This sprite's loader runs, its class's overrides included. Its frames become the
        compile's templates, their pixels a tuple; each frame's drawn surface at scale 1 is made
        now (glitchygames/sprites/compiled_sprites.py). load_text then gives this sprite frames
        sharing them, as every later load of the text gets.

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from (a file name, a console).
            require_sprite_content: Refuse text that is not one sprite (load_text).

        Returns:
            CompiledSprite: The compile.

        """
        compiled: SliceResult[CompiledSprite] = SliceResult()
        run_slices_to_the_end(
            self.compile_text_in_slices(
                text=text,
                source_name=source_name,
                result=compiled,
                require_sprite_content=require_sprite_content,
            )
        )
        return compiled.made()

    def compile_text_in_slices(
        self: Self,
        *,
        text: str,
        source_name: str,
        result: SliceResult[CompiledSprite],
        require_sprite_content: bool = False,
    ) -> Generator[int]:
        """Compile text as ``compile_text_by_loading`` does, yielding between its pieces of work.

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from (a file name, a console).
            result: Where the compile is left when the work ends.
            require_sprite_content: Refuse text that is not one sprite (load_text).

        Yields:
            int: A piece's cost in pieces (``ONE_PIECE``, ``PIECES_IN_A_PARSE``), after each
            piece of work: the parse, the checks, the colors and attributes, each frame built,
            and each frame's drawn surface made.

        """
        is_one_sprite: SliceResult[bool] = SliceResult()
        slice_costs: list[int] = []
        for cost in self._load_text_in_slices(
            text=text,
            source_name=source_name,
            result=is_one_sprite,
            require_sprite_content=require_sprite_content,
        ):
            slice_costs.append(cost)
            yield cost
        yield from self._compile_of_this_load_in_slices(
            is_one_sprite=is_one_sprite.made(), result=result, slice_costs=slice_costs
        )

    @classmethod
    def compile_file_in_slices(cls, *, filename: str) -> Generator[int]:
        """Compile a sprite file into the engine's cache a slice at a time, for this class.

        A load of the file by this class (``load``) then finds the compile and does little: a
        game that must not stall (a loading card) calls this a few slices a frame and builds its
        sprite after. The compile is the loader's own, run on a blank sprite of this class
        (the state its constructor leaves before it loads), so it is the compile a load would
        make and is kept under the same key. Nothing is kept until the last slice: a generator
        dropped part way leaves the cache as it was. A file already compiled yields nothing.

        Args:
            filename: The file, as the class's constructor passes it to ``load`` (it is part of
                the cache key).

        Yields:
            int: A piece's cost in pieces, after each piece of work (``compile_text_in_slices``).

        """
        # Imported here: compiled_sprites imports this module
        from glitchygames.sprites.compiled_sprites import ENGINE_SPRITE_CACHE, sprite_key
        from glitchygames.sprites.disk_cache import disk_layers_for

        text = cls._read_sprite_text(filename)
        key = sprite_key(text=text, source_name=filename, sprite_class=cls)
        if ENGINE_SPRITE_CACHE.compiled(key=key) is not None:
            return
        # The disk layer, as load_text consults it. A file read from it yields the slices a compile
        # yields (stored with it), its frames built one to a slice: a loading card takes the same
        # ticks cold and warm, so what a recording holds never depends on the cache, and no tick
        # holds the whole sprite's read
        layers = disk_layers_for(sprite_class=cls)
        from_disk: SliceResult[CompiledSprite] = SliceResult()
        if layers is not None:
            yield from layers.read_in_slices(
                text=text, source_name=filename, sprite_class=cls, result=from_disk
            )
        if from_disk.was_made():
            ENGINE_SPRITE_CACHE.keep(key=key, compiled=from_disk.made())
            return
        blank = cls.__new__(cls)
        cls._set_up_without_a_file(blank)
        compiled: SliceResult[CompiledSprite] = SliceResult()
        yield from blank.compile_text_in_slices(text=text, source_name=filename, result=compiled)
        kept = ENGINE_SPRITE_CACHE.keep(key=key, compiled=compiled.made())
        if layers is not None:
            layers.store(
                text=text,
                sprite_class=cls,
                compiled=kept,
                source_path=Path(filename).resolve().as_posix(),
            )

    def _compile_of_this_load_in_slices(
        self: Self,
        *,
        is_one_sprite: bool,
        result: SliceResult[CompiledSprite],
        slice_costs: list[int],
    ) -> Generator[int]:
        """Make what this sprite's load set read-only, its frames the compile's templates.

        Args:
            is_one_sprite: Whether the text is one static or animated sprite
                (``sprite_toml.is_one_sprite``), for loads that require it.
            result: Where the compile is left when the work ends.
            slice_costs: What the load's own slices cost so far; this method's are added, and
                the whole list is the compile's ``slice_costs``.

        Yields:
            int: ``ONE_PIECE``, after each frame's drawn surface is made.

        """
        from glitchygames.sprites.compiled_sprites import CompiledSprite, compiled_sprite_bytes

        animations: dict[str, tuple[SpriteFrame, ...]] = {}
        drawn_surfaces: dict[tuple[str, int], pygame.Surface] = {}
        for name, frames in self._animations.items():
            for index, frame in enumerate(frames):
                drawn_surfaces[name, index] = AnimatedSprite.freeze_frame_for_compile(frame)
                slice_costs.append(ONE_PIECE)
                yield ONE_PIECE
            animations[name] = tuple(frames)
        compiled = CompiledSprite(
            name=self.name,
            description=self.description,
            tags=tuple(self.tags),
            default_hitbox=self._default_hitbox,
            frame_anchor=self.frame_anchor,
            color_budget=self.color_budget,
            color_palette=self.color_palette,
            animations=MappingProxyType(animations),
            animation_frame_intervals=MappingProxyType(dict(self._animation_frame_intervals)),
            loop_flags=MappingProxyType(dict(self._loop_flags)),
            animations_without_frame_index=frozenset(self._animations_without_frame_index),
            unchosen_animation_name=self.unchosen_animation_name,
            game_tables=MappingProxyType(self._game_tables),
            loaded_text=self._loaded_text,
            transition_data=tuple(self.transition_data),
            pixel_row_repairs=tuple(self.pixel_row_repairs),
            pixel_rows_source=self._pixel_rows_source,
            color_map=MappingProxyType(dict(self._color_map)),
            color_order=tuple(self._color_order or ()),
            drawn_surfaces=MappingProxyType(drawn_surfaces),
            is_one_sprite=is_one_sprite,
            byte_count=compiled_sprite_bytes(
                animations=animations,
                drawn_surfaces=drawn_surfaces,
                text=self._loaded_text or '',
            ),
            skipped_transitions=self._skipped_transition_count,
            slice_costs=tuple(slice_costs),
        )
        result.make(compiled)

    def _apply_compiled_sprite(self: Self, compiled: CompiledSprite, *, key: SpriteKey) -> None:
        """Take what a compile holds: frames of this sprite's own sharing it, copies of the rest.

        Each frame is named by the compile's key with its animation and index
        (``SpriteFrame.shared_surfaces``), so lighting never reads a shared frame's pixels.
        """
        # One digest per load; each frame's fingerprint adds its animation and index
        compile_digest = hashlib.sha256(repr(key).encode('utf-8')).hexdigest()
        self.name = compiled.name
        self.description = compiled.description
        self.tags = list(compiled.tags)
        self._default_hitbox = (
            None if compiled.default_hitbox is None else compiled.default_hitbox.copy()
        )
        self.frame_anchor = compiled.frame_anchor
        self.color_budget = compiled.color_budget
        self.color_palette = compiled.color_palette
        self._animations = {}
        for name, templates in compiled.animations.items():
            frames: list[SpriteFrame] = []
            for index, template in enumerate(templates):
                drawn_surface = compiled.drawn_surfaces.get((name, index))
                # The compile's one shared object per frame, made by the first load to share it
                shared = compiled.shared_frame_surfaces.get((name, index))
                if shared is None:
                    shared = compiled.shared_frame_surfaces.setdefault(
                        (name, index),
                        SharedFrameSurfaces(
                            drawn_surface=drawn_surface,
                            fingerprint=f'{compile_digest}:{index}:{name}',
                        ),
                    )
                frames.append(
                    SpriteFrame.sharing(
                        template, drawn_surface=drawn_surface, shared_surfaces=shared
                    )
                )
            self._animations[name] = frames
        self._animation_frame_intervals = dict(compiled.animation_frame_intervals)
        self._loop_flags = dict(compiled.loop_flags)
        self._animations_without_frame_index = set(compiled.animations_without_frame_index)
        self.unchosen_animation_name = compiled.unchosen_animation_name
        self._game_tables = copy.deepcopy(dict(compiled.game_tables))
        self._loaded_text = compiled.loaded_text
        self.transition_data = [dict(transition) for transition in compiled.transition_data]
        self.pixel_row_repairs = list(compiled.pixel_row_repairs)
        self._pixel_rows_source = compiled.pixel_rows_source
        self._color_map = dict(compiled.color_map)
        self._color_order = list(compiled.color_order)
        # The sprite that compiled drew its own surfaces while loading; it draws the shared ones
        self.clear_surface_cache()
        # The compile's own load logged the skipped transitions and the missing animations once
        self._finish_load(
            transitions=self.transition_data,
            log_missing_animations=False,
            log_skipped_transitions=False,
        )

    def _load_text_uncached(
        self: Self, *, text: str, source_name: str, require_sprite_content: bool = False
    ) -> bool:
        """Load animated sprite from the text of a sprite file, as load_text's compile does.

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from (a file name, a console).
            require_sprite_content: Refuse text that is not one sprite (load_text).

        Returns:
            bool: Whether the text is one static or animated sprite (``sprite_toml.is_one_sprite``).

        """
        is_one_sprite: SliceResult[bool] = SliceResult()
        run_slices_to_the_end(
            self._load_text_in_slices(
                text=text,
                source_name=source_name,
                result=is_one_sprite,
                require_sprite_content=require_sprite_content,
            )
        )
        return is_one_sprite.made()

    def _load_text_in_slices(
        self: Self,
        *,
        text: str,
        source_name: str,
        result: SliceResult[bool],
        require_sprite_content: bool = False,
    ) -> Generator[int]:
        """Load the text of a sprite file, yielding between its pieces of work.

        The one loader: ``_load_text_uncached`` runs it to the end, and
        ``compile_file_in_slices`` runs it a slice at a time. The pieces are the text's parse, its
        checks, its colors and attributes, each frame built, then the sprite's own finish.

        Args:
            text: The sprite file's TOML text.
            source_name: What the text came from (a file name, a console).
            result: Where whether the text is one static or animated sprite
                (``sprite_toml.is_one_sprite``) is left when the work ends.
            require_sprite_content: Refuse text that is not one sprite (load_text).

        Yields:
            int: A piece's cost in pieces, after the parse (``PIECES_IN_A_PARSE``), after the
            checks, after the colors and attributes, after each frame is built, and after the
            finish.

        Raises:
            ValueError: If require_sprite_content and the text is not one sprite.

        """
        # A key given twice and a color written as one string or list are repaired and reported,
        # as pixel rows are (liberal in what we accept); a shipped file needing either is refused
        # by the repository's strict checks
        data, text_repairs, color_repairs = sprite_toml.parse_sprite_toml_with_repairs(
            text=text, source_name=source_name
        )
        yield PIECES_IN_A_PARSE
        # Checked first, as SpriteFactory always checked before loading; the empty sprite (what
        # the writer writes for no frames) is one sprite too
        is_one_sprite = sprite_toml.is_one_sprite(
            sprite_toml.analyze_sprite_content(data)
        ) or sprite_toml.is_empty_sprite(data)
        if require_sprite_content and not is_one_sprite:
            raise ValueError(sprite_toml.INVALID_SPRITE_FILE_ERROR)
        # A missing or wrong transparency key is repaired and reported, as pixel rows are
        # (liberal in what we accept); the repository's checks refuse a shipped file needing it
        data, key_repairs = sprite_toml.transparency_key_repairs(document=data)
        # Every value checked once, here, so a bad one fails at load, naming the source and field
        # (sprite_file_schema.py), never later in update: a file's text and any other text alike
        validate_sprite_file(data=data, source_name=source_name)
        yield ONE_PIECE

        self._loaded_text = text
        self.name = data.get('sprite', {}).get('name', 'animated_sprite')
        self.description = data.get('sprite', {}).get('description', '')
        # Optional [sprite] tags = ["item", ...], each in its one spelling (sprites/tags.py)
        self.tags = normalize_sprite_tags(data.get('sprite', {}).get(TAGS_KEY))

        # Parse sprite-level default hitbox from [sprite.hitbox]
        self._default_hitbox = AnimatedSprite._parse_hitbox_data(
            data.get('sprite', {}).get('hitbox'),
        )
        # Optional [sprite] frame_anchor = "none", "bottom", "top_left", ... (FrameAnchor values)
        self.frame_anchor = AnimatedSprite._parse_frame_anchor(
            data.get('sprite', {}).get('frame_anchor')
        )
        # The [sprite] color keys, kept as read (a missing one is written as its default)
        self.color_budget = data.get('sprite', {}).get('color_budget')
        self.color_palette = data.get('sprite', {}).get('color_palette')

        self._animations = {}
        self._animation_frame_intervals = {}
        self._loop_flags = {}
        self._animations_without_frame_index = set()
        self.unchosen_animation_name = None
        self._game_tables = {
            key: copy.deepcopy(value)
            for key, value in data.items()
            if key not in sprite_toml.DOCUMENT_KEYS
        }
        self.transition_data = [dict(transition) for transition in data.get('transition', [])]
        self.pixel_row_repairs = []
        self._pixel_rows_source = source_name

        # The translucent colors' alpha is in color_map too (their colors are RGBA)
        color_map, color_order, _colors_with_per_pixel_alpha = self.build_color_map(data)
        self._record_pixel_row_repairs('text', text_repairs)
        self._record_pixel_row_repairs(
            'palette', color_repairs + key_repairs + palette_key_problems(data.get('colors', {}))
        )
        self._color_map = color_map  # Store color map for later use
        self._color_order = color_order  # Store color order for preserving file format
        animations = data.get('animation', [])

        self.log.debug('Found %s animation(s) in TOML file', len(animations))

        yield ONE_PIECE
        yield from self._load_toml_animations_in_slices(data, color_map, animations)
        self._finish_load(
            transitions=data.get('transition', []),
            log_missing_animations=not animations,
            log_skipped_transitions=True,
        )
        yield ONE_PIECE
        result.make(is_one_sprite)

    def _finish_load(
        self: Self,
        *,
        transitions: list[dict[str, Any]],
        log_missing_animations: bool,
        log_skipped_transitions: bool,
    ) -> None:
        """Build the sprite's own state machine, set its first animation and draw its image.

        A load from a compile logs neither: the compile's own load logged them once.

        Args:
            transitions: The [[transition]] tables, in file order.
            log_missing_animations: Log when the sprite has no animations (the file listed none).
            log_skipped_transitions: Log each transition skipped as incomplete or unparsable.

        """
        self._forget_what_an_editor_noted()
        # Auto-create animation state machine if [[transition]] sections exist
        self.state_machine: AnimationStateMachine | None = None
        self._skipped_transition_count = 0
        if transitions:
            self.state_machine = AnimationStateMachine(self)
            self.state_machine.load_from_toml(transitions, log_skipped=log_skipped_transitions)
            self._skipped_transition_count = self.state_machine.skipped_transition_count

        # Log if no animations found
        if log_missing_animations and not self._animations:
            self.log.info('NO ANIMATIONS FOUND IN FILE')
        if not self._animations:
            # Nothing to draw (the empty sprite): 0x0, never the constructor's black 32x32
            self.image = pygame.Surface((0, 0), pygame.SRCALPHA)
            self.rect = self.image.get_rect(topleft=self.rect.topleft)

        self._set_initial_animation()
        self._log_toml_load_results()

        # Initialize the sprite surface with the first frame
        if (
            self.frame_manager.current_animation
            and self.frame_manager.current_animation in self._animations
        ):
            self.log.debug(
                "INITIAL FRAME STATE: animation='%s', frame=%s",
                self.frame_manager.current_animation,
                self.frame_manager.current_frame,
            )
            # Force initial surface update by resetting frame tracking
            self._last_drawn_frame = None  # Force update regardless of previous state
            self._update_surface_and_mark_dirty()

    def _load_toml_animations_in_slices(
        self: Self,
        data: dict[str, Any],
        color_map: dict[str, tuple[int, ...]],
        animations: list[dict[str, Any]],
    ) -> Generator[int]:
        """Load the [[animation]] tables, or the static sprite as a one-frame animation.

        An animation (or static sprite) with nothing to draw is left out. The animations are
        added in file order, which is the sprite's animation order (``animation_order``).

        Yields:
            int: ``ONE_PIECE``, after each frame is built (``compile_file_in_slices``).
        """
        # Check if this is a static sprite (has sprite.pixels but no animations)
        if not animations and 'sprite' in data and 'pixels' in data['sprite']:
            self.log.debug('Detected static sprite, converting to single-frame animation')
            self._convert_static_sprite(data, color_map)
            yield ONE_PIECE
            return
        # Process normal animated sprite
        for anim_data in animations:
            anim_name = anim_data.get('namespace', 'default')
            frames: list[SpriteFrame] = []
            yield from self._process_toml_animation_in_slices(anim_data, color_map, frames)
            if frames:
                self._animations[anim_name] = frames

    def _convert_static_sprite(
        self: Self,
        data: dict[str, Any],
        color_map: dict[str, tuple[int, ...]],
    ) -> None:
        """Convert a static sprite to a single-frame animation.

        Nothing is added when the pixels are blank and there is nothing to draw.
        """
        sprite_data = data['sprite']
        pixels = sprite_data['pixels']

        # The one pixel-row rule, shared with animation frames (normalize_pixel_rows)
        normalized = normalize_pixel_rows(pixels, color_map.keys())
        if not normalized.rows:
            # Nothing to draw: no animation, as a blank animation frame is skipped
            self.log.debug('Skipping empty static sprite')
            return
        self._record_pixel_row_repairs('sprite', normalized.repairs)
        width, height = normalized.width, normalized.height

        # Parse hitbox for static sprite from [sprite.hitbox]
        static_hitbox = AnimatedSprite._parse_hitbox_data(sprite_data.get('hitbox'))

        # The frame is planned and built as an animation frame's is (_create_toml_frame), so its
        # key pixels are transparent and the default hitbox fits the visible pixels (sprite
        # clean-up Task 5b, the owner's yes of 2026-11-26)
        plan = AnimatedSprite._frame_plan(
            normalized=normalized,
            color_map=color_map,
            duration=STILL_PICTURE_DURATION,
            hitbox=static_hitbox,
        )
        frame = frame_from_plan(plan=plan, color_map=color_map)

        # Create a single animation with one frame
        animation_name = sprite_data.get('name', 'idle')
        self._animations[animation_name] = [frame]
        self.unchosen_animation_name = animation_name

        self.log.debug(
            "Converted static sprite to single-frame animation '%s' (%sx%s)",
            animation_name,
            width,
            height,
        )

    @staticmethod
    def _frame_plan(
        *,
        normalized: NormalizedPixelRows,
        color_map: Mapping[str, tuple[int, ...]],
        duration: float,
        hitbox: pygame.Rect | None,
    ) -> FramePlan:
        """Plan a frame from its normalized rows: its colors once, then their stored shape.

        The colors decide the image's kind (per-pixel alpha or opaque) and are the frame's pixel
        data: RGBA when a pixel has an alpha below 255 (the key's alpha 0 included), else RGB.

        Returns:
            FramePlan: The plan.

        """
        width, height = normalized.width, normalized.height
        pixels, needs_alpha = frame_pixels_from_rows(
            rows=normalized.rows, width=width, height=height, color_map=color_map
        )
        return FramePlan(
            rows=normalized.rows,
            kept_rows=AnimatedSprite._rows_to_keep(normalized=normalized),
            width=width,
            height=height,
            needs_alpha=needs_alpha,
            pixels=pixels,
            duration=duration,
            hitbox=hitbox,
        )

    @staticmethod
    def build_color_map(
        data: dict[str, Any],
    ) -> tuple[dict[str, tuple[int, ...]], list[str], dict[str, int]]:
        """Build color map from TOML colors section.

        Returns:
            tuple: (color_map dict, color_order list, original_alpha_values dict) -
                   color_map maps char->color,
                   color_order preserves the order colors appeared in the file,
                   original_alpha_values maps char->alpha_value for
                   colors that had alpha=0-254 (per-pixel)

        """
        color_map: dict[str, tuple[int, ...]] = {}
        color_order: list[str] = []  # Preserve order of colors as they appear in file
        # Track original alpha values for colors with alpha=0-254
        original_alpha_values: dict[str, int] = {}
        colors_section: dict[str, Any] = data.get('colors', {})
        for char, color_data in colors_section.items():
            if char == PADDING_GLYPH:
                # normalize_pixel_rows pads with it, so it can't be a color (the load reports
                # it through palette_key_problems)
                continue
            r = color_data.get('red', 0)
            g = color_data.get('green', 0)
            b = color_data.get('blue', 0)

            # Check if 'alpha' was explicitly in the original file
            if 'alpha' in color_data:
                a = color_data['alpha']
                if 0 <= a <= MAX_PER_PIXEL_ALPHA:
                    # Has per-pixel alpha (0-254) - store the original value for preservation
                    color_map[char] = (r, g, b, a)
                    original_alpha_values[char] = a
                else:
                    # alpha = 255 (or out of range) is opaque, as no alpha is: a plain RGB color,
                    # so an opaque color has one shape however its file wrote it, and alone it
                    # never turns a frame into RGBA (BUGS.md #200 item 4)
                    color_map[char] = (r, g, b)
            else:
                # No alpha field in original - use RGB (indexed color)
                color_map[char] = (r, g, b)
            # Opaque magenta is a color like any other: an older file's opaque magenta glyphs
            # were moved onto the key by the version 1 to 2 migration before this
            # (sprite_toml.version_one_to_two), and the key is (255, 0, 255, 0) on the block glyph
            color_order.append(char)  # Preserve order
        return color_map, color_order, original_alpha_values

    def _process_toml_animation_in_slices(
        self: Self,
        anim_data: dict[str, Any],
        color_map: dict[str, tuple[int, ...]],
        frames: list[SpriteFrame],
    ) -> Generator[int]:
        """Process a single animation from TOML data, yielding after each frame is built.

        Args:
            anim_data: The [[animation]] table.
            color_map: The sprite's glyph-to-color map.
            frames: Where the animation's frames are added, in load order.

        Yields:
            int: ``ONE_PIECE``, after each frame (``compile_file_in_slices``).

        """
        anim_name = anim_data.get('namespace', 'default')
        frames_data = anim_data.get('frame', [])

        # Loop property from TOML data (applied when the animation is set, see set_animation)
        loop_setting = anim_data.get('loop', True)

        # The animation's frame interval: each frame's duration unless the frame sets its own
        frame_interval = anim_data.get('frame_interval', 0.5)

        # Remember both per animation so save() writes them back
        self._animation_frame_intervals[anim_name] = frame_interval
        self._loop_flags[anim_name] = loop_setting
        if frames_data and not any('frame_index' in frame_data for frame_data in frames_data):
            self._animations_without_frame_index.add(anim_name)

        self.log.debug("Processing animation '%s' with %s frame(s)", anim_name, len(frames_data))
        self._log_animation_metadata(anim_data, anim_name)

        for frame_idx, frame_data in enumerate(frame_tables_in_load_order(frames_data)):
            frame = self._create_toml_frame(
                frame_data, frame_idx, color_map, frame_interval, animation_name=anim_name
            )
            if frame:
                frames.append(frame)
            yield ONE_PIECE

        if frames:
            self.log.debug("Animation '%s' loaded with %s frame(s)", anim_name, len(frames))
        else:
            self.log.debug("Animation '%s' has no valid frames", anim_name)

    def _log_animation_metadata(self: Self, anim_data: dict[str, Any], anim_name: str) -> None:
        """Log animation metadata for debugging."""
        self.log.debug("  Animation '%s' metadata:", anim_name)
        for key, value in anim_data.items():
            if key != 'frame':  # Don't show the frame array
                self.log.debug('    %s: %s', key, value)

    def _create_toml_frame(
        self: Self,
        frame_data: dict[str, Any],
        frame_idx: int,
        color_map: dict[str, tuple[int, ...]],
        frame_interval: float = 0.5,
        animation_name: str = 'default',
    ) -> SpriteFrame | None:
        """Create a SpriteFrame from TOML frame data: its plan, then the frame built from it.

        One slice of work (``compile_file_in_slices``): the plan (text to rows, colors and
        pixels) and the frame (its image, one array write) are one piece, so a slice's cost is
        what it was when the frame was built in one step.

        animation_name names the frame in pixel-row repair reports.

        Returns:
            SpriteFrame: The result, or None for a frame with nothing to draw.

        """
        plan = self._plan_toml_frame(
            frame_data, frame_idx, color_map, frame_interval, animation_name=animation_name
        )
        if plan is None:
            return None
        return frame_from_plan(plan=plan, color_map=color_map)

    def _plan_toml_frame(
        self: Self,
        frame_data: dict[str, Any],
        frame_idx: int,
        color_map: dict[str, tuple[int, ...]],
        frame_interval: float = 0.5,
        animation_name: str = 'default',
    ) -> FramePlan | None:
        """Plan a frame from TOML frame data.

        animation_name names the frame in pixel-row repair reports.

        Returns:
            FramePlan: The plan, or None for a frame with nothing to draw.

        """
        frame_index = frame_data.get('frame_index', frame_idx)
        self.log.debug('  Processing frame %s (data index %s)', frame_index, frame_idx)

        pixel_data = frame_data.get('pixels', '')
        # The one pixel-row rule, shared with static sprites (normalize_pixel_rows)
        normalized = normalize_pixel_rows(pixel_data, color_map.keys())
        if not normalized.rows:
            self.log.debug('    Skipping empty frame %s', frame_index)
            return None
        self._record_pixel_row_repairs(f'{animation_name} frame {frame_index}', normalized.repairs)

        # Check for per-frame frame_interval, otherwise use global frame_interval
        frame_duration = frame_data.get('frame_interval', frame_interval)
        if 'frame_interval' in frame_data:
            self.log.debug('    Using per-frame frame_interval: %s', frame_duration)
        else:
            self.log.debug('    Using global frame_interval: %s', frame_duration)

        # Parse optional per-frame hitbox from [animation.frame.hitbox]
        frame_hitbox = AnimatedSprite._parse_hitbox_data(frame_data.get('hitbox'))

        plan = AnimatedSprite._frame_plan(
            normalized=normalized,
            color_map=color_map,
            duration=frame_duration,
            hitbox=frame_hitbox,
        )
        self._log_frame_debug_info(frame_index, list(normalized.rows), frame_data)
        return plan

    @staticmethod
    def _rows_to_keep(*, normalized: NormalizedPixelRows) -> tuple[str, ...] | None:
        """Return the loaded rows a save may write back: only rows the load did not repair.

        A repaired block's rows hold padding glyphs no palette defines, so its frame is
        written from its colors instead.

        Args:
            normalized: The frame's rows as normalize_pixel_rows gave them.

        Returns:
            The rows, or None when the load repaired them.

        """
        if normalized.repairs:
            return None
        return normalized.rows

    def _record_pixel_row_repairs(self: Self, label: str, repairs: tuple[str, ...]) -> None:
        """Keep a block's pixel-row repairs and log them in one warning.

        Args:
            label: Names the block: 'sprite', '<namespace> frame <frame_index>' or 'palette'.
            repairs: What normalize_pixel_rows (or palette_key_problems) reported; may be empty.

        """
        if not repairs:
            return
        self.pixel_row_repairs.extend(f'{label}: {repair}' for repair in repairs)
        self.log.warning(
            '%s: pixel rows repaired: %s',
            self._pixel_rows_source,
            '; '.join(f'{label}: {repair}' for repair in repairs),
        )

    @staticmethod
    def _parse_hitbox_data(
        hitbox_data: dict[str, int] | None,
    ) -> pygame.Rect | None:
        """Parse a hitbox dict from TOML data into a pygame.Rect.

        Args:
            hitbox_data: Dict with offset_x, offset_y, width, height keys, or None.

        Returns:
            A pygame.Rect if hitbox_data is not None, otherwise None.
        """
        if hitbox_data is None:
            return None
        return pygame.Rect(
            hitbox_data.get('offset_x', 0),
            hitbox_data.get('offset_y', 0),
            hitbox_data.get('width', 0),
            hitbox_data.get('height', 0),
        )

    def _log_frame_debug_info(
        self: Self,
        frame_index: int,
        pixel_lines: list[str],
        frame_data: dict[str, Any],
    ) -> None:
        """Log debug information for a frame."""
        # The frame's size, never its rows: pytest keeps every record, and a row per record
        # held about 300 MiB at the zombies peak, as the bug record
        # bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md says
        self.log.debug(
            '    Frame %s loaded: %s pixel rows, the longest %s pixels',
            frame_index,
            len(pixel_lines),
            max((len(line) for line in pixel_lines), default=0),
        )

        self.log.debug('    Frame %s metadata:', frame_index)
        for key, value in frame_data.items():
            if key != 'pixels':  # Don't repeat the pixel data
                self.log.debug('      %s: %s', key, value)

    def _log_toml_load_results(self: Self) -> None:
        """Log the results of TOML loading."""
        if self._animations:
            self.log.debug('TOML load complete: %s animation(s) loaded', len(self._animations))
            for anim_name, frames in self._animations.items():
                self.log.debug("  Animation '%s': %s frame(s)", anim_name, len(frames))
        else:
            self.log.debug('TOML load complete: No animations loaded')

    @override
    def save(
        self: Self,
        filename: str,
        file_format: str = DEFAULT_FILE_FORMAT,
        *,
        version: int = CURRENT_SPRITE_FORMAT_VERSION,
    ) -> None:
        """Save animated sprite to a file, in the current format version or in ``version``.

        Currently only supports TOML format. To add new formats:
        1. Add format detection in glitchygames.sprites.file_format.detect_file_format()
        2. Add save logic here (e.g., _save_json(), _save_xml())
        3. Add load methods in load()
        4. Update tests
        See LOADER_README.md for detailed implementation guide.

        An existing file is saved over (its comments, blank lines and order kept); one the save
        cannot edit without losing comments is refused with ``sprite_toml.SaveOverRefusedError``
        (a ValueError) naming it, and left as it was. A new file keeps the comments of the text
        the sprite was loaded from (the owner, 2026-11-25); when that text cannot be edited
        without losing them, the new file is written without them and a warning says so (the
        source file still has them, and a new file is the way out of a refused save).

        Raises:
            ValueError: If the file format is not supported.

        """
        if file_format != 'toml':
            raise ValueError(ERR_UNSUPPORTED_FORMAT.format(file_format))
        if self._still_form_gives_this_sprite_back():
            self.log.info('A still picture: saving in the static sprite format')
        # A save over an existing file edits its text, so its comments survive (the owner,
        # 2026-11-25: "We should retain comments in our writes")
        destination = Path(filename)
        text_saved_over = sprite_toml.text_to_save_over(path=destination)
        if text_saved_over is None:
            text = self._new_file_text_with_loaded_comments(filename=filename, version=version)
        else:
            text = self.to_text(
                original_text=text_saved_over, original_name=filename, version=version
            )
        # Whole or nothing: a stopped save leaves the earlier file
        # (bugs/2026-11-21-sprite-saves-are-not-atomic.md)
        write_text_whole(destination=destination, text=text)

    def _new_file_text_with_loaded_comments(
        self: Self, *, filename: str, version: int = CURRENT_SPRITE_FORMAT_VERSION
    ) -> str:
        """Return the text of a new file: the loaded text's, changed only where the sprite differs.

        Args:
            filename: The new file, named in the warning when the comments cannot be kept.
            version: The format version written.

        Returns:
            The text; a sprite never loaded, or whose text the save cannot edit, gets the
            engine's layout.

        """
        try:
            return self.to_text(
                original_text=self._loaded_text,
                original_name='the text the sprite was loaded from',
                version=version,
            )
        except sprite_toml.SaveOverRefusedError as error:
            self.log.warning('%s: comments were not carried over: %s', filename, error)
            return self.to_text(version=version)

    def get_total_frame_count(self: Self) -> int:
        """Get the total number of frames across all animations.

        Returns:
            Total frame count across all animations. Returns 0 if no animations exist.

        """
        total_frames = 0
        for frames in self._animations.values():
            total_frames += len(frames)
        return total_frames

    def is_static_sprite(self: Self) -> bool:
        """Check if this sprite is static (has exactly 1 frame total).

        A static sprite has a single frame across all animations.
        This is determined by frame count, not by file format.

        Returns:
            True if sprite has exactly 1 frame, False otherwise

        """
        return self.get_total_frame_count() == 1

    def _still_form_gives_this_sprite_back(self: Self) -> bool:
        """Whether loading the still form (pixels in ``[sprite]``) would give this sprite back.

        The one place a save decides between the still form and ``[[animation]]`` tables. The
        still form holds one frame's pixels and one hitbox: its load names the animation after
        the sprite, shows the frame for STILL_PICTURE_DURATION and sets no loop flag, so a
        sprite holding anything else there would lose it
        (bugs/2026-12-16-a-one-frame-sprite-lost-its-name-and-duration-on-save.md).

        Returns:
            bool: True for one animation of one frame that holds nothing the still form can't.

        """
        if len(self._animations) != 1:
            return False
        ((animation_name, frames),) = self._animations.items()
        if len(frames) != 1:
            return False
        frame = frames[0]
        return (
            animation_name in {self.name, self.unchosen_animation_name}
            and frame.duration == STILL_PICTURE_DURATION
            and animation_name not in self._loop_flags
            and animation_name not in self._animation_frame_intervals
            and not self._has_two_different_hitboxes(frame=frame)
        )

    def _has_two_different_hitboxes(self: Self, *, frame: SpriteFrame) -> bool:
        """Whether the frame's own hitbox differs from the sprite's (the still form has one).

        Returns:
            bool: True when both are set and differ.

        """
        return (
            self._default_hitbox is not None
            and frame.has_explicit_hitbox
            and frame.hitbox != self._default_hitbox
        )

    def _get_effective_static_hitbox(
        self: Self,
        frame: SpriteFrame | None,
    ) -> dict[str, int] | None:
        """Get the effective hitbox dict for a static (single-frame) sprite save.

        For static sprites, uses the sprite-level default hitbox, or promotes
        the frame's explicit hitbox if no default is set (no frame: the empty sprite).

        Returns:
            A hitbox dict with offset_x, offset_y, width, height, or None.
        """
        effective_hitbox = self._default_hitbox
        if effective_hitbox is None and frame is not None and frame.has_explicit_hitbox:
            effective_hitbox = frame.hitbox
        if effective_hitbox is None:
            return None
        return {
            'offset_x': effective_hitbox.x,
            'offset_y': effective_hitbox.y,
            'width': effective_hitbox.width,
            'height': effective_hitbox.height,
        }

    def to_text(
        self: Self,
        *,
        original_text: str | None = None,
        original_name: str = 'the original sprite text',
        version: int = CURRENT_SPRITE_FORMAT_VERSION,
    ) -> str:
        """Write the sprite as the text of a sprite file.

        The one path a sprite is written by, as ``load_text`` is the one it loads by: ``save``
        writes this text to its file, and ``sprite_to_text(sprite=...)`` (the interface in
        ``sprite_text``, beside ``sprite_from_text``) returns it. A still picture (one animation
        of one frame, holding nothing the still form would lose: a chosen animation name, another
        duration than 0.5 s, a loop flag) is written in the static layout (pixels in
        ``[sprite]``); anything else with its ``[[animation]]`` tables. Either way the
        transitions follow, and then the game's own top-level tables the sprite was loaded with
        (Drawing Fire's ``[swatches]``), unchanged.

        Args:
            original_text: The text of the file this text replaces (``save`` passes the file's
                when it exists): the sprite is saved over it, keeping its comments, blank lines
                and order (``sprite_toml.write_sprite_toml``). None writes a new file.
            original_name: The file ``original_text`` came from, named if the save over it is
                refused (``sprite_toml.SaveOverRefusedError``: it would lose its comments).
            version: The format version to write: only the current one (version 2: the key
                declared at alpha 0, a visible opaque magenta with its own glyph, and always
                ``color_budget`` and ``color_palette``).

        Returns:
            The sprite file's TOML text.

        """
        # Which frames keep their loaded rows is decided once per save: the color map and the
        # rows both follow it
        kept_rows = self._kept_rows_by_frame()
        # No frames at all is the empty sprite, written in the static layout with empty pixels
        if self._still_form_gives_this_sprite_back() or not self._animations:
            data = self._static_document(kept_rows=kept_rows)
        else:
            data = self._animated_document(kept_rows=kept_rows)
        if self.transition_data:
            data['transition'] = self.transition_data
        data.update(self._game_tables)
        # The document is in the current version's terms already: the writer takes it as written
        current_header = make_header(kind=SPRITE_FILE_KIND, version=CURRENT_SPRITE_FORMAT_VERSION)
        data = {HEADER_TABLE: current_header, **data}
        return write_sprite_toml(
            data=data, original_text=original_text, original_name=original_name, version=version
        )

    def _color_keys_section(self: Self) -> dict[str, str]:
        """Return the [sprite] color keys a save writes: always both.

        A missing one is written as what an unmarked sprite means (``"Modern"``,
        ``"32-bit RGBA"``; plans/2026-11-25-sprite-cleanup.md, 3b).

        Returns:
            The keys and values, in the order they are written.

        """
        return {
            'color_budget': self.color_budget or sprite_toml.DEFAULT_COLOR_BUDGET,
            'color_palette': self.color_palette or sprite_toml.DEFAULT_COLOR_PALETTE,
        }

    def _static_document(
        self: Self,
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> dict[str, Any]:
        """Build the single frame's document in the static layout (no frame: empty pixels).

        Args:
            kept_rows: The frames that keep their loaded rows (_kept_rows_by_frame).

        Returns:
            The document's ``[sprite]`` (pixels in it) and ``[colors]``.

        """
        # The single frame of the single animation, or none: the empty sprite
        frame = next(iter(self._animations.values()))[0] if self._animations else None

        # Build color map for the single frame
        color_map = self._build_toml_color_map(kept_rows=kept_rows)

        # The same rows an animated save writes for a frame: its loaded rows while unchanged,
        # else each pixel by its color
        pixel_rows = (
            []
            if frame is None
            else self._frame_pixel_rows(frame=frame, color_map=color_map, kept_rows=kept_rows)
        )

        sprite_section: dict[str, Any] = {'name': self.name}
        if self.description:
            sprite_section['description'] = self.description
        if self.tags:
            sprite_section[TAGS_KEY] = list(self.tags)
        if self.frame_anchor is not FrameAnchor.NONE:
            sprite_section['frame_anchor'] = self.frame_anchor.value
        sprite_section.update(self._color_keys_section())
        # Every row ends in a line break, as a loaded sprite's pixels do (toml_pixel_block writes
        # the text as given)
        sprite_section['pixels'] = '\n'.join(pixel_rows) + '\n'
        hitbox_data = self._get_effective_static_hitbox(frame)
        if hitbox_data is not None:
            sprite_section['hitbox'] = hitbox_data
        return {
            'sprite': sprite_section,
            'colors': self._saved_color_definitions(color_map=color_map),
        }

    def _colors_in_saved_order(
        self: Self,
        colors: dict[str, dict[str, int]],
    ) -> dict[str, dict[str, int]]:
        """Order color definitions as the sprite's file had them, new colors last.

        Uses the original color order when there is one, to preserve the file format.

        Returns:
            The same definitions, in the order they are written.

        """
        if not self._color_order:
            return colors
        ordered = {char: colors[char] for char in self._color_order if char in colors}
        ordered.update({char: color for char, color in colors.items() if char not in ordered})
        return ordered

    def _animated_document(
        self: Self,
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> dict[str, Any]:
        """Build the animated sprite's document.

        This is the main TOML save method for animated sprites. To add new formats:
        1. Create similar methods like _save_json(), _save_xml()
        2. Add format detection in glitchygames.sprites.file_format.detect_file_format()
        3. Add save logic in save() method
        4. Update tests
        See LOADER_README.md for detailed implementation guide.

        Args:
            kept_rows: The frames that keep their loaded rows (_kept_rows_by_frame).

        Returns:
            The document's ``[sprite]``, ``[colors]`` and ``[[animation]]`` tables.

        """
        color_map = self._build_toml_color_map(kept_rows=kept_rows)
        return self._build_toml_data_structure(color_map, kept_rows=kept_rows)

    def _build_toml_color_map(
        self: Self,
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> dict[tuple[int, ...], str]:
        """Build color map for TOML format.

        This method creates a mapping from RGB/RGBA colors to characters for TOML format.
        If the sprite was loaded from a TOML file, it preserves the original character assignments.
        To add new formats, create similar methods like _build_json_color_map(),
        _build_xml_color_map()
        See LOADER_README.md for detailed implementation guide.

        Only the frames written by color are given glyphs (and only their magenta adds the
        transparency key): a frame in ``kept_rows`` keeps its loaded rows, whose glyphs the
        palette already defines.

        Args:
            kept_rows: The frames that keep their loaded rows (_kept_rows_by_frame).

        Returns:
            dict: The result.

        Raises:
            ValueError: If there are too many unique colors to map to characters.

        """
        color_map: dict[tuple[int, ...], str] = {}
        frames_written_by_color = [
            frame
            for frames in self._animations.values()
            for frame in frames
            if frame not in kept_rows
        ]
        universal_chars = sprite_glyphs()
        char_index = 0

        # If we have an original color map from loading, build reverse mapping (color -> char)
        original_color_to_char, used_chars = self._build_reverse_color_map()

        # Whether a color other than the key has an alpha below 255: then every color is
        # looked up as RGBA, else as RGB
        sprite_needs_alpha = self._sprite_uses_per_pixel_alpha()

        # The key (writes_as_transparency_key) takes the block glyph, declared whether or not a
        # pixel uses it; new colors never take it (it is outside SPRITE_GLYPHS too). No loaded
        # palette gives the block glyph to another color: the loader moves such a color to a free
        # glyph, and the schema refuses a file where it cannot
        key_glyph = TRANSPARENCY_KEY_GLYPH
        color_map[TRANSPARENCY_KEY_COLOR] = key_glyph
        used_chars.add(key_glyph)

        # Only frames written by color need glyphs: an unchanged frame keeps its loaded rows.
        # A color the palette already has keeps its glyph; a new color takes the first unused
        # glyph in list order, the most-used new colors first (ties in first-seen order), so the
        # busiest parts of a new sprite get the most readable glyphs.
        pixel_counts: Counter[tuple[int, ...]] = Counter(
            normalize_pixel_for_color_map(pixel, needs_alpha=sprite_needs_alpha)
            for frame in frames_written_by_color
            for pixel in frame.get_pixel_data()
        )
        for color_tuple, _count in pixel_counts.most_common():
            if color_tuple in color_map:
                continue

            # First try to use original character assignment
            if color_tuple in original_color_to_char:
                color_map[color_tuple] = original_color_to_char[color_tuple]
                continue

            # New color - assign next available character
            # Skip characters already used in original map
            while char_index < len(universal_chars) and universal_chars[char_index] in used_chars:
                char_index += 1
            if char_index >= len(universal_chars):
                raise ValueError(ERR_TOO_MANY_COLORS.format(len(universal_chars)))
            char = universal_chars[char_index]
            color_map[color_tuple] = char
            used_chars.add(char)
            char_index += 1

        return color_map

    def _kept_rows_by_frame(
        self: Self,
    ) -> dict[SpriteFrame, tuple[str, ...]]:
        """Return the frames whose loaded rows a save writes back, each with its rows.

        Returns:
            Each frame that keeps its loaded rows (see _rows_kept_from_load) and the rows; every
            other frame is written by color.

        """
        kept_rows: dict[SpriteFrame, tuple[str, ...]] = {}
        for frames in self._animations.values():
            for frame in frames:
                rows = self._rows_kept_from_load(frame=frame)
                if rows is not None:
                    kept_rows[frame] = rows
        return kept_rows

    def _build_reverse_color_map(
        self: Self,
    ) -> tuple[dict[tuple[int, ...], str], set[str]]:
        """Build reverse mapping from colors to characters using original color map.

        Returns:
            Tuple of (original_color_to_char dict, used_chars set).

        """
        original_color_to_char: dict[tuple[int, ...], str] = {}
        used_chars: set[str] = set()
        if not self._color_map:
            return original_color_to_char, used_chars

        # Two glyphs may share a color (slime-jump's B and D): a pixel written by its color
        # takes the first in file order, so setdefault never lets a later glyph replace it
        for char, color in self._color_map.items():
            used_chars.add(char)
            # Normalize color to match how we'll look it up (normalize_pixel_for_color_map)
            if writes_as_transparency_key(color):
                # The key (build_color_map loads every opaque magenta entry as it)
                original_color_to_char.setdefault(TRANSPARENCY_KEY_COLOR, char)
            elif len(color) == RGBA_COMPONENT_COUNT:
                # A loaded RGBA color is translucent (build_color_map makes alpha = 255 a plain
                # RGB color, BUGS.md #200 item 4), translucent magenta too: only its own key
                original_color_to_char.setdefault(color, char)
            else:
                original_color_to_char.setdefault(color, char)
                # Also allow RGBA version with alpha=255
                original_color_to_char.setdefault((color[0], color[1], color[2], 255), char)

        return original_color_to_char, used_chars

    def _sprite_uses_per_pixel_alpha(
        self: Self,
    ) -> bool:
        """Check if any pixel in the sprite has actual per-pixel alpha (alpha < 255).

        The transparency key is not counted: every form of it takes the key's glyph whatever the
        mode. Used to decide whether the save pipeline looks colors up as RGBA or RGB.

        Returns:
            True if any pixel but the key has alpha in the range 0-254.
        """
        return any(
            len(pixel) == RGBA_COMPONENT_COUNT
            and pixel[3] != MAX_COLOR_CHANNEL_VALUE
            and not writes_as_transparency_key(pixel)
            for frames in self._animations.values()
            for frame in frames
            for pixel in frame.get_pixel_data()
        )

    def _saved_color_definitions(
        self: Self,
        *,
        color_map: dict[tuple[int, ...], str],
    ) -> dict[str, dict[str, int]]:
        """Build the [colors] table a save writes: the remembered palette, then new colors.

        Every entry of the loaded palette is written as loaded, whether a pixel uses it or
        not; a glyph ``color_map`` gave a color the palette doesn't have follows. A sprite
        built in code has no remembered palette: its colors are ``color_map``'s alone.

        In version 2 the key is ``TRANSPARENCY_KEY_GLYPH`` alone (declared whether or not a pixel
        uses it): a remembered palette glyph that loaded as the key (an old file's ``.``) is not
        written, and the frames that used it are written by color (``_rows_kept_from_load``).

        Args:
            color_map: The colors the frames written by color use, each with its glyph.

        Returns:
            Glyph to color definition, in the order they are written.

        """
        definitions = {
            glyph: AnimatedSprite._color_definition(color=color)
            for glyph, color in self._color_map.items()
            if not (color == TRANSPARENCY_KEY_COLOR and glyph != TRANSPARENCY_KEY_GLYPH)
        }
        for color, glyph in color_map.items():
            definitions.setdefault(glyph, AnimatedSprite._color_definition(color=color))
        return self._colors_in_saved_order(definitions)

    def _build_toml_data_structure(
        self: Self,
        color_map: dict[tuple[int, ...], str],
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> dict[str, Any]:
        """Build TOML data structure.

        Returns:
            dict: The result.

        """
        sprite_section: dict[str, Any] = {'name': self.name}
        if self.description:
            sprite_section['description'] = self.description
        if self.tags:
            sprite_section[TAGS_KEY] = list(self.tags)
        if self.frame_anchor is not FrameAnchor.NONE:
            sprite_section['frame_anchor'] = self.frame_anchor.value
        sprite_section.update(self._color_keys_section())

        # Write the sprite-level hitbox only when one was defined (loaded or set); without
        # one, collision uses the visible pixels, which a written hitbox would freeze
        if self._default_hitbox is not None:
            sprite_section['hitbox'] = {
                'offset_x': self._default_hitbox.x,
                'offset_y': self._default_hitbox.y,
                'width': self._default_hitbox.width,
                'height': self._default_hitbox.height,
            }

        data: dict[str, Any] = {
            'sprite': sprite_section,
            'colors': {},
            'animation': [],
        }

        data['colors'] = self._saved_color_definitions(color_map=color_map)

        # Add animations
        for anim_name, frames in self._animations.items():
            data['animation'].append(
                self._build_toml_animation_entry(anim_name, frames, color_map, kept_rows=kept_rows)
            )
            self.log.debug("Serializing animation '%s' with %s frames", anim_name, len(frames))

        return data

    def _build_toml_animation_entry(
        self: Self,
        animation_name: str,
        frames: list[SpriteFrame],
        color_map: dict[tuple[int, ...], str],
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> dict[str, Any]:
        """Build one [[animation]] entry with its timing and frames.

        Returns:
            dict: The animation's namespace, frame_interval, loop and frame list. Only frames
            whose duration differs from the animation's frame_interval carry their own.

        """
        animation_frame_interval = self._animation_frame_interval_for_save(animation_name)
        animation_frames = self._create_toml_animation_frames(
            frames, color_map, kept_rows=kept_rows
        )
        written_without_frame_index = animation_name in self._animations_without_frame_index
        for frame, frame_data in zip(frames, animation_frames, strict=True):
            frame_data['namespace'] = animation_name
            if written_without_frame_index:
                # Frames are written in list order, which is the order the loader plays them in
                del frame_data['frame_index']
            if frame.duration != animation_frame_interval:
                frame_data['frame_interval'] = frame.duration
        return {
            'namespace': animation_name,
            'frame_interval': animation_frame_interval,
            'loop': self._animation_loop_for_save(animation_name),
            'frame': animation_frames,
        }

    def _animation_loop_for_save(self: Self, animation_name: str) -> bool:
        """Return the [[animation]] loop to write for an animation.

        A sprite opened with one frame that has more now loops: one frame's loop = false says only
        that a still picture stands still, not that an animation plays once. Otherwise, an
        animation's loop flag when it has one. Without one, a sprite of one frame (a still picture
        that was renamed, say) is written as it loops now: a still's load sets no flag and does not
        loop, and a save must not change that. Any other sprite's is written as looping, as it
        always was: is_looping is one flag for the whole sprite and says nothing of each of its
        animations.

        Returns:
            bool: Whether the animation loops.

        """
        has_one_frame = self.get_total_frame_count() == 1
        if self.was_one_frame and not has_one_frame:
            return True
        loop_flag = self._loop_flags.get(animation_name)
        if loop_flag is not None:
            return loop_flag
        if not has_one_frame:
            return True
        return self._is_looping if self.looping_to_save is None else self.looping_to_save

    def _animation_frame_interval_for_save(self: Self, animation_name: str) -> float:
        """Return the [[animation]] frame_interval to write for an animation.

        The value loaded from TOML when there is one. Otherwise (an animation built in code
        or in Bitmappy) the most common frame duration, the first frame's on a tie, so as few
        frames as possible need a per-frame override; 0.5 (the loader's default) with no
        frames.

        Returns:
            float: The animation's frame_interval in seconds.

        """
        loaded_frame_interval = self._animation_frame_intervals.get(animation_name)
        if loaded_frame_interval is not None:
            return loaded_frame_interval
        durations = [frame.duration for frame in self._animations.get(animation_name, [])]
        if not durations:
            return 0.5
        return max(durations, key=durations.count)

    def _create_toml_animation_frames(
        self: Self,
        frames: list[SpriteFrame],
        color_map: dict[tuple[int, ...], str],
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> list[dict[str, Any]]:
        """Create TOML animation frames.

        Returns:
            list: The result.

        """
        animation_frames: list[dict[str, Any]] = []
        for i, frame in enumerate(frames):
            frame_data = self._create_toml_frame_data(frame, i, color_map, kept_rows=kept_rows)
            animation_frames.append(frame_data)
        return animation_frames

    def _create_toml_frame_data(
        self: Self,
        frame: SpriteFrame,
        frame_index: int,
        color_map: dict[tuple[int, ...], str],
        *,
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> dict[str, Any]:
        """Create TOML frame data.

        Returns:
            dict: The result.

        """
        pixel_chars = self._frame_pixel_rows(frame=frame, color_map=color_map, kept_rows=kept_rows)
        frame_data: dict[str, Any] = {
            'frame_index': frame_index,
            # Every row ends in a line break, as a loaded sprite's pixels do
            'pixels': '\n'.join(pixel_chars) + '\n',
        }

        # Write a per-frame hitbox only when the frame has an explicit one (never the
        # visible-pixel fallback)
        if frame.has_explicit_hitbox:
            hitbox = frame.hitbox
            frame_data['hitbox'] = {
                'offset_x': hitbox.x,
                'offset_y': hitbox.y,
                'width': hitbox.width,
                'height': hitbox.height,
            }

        return frame_data

    @staticmethod
    def _frame_pixel_rows(
        *,
        frame: SpriteFrame,
        color_map: dict[tuple[int, ...], str],
        kept_rows: dict[SpriteFrame, tuple[str, ...]],
    ) -> list[str]:
        """Return the pixel rows a save writes for one frame.

        A frame unchanged since it was loaded keeps its loaded rows, glyph for glyph; any other
        frame is written pixel by pixel, each with its color's glyph in ``color_map`` (the
        first remembered glyph of that color, or a new one).

        Args:
            frame: The frame to write.
            color_map: The colors the frames written by color use, each with its glyph.
            kept_rows: The frames that keep their loaded rows (_kept_rows_by_frame).

        Returns:
            One string per row.

        """
        rows = kept_rows.get(frame)
        if rows is not None:
            return list(rows)
        width, height = frame.get_size()
        return AnimatedSprite._convert_pixels_to_toml_chars(
            frame.get_pixel_data(), width, height, color_map
        )

    def _rows_kept_from_load(self: Self, *, frame: SpriteFrame) -> tuple[str, ...] | None:
        """Return the frame's loaded rows if its pixels are still what they decode to.

        Comparing the pixels, rather than tracking edits, holds however the pixels changed:
        Bitmappy writes ``frame.pixels`` in place while dragging, sets them through
        ``set_pixel_data`` and resizes frames, none of which marks the frame. The rows decode
        with the remembered palette, as the load decoded them.

        Rows are kept only if this sprite's palette defines every glyph in them. A frame is the
        sprite's own data, so it can move into another sprite (``add_frame``) whose palette
        lacks its glyphs; an undefined glyph decodes as magenta, which a transparent pixel also
        is, so the pixel comparison alone would let such rows through (and a new color could
        then take the undefined glyph).

        Args:
            frame: The frame to check.

        Returns:
            The loaded rows, or None for a frame built in code, repaired on load, changed, or
            holding a glyph this sprite's palette doesn't define.

        """
        loaded_rows = frame.loaded_pixel_rows
        if loaded_rows is None:
            return None
        glyphs = set(''.join(loaded_rows))
        if not glyphs <= self._color_map.keys():
            return None
        # Version 2 writes the key with the block glyph alone: rows using another glyph that
        # loaded as the key (an old file's '.') are written by color
        if any(
            self._color_map[glyph] == TRANSPARENCY_KEY_COLOR and glyph != TRANSPARENCY_KEY_GLYPH
            for glyph in glyphs
        ):
            return None
        width, height = frame.get_size()
        if (len(loaded_rows[0]), len(loaded_rows)) != (width, height):
            return None
        loaded_pixels = extract_pixel_colors(list(loaded_rows), width, height, self._color_map)
        current_pixels = frame.get_pixel_data()
        if _as_written_pixels(pixels=current_pixels) != _as_written_pixels(pixels=loaded_pixels):
            return None
        return loaded_rows

    @staticmethod
    def _convert_pixels_to_toml_chars(
        pixels: Sequence[tuple[int, ...]],
        width: int,
        height: int,
        color_map: Mapping[tuple[int, ...], str],
    ) -> list[str]:
        """Convert pixels to TOML character representation.

        Returns:
            list: The result.

        """
        # Determine whether the color map expects RGBA or RGB tuples
        # If any key in the color_map has length 4, we assume alpha-aware mapping
        map_uses_alpha = (
            any(len(k) == RGBA_COMPONENT_COUNT for k in color_map) if color_map else False
        )
        # A frame holds few colors in many pixels: each distinct pixel's glyph is looked up once
        # (in first-seen order, so a color the map lacks fails on the pixel it always failed on)
        # and taken by pixel from there. Pixels past width * height are not written.
        place_count = width * height
        visible_pixels = list(map(tuple, pixels[:place_count]))
        glyph_of_pixel = {
            pixel: lookup_pixel_char(pixel, color_map, map_uses_alpha=map_uses_alpha)
            for pixel in dict.fromkeys(visible_pixels)
        }
        # A place no pixel reaches is a dot
        text = ''.join(map(glyph_of_pixel.__getitem__, visible_pixels)).ljust(place_count, '.')
        return [text[row * width : (row + 1) * width] for row in range(height)]

    @staticmethod
    def _color_definition(*, color: tuple[int, ...]) -> dict[str, int]:
        """Write one color as its [colors] entry.

        ``alpha`` is written only for a translucent color (0-254): an opaque color is red,
        green and blue alone, so a sprite saves the same with one frame or many (BUGS.md #200
        item 4). Version 2 writes the key with ``alpha = 0``, and a visible opaque magenta with
        ``alpha = 255``, so nobody reading the file takes it for the key.

        Args:
            color: The color, RGB or RGBA.

        Returns:
            The entry: red, green and blue, and alpha when translucent.

        """
        if tuple(color) == TRANSPARENCY_KEY_COLOR:
            return dict(sprite_toml.TRANSPARENCY_KEY_ENTRY)
        if is_transparency_key_form(color):
            # Opaque magenta is a visible color: written with alpha = 255, so nobody reading the
            # file takes it for the key
            red, green, blue = MAGENTA_TRANSPARENCY_KEY
            return {'red': red, 'green': green, 'blue': blue, 'alpha': MAX_COLOR_CHANNEL_VALUE}
        if len(color) == RGBA_COMPONENT_COUNT and color[3] != MAX_COLOR_CHANNEL_VALUE:
            red, green, blue, alpha = color
            return {'red': red, 'green': green, 'blue': blue, 'alpha': alpha}
        red, green, blue = color[:3]
        return {'red': red, 'green': green, 'blue': blue}

    @staticmethod
    def _write_toml_alpha(
        f: IO[str],
        data: dict[str, Any],
        *,
        preserve_trailing_newline: bool = False,
    ) -> None:
        """Write TOML alpha section if needed."""
        if 'alpha' in data:
            f.write('[alpha]\n')
            f.write(f'blending = {str(data["alpha"]["blending"]).lower()}\n')
            if not preserve_trailing_newline:
                f.write('\n')

    @override
    def update(self: Self, dt: float = 0.016) -> None:
        """Update animation timing."""
        if not self._is_playing or not self.frame_manager.current_animation:
            return

        if self.frame_manager.current_animation not in self._animations:
            return

        frames = self._animations[self.frame_manager.current_animation]
        if not frames:
            # No frames available, stop animation
            self._is_playing = False
            return

        # Update frame timer
        self._frame_timer += dt

        # Use the current frame's duration for timing
        # Ensure current frame index is within bounds
        if self.frame_manager.current_frame >= len(frames):
            self.frame_manager.current_frame = max(0, len(frames) - 1)

        self.frame_manager.current_frame = max(self.frame_manager.current_frame, 0)

        current_frame = frames[self.frame_manager.current_frame]
        frame_interval = current_frame.duration

        if self._frame_timer >= frame_interval:
            self._advance_frame(frames)
            self._update_surface_and_mark_dirty()
            # The dump hashes the frame's pixels or copies its image: skip it unless it is logged
            if self.log.isEnabledFor(logging.DEBUG):
                self._debug_frame_info(frames)

    def _advance_frame(self: Self, frames: list[SpriteFrame]) -> None:
        """Advance to the next frame in the animation."""
        old_frame = self.frame_manager.current_frame
        self._frame_timer = 0.0
        self.frame_manager.current_frame += 1

        # Log only on frame transitions. Every playing sprite advances several times a second,
        # so the arguments are read only when DEBUG is on.
        debug_enabled = self.log.isEnabledFor(logging.DEBUG)
        if debug_enabled:
            self.log.debug('Frame advance: %s -> %s', old_frame, self.frame_manager.current_frame)
            if old_frame == 0 and self.frame_manager.current_frame == 1:
                self.log.debug('FIRST FRAME ADVANCE: 0 -> 1')

        # Check if we've reached the end
        if self.frame_manager.current_frame >= len(frames):
            if self._is_looping:
                self.frame_manager.current_frame = 0
                if debug_enabled:
                    self.log.debug('Looping back to frame 0 (total frames: %s)', len(frames))
            else:
                self.frame_manager.current_frame = len(frames) - 1
                self._is_playing = False
                if debug_enabled:
                    self.log.debug(
                        'Animation ended, stopped at frame %s',
                        self.frame_manager.current_frame,
                    )

    def _debug_frame_info(self: Self, frames: list[SpriteFrame]) -> None:
        """Debug frame information for development."""
        if (
            not self.frame_manager.current_animation
            or self.frame_manager.current_animation not in self._animations
        ):
            self.log.debug(
                "ANIMATION FRAME DUMP: animation '%s' not found or no animation",
                self.frame_manager.current_animation,
            )
            return

        if self.frame_manager.current_frame >= len(frames):
            self.log.debug(
                'ANIMATION FRAME DUMP: frame_index %s out of range for %s frames',
                self.frame_manager.current_frame,
                len(frames),
            )
            return

        frame = frames[self.frame_manager.current_frame]
        # The frame's image size: SpriteFrame has no `surface`, so the old has_surface was always
        # False (BUGS.md #178 item 20)
        self.log.debug(
            "ANIMATION FRAME DUMP: animation='%s', frame_index=%s, frame=%s, image_size=%s",
            self.frame_manager.current_animation,
            self.frame_manager.current_frame,
            frame,
            frame.read_only_image.get_size(),
        )

        self._debug_frame_pixel_data(frame)

    def _debug_frame_pixel_data(self: Self, frame: SpriteFrame) -> None:
        """Debug pixel data for a frame (any object with an image or pixels will do)."""
        # Read without copying (a SpriteFrame's pixels copy on a public read)
        pixels = getattr(frame, 'read_only_pixels', None)
        if pixels:
            # A hash of the frame's pixels, one pixel at a time: never the whole frame as one
            # string (tens of kilobytes per frame advance for a 64-pixel square)
            digest = hashlib.sha256()
            for pixel in pixels:
                digest.update(str(pixel).encode())
            pixel_hash = digest.hexdigest()[:8]
            self.log.debug(
                '  Frame %s pixel hash: %s', self.frame_manager.current_frame, pixel_hash
            )
            self.log.debug('  Total pixels: %s', len(pixels))
        elif hasattr(frame, 'image'):
            self._debug_frame_image_data(frame)
        else:
            self.log.debug('  No pixel data available')

    def _debug_frame_image_data(self: Self, frame: SpriteFrame) -> None:
        """Debug image data for a frame."""
        try:
            pixel_array = pygame.surfarray.array3d(frame.read_only_image)
        except (ValueError, pygame.error) as e:
            self.log.debug('  Could not get pixel data from image: %s', e)
            return
        self.log.debug('  Image surface size: %s', frame.read_only_image.get_size())
        self.log.debug('  Pixel array shape: %s', pixel_array.shape)
        # Show a small sample of pixel data
        if pixel_array.size > 0:
            # array3d always returns a (width, height, 3) array
            sample_data = str(pixel_array[0, 0, :])
            self.log.debug('  Sample pixel data: %s', sample_data)

    def _update_surface_and_mark_dirty(self) -> None:
        """Update the sprite's surface and mark as dirty for efficient rendering."""
        if (
            not self.frame_manager.current_animation
            or self.frame_manager.current_animation not in self._animations
        ):
            return

        frames = self._animations[self.frame_manager.current_animation]
        if self.frame_manager.current_frame >= len(frames):
            return

        # Check if the frame shown actually changed
        current_frame = frames[self.frame_manager.current_frame]
        if self._last_drawn_frame is current_frame:
            return  # No change needed

        # Update the sprite's image: the unlit frame with the sprite's look (mirrored, tinted,
        # faded). A lit sprite is relit once, by the scene's lighting step before the repaint
        new_surface = self._frame_logic_image()
        self.image = new_surface

        # A new frame may differ in size: preserve the current position when updating rect
        old_center = self.rect.center
        self.rect = new_surface.get_rect()
        self.rect.center = old_center

        # Update frame tracking
        self._last_drawn_frame = current_frame

        # Mark as dirty for pygame's dirty sprite system; a sprite pinned at dirty 2 stays pinned
        mark_dirty_for_redraw(self)

        # Runs on every frame change of every playing sprite: read the arguments only for DEBUG
        if self.log.isEnabledFor(logging.DEBUG):
            self.log.debug(
                "Updated surface for frame %s of animation '%s'",
                self.frame_manager.current_frame,
                self.frame_manager.current_animation,
            )

    @override
    def update_nested_sprites(self: Self) -> None:
        """Update nested sprites (required by SpriteInterface)."""
        # AnimatedSprite doesn't have nested sprites, so this is a no-op

    def forget_frame_surfaces(self: Self, frame: SpriteFrame) -> None:
        """Drop one frame's cached surfaces (unlit, lit, tinted, mirrored), so it is drawn anew.

        For a frame whose pixels changed in place, or one taken out of the sprite.

        Args:
            frame: The frame.

        """
        # Unlit: the frame, or (frame, MIRRORED_CACHE_KEY); lit and tinted: (frame, ...)
        unlit_keys: list[object] = [
            key
            for key in self._surface_cache
            if key is frame
            or (isinstance(key, tuple) and cast('tuple[object, ...]', key)[0] is frame)
        ]
        for unlit_key in unlit_keys:
            del self._surface_cache[unlit_key]
        for lit_key in [key for key in self._lit_surface_cache if key[0] is frame]:
            del self._lit_surface_cache[lit_key]
        for tinted_key in [key for key in self._tinted_surface_cache if key[0] is frame]:
            del self._tinted_surface_cache[tinted_key]

    def clear_surface_cache(self: Self) -> None:
        """Clear the surface cache (unlit, lit and tinted frames, and mirrors) to free memory."""
        self._surface_cache.clear()
        self._lit_surface_cache.clear()
        self._tinted_surface_cache.clear()
        self.log.debug('Surface cache cleared')

    def _get_animation_data(self: Self) -> dict[str, dict[str, object]]:
        """Get animation data for AI training.

        Returns:
            dict: The animation data.

        """
        if not self._animations:
            return {}

        animation_data: dict[str, dict[str, object]] = {}
        for anim_name, frames in self._animations.items():
            animation_data[anim_name] = {
                'frames': len(frames),
                'frame_interval': 0.5,  # Default frame interval
                'loop': True,  # Default loop setting
            }

        return animation_data
