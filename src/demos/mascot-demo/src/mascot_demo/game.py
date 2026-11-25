"""The Mascot demo's scene: the Lucid Circuit owls to play with, one at a time.

Run it with the ``mascot-demo`` console script or ``python -m mascot_demo``.

Controls:

* Arrow keys, WASD or the numeric keypad move the owl in eight directions (two keys at once
  make a diagonal; keypad 7, 9, 1 and 3 are the diagonals on one key each). It
  plays ``walk_<direction>`` while it moves and ``idle_<direction>`` facing where it last went
  when it stops. Holding Space while moving plays ``fly_<direction>`` instead, and faster;
  holding Space alone hovers in place, playing ``fly_<direction>`` facing where it last went.
* 1 to 9 and 0 play the ten emotes (happy, laugh, love, surprised, confused, sad, angry, sleepy,
  thinking, idea), facing the viewer. An emote plays through once, then the owl returns to
  ``idle_<direction>``. Moving or Space cancels an emote, and an emote key pressed while a
  direction key or Space is held does nothing, so a held key never flickers an emote for one
  frame.
* F lights the floor light or leaves it unlit (graphics only: how the floor looks and the cost).
* L switches the forest's lighting mode: Off, A, B, then Off again (graphics only), and the label
  in the bottom right corner names it.
* C switches how the lamps' lit pixels combine into lights: per-pixel, per-patch, patch-average,
  then per-pixel again (graphics only), and the label above the lighting mode's names it.
* G lets the fireflies fly or makes them stand where they are (gameplay: recorded), and the label
  above the lamps' names it.
* Tab switches to the next owl in ``OWL_FILES`` (after the last, the first again), Shift+Tab to
  the previous one. The new owl takes over the position, facing and state (walking, flying,
  standing or the emote, which restarts).
* Esc (or Q) quits, as in every demo: the engine's own quit, not this scene's.

The owl stands in a forest clearing (``mascot_demo.forest``): 320x180 native pixels drawn at the
owl's scale, centered in the window, the backdrop, far trunks and floor behind, and the near
trunk, stump, ferns and leaves sharing one depth-sorted layer with the owl, so the owl walks in
front of a trunk below its foot and behind it above. Fireflies wander the clearing
(``mascot_demo.firefly``; ``--fireflies N``, default 6, each in a home area of its own, steering
toward targets drawn from its own named random stream: ``mascot_demo.flight``), their bodies and
halos glowing, each one's light throbbing over 1.6 seconds in 8 levels at a phase of its own, over
a low night ambient. ``--firefly-flight`` (default ``--no-firefly-flight``: standing, as before
flight, until flight's jitter is fixed) and the G key let them fly. Their flight is gameplay (their
sprites are recorded), the same in a run and its replay; the count and the flight are recorded
with the options. How much of the forest they light
is the lighting mode (``mascot_demo.lighting_modes``): Off (no lights; every forest piece
night-tinted), A (the owl, the fireflies and the near pieces lit, the far trunks night-tinted:
``LitPolicy.OPT_IN``) or B (every animated sprite but the backdrop lit, no tint:
``LitPolicy.ALL_ANIMATED``). ``--forest-lighting {off,a,b}`` (default b) chooses the starting mode
and L cycles it; a label in the bottom right corner names it. Graphics only: a mode changes
pixels, never a sprite's rect, visibility or place, so recordings never depend on it.
``Game.apply_lighting`` is the one place the mode is put on the scene. The owls are stored with
their shading baked in, so they look shaded twice until their unshaded re-export (the design's
section 6, decision 2). The ground under the fireflies shows their pools of light through the
floor light (``mascot_demo.floor_light``), cut once from the backdrop as far as their light
reaches from the clearing, always in the scene;
``--forest-floor-light {on,off}`` (default on) and the F key light it or leave it unlit, drawn as
the backdrop beneath it. Graphics only: turning it off changes how the floor looks and the cost,
never the game. ``--forest-light-pools {floor,off}`` (default floor) lights the floor light from
light pools, each light's pool cached by what the light is and drawn where it is
(``glitchygames.lighting.pools``), or, off, by its quantized light key like every other sprite;
graphics only too (``mascot_demo.lighting_modes``). The floor light's settings combine with the
mode: A and B light the floor light when it is on, Off never does, and neither changes the
other's setting.
Three lamps stand on the floor below the owl (``mascot_demo.lamps``: a candle, a lamp and an
ember), each lit by its own cast-light grid;
``--light-combine {per-pixel,per-patch,patch-average}`` (default per-patch) and the C key choose
how each grid's lit pixels become lights (``mascot_demo.light_combine``). Graphics only, like the
lighting mode: their lights join the fireflies' in A and B, and Off has none.

Every game object is a sprite: the owl on screen (``AnimatedSprite``, loaded from the TOML files in
``sprites/`` and drawn at an integer scale) and the lines of text, drawn by a font whose point
size follows the owl's scale (``FONT_POINTS_PER_SCALE_STEP``), never rendered at one size and
scaled. The default window is the largest 16:9 window that fits the screen (``FitScreen``), so
the whole window is on screen.

The owls' frames differ in size: each holds everything its owl draws in every frame (Byte's is
32x32, Wyrd's 50x48), with the owl's figure, its ``FIGURE_SIZE`` square, at the frame's center
(``mascot_demo_art.owl_sprite.OwlFrame``). So the demo places an owl by its frame's center: every
figure lands in the same place, its feet on the same ground line, and Tab never makes it jump.
The scale and the name's place follow the figure, the same for every owl. The edge limits follow
every owl at once, the largest frame of all and the tallest name (``OwlSummary``, read from the
start of each sprite file), so they never change with the owl: whichever owl Tab brings is whole
on screen, and nothing moves on Tab or on the next step. Movement is in ``dt_tick``
(by the frame's ``dt``), and the keys held are read from the frame's input snapshot
(``current_input()``), never from pygame.
"""

from __future__ import annotations

