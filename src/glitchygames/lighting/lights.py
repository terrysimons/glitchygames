"""Lights: point, directional and ambient, in the world and relative to one sprite.

Space follows the normal map (`normals.py`): x to the right, y down the image, z toward the
viewer. Light colors are sRGB as the art writes them (0-255 per channel); the light model decodes
them to linear light.

- `PointLight`: a world position plus a height above the play plane, so a light can sit in front
  of a sprite. Its irradiance falls with the inverse square of distance, clamped at
  `minimum_distance` so a light at a pixel never divides by zero.
- `DirectionalLight`: a sun. `direction` is the way the light travels; the default (1, 1, -1)
  comes from the upper left, going down-right and into the screen, the baked look. The vector
  toward the light (used in n . l) is its negation.
- `AmbientLight`: a floor so nothing is pure black.

`lights_for_sprite` turns a world `LightSet` into `SpriteSpaceLights`: every length divided by the
sprite's scale (point positions relative to its top-left, heights and minimum distances too), so
a sprite drawn at scale 2 is lit as its native frame scaled up, the same as computing in world
pixels. A sprite that declared its own ambient (`glitchygames.lighting.ambient`) is given a light
set with it in place of the scene's (`scene.SpriteLighting.lights_for`), so it is quantized and
keyed here like any ambient.

Quantization (spec 5.6). `SpriteSpaceLights.key()` is the lit-frame cache key, and
`SpriteSpaceLights.quantized()` rebuilds each light at its band's representative value. The light
model always lights from `quantized()`, so lights with one key light byte for byte alike: a cache
hit returns exactly what a fresh computation would, whatever the history (determinism and replay).
A light moving within its bands changes nothing; crossing a band edge steps the lighting.
Each light set quantizes once: its key and representative set are cached on it, and the
representative set comes back keyed and marked as its own representative, so the light model
lighting from it quantizes nothing again (a copy is revalidated by `RevalidatingModel`, so it
never inherits the cache).

Bands are centered on their representative values, so zero, full values, straight lines and
powers of two stay exact. Each band index is `floor(value / step + 0.5)` (a floor of bins shifted
half a step, so the representative sits at the bin's center; never a half-way tie on a
representative), taken from the floating values as given. With `LightSteps` (defaults in
brackets):

- Direction from the sprite's center (points) and a sun's azimuth: `angle_steps` [64] steps of
  2 pi / angle_steps, from +x turning toward +y (down the image); representative k * step;
  negative angles wrap into 0 to angle_steps - 1. A sun's elevation (its angle out of the image
  plane) takes steps of the same size; a sun within half a step of straight into or out of the
  screen is exactly vertical, and its azimuth key is None.
- Lengths (a point's distance from the center in the play plane, and its height): under 7/8 of a
  pixel, quarter-pixel bands keyed -4 to -1 (representatives 0, 0.25, 0.5, 0.75); from there,
  `distance_bands_per_doubling` [4] bands per doubling, band n = floor(B * log2(length) + 0.5)
  (at least 0), representative 2 ** (n / B), the band's geometric center. A light within an
  eighth of a pixel of the center (distance band -4) sits exactly on it, its angle key None.
- Color channels: `color_step` [8], representative k * step (255 at most); intensities:
  `intensity_steps_per_unit` [32] steps per unit (steps of 1/32), representative k / steps.
- A point's minimum distance is kept exactly (a setting, not something that moves). The key also
  holds the sprite's size and the steps themselves.

Finer steps give smoother motion (a moving torch steps less visibly) but more cache misses, since
a moving light changes key more often; coarser steps reuse more lit frames but step visibly.
"""

from __future__ import annotations

import functools
import math
from typing import Annotated, NamedTuple

import pydantic

from glitchygames.lighting.materials import (
    SrgbColor,  # ruff: ignore[typing-only-first-party-import] - pydantic resolves the light colors at runtime
)
from glitchygames.lighting.revalidating_model import RevalidatingModel

