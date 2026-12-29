"""2D camera system for viewport tracking, world-to-screen conversion, and parallax.

Provides Camera2D for any scrolling game. Supports smooth follow,
world bounds clamping, visibility culling, and built-in parallax
background layer management.

Promoted from brave_adventurer/camera.py and parallax.py into the
engine so every game gets viewport support for free.
"""

from __future__ import annotations

import collections
import enum
import logging
import math
from typing import TYPE_CHECKING, Self, override

import pygame

from glitchygames.effects.shake import ScreenShake
from glitchygames.pixel_snap import active_default_snap_mode, snap_to_pixel
from glitchygames.sprites import Sprite

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.world import WorldPositioned

log: logging.Logger = logging.getLogger('game.camera')

# Threshold for comparing scroll factors to zero
STATIC_SCROLL_THRESHOLD = 1e-9

# Default smooth follow factor (0.0 = no movement, 1.0 = instant snap)
DEFAULT_SMOOTH_FACTOR = 0.1

# Default visibility culling margin in pixels
DEFAULT_VISIBILITY_MARGIN = 64.0

# Reference frame rate for frame-rate-independent smoothing
REFERENCE_FPS = 60.0


# The most memory one layer's reused tiles may hold (see ParallaxLayer's `reuse_tiles`)
DEFAULT_TILE_CACHE_BYTES = 32 * 1024 * 1024

# The fractional part of an offset where round() ties (half to even), so the parity of the whole
# part decides the rounding
ROUNDING_TIE_FRACTION = 0.5

# A fractional part this close to (but not at) 0, 0.5 or 1 sits at a rounding threshold of
# `world - offset`: whether it rounds up or down depends on the last bit of a sum, which differs
# between a tile's coordinates and the screen's. Such an offset is redrawn directly
THRESHOLD_GUARD = 1e-6

# pygame.mask.from_surface(threshold=...) sets a bit for an alpha above the threshold: above 254
# is exactly alpha 255
HARD_EDGE_OPAQUE_THRESHOLD = 254


class TileAxes(enum.Enum):
    """The axes along which a layer's drawing is a translation of itself (`reuse_tiles`)."""

    # The draw function's offset_x moves its drawing sideways; offset_y does not move it up or
    # down (a horizontal scroller's layers)
    X = enum.auto()
    # Both offsets move the drawing (a layer scrolling in both directions, such as a lawn)
    BOTH = enum.auto()


class FollowAxes(enum.Flag):
    """Which camera axes follow the target; an unfollowed axis keeps the camera where it is."""

    X = enum.auto()
    Y = enum.auto()
    BOTH = X | Y