import argparse
import enum
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Final, Self, cast, override

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.color import WHITE, YELLOW
from glitchygames.engine import GameEngine
from glitchygames.fonts.font_manager import bundled_font, relative_font_size
from glitchygames.input.state import current_input
from glitchygames.lighting.ambient import set_ambient
from glitchygames.lighting.lights import AmbientLight, LightSet
from glitchygames.lighting.materials import set_emissive
from glitchygames.scenes import Scene
from glitchygames.screen_fit import FitScreen
from glitchygames.sprites import SpriteFactory
from glitchygames.sprites.sprite_toml import parse_sprite_toml
from glitchygames.ui import TextLine
from mascot_demo.controls import (
    DEFAULT_FACING,
    EMOTE_OF_SCANCODE,
    FACING_OF_DIRECTION,
    FIREFLY_FLIGHT_SCANCODE,
    FLOOR_LIGHT_SCANCODE,
    LIGHT_COMBINE_SCANCODE,
    LIGHTING_MODE_SCANCODE,
    SHIFT_MODIFIERS,
    SWITCH_SCANCODE,
    fly_is_held,
    held_direction,
)
from mascot_demo.firefly import (
    AMBIENT_INTENSITY,
    FIREFLY_COUNT_DEFAULT,
    FIREFLY_FILE,
    FIREFLY_FLIGHT_DEFAULT,
    FIREFLY_GLOW_COLORS,
    LIGHT_STEPS,
    Firefly,
    firefly_point_light,
    load_fireflies,
    reach_area,
    throb_levels_now,
)
from mascot_demo.floor_light import (
    FLOOR_LIGHT_AMBIENT,
    FLOOR_LIGHT_CHOICES,
    FLOOR_LIGHT_DEFAULT,
    FLOOR_LIGHT_SOURCE_NAME,
    FloorLightPatch,
    cut_floor_light,
    floor_light_radius,
    load_floor_light,
)
from mascot_demo.forest import (
    FIXED_LAYER_OF,
    FLOOR_LIGHT_LAYER,
    MIDDLE_FIRST_LAYER,
    PIXELS_CLOSING,
    PIXELS_OPENING,
    TEXT_LAYER,
    ForestLayer,
    backdrop_text,
    depth_sort,
    group_layer_of,
    load_forest,
)
from mascot_demo.lamps import (
    ForestLamp,
    glowing_colors,
    lamp_point_lights,
    load_lamps,
)
from mascot_demo.light_combine import (
    LIGHT_COMBINE_DEFAULT,
    LONGEST_COMBINE_LABEL,
    LightCombine,
    combine_label,
)
from mascot_demo.lighting_modes import (
    FOREST_LIGHT_POOLS_DEFAULT,
    FOREST_LIGHTING_DEFAULT,
    LONGEST_LABEL,
    ForestLighting,
    ForestLightPools,
    apply_light_pools,
    apply_mode,
    mode_label,
    mode_lights,
)

if TYPE_CHECKING:
    from glitchygames.events.base import KeyEvent
    from glitchygames.sprites import AnimatedSprite

# The sprite files, package data read through the package's own path (never the repository's)
SPRITE_DIRECTORY: Final = Path(__file__).parent / 'sprites'
# The owls' sprite files, in Tab's order; each file names its own owl ([sprite] name)
OWL_FILES: Final[tuple[str, ...]] = (
    'nixie.toml',
    'grimwire.toml',
    'triode.toml',
    'ohm.toml',
    'hertz.toml',
    'kelvin.toml',
    'henry.toml',
    'watt.toml',
    'farad.toml',
    'joule.toml',
    'diode.toml',
    'relay.toml',
    'fuse.toml',
    'patch.toml',
    'hex.toml',
    'qubit.toml',
    'ferro.toml',
    'byte.toml',
    'retort.toml',
    'argent.toml',
    'athanor.toml',
    'augur.toml',
    'nyx.toml',
    'cantrip.toml',
    'wyrd.toml',
    'cinder.toml',
    'bramble.toml',
    'tempest.toml',
    'lich.toml',
    'strix.toml',
    'glamour.toml',
    'puca.toml',
    'ogham.toml',
)

# The screen behind the forest (which covers the window at every size): a gunmetal blue, dark
# enough for the owls' glow to read and light enough that dark-bodied owls do not vanish into it
BACKGROUND_COLOR: Final = (38, 54, 80)

# Every owl's figure is drawn in a square this many pixels a side, at the center of its frame (an
# even number of pixels each way, at least this, so the center is a whole pixel at any scale)
FIGURE_SIZE: Final = 32
# The owl is drawn at the largest whole scale that keeps its figure under about a fifth of the
# window's height: one scale step per this many pixels of window height (972 high, the demo's
# default window on a 1728x1117 screen and on the dummy driver: 6x, a figure of 192 pixels; 480
# high, with --resolution 800x480: 3x). It was 80 (two fifths: 6x at 480 high) until the owner
# halved it on 2026-11-24, with the larger window.
WINDOW_HEIGHT_PER_SCALE_STEP: Final = 160
# The demo's default window, which --resolution replaces: the largest 16:9 window that fits the
# screen (glitchygames.screen_fit). A fixed 1920x1080 was larger than the owner's 1728x1117-point
# screen, so the window ran off its edge (pygame's SCALED scales only by whole factors: it opened
# at scale 1, cut off, measured 2026-11-24; the owner chose this fix)
DEFAULT_WINDOW_SIZE: Final = FitScreen(aspect=(16, 9))

# Every distance and speed is in native pixels, the forest's pixels at 1x, multiplied by the
# owl's scale (the forest is placed by the same rule: mascot_demo.forest), so the owl moves by
# the same share of itself, the forest and the window at every window size. In screen pixels,
# 140 and 260 per second, the owl was 6 times faster at 1x than at 6x, relative to itself
# (the owner, 2026-11-24: "Nixie walks a lot faster in 320x200 vs 1920x1080").
# Native pixels per second: 140 / 6 and 260 / 6 exactly, so at 6x the owl moves as it did, 140
# and 260 screen pixels per second
WALK_SPEED_NATIVE: Final = 140 / 6
FLY_SPEED_NATIVE: Final = 260 / 6

