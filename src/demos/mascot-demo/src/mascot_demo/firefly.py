"""The fireflies: glowing sprites wandering the clearing, their bodies, and their throbbing lights.

The design's 5.2 and 5.4 (plans/2026-11-24-engine-lighting-3-owl-forest.md):

- **The sprite** (``Firefly``) is the forest's ``firefly`` piece, a 5x5 ``ForestPieceSprite``
  drawn at the owl's scale, playing its two-frame ``flicker``. Its body's colors and the halo
  of dimmer green around its lantern (``FIREFLY_GLOW_COLORS``) are declared emissive by the
  scene (``glitchygames.lighting.materials.set_emissive``), so they stay as stored whatever the
  light. Being a forest piece, it is not an owl, and it shares the middle layer's depth sort by
  the y of its base (its frame's bottom edge).
- **How many** (``--fireflies N``, default ``FIREFLY_COUNT_DEFAULT``, 6): the clearing
  (``CLEARING_NATIVE``) is cut into a grid of home areas, one per firefly (``home_areas_native``:
  as many rows as keep the cells near square, filled left to right, top to bottom), and each
  firefly starts at its home (``home_native``): its area's center, but firefly 0's is the
  pre-flight home, ``FIREFLY_HOME_NATIVE``, whenever its area holds it (always with one
  firefly). The count changes the scene's sprites, so it is a gameplay option: a recording holds
  it and its replay uses it.
- **Flying or standing** (``--firefly-flight`` / ``--no-firefly-flight``, default standing, the
  G key; the owner, 2026-11-25, until flight's jitter is fixed): a standing firefly's body
  has no behavior, so it holds still, exactly as before flight; ``Firefly.set_flying`` gives it
  its wander behavior or takes it away (stopping it where it is). Gameplay too: recorded.
- **The body** is a ``PhysicsBody`` that, flying, wanders (``mascot_demo.flight``): a
  ``WanderBehavior`` steering toward targets drawn inside its home area from its own named stream
  (``wander_stream_name``: ``mascot_demo.firefly.<index>.wander``, so each firefly's path is its
  own, and a firefly added or held still never changes another's), and the area's
  ``BoundsConstraint``. Speeds are native pixels per second times the owl's scale (world pixels
  per second), like the owl's: ``CRUISE_SPEED_NATIVE`` and the rest below. It ticks in
  ``dt_tick`` (the pose rule), and the sprite is centered on it after each tick. Its position is
  gameplay (the sprite's rect and the depth sort are recorded), deterministic from the run's seed
  and the frames' ``dt``.
- **The light** (``firefly_point_light``) is one ``PointLight`` at the body's world position,
  ``LIGHT_HEIGHT_NATIVE`` (48) native pixels above the play plane, sRGB ``LIGHT_COLOR``; the
  scene's lights hold one per firefly over one ambient floor of ``AMBIENT_INTENSITY`` (2/32,
  0.0625, on an intensity band). Lengths are given in world pixels, native pixels times the
  owl's scale (the sprite's ``scale``): the lighting core divides every length by the lit
  sprite's scale (``glitchygames.lighting.lights.lights_for_sprite``), so the light is 48 native
  pixels high, and its minimum distance 4, at every window size. As it renders, the height is its
  length band's representative, 2 ** (22 / 4), about 45.25 native pixels
  (``RENDERED_LIGHT_HEIGHT_NATIVE``; the quantization in ``glitchygames.lighting.lights``).
  The values are the owner's choice of 2026-11-24, made so the owl's two sides differ visibly
  and the light reaches about 100 native pixels; they replace the first proposal (24 high, 0.45
  to 1.0, ambient 0.08), which lit little beyond the firefly's neighbors.
- **The throb** is a smooth pulse (a raised cosine) over ``THROB_CYCLE_SECONDS``, read from the
  frame clock (``clock.frame_clock_seconds()``), rounded to ``THROB_LEVELS`` levels
  (``throb_level``). Each level's intensity is a representative of a ``LightSteps`` intensity
  band (1/32 by default) between ``LOWEST_INTENSITY`` and ``HIGHEST_INTENSITY`` (0.75 to
  1.6875, bands 24 to 54: the dimmest is 0.44 of the brightest; ``throb_intensity``), so the 8
  levels are 8 intensities, never more. Each firefly throbs a phase of its own
  (``throb_phase_seconds``: its index times the golden ratio's fraction of a cycle, so the
  phases stay apart whatever the count, and firefly 0 keeps phase 0). Presentation: the throb
  changes the lights' intensity, so pixels only.

The demo never imports the art member (``mascot_demo_art``): ``FIREFLY_GLOW_COLORS`` is its copy
of ``mascot_demo_art.forest.firefly.FIREFLY_GLOW_COLORS``, and the art member's tests check the
copy (``test_the_demo_copy_of_the_glow_colors_matches``).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Final, Self

from glitchygames import clock
from glitchygames.lighting.lights import LightSteps, PointLight
from glitchygames.physics import PhysicsBody
from mascot_demo.flight import FlightArea, WanderBehavior, WanderSettings
from mascot_demo.forest import (
    FOREST_DIRECTORY,
    ForestPieceSprite,
    forest_origin,
    forest_piece_named,
)

if TYPE_CHECKING:
    import pygame

# The firefly's sprite file, package data
FIREFLY_FILE: Final = FOREST_DIRECTORY / 'firefly.toml'
# Its wing flicker, the file's one animation (looping, as the file says)
FLICKER_ANIMATION: Final = 'flicker'
# The glowing colors, the head's, the lantern's, then the halo's: the art member's
# FIREFLY_GLOW_COLORS, copied
FIREFLY_GLOW_COLORS: Final[tuple[tuple[int, int, int], ...]] = (
    (184, 248, 24),
    (216, 248, 120),
    (88, 216, 84),
)

# How many fireflies the scene has unless --fireflies says otherwise
FIREFLY_COUNT_DEFAULT: Final = 6
# Whether they fly unless --firefly-flight says otherwise: standing, as before flight, until
# flight's jitter is fixed (the owner, 2026-11-25)
FIREFLY_FLIGHT_DEFAULT: Final = False
# The pre-flight firefly's home, (x, y) in the 320x180 forest: up and left of the owl's starting
# place (its figure's center near (160, 86)), at the height of its upper body, so the owl starts
# lit from its left. Firefly 0 starts at this native pixel's center when its home area holds it
FIREFLY_HOME_NATIVE: Final[tuple[int, int]] = (136, 78)
# The clearing the fireflies wander, (left, top, right, bottom) in the 320x180 forest's native
# pixels: the open ground between the far trunks' line and the lamps, left of the near trunk
# (its foot at x 252), from above the owl's head to below its feet (its figure's center near
# (160, 86))
CLEARING_NATIVE: Final[tuple[int, int, int, int]] = (56, 48, 232, 120)

# Flight, in native pixels (world pixels: times the owl's scale) and seconds: an unhurried drift,
# slower than the owl's walk (140/6, about 23 a second), turning in about 11 native pixels at
# cruise speed (speed squared over the steering acceleration)
CRUISE_SPEED_NATIVE: Final = 18.0
STEERING_ACCELERATION_NATIVE: Final = 30.0
SLOWING_DISTANCE_NATIVE: Final = 16.0
ARRIVAL_DISTANCE_NATIVE: Final = 3.0
LONGEST_SECONDS_PER_TARGET: Final = 6.0
# The demo's own streams are named under its package (glitchygames.randomness)
WANDER_STREAM_PREFIX: Final = 'mascot_demo.firefly'

# The light (the implementation plan's Global Constraints): its height above the play plane and
# its minimum distance in native pixels, its sRGB color, and the ambient floor under it
LIGHT_HEIGHT_NATIVE: Final = 48
# The height the light renders at: its length band's representative, about 45.25 native pixels
# (band 22 of 4 per doubling: glitchygames.lighting.lights)
RENDERED_LIGHT_HEIGHT_NATIVE: Final = 2 ** (22 / 4)
LIGHT_MINIMUM_DISTANCE_NATIVE: Final = 4
LIGHT_COLOR: Final[tuple[int, int, int]] = (200, 255, 120)
AMBIENT_INTENSITY: Final = 2 / 32
# The quantization the light set is built with (the engine's defaults): the throb's intensities
# are this one's band representatives
LIGHT_STEPS: Final = LightSteps()

# The throb: one cycle's seconds, its intensity bounds, and how many levels it is rounded to
THROB_CYCLE_SECONDS: Final = 1.6
LOWEST_INTENSITY: Final = 0.75
HIGHEST_INTENSITY: Final = 1.6875
THROB_LEVELS: Final = 8
# The lowest and highest intensity bands inside the bounds (24 and 54 of 32 per unit)
LOWEST_BAND: Final = math.ceil(LOWEST_INTENSITY * LIGHT_STEPS.intensity_steps_per_unit)
HIGHEST_BAND: Final = math.floor(HIGHEST_INTENSITY * LIGHT_STEPS.intensity_steps_per_unit)
# Each firefly's throb starts this fraction of a cycle after the one before it (the golden
# ratio's fraction, 0.618...: successive multiples spread evenly over the cycle for any count)
THROB_PHASE_FRACTION: Final = (math.sqrt(5) - 1) / 2


def throb_level(*, seconds: float) -> int:
    """Return the throb's level at a time: 0 (dimmest) to 7 (brightest).

    The pulse is a raised cosine, 0 at the start of each cycle and 1 half-way, cut into
    ``THROB_LEVELS`` equal bands of its value, so it rises one level at a time for half a cycle
    and falls back for the other half.

    Args:
        seconds: The frame clock's seconds (any: the cycle repeats).

    Returns:
        The level.

    """
    phase = (seconds % THROB_CYCLE_SECONDS) / THROB_CYCLE_SECONDS
    pulse = 0.5 - 0.5 * math.cos(2.0 * math.pi * phase)
    return min(THROB_LEVELS - 1, math.floor(pulse * THROB_LEVELS))


def throb_level_now() -> int:
    """Return the throb's level at the frame clock's time (``clock.frame_clock_seconds()``).

    Firefly 0's level (its phase is 0); ``throb_levels_now`` gives every firefly's.

    Returns:
        The level.

    """
    return throb_level(seconds=clock.frame_clock_seconds())


def throb_intensity(*, level: int) -> float:
    """Return a throb level's light intensity, on an intensity band's representative value.

    The levels are spread evenly over the bands from ``LOWEST_BAND`` to ``HIGHEST_BAND``, each
    rounded to a whole band: the intensity is that band over the steps per unit (24/32 to 54/32),
    exactly what quantizing it gives back, so every level is one cache key.

    Args:
        level: 0 to 7.

    Returns:
        The intensity, in [0.75, 1.6875].

    Raises:
        ValueError: If the level is outside 0 to 7.

    """
    if not 0 <= level < THROB_LEVELS:
        message = f'a throb level is 0 to {THROB_LEVELS - 1}, not {level}'
        raise ValueError(message)
    band = LOWEST_BAND + round(level * (HIGHEST_BAND - LOWEST_BAND) / (THROB_LEVELS - 1))
    return band / LIGHT_STEPS.intensity_steps_per_unit


def throb_phase_seconds(*, index: int) -> float:
    """Return how far into the throb's cycle a firefly starts: its index times the phase fraction.

    Args:
        index: The firefly's place, 0 up.

    Returns:
        The seconds, in [0, ``THROB_CYCLE_SECONDS``); 0 for firefly 0.

    """
    return (index * THROB_PHASE_FRACTION) % 1.0 * THROB_CYCLE_SECONDS


def wander_stream_name(*, index: int) -> str:
    """Return the name of a firefly's own random stream, which draws its wander targets.

    Args:
        index: The firefly's place, 0 up.

    Returns:
        ``mascot_demo.firefly.<index>.wander``.

    """
    return f'{WANDER_STREAM_PREFIX}.{index}.wander'


def home_areas_native(*, count: int) -> tuple[tuple[float, float, float, float], ...]:
    """Cut the clearing into one home area per firefly: a grid of near-square cells.

    ``round(sqrt(count / aspect))`` rows (at least 1), where aspect is the clearing's width over
    its height, and as many columns as hold ``count``; the cells are taken left to right, top to
    bottom, so the last row may be part empty (6 fireflies: 2 rows of 3; 1: the whole clearing).

    Args:
        count: How many fireflies (1 or more).

    Returns:
        Each firefly's area, (left, top, right, bottom) in native pixels, in index order.

    Raises:
        ValueError: If the count is under 1.

    """
    if count < 1:
        message = f'the scene has at least one firefly, not {count}'
        raise ValueError(message)
    left, top, right, bottom = CLEARING_NATIVE
    width, height = right - left, bottom - top
    rows = max(1, round(math.sqrt(count * height / width)))
    columns = math.ceil(count / rows)
    cell_width, cell_height = width / columns, height / rows
    return tuple(
        (
            left + (index % columns) * cell_width,
            top + (index // columns) * cell_height,
            left + (index % columns + 1) * cell_width,
            top + (index // columns + 1) * cell_height,
        )
        for index in range(count)
    )


def home_native(
    *, index: int, area_native: tuple[float, float, float, float]
) -> tuple[float, float]:
    """Return where a firefly starts and stands: its home, in native pixels.

    Its home area's center; but firefly 0's is the center of the pre-flight home's native pixel
    (``FIREFLY_HOME_NATIVE``, so its sprite's top-left is on the forest's grid, as before
    flight) whenever its area holds that point, which it always does with one firefly.

    Args:
        index: The firefly's place, 0 up.
        area_native: Its home area, (left, top, right, bottom) in native pixels.

    Returns:
        The (x, y).

    """
    left, top, right, bottom = area_native
    home_x, home_y = FIREFLY_HOME_NATIVE[0] + 0.5, FIREFLY_HOME_NATIVE[1] + 0.5
    if index == 0 and left <= home_x <= right and top <= home_y <= bottom:
        return home_x, home_y
    return (left + right) / 2, (top + bottom) / 2


def world_area(
    *, area_native: tuple[float, float, float, float], scale: int, window_size: tuple[int, int]
) -> FlightArea:
    """Return a native-pixel rectangle of the forest as a world-pixel ``FlightArea``.

    Args:
        area_native: (left, top, right, bottom) in native pixels.
        scale: The owl's scale.
        window_size: The window's (width, height).

    Returns:
        The area in world pixels.

    """
    left, top = forest_origin(scale=scale, window_size=window_size)
    return FlightArea(
        left=left + area_native[0] * scale,
        top=top + area_native[1] * scale,
        right=left + area_native[2] * scale,
        bottom=top + area_native[3] * scale,
    )


class Firefly(ForestPieceSprite):
    """A firefly: the forest's ``firefly`` piece, centered on a body that wanders its home area.

    Attributes:
        body: Its ``PhysicsBody``: its world position, the sprite's center and the light's
            place. Flying, its behaviors are ``[wander]``; standing, none. Its area's
            ``BoundsConstraint`` is always on it.
        index: Its place among the scene's fireflies, 0 up.
        flight_area: Its home area, in world pixels: where it wanders.
        wander: Its ``WanderBehavior``, on the body while it flies.

    """

    def __init__(
        self: Self,
        *,
        body: PhysicsBody,
        index: int,
        flight_area: FlightArea,
        wander: WanderBehavior,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Create a firefly on a body; ``load_firefly`` loads its sprite file and places it.

        Args:
            body: Its body, in world pixels.
            index: Its place among the scene's fireflies, 0 up.
            flight_area: Its home area, in world pixels.
            wander: Its wander behavior (on the body or not: ``set_flying``).
            groups: Passed to ``AnimatedSprite`` (None: a group of its own).

        """
        super().__init__(forest_piece=forest_piece_named(name='firefly'), groups=groups)
        self.body = body
        self.index = index
        self.flight_area = flight_area
        self.wander = wander

    @property
    def flying(self: Self) -> bool:
        """Whether it flies: its wander behavior is on its body."""
        return self.wander in self.body.behaviors

    def set_flying(self: Self, *, flying: bool) -> None:
        """Let it fly (its wander behavior on its body) or make it stand where it is.

        Standing takes the behavior away and stops the body (no velocity left to drift on);
        flying again resumes toward the target it had, or draws one.

        Args:
            flying: Whether it flies.

        """
        if flying and not self.flying:
            self.body.add_behavior(self.wander)
        elif not flying and self.flying:
            self.body.remove_behavior(self.wander)
            self.body.velocity_x = 0.0
            self.body.velocity_y = 0.0

    def tick(self: Self, *, dt: float) -> None:
        """Tick the body and center the sprite on it (in ``dt_tick``: the pose rule).

        Args:
            dt: The frame's seconds.

        """
        self.body.tick(dt)
        self.follow_body()

    def follow_body(self: Self) -> None:
        """Center the sprite on its body, and put its base on its frame's bottom edge."""
        self.world_x = self.body.world_x - self.rect.width / 2
        self.world_y = self.body.world_y - self.rect.height / 2
        self.base_world_y = self.world_y + self.rect.height

    def throb_level(self: Self, *, seconds: float) -> int:
        """Return this firefly's throb level at a time: the throb's, its phase later.

        Args:
            seconds: The frame clock's seconds.

        Returns:
            The level, 0 to 7.

        """
        return throb_level(seconds=seconds + throb_phase_seconds(index=self.index))