class ParallaxLayer(Sprite):
    """A full-screen background layer that scrolls relative to the camera.

    Scrolls at `scroll_factor` times the camera speed, creating depth
    illusion. The draw function is called only when what it is given changes: a static layer
    (scroll_factor ~0) draws once, at construction; a scrolling layer redraws when its offset
    (the snapped camera position times scroll_factor, as passed to the draw function) differs
    from the offset it last drew, so a still camera costs no drawing. A layer whose drawing
    changes on its own (time, randomness, game state) is `animated`: it redraws every time the
    camera updates its layers (each frame), static or not.

    A scrolling or animated layer stays `dirty = 2`, so LayeredDirty blits it every frame
    whether or not it was redrawn; a static, non-animated one is `dirty = 1` (blitted once).

    A layer may declare a `band`: the rect (in layer pixels) its draw function ever draws into.
    Only the band is cleared before a redraw and only the band is blitted (the layer's `rect`
    and `source_rect` are the band), so a layer that draws a strip of the screen (a ground
    line, a skyline) costs that strip, not the whole screen. Everything outside the band must
    stay transparent. `verify_band=True` checks that after every draw and raises ValueError
    when the draw function drew outside the band (the games turn it on in strict mode, which
    the tests run in); without it a draw outside the band is silently never shown.

    A layer whose drawing is a pure translation may opt in to `reuse_tiles`: instead of calling
    the draw function whenever the offset changes, it draws screen-sized tiles of the layer once
    and composes each frame from them. The contract (the tests of each opted-in layer prove it
    pixel for pixel against a direct redraw): drawing at offset + d, for a whole number d along
    the tiled axes, shows the drawing at offset shifted by d, and `TileAxes.X` layers do not
    move with offset_y. A tile is made by calling the draw function once at the tile's origin
    plus the offset's fractional part, so every number the function computes is the same value
    as in a direct redraw, and a tie in round() (a fractional part of exactly 0.5, which rounds
    to even) is made at the same parity. Tiles are kept per layer, least recently used first
    out, within `tile_cache_bytes`; `tile_hits` and `tile_misses` count how often a frame
    found its tiles. Not for an `animated` layer.

    A layer may be `opaque`: its surface then has no per-pixel alpha, in the display's pixel
    format. Blitting a per-pixel-alpha surface is about 21 times slower in the browser's pygame
    build than on the desktop, while an opaque blit costs the same on both, so a layer that
    covers its whole surface (a sky) should opt in. The contract: the draw function paints every
    pixel of the layer's band (or of the layer, with no band) at full alpha. The surface is
    not cleared to transparent before a redraw, as there is no transparent to clear to, so a
    pixel the draw function leaves alone keeps what the last drawing put there. An opaque layer
    may not `reuse_tiles` (tiles are composed by adding alpha pixels onto transparency), and
    `verify_band` does not check it (outside its band it has no transparent pixels to find).

    A transparent layer whose art is `hard_edged` (every pixel alpha 0 or alpha 255, nothing
    between: pixel art drawn with plain fills) is blitted with `pygame.BLEND_ALPHA_SDL2`. pygame's
    default blit of a per-pixel-alpha surface takes a slow path in the browser's build, and the
    SDL2 blend on the same surface is about 8 times faster there. On such art both blends give
    the same pixels (a pixel is either skipped or copied); for partly transparent art the SDL2
    blend rounds by up to 1 per channel, so it is an opt-in per layer, never a default.
    `verify_band=True` also checks that a hard-edged layer drew no partly transparent pixel
    (with or without a band) and raises ValueError when it did. It composes with `reuse_tiles`
    (the tiles are composed onto the layer's surface; the blend is only the layer's blit), and
    an opaque layer may not be hard-edged (it has no alpha to blend).
    """

    def __init__(
        self,
        *,
        scroll_factor: float,
        draw_function: Callable[[pygame.Surface, float, float], None],
        layer_depth: int,
        groups: pygame.sprite.LayeredDirty[Sprite],
        screen_width: int,
        screen_height: int,
        animated: bool = False,
        band: pygame.Rect | None = None,
        verify_band: bool = False,
        reuse_tiles: TileAxes | None = None,
        tile_cache_bytes: int = DEFAULT_TILE_CACHE_BYTES,
        opaque: bool = False,
        hard_edged: bool = False,
    ) -> None:
        """Initialize a parallax background layer.

        Args:
            scroll_factor: Scroll rate relative to camera (0.0=static, 1.0=foreground).
            draw_function: Callable(surface, camera_x, camera_y) that draws the layer.
            layer_depth: Z-layer for rendering order (lower = further back).
            groups: The sprite group to add this layer to.
            screen_width: Width of the display.
            screen_height: Height of the display.
            animated: True if the drawing depends on anything but the draw function's
                arguments, so the layer redraws on every update_scroll() (see the class
                docstring). False (the default) redraws only when the offset changes.
            band: The rect inside the layer's surface that the draw function ever draws into,
                or None (the default: the whole surface, as before).
            verify_band: True to check, after every draw, that nothing was drawn outside the
                band (see the class docstring). Ignored without a band.
            reuse_tiles: The axes along which the drawing is a translation of itself, to
                compose frames from cached tiles (see the class docstring), or None (the
                default: call the draw function whenever the offset changes).
            tile_cache_bytes: The most memory the layer's tiles may hold.
            opaque: True for a layer whose draw function paints every pixel of its band at full
                alpha: its surface then has no per-pixel alpha (see the class docstring).
                False (the default) is a transparent layer, as before.
            hard_edged: True for a transparent layer whose art has only fully transparent
                (alpha 0) and fully opaque (alpha 255) pixels: it is then blitted with
                ``pygame.BLEND_ALPHA_SDL2`` (see the class docstring). False (the default)
                blits with pygame's default blend, as before.

        Raises:
            ValueError: If the band is not inside the surface, or (when verifying) the draw
                function drew outside it or a hard-edged layer drew a partly transparent
                pixel, or tiles are asked for an animated layer or (TileAxes.BOTH) with a
                band, or for an opaque layer, or an opaque layer is asked to be hard-edged.

        """
        super().__init__(
            x=0,
            y=0,
            width=screen_width,
            height=screen_height,
            name=f'ParallaxLayer_{layer_depth}',
            groups=groups,
        )

        if opaque and reuse_tiles is not None:
            message = 'ParallaxLayer reuse_tiles needs a transparent layer, not an opaque one'
            raise ValueError(message)
        self.opaque = opaque
        self.hard_edged = hard_edged
        self.image = self._make_surface(
            width=screen_width, height=screen_height, opaque=opaque, hard_edged=hard_edged
        )
        self.band: pygame.Rect | None = None
        self.verify_band = verify_band
        if band is not None:
            if not self.image.get_rect().contains(band):
                message = (
                    f'ParallaxLayer band {band} is not inside the '
                    f'{screen_width}x{screen_height} layer'
                )
                raise ValueError(message)
            self.band = band.copy()
            # LayeredDirty blits source_rect of the image at rect: just the band, in place
            self.rect = band.copy()
            self.source_rect = band.copy()
        if reuse_tiles is not None and animated:
            message = 'ParallaxLayer reuse_tiles needs a layer that draws only from its offset'
            raise ValueError(message)
        if reuse_tiles is TileAxes.BOTH and band is not None:
            message = 'ParallaxLayer TileAxes.BOTH tiles are whole: a band needs TileAxes.X'
            raise ValueError(message)
        self.reuse_tiles = reuse_tiles
        self.tile_cache_bytes = tile_cache_bytes
        # Tiles are whole multiples of two pixels wide and high, so a tile's origin keeps the
        # parity of the offset (see _tile_pieces)
        self._tile_width = screen_width - screen_width % 2
        self._tile_height = screen_height - screen_height % 2
        # (tile column, tile row, parity x, parity y, fraction x, fraction y or offset y) -> tile
        self._tiles: collections.OrderedDict[
            tuple[int, int, int, int, float, float], pygame.Surface
        ]
        self._tiles = collections.OrderedDict()
        self._tile_bytes = 0
        self._tile_scratch: pygame.Surface | None = None
        self.tile_hits = 0
        self.tile_misses = 0
        self.scroll_factor = scroll_factor
        self.draw_function = draw_function
        self.animated = animated
        self.is_static = math.isclose(
            scroll_factor,
            0.0,
            abs_tol=STATIC_SCROLL_THRESHOLD,
        )
        # The (offset_x, offset_y) the draw function last drew; None until the first draw
        self._drawn_offset: tuple[float, float] | None = None

        groups.change_layer(self, layer_depth)

        if self.is_static:
            self.dirty = 2 if animated else 1
            self._drawn_offset = (0.0, 0.0)
            self.draw_function(self.image, 0.0, 0.0)
            self._check_drawn_inside_band(surface=self.image)
        else:
            self.dirty = 2

    def _make_surface(
        self, *, width: int, height: int, opaque: bool, hard_edged: bool
    ) -> pygame.Surface:
        """Return the layer's surface, and set how LayeredDirty blits it.

        Args:
            width: The layer's width.
            height: The layer's height.
            opaque: True for a surface with no per-pixel alpha, in the display's pixel format.
            hard_edged: True to blit with ``pygame.BLEND_ALPHA_SDL2`` (a transparent layer's).

        Returns:
            The surface.

        Raises:
            ValueError: If the layer is both opaque and hard-edged (no alpha to blend).

        """
        if opaque and hard_edged:
            message = (
                'ParallaxLayer hard_edged is a blend for a transparent layer, not an opaque one'
            )
            raise ValueError(message)
        if hard_edged:
            # LayeredDirty blits every sprite with its blendmode
            self.blendmode = pygame.BLEND_ALPHA_SDL2
        if opaque:
            # No flags: the display's pixel format, without per-pixel alpha
            return pygame.Surface((width, height))
        return pygame.Surface((width, height), pygame.SRCALPHA)

    def update_scroll(self, camera_x: float, camera_y: float) -> None:
        """Recalculate the parallax offset and redraw the layer if it changed (or is animated).

        A static layer's offset is always (0.0, 0.0). A layer that is not animated keeps its
        image when the offset equals the one it last drew.

        Args:
            camera_x: The camera's current world X position.
            camera_y: The camera's current world Y position.

        """
        if self.is_static:
            offset = (0.0, 0.0)
        else:
            offset = (camera_x * self.scroll_factor, camera_y * self.scroll_factor)
        if not self.animated and offset == self._drawn_offset:
            return

        self._drawn_offset = offset
        if not self.opaque:
            self.image.fill((0, 0, 0, 0), self.band)
        if self.reuse_tiles is None:
            self._draw_directly(offset_x=offset[0], offset_y=offset[1])
        else:
            self._compose_from_tiles(offset_x=offset[0], offset_y=offset[1])

    @staticmethod
    def _tile_pieces(
        *, whole: int, fraction: float, window: int, tile_size: int
    ) -> list[tuple[int, int, int, int, int]]:
        """Return the tiles one axis of the window is cut from.

        The window starts at the whole part of the offset. A tile's origin is a multiple of the
        tile size (even) plus, when the fraction is exactly 0.5, the parity of the window's
        start: round() breaks that tie to even, so the draw function must see the parity it
        would in a direct redraw.

        Args:
            whole: The floor of the offset.
            fraction: The offset minus its floor (exact in floating point).
            window: The layer's size along the axis.
            tile_size: The tile's size along the axis (even).

        Returns:
            (tile index, tile origin, first tile pixel used, pixels used, first layer pixel
            filled) for each tile the window touches, in order.

        """
        parity = whole % 2 if fraction == ROUNDING_TIE_FRACTION else 0
        pieces: list[tuple[int, int, int, int, int]] = []
        tile_index = (whole - parity) // tile_size
        while True:
            origin = tile_index * tile_size + parity
            start = max(whole, origin)
            stop = min(whole + window, origin + tile_size)
            if start >= whole + window:
                return pieces
            pieces.append((tile_index, origin, start - origin, stop - start, start - whole))
            tile_index += 1

    def _compose_from_tiles(self, *, offset_x: float, offset_y: float) -> None:
        """Fill the cleared band from the cached tiles the offset's window is cut from.

        Each piece is added onto the cleared (all zero) surface: adding to zero copies the
        tile's pixels exactly, alpha included, as a direct redraw leaves them.

        Args:
            offset_x: The offset passed to the draw function.
            offset_y: The offset passed to the draw function.

        """
        if not self._offset_can_use_tiles(offset_x=offset_x, offset_y=offset_y):
            self._draw_directly(offset_x=offset_x, offset_y=offset_y)
            return
        whole_x = math.floor(offset_x)
        fraction_x = offset_x - whole_x
        pieces_x = self._tile_pieces(
            whole=whole_x,
            fraction=fraction_x,
            window=self.image.get_width(),
            tile_size=self._tile_width,
        )
        if self.reuse_tiles is TileAxes.BOTH:
            whole_y = math.floor(offset_y)
            fraction_y = offset_y - whole_y
            pieces_y = self._tile_pieces(
                whole=whole_y,
                fraction=fraction_y,
                window=self.image.get_height(),
                tile_size=self._tile_height,
            )
            origins_and_fractions = [(piece[1], fraction_x) for piece in pieces_x]
            origins_and_fractions += [(piece[1], fraction_y) for piece in pieces_y]
        else:
            # offset_y does not move the drawing: one row of tiles, each as tall as the band
            fraction_y = offset_y
            band_rows = self.band or self.image.get_rect()
            pieces_y = [(0, 0, 0, band_rows.height, band_rows.top)]
            origins_and_fractions = [(piece[1], fraction_x) for piece in pieces_x]
        # A tile is drawn at origin + fraction: only when that sum is exact is the draw
        # function given the very numbers (shifted by whole pixels) a direct redraw gives it
        if any(
            (origin + fraction) - fraction != origin or (origin + fraction) - origin != fraction
            for origin, fraction in origins_and_fractions
        ):
            self._draw_directly(offset_x=offset_x, offset_y=offset_y)
            return
        tiles_both_ways = self.reuse_tiles is TileAxes.BOTH
        for column, origin_x, source_x, width, dest_x in pieces_x:
            for row, origin_y, source_y, height, dest_y in pieces_y:
                tile = self._tile(
                    key=(
                        column,
                        row,
                        origin_x - column * self._tile_width,
                        origin_y - row * self._tile_height if tiles_both_ways else 0,
                        fraction_x,
                        fraction_y,
                    ),
                    draw_offset=(
                        (origin_x + fraction_x, origin_y + fraction_y)
                        if tiles_both_ways
                        else (origin_x + fraction_x, offset_y)
                    ),
                )
                self.image.blit(
                    tile,
                    (dest_x, dest_y),
                    pygame.Rect(source_x, source_y, width, height),
                    special_flags=pygame.BLEND_RGBA_ADD,
                )

    def _draw_directly(self, *, offset_x: float, offset_y: float) -> None:
        """Draw the layer by calling the draw function on the (cleared) image.

        Args:
            offset_x: The offset passed to the draw function.
            offset_y: The offset passed to the draw function.

        """
        self.draw_function(self.image, offset_x, offset_y)
        self._check_drawn_inside_band(surface=self.image)

    def _offset_can_use_tiles(self, *, offset_x: float, offset_y: float) -> bool:
        """Say whether a tile can stand for a direct redraw at this offset, bit for bit.

        Not for a negative offset (a tile's origin is then farther from zero than the offset,
        and its sum with the fraction is not exact), nor for a fractional part at a rounding
        threshold without being on it (``THRESHOLD_GUARD``); such an offset is drawn directly.

        Args:
            offset_x: The offset passed to the draw function.
            offset_y: The offset passed to the draw function (tiled only for TileAxes.BOTH).

        Returns:
            True if the tiles may be used.

        """
        axes = [offset_x]
        if self.reuse_tiles is TileAxes.BOTH:
            axes.append(offset_y)
        for offset in axes:
            if offset < 0:
                return False
            fraction = offset - math.floor(offset)
            for threshold in (0.0, ROUNDING_TIE_FRACTION, 1.0):
                if 0 < abs(fraction - threshold) < THRESHOLD_GUARD:
                    return False
        return True

    def _tile(
        self,
        *,
        key: tuple[int, int, int, int, float, float],
        draw_offset: tuple[float, float],
    ) -> pygame.Surface:
        """Return a tile from the cache, drawing it first if it is not there (a miss).

        Args:
            key: The tile's identity (the tile, its parities and the exact fractions).
            draw_offset: The offset the draw function is called with to make the tile.

        Returns:
            The tile: the layer's tile-wide columns, the band's rows (every row without a band).

        """
        tile = self._tiles.get(key)
        if tile is not None:
            self.tile_hits += 1
            self._tiles.move_to_end(key)
            return tile
        self.tile_misses += 1
        if self._tile_scratch is None:
            self._tile_scratch = pygame.Surface(self.image.get_size(), pygame.SRCALPHA)
        scratch = self._tile_scratch
        scratch.fill((0, 0, 0, 0), self.band)
        self.draw_function(scratch, *draw_offset)
        self._check_drawn_inside_band(surface=scratch)
        rows = self.band or scratch.get_rect()
        if self.reuse_tiles is TileAxes.BOTH:
            tile_area = pygame.Rect(0, 0, self._tile_width, self._tile_height)
        else:
            tile_area = pygame.Rect(0, rows.top, self._tile_width, rows.height)
        tile = scratch.subsurface(tile_area).copy()
        self._tiles[key] = tile
        self._tile_bytes += tile.get_width() * tile.get_height() * tile.get_bytesize()
        while self._tile_bytes > self.tile_cache_bytes and len(self._tiles) > 1:
            _evicted_key, evicted = self._tiles.popitem(last=False)
            self._tile_bytes -= evicted.get_width() * evicted.get_height() * evicted.get_bytesize()
        return tile

    def _check_drawn_inside_band(self, *, surface: pygame.Surface) -> None:
        """Check that nothing is drawn outside the band (only when verifying).

        Args:
            surface: The surface the draw function drew on.

        Raises:
            ValueError: If any pixel outside the band is not transparent.

        """
        if not self.verify_band or self.opaque:
            # An opaque layer has no transparent pixels to tell a band's outside by
            return
        if self.hard_edged:
            self._check_has_no_partly_transparent_pixel(surface=surface)
        if self.band is None:
            return
        for drawn in pygame.mask.from_surface(surface, 0).get_bounding_rects():
            if not self.band.contains(drawn):
                message = (
                    f'{self.name} drew {drawn} outside its band {self.band}: widen the band '
                    f'or keep the draw function inside it'
                )
                raise ValueError(message)

    def _check_has_no_partly_transparent_pixel(self, *, surface: pygame.Surface) -> None:
        """Check that every pixel is alpha 0 or alpha 255 (a hard-edged layer's contract).

        The pixels above alpha 0 and the pixels above alpha 254 are the same set exactly when
        none has an alpha from 1 to 254.

        Args:
            surface: The surface the draw function drew on.

        Raises:
            ValueError: If any pixel has an alpha between 0 and 255.

        """
        visible = pygame.mask.from_surface(surface, 0).count()
        fully_opaque = pygame.mask.from_surface(surface, HARD_EDGE_OPAQUE_THRESHOLD).count()
        if visible != fully_opaque:
            message = (
                f'{self.name} is hard_edged but drew {visible - fully_opaque} partly '
                f'transparent pixels: draw with alpha 0 or 255 only, or drop hard_edged'
            )
            raise ValueError(message)

    @override
    def update(self: Self) -> None:
        """No-op. Drawing is handled by update_scroll()."""