# Text: its point size follows the owl's scale, this many points per step (24 at 6x, 12 at 3x, the
# names' size at the demo's first 800x480 window), so the text keeps its proportion to the owl
# and the window, and is drawn at that size by the font, never rendered small and scaled with
# the image (the owner, 2026-11-24: "it should be drawn in a scaled font call")
FONT_POINTS_PER_SCALE_STEP: Final = 4
# The smallest point size the demo draws text at, however small the window and whatever
# --font-size says (applied after --font-size's scaling)
MINIMUM_FONT_SIZE: Final = 10
# The help text's offset from the window's corner and the space between its lines, in native
# pixels (times the owl's scale: 6 screen pixels each at 6x, where they were 8 and 4; whole
# native pixels, so each is the same share of the window at every scale step). The text's size
# keeps its own rule (FONT_POINTS_PER_SCALE_STEP)
MARGIN_NATIVE: Final = 1
LINE_SPACING_NATIVE: Final = 1
# Screen pixels between the owl's figure and its name per step of the owl's scale: two of the
# owl's own pixels at any scale (6 at 3x, as the fixed gap was; 12 at 6x). A fixed 6 pixels let
# the 24-point names at 6x cover the pixels some frames draw below the figure (2026-11-24)
NAME_GAP_PER_SCALE_STEP: Final = 2
LEGEND_LINES: Final[tuple[str, ...]] = (
    'Arrows / WASD / keypad: move     Space: fly (alone: hover)     Esc: quit',
    'Tab: next owl     Shift+Tab: previous owl     F: floor light     L: lighting     C: lamps',
    '1 happy  2 laugh  3 love  4 surprised  5 confused',
    '6 sad  7 angry  8 sleepy  9 thinking  0 idea',
)