def firefly_point_light(*, firefly: Firefly, level: int) -> PointLight:
    """Return a firefly's light at a throb level, where its body is now.

    Args:
        firefly: The firefly; its body places the light, its scale (the owl's) sizes it.
        level: The throb level, 0 to 7.

    Returns:
        One ``PointLight`` at the body, 48 native pixels high (world pixels: times the scale),
        ``LIGHT_COLOR`` at ``throb_intensity(level=level)``.

    """
    return PointLight(
        world_x=firefly.body.world_x,
        world_y=firefly.body.world_y,
        height=LIGHT_HEIGHT_NATIVE * firefly.scale,
        color=LIGHT_COLOR,
        intensity=throb_intensity(level=level),
        minimum_distance=LIGHT_MINIMUM_DISTANCE_NATIVE * firefly.scale,
    )


def wander_settings(*, scale: int) -> WanderSettings:
    """Return the fireflies' flight in world pixels: the native-pixel tuning times the scale.

    Args:
        scale: The owl's scale.

    Returns:
        The settings every firefly's ``WanderBehavior`` flies by.

    """
    return WanderSettings(
        cruise_speed=CRUISE_SPEED_NATIVE * scale,
        steering_acceleration=STEERING_ACCELERATION_NATIVE * scale,
        slowing_distance=SLOWING_DISTANCE_NATIVE * scale,
        arrival_distance=ARRIVAL_DISTANCE_NATIVE * scale,
        longest_seconds_per_target=LONGEST_SECONDS_PER_TARGET,
    )


