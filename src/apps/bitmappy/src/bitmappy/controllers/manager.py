"""Multi-Controller Manager for Bitmappy Tool.

This module provides the core multi-controller system for the bitmappy tool,
enabling up to 4 simultaneous controllers with independent navigation and
visual distinction.

Bitmappy uses mapped game controllers only: the devices the engine lists
(``Scene.input_devices``, glitchygames/input/input_devices.py) that have a controller layer.
Each takes the lowest free slot (0..3) as it appears; a joystick SDL has no mapping for (or any
device in ``--input-mode joystick``) takes none, and neither does a fifth controller. Both are
logged once, as a warning, so a player can tell why a device does nothing.

Features:
- Automatic controller assignment on first button press
- Controller reconnection handling
- Status tracking and display
- Event routing to appropriate controllers
- Visual collision management
"""

import logging
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, Self

from glitchygames import clock

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from glitchygames.input.input_devices import InputDevice

LOG = logging.getLogger('game.tools.multi_controller_manager')


class ControllerStatus(Enum):
    """Controller connection and assignment status."""

    DISCONNECTED = 'disconnected'
    CONNECTED = 'connected'
    ASSIGNED = 'assigned'
    ACTIVE = 'active'


# A found controller's color until its first A or Start gives it one (it shows no indicator)
NO_COLOR_YET = (128, 128, 128)


@dataclass
class ControllerInfo:
    """Information about a connected controller."""

    controller_id: int
    instance_id: int
    status: ControllerStatus
    assigned_time: float | None = None
    last_activity: float | None = None
    color: tuple[int, int, int] = (255, 0, 0)  # Default red


