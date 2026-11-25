"""The light model: each light's contribution to a sprite's color, in linear light.

Each diffuse model is a named strategy in `LIGHT_MODELS`, a function from the cosine n . l (the
unit normal against the unit vector toward the light) to how much of the light a pixel takes:

- `lambert` (the default): max(0, n . l).
- `half-lambert`: (n . l * 0.5 + 0.5) ** 2, which wraps light past the terminator.
- `toon`: max(0, n . l) cut into `steps` flat bands, 0 to 1 evenly (steps 3: 0, 0.5 and 1).

All take `LightingParameters` (`toon` its subclass `ToonParameters`). With `specular_enabled`, a
Blinn-Phong highlight is added for every directional and point light: `color * intensity *
falloff * specular_strength * max(0, n . h) ** shininess`, where h is the unit half vector between
the vector toward the light and the vector toward the viewer, (0, 0, 1), and only where n . l > 0
(a surface facing away from a light never shows its highlight). The highlight stays smooth under
`toon`, which bands only the diffuse term.

Per pixel, in linear light, summed in a fixed order (ambient, the directionals, then the points,
each in declaration order), float64 throughout and never rounded here:

    total = albedo * (ambient + sum of color * intensity * model(n . l) * falloff) + highlights

The ambient is the scene's, or the sprite's own where it declared one
(`glitchygames.lighting.ambient`: white at 1.0 gives the albedo back exactly where no other light
reaches, so the other lights only add).

Light colors are sRGB 0-255 and decoded to linear light. A directional light's falloff is 1. A
point light's is `max(height, minimum_distance) ** 2 / max(distance, minimum_distance) ** 2`, so
the light at its own height directly over a flat pixel gives exactly `intensity`, and a light at
a pixel's own position (distance 0) stays finite. Pixel centers sit at (column + 0.5, row + 0.5)
in the play plane (z = 0). Where a point light is exactly at an in-plane pixel (height 0, at the
pixel's center), the vector toward it is taken as zero, so n . l = 0 there: `lambert` and `toon`
give that pixel none of its diffuse light, while `half-lambert` turns n . l = 0 into 0.25 of it.
Its highlight is zero too (n . l is not positive).

The lights are quantized first (`SpriteSpaceLights.quantized()`, lights.py): the model lights from
the representative lights, so every light set with one cache key gives byte-identical
contributions.

Emissive pixels take their albedo unchanged: every light's contribution there is zero and the
albedo is the map's `emission`, so `total == emission + sum(contributions)` everywhere.

This stage never reads or writes alpha: it works on every pixel's color, transparent ones
included, and the output stage puts the frame's alpha back.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Protocol, Self

import numpy as np
import pydantic
import pygame

from glitchygames.lighting.color import linear_to_srgb, srgb_to_linear
from glitchygames.lighting.lights import (
    SpriteSpaceLights,  # ruff: ignore[typing-only-first-party-import] - pydantic resolves LightingInputs.lights at runtime
)
from glitchygames.lighting.maps import (
    RGB_CHANNELS,
    AlbedoMap,
    NumpyArray,
    StageMap,
    fingerprint_arrays,
    frozen_copy,
)
from glitchygames.lighting.materials import (
    MaterialMaps,  # ruff: ignore[typing-only-first-party-import] - pydantic resolves the materials fields at runtime
)
from glitchygames.lighting.normals import (
    NormalMap,  # ruff: ignore[typing-only-first-party-import] - pydantic resolves LightingInputs.normals at runtime
)
from glitchygames.lighting.strategies import RegisteredStrategy, StrategyRegistry

if TYPE_CHECKING:
    from glitchygames.lighting.lights import DirectionalLight, SpriteSpacePointLight
    from glitchygames.lighting.materials import SrgbColor

_BYTE_MAXIMUM = 255.0
DEFAULT_LIGHT_MODEL = 'lambert'
# The vector toward the viewer, who looks straight into the screen.
_TOWARD_VIEWER = (0.0, 0.0, 1.0)


def _check_color_array(*, value: NumpyArray, name: str) -> np.ndarray:
    """Require float64 (H, W, 3); keep a read-only copy.

    Returns:
        np.ndarray: The copy.

    Raises:
        ValueError: If the last axis is not 3.

    """
    copied = frozen_copy(array=value, dtype=np.float64, dimensions=3, name=name)
    if copied.shape[2] != RGB_CHANNELS:
        message = f'{name} must have {RGB_CHANNELS} channels'
        raise ValueError(message)
    return copied


class LightContributions(StageMap):
    """Each light's share of a sprite's color (H, W, 3, linear), the emission, and the total.

    `contributions` and `labels` are in the summing order: ambient, the directionals, then the
    points. `total` is `emission` plus every contribution.
    """

    contributions: tuple[np.ndarray, ...]
    labels: tuple[str, ...]
    emission: np.ndarray
    total: np.ndarray

    @pydantic.field_validator('contributions', mode='after')
    @classmethod
    def _check_contributions(cls, value: tuple[NumpyArray, ...]) -> tuple[np.ndarray, ...]:
        """Require at least one float64 (H, W, 3) array; keep read-only copies.

        Returns:
            tuple[np.ndarray, ...]: The copies.

        Raises:
            ValueError: If there are none.

        """
        if not value:
            message = 'contributions must hold at least the ambient light'
            raise ValueError(message)
        return tuple(_check_color_array(value=array, name='contributions') for array in value)

    @pydantic.field_validator('emission', mode='after')
    @classmethod
    def _check_emission(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (H, W, 3); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return _check_color_array(value=value, name='emission')

    @pydantic.field_validator('total', mode='after')
    @classmethod
    def _check_total(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (H, W, 3); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return _check_color_array(value=value, name='total')

    @pydantic.model_validator(mode='after')
    def _check_shapes_and_labels_agree(self) -> Self:
        """Require one shape for every array and one label per contribution.

        Returns:
            Self: These contributions.

        Raises:
            ValueError: If shapes differ or the label count is not the contribution count.

        """
        shapes = {array.shape for array in (*self.contributions, self.emission, self.total)}
        if len(shapes) != 1:
            message = 'contributions, emission and total must share one shape'
            raise ValueError(message)
        if len(self.labels) != len(self.contributions):
            message = 'there must be one label per contribution'
            raise ValueError(message)
        return self

    @pydantic.computed_field
    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of every array, usable as a cache key.

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(*self.contributions, self.emission, self.total)

    def as_surface(self, index: int) -> pygame.Surface:
        """Render one light's share in sRGB, clipped to 0-1, fully opaque.

        Args:
            index (int): The light's position in `contributions` (0 is the ambient light).

        Returns:
            pygame.Surface: A per-pixel-alpha surface of the same size.

        Raises:
            IndexError: If there is no contribution at that index.

        """
        if not 0 <= index < len(self.contributions):
            message = f'no contribution at index {index}; there are {len(self.contributions)}'
            raise IndexError(message)
        share = np.clip(self.contributions[index], 0.0, 1.0)
        colors = np.rint(linear_to_srgb(values=share) * _BYTE_MAXIMUM).astype(np.uint8)
        rows, columns, _ = share.shape
        surface = pygame.Surface((columns, rows), pygame.SRCALPHA, 32)
        pygame.surfarray.pixels3d(surface)[:] = colors.transpose(1, 0, 2)
        pygame.surfarray.pixels_alpha(surface)[:] = 255
        return surface


class LightingParameters(pydantic.BaseModel):
    """What every light model takes: whether the Blinn-Phong highlight is added."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    specular_enabled: bool = True


