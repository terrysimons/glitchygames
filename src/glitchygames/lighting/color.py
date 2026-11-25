"""The standard piecewise sRGB transfer curve, shared by every lighting stage, and the channels."""

from __future__ import annotations

import enum

import numpy as np


class RgbChannel(enum.IntEnum):
    """A color channel's index on an array's last axis: red, green, blue."""

    RED = 0
    GREEN = 1
    BLUE = 2


# Constants of the sRGB standard (IEC 61966-2-1).
_SRGB_LINEAR_THRESHOLD = 0.04045
_LINEAR_THRESHOLD = 0.0031308
_LINEAR_SLOPE = 12.92
_CURVE_OFFSET = 0.055
_CURVE_EXPONENT = 2.4


def srgb_to_linear(*, values: np.ndarray) -> np.ndarray:
    """Convert sRGB values in 0-1 to linear light.

    Args:
        values (np.ndarray): sRGB values, 0-1.

    Returns:
        np.ndarray: Linear values, float64, same shape.

    """
    encoded = np.asarray(values, dtype=np.float64)
    return np.where(
        encoded <= _SRGB_LINEAR_THRESHOLD,
        encoded / _LINEAR_SLOPE,
        ((encoded + _CURVE_OFFSET) / (1.0 + _CURVE_OFFSET)) ** _CURVE_EXPONENT,
    )


def linear_to_srgb(*, values: np.ndarray) -> np.ndarray:
    """Convert linear light in 0-1 to sRGB.

    Args:
        values (np.ndarray): Linear values, 0-1.

    Returns:
        np.ndarray: sRGB values, float64, same shape.

    """
    linear = np.asarray(values, dtype=np.float64)
    return np.where(
        linear <= _LINEAR_THRESHOLD,
        linear * _LINEAR_SLOPE,
        (1.0 + _CURVE_OFFSET) * np.power(np.maximum(linear, 0.0), 1.0 / _CURVE_EXPONENT)
        - _CURVE_OFFSET,
    )