WHITE: SrgbColor = (255, 255, 255)
# Quarter-pixel bands under 7/8 of a pixel, keyed -4 to -1; logarithmic bands from there.
_SUB_PIXEL_STEP = 0.25
_SUB_PIXEL_BANDS = 4
_SUB_PIXEL_LIMIT = 0.875
_COLOR_MAXIMUM = 255

type FiniteFloat = Annotated[float, pydantic.Field(allow_inf_nan=False)]
type NonNegativeFloat = Annotated[float, pydantic.Field(ge=0.0, allow_inf_nan=False)]
type PositiveFloat = Annotated[float, pydantic.Field(gt=0.0, allow_inf_nan=False)]


class PointLight(pydantic.BaseModel):
    """A light at a world position and a height above the play plane, in world pixels."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    world_x: FiniteFloat
    world_y: FiniteFloat
    height: NonNegativeFloat = 48.0
    color: SrgbColor = WHITE
    intensity: NonNegativeFloat = 1.0
    minimum_distance: PositiveFloat = 4.0


class DirectionalLight(pydantic.BaseModel):
    """A sun: the direction its light travels (normalized on use), its color and intensity."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    direction: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (1.0, 1.0, -1.0)
    color: SrgbColor = WHITE
    intensity: NonNegativeFloat = 1.0

    @pydantic.field_validator('direction', mode='after')
    @classmethod
    def _check_direction_has_length(
        cls, value: tuple[float, float, float]
    ) -> tuple[float, float, float]:
        """Refuse the zero vector, which has no direction.

        Returns:
            tuple[float, float, float]: The direction as given.

        Raises:
            ValueError: If every component is zero.

        """
        if not any(value):
            message = 'direction must not be the zero vector'
            raise ValueError(message)
        return value

    def unit_direction(self) -> tuple[float, float, float]:
        """Return the direction the light travels, scaled to unit length.

        Returns:
            tuple[float, float, float]: The unit vector.

        """
        x, y, z = self.direction
        length = math.sqrt(x * x + y * y + z * z)
        return (x / length, y / length, z / length)


class AmbientLight(pydantic.BaseModel):
    """Light from everywhere, the floor under every pixel's color."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    color: SrgbColor = WHITE
    intensity: NonNegativeFloat = 0.15


class LightSteps(pydantic.BaseModel):
    """How coarsely lights are quantized (see the module docstring): finer is smoother, costlier."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    angle_steps: int = pydantic.Field(default=64, ge=4, multiple_of=4)
    distance_bands_per_doubling: int = pydantic.Field(default=4, ge=1)
    color_step: int = pydantic.Field(default=8, ge=1, le=_COLOR_MAXIMUM)
    intensity_steps_per_unit: int = pydantic.Field(default=32, ge=1)


class LightSet(pydantic.BaseModel):
    """A scene's lights, in world coordinates, and how coarsely they are quantized."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    points: tuple[PointLight, ...] = ()
    directionals: tuple[DirectionalLight, ...] = ()
    ambient: AmbientLight = AmbientLight()
    steps: LightSteps = LightSteps()


# The baked look (spec 5.3): one sun from the upper left over the default ambient floor.
DEFAULT_LIGHT_SET = LightSet(directionals=(DirectionalLight(),))


class SpriteSpacePointLight(pydantic.BaseModel):
    """A point light relative to a sprite's top-left, every length in the sprite's native pixels."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    x: FiniteFloat
    y: FiniteFloat
    height: NonNegativeFloat
    color: SrgbColor
    intensity: NonNegativeFloat
    minimum_distance: PositiveFloat


def _index(*, value: float, step: float) -> int:
    """Return the band a value falls in, bands of `step` centered on multiples of it.

    Returns:
        int: floor(value / step + 0.5).

    """
    return math.floor(value / step + 0.5)


def _angle_step_size(*, steps: LightSteps) -> float:
    """Return the size of one angle step in radians.

    Returns:
        float: 2 pi / angle_steps.

    """
    return 2.0 * math.pi / steps.angle_steps


def _length_band(*, length: float, steps: LightSteps) -> int:
    """Return a length's band: quarter pixels under 7/8 (-4 to -1), then logarithmic (0 up).

    Returns:
        int: The band.

    """
    if length < _SUB_PIXEL_LIMIT:
        return _index(value=length, step=_SUB_PIXEL_STEP) - _SUB_PIXEL_BANDS
    bands = steps.distance_bands_per_doubling
    return max(0, _index(value=bands * math.log2(length), step=1.0))


