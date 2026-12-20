"""What the browser games' touch buttons press, shared by the touch-control tests.

The page (browser/touch_controls.js) turns each button of a layout
(scripts/build_browser_bundle.py ``TOUCH_LAYOUTS``) into the key events of the key it names. The
engine's tests/test_browser_touch_controls.py checks the layouts and the boot config; each game's
own ``test_<distribution>_touch_controls.py`` checks that its buttons press keys its scenes bind.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from glitchygames.input.action_map import SETTINGS_KEY

if TYPE_CHECKING:
    from scripts.build_browser_bundle import TouchButton, TouchLayout

    from glitchygames.input import ActionMap

# The pygame scancode of each key a touch button can press (its DOM KeyboardEvent.code)
SCANCODE_BY_CODE = {
    'ArrowUp': pygame.KSCAN_UP,
    'ArrowDown': pygame.KSCAN_DOWN,
    'ArrowLeft': pygame.KSCAN_LEFT,
    'ArrowRight': pygame.KSCAN_RIGHT,
    'Space': pygame.KSCAN_SPACE,
    'Escape': pygame.KSCAN_ESCAPE,
    'KeyW': pygame.KSCAN_W,
    'KeyS': pygame.KSCAN_S,
    'KeyP': pygame.KSCAN_P,
    'Enter': pygame.KSCAN_RETURN,
    'ShiftLeft': pygame.KSCAN_LSHIFT,
    'KeyJ': pygame.KSCAN_J,
    'KeyK': pygame.KSCAN_K,
}

# The shared screens' quit key, never a game's button: a Pause button on it would pause nothing
# and quit from the pause screen (the owner, 2026-12-19). tests/test_browser_touch_controls.py
# keeps it off every layout; each game's touch test checks its Pause button presses its pause
SHARED_SCREEN_QUIT_CODE = 'Escape'
# The shared screens' resume (or restart) key
SHARED_SCREEN_RESUME_CODE = 'Space'
# The shared pause and game-over screens' keys (scenes/builtin_scenes: Space, Esc). They answer
# only "does a screen of the page read this key" (assert_every_button_presses_a_key_its_scenes_read)
SHARED_SCREEN_CODES = frozenset({SHARED_SCREEN_RESUME_CODE, SHARED_SCREEN_QUIT_CODE})
# The label of the button that pauses the game
PAUSE_LABEL = 'Pause'


def bound_scancodes(*action_maps: ActionMap) -> set[int]:
    """Return every scancode the action maps bind.

    Returns:
        The scancodes.

    """
    return {
        binding['scancode']
        for action_map in action_maps
        for action, bindings in action_map.to_dict().items()
        # The map's settings (input mode, deadzone) ride along under SETTINGS_KEY: no binding
        if action != SETTINGS_KEY
        for binding in bindings
        if 'scancode' in binding
    }


def layout_buttons(layout: TouchLayout) -> list[TouchButton]:
    """Return every button of a layout (gaps left out).

    Returns:
        The buttons, cluster by cluster.

    """
    return [
        button
        for rows in (layout.left, layout.center, layout.right)
        for row in rows
        for button in row
        if button is not None
    ]


def scancodes_bound_to(*action_maps: ActionMap, action: str) -> set[int]:
    """Return every scancode the action maps bind to one action.

    Returns:
        The scancodes.

    """
    return {
        binding['scancode']
        for action_map in action_maps
        for binding in action_map.to_dict().get(action, [])
        if 'scancode' in binding
    }


def the_pause_button(layout: TouchLayout) -> TouchButton:
    """Return the layout's one Pause button.

    Returns:
        The button labeled ``PAUSE_LABEL``.

    Raises:
        AssertionError: The layout has no Pause button, or several.

    """
    pause_buttons = [button for button in layout_buttons(layout) if button.label == PAUSE_LABEL]
    if len(pause_buttons) != 1:
        message = f'expected one {PAUSE_LABEL} button, found {pause_buttons}'
        raise AssertionError(message)
    return pause_buttons[0]


def assert_the_pause_button_presses_the_games_pause(
    *, layout: TouchLayout, pause_scancodes: list[set[int]]
) -> None:
    """Assert the layout's Pause button presses a key bound to the game's pause action.

    Args:
        layout: The game's touch layout.
        pause_scancodes: For each gameplay scene the button pauses, the scancodes its pause
            action binds (``scancodes_bound_to``).

    """
    button = the_pause_button(layout)
    for scancodes in pause_scancodes:
        assert scancodes, 'the scene binds no key to its pause action'
        assert SCANCODE_BY_CODE[button.code] in scancodes, button


def assert_every_button_presses_a_key_its_scenes_read(
    *, layout: TouchLayout, scene_scancodes: list[set[int]]
) -> None:
    """Assert each button presses a key every one of the page's scenes reads.

    A key is read when the scene's action maps bind it, or when it is one of the shared pause
    and game-over screens' keys (``SHARED_SCREEN_CODES``).

    Args:
        layout: The game's touch layout.
        scene_scancodes: For each scene that takes the page's buttons, the scancodes it binds.

    """
    shared = {SCANCODE_BY_CODE[code] for code in SHARED_SCREEN_CODES}
    for scancodes in scene_scancodes:
        readable = scancodes | shared

        for button in layout_buttons(layout):
            assert SCANCODE_BY_CODE[button.code] in readable, button
