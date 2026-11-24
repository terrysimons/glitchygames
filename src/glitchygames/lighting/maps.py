"""Albedo: a sprite's flat color in linear light, with its alpha and coverage.

Maps are frozen pydantic models whose numpy arrays are made read-only after construction, so a
cached stage can never be changed by whoever reads it. Each map has a `fingerprint` (a hash of its
contents) for cache keys and renders as a picture with `as_surface()`.
"""

from __future__ import annotations

import copy
import functools
import hashlib
from typing import TYPE_CHECKING, Any, Self, override

import numpy as np
import numpy.typing as npt
import pydantic
import pygame

from glitchygames.lighting.color import linear_to_srgb, srgb_to_linear

if TYPE_CHECKING:
    from collections.abc import Mapping

type NumpyArray = npt.NDArray[Any]

_BYTE_MAXIMUM = 255.0
RGB_CHANNELS = 3


def fingerprint_arrays(*arrays: np.ndarray) -> str:
    """Hash arrays (dtype, shape and bytes) into a stable hex digest.

    Returns:
        str: The SHA-256 hex digest.

    """
    digest = hashlib.sha256()
    for array in arrays:
        digest.update(f'{array.dtype}{array.shape}'.encode())
        digest.update(np.ascontiguousarray(array).tobytes())
    return digest.hexdigest()


def frozen_copy(
    *, array: NumpyArray, dtype: type[np.generic], dimensions: int, name: str
) -> np.ndarray:
    """Copy an array into the required dtype and rank, read-only.

    Floating-point arrays are canonicalized: negative zeros become positive zeros, so values that
    compare equal also hash equal in `fingerprint_arrays`.

    Returns:
        np.ndarray: A non-writeable copy; the caller's array is left alone.

    Raises:
        ValueError: If the array is not already of the required dtype and rank.

    """
    if array.dtype != np.dtype(dtype):
        message = f'{name} must be a {np.dtype(dtype)} numpy array'
        raise ValueError(message)
    if array.ndim != dimensions:
        message = f'{name} must have {dimensions} dimensions, not {array.ndim}'
        raise ValueError(message)
    copied: NumpyArray = array.copy()
    if np.issubdtype(copied.dtype, np.floating):
        # Adding +0.0 turns -0.0 into +0.0 (and changes nothing else), so equal values always
        # have equal bytes and so equal fingerprints.
        copied += 0.0
    copied.flags.writeable = False
    return copied


class StageMap(pydantic.BaseModel):
    """Base of the frozen stage maps: copies are always revalidated, so arrays stay frozen."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    @override
    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        """Copy through validation, so changed arrays are checked, frozen and re-fingerprinted.

        Returns:
            Self: A new map built from this map's fields plus the update.

        """
        values = {name: getattr(self, name) for name in type(self).model_fields}
        values.update(update or {})
        return type(self).model_validate(copy.deepcopy(values) if deep else values)


class AlbedoMap(StageMap):
    """A sprite's color in linear light (H, W, 3), with alpha and an opaque mask."""

    color: np.ndarray
    alpha: np.ndarray
    opaque: np.ndarray

    @pydantic.field_validator('color', mode='after')
    @classmethod
    def _check_color(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (H, W, 3); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        Raises:
            ValueError: If the last axis is not 3.

        """
        copied = frozen_copy(array=value, dtype=np.float64, dimensions=3, name='color')
        if copied.shape[2] != RGB_CHANNELS:
            message = f'color must have {RGB_CHANNELS} channels'
            raise ValueError(message)
        return copied

    @pydantic.field_validator('alpha', mode='after')
    @classmethod
    def _check_alpha(cls, value: NumpyArray) -> np.ndarray:
        """Require uint8 (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.uint8, dimensions=2, name='alpha')

    @pydantic.field_validator('opaque', mode='after')
    @classmethod
    def _check_opaque(cls, value: NumpyArray) -> np.ndarray:
        """Require bool (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.bool_, dimensions=2, name='opaque')

    @pydantic.model_validator(mode='after')
    def _check_shapes_agree(self) -> Self:
        """Require all three arrays to share one height and width.

        Returns:
            Self: This map.

        Raises:
            ValueError: If the shapes differ.

        """
        if not self.color.shape[:2] == self.alpha.shape == self.opaque.shape:
            message = 'color, alpha and opaque must share one height and width'
            raise ValueError(message)
        return self

    @pydantic.computed_field
    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of the color and alpha, usable as a cache key.

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(self.color, self.alpha)

    def as_surface(self) -> pygame.Surface:
        """Render the albedo as an RGBA surface in sRGB.

        Returns:
            pygame.Surface: A per-pixel-alpha surface of the same size.

        """
        height, width = self.alpha.shape
        encoded = np.rint(linear_to_srgb(values=self.color) * _BYTE_MAXIMUM)
        rgb = np.clip(encoded, 0, 255).astype(np.uint8)
        surface = pygame.Surface((width, height), pygame.SRCALPHA, 32)
        pygame.surfarray.pixels3d(surface)[:] = rgb.transpose(1, 0, 2)
        pygame.surfarray.pixels_alpha(surface)[:] = self.alpha.T
        return surface


def albedo_from_surface(*, surface: pygame.Surface) -> AlbedoMap:
    """Read a surface's pixels into an albedo map.

    A surface without per-pixel alpha is opaque, except pixels equal to its colorkey (the magenta
    key), which read as transparent.

    Args:
        surface (pygame.Surface): The sprite's frame.

    Returns:
        AlbedoMap: Linear color, alpha and the opaque mask.

    """
    red_green_blue = pygame.surfarray.array3d(surface)
    if surface.get_flags() & pygame.SRCALPHA:
        alpha = pygame.surfarray.array_alpha(surface)
    else:
        alpha = np.full(red_green_blue.shape[:2], 255, dtype=np.uint8)
    colorkey = surface.get_colorkey()
    if colorkey is not None:
        is_key = np.all(
            red_green_blue == np.array(colorkey[:3], dtype=red_green_blue.dtype), axis=2
        )
        alpha = np.where(is_key, 0, alpha).astype(np.uint8)
    color = srgb_to_linear(
        values=red_green_blue.transpose(1, 0, 2).astype(np.float64) / _BYTE_MAXIMUM
    )
    alpha = np.ascontiguousarray(alpha.T, dtype=np.uint8)
    return AlbedoMap(color=color, alpha=alpha, opaque=alpha > 0)