def _length_of_band(*, band: int, steps: LightSteps) -> float:
    """Return a length band's representative: its quarter pixel, or its geometric center.

    Returns:
        float: The representative length.

    """
    if band < 0:
        return (band + _SUB_PIXEL_BANDS) * _SUB_PIXEL_STEP
    return 2.0 ** (band / steps.distance_bands_per_doubling)


def _angle_band(*, offset_x: float, offset_y: float, steps: LightSteps) -> int:
    """Return an offset's direction in angle steps from +x toward +y, wrapped into range.

    Returns:
        int: The step, 0 to angle_steps - 1.

    """
    angle = math.atan2(offset_y, offset_x)
    # atan2 gives -pi to pi; the modulo wraps the negative half (and -pi onto pi).
    return _index(value=angle, step=_angle_step_size(steps=steps)) % steps.angle_steps


def _quantized_color(
    *, color: SrgbColor, steps: LightSteps
) -> tuple[tuple[int, int, int], SrgbColor]:
    """Return a color's band per channel and its representative color.

    Returns:
        tuple: The bands and the representative (each channel band * step, 255 at most).

    """
    step = steps.color_step
    bands = tuple((channel + step // 2) // step for channel in color)
    red, green, blue = (min(_COLOR_MAXIMUM, band * step) for band in bands)
    return (bands[0], bands[1], bands[2]), (red, green, blue)


def _quantized_intensity(*, intensity: float, steps: LightSteps) -> tuple[int, float]:
    """Return an intensity's band and its representative.

    Returns:
        tuple[int, float]: The band and band / intensity_steps_per_unit.

    """
    band = _index(value=intensity * steps.intensity_steps_per_unit, step=1.0)
    return band, band / steps.intensity_steps_per_unit


def _quantized_ambient(
    *, light: AmbientLight, steps: LightSteps
) -> tuple[tuple[object, ...], AmbientLight]:
    """Return the ambient light's key and its representative.

    Returns:
        tuple: The key and the representative light.

    """
    color_bands, color = _quantized_color(color=light.color, steps=steps)
    intensity_band, intensity = _quantized_intensity(intensity=light.intensity, steps=steps)
    return ('ambient', color_bands, intensity_band), AmbientLight(color=color, intensity=intensity)


def _quantized_directional(
    *, light: DirectionalLight, steps: LightSteps
) -> tuple[tuple[object, ...], DirectionalLight]:
    """Return a sun's key (azimuth, elevation, color, intensity) and its representative.

    Returns:
        tuple: The key and the representative light.

    """
    x, y, z = light.unit_direction()
    step = _angle_step_size(steps=steps)
    pole = steps.angle_steps // 4
    elevation_band = _index(value=math.asin(max(-1.0, min(1.0, z))), step=step)
    azimuth_band: int | None
    if abs(elevation_band) >= pole:
        elevation_band = pole if elevation_band > 0 else -pole
        azimuth_band = None
        direction = (0.0, 0.0, 1.0 if elevation_band > 0 else -1.0)
    else:
        azimuth_band = _angle_band(offset_x=x, offset_y=y, steps=steps)
        elevation = elevation_band * step
        azimuth = azimuth_band * step
        direction = (
            math.cos(elevation) * math.cos(azimuth),
            math.cos(elevation) * math.sin(azimuth),
            math.sin(elevation),
        )
    color_bands, color = _quantized_color(color=light.color, steps=steps)
    intensity_band, intensity = _quantized_intensity(intensity=light.intensity, steps=steps)
    key = ('directional', azimuth_band, elevation_band, color_bands, intensity_band)
    return key, DirectionalLight(direction=direction, color=color, intensity=intensity)


def _quantized_position(
    *, light: SpriteSpacePointLight, center: tuple[float, float], steps: LightSteps
) -> tuple[int | None, int, float, float]:
    """Return a point light's angle and distance bands from the center, and its representative x, y.

    Returns:
        tuple: The angle band (None at the center), the distance band, and x and y.

    """
    center_x, center_y = center
    offset_x, offset_y = light.x - center_x, light.y - center_y
    distance_band = _length_band(length=math.hypot(offset_x, offset_y), steps=steps)
    if distance_band == -_SUB_PIXEL_BANDS:
        return None, distance_band, center_x, center_y
    angle_band = _angle_band(offset_x=offset_x, offset_y=offset_y, steps=steps)
    angle = angle_band * _angle_step_size(steps=steps)
    distance = _length_of_band(band=distance_band, steps=steps)
    return (
        angle_band,
        distance_band,
        center_x + distance * math.cos(angle),
        center_y + distance * math.sin(angle),
    )


class PointIdentity(NamedTuple):
    """What a point light is, quantized, leaving out where it is: its key and representative values.

    A NamedTuple, not a pydantic model: worked out for every light of a pool-lit sprite each
    frame (`glitchygames.lighting.pools`).

    Attributes:
        key (tuple[object, ...]): ('point identity', height band, color bands, intensity band,
            minimum distance): equal for lights in the same bands, wherever they are.
        height (float): The height band's representative.
        color (SrgbColor): The representative color.
        intensity (float): The representative intensity.

    """

    key: tuple[object, ...]
    height: float
    color: SrgbColor
    intensity: float


def point_identity(*, light: SpriteSpacePointLight, steps: LightSteps) -> PointIdentity:
    """Quantize a point light's height, color and intensity, as its key does (position left out).

    The one place a point light's bands other than its position are worked out: the light key
    (`SpriteSpaceLights.key`) and the light pools (`glitchygames.lighting.pools`) both use it, so
    a pool is keyed and lit by exactly the bands the keyed lighting uses. The minimum distance is
    kept exactly, as in the key.

    Args:
        light (SpriteSpacePointLight): The light, relative to a sprite.
        steps (LightSteps): How coarsely to quantize.

    Returns:
        PointIdentity: The key and the representative height, color and intensity.

    """
    height_band = _length_band(length=light.height, steps=steps)
    color_bands, color = _quantized_color(color=light.color, steps=steps)
    intensity_band, intensity = _quantized_intensity(intensity=light.intensity, steps=steps)
    return PointIdentity(
        key=('point identity', height_band, color_bands, intensity_band, light.minimum_distance),
        height=_length_of_band(band=height_band, steps=steps),
        color=color,
        intensity=intensity,
    )


def _quantized_point(
    *, light: SpriteSpacePointLight, center: tuple[float, float], steps: LightSteps
) -> tuple[tuple[object, ...], SpriteSpacePointLight]:
    """Return a point light's key and its representative, placed from the sprite's center.

    Returns:
        tuple: The key and the representative light.

    """
    angle_band, distance_band, x, y = _quantized_position(light=light, center=center, steps=steps)
    identity = point_identity(light=light, steps=steps)
    # The identity's bands after its name: height, color, intensity, minimum distance
    key = ('point', angle_band, distance_band, *identity.key[1:])
    representative = SpriteSpacePointLight(
        x=x,
        y=y,
        height=identity.height,
        color=identity.color,
        intensity=identity.intensity,
        minimum_distance=light.minimum_distance,
    )
    return key, representative


class SpriteSpaceLights(RevalidatingModel):
    """A light set relative to one sprite's top-left, in its native pixels, with its native size."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    points: tuple[SpriteSpacePointLight, ...] = ()
    directionals: tuple[DirectionalLight, ...] = ()
    ambient: AmbientLight = AmbientLight()
    sprite_width: Annotated[int, pydantic.Field(ge=0)]
    sprite_height: Annotated[int, pydantic.Field(ge=0)]
    steps: LightSteps = LightSteps()

    @functools.cached_property
    def _quantization(self) -> tuple[tuple[object, ...], SpriteSpaceLights | None]:
        """The key and the representative lights, worked out once per light set.

        Returns:
            tuple: The key, and the quantized lights (None when this set is its own
                representative: a set made by `quantized()`).

        """
        return self._quantize()

    def _quantize(self) -> tuple[tuple[object, ...], SpriteSpaceLights]:
        """Quantize every light once: the key and the representative lights, from one path.

        The representative set is marked as its own representative with this key (quantizing is
        idempotent: `test_quantizing_is_idempotent`), so lighting from it quantizes nothing again.

        Returns:
            tuple: The key and the quantized lights.

        """
        center = (self.sprite_width / 2.0, self.sprite_height / 2.0)
        ambient_key, ambient = _quantized_ambient(light=self.ambient, steps=self.steps)
        directionals = [
            _quantized_directional(light=light, steps=self.steps) for light in self.directionals
        ]
        points = [
            _quantized_point(light=light, center=center, steps=self.steps) for light in self.points
        ]
        steps = self.steps
        key = (
            ('size', self.sprite_width, self.sprite_height),
            (
                'steps',
                steps.angle_steps,
                steps.distance_bands_per_doubling,
                steps.color_step,
                steps.intensity_steps_per_unit,
            ),
            ambient_key,
            *(light_key for light_key, _ in directionals),
            *(light_key for light_key, _ in points),
        )
        quantized = self.model_copy(
            update={
                'ambient': ambient,
                'directionals': tuple(light for _, light in directionals),
                'points': tuple(light for _, light in points),
            }
        )
        # Seed the representative set's cached quantization: it keys as this set does and is
        # its own representative (functools.cached_property reads the instance's vars()).
        vars(quantized)['_quantization'] = (key, None)
        return key, quantized

    def key(self) -> tuple[object, ...]:
        """Return the quantized cache key (see the module docstring for every step).

        Returns:
            tuple[object, ...]: Hashable; equal for lights in the same bands, sprite size and steps.

        """
        return self._quantization[0]

    def uniform_key(self) -> tuple[object, ...]:
        """Return the key without the point lights: the size, the steps, the ambient and the suns.

        What lights every pixel alike, the part of the key a pool-lit sprite keeps
        (`glitchygames.lighting.pools.pooled_lights_key`), which keys its point lights by what
        they are and where they are placed instead.

        Returns:
            tuple[object, ...]: The key's leading parts, before the first point light's.

        """
        # key(): the size, the steps and the ambient, then one part per sun, then the points
        return self._quantization[0][: 3 + len(self.directionals)]

    def quantized(self) -> SpriteSpaceLights:
        """Return these lights rebuilt at their bands' representatives; the light model's input.

        Returns:
            SpriteSpaceLights: Lights with the same key, equal for every set sharing that key.

        """
        representative = self._quantization[1]
        return self if representative is None else representative


def lights_for_sprite(
    *,
    light_set: LightSet,
    sprite_world_x: float,
    sprite_world_y: float,
    scale: int,
    sprite_size: tuple[int, int],
) -> SpriteSpaceLights:
    """Express a world light set relative to one sprite, in its native pixels.

    Args:
        light_set (LightSet): The scene's lights, in world pixels.
        sprite_world_x (float): The world x of the sprite's drawn top-left.
        sprite_world_y (float): The world y of the sprite's drawn top-left.
        scale (int): How many world pixels one native pixel is drawn as (1 or more).
        sprite_size (tuple[int, int]): The frame's native width and height in pixels, which
            place its center for the quantization.

    Returns:
        SpriteSpaceLights: The lights, every length divided by `scale`.

    Raises:
        ValueError: If `scale` is under 1.

    """
    if scale < 1:
        message = f'scale must be 1 or more, not {scale}'
        raise ValueError(message)
    points = tuple(
        SpriteSpacePointLight(
            x=(light.world_x - sprite_world_x) / scale,
            y=(light.world_y - sprite_world_y) / scale,
            height=light.height / scale,
            color=light.color,
            intensity=light.intensity,
            minimum_distance=light.minimum_distance / scale,
        )
        for light in light_set.points
    )
    return SpriteSpaceLights(
        points=points,
        directionals=light_set.directionals,
        ambient=light_set.ambient,
        sprite_width=sprite_size[0],
        sprite_height=sprite_size[1],
        steps=light_set.steps,
    )