class Camera2D:
    """2D viewport camera with smooth follow, bounds, and parallax.

    Tracks a target position with configurable lead offset and smooth
    interpolation. Converts world coordinates to screen coordinates
    for rendering. Manages parallax background layers.

    Args:
        screen_width: Viewport width in pixels.
        screen_height: Viewport height in pixels.
        smooth_factor: Follow responsiveness (0.0=frozen, 1.0=instant).
        lead_x: Horizontal offset from target to viewport left edge.
        lead_y: Vertical offset from target to viewport top edge.
        visibility_margin: Extra pixels around viewport for culling checks.
        shake_intensity: Player setting 0.0-1.0 scaling world shake (0 disables it).

    """

    def __init__(
        self,
        screen_width: int,
        screen_height: int,
        *,
        smooth_factor: float = DEFAULT_SMOOTH_FACTOR,
        lead_x: float = 0.0,
        lead_y: float = 0.0,
        visibility_margin: float = DEFAULT_VISIBILITY_MARGIN,
        shake_intensity: float = 1.0,
    ) -> None:
        """Initialize the camera."""
        self.world_x: float = 0.0
        self.world_y: float = 0.0
        self.screen_width: int = screen_width
        self.screen_height: int = screen_height
        self.smooth_factor: float = smooth_factor
        self.lead_x: float = lead_x
        self.lead_y: float = lead_y
        self.visibility_margin: float = visibility_margin

        # Shake moves world sprites only; world_x/world_y stay unshaken for logic
        self.shake_effect: ScreenShake = ScreenShake(intensity=shake_intensity)

        # World bounds (None = unbounded in that direction)
        self._min_x: float | None = None
        self._min_y: float | None = None
        self._max_x: float | None = None
        self._max_y: float | None = None

        # Parallax layers
        self._parallax_layers: list[ParallaxLayer] = []

        # Set by apply(); WORLD shake only moves sprites positioned through apply()
        self._has_been_applied: bool = False

        # Declared follow target (see follow()); the engine aims the camera at it each frame
        self._follow_target: WorldPositioned | None = None
        self._follow_axes: FollowAxes = FollowAxes.BOTH

        # Set when game code calls update() this frame (cleared by begin_frame()), so the
        # engine can warn when the game and the engine both move the camera in one frame
        self._updated_by_game_this_frame: bool = False

        # Set whenever the WORLD shake advances (cleared by begin_frame()), so the engine
        # advances it exactly once per frame whoever moves the camera, or when nobody does
        self._shake_advanced_this_frame: bool = False

    @property
    def follow_target(self: Self) -> WorldPositioned | None:
        """The world sprite the engine aims the camera at, or None (manual camera)."""
        return self._follow_target

    @property
    def follow_axes(self: Self) -> FollowAxes:
        """The axes that follow the target; the others keep the camera where it is."""
        return self._follow_axes

    def follow(
        self: Self, *, target: WorldPositioned | None, axes: FollowAxes = FollowAxes.BOTH
    ) -> None:
        """Declare the world sprite the engine aims this camera at each frame.

        The target is a world sprite (glitchygames.world.WorldPositioned); its world_x and
        world_y are checked here, so a target without them fails at this call rather than a
        frame later. The scene's camera_target() hook reads it, and the engine applies the
        axes to whichever point that hook supplies.

        The camera holds the target strongly. A target that is killed or removed from its
        groups keeps the camera aimed at its last position; call follow(target=...) again with
        the new sprite on respawn. follow(target=None) also resets the axes to
        FollowAxes.BOTH unless axes is passed.

        Args:
            target: The sprite to follow, or None to stop following (manual camera).
            axes: The axes that follow (FollowAxes.X, FollowAxes.Y or FollowAxes.BOTH).

        Raises:
            TypeError: If the target has no world_x or world_y.

        """
        if target is not None and (
            getattr(target, 'world_x', None) is None or getattr(target, 'world_y', None) is None
        ):
            message = f'Camera follow target {type(target).__name__} has no world_x/world_y'
            raise TypeError(message)
        self._follow_target = target
        self._follow_axes = axes

    @property
    def updated_by_game_this_frame(self: Self) -> bool:
        """Whether game code called update() since the last begin_frame()."""
        return self._updated_by_game_this_frame

    @property
    def shake_advanced_this_frame(self: Self) -> bool:
        """Whether the WORLD shake advanced since the last begin_frame()."""
        return self._shake_advanced_this_frame

    def aim_at(self: Self, *, target_x: float, target_y: float, dt: float) -> None:
        """Move toward a target on the followed axes only (the engine's camera aim).

        An axis not in follow_axes aims at the camera's current goal on that axis
        (world position plus lead offset), so smoothing leaves it where it is and only the
        bounds clamp applies. Does not count as a game update(). The WORLD shake is not
        advanced again if game code already advanced it this frame (a camera.update() in
        dt_tick while the engine also aims), so it advances once per frame.

        An engine hook (public only because the engine calls it from another module): games
        use follow(), camera_target() or update(), never this, or they would bypass the
        double-update warning.

        Args:
            target_x: Target X position in world coordinates.
            target_y: Target Y position in world coordinates.
            dt: Delta time in seconds since last frame.

        """
        target_x, target_y = self._target_on_followed_axes(target_x=target_x, target_y=target_y)
        self._engine_update(
            target_x=target_x,
            target_y=target_y,
            dt=dt,
            advance_shake=not self._shake_advanced_this_frame,
        )

    def snap_followed_axes_to(self: Self, *, target_x: float, target_y: float) -> None:
        """Instantly move to a target on the followed axes only (snap_to, honouring the axes).

        An axis not in follow_axes keeps the camera where it is (only the bounds clamp
        applies), as aim_at() does. The engine uses this for a transition's arriving-scene
        screenshot, so a side-scroller's camera keeps its y.

        Args:
            target_x: Target X in world coordinates.
            target_y: Target Y in world coordinates.

        """
        target_x, target_y = self._target_on_followed_axes(target_x=target_x, target_y=target_y)
        self.snap_to(target_x=target_x, target_y=target_y)

    def _target_on_followed_axes(
        self: Self, *, target_x: float, target_y: float
    ) -> tuple[float, float]:
        """Replace the target on each unfollowed axis with the camera's current goal there.

        The current goal is the world position plus the lead offset, so moving toward it
        (smoothed or snapped) leaves the camera where it is on that axis.

        Args:
            target_x: Target X in world coordinates.
            target_y: Target Y in world coordinates.

        Returns:
            tuple[float, float]: The target to move toward.

        """
        if FollowAxes.X not in self._follow_axes:
            target_x = self.world_x + self.lead_x
        if FollowAxes.Y not in self._follow_axes:
            target_y = self.world_y + self.lead_y
        return (target_x, target_y)

    def advance_shake(self: Self, *, dt: float) -> None:
        """Advance the WORLD shake without moving the camera (the engine's still-camera step).

        The engine calls this at the end of a frame in which nothing moved the camera (no
        engine aim, no game update()), so a shake on a camera that stands still (a scene that
        never scrolls, or a follow game after game over) still decays and its rumble stops.
        The camera position does not change, so parallax layers do not scroll; while a shake
        is running they are updated from the same position with the new shake offset, so
        their shake displacement follows the shake and returns to rest with it. Without a
        shake only animated layers are updated (they redraw every frame; the others have
        nothing new to draw).

        An engine hook (public only because the scene manager calls it from another module);
        games never call it.

        Args:
            dt: Delta time in seconds (the scene's dt, as the engine aim would have used).

        """
        shake_was_active = self.shake_effect.is_active
        self.shake_effect.update(dt)
        self._shake_advanced_this_frame = True
        if shake_was_active:
            shake_x, shake_y = self.shake_effect.offset
            self._update_parallax_layers(
                camera_x=self.world_x + shake_x, camera_y=self.world_y + shake_y
            )
        else:
            self._update_parallax_layers(
                camera_x=self.world_x, camera_y=self.world_y, animated_only=True
            )

    def begin_frame(self: Self) -> None:
        """Start a new frame: forget last frame's game update() and WORLD shake advance.

        An engine hook (public only because the scene manager calls it from another module);
        games never call it.
        """
        self._updated_by_game_this_frame = False
        self._shake_advanced_this_frame = False

    @property
    def has_been_applied(self: Self) -> bool:
        """Whether apply() has ever been called (some sprite is positioned through this camera).

        Returns:
            True once apply() has been called at least once.

        """
        return self._has_been_applied

    @property
    def has_parallax_layers(self: Self) -> bool:
        """Whether the camera scrolls any background (parallax) layers.

        Returns:
            True once add_background_layer() has added a layer.

        """
        return bool(self._parallax_layers)

    @property
    def bounds(self) -> tuple[float | None, float | None, float | None, float | None]:
        """World bounds as (min_x, min_y, max_x, max_y); None means unbounded on that edge."""
        return (self._min_x, self._min_y, self._max_x, self._max_y)

    def set_bounds(
        self,
        *,
        min_x: float | None = None,
        min_y: float | None = None,
        max_x: float | None = None,
        max_y: float | None = None,
    ) -> None:
        """Set world bounds to clamp camera position.

        Pass None for any edge to leave it unbounded.

        Args:
            min_x: Minimum camera X (left boundary).
            min_y: Minimum camera Y (top boundary).
            max_x: Maximum camera X (right boundary).
            max_y: Maximum camera Y (bottom boundary).

        """
        self._min_x = min_x
        self._min_y = min_y
        self._max_x = max_x
        self._max_y = max_y

    def update(self, target_x: float, target_y: float, dt: float) -> None:
        """Smoothly move the camera toward the target position.

        Uses frame-rate-independent exponential smoothing. The lead
        offset is subtracted from the target so the tracked object
        appears at that offset from the viewport edge.

        This is the manual-camera call for game code. A camera the engine aims (a follow
        target or a camera_target() hook) should not also be updated by the game.

        Args:
            target_x: Target X position in world coordinates.
            target_y: Target Y position in world coordinates.
            dt: Delta time in seconds since last frame.

        """
        self._updated_by_game_this_frame = True
        self._engine_update(target_x=target_x, target_y=target_y, dt=dt)

    def _engine_update(
        self, *, target_x: float, target_y: float, dt: float, advance_shake: bool = True
    ) -> None:
        """Move the camera exactly as update() does, without marking a game update.

        Called by update() and by aim_at() (the engine's camera aim,
        glitchygames.world.aim_camera).

        Args:
            target_x: Target X position in world coordinates.
            target_y: Target Y position in world coordinates.
            dt: Delta time in seconds since last frame.
            advance_shake: Whether to advance the WORLD shake by dt (False when it already
                advanced this frame).

        """
        goal_x = target_x - self.lead_x
        goal_y = target_y - self.lead_y

        # Frame-rate-independent exponential smoothing
        smoothing = 1.0 - (1.0 - self.smooth_factor) ** (dt * REFERENCE_FPS)

        self.world_x += (goal_x - self.world_x) * smoothing
        self.world_y += (goal_y - self.world_y) * smoothing

        # Clamp to world bounds
        self._clamp_to_bounds()

        if advance_shake:
            self.shake_effect.update(dt)
            self._shake_advanced_this_frame = True
        shake_x, shake_y = self.shake_effect.offset
        # Layers scroll from the shaken position, so each shakes in proportion to its
        # scroll_factor: a static sky never shakes, distant scenery barely moves.
        self._update_parallax_layers(
            camera_x=self.world_x + shake_x, camera_y=self.world_y + shake_y
        )

    def snap_to(self, target_x: float, target_y: float) -> None:
        """Instantly move the camera to target position (no smoothing).

        Useful for scene setup, transitions, and teleports where
        the camera should not lerp.

        Args:
            target_x: Target X in world coordinates.
            target_y: Target Y in world coordinates.

        """
        self.world_x = target_x - self.lead_x
        self.world_y = target_y - self.lead_y
        self._clamp_to_bounds()

        self._update_parallax_layers(camera_x=self.world_x, camera_y=self.world_y)

    def _update_parallax_layers(
        self, *, camera_x: float, camera_y: float, animated_only: bool = False
    ) -> None:
        """Scroll every parallax layer to the given camera position, snapped to whole pixels.

        The position is snapped with the active default snap mode (the scene's
        PIXEL_SNAP_MODE), the same snapped camera position world sprites are drawn from, so
        the background never shimmers against them. Each layer redraws only if its offset
        changed or it is animated (ParallaxLayer.update_scroll).

        Args:
            camera_x: Camera X used for the parallax offset.
            camera_y: Camera Y used for the parallax offset.
            animated_only: Update only the animated layers (the camera did not move).

        """
        mode = active_default_snap_mode()
        snapped_camera_x = snap_to_pixel(camera_x, mode)
        snapped_camera_y = snap_to_pixel(camera_y, mode)
        for layer in self._parallax_layers:
            if animated_only and not layer.animated:
                continue
            layer.update_scroll(snapped_camera_x, snapped_camera_y)

    def _clamp_to_bounds(self) -> None:
        """Clamp camera position to configured world bounds."""
        if self._min_x is not None:
            self.world_x = max(self.world_x, self._min_x)
        if self._min_y is not None:
            self.world_y = max(self.world_y, self._min_y)
        if self._max_x is not None:
            self.world_x = min(self.world_x, self._max_x)
        if self._max_y is not None:
            self.world_y = min(self.world_y, self._max_y)

    def apply(self, world_x: float, world_y: float) -> tuple[int, int]:
        """Convert world coordinates to screen coordinates.

        Args:
            world_x: X position in world space.
            world_y: Y position in world space.

        Returns:
            A tuple of (screen_x, screen_y) pixel coordinates.

        """
        self._has_been_applied = True
        return self.world_to_screen(world_x, world_y)

    def world_to_screen(self, world_x: float, world_y: float) -> tuple[int, int]:
        """Convert world coordinates to screen coordinates without side effects.

        Uses the same math as apply(), including the WORLD shake offset, but does not mark
        the camera as applied. Intended for read-only tools such as the debug overlay.

        Args:
            world_x: X position in world space.
            world_y: Y position in world space.

        Returns:
            A tuple of (screen_x, screen_y) pixel coordinates.

        """
        shake_x, shake_y = self.shake_effect.offset
        return (
            round(world_x - self.world_x - shake_x),
            round(world_y - self.world_y - shake_y),
        )

    def is_visible(
        self,
        world_x: float,
        width: float,
        world_y: float = 0.0,
        height: float = 0.0,
    ) -> bool:
        """Check if a world-space object overlaps the visible viewport.

        Uses a configurable margin so sprites are drawn just before
        scrolling into view.

        Args:
            world_x: Left edge X in world space.
            width: Object width.
            world_y: Top edge Y in world space (0.0 for X-only check).
            height: Object height (0.0 for X-only check).

        Returns:
            True if the object overlaps the visible area (with margin).

        """
        margin = self.visibility_margin

        # X-axis check
        x_visible = (
            world_x + width > self.world_x - margin
            and world_x < self.world_x + self.screen_width + margin
        )

        # Y-axis check (skip if height is 0, for backward compatibility)
        if height == 0.0:  # ruff: ignore[float-equality-comparison] - exact zero means "X-only check"
            return x_visible

        y_visible = (
            world_y + height > self.world_y - margin
            and world_y < self.world_y + self.screen_height + margin
        )

        return x_visible and y_visible

    def add_background_layer(
        self,
        *,
        scroll_factor: float,
        draw_function: Callable[[pygame.Surface, float, float], None],
        layer_depth: int,
        groups: pygame.sprite.LayeredDirty[Sprite],
        screen_width: int | None = None,
        screen_height: int | None = None,
        animated: bool = False,
        band: pygame.Rect | None = None,
        verify_band: bool = False,
        reuse_tiles: TileAxes | None = None,
        tile_cache_bytes: int = DEFAULT_TILE_CACHE_BYTES,
        opaque: bool = False,
        hard_edged: bool = False,
    ) -> ParallaxLayer:
        """Add a parallax background layer managed by this camera.

        The draw function contract: draw_function(surface, offset_x, offset_y) draws the layer
        onto a cleared (fully transparent) surface, where the offsets are the snapped camera
        position times scroll_factor. By default its drawing must depend only on those
        arguments: the camera calls it again only when the offset changes (a static layer,
        scroll_factor ~0, is drawn once), and otherwise keeps the last drawing. A layer whose
        drawing also depends on anything else (time, randomness, game state, such as a clock
        showing the elapsed game time) must pass animated=True; it is then redrawn every frame,
        whether or not the camera moved.

        Args:
            scroll_factor: Scroll rate (0.0=static, 1.0=foreground speed).
            draw_function: Callable(surface, camera_x, camera_y) that draws the layer.
            layer_depth: Z-layer for rendering order (lower = further back).
            groups: Sprite group for the layer.
            screen_width: Layer width (defaults to camera viewport width).
            screen_height: Layer height (defaults to camera viewport height).
            animated: True if the drawing changes without the offset changing (see above).
            band: The rect the draw function ever draws into (ParallaxLayer's class docstring),
                or None for the whole layer. Only the band is cleared and blitted.
            verify_band: Check after every draw that nothing is outside the band (the games
                pass strict mode, which the tests run in).
            reuse_tiles: Compose frames from cached tiles of the drawing along these axes
                instead of redrawing (ParallaxLayer's class docstring has the contract), or None.
            tile_cache_bytes: The most memory the layer's tiles may hold.
            opaque: True when the draw function paints every pixel of the layer's band at full
                alpha (a sky): the layer has no per-pixel alpha, which blits much faster in the
                browser (ParallaxLayer's class docstring has the contract). Default False.
            hard_edged: True when the layer's art has only alpha 0 and alpha 255 pixels: it is
                then blitted with the SDL2 blend, about 8 times faster in the browser with the
                same pixels (ParallaxLayer's class docstring has the contract). Default False.

        Returns:
            The created ParallaxLayer.

        """
        layer = ParallaxLayer(
            scroll_factor=scroll_factor,
            draw_function=draw_function,
            layer_depth=layer_depth,
            groups=groups,
            screen_width=screen_width or self.screen_width,
            screen_height=screen_height or self.screen_height,
            animated=animated,
            band=band,
            verify_band=verify_band,
            reuse_tiles=reuse_tiles,
            tile_cache_bytes=tile_cache_bytes,
            opaque=opaque,
            hard_edged=hard_edged,
        )
        self._parallax_layers.append(layer)
        return layer