class MultiControllerManager:
    """Core multi-controller system for bitmappy tool.

    Manages up to 4 simultaneous controllers with automatic assignment,
    reconnection handling, and status tracking.

    This is a singleton class to ensure consistent color assignment across the application.
    """

    # Controller color scheme
    CONTROLLER_COLORS: ClassVar[list[tuple[int, int, int]]] = [
        (255, 0, 0),  # Controller 0: Red
        (0, 255, 0),  # Controller 1: Green
        (0, 0, 255),  # Controller 2: Blue
        (255, 255, 0),  # Controller 3: Yellow
    ]

    MAX_CONTROLLERS = 4
    ASSIGNMENT_TIMEOUT = 5.0  # seconds

    _instance = None
    _initialized = False

    def __new__(cls) -> Self:
        """Ensure only one instance exists (singleton pattern)."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        """Initialize the multi-controller manager (only once)."""
        if self._initialized:
            return

        self.controllers: dict[int, ControllerInfo] = {}
        self.assigned_controllers: dict[int, int] = {}  # instance_id -> controller_id
        # Devices present that take no slot and were logged as such (logged once while present)
        self.devices_without_a_slot: set[int] = set()
        self._initialized = True

        LOG.debug('MultiControllerManager singleton initialized')

    @classmethod
    def get_instance(cls) -> Self:
        """Get the singleton instance of MultiControllerManager.

        Returns:
            Self: The instance.

        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def scan_for_controllers(
        self,
        *,
        input_devices: Iterable[InputDevice],
        on_slot_freed: Callable[[int], None],
        on_slot_taken: Callable[[ControllerInfo], None],
    ) -> list[int]:
        """Follow the engine's mapped controllers: connect new ones, disconnect gone ones.

        Every call reads the device list, a walk over the few devices the engine already
        holds (no device is opened or counted here), so a pad plugged in or unplugged is
        followed from the very frame or press that next scans. The editor scans once per frame
        it draws and once per controller button press.

        Args:
            input_devices: The devices the game sees (``Scene.input_devices``). Only those with
                a controller layer (``device.controller``) are used.
            on_slot_freed: Called with each slot a gone controller freed, before any new
                controller can take it, so the editor drops everything it keeps for that slot
                (``ControllerEventHandler.forget_slot``): the next occupant, often another pad,
                starts fresh.
            on_slot_taken: Called with each newly found controller's info once it holds a
                slot, before any of its events is handled, so the editor sets the slot up
                (``ControllerEventHandler.set_up_slot``: selection and Film Strip mode).

        Returns:
            The instance ids of the controllers that hold a slot.

        """
        present = list(input_devices)
        mapped_instance_ids = [
            device.instance_id for device in present if device.controller is not None
        ]
        for device in present:
            if device.controller is None:
                self._say_once_that_a_device_has_no_slot(
                    instance_id=device.instance_id,
                    reason=(
                        f'Device {device.instance_id} ({device.name}) has no game-controller '
                        'mapping (or the game runs in --input-mode joystick): Bitmappy uses '
                        'mapped game controllers only, so it does nothing here'
                    ),
                )
        present_instance_ids = {device.instance_id for device in present}
        self.devices_without_a_slot &= present_instance_ids

        for instance_id in list(self.controllers.keys()):
            if instance_id not in mapped_instance_ids:
                freed_slot = self.controllers[instance_id].controller_id
                self._handle_controller_disconnect(instance_id)
                on_slot_freed(freed_slot)

        for instance_id in mapped_instance_ids:
            if instance_id not in self.controllers:
                self._handle_controller_connect(instance_id)
                if instance_id in self.controllers:
                    on_slot_taken(self.controllers[instance_id])

        return list(self.controllers.keys())

    def _say_once_that_a_device_has_no_slot(self, *, instance_id: int, reason: str) -> None:
        """Log, once while the device stays present, why a device takes no slot."""
        if instance_id in self.devices_without_a_slot:
            return
        self.devices_without_a_slot.add(instance_id)
        LOG.warning(reason)

    def _handle_controller_connect(self, instance_id: int) -> None:
        """Give a newly found mapped controller the lowest free slot, if one is free."""
        controller_id = self._free_slot()
        if controller_id is None:
            self._say_once_that_a_device_has_no_slot(
                instance_id=instance_id,
                reason=(
                    f'Controller {instance_id}: all {self.MAX_CONTROLLERS} controller slots are '
                    'taken, so Bitmappy does not use it'
                ),
            )
            return
        # No color yet: the first A or Start gives it one (assign_color_to_controller)
        color = NO_COLOR_YET

        self.controllers[instance_id] = ControllerInfo(
            controller_id=controller_id,
            instance_id=instance_id,
            status=ControllerStatus.CONNECTED,
            color=color,
        )

        LOG.debug(
            'Controller %s connected (instance_id=%s, color=%s)',
            controller_id,
            instance_id,
            color,
        )

    def _free_slot(self) -> int | None:
        """Return the lowest slot (0..MAX_CONTROLLERS - 1) no controller holds.

        (Slots were handed out round robin, so a fifth device shared slot 0 with the first,
        and a device found after one left took the next slot, not the freed one.)

        Returns:
            The slot, or None when every slot is held.

        """
        held = {info.controller_id for info in self.controllers.values()}
        for slot in range(self.MAX_CONTROLLERS):
            if slot not in held:
                return slot
        return None

    def _handle_controller_disconnect(self, instance_id: int) -> None:
        """Handle controller disconnection: the one path that frees a slot."""
        if instance_id not in self.controllers:
            return
        controller_info = self.controllers[instance_id]
        LOG.debug(
            'Controller %s disconnected (instance_id=%s)',
            controller_info.controller_id,
            instance_id,
        )

        # Remove from assigned controllers
        if instance_id in self.assigned_controllers:
            del self.assigned_controllers[instance_id]

        del self.controllers[instance_id]

    def assign_color_to_controller(self, controller_id: int) -> None:
        """Give the controller in this slot its color, or move it to the next free one.

        A controller still gray (``NO_COLOR_YET``) takes the first color no other controller
        holds, in palette order (Red, Green, Blue, Yellow): what it gets depends only on the
        controllers present, never on how many were colored before (an activation counter gave a
        pad plugged back in alone Green, though no pad held Red). One that has a color moves to
        the next color after its own, wrapping after the last. Either way a color another
        controller holds is skipped; if every other color is held, a colored controller keeps
        its own.

        Args:
            controller_id: The slot.

        """
        LOG.debug('assign_color_to_controller called with controller_id=%s', controller_id)
        palette = self.CONTROLLER_COLORS
        for info in self.controllers.values():
            if info.controller_id != controller_id:
                continue
            held_by_others = {
                other.color for other in self.controllers.values() if other is not info
            }
            is_first_color = info.color == NO_COLOR_YET
            if is_first_color:
                first_candidate = 0
            else:
                # A color outside the palette steps to the first one
                own_position = palette.index(info.color) if info.color in palette else -1
                first_candidate = (own_position + 1) % len(palette)
            for step in range(len(palette)):
                candidate = (first_candidate + step) % len(palette)
                if palette[candidate] in held_by_others:
                    continue
                LOG.debug(
                    'Controller %s: color %s -> %s', controller_id, info.color, palette[candidate]
                )
                info.color = palette[candidate]
                return
            # Only a gray controller gets here (a colored one's own color is always free to it):
            # every color is held (more controllers than colors), so share the first one
            info.color = palette[first_candidate]
            return
        LOG.debug(
            'Controller %s not found; controller_ids are %s',
            controller_id,
            [info.controller_id for info in self.controllers.values()],
        )

    def assign_controller(self, instance_id: int) -> int | None:
        """Assign a controller on first button press.

        Args:
            instance_id: The controller instance ID

        Returns:
            Controller ID if assignment successful, None otherwise

        """
        if instance_id not in self.controllers:
            return None

        if instance_id in self.assigned_controllers:
            return self.assigned_controllers[instance_id]

        controller_info = self.controllers[instance_id]
        if controller_info.status != ControllerStatus.CONNECTED:
            return None

        # Assign the controller
        controller_info.status = ControllerStatus.ASSIGNED
        controller_info.assigned_time = clock.elapsed_seconds()
        controller_info.last_activity = clock.elapsed_seconds()

        self.assigned_controllers[instance_id] = controller_info.controller_id

        LOG.debug(
            'Controller %s assigned (instance_id=%s)',
            controller_info.controller_id,
            instance_id,
        )
        return controller_info.controller_id

    def activate_controller(self, instance_id: int) -> bool:
        """Activate a controller for navigation.

        Args:
            instance_id: The controller instance ID

        Returns:
            True if activation successful, False otherwise

        """
        if instance_id not in self.assigned_controllers:
            return False

        if instance_id in self.controllers:
            self.controllers[instance_id].status = ControllerStatus.ACTIVE
            self.controllers[instance_id].last_activity = clock.elapsed_seconds()
            return True

        return False

    def get_controller_info(self, instance_id: int) -> ControllerInfo | None:
        """Get controller information by instance ID.

        Args:
            instance_id: The controller instance ID

        Returns:
            ControllerInfo if found, None otherwise

        """
        return self.controllers.get(instance_id)

    def get_controller_id(self, instance_id: int) -> int | None:
        """Get controller ID by instance ID.

        Args:
            instance_id: The controller instance ID

        Returns:
            Controller ID if assigned, None otherwise

        """
        return self.assigned_controllers.get(instance_id)

    def get_controller_color(self, instance_id: int) -> tuple[int, int, int] | None:
        """Get controller color by instance ID.

        Args:
            instance_id: The controller instance ID

        Returns:
            RGB color tuple if found, None otherwise

        """
        if instance_id in self.controllers:
            return self.controllers[instance_id].color
        return None

    def is_controller_active(self, instance_id: int) -> bool:
        """Check if a controller is active for navigation.

        Args:
            instance_id: The controller instance ID

        Returns:
            True if controller is active, False otherwise

        """
        if instance_id not in self.controllers:
            return False
        return self.controllers[instance_id].status == ControllerStatus.ACTIVE

    def update_controller_activity(self, instance_id: int) -> None:
        """Update controller activity timestamp.

        Args:
            instance_id: The controller instance ID

        """
        if instance_id in self.controllers:
            self.controllers[instance_id].last_activity = clock.elapsed_seconds()

    def get_active_controllers(self) -> list[int]:
        """Get list of active controller instance IDs.

        Returns:
            List of active controller instance IDs

        """
        active_controllers: list[int] = []
        for instance_id, controller_info in self.controllers.items():
            if controller_info.status == ControllerStatus.ACTIVE:
                active_controllers.append(instance_id)
        return active_controllers

    def get_assigned_controllers(self) -> list[int]:
        """Get list of assigned controller instance IDs.

        Returns:
            List of assigned controller instance IDs

        """
        return list(self.assigned_controllers.keys())

    def cleanup_inactive_controllers(self) -> None:
        """Clean up controllers that have been inactive for too long."""
        current_time = clock.elapsed_seconds()
        inactive_controllers: list[int] = []

        for instance_id, controller_info in self.controllers.items():
            if (
                controller_info.last_activity is not None
                and current_time - controller_info.last_activity > self.ASSIGNMENT_TIMEOUT
            ):
                inactive_controllers.append(instance_id)

        for instance_id in inactive_controllers:
            if instance_id in self.assigned_controllers:
                del self.assigned_controllers[instance_id]
            # inactive_controllers was collected from self.controllers just above
            self.controllers[instance_id].status = ControllerStatus.CONNECTED
            self.controllers[instance_id].assigned_time = None
            LOG.debug(
                'Controller %s deactivated due to inactivity',
                self.controllers[instance_id].controller_id,
            )

    def get_controller_status_summary(self) -> dict[str, Any]:
        """Get a summary of all controller statuses.

        Returns:
            Dictionary with controller status information

        """
        controllers_detail: dict[int, dict[str, Any]] = {}

        for instance_id, controller_info in self.controllers.items():
            controllers_detail[instance_id] = {
                'controller_id': controller_info.controller_id,
                'status': controller_info.status.value,
                'color': controller_info.color,
                'assigned_time': controller_info.assigned_time,
                'last_activity': controller_info.last_activity,
            }

        summary: dict[str, Any] = {
            'total_connected': len(self.controllers),
            'total_assigned': len(self.assigned_controllers),
            'active_controllers': len(self.get_active_controllers()),
            'controllers': controllers_detail,
        }

        return summary


def controller_color_priority(color: tuple[int, ...]) -> int:
    """Return where a controller color sorts: its place in the controller palette.

    One rule for everything that orders controllers by color (the film strip's and the sliders'
    indicators), read from MultiControllerManager.CONTROLLER_COLORS so a palette change reorders
    them all alike.

    Args:
        color: The controller's RGB color.

    Returns:
        The color's index in the palette; a color outside it sorts after every palette color.

    """
    palette = MultiControllerManager.CONTROLLER_COLORS
    for position, palette_color in enumerate(palette):
        if palette_color == color:
            return position
    return len(palette)