def load_firefly(
    *,
    index: int,
    area_native: tuple[float, float, float, float],
    scale: int,
    window_size: tuple[int, int],
    flying: bool,
) -> Firefly:
    """Load one firefly at the owl's scale, at its home, flying or standing, playing its flicker.

    Loaded from its file (not its text), so the sprite keeps the file's path, which the glow
    declaration matches (``set_emissive(source_name=str(FIREFLY_FILE), ...)``).

    Args:
        index: Its place among the scene's fireflies, 0 up (its stream and throb phase).
        area_native: Its home area, (left, top, right, bottom) in native pixels.
        scale: The owl's scale.
        window_size: The window's (width, height).
        flying: Whether it flies from the start.

    Returns:
        The firefly, in no scene yet.

    """
    area = world_area(area_native=area_native, scale=scale, window_size=window_size)
    wander = WanderBehavior(
        area=area,
        stream_name=wander_stream_name(index=index),
        settings=wander_settings(scale=scale),
    )
    home_x, home_y = home_native(index=index, area_native=area_native)
    origin_x, origin_y = forest_origin(scale=scale, window_size=window_size)
    body = PhysicsBody(
        world_x=origin_x + home_x * scale,
        world_y=origin_y + home_y * scale,
        constraints=[area.bounds_constraint()],
    )
    firefly = Firefly(body=body, index=index, flight_area=area, wander=wander)
    firefly.set_flying(flying=flying)
    firefly.load(str(FIREFLY_FILE), require_sprite_content=True)
    firefly.scale = scale
    firefly.play(FLICKER_ANIMATION)
    firefly.follow_body()
    return firefly


