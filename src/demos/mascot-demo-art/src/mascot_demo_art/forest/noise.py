"""Deterministic noise for the forest's drawings: irregular, but the same on every run.

``hash_unit`` gives each integer pixel (and seed) a value in [0, 1] from an integer hash, so a
speckle or a ragged edge looks scattered without a regular stride; ``value_noise`` interpolates
those values over a grid of cells, for shapes that wander smoothly (the tree line, clusters). No
random generator is used: the art is the same file on every build.
"""

from __future__ import annotations

from typing import Final

# The hash's odd multipliers (large primes) and its 32-bit mask
X_MULTIPLIER: Final = 374_761_393
Y_MULTIPLIER: Final = 668_265_263
SEED_MULTIPLIER: Final = 2_246_822_519
MIXING_MULTIPLIER: Final = 1_274_126_177
MASK_32_BITS: Final = 0xFFFF_FFFF


def hash_unit(*, x: int, y: int, seed: int) -> float:
    """Return a pixel's hashed value in [0, 1], the same for the same pixel and seed.

    Args:
        x: The column.
        y: The row.
        seed: Which of the independent noises (each use passes its own).

    Returns:
        The value.

    """
    # Each coordinate is mixed in after the previous one is scrambled, so neighbors along a line
    # (or a diagonal) of the grid share no pattern
    value = _scramble(value=seed * SEED_MULTIPLIER)
    value = _scramble(value=value ^ ((x * X_MULTIPLIER) & MASK_32_BITS))
    value = _scramble(value=value ^ ((y * Y_MULTIPLIER) & MASK_32_BITS))
    return value / MASK_32_BITS


def _scramble(*, value: int) -> int:
    """Return a 32-bit value with its bits mixed (xor-shift and multiply, twice).

    Returns:
        The scrambled value.

    """
    value &= MASK_32_BITS
    value = ((value ^ (value >> 15)) * MIXING_MULTIPLIER) & MASK_32_BITS
    value = ((value ^ (value >> 13)) * X_MULTIPLIER) & MASK_32_BITS
    return value ^ (value >> 16)


def value_noise(*, x: float, y: float, cell_size: float, seed: int) -> float:
    """Return smooth noise in [0, 1]: ``hash_unit`` at cell corners, smoothly interpolated.

    Args:
        x: The column (any real number).
        y: The row.
        cell_size: How many pixels one cell of the noise spans (larger: smoother).
        seed: Which noise.

    Returns:
        The value.

    """
    cell_x = x / cell_size
    cell_y = y / cell_size
    left = int(cell_x // 1)
    top = int(cell_y // 1)
    across = _smooth_step(fraction=cell_x - left)
    down = _smooth_step(fraction=cell_y - top)
    upper = _mix(
        start=hash_unit(x=left, y=top, seed=seed),
        end=hash_unit(x=left + 1, y=top, seed=seed),
        fraction=across,
    )
    lower = _mix(
        start=hash_unit(x=left, y=top + 1, seed=seed),
        end=hash_unit(x=left + 1, y=top + 1, seed=seed),
        fraction=across,
    )
    return _mix(start=upper, end=lower, fraction=down)


def _smooth_step(*, fraction: float) -> float:
    """Return 3f^2 - 2f^3: a fraction eased in and out, so cells join without creases.

    Returns:
        The eased fraction.

    """
    return fraction * fraction * (3 - 2 * fraction)


def _mix(*, start: float, end: float, fraction: float) -> float:
    """Return the value ``fraction`` of the way from ``start`` to ``end``.

    Returns:
        The value.

    """
    return start + (end - start) * fraction
