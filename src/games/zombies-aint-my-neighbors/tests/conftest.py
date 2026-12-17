"""The game's tests run on its own display size: 800x480, as the game runs by default.

A seeded test that fails (by an assertion or any exception) reports its seed and where to save
it through the engine's helper, glitchygames/testing/regressed_seeds.py, which the root conftest
loads (the owner's rule, 2026-11-15).
"""

from __future__ import annotations

import pygame
import pytest

from glitchygames.display_mode import set_display_mode

SCREEN_SIZE = (800, 480)


@pytest.fixture(autouse=True)
def display():
    """The game's display: 800x480."""
    if not pygame.get_init():
        pygame.init()
    surface = pygame.display.get_surface()
    if surface is None or surface.get_size() != SCREEN_SIZE:
        set_display_mode(size=SCREEN_SIZE)
