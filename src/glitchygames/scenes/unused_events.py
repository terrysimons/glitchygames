"""The events a built-in engine scene deliberately ignores: one declared table, one decorator.

A game scene that leaves an event type unhandled keeps the base stub, which reports it
(``events.base.unhandled_event``: an ``UnhandledEventError`` under ``--no-unhandled-events``), so
the game's author learns of the gap. A built-in scene (the pause screen, the game-over screen,
the dialog scenes) is the engine's own: a game cannot add handlers to it, and the player can
move a stick, turn the mouse wheel or drop a file while it is up. So each built-in scene either
handles an event type or ignores it on purpose, and ``IGNORED_BY_BUILT_IN_SCENES`` names every
handler ignored that way, with the reason.

``ignores_unused_events`` gives a built-in scene class a no-op for each handler in the table that
the class still answers with a base stub. A handler the class or one of its bases defines (a
dialog's mouse release, the pause screen's gamepad buttons) is never replaced, so ignoring never
swallows an event a scene uses. Without ``--no-unhandled-events`` a stub does nothing either, so
ignoring changes nothing a player sees.

What the paused game must learn is kept for it by the scene manager before the takeover's
handler runs (``Scene.keep_input_for_scene_behind``: releases, the latest stick and hat values),
so a takeover ignoring an event never hides it from the scene it hands back.

The invariant (tests/scenes/builtin_scenes/test_builtin_scenes_handle_every_event.py): every
engine ``Scene`` subclass, given every event type the engine dispatches with the flag on, raises
nothing. Bug record: bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from glitchygames.scenes.scene import Scene

# Where the base stubs live: a handler a scene answers from one of these is unhandled
_EVENT_STUB_MODULE_PREFIX = 'glitchygames.events.'
_EVENT_STUB_CLASS_SUFFIX = 'EventStubs'

# The attribute an ignoring no-op carries: the reason it ignores its event
IGNORED_EVENT_REASON_ATTRIBUTE = 'ignored_event_reason'

_PAD_MOTION = 'a built-in scene is driven by buttons and keys only'
_HELD_FOR_THE_GAME = (
    '; the latest value is kept for the paused game, which gets it at the hand-back'
)

# Every handler a built-in scene ignores when it has none of its own, and why
IGNORED_BY_BUILT_IN_SCENES: Mapping[str, str] = MappingProxyType({
    # Gamepad motion: sticks, hats, trackballs, touchpads and motion sensors
    'on_joy_axis_motion_event': _PAD_MOTION + _HELD_FOR_THE_GAME,
    'on_joy_hat_motion_event': _PAD_MOTION + _HELD_FOR_THE_GAME,
    'on_joy_ball_motion_event': _PAD_MOTION,
    'on_controller_axis_motion_event': _PAD_MOTION + _HELD_FOR_THE_GAME,
    'on_controller_touchpad_down_event': _PAD_MOTION,
    'on_controller_touchpad_motion_event': _PAD_MOTION,
    'on_controller_touchpad_up_event': _PAD_MOTION,
    'on_controller_sensor_update_event': _PAD_MOTION,
    # Keyboard: every key press and release also arrives as a chord (KeyboardEventManager)
    'on_key_chord_down_event': 'a built-in scene acts on single keys (on_key_down_event)',
    'on_key_chord_up_event': 'a built-in scene acts on single keys (on_key_up_event)',
    # Mouse: a built-in scene's widgets take clicks through their sprites
    'on_mouse_motion_event': 'the pointer moving: widgets follow it through their sprites',
    'on_mouse_wheel_event': 'no built-in scene scrolls',
    'on_mouse_scroll_up_event': 'no built-in scene scrolls (the wheel as button 4)',
    'on_mouse_scroll_down_event': 'no built-in scene scrolls (the wheel as button 5)',
    'on_mouse_button_up_event': (
        'a release with no widget under it; a release the paused game held is kept for it'
    ),
    # A file or text dropped on the window
    'on_drop_begin_event': 'no built-in scene takes a dropped file or text',
    'on_drop_file_event': 'no built-in scene takes a dropped file',
    'on_drop_text_event': 'no built-in scene takes dropped text',
    'on_drop_complete_event': 'no built-in scene takes a dropped file or text',
    # The application's life on a mobile system
    'on_app_terminating_event': 'the engine quits on QUIT, which follows it',
    'on_app_low_memory_event': 'a built-in scene holds nothing it could free',
    'on_app_will_enter_background_event': 'the game behind a built-in scene is already paused',
    'on_app_did_enter_background_event': 'the game behind a built-in scene is already paused',
    'on_app_will_enter_foreground_event': 'a built-in scene stays up until the player leaves it',
    'on_app_did_enter_foreground_event': 'a built-in scene stays up until the player leaves it',
    # MIDI and the legacy focus event
    'on_midi_in_event': 'no built-in scene plays or reads MIDI',
    'on_midi_out_event': 'no built-in scene plays or reads MIDI',
    'on_active_event': 'SDL 1 focus; the window focus events are handled instead',
})


def is_event_stub(*, scene_class: type, handler_name: str) -> bool:
    """Report whether the class answers a handler with a base stub (it reports the event unhandled).

    Args:
        scene_class: The scene class.
        handler_name: The handler (``on_mouse_wheel_event``, ...).

    Returns:
        True when the nearest class defining the handler is one of the ``*EventStubs`` classes.

    Raises:
        AttributeError: If no class in the scene class's hierarchy defines the handler.

    """
    for defining_class in scene_class.__mro__:
        if handler_name in defining_class.__dict__:
            return defining_class.__module__.startswith(
                _EVENT_STUB_MODULE_PREFIX
            ) and defining_class.__name__.endswith(_EVENT_STUB_CLASS_SUFFIX)
    message = f'{scene_class.__name__} has no handler {handler_name}'
    raise AttributeError(message)


def _ignoring(*, handler_name: str, reason: str) -> Callable[..., None]:
    """Return a no-op handler that ignores its event, carrying the reason.

    Returns:
        The handler.

    """

    def ignore(_scene: Scene, *_arguments: object, **_keyword_arguments: object) -> None:
        """Ignore the event (``IGNORED_BY_BUILT_IN_SCENES`` holds the reason)."""

    ignore.__name__ = handler_name
    ignore.__qualname__ = f'ignores_unused_events.{handler_name}'
    ignore.__doc__ = f'Ignore the event: {reason}.'
    setattr(ignore, IGNORED_EVENT_REASON_ATTRIBUTE, reason)
    return ignore


def ignores_unused_events[SceneClass: type[Scene]](scene_class: SceneClass) -> SceneClass:
    """Make a built-in scene class ignore each event of ``IGNORED_BY_BUILT_IN_SCENES`` it lacks.

    Only a handler the class answers with a base stub gets the no-op; a handler the class or one
    of its bases defines is left as it is.

    Args:
        scene_class: The built-in scene class.

    Returns:
        The same class.

    """
    for handler_name, reason in IGNORED_BY_BUILT_IN_SCENES.items():
        if is_event_stub(scene_class=scene_class, handler_name=handler_name):
            setattr(scene_class, handler_name, _ignoring(handler_name=handler_name, reason=reason))
    return scene_class