class OwlSummary(BaseModel):
    """What the demo's edge limits need of one owl: its name and its frame's size.

    Attributes:
        name: The name the file gives its owl (its ``[sprite]`` ``name``).
        width: Its frames' width in pixels (every frame of an owl is one size).
        height: Its frames' height in pixels.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    width: int
    height: int


class SpriteFileStartError(ValueError):
    """A sprite file's start lacks what the demo reads: ``[sprite]``'s name or a first frame."""


def _first_frame_rows(*, document: dict[str, Any], source_name: str) -> list[str]:
    """Return the first frame's pixel rows of a parsed sprite document.

    Returns:
        The rows.

    Raises:
        SpriteFileStartError: If the document has no animation, no frame or no pixels.

    """
    animations: list[dict[str, Any]] = document.get('animation') or []
    if not animations:
        message = f'{source_name}: no [[animation]]'
        raise SpriteFileStartError(message)
    frames: list[dict[str, Any]] = animations[0].get('frame') or []
    if not frames:
        message = f'{source_name}: its first animation has no [[animation.frame]]'
        raise SpriteFileStartError(message)
    rows = str(frames[0].get('pixels') or '').split()
    if not rows:
        message = f'{source_name}: its first frame has no pixels'
        raise SpriteFileStartError(message)
    return rows


def owl_summary(*, path: Path) -> OwlSummary:
    """Read an owl's name and frame size from the start of its sprite file.

    Only the lines up to the end of the first frame are read, and parsed by the engine's own
    reader (``parse_sprite_toml``: the TOML parser, then the format header's version check and
    upgrade) as a document of its own: the header, ``[sprite]`` and the first animation with one
    frame. The 33 files are 25 MB; parsing them whole took about half a second (measured
    2026-11-24), this 7 to 30 milliseconds for all 33.

    Args:
        path: The sprite file.

    Returns:
        The owl's name and frame size.

    Raises:
        SpriteFileStartError: If the file has no ``[sprite]`` name or no first frame with pixels
            (the engine's reader raises ``ValueError`` for text that is not a sprite file).

    """
    lines: list[str] = []
    in_pixels = False
    # The markers are the engine writer's (write_sprite_toml): a frame's pixels open on the line
    # 'pixels = """' and close on a line of '"""' alone. A file laid out otherwise only costs
    # speed: no marker matches, every line is read, and the whole file is parsed
    with path.open(encoding='utf-8') as sprite_file:
        for line in sprite_file:
            lines.append(line)
            if in_pixels and line.rstrip('\n') == PIXELS_CLOSING:
                break
            in_pixels = in_pixels or line.startswith(PIXELS_OPENING)
    document = parse_sprite_toml(text=''.join(lines), source_name=path.name)
    sprite: dict[str, Any] = document.get('sprite') or {}
    name: object = sprite.get('name')
    if not isinstance(name, str):
        message = f'{path.name}: no [sprite] name'
        raise SpriteFileStartError(message)
    rows = _first_frame_rows(document=document, source_name=path.name)
    return OwlSummary(name=name, width=len(rows[0]), height=len(rows))


class LightingLabel(TextLine):
    """The line naming the lighting mode: one size for every mode's label (the longest's).

    So its rect, which a recording compares, never changes with the mode.
    """

    WIDEST_TEXT: ClassVar[str | None] = LONGEST_LABEL


class LightCombineLabel(TextLine):
    """The line naming how the lamps' lit pixels combine: one size for every choice's label.

    So its rect, which a recording compares, never changes with the choice.
    """

    WIDEST_TEXT: ClassVar[str | None] = LONGEST_COMBINE_LABEL


class FireflyFlightLabel(TextLine):
    """The line naming whether the fireflies fly: one size for both states (the wider's).

    So its rect, which a recording compares, never changes with the state.
    """

    WIDEST_TEXT: ClassVar[str | None] = 'G: fireflies flying'


def firefly_flight_label(*, flying: bool) -> str:
    """Return the label naming the fireflies' flight and its key.

    Args:
        flying: Whether they fly.

    Returns:
        ``G: fireflies flying`` or ``G: fireflies still``.

    """
    return 'G: fireflies flying' if flying else 'G: fireflies still'


class Pose(enum.Enum):
    """What the owl is doing, which names the animation it plays."""

    IDLE = 'idle'
    WALK = 'walk'
    FLY = 'fly'
    EMOTE = 'emote'


class Game(Scene):
    """The Mascot demo scene: the owls, one on screen (and loaded) at a time."""

    NAME = 'Mascot Demo'
    VERSION = '1.0'
    DEFAULT_RESOLUTION: ClassVar[tuple[int, int] | FitScreen | None] = DEFAULT_WINDOW_SIZE

    def __init__(
        self: Self,
        options: dict[str, object],
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> None:
        """Load the first owl, show it and put up the legend.

        Args:
            options (dict[str, object]): The options passed to the game.
            groups (pygame.sprite.LayeredDirty | None): The sprite groups to add the sprite to.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()  # type: ignore[type-arg]

        super().__init__(options=options, groups=groups)  # type: ignore[arg-type]
        self.background_color = BACKGROUND_COLOR
        self.owl_scale = max(1, self.screen_height // WINDOW_HEIGHT_PER_SCALE_STEP)
        # Scaled by --font-size (in proportion to 14), then held to the minimum, so no
        # --font-size takes the text under it; the font is then asked for that size as it is
        self.font_size = max(
            MINIMUM_FONT_SIZE,
            relative_font_size(size=FONT_POINTS_PER_SCALE_STEP * self.owl_scale),
        )
        self.font = bundled_font(bold=False, size=self.font_size, relative=False)
        self.name_gap = NAME_GAP_PER_SCALE_STEP * self.owl_scale
        # The forest, behind and around the owl: world sprites at the owl's scale, centered in
        # the window (mascot_demo.forest). Loaded before the owl, so the owl's first placement
        # sorts it among the middle pieces
        self.forest_pieces = load_forest(
            scale=self.owl_scale, window_size=(self.screen_width, self.screen_height)
        )
        for piece in self.forest_pieces:
            self.all_sprites.add(piece, layer=group_layer_of(forest_piece=piece.forest_piece))
        self.middle_pieces = [
            piece for piece in self.forest_pieces if piece.forest_piece.layer is ForestLayer.MIDDLE
        ]
        self._add_fireflies()
        # The backdrop is never lit: one large image, the costliest to light (the design's 5.3)
        for piece in self.forest_pieces:
            if piece.forest_piece.layer is ForestLayer.BACKDROP:
                self.lighting.exclude(sprite=piece)
        self._take_lighting_options()
        # The floor light (graphics only): the backdrop's art is already its night look, so the
        # patch cut from it is lit over an ambient of its own, the light only adding. It is
        # always in the scene, on or off, so the sprites and their records never depend on it
        set_ambient(
            sprite_class=FloorLightPatch,
            source_name=FLOOR_LIGHT_SOURCE_NAME,
            ambient=FLOOR_LIGHT_AMBIENT,
        )
        (self.backdrop,) = (
            piece
            for piece in self.forest_pieces
            if piece.forest_piece.layer is ForestLayer.BACKDROP
        )
        self.backdrop_text = backdrop_text(
            scale=self.owl_scale, window_size=(self.screen_width, self.screen_height)
        )
        self.floor_light = load_floor_light(
            backdrop=self.backdrop,
            backdrop_text=self.backdrop_text,
            reach_area=reach_area(fireflies=self.fireflies, flying=self.firefly_flight),
            radius=floor_light_radius(firefly_count=len(self.fireflies)),
        )
        self.all_sprites.add(self.floor_light, layer=FLOOR_LIGHT_LAYER)
        self.set_floor_light(on=self.options.get('forest_floor_light', FLOOR_LIGHT_DEFAULT) == 'on')
        self._add_lamps()
        # Only the owl on screen is loaded: each takes about a tenth of a second to load and
        # holds its scaled frames, so loading every owl up front would cost seconds at start
        # and memory for each owl added. Tab swaps the sprite for the next owl's
        self.active_index = 0
        self.active_owl = self._load_owl(index=self.active_index)
        # What the owl is doing, kept apart from the sprites so Tab hands it to the next owl
        self.facing = DEFAULT_FACING
        self.pose = Pose.IDLE
        self.emote_name: str | None = None
        # The figure's size on screen, the same for every owl (its frame may be bigger)
        self.figure_size = FIGURE_SIZE * self.owl_scale
        self.name_line = TextLine(
            font=self.font,
            text=self.active_owl.name,
            color=YELLOW,
            name='Owl name',
            groups=self.all_sprites,
        )
        self.all_sprites.change_layer(self.name_line, TEXT_LAYER)
        # The edge limits are every owl's, so they never change with the owl on screen: the
        # largest frame of all (unscaled) and the tallest and widest names
        summaries = [owl_summary(path=SPRITE_DIRECTORY / file_name) for file_name in OWL_FILES]
        self.largest_frame = (
            max(summary.width for summary in summaries),
            max(summary.height for summary in summaries),
        )
        name_sizes = [self.font.size(summary.name) for summary in summaries]
        self.widest_name = max(width for width, _ in name_sizes)
        self.tallest_name_height = max(height for _, height in name_sizes)
        self.position_x = self.screen_width / 2
        self.position_y = (self.screen_height - self.name_room()) / 2
        self.legend_lines = [
            TextLine(
                font=self.font,
                text=line,
                color=WHITE,
                name=f'Legend line {line_number}',
                groups=self.all_sprites,
            )
            for line_number, line in enumerate(LEGEND_LINES)
        ]
        margin = MARGIN_NATIVE * self.owl_scale
        line_spacing = LINE_SPACING_NATIVE * self.owl_scale
        for line_number, legend_line in enumerate(self.legend_lines):
            self.all_sprites.change_layer(legend_line, TEXT_LAYER)
            legend_line.place(
                topleft=(
                    margin,
                    margin + line_number * (self.font.get_linesize() + line_spacing),
                )
            )
        # The lighting mode's label, in the bottom right corner (the help lines are top left)
        self.lighting_label = LightingLabel(
            font=self.font,
            text=mode_label(mode=self.lighting_mode),
            color=WHITE,
            name='Lighting label',
            groups=self.all_sprites,
        )
        self.all_sprites.change_layer(self.lighting_label, TEXT_LAYER)
        self.lighting_label.place(
            topleft=(
                round(self.screen_width - margin - self.lighting_label.rect.width),
                round(self.screen_height - margin - self.lighting_label.rect.height),
            )
        )
        self._add_light_combine_label(margin=margin, line_spacing=line_spacing)
        self._add_firefly_flight_label(line_spacing=line_spacing)
        self.show_active_owl(restart=True)
        self.apply_lighting()

    def _take_lighting_options(self: Self) -> None:
        """Take the lighting mode and the light pools choice from the options (graphics only).

        Both are put on the scene once every sprite is in it, at the end of loading, and again
        whenever one changes or a sprite joins (``apply_lighting``).
        """
        self.lighting_mode = ForestLighting(
            str(self.options.get('forest_lighting', FOREST_LIGHTING_DEFAULT))
        )
        # Which lit sprites are lit from light pools, and which by their light key
        self.light_pools = ForestLightPools(
            str(self.options.get('forest_light_pools', FOREST_LIGHT_POOLS_DEFAULT))
        )

    def _add_fireflies(self: Self) -> None:
        """Add the fireflies (``--fireflies``) to the middle layer, their glow declared.

        Gameplay: their sprites are recorded. Their bodies' colors glow whatever the light (the
        declaration matches the file each is loaded from), and they join the middle layer's
        depth sort. ``firefly`` is the first of them, firefly 0.
        """
        set_emissive(
            sprite_class=Firefly, source_name=str(FIREFLY_FILE), colors=FIREFLY_GLOW_COLORS
        )
        self.firefly_flight = bool(self.options.get('firefly_flight', FIREFLY_FLIGHT_DEFAULT))
        self.fireflies = load_fireflies(
            count=int(cast('int', self.options.get('fireflies', FIREFLY_COUNT_DEFAULT))),
            scale=self.owl_scale,
            window_size=(self.screen_width, self.screen_height),
            flying=self.firefly_flight,
        )
        self.firefly = self.fireflies[0]
        for firefly in self.fireflies:
            self.all_sprites.add(firefly, layer=MIDDLE_FIRST_LAYER)

    def _add_lamps(self: Self) -> None:
        """Add the three lamps to the floor and take the option choosing how their light combines.

        Graphics only (``mascot_demo.lamps``): their flames, bulb and ember glow, and the scene's
        light set (the fireflies' lights and the lamps') is kept per throb levels and choice, for
        the positions it was built at (``scene_light_set``).
        """
        self.lamps = load_lamps(
            scale=self.owl_scale, window_size=(self.screen_width, self.screen_height)
        )
        for lamp in self.lamps:
            set_emissive(
                sprite_class=ForestLamp,
                source_name=lamp.design.name,
                colors=glowing_colors(design=lamp.design),
            )
            self.all_sprites.add(lamp, layer=FIXED_LAYER_OF[ForestLayer.FLOOR])
        self.light_combine = LightCombine(
            str(self.options.get('light_combine', LIGHT_COMBINE_DEFAULT))
        )
        self._scene_light_sets: dict[tuple[tuple[int, ...], LightCombine], LightSet] = {}
        self._scene_light_sets_positions = self._light_positions()

    def _add_light_combine_label(self: Self, *, margin: int, line_spacing: int) -> None:
        """Put up the label naming how the lamps' light combines, above the lighting mode's.

        Right-aligned with the lighting label, on the line above it.

        Args:
            margin: The text's offset from the window's edge, in screen pixels.
            line_spacing: The space between lines, in screen pixels.

        """
        self.light_combine_label = LightCombineLabel(
            font=self.font,
            text=combine_label(combine=self.light_combine),
            color=WHITE,
            name='Light combine label',
            groups=self.all_sprites,
        )
        self.all_sprites.change_layer(self.light_combine_label, TEXT_LAYER)
        self.light_combine_label.place(
            topleft=(
                round(self.screen_width - margin - self.light_combine_label.rect.width),
                round(
                    self.lighting_label.rect.top
                    - line_spacing
                    - self.light_combine_label.rect.height
                ),
            )
        )

    def _add_firefly_flight_label(self: Self, *, line_spacing: int) -> None:
        """Put up the label naming the fireflies' flight, above the lamps' label.

        Right-aligned with the labels below it.

        Args:
            line_spacing: The space between lines, in screen pixels.

        """
        self.firefly_flight_label = FireflyFlightLabel(
            font=self.font,
            text=firefly_flight_label(flying=self.firefly_flight),
            color=WHITE,
            name='Firefly flight label',
            groups=self.all_sprites,
        )
        self.all_sprites.change_layer(self.firefly_flight_label, TEXT_LAYER)
        self.firefly_flight_label.place(
            topleft=(
                round(self.light_combine_label.rect.right - self.firefly_flight_label.rect.width),
                round(
                    self.light_combine_label.rect.top
                    - line_spacing
                    - self.firefly_flight_label.rect.height
                ),
            )
        )

    def set_firefly_flight(self: Self, *, flying: bool) -> None:
        """Let the fireflies fly, or make them stand where they are; name it on the label.

        Gameplay (the G key is recorded): the bodies take or lose their wander behavior
        (``Firefly.set_flying``), and the floor light is cut again in the same sprite around
        where they can now be (``floor_light_reach_area``), a one-time load.

        Args:
            flying: Whether they fly.

        """
        self.firefly_flight = flying
        for firefly in self.fireflies:
            firefly.set_flying(flying=flying)
        self.firefly_flight_label.text = firefly_flight_label(flying=flying)
        cut_floor_light(
            patch=self.floor_light,
            backdrop=self.backdrop,
            backdrop_text=self.backdrop_text,
            reach_area=reach_area(fireflies=self.fireflies, flying=self.firefly_flight),
            radius=floor_light_radius(firefly_count=len(self.fireflies)),
        )

    @classmethod
    def args(cls, parser: argparse.ArgumentParser) -> None:
        """Add game-specific arguments to the global parser.

        Args:
            parser (argparse.ArgumentParser): The argument parser.

        """
        parser.add_argument(
            '-v',
            '--version',
            action='version',
            version=f'{cls.NAME} {cls.VERSION}',
            help='print the game version and exit',
        )
        parser.add_argument(
            '--fireflies',
            type=firefly_count,
            default=FIREFLY_COUNT_DEFAULT,
            metavar='N',
            help=(
                'how many fireflies wander the clearing, each in a home area of its own, each a '
                'light (1 or more). Gameplay: their flight is recorded and replays the same '
                '(default: %(default)s)'
            ),
        )
        parser.add_argument(
            '--firefly-flight',
            action=argparse.BooleanOptionalAction,
            default=FIREFLY_FLIGHT_DEFAULT,
            help=(
                'let the fireflies wander the clearing, or have them stand at their homes (as '
                'before flight); the G key switches it while playing. Gameplay: their flight is '
                'recorded and replays the same (default: %(default)s)'
            ),
        )
        parser.add_argument(
            '--forest-floor-light',
            choices=FLOOR_LIGHT_CHOICES,
            default=FLOOR_LIGHT_DEFAULT,
            help=(
                "light the clearing's floor around the fireflies (on) or leave it unlit, as "
                'painted (off); the F key switches it while playing. Graphics only: turning it off '
                'changes how the floor looks and the cost, never the game (default: %(default)s)'
            ),
        )
        parser.add_argument(
            '--forest-light-pools',
            choices=[pools.value for pools in ForestLightPools],
            default=FOREST_LIGHT_POOLS_DEFAULT.value,
            help=(
                'which lit sprites are lit from light pools, each light drawn exactly where it '
                'is and cached by what it is, so a flying firefly costs no relight of the whole '
                'light model: the floor light (floor) or none (off: every sprite relit by its '
                'quantized light key, slower while the fireflies fly). Graphics only: it changes '
                'how the forest looks and the cost, never the game (default: %(default)s)'
            ),
        )
        parser.add_argument(
            '--forest-lighting',
            choices=[mode.value for mode in ForestLighting],
            default=FOREST_LIGHTING_DEFAULT.value,
            help=(
                'how much of the forest the fireflies light: off (no lights, every piece '
                'night-tinted), a (the owl, the fireflies and the near pieces lit) or b (the whole '
                'forest lit but the backdrop); the L key cycles them while playing. Graphics only: '
                'a mode changes how the forest looks and the cost, never the game '
                '(default: %(default)s)'
            ),
        )
        parser.add_argument(
            '--light-combine',
            choices=[combine.value for combine in LightCombine],
            default=LIGHT_COMBINE_DEFAULT.value,
            help=(
                "how each lamp's lit pixels become lights: per-pixel (every lit pixel a light, "
                'so they add), per-patch (each connected patch one light at its brightest glyph) '
                'or patch-average (each patch one light at its mean glyph times its size); the '
                'C key cycles them while playing. Graphics only: it changes how the lamps light '
                'the forest and the cost, never the game (default: %(default)s)'
            ),
        )

    def set_floor_light(self: Self, *, on: bool) -> None:
        """Light the floor light (on) or leave it unlit, drawn as the backdrop beneath it (off).

        Graphics only: the floor's look and the lighting's cost change, nothing the game reads.
        The patch stays in the scene either way, so no sprite, id or recorded frame depends on
        it (a replay shows it as the recording's option says). On, it is
        included in the lighting (``LitPolicy.OPT_IN`` lights it too), so lighting modes A and B
        light it (Off has no lights); off, it is excluded, so it costs no lighting and shows its
        stored pixels, the backdrop's own. The lighting modes never change this setting.

        Args:
            on: Whether the floor light is lit.

        """
        self.floor_light_on = on
        if on:
            self.lighting.include(sprite=self.floor_light)
        else:
            self.lighting.exclude(sprite=self.floor_light)

    def _load_owl(self: Self, *, index: int) -> AnimatedSprite:
        """Load one owl from its sprite file and add it to the scene at the demo's scale.

        The name shown is the one the file gives itself (its ``[sprite]`` ``name``), never one
        kept in this module.

        Args:
            index: Its place in ``OWL_FILES``.

        Returns:
            The owl.

        """
        owl = SpriteFactory.load_sprite(filename=str(SPRITE_DIRECTORY / OWL_FILES[index]))
        owl.scale = self.owl_scale
        # Always redrawn: the owl moves by setting its rect, which marks nothing dirty itself
        owl.dirty = 2
        # On the forest's middle layer; place_active_owl then sorts it among the middle pieces
        self.all_sprites.add(owl, layer=MIDDLE_FIRST_LAYER)
        return owl

    def set_lighting_mode(self: Self, *, mode: ForestLighting) -> None:
        """Switch the forest's lighting mode (graphics only) and name it on the label.

        Args:
            mode: The mode (``ForestLighting``).

        """
        self.lighting_mode = mode
        self.lighting_label.text = mode_label(mode=mode)
        self.apply_lighting()

    def set_light_combine(self: Self, *, combine: LightCombine) -> None:
        """Switch how the lamps' lit pixels combine into lights (graphics only); name it.

        Args:
            combine: The choice (``LightCombine``).

        """
        self.light_combine = combine
        self.light_combine_label.text = combine_label(combine=combine)
        self.apply_lighting()

    def _light_positions(self: Self) -> tuple[tuple[float, float], ...]:
        """Return where the lights are placed from: the fireflies' bodies, then the lamps' corners.

        Returns:
            Each firefly's world (x, y) in index order, then one per lamp, in ``LAMPS``' order.

        """
        return (
            *((firefly.body.world_x, firefly.body.world_y) for firefly in self.fireflies),
            *((lamp.world_x, lamp.world_y) for lamp in self.lamps),
        )

    def scene_light_set(self: Self, *, levels: tuple[int, ...]) -> LightSet:
        """Return the scene's lights: each firefly's at its throb level, then the lamps' lights.

        The fireflies' lights (``firefly_point_light``) come first, in index order, then the
        lamps', combined the current way (``lamps.lamp_point_lights``), over the night ambient
        (``AMBIENT_INTENSITY``). One set is kept per levels and choice while the lamps and the
        fireflies stay where they are, so the lighting step finds each binding current; a lamp
        or a firefly moving (flying fireflies move every frame) builds them again.

        Args:
            levels: Each firefly's throb level, in index order.

        Returns:
            The same ``LightSet`` object for the levels and choice while nothing moves.

        """
        positions = self._light_positions()
        if positions != self._scene_light_sets_positions:
            self._scene_light_sets = {}
            self._scene_light_sets_positions = positions
        key = (levels, self.light_combine)
        light_set = self._scene_light_sets.get(key)
        if light_set is None:
            light_set = LightSet(
                points=(
                    *(
                        firefly_point_light(firefly=firefly, level=level)
                        for firefly, level in zip(self.fireflies, levels, strict=True)
                    ),
                    *lamp_point_lights(lamps=self.lamps, combine=self.light_combine),
                ),
                ambient=AmbientLight(intensity=AMBIENT_INTENSITY),
                steps=LIGHT_STEPS,
            )
            self._scene_light_sets[key] = light_set
        return light_set

    def apply_lighting(self: Self) -> None:
        """Put the lighting mode on the scene: the lights, the policy, who is lit, the tints, pools.

        The one place (``mascot_demo.lighting_modes.apply_mode``, then ``apply_light_pools`` for
        ``light_pools``, ``--forest-light-pools``: which lit sprites are lit from light pools),
        run at the end of loading, when the mode changes (L) and when Tab brings an owl, so every
        sprite takes the mode at once; the frame's lighting step then relights each lit sprite
        and restores each unlit one. Each frame's ``dt_tick`` then hands the scene the
        fireflies' lights at their throb levels and the lamps' lights (``update_lighting``).
        """
        apply_mode(
            mode=self.lighting_mode,
            scene=self,
            light_set=self.scene_light_set(levels=throb_levels_now(fireflies=self.fireflies)),
        )
        apply_light_pools(pools=self.light_pools, scene=self, floor_light=self.floor_light)

    def update_lighting(self: Self) -> None:
        """Give the scene this frame's lights: the fireflies' and the lamps', none in Off.

        One light set is kept per throb levels and lamp choice (``scene_light_set``), so while
        nothing moves and the levels hold, the scene keeps the same set, and the lighting step
        finds every binding current.
        """
        self.lighting.lights = mode_lights(
            mode=self.lighting_mode,
            light_set=self.scene_light_set(levels=throb_levels_now(fireflies=self.fireflies)),
        )

    def name_room(self: Self) -> int:
        """Return the height below the owl's figure kept free for any owl's name.

        The tallest name's own height, not the font's line: a name with a descender can be taller
        ("Byte" is 15 pixels in the 14-pixel line of the demo's 12-point font, and before
        2026-11-24 its last row went off the bottom of the window). Measured with the demo's font
        at its size for the owl's scale. Every owl's, so it never changes on Tab.

        Returns:
            Pixels: the name's gap and the tallest name's height.

        """
        return self.name_gap + self.tallest_name_height

    @property
    def animation_name(self: Self) -> str:
        """The animation the owl's pose and facing call for (``walk_ne``, ``emote_sad``, ...)."""
        if self.pose is Pose.EMOTE:
            return cast('str', self.emote_name)
        return f'{self.pose.value}_{self.facing}'

    def show_active_owl(self: Self, *, restart: bool) -> None:
        """Show the active owl playing the animation the pose calls for.

        An animation already playing is left alone, so a held key does not restart it every
        frame; ``restart`` plays it from its first frame (a new emote, or a new owl).

        Args:
            restart: Play the animation from the start even if the owl is on it already.

        """
        owl = self.active_owl
        if restart or owl.current_animation != self.animation_name or not owl.is_playing:
            # play(name) starts from the first frame, even on the animation already showing
            owl.play(self.animation_name)
            # An emote plays once; everything else loops until the pose changes
            owl.is_looping = self.pose is not Pose.EMOTE
        self.name_line.text = owl.name
        self.place_active_owl()

    def owl_feet_world_y(self: Self) -> float:
        """Return the world y of the owl's feet: its figure's bottom, the demo's ground line.

        The owl is a screen sprite, the forest's pieces world sprites. The screen y of its feet
        (the figure, centered in the frame, ends half a figure below the frame's center) plus
        the camera's world y is its world y; the demo's camera stays at the origin, so the two
        are equal today. The sum holds for a camera standing anywhere, not for a moving one: it
        reads the camera's unsnapped position during ``dt_tick``, before the engine aims the
        camera, so it would be a frame stale. That waits for the part that makes the owl a
        world sprite and moves the camera (``mascot_demo.forest``'s docstring).

        Returns:
            The y, comparable with a forest piece's ``base_world_y``.

        """
        return self.active_owl.rect.centery + self.figure_size // 2 + self.camera.world_y

    def sort_middle_layer(self: Self) -> None:
        """Draw the owl, the fireflies and the middle pieces back to front by their bases' y.

        The owl is given last, so feet exactly on a piece's foot line draw in front of it.
        """
        depth_sort(
            group=self.all_sprites,
            sprites_and_base_y=[
                *((piece, piece.base_world_y) for piece in self.middle_pieces),
                *((firefly, firefly.base_world_y) for firefly in self.fireflies),
                (self.active_owl, self.owl_feet_world_y()),
            ],
        )

    def place_active_owl(self: Self) -> None:
        """Put the owl's center at the demo's position, its name below its figure, and sort it.

        The figure is at the center of the owl's frame, so every owl's figure lands in the same
        place; the name sits below the figure, not the frame, so it stays put when Tab switches
        to an owl of another size. Every placement (each frame after movement, an emote, Tab)
        ends with the middle layer's depth sort, so the owl is drawn in front of a trunk when
        its feet are below the trunk's foot and behind it when above.
        """
        owl = self.active_owl
        owl.rect.center = (round(self.position_x), round(self.position_y))
        self.name_line.place(
            topleft=(
                round(self.position_x - self.name_line.rect.width / 2),
                round(self.position_y) + self.figure_size // 2 + self.name_gap,
            )
        )
        self.sort_middle_layer()

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Fly the fireflies, move the owl by the held keys, choose its animation, place lights.

        The fireflies' bodies tick first, in index order (the pose rule), so the depth sort at
        the end of the owl's placement and the light set both see where they are this frame;
        the light set is handed to the scene before the engine's lighting step, which runs after
        ``update()``.

        Args:
            dt: The frame's seconds.

        """
        super().dt_tick(dt)
        for firefly in self.fireflies:
            firefly.tick(dt=dt)
        self.update_lighting()
        snapshot = current_input()
        horizontal, vertical = held_direction(snapshot=snapshot)
        flying = fly_is_held(snapshot=snapshot)
        if horizontal or vertical:
            self.facing = FACING_OF_DIRECTION[horizontal, vertical]
            self.pose = Pose.FLY if flying else Pose.WALK
            self.emote_name = None
            self.move(
                horizontal=horizontal,
                vertical=vertical,
                native_speed=FLY_SPEED_NATIVE if flying else WALK_SPEED_NATIVE,
                dt=dt,
            )
        elif flying:
            # Space alone: hover in place, wings beating, facing where the owl last went
            self.pose = Pose.FLY
            self.emote_name = None
        elif self.pose is not Pose.EMOTE or not self.active_owl.is_playing:
            # Standing still: idle, unless an emote is still playing through
            self.pose = Pose.IDLE
            self.emote_name = None
        self.show_active_owl(restart=False)

    def move(self: Self, *, horizontal: int, vertical: int, native_speed: float, dt: float) -> None:
        """Move the owl toward a direction, keeping any owl's frame and name on the screen.

        A diagonal is as fast as a straight line (the direction is normalized). The limits are
        every owl's (the largest frame and the widest and tallest names), not the active one's:
        were they the active owl's, Tab at an edge would leave a bigger owl partly off screen
        and its next step would jump back (2026-11-24).

        Args:
            horizontal: -1, 0 or 1 (right is positive).
            vertical: -1, 0 or 1 (down is positive).
            native_speed: Native pixels per second (times the owl's scale on screen).
            dt: The frame's seconds.

        """
        length = math.hypot(horizontal, vertical)
        speed = native_speed * self.owl_scale
        largest_width, largest_height = self.largest_frame
        half_width = max(largest_width * self.owl_scale, self.widest_name) / 2
        half_height = largest_height * self.owl_scale / 2
        # Below the center: the largest frame's lower half, or the figure's and a name under it
        below = max(half_height, self.figure_size / 2 + self.name_room())
        self.position_x = min(
            max(self.position_x + horizontal / length * speed * dt, half_width),
            self.screen_width - half_width,
        )
        self.position_y = min(
            max(self.position_y + vertical / length * speed * dt, half_height),
            self.screen_height - below,
        )

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Emote (1-9, 0), switch owls (Tab), floor light (F), lighting (L), lamps (C), flight (G).

        Any other key passes to the scene's own handling.

        Args:
            event (KeyEvent): The event to handle.

        """
        if event.scancode in EMOTE_OF_SCANCODE:
            self.play_emote(name=EMOTE_OF_SCANCODE[event.scancode])
        elif event.scancode == SWITCH_SCANCODE:
            self.switch_owl(step=-1 if event.mod & SHIFT_MODIFIERS else 1)
        elif event.scancode == FLOOR_LIGHT_SCANCODE:
            self.set_floor_light(on=not self.floor_light_on)
        elif event.scancode == LIGHTING_MODE_SCANCODE:
            self.set_lighting_mode(mode=self.lighting_mode.next())
        elif event.scancode == LIGHT_COMBINE_SCANCODE:
            self.set_light_combine(combine=self.light_combine.next())
        elif event.scancode == FIREFLY_FLIGHT_SCANCODE:
            self.set_firefly_flight(flying=not self.firefly_flight)
        else:
            super().on_key_down_event(event)

    def play_emote(self: Self, *, name: str) -> None:
        """Play an emote through once, facing the viewer, unless a direction or Space is held.

        Args:
            name: The emote's animation name (``emote_happy``).

        """
        snapshot = current_input()
        if any(held_direction(snapshot=snapshot)) or fly_is_held(snapshot=snapshot):
            return
        self.pose = Pose.EMOTE
        self.emote_name = name
        self.show_active_owl(restart=True)

    def switch_owl(self: Self, *, step: int) -> None:
        """Show the next owl (or the previous), with the position, facing and state of this one.

        The owl leaving is taken out of the scene and dropped; the next is loaded in its place
        and takes the lighting mode at once (``apply_lighting``), so it is lit on its first frame.

        Args:
            step: 1 for the next owl in ``OWL_FILES``, -1 for the previous; it wraps around.

        """
        self.active_owl.kill()
        self.active_index = (self.active_index + step) % len(OWL_FILES)
        self.active_owl = self._load_owl(index=self.active_index)
        self.show_active_owl(restart=True)
        self.apply_lighting()


def firefly_count(text: str) -> int:
    """Parse ``--fireflies``: a whole number, 1 or more.

    Args:
        text: The option's value as typed.

    Returns:
        The count.

    Raises:
        argparse.ArgumentTypeError: If it is not a whole number of at least 1 (argparse then
            reports it as a usage error).

    """
    try:
        count = int(text)
    except ValueError:
        count = 0
    if count < 1:
        message = f'a firefly count is a whole number, 1 or more, not {text!r}'
        raise argparse.ArgumentTypeError(message)
    return count


def main() -> None:
    """Run the main entry point for the demo."""
    GameEngine(game=Game).start()
