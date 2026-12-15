"""BuiltInScene: the base of the engine's own scenes, which ignores the events they do not use.

A game scene that leaves an event type unhandled keeps the base stub, which reports it
(``events.base.unhandled_event``: an ``UnhandledEventError`` under ``--no-unhandled-events``), so
the game's author learns of the gap. A built-in scene (the pause screen, the game-over screen,
the dialog scenes) is the engine's own: a game cannot add handlers to it, and the player can
move a stick, turn the mouse wheel or drop a file while it is up. So each built-in scene stands
on ``BuiltInScene``, which declares a silent handler, with its reason, for every event type no
built-in scene needs. A scene that does use one overrides it (the input dialogs' mouse
release), as any subclass does; without the flag a stub does nothing either, so a player sees no
change.

What the paused game must learn is kept for it by the scene manager before the takeover's
handler runs (``Scene.keep_input_for_scene_behind``: releases, the latest stick and hat values),
so a built-in scene ignoring an event never hides it from the scene it hands back.

A game's own subclass of a built-in scene (a reskinned game-over screen) inherits these, so the
flag no longer reports those events in it.

Guards: tests/scenes/test_builtin_scene.py (each handler here replaces a stub ``Scene`` falls
through to, never a handler it has); the invariant
tests/scenes/builtin_scenes/test_builtin_scenes_handle_every_event.py (every engine scene, given
every event type the engine dispatches with the flag on, raises nothing). Bug record:
bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Self, override

from glitchygames.scenes.scene import Scene

if TYPE_CHECKING:
    from glitchygames import events


class BuiltInScene(Scene):  # ruff: ignore[too-many-public-methods] - one handler per event type it ignores
    """A scene of the engine's own, which ignores on purpose the events it does not use."""

    # Gamepad motion: sticks, hats, trackballs, touchpads and motion sensors. A built-in scene is
    # driven by buttons and keys; the latest stick and hat values are kept for the paused game
    # (Scene.keep_input_for_scene_behind), which gets them at the hand-back

    @override
    def on_joy_axis_motion_event(self: Self, event: events.JoyAxisEvent) -> None:
        """Ignore a joystick axis: a built-in scene reads buttons, and the game keeps the value."""

    @override
    def on_joy_hat_motion_event(self: Self, event: events.JoyHatEvent) -> None:
        """Ignore a joystick hat: a built-in scene reads buttons, and the game keeps the value."""

    @override
    def on_joy_ball_motion_event(self: Self, event: events.JoyBallEvent) -> None:
        """Ignore a joystick trackball: a built-in scene reads buttons only."""

    @override
    def on_controller_axis_motion_event(self: Self, event: events.ControllerAxisEvent) -> None:
        """Ignore a controller axis: a built-in scene reads buttons; the game keeps the value."""

    @override
    def on_controller_touchpad_down_event(
        self: Self, event: events.ControllerTouchpadEvent
    ) -> None:
        """Ignore a touchpad press: a built-in scene reads buttons only."""

    @override
    def on_controller_touchpad_motion_event(
        self: Self, event: events.ControllerTouchpadEvent
    ) -> None:
        """Ignore a touchpad motion: a built-in scene reads buttons only."""

    @override
    def on_controller_touchpad_up_event(self: Self, event: events.ControllerTouchpadEvent) -> None:
        """Ignore a touchpad release: a built-in scene reads buttons only."""

    @override
    def on_controller_sensor_update_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore a motion sensor reading: a built-in scene reads buttons only."""

    # Keyboard: every key press and release also arrives as a chord (KeyboardEventManager)

    @override
    def on_key_chord_down_event(
        self: Self, event: events.KeyEvent, keys: tuple[events.KeyEvent, ...]
    ) -> None:
        """Ignore a key chord: a built-in scene acts on single keys (on_key_down_event)."""

    @override
    def on_key_chord_up_event(
        self: Self, event: events.KeyEvent, keys: tuple[events.KeyEvent, ...]
    ) -> None:
        """Ignore a key chord: a built-in scene acts on single keys (on_key_up_event)."""

    # Mouse: a built-in scene's widgets take the pointer and clicks through their sprites

    @override
    def on_mouse_motion_event(self: Self, event: events.MouseMotionEvent) -> None:
        """Ignore the pointer moving: widgets follow it through their sprites."""

    @override
    def on_mouse_wheel_event(self: Self, event: events.MouseWheelEvent) -> None:
        """Ignore the mouse wheel: no built-in scene scrolls."""

    @override
    def on_mouse_scroll_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Ignore the wheel as button 4: no built-in scene scrolls."""

    @override
    def on_mouse_scroll_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Ignore the wheel as button 5: no built-in scene scrolls."""

    @override
    def on_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Ignore a release no widget takes; one the paused game held is kept for it."""

    # A file or text dropped on the window

    @override
    def on_drop_begin_event(self: Self, event: events.DropEvent) -> None:
        """Ignore a drop beginning: no built-in scene takes a dropped file or text."""

    @override
    def on_drop_file_event(self: Self, event: events.DropFileEvent) -> None:
        """Ignore a dropped file: no built-in scene takes one."""

    @override
    def on_drop_text_event(self: Self, event: events.DropTextEvent) -> None:
        """Ignore dropped text: no built-in scene takes it."""

    @override
    def on_drop_complete_event(self: Self, event: events.DropEvent) -> None:
        """Ignore a drop ending: no built-in scene takes a dropped file or text."""

    # The application's life on a mobile system

    @override
    def on_app_terminating_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: the engine quits on the QUIT that follows."""

    @override
    def on_app_low_memory_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: a built-in scene holds nothing it could free."""

    @override
    def on_app_will_enter_background_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: the game behind a built-in scene is already paused."""

    @override
    def on_app_did_enter_background_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: the game behind a built-in scene is already paused."""

    @override
    def on_app_will_enter_foreground_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: a built-in scene stays up until the player leaves it."""

    @override
    def on_app_did_enter_foreground_event(self: Self, event: events.HashableEvent) -> None:
        """Ignore it: a built-in scene stays up until the player leaves it."""

    # MIDI and the legacy focus event

    @override
    def on_midi_in_event(self: Self, event: events.MidiEvent) -> None:
        """Ignore MIDI in: no built-in scene plays or reads MIDI."""

    @override
    def on_midi_out_event(self: Self, event: events.MidiEvent) -> None:
        """Ignore MIDI out: no built-in scene plays or reads MIDI."""

    @override
    def on_active_event(self: Self, event: events.ActiveEvent) -> None:
        """Ignore SDL 1's focus event: the window focus events are handled instead."""