class ToonParameters(LightingParameters):
    """The toon model: how many flat bands the diffuse light is cut into (2 or more)."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    steps: int = pydantic.Field(default=3, ge=2)


class LightModelFunction(Protocol):
    """A diffuse model: n . l and the model's parameters to the share of light a pixel takes."""

    def __call__(self, *, cosine: np.ndarray, parameters: pydantic.BaseModel) -> np.ndarray:
        """Work out the diffuse share.

        Returns:
            np.ndarray: The share, same shape as `cosine`.

        """
        ...


def lambert(*, cosine: np.ndarray, parameters: pydantic.BaseModel) -> np.ndarray:
    """Lambert's cosine law, max(0, n . l).

    Returns:
        np.ndarray: The share.

    """
    del parameters  # every model takes them; Lambert's only setting (specular) is not its own
    return np.maximum(cosine, 0.0)


def half_lambert(*, cosine: np.ndarray, parameters: pydantic.BaseModel) -> np.ndarray:
    """Half-Lambert, (n . l * 0.5 + 0.5) ** 2: light wraps past the terminator.

    Returns:
        np.ndarray: The share.

    """
    del parameters  # every model takes them; half-Lambert's only setting is not its own
    return (cosine * 0.5 + 0.5) ** 2


def toon(*, cosine: np.ndarray, parameters: pydantic.BaseModel) -> np.ndarray:
    """Lambert cut into `steps` flat bands from 0 to 1.

    The lit range 0-1 of n . l is split into `steps` equal bands; band k (from 0) takes
    k / (steps - 1), so the darkest band is 0 and the band reaching n . l = 1 is fully lit.

    Returns:
        np.ndarray: The share, only ever one of the `steps` band values.

    Raises:
        TypeError: If the parameters are not `ToonParameters`.

    """
    if not isinstance(parameters, ToonParameters):
        message = f'toon takes ToonParameters, not {type(parameters).__name__}'
        raise TypeError(message)
    steps = parameters.steps
    band = np.minimum(np.floor(np.maximum(cosine, 0.0) * steps), steps - 1)
    return band / (steps - 1)


