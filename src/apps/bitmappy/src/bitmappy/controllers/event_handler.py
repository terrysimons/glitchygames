"""Controller and joystick event handling for the Bitmappy editor.

Manages all controller/joystick input, multi-controller support, visual indicators,
continuous movement, and mode switching. Extracted from BitmapEditorScene to reduce
class complexity.

Bitmappy uses mapped game controllers only (the owner, 2026-12-07), read on SDL's controller
layer: their events (``on_controller_*``), and their positions from the frame's snapshot's
controller layer (``controller_axis``, ``controller_button``), never the joystick layer's axes
or buttons, whose order, rest and range SDL does not promise (SDL_joystick.h). In the default
auto mode the engine drops a mapped pad's joystick-layer copy of each event; a joystick with no
mapping gets no slot (``MultiControllerManager.scan_for_controllers``), so the ``on_joy_*``
handlers do nothing but log.

Domain-specific operations are provided by composition delegates:
- CanvasOperations: Canvas painting, erasing, movement, line drawing
- SliderOperations: Slider navigation and value adjustment
- VisualIndicators: Visual indicator rendering and collision avoidance
- FilmStripOperations: Film strip navigation and frame selection
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pygame

from bitmappy.constants import (
    CONTROLLER_TRIGGER_FULLY_PULLED,
    HAT_INPUT_MAGNITUDE_THRESHOLD,
    JOYSTICK_HAT_DOWN,
    JOYSTICK_HAT_LEFT,
    JOYSTICK_HAT_RIGHT,
    JOYSTICK_HAT_UP,
)
from bitmappy.controllers.canvas_operations import CanvasOperations
from bitmappy.controllers.film_strip_operations import FilmStripOperations
from bitmappy.controllers.modes import ControllerMode
from bitmappy.controllers.selection import (
    ControllerSelection,
)
from bitmappy.controllers.slider_operations import SliderOperations
from bitmappy.controllers.visual_indicators import VisualIndicators
from bitmappy.history.commands import ControllerModeCommand, ControllerPositionCommand
from glitchygames import (
    clock,
    events,
)
from glitchygames.checks import required
from glitchygames.input.state import current_input

if TYPE_CHECKING:
    from bitmappy.controllers.manager import ControllerInfo
    from bitmappy.protocols import EditorContext
    from glitchygames.sprites import BitmappySprite

# The hat positions that name a direction (diagonals name none)
HAT_DIRECTION_NAMES: dict[tuple[int, int], str] = {
    JOYSTICK_HAT_UP: 'up',
    JOYSTICK_HAT_RIGHT: 'right',
    JOYSTICK_HAT_DOWN: 'down',
    JOYSTICK_HAT_LEFT: 'left',
}


# Module-level, so its handler is added once: added in __init__, each instance added another
# to the one shared logger, never removed (3,545 over Bitmappy's tests, 2026-11-23)
CONTROLLER_EVENT_HANDLER_LOG = logging.getLogger('game.tools.bitmappy.controllers.event_handler')
CONTROLLER_EVENT_HANDLER_LOG.addHandler(logging.NullHandler())


class ControllerEventHandler:  # ruff: ignore[too-many-public-methods]
    """Manages controller/joystick event handling for the Bitmappy editor.

    Handles all controller input, multi-controller support, visual indicators,
    continuous movement, and mode switching. Operates on editor state via
    the editor reference passed at construction time.

    Domain-specific operations are provided by composition delegates:
    - canvas: Canvas painting, erasing, movement, line drawing
    - slider: Slider navigation and value adjustment
    - indicators: Visual indicator rendering and collision avoidance
    - film_strip: Film strip navigation and frame selection
    """

    def __init__(self, editor: EditorContext) -> None:
        """Initialize the ControllerEventHandler.

        Args:
            editor: The editor context providing access to shared state.

        """
        self.editor = editor
        self.log = CONTROLLER_EVENT_HANDLER_LOG

        # Controller-specific state
        self.controller_drags: dict[int, dict[str, Any]] = {}
        self.slider_continuous_adjustments: dict[int, dict[str, Any]] = {}
        self.canvas_continuous_movements: dict[int, dict[str, Any]] = {}
        self.slider_indicator_sprites: dict[int, Any] = {}
        self.slider_indicators: dict[int, BitmappySprite] = {}
        self.film_strip_controller_selections: dict[str, Any] = {}

        # Composition delegates
        self.canvas = CanvasOperations(handler=self)
        self.slider = SliderOperations(handler=self)
        self.indicators = VisualIndicators(handler=self)
        self.film_strip = FilmStripOperations(handler=self)

    # ──────────────────────────────────────────────────────────────────────
    # Public interface for editor delegation
    # ──────────────────────────────────────────────────────────────────────

    def render_visual_indicators(self) -> None:
        """Render visual indicators (called from editor render)."""
        self.indicators.render_visual_indicators()

    def update_continuous_movements(self) -> None:
        """Update continuous canvas movements (called from editor update)."""
        self.canvas.update_canvas_continuous_movements()

    def update_continuous_adjustments(self) -> None:
        """Update continuous slider adjustments (called from editor update)."""
        self.slider.update_slider_continuous_adjustments()

    # ──────────────────────────────────────────────────────────────────────
    # Public delegation to canvas operations
    # ──────────────────────────────────────────────────────────────────────

    def handle_controller_drag_end(self, controller_id: int) -> None:
        """Handle the end of a controller drag operation."""
        self.canvas.handle_controller_drag_end(controller_id)

    def canvas_paint_at_controller_position(
        self,
        controller_id: int,
        *,
        force: bool = False,
    ) -> None:
        """Paint at the controller's current canvas position."""
        self.canvas.canvas_paint_at_controller_position(controller_id, force=force)

    def start_canvas_continuous_movement(
        self,
        controller_id: int,
        dx: int,
        dy: int,
    ) -> None:
        """Start continuous canvas movement with acceleration."""
        self.canvas.start_canvas_continuous_movement(controller_id, dx, dy)

    def stop_canvas_continuous_movement(self, controller_id: int) -> None:
        """Stop continuous canvas movement."""
        self.canvas.stop_canvas_continuous_movement(controller_id)

    def canvas_paint_horizontal_line(self, controller_id: int, distance: int) -> None:
        """Paint a horizontal line of pixels starting from the controller's current position."""
        self.canvas.canvas_paint_horizontal_line(controller_id, distance)

    def canvas_paint_vertical_line(self, controller_id: int, distance: int) -> None:
        """Paint a vertical line of pixels starting from the controller's current position."""
        self.canvas.canvas_paint_vertical_line(controller_id, distance)

    def canvas_jump_horizontal(self, controller_id: int, distance: int) -> None:
        """Jump horizontally without painting pixels."""
        self.canvas.canvas_jump_horizontal(controller_id, distance)

    def canvas_jump_vertical(self, controller_id: int, distance: int) -> None:
        """Jump vertically without painting pixels."""
        self.canvas.canvas_jump_vertical(controller_id, distance)

    # ──────────────────────────────────────────────────────────────────────
    # Public delegation to slider operations
    # ──────────────────────────────────────────────────────────────────────

    def handle_slider_mode_navigation(
        self,
        direction: str,
        controller_id: int | None = None,
    ) -> None:
        """Handle arrow key navigation between slider modes."""
        self.slider.handle_slider_mode_navigation(direction, controller_id)

    def start_slider_continuous_adjustment(
        self,
        controller_id: int,
        direction: int,
    ) -> None:
        """Start continuous slider adjustment with acceleration."""
        self.slider.start_slider_continuous_adjustment(controller_id, direction)

    def stop_slider_continuous_adjustment(self, controller_id: int) -> None:
        """Stop continuous slider adjustment."""
        self.slider.stop_slider_continuous_adjustment(controller_id)

    # ──────────────────────────────────────────────────────────────────────
    # Public delegation to visual indicators
    # ──────────────────────────────────────────────────────────────────────

    def update_controller_visual_indicator_for_mode(
        self,
        controller_id: int,
        new_mode: ControllerMode,
    ) -> None:
        """Update visual indicator for controller's new mode."""
        self.indicators.update_controller_visual_indicator_for_mode(controller_id, new_mode)

    def update_controller_canvas_visual_indicator(self, controller_id: int) -> None:
        """Update the visual indicator for a controller's canvas position."""
        self.indicators.update_controller_canvas_visual_indicator(controller_id)

    # ──────────────────────────────────────────────────────────────────────
    # Public delegation to film strip operations
    # ──────────────────────────────────────────────────────────────────────

    def multi_controller_activate(self, controller_id: int) -> None:
        """Activate a controller for navigation."""
        self.film_strip.multi_controller_activate(controller_id)

    def multi_controller_previous_frame(self, controller_id: int) -> None:
        """Move to previous frame for a controller."""
        self.film_strip.multi_controller_previous_frame(controller_id)

    def multi_controller_next_frame(self, controller_id: int) -> None:
        """Move to next frame for a controller."""
        self.film_strip.multi_controller_next_frame(controller_id)

    def multi_controller_previous_animation(self, controller_id: int) -> None:
        """Move to previous animation for a controller."""
        self.film_strip.multi_controller_previous_animation(controller_id)

    def multi_controller_next_animation(self, controller_id: int) -> None:
        """Move to next animation for a controller."""
        self.film_strip.multi_controller_next_animation(controller_id)

    def multi_controller_select_current_frame(self, controller_id: int) -> None:
        """Select the current frame that the controller is pointing to."""
        self.film_strip.multi_controller_select_current_frame(controller_id)

    def multi_controller_toggle_onion_skinning(self, controller_id: int) -> None:
        """Toggle onion skinning for the controller's selected frame."""
        self.film_strip.multi_controller_toggle_onion_skinning(controller_id)

    def multi_controller_toggle_selected_frame_visibility(self, controller_id: int) -> None:
        """Toggle visibility of the selected frame on the canvas for comparison."""
        self.film_strip.multi_controller_toggle_selected_frame_visibility(controller_id)

    def reinitialize_multi_controller_system(
        self,
        preserved_controller_selections: dict[int, tuple[str, int]] | None = None,
    ) -> None:
        """Reinitialize the multi-controller system when film strips are reconstructed."""
        self.film_strip.reinitialize_multi_controller_system(preserved_controller_selections)

    # ──────────────────────────────────────────────────────────────────────
    # Following the connected controllers
    # ──────────────────────────────────────────────────────────────────────

    def scan_for_controllers(self) -> None:
        """Follow the engine's mapped controllers, dropping the state of every slot freed."""
        self.editor.multi_controller_manager.scan_for_controllers(
            input_devices=self.editor.input_devices,
            on_slot_freed=self.forget_slot,
            on_slot_taken=self.set_up_slot,
        )

    def set_up_slot(self, controller_info: ControllerInfo) -> None:
        """Set up a slot for the controller that now holds it: the one path for a found pad.

        It gets a fresh, active selection on the first animation's frame 0 and Film Strip mode,
        so its first press (even one in the frame it was found) acts: A selects that frame, and
        Start activates the pad and gives it its color. The scan calls this for every controller it
        gives a slot; the render calls it for a known slot left without a selection (a scene
        recreated around the manager's controllers). ``forget_slot`` is its counterpart.

        Args:
            controller_info: The controller and the slot it holds.

        """
        controller_id = controller_info.controller_id
        selection = ControllerSelection(
            controller_id,
            controller_info.instance_id,
            frames=self.editor.frames_by_animation,
        )
        selection.activate()
        self.film_strip.place_on_the_first_animation(selection)
        self.editor.controller_selections[controller_id] = selection
        self.editor.mode_switcher.register_controller(controller_id, ControllerMode.FILM_STRIP)
        self.log.debug(
            'Controller slot %s set up for instance %s (Film Strip)',
            controller_id,
            controller_info.instance_id,
        )

    def forget_slot(self, controller_id: int) -> None:
        """Drop everything kept for a slot whose controller left, so its next occupant starts fresh.

        A drag in progress ends as a release would (its pixels stay one undo step), and the
        continuous movements stop; then the slot's mode and trigger history, selection, drag
        record, indicators and its controller steps in the undo and redo history go. Slots are
        the lowest free one, so the next occupant is often another pad, which must not inherit
        a mode, a held trigger, a drag or the departed pad's undo and redo (a redo of its mode
        change switched the new pad's mode).

        Args:
            controller_id: The freed slot.

        """
        self.canvas.handle_controller_drag_end(controller_id)
        self.canvas.stop_canvas_continuous_movement(controller_id)
        self.slider.stop_slider_continuous_adjustment(controller_id)
        self.controller_drags.pop(controller_id, None)
        self.editor.mode_switcher.unregister_controller(controller_id)
        self.editor.controller_selections.pop(controller_id, None)
        self.indicators.forget_slot(controller_id)
        self.editor.undo_redo_manager.forget_editor_steps(
            matching=lambda step: (
                isinstance(step, (ControllerModeCommand, ControllerPositionCommand))
                and step.controller_id == controller_id
            )
        )
        self.log.debug('Controller slot %s freed: its state is dropped', controller_id)

    # ──────────────────────────────────────────────────────────────────────
    # Core controller event dispatch
    # ──────────────────────────────────────────────────────────────────────

    def on_controller_button_down_event(self, event: events.ControllerButtonEvent) -> None:
        """Handle controller button down events for multi-controller system.

        Args:
            event (ControllerButtonEvent): The controller button down event.

        """
        # Scan for controllers and update manager
        self.scan_for_controllers()

        # Get controller info
        instance_id = event.instance_id
        controller_info = self.editor.multi_controller_manager.get_controller_info(instance_id)

        if not controller_info:
            return

        self.log.debug('Controller button down: %s', event.button)

        # The first press assigns the controller; it keeps the selection set_up_slot made, so
        # that press acts at once (A selects the frame; Start activates and colors the pad)
        if controller_info.status.value == 'connected':
            # A known, connected controller is always assigned
            required(
                self.editor.multi_controller_manager.assign_controller(instance_id),
                what=f'the controller id assigned to instance {instance_id}',
            )

        # Get controller ID for this instance
        controller_id = self.editor.multi_controller_manager.get_controller_id(instance_id)
        if controller_id is None:
            return

        # A slot that lost its selection (a scene recreated around the manager) is set up again
        if controller_id not in self.editor.controller_selections:
            self.set_up_slot(controller_info)

        controller_selection = self.editor.controller_selections[controller_id]

        # Update controller activity
        self.editor.multi_controller_manager.update_controller_activity(instance_id)
        controller_selection.update_activity()

        # Handle button presses

        # Dispatch to mode-specific strategy
        strategy = self.editor.mode_switcher.get_strategy(controller_id)
        if strategy is not None:
            strategy.handle_button_down(controller_id, event.button)
        else:
            # Fallback for controllers without a registered mode
            self.log.debug('Controller %s: no strategy found, skipping button press', controller_id)

    def on_controller_button_up_event(self, event: events.ControllerButtonEvent) -> None:
        """Handle controller button up events.

        Args:
            event (ControllerButtonEvent): The controller button up event.

        """
        instance_id = event.instance_id

        # Get controller ID for this instance
        controller_id = self.editor.multi_controller_manager.get_controller_id(instance_id)
        if controller_id is None:
            return

        # Dispatch to mode-specific strategy for button release
        strategy = self.editor.mode_switcher.get_strategy(controller_id)
        if strategy is not None:
            strategy.handle_button_up(controller_id, event.button)

    # ──────────────────────────────────────────────────────────────────────
    # Joystick event handling
    # ──────────────────────────────────────────────────────────────────────

    def on_joy_button_down_event(self, event: events.JoyButtonEvent) -> None:
        """Ignore a joystick-layer button press: Bitmappy uses mapped game controllers only.

        A mapped pad's presses arrive as controller events; a joystick with no mapping has no
        slot (the module docstring). (This used to act on raw buttons 0 and 1 as A and B,
        handing the device's instance id to the film strip as if it were a slot.)

        Args:
            event (JoyButtonEvent): The joystick button down event.

        """
        self.log.debug(
            'Joystick %s button %s: not a mapped game controller, ignored',
            event.instance_id,
            event.button,
        )

    def on_joy_button_up_event(self, event: events.JoyButtonEvent) -> None:
        """Handle joystick button up events.

        Args:
            event (JoyButtonEvent): The joystick button up event.

        """

    def on_joy_hat_motion_event(self, event: events.JoyHatEvent) -> None:
        """Handle joystick hat motion events - requires threshold to prevent jittery behavior.

        Args:
            event (JoyHatEvent): The joystick hat motion event.

        """
        self.log.debug('DEBUG: Joystick hat motion: hat=%s, value=%s', event.hat, event.value)

        # Only respond to strong hat inputs (threshold > 0.5). pygame reports a hat's position
        # as an (x, y) tuple: (0, 0) centered, (0, 1) up, (1, 0) right, (0, -1) down, (-1, 0)
        # left (the directions were compared with integer bitmasks, which never matched)
        hat_x, hat_y = event.value
        hat_magnitude = (hat_x**2 + hat_y**2) ** 0.5
        if hat_magnitude < HAT_INPUT_MAGNITUDE_THRESHOLD:
            self.log.debug('DEBUG: Joystick hat motion below threshold, ignoring')
            return

        # Map hat directions to controller actions: each is disabled (the multi-controller
        # system handles them); a diagonal matches no direction
        direction = HAT_DIRECTION_NAMES.get(event.value)
        if direction is not None:
            self.log.debug(
                'DEBUG: Joystick hat %s - DISABLED (use multi-controller system)', direction
            )

    def on_joy_axis_motion_event(self, event: events.JoyAxisEvent) -> None:
        """Ignore joystick-layer axis motion: the triggers are read on the controller layer.

        (Axes 4 and 5 used to be taken for the triggers, an order and a rest SDL does not
        promise on the joystick layer.)

        Args:
            event (JoyAxisEvent): The joystick axis motion event.

        """
        self.log.debug(
            'Joystick %s axis %s motion: not a mapped game controller, ignored',
            event.instance_id,
            event.axis,
        )

    def on_joy_ball_motion_event(self, event: events.JoyBallEvent) -> None:
        """Handle joystick ball motion events - disabled to prevent jittery behavior.

        Args:
            event (JoyBallEvent): The joystick ball motion event.

        """
        self.log.debug(
            'DEBUG: Joystick ball motion (DISABLED): ball=%s, rel=%s',
            event.ball,
            event.rel,
        )
        # Disabled to prevent jittery behavior

    # ──────────────────────────────────────────────────────────────────────
    # Controller axis motion
    # ──────────────────────────────────────────────────────────────────────

    def on_controller_axis_motion_event(self, event: events.ControllerAxisEvent) -> None:
        """Handle controller axis motion events.

        Args:
            event (ControllerAxisEvent): The controller axis motion event.

        """
        # The triggers switch modes; stick motion is ignored (it was jittery), as the
        # multi-controller system navigates instead
        if event.axis in {pygame.CONTROLLER_AXIS_TRIGGERLEFT, pygame.CONTROLLER_AXIS_TRIGGERRIGHT}:
            self._handle_trigger_axis_motion(event)

    # ──────────────────────────────────────────────────────────────────────
    # Trigger handling
    # ──────────────────────────────────────────────────────────────────────

    def _handle_trigger_axis_motion(self, event: events.ControllerAxisEvent) -> None:
        """Handle trigger axis motion for mode switching.

        Args:
            event: The controller-layer trigger motion.

        """
        controller_id = self.editor.multi_controller_manager.get_controller_id(event.instance_id)
        if controller_id is None:
            self.log.debug('DEBUG: No controller ID found for event')
            return

        # Register controller with mode switcher if not already registered
        if controller_id not in self.editor.mode_switcher.controller_modes:
            self.editor.mode_switcher.register_controller(controller_id, ControllerMode.FILM_STRIP)
            self.log.debug('DEBUG: Registered controller %s with mode switcher', controller_id)

        current_time = clock.elapsed_seconds()

        l2_value, r2_value = self._read_trigger_values(event, controller_id)

        # Read the mode before handle_trigger_input switches it, so undo can restore it
        # (BUGS.md #95)
        old_mode = self.editor.mode_switcher.get_controller_mode(controller_id)

        # Handle mode switching
        new_mode = self.editor.mode_switcher.handle_trigger_input(
            controller_id,
            l2_value,
            r2_value,
            current_time,
        )

        if new_mode:
            self.log.debug(
                'DEBUG: Controller %s switched to mode: %s', controller_id, new_mode.value
            )
            self._track_controller_mode_change(controller_id, new_mode, old_mode=old_mode)
            self.indicators.update_controller_visual_indicator_for_mode(controller_id, new_mode)
        else:
            self.log.debug(
                'DEBUG: No mode switch for controller %s - L2: %.2f, R2: %.2f',
                controller_id,
                l2_value,
                r2_value,
            )

    def _read_trigger_values(
        self,
        event: events.ControllerAxisEvent,
        controller_id: int,
    ) -> tuple[float, float]:
        """Read L2 and R2 from the controller layer, the moved one from the event itself.

        SDL's controller layer gives a trigger from 0 (released) to SDL_JOYSTICK_AXIS_MAX
        (32767, fully pulled; SDL_gamecontroller.h), so one physical pull reads the same on
        every mapped pad (BUGS.md #67, #248: one input, one value on both layers). The trigger
        that moved is the event's value; the other is the frame snapshot's controller layer.
        (This used to read the joystick layer's axes 4 and 5 by the controller's instance id,
        stretched from -1..1, so a released trigger read 0.5 and stepped the mode.)

        Args:
            event: The controller-layer trigger motion.
            controller_id: Bitmappy's slot for the event's device (for the log).

        Returns:
            Tuple of (l2_value, r2_value), each 0.0 (released) to 1.0 (fully pulled).

        """
        snapshot = current_input()
        positions = {
            axis: snapshot.controller_axis(device_id=event.instance_id, axis=axis)
            for axis in (pygame.CONTROLLER_AXIS_TRIGGERLEFT, pygame.CONTROLLER_AXIS_TRIGGERRIGHT)
        }
        positions[event.axis] = event.value
        l2_value = _trigger_fraction(position=positions[pygame.CONTROLLER_AXIS_TRIGGERLEFT])
        r2_value = _trigger_fraction(position=positions[pygame.CONTROLLER_AXIS_TRIGGERRIGHT])
        self.log.debug(
            'Controller %s triggers - L2: %.2f, R2: %.2f',
            controller_id,
            l2_value,
            r2_value,
        )
        return l2_value, r2_value

    def _track_controller_mode_change(
        self,
        controller_id: int,
        new_mode: ControllerMode,
        *,
        old_mode: ControllerMode | None = None,
    ) -> None:
        """Track a controller mode change for undo/redo.

        Args:
            controller_id: The controller ID.
            new_mode: The new ControllerMode.
            old_mode: The mode switched from. A caller that has already switched the mode
                must pass it (BUGS.md #95); when None, the controller's current mode is read,
                which is right only before the switch.

        """
        # The editor sets the flag around undo and redo, not the handler (BUGS.md #178 item 22);
        # it and the tracker exist before the handler (EditorSetup.init_undo_redo_system)
        if self.editor.applying_undo_redo:
            return

        if old_mode is None:
            old_mode = self.editor.mode_switcher.get_controller_mode(controller_id)
        if old_mode:
            self.editor.controller_position_operation_tracker.add_controller_mode_change(
                controller_id,
                old_mode.value,
                new_mode.value,
            )

    # ──────────────────────────────────────────────────────────────────────
    # Utility methods
    # ──────────────────────────────────────────────────────────────────────

    def is_controller_button_held(self, controller_id: int, button: int) -> bool:
        """Check if a controller button is currently held down, on the controller layer.

        Reads the frame's input snapshot's controller layer (glitchygames/input/state.py) by
        the controller's instance id. (It read the joystick layer's buttons with a
        CONTROLLER_BUTTON_* id, which names another button on pads whose raw numbering
        differs; before that it opened a pygame joystick with the slot number.)

        Args:
            controller_id: Bitmappy's controller slot.
            button: A pygame.CONTROLLER_BUTTON_* id.

        Returns:
            bool: True when the controller holds the button; False for an unknown slot.

        """
        controller_info = self.find_controller_info(controller_id)
        if controller_info is None:
            return False
        return current_input().controller_button(
            device_id=controller_info.instance_id, button=button
        )

    def find_controller_info(self, controller_id: int) -> ControllerInfo | None:
        """Find controller info by controller ID.

        This method is public because it is used by composition delegates
        that need to look up controller info.

        Args:
            controller_id: The controller ID to look up.

        Returns:
            The controller info object, or None if not found.

        """
        for info in self.editor.multi_controller_manager.controllers.values():
            if info.controller_id == controller_id:
                return info
        return None


def _trigger_fraction(*, position: int) -> float:
    """Return a controller-layer trigger position (0..32767) as 0.0 (released)..1.0 (pulled).

    Returns:
        The fraction, held to 0.0..1.0.

    """
    return max(0.0, min(1.0, position / CONTROLLER_TRIGGER_FULLY_PULLED))
