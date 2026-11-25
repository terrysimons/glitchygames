"""The Mascot demo's controls: which keys move the owl, which play which emote, and the facings.

Pure data and small functions with no engine state, so the whole mapping can be checked on its
own. Every key is a physical key position (a scancode, the same place on every keyboard layout),
as ``glitchygames.input.action_map`` advises for positional controls.

The eight facings are the suffixes of the sprites' ``idle_``, ``walk_`` and ``fly_`` animations.
The screen's y axis points down, so "south" (``s``) faces the viewer and "north" (``n``) faces
away.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Final

import pygame

if TYPE_CHECKING:
    from glitchygames.input.state import InputSnapshot

# The facings, in the order the sprite files list them
FACINGS: Final[tuple[str, ...]] = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# The facing a new owl starts with: toward the viewer
DEFAULT_FACING: Final = 's'

# (horizontal, vertical) -> facing; each is -1, 0 or 1, and the pair (0, 0) is standing still
FACING_OF_DIRECTION: Final[dict[tuple[int, int], str]] = {
    (0, 1): 's',
    (1, 1): 'se',
    (1, 0): 'e',
    (1, -1): 'ne',
    (0, -1): 'n',
    (-1, -1): 'nw',
    (-1, 0): 'w',
    (-1, 1): 'sw',
}

# The numeric keypad's eight direction keys, laid out as a compass: 7 8 9 above 4 6 above 1 2 3.
# A diagonal key (7, 9, 1, 3) pushes both of its axes, so one key moves the owl diagonally just as
# two keys held together do. Scancodes, so Num Lock does not change them
KEYPAD_NORTH_WEST: Final = pygame.KSCAN_KP_7
KEYPAD_NORTH: Final = pygame.KSCAN_KP_8
KEYPAD_NORTH_EAST: Final = pygame.KSCAN_KP_9
KEYPAD_WEST: Final = pygame.KSCAN_KP_4
KEYPAD_EAST: Final = pygame.KSCAN_KP_6
KEYPAD_SOUTH_WEST: Final = pygame.KSCAN_KP_1
KEYPAD_SOUTH: Final = pygame.KSCAN_KP_2
KEYPAD_SOUTH_EAST: Final = pygame.KSCAN_KP_3

# The physical keys that push the owl each way (arrows, WASD and the keypad)
LEFT_SCANCODES: Final[tuple[int, ...]] = (
    pygame.KSCAN_LEFT,
    pygame.KSCAN_A,
    KEYPAD_WEST,
    KEYPAD_NORTH_WEST,
    KEYPAD_SOUTH_WEST,
)
RIGHT_SCANCODES: Final[tuple[int, ...]] = (
    pygame.KSCAN_RIGHT,
    pygame.KSCAN_D,
    KEYPAD_EAST,
    KEYPAD_NORTH_EAST,
    KEYPAD_SOUTH_EAST,
)
UP_SCANCODES: Final[tuple[int, ...]] = (
    pygame.KSCAN_UP,
    pygame.KSCAN_W,
    KEYPAD_NORTH,
    KEYPAD_NORTH_WEST,
    KEYPAD_NORTH_EAST,
)
DOWN_SCANCODES: Final[tuple[int, ...]] = (
    pygame.KSCAN_DOWN,
    pygame.KSCAN_S,
    KEYPAD_SOUTH,
    KEYPAD_SOUTH_WEST,
    KEYPAD_SOUTH_EAST,
)

# The ten emotes, in the order of the keys 1 to 9 and then 0
EMOTE_NAMES: Final[tuple[str, ...]] = (
    'emote_happy',
    'emote_laugh',
    'emote_love',
    'emote_surprised',
    'emote_confused',
    'emote_sad',
    'emote_angry',
    'emote_sleepy',
    'emote_thinking',
    'emote_idea',
)
EMOTE_SCANCODES: Final[tuple[int, ...]] = (
    pygame.KSCAN_1,
    pygame.KSCAN_2,
    pygame.KSCAN_3,
    pygame.KSCAN_4,
    pygame.KSCAN_5,
    pygame.KSCAN_6,
    pygame.KSCAN_7,
    pygame.KSCAN_8,
    pygame.KSCAN_9,
    pygame.KSCAN_0,
)
# Read-only: process state no code may change (tests/test_process_state_guard.py)
EMOTE_OF_SCANCODE: Final = MappingProxyType(dict(zip(EMOTE_SCANCODES, EMOTE_NAMES, strict=True)))
SWITCH_SCANCODE: Final = pygame.KSCAN_TAB
# The floor light's switch (graphics only; F is bound by no other control and by nothing in the
# engine, whose own keys are Esc, Q, the backtick and F3 and F4)
FLOOR_LIGHT_SCANCODE: Final = pygame.KSCAN_F
# The lighting modes' switch, Off, A, B and Off again (graphics only; L, like F, is bound by no
# other control and by nothing in the engine)
LIGHTING_MODE_SCANCODE: Final = pygame.KSCAN_L
# The lamps' way of combining lit pixels, per-pixel, per-patch, patch-average and per-pixel again
# (graphics only; C, like F and L, is bound by no other control and by nothing in the engine
# during play: the replay's own keys are only read in a replay, and the AI console's Ctrl+C only
# while it is open)
LIGHT_COMBINE_SCANCODE: Final = pygame.KSCAN_C
# The fireflies' flight, on or off (gameplay, recorded; G, like F, L and C, is bound by no other
# control and by nothing in the engine during play)
FIREFLY_FLIGHT_SCANCODE: Final = pygame.KSCAN_G

# The fly key: held with a direction the owl flies that way, held alone it hovers in place
FLY_SCANCODE: Final = pygame.KSCAN_SPACE
# Either Shift key held, in an event's modifier bits (Shift+Tab: the previous owl)
SHIFT_MODIFIERS: Final = pygame.KMOD_SHIFT


def axis_of_keys(
    *, snapshot: InputSnapshot, negative: tuple[int, ...], positive: tuple[int, ...]
) -> int:
    """Return one axis of the held direction keys: -1, 0 or 1.

    Args:
        snapshot: The frame's polled input.
        negative: The scancodes that push toward the axis's negative end.
        positive: The scancodes that push toward its positive end.

    Returns:
        -1 when only a negative key is held, 1 when only a positive key is held, else 0 (no key,
        or opposing keys that cancel).

    """
    toward_negative = any(snapshot.scancode_pressed(scancode=code) for code in negative)
    toward_positive = any(snapshot.scancode_pressed(scancode=code) for code in positive)
    return int(toward_positive) - int(toward_negative)


def held_direction(*, snapshot: InputSnapshot) -> tuple[int, int]:
    """Return the direction the held movement keys ask for.

    Args:
        snapshot: The frame's polled input.

    Returns:
        (horizontal, vertical), each -1, 0 or 1: right and down are positive, as on the screen.

    """
    return (
        axis_of_keys(snapshot=snapshot, negative=LEFT_SCANCODES, positive=RIGHT_SCANCODES),
        axis_of_keys(snapshot=snapshot, negative=UP_SCANCODES, positive=DOWN_SCANCODES),
    )


def fly_is_held(*, snapshot: InputSnapshot) -> bool:
    """Return whether the fly key (Space) is held: the owl flies, or hovers when not moving.

    Args:
        snapshot: The frame's polled input.

    Returns:
        True when Space is held.

    """
    return snapshot.scancode_pressed(scancode=FLY_SCANCODE)