# Built whole in one call, so the registry is frozen from import on (see strategies.py).
LIGHT_MODELS: StrategyRegistry[LightModelFunction] = StrategyRegistry(
    strategies=(
        RegisteredStrategy(name='lambert', parameters=LightingParameters, function=lambert),
        RegisteredStrategy(
            name='half-lambert', parameters=LightingParameters, function=half_lambert
        ),
        RegisteredStrategy(name='toon', parameters=ToonParameters, function=toon),
    )
)


def _linear_color(*, color: SrgbColor, intensity: float) -> np.ndarray:
    """Decode an sRGB 0-255 light color to linear light, times its intensity.

    Returns:
        np.ndarray: The (3,) linear color.

    """
    return srgb_to_linear(values=np.array(color, dtype=np.float64) / _BYTE_MAXIMUM) * intensity


def _row_wise_dot(*, first: np.ndarray, second: np.ndarray) -> np.ndarray:
    """Dot (H, W, 3) vectors pixel by pixel.

    Returns:
        np.ndarray: (H, W).

    """
    return np.einsum('hwc,hwc->hw', first, second)


def _unit_or_zero(*, vectors: np.ndarray) -> np.ndarray:
    """Scale (H, W, 3) vectors to unit length; zero vectors stay zero.

    Returns:
        np.ndarray: The unit vectors.

    """
    lengths = np.linalg.norm(vectors, axis=2, keepdims=True)
    return np.divide(vectors, lengths, out=np.zeros_like(vectors), where=lengths > 0.0)


