"""A scene that accepts every gamepad movement it doesn't use, so pads never trip it up.

The engine sends a scene every stick, hat, trackball, touchpad and sensor movement. Those it
leaves unhandled raise under ``--no-unhandled-events``, which this game's screen tests run with
(src/glitchygames/events/input_event_interfaces.py). This game's screens use only buttons, so
each of these is deliberately ignored. A screen that uses one overrides it. The raw device
events (a pad plugged in, remapped or unplugged) need nothing here: the engine's ``Scene``
handles them, and the screens learn about devices from ``on_input_device_added`` and
``on_input_device_removed`` (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, override

from glitchygames.scenes import Scene

if TYPE_CHECKING:
    from glitchygames.events.base import (
        ControllerAxisEvent,
        ControllerTouchpadEvent,
        HashableEvent,
        JoyAxisEvent,
        JoyBallEvent,
        JoyHatEvent,
    )


class PadTolerantScene(Scene):
    """A scene that ignores the pad movements this game's screens don't use."""

    @override
    def on_joy_axis_motion_event(self, event: JoyAxisEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_joy_ball_motion_event(self, event: JoyBallEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_joy_hat_motion_event(self, event: JoyHatEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_controller_axis_motion_event(self, event: ControllerAxisEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_controller_touchpad_down_event(self, event: ControllerTouchpadEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_controller_touchpad_motion_event(self, event: ControllerTouchpadEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_controller_touchpad_up_event(self, event: ControllerTouchpadEvent) -> None:
        """Ignore it: the screens use buttons only."""

    @override
    def on_controller_sensor_update_event(self, event: HashableEvent) -> None:
        """Ignore it: the screens use buttons only."""
