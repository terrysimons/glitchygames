"""Scene transition effects for GlitchyGames.

Provides composable transition objects that render visual effects
between scene switches. Transitions capture screenshots of old and
new scenes and animate between them.

Usage:
    from glitchygames.transitions import FadeTransition

    self.transition_to(next_scene, FadeTransition(duration=0.5))

Input while a transition plays: keys and buttons pressed then do nothing, nor does letting them
go, then or later. Ones held since before are released in the new scene at once. A stick, trigger
or hat still pushed as it ends acts in the new scene from its first frame. Polled input
(``current_input()``) is the device's own state throughout: a key pressed then reads as down
(docs/architecture/event_system.md, "What an arriving scene receives after a transition").
"""

from glitchygames.transitions.base import Transition, TransitionState
from glitchygames.transitions.elevator import ElevatorTransition
from glitchygames.transitions.fade import CrossfadeTransition, FadeTransition
from glitchygames.transitions.slide import SlideTransition
from glitchygames.transitions.wipe import WipeTransition

__all__ = [
    'CrossfadeTransition',
    'ElevatorTransition',
    'FadeTransition',
    'SlideTransition',
    'Transition',
    'TransitionState',
    'WipeTransition',
]