class _LitSurface(pydantic.BaseModel):
    """What every light's share is worked out against: the sprite's maps and the parameters."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    albedo: np.ndarray
    normals: np.ndarray
    materials: MaterialMaps
    parameters: LightingParameters


def _light_share(
    *,
    surface: _LitSurface,
    model: LightModelFunction,
    toward_light: np.ndarray,
    falloff: np.ndarray | float,
    color: np.ndarray,
) -> np.ndarray:
    """One directional or point light's contribution, emissive pixels cleared.

    Args:
        surface (_LitSurface): The sprite's maps and the parameters.
        model (LightModelFunction): The diffuse model.
        toward_light (np.ndarray): (H, W, 3) unit vectors toward the light (zero where none).
        falloff (np.ndarray | float): (H, W) falloff, or 1.0 for a directional light.
        color (np.ndarray): (3,) linear color times intensity.

    Returns:
        np.ndarray: (H, W, 3) linear contribution.

    """
    cosine = _row_wise_dot(first=surface.normals, second=toward_light)
    weight = model(cosine=cosine, parameters=surface.parameters) * falloff
    share = surface.albedo * color * weight[:, :, None]
    if surface.parameters.specular_enabled:
        materials = surface.materials
        half_vector = _unit_or_zero(vectors=toward_light + _TOWARD_VIEWER)
        facing = np.maximum(_row_wise_dot(first=surface.normals, second=half_vector), 0.0)
        highlight = np.where(
            cosine > 0.0,
            materials.specular_strength * facing**materials.shininess * falloff,
            0.0,
        )
        share += color * highlight[:, :, None]
    return np.where(surface.materials.emissive[:, :, None], 0.0, share)


def _directional_share(
    *, surface: _LitSurface, model: LightModelFunction, light: DirectionalLight
) -> np.ndarray:
    """A sun's contribution: the same vector toward it at every pixel, no falloff.

    Returns:
        np.ndarray: (H, W, 3) linear contribution.

    """
    toward_light = -np.array(light.unit_direction(), dtype=np.float64)
    return _light_share(
        surface=surface,
        model=model,
        toward_light=np.broadcast_to(toward_light, surface.normals.shape),
        falloff=1.0,
        color=_linear_color(color=light.color, intensity=light.intensity),
    )


def _point_share(
    *, surface: _LitSurface, model: LightModelFunction, light: SpriteSpacePointLight
) -> np.ndarray:
    """A point light's contribution, from each pixel's center in the play plane.

    Returns:
        np.ndarray: (H, W, 3) linear contribution.

    """
    rows, columns, _ = surface.normals.shape
    row_centers, column_centers = np.mgrid[0:rows, 0:columns].astype(np.float64) + 0.5
    offsets = np.stack(
        (
            light.x - column_centers,
            light.y - row_centers,
            np.full((rows, columns), light.height),
        ),
        axis=2,
    )
    distance = np.linalg.norm(offsets, axis=2)
    reference = max(light.height, light.minimum_distance)
    return _light_share(
        surface=surface,
        model=model,
        toward_light=_unit_or_zero(vectors=offsets),
        falloff=reference**2 / np.maximum(distance, light.minimum_distance) ** 2,
        color=_linear_color(color=light.color, intensity=light.intensity),
    )


class LightingInputs(pydantic.BaseModel):
    """One sprite's inputs to the light model: its maps and its lights, of one height and width."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    albedo: AlbedoMap
    normals: NormalMap
    materials: MaterialMaps
    lights: SpriteSpaceLights

    @pydantic.model_validator(mode='after')
    def _check_sizes_agree(self) -> Self:
        """Require the albedo, normals and materials to share one height and width.

        Returns:
            Self: These inputs.

        Raises:
            ValueError: If their heights or widths differ.

        """
        albedo_size = self.albedo.color.shape[:2]
        if not albedo_size == self.normals.normals.shape[:2] == self.materials.emissive.shape:
            message = 'albedo, normals and materials must share one height and width'
            raise ValueError(message)
        return self


def light_contributions(
    *, inputs: LightingInputs, model: str, parameters: pydantic.BaseModel
) -> LightContributions:
    """Work out every light's contribution to a sprite's color (see the module docstring).

    Args:
        inputs (LightingInputs): The sprite's albedo (its alpha never read), normals, materials
            and the lights relative to it, in native pixels.
        model (str): The model's name in `LIGHT_MODELS`.
        parameters (pydantic.BaseModel): The model's parameters.

    Returns:
        LightContributions: Each light's share, the emission and the total.

    Raises:
        TypeError: If the parameters are not the model's parameter model.

    """
    strategy = LIGHT_MODELS.get(name=model)
    # Exactly the model's own parameters: lambert refuses ToonParameters, its subclass.
    if type(parameters) is not strategy.parameters or not isinstance(
        parameters, LightingParameters
    ):
        message = (
            f'the {model!r} model takes {strategy.parameters.__name__}, '
            f'not {type(parameters).__name__}'
        )
        raise TypeError(message)
    # Light from the quantized lights, so every light set with one key lights byte for byte alike.
    albedo, materials, lights = inputs.albedo, inputs.materials, inputs.lights.quantized()
    surface = _LitSurface(
        albedo=albedo.color,
        normals=inputs.normals.normals,
        materials=materials,
        parameters=parameters,
    )
    glowing = materials.emissive[:, :, None]
    ambient = lights.ambient
    ambient_share = albedo.color * _linear_color(color=ambient.color, intensity=ambient.intensity)
    # The fixed summing order: ambient, the directionals, then the points, each as declared.
    contributions = (
        np.where(glowing, 0.0, ambient_share),
        *(
            _directional_share(surface=surface, model=strategy.function, light=light)
            for light in lights.directionals
        ),
        *(
            _point_share(surface=surface, model=strategy.function, light=light)
            for light in lights.points
        ),
    )
    labels = (
        'ambient',
        *(f'directional {index}' for index in range(len(lights.directionals))),
        *(f'point {index}' for index in range(len(lights.points))),
    )
    emission = np.where(glowing, albedo.color, 0.0)
    total = emission.copy()
    for share in contributions:
        total += share
    return LightContributions(
        contributions=contributions, labels=labels, emission=emission, total=total
    )
