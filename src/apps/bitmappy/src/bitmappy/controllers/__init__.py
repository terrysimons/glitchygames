"""Multi-controller system for the Bitmappy editor."""

from __future__ import annotations

from .manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from .modes import (
    ControllerMode,
    ControllerModeState,
    ModePosition,
    ModeSwitcher,
    TriggerDetector,
)
from .selection import ControllerSelection

__all__ = [
    'ControllerInfo',
    'ControllerMode',
    'ControllerModeState',
    'ControllerSelection',
    'ControllerStatus',
    'ModePosition',
    'ModeSwitcher',
    'MultiControllerManager',
    'TriggerDetector',
]