def load_fireflies(
    *, count: int, scale: int, window_size: tuple[int, int], flying: bool
) -> list[Firefly]:
    """Load the scene's fireflies, one per home area (``home_areas_native``).

    Args:
        count: How many (1 or more).
        scale: The owl's scale.
        window_size: The window's (width, height).
        flying: Whether they fly from the start.

    Returns:
        The fireflies in index order, in no scene yet.

    """
    return [
        load_firefly(
            index=index,
            area_native=area_native,
            scale=scale,
            window_size=window_size,
            flying=flying,
        )
        for index, area_native in enumerate(home_areas_native(count=count))
    ]


def throb_levels_now(*, fireflies: list[Firefly]) -> tuple[int, ...]:
    """Return each firefly's throb level at the frame clock's time, in index order.

    Args:
        fireflies: The scene's fireflies.

    Returns:
        The levels, 0 to 7 each.

    """
    seconds = clock.frame_clock_seconds()
    return tuple(firefly.throb_level(seconds=seconds) for firefly in fireflies)


def reach_area(*, fireflies: list[Firefly], flying: bool) -> FlightArea:
    """Return where the fireflies can be, which the floor light is cut around.

    Flying, every firefly's home area together; standing, the points where they stand (one
    standing firefly: its point, so the floor light is the pre-flight circle around it).

    Args:
        fireflies: The scene's fireflies.
        flying: Whether they fly.

    Returns:
        The area, in world pixels.

    """
    if flying:
        return FlightArea.bounding(areas=[firefly.flight_area for firefly in fireflies])
    return FlightArea.bounding(
        areas=[
            FlightArea(
                left=firefly.body.world_x,
                top=firefly.body.world_y,
                right=firefly.body.world_x,
                bottom=firefly.body.world_y,
            )
            for firefly in fireflies
        ]
    )
