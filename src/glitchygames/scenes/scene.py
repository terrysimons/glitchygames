"""Scene and SceneManager classes for the Glitchy Games Engine."""

from __future__ import annotations

import functools
import logging
import math
import operator
import weakref
from enum import IntEnum
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, Self, cast, override

import pygame

from glitchygames import clock, events
from glitchygames.backgrounds import (
    BackgroundPattern,
    active_default_background_pattern,
    background_pattern_surface,
)
from glitchygames.camera import Camera2D
from glitchygames.checks import required
from glitchygames.collision import CollisionManager
from glitchygames.color import BLACK, RGB_COMPONENT_COUNT, RGBA_COMPONENT_COUNT
from glitchygames.debug import DebugFrameInfo, DebugOverlay
from glitchygames.debug.overlay import OVERLAY_KEYS, DebugPanel
from glitchygames.dirty_area_group import DirtyAreaGroup
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.effects.shake import ScreenShake, Shake, ShakeTarget
from glitchygames.effects.tween import TweenManager
from glitchygames.engine_context import (
    ContextSlot,
    SlotRestore,
    capture_dict_items,
    capture_list_items,
    current_context,
)
from glitchygames.events.mouse import (
    MOUSE_BUTTON_LEFT,
    MOUSE_BUTTON_RIGHT,
    MOUSE_BUTTON_WHEEL,
    MOUSE_WHEEL_BUTTONS,
    sprite_taking_the_wheel,
    sprites_under_pointer,
)
from glitchygames.exit_codes import BUG_REPORT_HINT
from glitchygames.game_frames import game_frame_clock, restart_game_frame_clock
from glitchygames.input.input_devices import (
    InputDevices,
    recorded_devices,
    scene_start_devices_record,
)
from glitchygames.input.rumble import RumbleController
from glitchygames.input.state import (
    IDLE_INPUT,
    apply_snapshot_changes,
    current_input,
    set_current_input,
    snapshot_changes,
)
from glitchygames.instant_replay import InstantReplayJournal
from glitchygames.interfaces import SceneInterface, SpriteInterface
from glitchygames.lighting.scene import SceneLighting
from glitchygames.opacity import OPAQUE, make_opaque
from glitchygames.pixel_snap import PixelSnapMode, set_active_default_snap_mode
from glitchygames.randomness import restore_stream_states
from glitchygames.read_only_views import ReadOnlyView, ReadOnlyViews
from glitchygames.recording import (
    EXTERNAL_ORIGIN,
    SCENE_START_DEVICES_HEADER_FIELD,
    discard_events_left_at_the_runs_end,
    is_input_post,
    is_live_game_post,
    live_game_code_running,
    live_game_posts,
    pending_code_post_count,
    pending_internal_posts,
    post_event,
    post_input_event,
    set_live_game_code_running,
)
from glitchygames.render_target import display_surface, is_inner_context
from glitchygames.scene_start import (
    ResumeBridge,
    SceneStartCapture,
    begin_scene_start_capture,
    rebuild_scene,
)
from glitchygames.sources import (
    active_sources,
    advance_frame_clock,
    discard_scope_posts,
    has_scoped_sources,
    mark_frames_started,
    pop_scoped_sources,
    push_scoped_sources,
    redeliver_events,
    set_frame_clock_seconds,
    take_redelivered_events,
)
from glitchygames.sprite_calls import (
    RemovalNotingGroup,
    SpriteHandlerPlans,
    call_sprite_handler,
    skipping_removed,
    skipping_removed_from_group,
    sprite_method,
)
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.supervision import PLAYBACK_KIND, ControlEvent
from glitchygames.timing import DEFAULT_TARGET_FPS, PygameTimer
from glitchygames.world import aim_camera, is_world_positioned, position_world_sprites

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    from glitchygames.audio.accounting import AudioFrameAccount
    from glitchygames.audio.engine import AudioEngine
    from glitchygames.audio.library import SoundSource
    from glitchygames.audio.live import LiveAudio
    from glitchygames.engine import GameEngine
    from glitchygames.input.input_devices import InputDevice
    from glitchygames.input.rumble import RumbleDevice
    from glitchygames.input.state import InputSnapshot
    from glitchygames.replay.driver import ReplayResult
    from glitchygames.replay.playback import (
        PlaybackEndReason,
        PlaybackOutcome,
        PlaybackRequest,
        PlaybackSession,
    )
    from glitchygames.scene_start import PressedControl, SceneStart
    from glitchygames.screen_fit import FitScreen
    from glitchygames.sources import RedeliveredEvent
    from glitchygames.supervision import Supervisor
    from glitchygames.transitions import Transition

LOG = logging.getLogger('game.scenes')
LOG.addHandler(logging.NullHandler())

JITTER_SAMPLE_BUFFER_MAX_SIZE = 512
SHAKE_BORDER_COLOR = (0, 0, 0)  # Fills the strips a SCREEN shake uncovers
# What a missing value is called in glitchygames.checks.required's "<what> is missing": values the
# scene manager and a scene always have where they are read (a bug when they do not)
ACTIVE_SCENE = "the scene manager's active scene"
GAME_ENGINE = "the scene manager's game engine"
MANAGER_SCREEN = "the scene manager's screen"
SCENE_SCREEN = "the scene's display surface"

# Input not delivered while a transition plays (SceneManager._process_transition_events): presses
# and motion, so nothing pressed during a ride acts when it ends. Releases (KEYUP,
# MOUSEBUTTONUP, JOYBUTTONUP, CONTROLLERBUTTONUP, FINGERUP), quit, window, focus and device
# events are still delivered, so held-input state (ActionMap) is never left stuck; but a key's or
# button's release goes where its press went (HeldPresses). Stick, trigger
# and hat motion is neither a press nor a release but the control's new state: the latest value of
# each axis and hat is held and delivered as the ride ends (the owner, 2026-12-15;
# bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md). The rest is dropped.
# CONTROLLERTOUCHPADUP is a release and is delivered. DROPFILE and DROPTEXT are deliberately
# delivered too, to the arriving scene: a file or text dropped during a ride should land.
TRANSITION_DISCARDED_EVENT_TYPES: frozenset[int] = frozenset({
    pygame.KEYDOWN,
    pygame.TEXTINPUT,
    pygame.MOUSEBUTTONDOWN,
    pygame.MOUSEMOTION,
    pygame.MOUSEWHEEL,
    pygame.JOYBUTTONDOWN,
    pygame.JOYAXISMOTION,
    pygame.JOYHATMOTION,
    pygame.JOYBALLMOTION,
    pygame.CONTROLLERBUTTONDOWN,
    pygame.CONTROLLERAXISMOTION,
    pygame.FINGERDOWN,
    pygame.FINGERMOTION,
    pygame.TEXTEDITING,
    pygame.CONTROLLERTOUCHPADDOWN,
    pygame.CONTROLLERTOUCHPADMOTION,
    pygame.MULTIGESTURE,
})


_DEVICE_REMOVED_EVENT_TYPES: frozenset[int] = frozenset({
    pygame.JOYDEVICEREMOVED,
    pygame.CONTROLLERDEVICEREMOVED,
})


def is_discarded_during_transition(event: pygame.event.Event) -> bool:
    """Report whether a transition frame keeps this event from the scene, by its type alone.

    True for presses and motion (``TRANSITION_DISCARDED_EVENT_TYPES``). Stick, trigger and hat
    motion is not lost: ``SceneManager._takes_event_during_transition`` holds its latest value for
    the transition's end before it asks this.

    Args:
        event: A raw pygame event.

    Returns:
        True if the event is not delivered while the transition plays, False if it is.

    """
    return event.type in TRANSITION_DISCARDED_EVENT_TYPES


# A scene that takes over and hands back (Scene.PAUSES_PREVIOUS_SCENE: the pause screen, the
# dialog scenes) keeps, for the scene waiting behind it, the releases of keys, mouse buttons and
# gamepad buttons that scene held, the latest value of each stick axis and hat, and device
# changes, and the waiting scene gets them once as it is handed back (Scene.next_scene). A press
# made while the takeover is up is never kept: the resume key is pressed there, and a game must
# never see it held (the owner, 2026-12-13, mouse buttons included;
# bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md)
TAKEOVER_PRESS_EVENT_TYPES: frozenset[int] = frozenset({
    pygame.KEYDOWN,
    pygame.MOUSEBUTTONDOWN,
    pygame.JOYBUTTONDOWN,
    pygame.CONTROLLERBUTTONDOWN,
})
TAKEOVER_RELEASE_EVENT_TYPES: frozenset[int] = frozenset({
    pygame.KEYUP,
    pygame.MOUSEBUTTONUP,
    pygame.JOYBUTTONUP,
    pygame.CONTROLLERBUTTONUP,
})
# The input event classes a takeover looks at for the scene behind it
type TakeoverInputEvent = (
    events.KeyEvent
    | events.MouseButtonEvent
    | events.JoyButtonEvent
    | events.ControllerButtonEvent
    | events.JoyAxisEvent
    | events.ControllerAxisEvent
    | events.JoyHatEvent
)
_TAKEOVER_INPUT_EVENT_CLASSES: tuple[type[TakeoverInputEvent], ...] = (
    events.KeyEvent,
    events.MouseButtonEvent,
    events.JoyButtonEvent,
    events.ControllerButtonEvent,
    events.JoyAxisEvent,
    events.ControllerAxisEvent,
    events.JoyHatEvent,
)


def _pressed_control(*, event: TakeoverInputEvent | pygame.event.Event) -> PressedControl:
    """Return which key or button a press or release is: its layer, its device and its number.

    A press and its release give the same answer, so ``HeldPresses`` knows whose a release is.

    Returns:
        ``('key', None, key)`` for a key, ``('mouse', None, button)`` for a mouse button,
        ``('joystick' or 'controller', instance id, button)`` for a gamepad button.

    """
    if event.type in {pygame.KEYDOWN, pygame.KEYUP}:
        return 'key', None, event.dict.get('key', 0)
    if event.type in {pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP}:
        return 'mouse', None, event.dict.get('button', 0)
    is_joystick = event.type in {pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP}
    layer = 'joystick' if is_joystick else 'controller'
    return layer, event.dict.get('instance_id', event.dict.get('joy')), event.dict.get('button', 0)


def _controls_down(*, snapshot: InputSnapshot) -> list[PressedControl]:
    """Return the keys and buttons a recording's polled input says are down.

    Not in it, so not told here: a mouse button past the third, a button of a device the game
    never opened, a key pygame has no ``K_*`` name for, and any key in a recording made before key
    codes were recorded (glitchygames/input/state.py).

    Args:
        snapshot: The polled input, rebuilt from a recording.

    Returns:
        Each control, as ``_pressed_control`` names it.

    """
    controls: list[PressedControl] = [('key', None, key) for key in snapshot.held_key_codes or ()]
    controls.extend(
        ('mouse', None, button)
        for button, is_down in enumerate(snapshot.mouse_buttons, start=1)
        if is_down
    )
    for layer, device_buttons in (
        ('joystick', snapshot.device_buttons),
        ('controller', snapshot.controller_buttons),
    ):
        controls.extend(
            (layer, instance_id, button)
            for instance_id, buttons in device_buttons.items()
            for button, is_down in enumerate(buttons)
            if is_down
        )
    return controls


class PressGivenTo(IntEnum):
    """Who was given the press of a key or button that is down, from least to most.

    Attributes:
        NOBODY: A transition dropped it, or it is a wheel notch the scene takes as no click.
        TAKEOVER: A scene taking over for the one waiting behind it (the pause screen, a dialog).
        SCENE: Any other scene.

    """

    NOBODY = 0
    TAKEOVER = 1
    SCENE = 2


class HeldPresses:
    """Which keys and buttons are down, and who was given the press: a release goes there too.

    The one record for transitions and takeovers:

    - A transition drops presses, so it drops their releases too, however late they come: a scene
      never gets a release with no press. So it is with a wheel notch pressed in a scene that takes
      none as a click (``Scene.WHEEL_NOTCHES_ARE_CLICKS``), or over a sprite that takes the wheel
      (``SceneManager._wheel_press_is_nobodys``).
    - A release on a takeover is kept for the scene behind it, unless only a takeover was given the
      press (``Scene.keep_input_for_scene_behind``).
    - The release of a press a scene was given always arrives, or the control would stay held
      (BUGS.md #55).

    Bug records: bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md and
    bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md.

    Every key, mouse button and gamepad button event of a run goes through ``drops_release``, in
    order, just before it is delivered. A control whose device is unplugged may stay noted: SDL
    never gives an instance id twice.
    """

    def __init__(
        self: Self,
        *,
        down: Sequence[PressedControl] = (),
        dropped: Sequence[PressedControl] = (),
    ) -> None:
        """Start with nothing down, or with what was down as a playback's scene began.

        Args:
            down: The controls that were down: a scene's, unless dropped. One a takeover was given
                is not told apart (plans/future-work.md, "A key held since a pause screen").
            dropped: Those whose press no scene was given (``PressGivenTo.NOBODY``).

        """
        self._given_to: dict[PressedControl, PressGivenTo] = {
            **dict.fromkeys(down, PressGivenTo.SCENE),
            **dict.fromkeys(dropped, PressGivenTo.NOBODY),
        }
        # The control let go last, and who had its press: the release being delivered
        self._let_go_last: tuple[PressedControl, PressGivenTo] | None = None
        # The control pressed last, and whether it was already down: the press being delivered
        self._pressed_last: tuple[PressedControl, bool] | None = None

    @property
    def dropped(self: Self) -> tuple[PressedControl, ...]:
        """The controls still down whose press no scene was given, in a fixed order."""
        dropped = [
            control
            for control, given_to in self._given_to.items()
            if given_to is PressGivenTo.NOBODY
        ]
        return tuple(sorted(dropped, key=str))

    def drops_release(
        self: Self, *, event: pygame.event.Event, press_goes_to: PressGivenTo
    ) -> bool:
        """Note a press or release, and report whether it is the release of a dropped press.

        Which presses a transition drops is ``is_discarded_during_transition``'s to say.

        A press of a control already down is key repeat, not a new press, so it never lowers who
        has the control: one in a transition or on a takeover takes no key from the scene that
        holds it. One a scene is given makes the key the scene's, so the scene gets the release.

        Args:
            event: A raw pygame event.
            press_goes_to: Who gets the event, if it is a press.

        At a window focus loss the keys held are forgotten. SDL 2.32 (pygame-ce 2.5.8) sends every
        held key's release before the focus-lost event, so on a live run nothing is held by then;
        the forgetting defends a recorded or other event stream that has the focus loss without
        those releases: the key's next press is then a new press, not a repeat of the old one, and
        ends any key capture left from before (``Scene._handle_focused_sprite_events``). A
        release that does come later is still delivered (a release with no press noted is a
        scene's). Mouse and gamepad buttons are kept (plans/future-work.md, "Should the engine
        send releases for presses held through a focus loss").

        Returns:
            True for the release of a press no scene was given, False for anything else.

        """
        if event.type == pygame.WINDOWFOCUSLOST:
            self._given_to = {
                control: given_to
                for control, given_to in self._given_to.items()
                if control[0] != 'key'
            }
            return False
        if event.type in TAKEOVER_PRESS_EVENT_TYPES:
            control = _pressed_control(event=event)
            self._pressed_last = (control, control in self._given_to)
            self._given_to[control] = max(
                press_goes_to, self._given_to.get(control, PressGivenTo.NOBODY)
            )
            return False
        if event.type not in TAKEOVER_RELEASE_EVENT_TYPES:
            return False
        control = _pressed_control(event=event)
        # One with no press noted was pressed before the run or playback began: a scene's
        given_to = self._given_to.pop(control, PressGivenTo.SCENE)
        self._let_go_last = (control, given_to)
        return given_to is PressGivenTo.NOBODY

    def is_release_of_takeover_press(self: Self, *, event: TakeoverInputEvent) -> bool:
        """Report whether the release being delivered is of a press only a takeover was given.

        Args:
            event: The release.

        Returns:
            True if it is.

        """
        return self._let_go_last == (_pressed_control(event=event), PressGivenTo.TAKEOVER)

    def is_repeat_of_held_press(
        self: Self, *, event: TakeoverInputEvent | pygame.event.Event
    ) -> bool:
        """Report whether the press being delivered is key repeat: its control was already down.

        Args:
            event: The press.

        Returns:
            True if it is.

        """
        return self._pressed_last == (_pressed_control(event=event), True)


def _keeping_input_for_scene_behind(
    *, scene: Scene, handler: Callable[..., Any]
) -> Callable[..., Any]:
    """Wrap a takeover's handler so the input it is handed is kept for the scene behind it first.

    Returns:
        The handler, as called, after ``scene.keep_input_for_scene_behind``.

    """

    def keep_then_handle(*args: Any, **kwargs: Any) -> object:
        scene.keep_input_for_scene_behind(event=args[0] if args else kwargs.get('event'))
        return handler(*args, **kwargs)

    return keep_then_handle


def is_takeover(*, scene: Scene | None) -> bool:
    """Say whether a scene takes over and hands back (a pause screen, a dialog).

    Args:
        scene: The scene, or None.

    Returns:
        Whether it does. (``is True``: a test's Mock scene reports a truthy Mock.)

    """
    return scene is not None and scene.PAUSES_PREVIOUS_SCENE is True


def required_scene(*, next_scene: object) -> Scene | None:
    """Return the scene to switch or transition to, refusing anything that is not a Scene.

    The active scene must be a Scene (or a subclass): the scene manager reads the attributes
    Scene declares (its camera, scene start, snap mode, frame cap, key presses) directly. None
    stays None (a switch to None ends the run).

    Args:
        next_scene: The scene asked for.

    Returns:
        The scene, typed as a Scene, or None.

    Raises:
        TypeError: If next_scene is neither None nor a Scene.

    """
    if next_scene is None or isinstance(next_scene, Scene):
        return next_scene
    message = f'The next scene must be a Scene or None, not {type(next_scene).__name__}'
    raise TypeError(message)


def _no_scene_managers() -> dict[type[SceneManager], SceneManager | None]:
    """Return an engine context's scene managers before any is made: none.

    Returns:
        An empty dict.

    """
    return {}


def _capture_scene_managers(
    managers: dict[type[SceneManager], SceneManager | None],
) -> SlotRestore:
    """Capture which scene managers the context has, and each one's run state.

    Rule 7 of glitchygames/engine_context.py: a manager made during a failed build is dropped
    again, and an earlier run's manager gets back what the build changed
    (``SceneManager.capture_run_state``).

    Args:
        managers: The context's managers, by class.

    Returns:
        Puts them back in place.

    """
    restores = [
        capture_dict_items(managers),
        *(manager.capture_run_state() for manager in managers.values() if manager is not None),
    ]

    def restore() -> None:
        for restore_part in restores:
            restore_part()

    return restore


# Each engine context's scene managers, by the class constructed (glitchygames.engine_context).
# A class answers with its own entry, else its nearest base class's along its MRO, as the class
# attribute SceneManager._instance it replaces did (a subclass without an entry of its own got
# its base class's manager)
SCENE_MANAGERS_SLOT: ContextSlot[dict[type[SceneManager], SceneManager | None]] = ContextSlot(
    name='glitchygames.scenes.scene.scene_managers',
    factory=_no_scene_managers,
    capture=_capture_scene_managers,
)


def _existing_audio_engine() -> AudioEngine | None:
    """The engine context's audio engine, without making one (glitchygames/audio/engine.py).

    Imported when called: the audio package is not imported until a frame asks.

    Returns:
        The audio engine, or None when nothing asked for audio yet.

    """
    from glitchygames.audio.engine import existing_audio_engine

    return existing_audio_engine()


def _scene_manager_for_class(*, scene_manager_class: type[SceneManager]) -> SceneManager | None:
    """Return the current context's manager for a class, looked up along its MRO.

    The first class of the MRO with an entry decides, even when the entry is None.

    Args:
        scene_manager_class: The class constructed (SceneManager or a subclass).

    Returns:
        The manager, or None when there is none yet.

    """
    scene_managers = current_context().value(slot=SCENE_MANAGERS_SLOT)
    # Only SceneManager classes are keys, so at run time membership alone would pick the nearest
    # one; the issubclass narrows the MRO's plain types to type[SceneManager] for ty, which
    # refuses a plain type as a key (BUGS.md #228 item 15)
    for base_class in scene_manager_class.__mro__:
        if issubclass(base_class, SceneManager) and base_class in scene_managers:
            return scene_managers[base_class]
    return None


def is_key_repeat_in_the_current_context(*, event: object) -> bool:
    """Report whether a key press is SDL's repeat of a key already down, as it is delivered.

    For ``ActionMap`` (glitchygames/input/action_map.py), which names an action for a key's
    press only, never for its repeats, unless the binding asks for them
    (bugs/2026-12-19-a-held-key-repeats-its-action.md). The one answer the quit gate uses too
    (``SceneManager.quit_game``): True only while that repeat is being delivered
    (``SceneManager.is_key_repeat_being_delivered``), so a key-down asked about outside its
    delivery (saved and handled later) is a press, whatever was delivered since.

    Every scene manager the context holds is asked, whatever class it is held under (a subclass
    made before any ``SceneManager()`` is held under its own class only): only the one delivering
    the event can say yes. None is made.

    Args:
        event: The event (a key press; anything else is no repeat).

    Returns:
        True for the key press being delivered when its key was already down; False for anything
        else, outside a delivery, and when the context has no scene manager (a map used outside a
        running game).

    """
    if not isinstance(event, events.KeyEvent) or event.type != pygame.KEYDOWN:
        return False
    scene_managers = current_context().value(slot=SCENE_MANAGERS_SLOT).values()
    return any(
        scene_manager is not None and scene_manager.is_key_repeat_being_delivered(event=event)
        for scene_manager in scene_managers
    )


def release_live_voices_in_the_current_context() -> None:
    """Silence the current context's live voices and give their channels back.

    For an inner game's finish, and a build that failed (glitchygames/inner_game.py, rule 6):
    looked up without making a scene manager, so nothing happens without one.
    """
    scene_manager = _scene_manager_for_class(scene_manager_class=SceneManager)
    if scene_manager is not None:
        scene_manager.release_live_voices()


def quit_in_the_current_context() -> bool:
    """Ask the current context's scene manager to end the run (``SceneManager.quit``), if any.

    For ``GameEngine.quit_game``, which pygame also calls at every ``pygame.quit()``
    (``pygame.register_quit``): looked up without making a scene manager. With none there is no
    run to end, and nothing is posted: a QUIT posted then would be lost anyway, as
    ``pygame.quit()`` empties SDL's queue after its quit callbacks run.

    Returns:
        True when a scene manager was asked, False when the context has none.

    """
    scene_manager = _scene_manager_for_class(scene_manager_class=SceneManager)
    if scene_manager is None:
        LOG.debug('No scene manager in this context: no run to quit, no QUIT posted')
        return False
    scene_manager.quit()
    return True


def _current_engine_options(owner: type) -> dict[str, Any] | None:
    """Return the current context's manager's engine options (``SceneManager.OPTIONS`` on a class).

    Looked up along the class's MRO (``_scene_manager_for_class``), so reading never makes a
    manager.

    Args:
        owner: The class read through: SceneManager or a subclass, as the view is declared in
            SceneManager's body.

    Returns:
        The manager's ``engine_options``, or None when the context has no manager of the class.

    """
    manager = _scene_manager_for_class(scene_manager_class=cast('type[SceneManager]', owner))
    if manager is None:
        return None
    return manager.engine_options


class SceneManager(SceneInterface, events.EventManager, metaclass=ReadOnlyViews):
    """Glitchy Games Scene Manager.

    The scene manager is responsible for managing the active scene,
    and for processing events.
    """

    log: ClassVar[logging.Logger] = LOG
    # The engine's options, one per manager (audit C7: the game_engine setter sets
    # engine_options, so a second context's engine never replaces the first's); a read-only
    # view of engine_options. Read on the class, the current context's manager of the class
    # read through, never making one (None when there is none)
    OPTIONS = ReadOnlyView[dict[str, Any] | None, dict[str, Any]](
        read_current=_current_engine_options,
        read_own=lambda manager: manager.engine_options,
        write_instead="the manager's own: manager.engine_options (the game_engine setter sets it)",
    )
    # True once __init__ ran: SceneManager() returns the singleton, whose __init__ runs again
    _initialized: bool = False

    def __new__(cls) -> Self:
        """Return this engine context's scene manager of this class, made on first use."""
        instance = _scene_manager_for_class(scene_manager_class=cls)
        if instance is None:
            instance = super().__new__(cls)
            current_context().value(slot=SCENE_MANAGERS_SLOT)[cls] = instance
        # Not always a cls: a subclass asked after its base was made gets the base's manager
        # (_scene_manager_for_class walks the MRO). The cast keeps the subclass type callers expect
        return cast('Self', instance)

    def __init__(self: Self) -> None:
        """Initialize the scene manager."""
        # Prevent re-initialization of singleton
        if self._initialized:
            return

        super().__init__()

        # None until the display is initialized (set later); get_surface() never raises
        self.screen = display_surface()
        self.update_type: str = 'update'
        # The engine's options (the game_engine setter sets them: the engine's own dict);
        # empty until an engine is set
        self.engine_options: dict[str, Any] = {}
        self.fps_log_interval_ms: int = 1000
        self.target_fps: float = 0.0
        self.dt: float = 0.0
        # The last frame's measured start-to-start time (dt is what the frame-time door made of
        # it); only the performance statistics read it (_performance_frame_seconds)
        self._measured_frame_seconds: float = 0.0
        self.timer: Any = 0
        self._game_engine: GameEngine | None = None
        self.active_scene: Scene | None = None
        self.next_scene: Scene | None = self.active_scene
        self.previous_scene: Scene | None = self.active_scene
        self._initialize_scene_switching()
        self.quit_requested: bool = False
        # Frames finished this run; the doors' end_frame receives each frame's number
        self.frame_number: int = 0
        # Whether the last run_frame_step was a hold (the doors presented the latest frame again,
        # a watched replay's outer tick) rather than a frame
        self.last_step_was_held: bool = False
        self._initialize_supervision()

        # Scene transition support
        self._active_transition: Transition | None = None  # Transition object during effect
        # The transition being started, as its next scene and itself, or one asked for before any
        # scene was on screen, which the first one then holds (_pending_transition)
        self._transition_no_scene_holds: tuple[Scene | None, Transition] | None = None

        # Paces a frame when the engine has no timer (a bare manager, or the engine's timer
        # failed to start): the pygame backend, which reads time through glitchygames.clock
        self.fallback_pacing_timer: PygameTimer = PygameTimer()

        # SCREEN shake lives here (not on a scene) so it outlives scene switches
        self.screen_shake: ScreenShake = ScreenShake()
        # The display no longer shows what the surface holds (a shaken or overlaid frame was
        # presented, frames ran unpresented, or a playback scope ended): the next presented
        # frame updates the whole display (_show_frame)
        self._display_is_stale: bool = False
        # The time this frame spent presenting (_present_frame): left out of its processing time
        self._frame_present_seconds: float = 0.0
        self.debug_overlay: DebugOverlay = DebugOverlay()
        self.rumble: RumbleController = RumbleController()
        # The live game's rumble controller while a playback scope plays on its own
        self._live_rumble_behind_scope: RumbleController | None = None
        # The live game's paused scene while a playback scope plays: the scope's own switches pause
        # and leave only its own scenes
        self._live_paused_scene_behind_scope: Scene | None = None
        self._live_audio: LiveAudio | None = None
        # This context's performance manager (glitchygames.performance.adaptive_clamping): the
        # scene manager and it are both per engine context, so it is looked up once here and
        # every frame's tracking skips the slot read (AdaptiveClamping() is a slot read)
        from glitchygames.performance import AdaptiveClamping

        self.performance_manager: AdaptiveClamping = AdaptiveClamping()

        # Jitter tracking attributes
        self._jitter_samples: list[int] = []
        self._jitter_last_log_ns: int = 0
        self._jitter_interval_start_ns: int = 0
        self._jitter_late_frames: int = 0
        self._timer_prev_deadline_ns: int | None = None
        # When the last FPS event was posted (frame-clock seconds); start() sets it
        self._previous_fps_event_seconds: float = 0.0
        # In-game playback (glitchygames/replay/playback.py): the scope requested for the next
        # frame, the scope in progress, and how the last one went
        self._requested_playback: PlaybackRequest | None = None
        # The scene that asked: the scope is dropped if it is gone when the next frame starts
        self._playback_requesting_scene: Scene | None = None
        # The scene whose setup() runs now (a request made there is that scene's)
        self._scene_in_setup: Scene | None = None
        # True from the run's start, and from each scene's setup() until its first logic frame:
        # an audio engine made then counts its compiles as setup (sound engine impl 6.5)
        self._awaiting_first_logic_frame: bool = True
        self._playback_session: PlaybackSession | None = None
        self._last_playback_result: ReplayResult | None = None
        self._last_playback_outcome: PlaybackOutcome | None = None
        # True while _run_frame runs a frame, and while its supervisors run (end_playback is
        # honoured between frames and from the supervisor slot only)
        self._frame_in_progress = False
        self._in_supervisor_slot = False
        # The instant-replay journal of the scene that offers instant replay
        # (glitchygames/instant_replay.py): made as it is first set up, recording from its
        # first logic frame
        self._instant_replay_journal: InstantReplayJournal | None = None

        # Mark as initialized to prevent re-initialization
        self._initialized = True

    def _initialize_scene_switching(self: Self) -> None:
        """Make the scene switching state (``__init__``): what waits, and what an event asked."""
        # The scene behind the pause screen (Scene.PAUSES_PREVIOUS_SCENE): still set up, never
        # cleaned up while it waits; cleaned up once if it is left without being unpaused
        self._paused_scene: Scene | None = None
        # True while switch_to_scene leaves one scene and sets up the next, and while a playback
        # scope's scenes are cleaned up at its end: a stop asked for then (in a setup() or
        # cleanup()) tears nothing down, or the rest of the change would undo it
        self._switch_in_progress: bool = False
        # Whether an event is being delivered (deliver_event), and what was asked for during it:
        # a scene to unpause; then the last switch, its scene in a tuple (None is a scene to
        # switch to: it ends the run); and a stop, which nothing asked for later undoes
        self._delivering_event: bool = False
        # The scene that asked to leave (next_scene) in an event, and what it asked for: the
        # frame's later releases are withheld from it (_withholds_release_from_leaving_scene)
        self._departure_asked_in_event: tuple[Scene, object] | None = None
        # Whether the event being delivered is SDL's repeat of a key already down: a quit asked
        # for meanwhile posts no QUIT (quit_game), as the key's press already asked
        self._delivering_key_repeat: bool = False
        self._unpause_asked_for_in_event: Scene | None = None
        self._switch_asked_for_in_event: tuple[Scene | None] | None = None
        # While a scene is handed what was kept for it during a takeover (a hand-back): the
        # switch its handlers ask for, in a tuple, is kept here and made once the hand-back is done
        # (bugs/2026-12-29-a-scene-change-a-kept-release-asks-for-is-lost.md)
        self._is_handing_back_kept_input: bool = False
        self._switch_asked_by_kept_input: tuple[Scene | None] | None = None
        self._switch_to_make_after_hand_back: tuple[Scene | None] | None = None
        # The same, for a hand-back made by a transition: made as the transition ends
        self._switch_to_make_after_transition: tuple[Scene | None] | None = None
        self._stop_asked_for_in_event: bool = False
        # While a transition plays: the latest motion of each stick axis, trigger and hat, with
        # its origin (hold_latest_control), delivered as the transition ends
        self._motion_held_during_transition: list[tuple[pygame.event.Event, str]] = []
        # Who was given the press of each key and button that is down; and the live game's, set
        # aside while a playback scope plays
        self._held_presses = HeldPresses()
        self._live_held_presses_behind_scope: HeldPresses | None = None
        # The overlay keys whose last press the debug overlay took: their repeats are its too
        self._overlay_keys_pressed: set[int] = set()

    def _initialize_supervision(self: Self) -> None:
        """Make the supervision state (``__init__``): supervisors, handlers, control events."""
        # Called once per frame at the supervisor slot, in registration order (supervision.py)
        self._supervisors: list[Supervisor] = []
        # Those added by a playback scope's code: removed when the scope ends
        self._scope_supervisors: list[Supervisor] = []
        self._control_event_handlers: dict[str, list[Callable[[ControlEvent], None]]] = {}
        # Those added by a playback scope's code: removed when the scope ends
        self._scope_control_event_handlers: list[tuple[str, Callable[[ControlEvent], None]]] = []
        # This frame's control events; end_frame receives them, then the list starts over
        self._frame_control_events: list[ControlEvent] = []
        # Whether a supervisor or control event handler the live game added runs inside a
        # playback scope (what it adds or posts is the live game's, not the scope's) is kept by
        # the internal-post tracker, so post_event can tell its posts apart:
        # recording.live_game_code_running

    @classmethod
    def _reset(cls) -> None:
        """Reset the singleton for testing.

        Clears the singleton instance of the current engine context so the next call to
        SceneManager() there creates a freshly initialized instance. This should only be used
        in tests.
        """
        instance = _scene_manager_for_class(scene_manager_class=cls)
        if instance is not None:
            instance._initialized = False
        current_context().value(slot=SCENE_MANAGERS_SLOT)[cls] = None

    def update_screen(self) -> None:
        """Update the screen reference when display becomes available."""
        if self.screen is None:
            self.screen = display_surface()

    @property
    def game_engine(self: Self) -> GameEngine | None:
        """The game engine.

        Returns:
            GameEngine | None: The game engine.

        """
        return self._game_engine

    @game_engine.setter
    def game_engine(self: Self, new_engine: GameEngine | None) -> None:
        self._game_engine = new_engine
        if self._game_engine:
            self.engine_options = self._game_engine.options
            self.update_type = self.engine_options['update_type']
            self.fps_log_interval_ms = self.engine_options['fps_log_interval_ms']
            self.target_fps = self.engine_options.get('target_fps', DEFAULT_TARGET_FPS)
            self.screen_shake.intensity = self.engine_options.get('screen_shake_intensity', 1.0)
            self.rumble.intensity = self.engine_options.get('rumble_intensity', 1.0)
            # --sound-diagnostics opens the overlay too (its Audio panel: sound engine impl 10.5)
            sound_diagnostics = bool(self.engine_options.get('sound_diagnostics', False))
            self.debug_overlay.is_visible = bool(
                self.engine_options.get('debug_overlay', False) or sound_diagnostics
            )
            if sound_diagnostics:
                self.debug_overlay.panel = DebugPanel.AUDIO
        self.log.info('Screen update type: %s', self.update_type)
        self.log.info('FPS Log Interval: %sms', self.fps_log_interval_ms)
        self.log.info('Target FPS: %s', self.target_fps)

        # Configure performance manager with the same log interval and target FPS
        self.performance_manager.set_fps_log_interval(self.fps_log_interval_ms)
        self.performance_manager.set_target_fps(self.target_fps)

    @property
    def input_devices(self: Self) -> InputDevices:
        """Every joystick and game controller the game sees (glitchygames/input/input_devices.py).

        The engine's; without an engine (a bare scene manager), an empty registry.
        """
        game_engine = self._game_engine
        return InputDevices() if game_engine is None else game_engine.input_devices

    def on_input_device_added(self: Self, *, device: InputDevice) -> None:
        """Tell the active scene a device was connected (GameEngine, after a device event).

        Args:
            device: The device the game sees from now on.

        """
        if self.active_scene is not None:
            self.active_scene.keep_device_change_for_scene_behind(device=device, is_added=True)
            self.active_scene.on_input_device_added(device=device)

    def on_input_device_removed(self: Self, *, device: InputDevice) -> None:
        """Tell the active scene a device was disconnected (GameEngine, after a device event).

        Args:
            device: The device the game no longer sees.

        """
        if self.active_scene is not None:
            self.active_scene.keep_device_change_for_scene_behind(device=device, is_added=False)
            self.active_scene.on_input_device_removed(device=device)

    # This enables collided_sprites in sprites.py, since SceneManager is
    # not a scene, but is the entry point for event proxies.
    @property
    def all_sprites(self: Self) -> pygame.sprite.LayeredDirty[Any] | None:
        """The active scene's sprite group.

        Returns:
            pygame.sprite.LayeredDirty[Any] | None: The active scene's sprite group.

        """
        if self.active_scene:
            return self.active_scene.all_sprites

        return None

    def takes_wheel_notches_as_clicks(self: Self) -> bool:
        """Answer for the active scene.

        Returns:
            bool: The active scene's WHEEL_NOTCHES_ARE_CLICKS, or True without a scene.

        """
        return self.active_scene is None or self.active_scene.WHEEL_NOTCHES_ARE_CLICKS

    def _wheel_press_is_nobodys(self: Self) -> bool:
        """Decide who owns a wheel notch, at its press: the one place it is decided.

        No scene owns it when the active scene takes no notch as a click
        (``Scene.WHEEL_NOTCHES_ARE_CLICKS``), or when a sprite that takes the wheel
        (``TAKES_MOUSE_WHEEL``, ``sprite_taking_the_wheel``) is under the frame's pointer: the
        notch is then that sprite's turn. Else the active scene owns it. ``HeldPresses`` notes the
        answer with the press (``_drops_outside_transition``), and the release goes the same way
        wherever it lands, in whatever frame: a scene gets both halves of a notch or neither.

        Returns:
            bool: True when no scene owns the notch being pressed.

        """
        if not self.takes_wheel_notches_as_clicks():
            return True
        return sprite_taking_the_wheel(self, position=current_input().mouse_position) is not None

    def withholds_wheel_notch(self: Self, *, event: events.MouseButtonEvent) -> bool:
        """Say whether the active scene must not get this press or release of button 4 or 5.

        The mouse manager asks it, as its events go to the active scene. A press is withheld when
        no scene owns its notch (``_wheel_press_is_nobodys``); its release is then dropped before
        it comes here (``HeldPresses``). A release that does come here is of a press a scene had: a
        scene that takes no notch as a click still does not get it, but it is kept for the scene
        behind a takeover first: a notch that opened a dialog is let go in the game
        (``Scene.keep_input_for_scene_behind``).

        Args:
            event: The press or release.

        Returns:
            bool: True when the active scene must not get it.

        """
        if self.active_scene is None:
            return False
        if event.type == pygame.MOUSEBUTTONDOWN:
            return self._wheel_press_is_nobodys()
        if self.takes_wheel_notches_as_clicks():
            return False
        self.active_scene.keep_input_for_scene_behind(event=event)
        return True

    @property
    def active_scene_start(self: Self) -> SceneStart | None:
        """How the active scene began (glitchygames/scene_start.py), if captured.

        None without an active scene, or when its start was not captured.
        """
        if self.active_scene is None:
            return None
        return self.active_scene.scene_start

    @property
    def instant_replay_journal(self: Self) -> InstantReplayJournal | None:
        """The journal of the scene that offers instant replay (glitchygames/instant_replay.py).

        None when no scene keeps one, until the scene's first logic frame began, and while a
        playback scope plays (the scope's scene is not the live session's; the journal waits,
        suspended, and is back once the scope ended). Kept while the scene is behind the pause
        screen.
        """
        journal = self._instant_replay_journal
        if journal is None or not journal.is_recording or has_scoped_sources():
            return None
        return journal

    def journal_pumped_events(
        self: Self,
        *,
        raw_events: list[pygame.event.Event],
        posts_before_pump: list[tuple[int, dict[str, Any]]],
        origins: list[str] | None,
        redelivered_events: list[RedeliveredEvent],
    ) -> None:
        """Hand one pump's batch to the instant-replay journal (``GameEngine._pump_events``).

        Nothing while no journal is kept or a playback scope serves the frame (its scene is
        not the live session's).

        Args:
            raw_events: The doors' batch, as they returned it.
            posts_before_pump: A copy of the internal-post tracker's posts before the pump.
            origins: Each event's origin when a replay's merge knows them, else None.
            redelivered_events: The events delivered before the batch, with their origins.

        """
        journal = self._instant_replay_journal
        if journal is None or has_scoped_sources():
            return
        journal.add_event_batch(
            raw_events=raw_events,
            posts_before_pump=posts_before_pump,
            origins=origins,
            redelivered_events=redelivered_events,
        )

    def recorded_playback_answer(self: Self) -> bool | None:
        """Return what a playback request got in the frame being played, inside a scope.

        A scene played back from its instant-replay journal asks for playbacks where the live
        scene did (an instant replay after every goal): each request is answered with the next
        answer that frame recorded, and nothing is requested (scopes do not nest;
        glitchygames/instant_replay.py, rule 8). ``start_playback`` asks this first.

        Returns:
            The recorded answer; None outside a scope, or when the frame recorded none left.

        """
        session = self._playback_session
        if session is None:
            return None
        answers = session.sources.replay.recorded_playback_answers
        return answers.popleft() if answers else None

    def note_playback_answer(self: Self, *, granted: bool) -> None:
        """Keep what a playback request got in the instant-replay journal (live play only).

        Args:
            granted: What ``start_playback`` returned.

        """
        journal = self._instant_replay_journal
        if journal is not None and not has_scoped_sources():
            journal.add_playback_answer(granted=granted)

    def _begin_journal_frame(self: Self) -> None:
        """Begin or resume the instant-replay journal at the top of the frame (rules 3 and 7).

        It begins on its scene's first logic frame, and resumes, writing the frame's resume
        bridge, on the first frame after a playback scope that presents its scene again (the
        scene itself, or the pause screen showing it). Never inside a scope or a transition.
        """
        journal = self._instant_replay_journal
        if journal is None or has_scoped_sources() or self._active_transition is not None:
            return
        if journal.is_suspended:
            if self._presented_scene() is journal.scene:
                input_before = current_input()
                journal.resume(
                    bridge=ResumeBridge(
                        frame_clock_seconds=clock.frame_clock_seconds(),
                        fps_event_seconds=self._previous_fps_event_seconds,
                        earlier_internal_event_count=pending_code_post_count(),
                        input_before=snapshot_changes(previous=IDLE_INPUT, current=input_before),
                    ),
                    input_before=input_before,
                )
            return
        # The journal's scene is a Scene (InstantReplayJournal reads its scene_start as it is made)
        start = journal.scene.scene_start
        if (
            not journal.is_recording
            and journal.scene is self.active_scene
            and start is not None
            and start.first_logic_frame is not None
        ):
            journal.begin(start=start, input_before_start=current_input())

    def _apply_resume_bridge(self: Self) -> None:
        """Inside a scope, start a frame its recording resumed after a scope as it began.

        The scope's replay holds the frame's resume bridge (glitchygames/replay/driver.py,
        rule 18): the frame clock, the FPS event timer and the polled input are set to what the
        recorded scene resumed with, at the top of the frame, before any of its work; the frame
        effects the recorded scope's end cleared (``_clear_frame_effects``) are cleared too.
        """
        session = self._playback_session
        if session is None:
            return
        bridge = session.sources.replay.frame_bridge
        if bridge is None:
            return
        # What the recorded scope's end did (_exit_playback): the SCREEN shake and sustained
        # rumble stopped, so a JITTER screen shake no longer draws from the shared shake stream.
        # (Its stream restore needs no repeat: streams are restored in place, so they hold the
        # states they had before the scope, which they hold here too.)
        self._clear_frame_effects()
        self._restore_logic_frame_state(
            frame_clock_seconds=bridge.frame_clock_seconds,
            fps_event_seconds=bridge.fps_event_seconds,
            input_before=apply_snapshot_changes(previous=IDLE_INPUT, changes=bridge.input_before),
        )

    def _restore_logic_frame_state(
        self: Self,
        *,
        frame_clock_seconds: float,
        fps_event_seconds: float,
        input_before: InputSnapshot,
    ) -> None:
        """Set what a recorded logic frame began with, at the top of the frame (inside a scope).

        A playback's first frame (``FirstLogicFrame``, ``_enter_playback``) and a frame its
        recording resumed in after a scope (``ResumeBridge``, ``_apply_resume_bridge``) both
        begin with the recorded frame clock, FPS event timer and polled input.

        Args:
            frame_clock_seconds: The frame clock the recorded frame began at.
            fps_event_seconds: When the last FPS event was posted, on that frame clock.
            input_before: The polled input the recorded frame's logic read.

        """
        set_frame_clock_seconds(seconds=frame_clock_seconds)
        self._previous_fps_event_seconds = fps_event_seconds
        set_current_input(snapshot=input_before)

    def _prepare_instant_replay_journal(self: Self, *, scene: Scene) -> None:
        """Make the journal of a scene that offers instant replay, as it is first set up.

        Called before its ``setup()`` (glitchygames/instant_replay.py, rule 2). A later setup
        (of a scene returned to) keeps its journal; a scene whose start is not
        captured and a scene a playback scope builds keep none.

        Args:
            scene: The scene being set up.

        """
        if scene.INSTANT_REPLAY_SECONDS is None:
            return
        start = scene.scene_start
        if start is None or start.first_logic_frame is not None or has_scoped_sources():
            return
        journal = self._instant_replay_journal
        if journal is not None and journal.scene is scene:
            return
        self._end_instant_replay_journal()
        game_engine = self.game_engine
        self._instant_replay_journal = InstantReplayJournal(
            scene=scene,
            game=game_engine.running_game.instance if game_engine is not None else None,
            scene_start_devices=scene_start_devices_record(
                input_devices=self.input_devices,
                midi_ports=(
                    ()
                    if game_engine is None
                    else [proxy.descriptor for proxy in game_engine.midi_manager.ports.values()]
                ),
            ),
        )

    def _journal_frame(self: Self, *, frame_dt: float) -> None:
        """Add the frame just ended to the journal, or end the journal if its scene has gone.

        The journal goes on while its scene, or the pause screen presenting it (the active
        scene's ``debug_subject``), ends the frame (glitchygames/instant_replay.py, rules 5, 6
        and 9).

        Args:
            frame_dt: The frame's raw dt, read before the frame ran.

        """
        journal = self._instant_replay_journal
        if journal is None:
            return
        if self._presented_scene() is not journal.scene:
            self._end_instant_replay_journal()
            return
        journal.add_frame(
            dt=frame_dt,
            scene=self.active_scene,
            control_events=self._frame_control_events,
            input_snapshot=current_input(),
        )
        # Past the fast-forward budget no instant replay can be shown again (the frame time a
        # playback re-runs only grows), so nothing more is kept (rule 11)
        budget_seconds = journal.scene.MAX_INSTANT_REPLAY_FAST_FORWARD_SECONDS
        if not journal.within_budget(maximum_seconds=budget_seconds):
            LOG.debug(
                'The instant-replay journal of %s passed its %s s budget and is dropped',
                type(journal.scene).__name__,
                budget_seconds,
            )
            self._end_instant_replay_journal()

    def _presented_scene(self: Self) -> Scene | None:
        """Return the scene the player sees: the active scene, or the scene it presents.

        A pause screen presents the paused game (``Scene.debug_subject``).

        Returns:
            The scene (None without an active scene).

        """
        if self.active_scene is None:
            return None
        return self.active_scene.debug_subject

    def _end_instant_replay_journal(self: Self) -> None:
        """Close and drop the instant-replay journal, if one is kept (instant_replay.py, rule 9)."""
        journal, self._instant_replay_journal = self._instant_replay_journal, None
        if journal is not None:
            journal.close()

    @property
    def playback_session(self: Self) -> PlaybackSession | None:
        """The playback scope in progress (glitchygames/replay/playback.py), or None."""
        return self._playback_session

    @property
    def last_playback_result(self: Self) -> ReplayResult | None:
        """How the last playback scope's replay went (kept when it ended), or None."""
        return self._last_playback_result

    @property
    def last_playback_outcome(self: Self) -> PlaybackOutcome | None:
        """How and why the last playback scope ended, or None."""
        return self._last_playback_outcome

    def request_playback(self: Self, *, request: PlaybackRequest) -> bool:
        """Enter a playback scope at the start of the next frame (glitchygames/replay/playback.py).

        A scope begins between frames, so the rebuilt scene's first frame is a whole frame, as
        the recorded one was, and the frame that asked runs to its end on the live doors. If
        the active scene changed by then (a ``next_scene`` switch at the end of the frame that
        asked), the request is dropped (logged): the scene to return to has gone.

        Args:
            request: The scope to enter (``start_playback`` builds it).

        Returns:
            False (logged) when a scope is already requested or in progress: scopes do not
            nest. True otherwise.

        """
        if self._requested_playback is not None or self.in_playback_scope:
            LOG.warning('A playback is already starting or playing; %s not started', request.kind)
            return False
        self._requested_playback = request
        # A scene asking from its setup() (a title screen starting the next demo as a demo
        # returns to it) is the one active from then on
        self._playback_requesting_scene = (
            self._scene_in_setup if self._scene_in_setup is not None else self.active_scene
        )
        return True

    def play_recording(self: Self, *, path: Path, then: Scene) -> None:
        """Play a recording as an attract-mode demo, then return to ``then``.

        The demo plays in a playback scope (glitchygames/replay/playback.py) from the start of
        the next frame, at the game's speed, and ends at the recording's end, at the first key
        or button press (``exit_on_input``), at a divergence (logged at WARNING, ``demo
        diverged: <description>``) or at the recording's own quit. A recording cut off part
        way plays to its last complete frame and ends as ``truncated``. A recording that
        cannot be played (missing, unreadable, of another game, with no scene start to
        begin at) is logged at WARNING, naming the demo and the reason, and nothing starts;
        so is a request while another playback is starting or playing. How it ended:
        ``last_playback_outcome``.

        Args:
            path: The recording.
            then: The scene to make active when the demo ends (usually the scene asking).

        """
        # Function-level import, for layering: glitchygames.replay.playback imports
        # glitchygames.scenes (it needs Scene), and scenes must not import replay at runtime, so
        # a module-level import here would be a cycle.
        from glitchygames.replay.playback import (
            DEMO_PLAYBACK,
            PlaybackOptions,
            start_playback_from_recording,
        )

        start_playback_from_recording(
            manager=self,
            path=path,
            then=then,
            options=PlaybackOptions(exit_on_input=True, kind=DEMO_PLAYBACK),
        )

    def instant_replay(self: Self) -> bool:
        """Show the active scene's last ``INSTANT_REPLAY_SECONDS``, then go on where it was.

        The scene is rebuilt from its start in a playback scope from the start of the next
        frame and plays its instant-replay journal (glitchygames/instant_replay.py): the frames
        before the last ``INSTANT_REPLAY_SECONDS`` of frame time run unseen, unpaced and silent,
        the rest are shown at the game's pace, then the live scene, never touched, goes on
        exactly where it was (glitchygames/replay/playback.py, rules 6 and 7). The player's
        presses do not end it; the game may, with ``end_playback``. How it ended:
        ``last_playback_outcome``.

        Returns:
            True when the instant replay will begin. False (logged; nothing happens) when the
            active scene keeps no journal (its class sets no ``INSTANT_REPLAY_SECONDS``, or
            its first logic frame has not run), the journal is past the scene's
            ``MAX_INSTANT_REPLAY_FAST_FORWARD_SECONDS``, or a playback is already starting or
            playing. Inside a playback of the journal, what the recorded scene was answered
            (nothing is requested: scopes do not nest).

        """
        # Function-level import, for layering (as in play_recording)
        from glitchygames.replay.playback import start_instant_replay

        return start_instant_replay(manager=self)

    def end_playback(self: Self) -> None:
        """End the playback scope in progress (a demo, an instant replay); the game goes on.

        Honoured from a supervisor (``add_supervisor``; the scope then ends once that frame
        ended, so the frame is played and compared whole) and between frames (at once). Its
        outcome's reason is ``'ended_by_game'``. Asked anywhere else in a frame, it is ignored
        (logged at DEBUG): inside a scope the only scene code running is the played scene's,
        whose call did nothing in its original run (no scope was playing then), as
        ``recorded_playback_answer`` keeps a playback request's answer. A control event
        handler's call (``add_control_event_handler``) is honoured only when a supervisor's own
        ``record_control_event`` ran it, inside the slot; the handlers of a frame's re-applied
        control events (a replayed breakpoint) run before the supervisors, outside the slot, so
        their call is ignored. Nothing when no scope is in progress (a requested one still
        begins).

        The player's presses reach no scene during an instant replay; a supervisor reads the
        player's polled input from ``playback_player_input`` to decide when to end it.
        """
        session = self._playback_session
        if session is None:
            return
        if not self._frame_in_progress:
            self._exit_playback(reason='ended_by_game')
            return
        if not self._in_supervisor_slot:
            LOG.debug('end_playback() asked by the played scene is ignored: it did nothing live')
            return
        sources = session.sources
        # First reason found wins, as PlaybackSources._note_end keeps it (the class has no
        # room for a public method that would do this)
        if sources.end_reason is None:
            sources.end_reason = 'ended_by_game'

    @property
    def playback_player_input(self: Self) -> InputSnapshot | None:
        """The player's polled input while a playback scope plays, or None outside one.

        The installed doors' latest snapshot (``current_input()`` is the recording's inside
        a scope): a supervisor reads it to end an instant replay at the player's press
        (``end_playback``).
        """
        session = self._playback_session
        if session is None:
            return None
        return session.sources.last_base_snapshot

    def request_transition(
        self: Self,
        next_scene: Scene | None,
        transition: Transition,
    ) -> None:
        """Request a scene switch with a visual transition effect.

        The transition starts on the next frame. During the transition,
        normal scene updates and rendering are paused.

        The scene whose code runs holds the request (``Scene.ask_for_change``), as it does the one
        ``Scene.transition_to`` makes.

        Args:
            next_scene: The scene to transition to.
            transition: A Transition object (FadeTransition, SlideTransition, etc.).

        """
        scene = required_scene(next_scene=next_scene)
        asking_scene = self._scene_whose_code_runs()
        if asking_scene is None:
            self._pending_transition = (scene, transition)
        else:
            asking_scene.ask_for_change(next_scene=scene, transition=transition)

    @property
    def _pending_transition(self: Self) -> tuple[Scene | None, Transition] | None:
        """The transition asked for or being started, as its next scene and itself, or None.

        Set only here, for one that no scene holds.
        """
        if self._transition_no_scene_holds is not None:
            return self._transition_no_scene_holds
        change = self.active_scene.change_asked_for if self.active_scene is not None else None
        if change is None or change[1] is None:
            return None
        return (change[0], change[1])

    @_pending_transition.setter
    def _pending_transition(
        self: Self, pending_transition: tuple[Scene | None, Transition] | None
    ) -> None:
        self._transition_no_scene_holds = pending_transition

    def _scene_whose_code_runs(self: Self) -> Scene | None:
        """The scene a sound played or a scene change asked for now belongs to.

        Returns:
            The one in ``setup()``, else the active scene, or None.

        """
        return self._scene_in_setup if self._scene_in_setup is not None else self.active_scene

    def _start_transition(self: Self, next_scene: Scene | None, transition: Transition) -> None:
        """Capture screenshots and begin a transition effect.

        Args:
            next_scene: The scene to transition to.
            transition: The Transition object.

        """
        self._pending_transition = (next_scene, transition)
        old_surface = self._capture_outgoing_scene()

        # Set up the new scene (off-screen) so we can capture it
        self.previous_scene = self.active_scene
        scene = next_scene
        self._leave_current_scene(next_scene=scene)
        unpausing = scene is not None and scene is self._paused_scene
        if unpausing:
            self._switch_to_make_after_transition = self._unpause_scene(scene=scene)
        else:
            self._setup_new_scene(scene)
        # Its first logic frame comes after the ride, which its playback repeats the arrival of
        # (glitchygames/scene_start.py, rule 7)
        start_capture = scene.scene_start_capture if scene is not None else None
        if (
            start_capture is not None
            and start_capture.start is not None
            and start_capture.start.first_logic_frame is None
        ):
            start_capture.arrived_by_transition = True
        self.active_scene = scene
        self._configure_active_scene(loads_resources=not unpausing)

        new_surface = self._capture_arriving_scene()

        # Start the transition effect with both screenshots
        transition.start(old_surface, new_surface)
        self._active_transition = transition
        self._pending_transition = None

    def _capture_outgoing_scene(self: Self) -> pygame.Surface:
        """Screenshot the scene being left, without its player and without a WORLD shake.

        The player is hidden so the transition can draw its own player overlay without
        doubling, and shown again afterwards. A world-space player is hidden with ``hidden``
        (the engine owns its ``visible``) and re-culled afterwards; a screen-space player's
        ``visible`` is written directly.

        Returns:
            A copy of the screen showing the outgoing scene.

        """
        # Looked up by name: player is the game's own attribute, which a scene may not have
        old_player = getattr(self.active_scene, 'player', None) if self.active_scene else None
        # Its own dirty mode, given back after the capture (hiding and showing it write dirty)
        old_player_mode = old_player.dirty if old_player is not None else None
        old_player_was_hidden = self._hide_world_player_for_capture(old_player)

        # Clear a WORLD shake so the old-floor screenshot is unshaken.
        camera_was_shaking = False
        if self.active_scene is not None and self.active_scene.camera.shake_effect.is_active:
            camera_was_shaking = True
            self.active_scene.camera.shake_effect.clear()
            self.active_scene.apply_camera_to_sprites()

        recapture_old_scene = bool(
            (old_player is not None or camera_was_shaking) and self.active_scene and self.screen
        )
        if recapture_old_scene:
            # Re-place world sprites (the WORLD shake they were placed with is now cleared);
            # a world-space player is already hidden, so positioning culls it
            self._position_active_world_sprites()
        if old_player is not None:
            if old_player_was_hidden is None:
                old_player.visible = False
            old_player.dirty = 0
        if recapture_old_scene:
            outgoing_scene = required(self.active_scene, what=ACTIVE_SCENE)
            screen = required(self.screen, what=MANAGER_SCREEN)
            outgoing_scene.update()
            outgoing_scene.light_sprites()
            if old_player is not None:
                # Not updated (dirty 0 above, so Scene.update skips its pose), but marked now:
                # the group erases where the hidden player was drawn
                mark_dirty_for_redraw(old_player)
            outgoing_scene.render(screen)
        old_surface = self.screen.copy() if self.screen else pygame.Surface((800, 600))
        if old_player is not None:
            if old_player_was_hidden is None:
                old_player.visible = True
            else:
                self._restore_world_player_after_capture(
                    player=old_player, was_hidden=old_player_was_hidden
                )
            # Its own mode back, marked so it is drawn again: a pinned player stays pinned
            old_player.dirty = old_player_mode
            mark_dirty_for_redraw(old_player)
        return old_surface

    @staticmethod
    def _hide_world_player_for_capture(player: object) -> bool | None:
        """Hide a world-space player with ``hidden`` for a transition capture.

        Returns:
            The player's previous ``hidden`` value, or None when there is no player or it is
            screen space (its ``visible`` is written directly instead).

        """
        if player is None or not is_world_positioned(player):
            return None
        # Looked up by name: a game's world sprite need not declare hidden (World Space)
        was_hidden = bool(getattr(player, 'hidden', False))
        cast('Any', player).hidden = True
        return was_hidden

    def _restore_world_player_after_capture(
        self: Self, *, player: object, was_hidden: bool
    ) -> None:
        """Give a world-space player back its ``hidden`` value and let the engine re-cull it.

        Positioning again sets ``visible`` from the screen and ``hidden``, so a player off
        screen stays invisible instead of being shown until the next frame.

        Args:
            player: The world-space player.
            was_hidden: Its ``hidden`` value before the capture.

        """
        cast('Any', player).hidden = was_hidden
        self._position_active_world_sprites()

    def _capture_arriving_scene(self: Self) -> pygame.Surface:
        """Screenshot the scene being entered (already set up and active), without its player.

        Snaps the camera (no lerp) and renders, so the screenshot shows the correct view for
        the transition: to the scene's camera target on the camera's followed axes only (an
        unfollowed axis stays where setup() put it), or, when camera_target() is None, to the
        player's position on both axes, as before follow targets existed. The player sprite
        is hidden during the capture (the transition draws its own player overlay) and
        restored afterwards.

        Returns:
            A copy of the screen showing the arriving scene.

        """
        if self.active_scene and self.screen:
            camera = self.active_scene.camera
            # Looked up by name: player is the game's own attribute, which a scene may not have
            player = getattr(self.active_scene, 'player', None)
            # Its own dirty mode, given back after the capture (hiding and showing it write dirty)
            player_mode = player.dirty if player is not None else None
            # A world-space player is hidden with hidden (positioning then culls it); a
            # screen-space player's visible is written directly, as it always was
            player_was_hidden = self._hide_world_player_for_capture(player)
            player_was_visible = True
            if player is not None:
                if player_was_hidden is None:
                    player_was_visible = getattr(player, 'visible', True)
                    player.visible = False
                player.dirty = 0
                camera_target = self.active_scene.camera_target()
                if camera_target is None:
                    # A screen-space player may have no world position: the camera snaps to 0
                    camera.snap_to(
                        target_x=getattr(player, 'world_x', 0.0),
                        target_y=getattr(player, 'world_y', 0.0),
                    )
                else:
                    target_x, target_y = camera_target
                    camera.snap_followed_axes_to(target_x=target_x, target_y=target_y)
            self.active_scene.dt_tick(0.001)
            # Place the arriving scene's world sprites, so its screenshot shows them in place
            self._position_active_world_sprites()
            if player is not None:
                if player_was_hidden is None:
                    player.visible = False
                player.dirty = 0
            self.active_scene.update()
            self.active_scene.light_sprites()
            if player is not None:
                # Not updated (dirty 0 above), but marked now: the group erases where the
                # hidden player was drawn
                mark_dirty_for_redraw(player)
            self.active_scene.render(self.screen)
            # Restore the player for when gameplay resumes
            if player is not None:
                if player_was_hidden is None:
                    player.visible = player_was_visible
                else:
                    self._restore_world_player_after_capture(
                        player=player, was_hidden=player_was_hidden
                    )
                # Its own mode back, marked so it is drawn again: a pinned player stays pinned
                player.dirty = player_mode
                mark_dirty_for_redraw(player)
        return self.screen.copy() if self.screen else pygame.Surface((800, 600))

    def _finalize_transition(self: Self) -> None:
        """Complete a transition and resume normal scene rendering.

        Last, the stick, trigger and hat motion held during it is delivered, so the scene knows
        where each control is before its first frame.
        """
        self._active_transition = None
        # Force a full redraw of the active scene (the frame loop stops when there is none, so
        # a transition never finishes without one)
        if self.active_scene:  # pragma: no branch - see above
            for sprite in self.active_scene.all_sprites:
                mark_dirty_for_redraw(sprite)
        held_motion, self._motion_held_during_transition = self._motion_held_during_transition, []
        self._deliver_held_motion(motions=[motion for motion, _origin in held_motion])
        # What a kept release asked for at the hand-back that began this transition
        switch_after_transition, self._switch_to_make_after_transition = (
            self._switch_to_make_after_transition,
            None,
        )
        if switch_after_transition is not None:
            self.switch_to_scene(*switch_after_transition)

    def _deliver_held_motion(self: Self, *, motions: Sequence[pygame.event.Event]) -> None:
        """Deliver motion held during a transition, each as an event of its own.

        Each goes to the scene active then, as a frame's events do: a takeover keeps it for the
        scene behind, and one that hands back on it leaves the rest to that scene.

        Args:
            motions: The motions, in order.

        """
        for motion in motions:
            required(self.game_engine, what=GAME_ENGINE).deliver_pygame_event(pygame_event=motion)

    @property
    def in_playback_scope(self: Self) -> bool:
        """True while a playback scope's doors are pushed (glitchygames/replay/playback.py).

        The one answer to "is a scope playing" for ownership: it holds from the moment the
        scope's doors are pushed until they are popped, including while its scene is cleaned
        up at its end (``playback_session`` is the scope's data, cleared first).
        """
        return has_scoped_sources()

    def _added_by_scope_code(self: Self) -> bool:
        """Report whether something added now belongs to the playback scope (rule 4 there).

        Returns:
            True inside a scope, unless a supervisor or control event handler the live game
            added is running (what live code adds is the live game's).

        """
        return self.in_playback_scope and not live_game_code_running()

    def add_supervisor(self: Self, *, supervisor: Supervisor) -> None:
        """Call ``supervisor`` once per frame at the supervisor slot (supervision.py).

        One the scope's code adds while a playback scope plays (the rebuilt scene's setup() or
        cleanup(), its event handlers) belongs to the scope and is removed when it ends
        (glitchygames/replay/playback.py, rule 4); supervisors added before the scope began,
        or by a live supervisor or handler while it plays, are the live game's.
        """
        self._supervisors.append(supervisor)
        if self._added_by_scope_code():
            self._scope_supervisors.append(supervisor)

    def remove_supervisor(self: Self, *, supervisor: Supervisor) -> None:
        """Stop calling ``supervisor``; unknown supervisors are ignored."""
        if supervisor in self._supervisors:
            self._supervisors.remove(supervisor)
        if supervisor in self._scope_supervisors:
            self._scope_supervisors.remove(supervisor)

    def add_control_event_handler(
        self: Self, *, kind: str, handler: Callable[[ControlEvent], None]
    ) -> None:
        """Call ``handler`` for every control event of ``kind`` (live or replayed).

        One the scope's code adds while a playback scope plays belongs to the scope and is
        removed when it ends, as a supervisor is (``add_supervisor``).
        """
        self._control_event_handlers.setdefault(kind, []).append(handler)
        if self._added_by_scope_code():
            self._scope_control_event_handlers.append((kind, handler))

    def remove_control_event_handler(
        self: Self, *, kind: str, handler: Callable[[ControlEvent], None]
    ) -> None:
        """Stop calling ``handler`` for control events of ``kind``; an unknown one is ignored.

        The counterpart of ``add_control_event_handler``. A handler removed while an event of its
        kind is being handled (by an earlier handler of it) gets none of the rest of that event
        (``record_control_event``: removed means skipped).
        """
        handlers = self._control_event_handlers.get(kind, [])
        if handler in handlers:
            handlers.remove(handler)
        if (kind, handler) in self._scope_control_event_handlers:
            self._scope_control_event_handlers.remove((kind, handler))

    def _remove_scope_supervision(self: Self) -> None:
        """Remove the supervisors and control event handlers a playback scope's code added."""
        # Every scope supervisor and handler is also in the live lists: add_supervisor and
        # add_control_event_handler add to both, remove_supervisor removes from both
        for supervisor in self._scope_supervisors:
            self._supervisors.remove(supervisor)
        self._scope_supervisors.clear()
        for kind, handler in list(self._scope_control_event_handlers):
            self.remove_control_event_handler(kind=kind, handler=handler)
        self._scope_control_event_handlers.clear()

    def _run_live_or_scope_code(
        self: Self, *, is_scope_code: bool, call: Callable[[], None]
    ) -> None:
        """Run a supervisor or handler, noting whether the live game's code is running.

        Inside a playback scope, what the live game's own supervisor or handler adds is the
        live game's (``_added_by_scope_code``), and so is what it posts: ``post_event`` marks
        those posts (``recording.live_game_posts``) so the scope delivers them to the live game
        instead of dropping them or handing them to its replay (glitchygames/replay/playback.py,
        rules 4 and 5). A scope's handler run from a live supervisor is the scope's again.

        Args:
            is_scope_code: True for one a playback scope's code added.
            call: Runs it.

        """
        was_running = live_game_code_running()
        set_live_game_code_running(running=self.in_playback_scope and not is_scope_code)
        try:
            call()
        finally:
            set_live_game_code_running(running=was_running)

    def reset_supervision(self: Self) -> None:
        """Forget every supervisor, control event handler and pending control event.

        ``begin_run`` calls it, so a run never inherits an earlier run's supervision from this
        singleton.
        """
        self._supervisors.clear()
        self._scope_supervisors.clear()
        self._control_event_handlers.clear()
        self._scope_control_event_handlers.clear()
        self._frame_control_events = []

    def begin_run(self: Self) -> InstantReplayJournal | None:
        """Start a new run on this singleton: nothing an earlier run left carries over.

        ``GameEngine.__init__`` calls it (a second engine in one process, a recording and then
        its replay, shares this scene manager): frames are numbered from 0 (as
        ``reset_sources()`` restarted the frame clock), supervision is reset
        (``reset_supervision``), and the quit request, the pacing deadline, the SCREEN shake,
        the stale-display flag, a transition the last run ended in and the motion it held, a
        requested or finished playback scope's state and the instant-replay journal are cleared,
        and the game-frame clock starts afresh (glitchygames/game_frames.py).

        The earlier run's instant-replay journal is detached, not closed: the caller closes it
        once nothing can fail (a failed engine build puts it back open, rule 7 of
        glitchygames/engine_context.py).

        Returns:
            The earlier run's journal, for the caller to close, or None when none was kept.
        """
        self.frame_number = 0
        restart_game_frame_clock()
        self.reset_supervision()
        self._held_presses = HeldPresses()
        self._overlay_keys_pressed = set()
        self.quit_requested = False
        self._timer_prev_deadline_ns = None
        self.screen_shake.clear()
        self._display_is_stale = False
        self._active_transition = None
        self._pending_transition = None
        self._switch_to_make_after_transition = None
        if self.active_scene is not None:
            # A run that ended in an error can leave its scene here
            self.active_scene.forget_changes_asked_for()
        self._motion_held_during_transition = []
        self._requested_playback = None
        self._playback_requesting_scene = None
        self._last_playback_result = None
        self._last_playback_outcome = None
        journal, self._instant_replay_journal = self._instant_replay_journal, None
        self._awaiting_first_logic_frame = True
        return journal

    def capture_run_state(self: Self) -> SlotRestore:
        """Capture what an engine build changes on this manager (rule 7 of engine_context.py).

        What ``begin_run`` clears, the supervision ``reset_supervision`` forgets, what the
        build sets (the screen, the update type, the debug overlay's panel, a replay's
        breakpoint handler) and whether it is initialized (``_reset``, which a game flag tool's
        harness calls): a failed build puts it back, the earlier run's journal included.

        Returns:
            Puts it back in place.
        """
        # A game flag tool's harness, run inside the build, resets the singleton (_reset), which
        # marks this manager uninitialized: put back, or the next SceneManager() call would
        # initialize it afresh, its run state and journal dropped
        initialized = self._initialized

        def restore_initialized() -> None:
            self._initialized = initialized

        restores = [
            restore_initialized,
            self._capture_frame_state(),
            self._capture_held_input_state(),
            self._capture_scene_change_state(),
            self.screen_shake.capture_state(),
            capture_list_items(self._supervisors),
            capture_list_items(self._scope_supervisors),
            capture_dict_items(self._control_event_handlers),
            *(capture_list_items(handlers) for handlers in self._control_event_handlers.values()),
            capture_list_items(self._scope_control_event_handlers),
        ]

        def restore() -> None:
            for restore_part in restores:
                restore_part()

        return restore

    def _capture_frame_state(self: Self) -> SlotRestore:
        """Capture the frame count, the screen and the frame's settings and flags.

        Returns:
            Puts them back.
        """
        frame_number = self.frame_number
        screen = self.screen
        update_type = self.update_type
        debug_overlay_panel = self.debug_overlay.panel
        quit_requested = self.quit_requested
        timer_prev_deadline_ns = self._timer_prev_deadline_ns
        display_is_stale = self._display_is_stale
        awaiting_first_logic_frame = self._awaiting_first_logic_frame
        frame_control_events = self._frame_control_events

        def restore() -> None:
            self.frame_number = frame_number
            self.screen = screen
            self.update_type = update_type
            self.debug_overlay.panel = debug_overlay_panel
            self.quit_requested = quit_requested
            self._timer_prev_deadline_ns = timer_prev_deadline_ns
            self._display_is_stale = display_is_stale
            self._awaiting_first_logic_frame = awaiting_first_logic_frame
            self._frame_control_events = frame_control_events

        return restore

    def _capture_held_input_state(self: Self) -> SlotRestore:
        """Capture the held presses, the overlay's keys and the motion held for a transition.

        Returns:
            Puts the same objects back (``begin_run`` replaces them, never changes them).
        """
        held_presses = self._held_presses
        overlay_keys_pressed = self._overlay_keys_pressed
        motion_held_during_transition = self._motion_held_during_transition

        def restore() -> None:
            self._held_presses = held_presses
            self._overlay_keys_pressed = overlay_keys_pressed
            self._motion_held_during_transition = motion_held_during_transition

        return restore

    def _capture_scene_change_state(self: Self) -> SlotRestore:
        """Capture the transitions, the active scene's asked changes, playback and the journal.

        Returns:
            Puts them back.
        """
        active_transition = self._active_transition
        pending_transition = self._pending_transition
        active_scene = self.active_scene
        takeover_asked_for = None if active_scene is None else active_scene.takeover_asked_for
        change_after_takeover = None if active_scene is None else active_scene.change_after_takeover
        requested_playback = self._requested_playback
        playback_requesting_scene = self._playback_requesting_scene
        last_playback_result = self._last_playback_result
        last_playback_outcome = self._last_playback_outcome
        instant_replay_journal = self._instant_replay_journal

        def restore() -> None:
            self._active_transition = active_transition
            self._pending_transition = pending_transition
            # Only a change the build forgot is put back: a scene that had asked for none keeps
            # its class's defaults (forget_changes_asked_for)
            if active_scene is not None:
                if active_scene.takeover_asked_for is not takeover_asked_for:
                    active_scene.takeover_asked_for = takeover_asked_for
                if active_scene.change_after_takeover is not change_after_takeover:
                    active_scene.change_after_takeover = change_after_takeover
            self._requested_playback = requested_playback
            self._playback_requesting_scene = playback_requesting_scene
            self._last_playback_result = last_playback_result
            self._last_playback_outcome = last_playback_outcome
            self._instant_replay_journal = instant_replay_journal

        return restore

    def record_control_event(self: Self, *, kind: str, data: Mapping[str, Any]) -> None:
        """Record a supervisor action in this frame and hand it to its handlers.

        The event is recorded (with a read-only copy of ``data``) before any handler runs.
        Every handler for ``kind`` runs, in registration order, even when an earlier one
        raises; then the first handler exception is re-raised, and any later ones are logged,
        so a broken handler fails loudly without silently skipping the others.
        """
        control_event = ControlEvent(kind=kind, data=data)
        self._frame_control_events.append(control_event)
        first_error: Exception | None = None
        scope_handlers = [
            scope_handler
            for scope_kind, scope_handler in self._scope_control_event_handlers
            if scope_kind == kind
        ]
        handlers = self._control_event_handlers.get(kind, [])
        # Removed means skipped: a handler an earlier one took away gets none of this event
        for handler in skipping_removed(
            handlers, still_present=lambda handler: handler in handlers
        ):
            try:
                self._run_live_or_scope_code(
                    is_scope_code=handler in scope_handlers,
                    call=lambda handler=handler: handler(control_event),
                )
            except Exception as error:
                if first_error is None:
                    first_error = error
                else:
                    LOG.exception('Another %r control event handler failed', kind)
        if first_error is not None:
            raise first_error

    def _run_supervisor_slot(self: Self) -> None:
        """Apply this frame's scheduled control events, then call every supervisor.

        The doors schedule the control events a recording holds for this frame (live play has
        none), so a replay re-applies them on the frame they happened in. Supervisors run in
        registration order; the list is copied so one may remove itself.
        """
        for control_event in active_sources().control_events_for_frame(
            frame_number=self.frame_number
        ):
            self.record_control_event(kind=control_event.kind, data=control_event.data)
        self._in_supervisor_slot = True
        try:
            for supervisor in list(self._supervisors):
                self._run_live_or_scope_code(
                    is_scope_code=supervisor in self._scope_supervisors,
                    call=lambda supervisor=supervisor: supervisor.on_frame(
                        frame_number=self.frame_number, scene=self.active_scene
                    ),
                )
        finally:
            self._in_supervisor_slot = False

    def _update_frame_services(self: Self) -> None:
        """Advance services that outlive scenes: screen shake, rumble, live voices and audio."""
        # The frame's audio work joins the frame time in the overlay's history. Hidden, an empty
        # entry keeps the histories aligned and the audio engine unread (the overlay off costs
        # nothing); it is read here once, so the audio panel reads it again only for its snapshot
        audio_engine = _existing_audio_engine()
        self.debug_overlay.record_frame(
            frame_seconds=self._performance_frame_seconds(),
            audio_work_by_kind=(
                audio_engine.last_frame_work_by_kind()
                if audio_engine is not None and self.debug_overlay.is_visible
                else None
            ),
        )
        self.screen_shake.update(self.dt)

        shakers = [self.screen_shake]
        active_camera = self._active_camera()
        if active_camera is not None:
            shakers.append(active_camera.shake_effect)
        self.rumble.update(
            shakers=shakers,
            dt=self.dt,
            # One send per device the game sees, whatever the input mode, asking no door (the
            # managers opened them). A playback never rumbles the player's real devices
            # (playback.py, rule 8): list() is no device
            devices=list if self.in_playback_scope else self._rumble_devices,
        )

        if audio_engine is None:
            return
        # The pending transition counts: a ride creates its motor before transition_to starts it
        pending_transition = (
            self._pending_transition[1] if self._pending_transition is not None else None
        )
        active_transitions = (self._active_transition, pending_transition)
        # A playback scope's stashed live scene, the scene it returns to and the live
        # previous scene (the game behind a pause screen the scope began from) wait behind
        # it: their voices pause, then play on (never released for good). The playback's own
        # scene switches set previous_scene to playback scenes, so the live one is the saved
        session = self._playback_session
        paused_owners: list[Scene | Transition] = (
            []
            if session is None
            else [
                owner
                for owner in (session.live_scene, session.then, session.saved_previous_scene)
                if owner is not None
            ]
        )
        # A transition that waits for a takeover's end keeps its sounds, paused, as the scene does
        paused_owners.extend(self._transitions_waiting_behind_takeovers())
        # The live voices and the library's follow the owner rules, the library's moved by the
        # frame's served dt (glitchygames/audio/engine.py; sound engine impl spec 4.2)
        audio_engine.update(
            dt=self.dt,
            active_scene=self.active_scene,
            previous_scene=self.previous_scene,
            active_transitions=active_transitions,
            paused_owners=paused_owners,
        )

    def _transitions_waiting_behind_takeovers(self: Self) -> list[Transition]:
        """Return the transitions kept for after a takeover (``Scene.change_after_takeover``).

        Returns:
            Those of the active scene (a takeover was asked for this frame), of the scene waiting
            behind one, and of the one waiting behind a playback scope's live scene.

        """
        waiting_scenes = (
            self.active_scene,
            self._paused_scene,
            self._live_paused_scene_behind_scope,
        )
        changes = [scene.change_after_takeover for scene in waiting_scenes if scene is not None]
        return [change[1] for change in changes if change is not None and change[1] is not None]

    def _rumble_devices(self: Self) -> list[RumbleDevice]:
        """Return every device the game sees (``input_devices``): each can be rumbled.

        Returns:
            The devices, in ``input_devices`` order (empty without an engine).

        """
        return list(self.input_devices)

    @property
    def audio(self: Self) -> AudioEngine:
        """The engine context's audio engine (sound engine impl spec 8), made on first use.

        Made from the game engine's channel partition (reserved now if it is not yet:
        ``GameEngine.reserved_channel_partition``) and sound options (``--sound-cache``,
        ``--sound-cache-memory``); without a game engine, on the default partition with cache
        ``ram``. Plays belong to the scene in ``setup()``, else the active scene, and short
        names resolve in that scene's ``SOUND_DIRECTORY``. (``audio_for`` makes it for a game
        engine not yet set here: the CRT power-on's, before the game is built.)
        """
        return self.audio_for(game_engine=self.game_engine)

    def audio_for(self: Self, *, game_engine: GameEngine | None) -> AudioEngine:
        """The engine context's audio engine, made on first use from ``game_engine``.

        ``audio`` with the game engine given rather than read from ``game_engine``, which
        ``GameEngine`` sets only as it builds the game: the CRT power-on asks before that
        (rulings R34, R35), and the engine it makes is the one ``audio`` returns afterwards.

        Args:
            game_engine: The game engine whose partition and sound options the audio engine is
                made from, or None for the default partition with cache ``ram``.

        Returns:
            The audio engine (the existing one, whatever ``game_engine`` is given, once made).
        """
        from glitchygames.audio.engine import (
            BYTES_PER_MEGABYTE,
            DEFAULT_CACHE_MEMORY_MEGABYTES,
            DEFAULT_SOUND_CACHE,
            NO_GAME_CACHE_FOLDER,
            AudioEngine,
            default_channel_partition,
            install_audio_engine,
        )
        from glitchygames.audio.library import CacheMode
        from glitchygames.replay.tools.identity import game_package

        audio_engine = _existing_audio_engine()
        if audio_engine is not None:
            return audio_engine
        partition = (
            default_channel_partition()
            if game_engine is None
            else game_engine.reserved_channel_partition()
        )
        options: Mapping[str, Any] = {} if game_engine is None else game_engine.options
        game = None if game_engine is None else game_engine.game
        return install_audio_engine(
            engine=AudioEngine(
                partition=partition,
                cache=CacheMode(options.get('sound_cache', DEFAULT_SOUND_CACHE.value)),
                # Each game keeps its own disk cache folder (the owner, 2026-11-15)
                game_name=NO_GAME_CACHE_FOLDER if game is None else game_package(game=game),
                # Live sounds start on this scene manager's own live pool
                live_pool=self._live_pool,
                memory_limit_bytes=int(
                    options.get('sound_cache_memory', DEFAULT_CACHE_MEMORY_MEGABYTES)
                )
                * BYTES_PER_MEGABYTE,
                scene_source=self._scene_whose_code_runs,
                frame_number=self.frame_number,
                # Made in gameplay (a first audio call in dt_tick), its compiles are the frame's
                setup_mode=self._scene_in_setup is not None or self._awaiting_first_logic_frame,
            )
        )

    def _live_pool(self: Self) -> LiveAudio:
        """The live pool ``Sound.start()`` plays on, made on first use from the engine's channels.

        Private since sound migration step 7: a game starts live sounds through
        ``audio.sound(Instrument(..., live=True)).start()``, never on the pool itself.

        Returns:
            The pool.
        """
        if self._live_audio is None:
            from glitchygames.audio.live import LiveAudio

            game_engine = self.game_engine
            channels = game_engine.live_voice_channels if game_engine is not None else ()
            self._live_audio = LiveAudio(channel_indices=channels)
        return self._live_audio

    def release_live_voices(self: Self) -> None:
        """Silence every live voice and give its channel back (an inner game's finish).

        Nothing happens when no live voice was ever asked for.
        """
        if self._live_audio is not None:
            self._live_audio.release_every_voice()

    def _debug_frame_info(
        self: Self, *, shake_offset: tuple[float, float], inspected_scene_label: str | None
    ) -> DebugFrameInfo:
        """Gather the per-frame engine readings the debug overlay displays.

        Args:
            shake_offset (tuple[float, float]): The current SCREEN shake offset.
            inspected_scene_label (str | None): Name of the scene the overlay inspects when it
                is not the active scene (a paused game), else None.

        Returns:
            DebugFrameInfo: The readings for this frame.

        """
        # Only an engine that already exists is read: drawing the panel never starts audio
        audio_engine = _existing_audio_engine()
        audio = None if audio_engine is None else audio_engine.snapshot()
        frame_input = current_input()
        mouse_position = frame_input.mouse_position if frame_input.mouse_focused else None
        return DebugFrameInfo(
            target_fps=float(self.target_fps),
            audio=audio,
            rumble_levels=self.rumble.sent_levels,
            screen_shake_offset=shake_offset,
            mouse_position=mouse_position,
            inspected_scene_label=inspected_scene_label,
            ai_status=self._ai_status(),
        )

    def _ai_status(self: Self) -> tuple[str, ...]:
        """Read the AI console's state for the overlay's AI panel.

        Returns:
            Its lines, or nothing for a run without AI.

        """
        console = None if self.game_engine is None else self.game_engine.ai_console
        return () if console is None else tuple(console.status_lines())

    def _active_scene_has_focused_sprite(self: Self) -> bool:
        """Report whether a sprite in the active scene has keyboard focus.

        Returns:
            bool: True when any sprite's is_active is True; False with no active scene.

        """
        if self.active_scene is None:
            return False
        # `is True` rather than truthiness: Mock sprites report a truthy Mock for any attribute
        return any(
            getattr(sprite, 'is_active', False) is True for sprite in self.active_scene.all_sprites
        )

    def on_key_down_event(self: Self, event: events.KeyEvent) -> None:
        """Handle the debug overlay keys, then forward key-down events as the proxy would.

        F3 toggles the overlay and F4 cycles its panels, unless a sprite in the active scene has
        keyboard focus (is_active), so typing into text fields is never intercepted. A repeat of
        either (the game's key repeat, the key held) goes where its press went: the overlay's
        does nothing, so a held F3 toggles once, and a sprite's goes to the scene, whose key
        capture hands it to that sprite, even if the press ended its focus. Every other
        key goes to the active scene (every Scene has the handler, and records the press first),
        or to the game engine when there is no active scene.

        Args:
            event (KeyEvent): The key-down event.

        Raises:
            AttributeError: If there is no active scene and the game engine has no handler.

        """
        if event.key in OVERLAY_KEYS:
            if self.is_key_repeat(event=event):
                if event.key in self._overlay_keys_pressed:
                    return
            elif not self._active_scene_has_focused_sprite():
                self._overlay_keys_pressed.add(event.key)
                self.debug_overlay.handle_key(key=event.key)
                return
            else:
                self._overlay_keys_pressed.discard(event.key)
        if self.active_scene is not None:
            # Recorded before dispatch, so a quit-key release knows this scene saw the press. A
            # repeat is not recorded: the key is still whoever's its first press made it, so a key
            # a text box took (and ended its typing with) never becomes the scene's quit key
            if not self.is_key_repeat(event=event):
                self.active_scene.record_key_press(key=event.key)
            self.active_scene.on_key_down_event(event)
        elif self.game_engine is not None and hasattr(self.game_engine, 'on_key_down_event'):
            self.game_engine.on_key_down_event(event)
        else:
            message = (
                f"'{type(self)}' object has no attribute 'on_key_down_event': neither the "
                'active scene nor the game engine provides it'
            )
            raise AttributeError(message)

    def _present_frame(self: Self, *, full_update: bool) -> None:
        """Present the frame just run, unless the doors present frames themselves.

        A watched replay's frames are presented by its viewer's outer tick instead
        (``EngineSources.presents_frames``; ``_present_held_frame``). An inner context's frames
        are never presented, whatever its doors say (a headless replay's present every frame):
        its host shows the render target, which ``_show_frame`` only makes opaque.

        Args:
            full_update: True to flip the whole display (transitions); False to use the
                configured update type.

        """
        if is_inner_context():
            self._show_frame(full_update=full_update)
            return
        if active_sources().presents_frames:
            present_started_seconds = clock.measured_seconds()
            self._show_frame(full_update=full_update)
            # Not the frame's processing time: a live window and a headless replay's dummy
            # display present at very different costs (glitchygames/replay/processing.py)
            self._frame_present_seconds += clock.measured_seconds() - present_started_seconds
        else:
            # What this frame drew never reached the display: the next presented frame must
            # update all of it, not only its own dirty rects (an instant replay's first shown
            # frame after its fast-forward)
            self._display_is_stale = True

    def _show_frame(self: Self, *, full_update: bool) -> None:
        """Show the rendered frame, shifted by any active SCREEN shake and overlaid if shown.

        The display surface always holds the clean frame between presents: a shaken or overlaid
        frame is copied, shifted and drawn on for the flip, then restored. Dirty-rect rendering,
        screenshots and transition captures therefore never see the shift, the black strips,
        the debug overlay or the doors' own overlays (``EngineSources.draw_under_overlays``, drawn
        before the debug overlay: OLD's frame; ``draw_overlay``, drawn last: a watched replay's
        status bar).

        An inner context's frame (glitchygames/render_target.py) is only made opaque: its host
        shows the render target, so nothing here touches the window (decision 6 of
        plans/2026-11-12-arcade-3-inner-game.md).

        Args:
            full_update: True to flip the whole display (transitions); False to use the
                configured update type.

        """
        if self.screen is not None:
            # Every presented frame is opaque: on a display with per-pixel alpha (cocoa) the
            # window shows alpha 0 as black, so a pixel copied from a surface carrying alpha 0
            # would be a black hole only on macOS (glitchygames/opacity.py, BUGS.md #142). A
            # render target in the display's format has that alpha too, and its host copies it
            make_opaque(surface=self.screen)
        if is_inner_context():
            return
        # The overlay also draws during transitions (it reflects active_scene); captures stay clean
        offset_x, offset_y = self.screen_shake.offset
        pixel_offset = (round(offset_x), round(offset_y))
        overlay_visible = self.debug_overlay.is_visible
        sources = active_sources()
        # A watched replay draws its status bar on every frame, so its frames are copied and
        # flipped whole like frames with a visible debug overlay
        sources_draw_overlay = sources.draws_overlay
        if self.screen is not None and (
            pixel_offset != (0, 0) or overlay_visible or sources_draw_overlay
        ):
            clean_frame = self.screen.copy()
            # Copied back, never blended: on real video drivers (cocoa) the display has
            # per-pixel alpha, and a pixel below 255 would let the overlay show through
            clean_frame.set_alpha(None)
            if pixel_offset != (0, 0):
                self.screen.fill(SHAKE_BORDER_COLOR)
                self.screen.blit(clean_frame, pixel_offset)
            if sources_draw_overlay:
                # Under the debug overlay, which stays readable over OLD's frame
                sources.draw_under_overlays(surface=self.screen)
            if overlay_visible and self.active_scene is not None:
                # A pause screen hands over the paused game, whose frozen picture it shows
                debug_subject = self.active_scene.debug_subject
                inspected_scene_label = (
                    None if debug_subject is self.active_scene else debug_subject.NAME
                )
                self.debug_overlay.draw(
                    self.screen,
                    scene=debug_subject,
                    screen_offset=pixel_offset,
                    frame_info=self._debug_frame_info(
                        shake_offset=(offset_x, offset_y),
                        inspected_scene_label=inspected_scene_label,
                    ),
                )
            if sources_draw_overlay:
                sources.draw_overlay(surface=self.screen)
            pygame.display.flip()
            self.screen.blit(clean_frame, (0, 0))
            self._display_is_stale = True
            return
        if self._display_is_stale:
            # The display still shows an older picture (the last shifted or overlaid frame, a
            # frame before unpresented ones, or the scene before a playback scope switched);
            # the surface holds the current one, so one full flip replaces it (a dirty-rect
            # update would not).
            self._display_is_stale = False
            pygame.display.flip()
            return
        if full_update:
            pygame.display.flip()
        else:
            self._update_display()

    @override
    def switch_to_scene(self: Self, next_scene: SceneInterface | None) -> None:
        """Switch to the next scene: at once, or, inside an event handler, once the event is over.

        Scenes change between events, never during one, so all of an event's handlers run on the
        scene it began on (``deliver_event``). In an event handler this only asks for the switch:
        the code after the call, and the event's other handlers, still see the old scene as
        ``active_scene``, and the next event goes to the new one. Asked for twice in one event,
        the last wins, and the earlier scene is never set up (asking for the active scene last
        stays on it). Asked for after ``Scene.unpause``, it is made from the resumed scene, as
        outside an event. It never replaces a ``stop`` asked for in the event. A handler
        that raises after asking drops the switch. What the switch itself raises (the new scene's
        ``setup``) comes out of the engine's event loop, not of this call.

        Anywhere else (``dt_tick``, code outside the frame) it switches before it returns.

        None ends the run, as ``stop`` does: after the frame in progress, with the scene active
        until then. In an event handler it is asked for like any switch, so a later one in the
        same event replaces it; elsewhere in a frame nothing undoes it. To end the run, a game
        calls ``quit``.

        The parameter keeps SceneInterface's signature, but the active scene must be a Scene
        (or None, which ends the run): the engine reads the attributes Scene declares.

        Args:
            next_scene (SceneInterface | None): The next scene to switch to: a Scene, or None.

        """
        scene = required_scene(next_scene=next_scene)
        if self._is_handing_back_kept_input:
            # The scene is not back yet (it is being given what was kept for it): the switch is
            # made from it once it is, so nothing is cleaned up or set up twice
            self._switch_asked_by_kept_input = (scene,)
            return
        if self._delivering_event:
            if self._switch_asked_for_in_event is not None:
                self.log.debug(
                    'Switching to scene "%s" replaces "%s", asked for in the same event',
                    scene,
                    *self._switch_asked_for_in_event,
                )
            self._switch_asked_for_in_event = (scene,)
            return
        if scene is None and (self._frame_in_progress or self._switch_in_progress):
            self._end_run_after_this_frame()
            return
        if scene != self.active_scene:
            self.screen_shake.clear()  # Pause, game over and direct switches never inherit a shake
            self.rumble.clear_sustained()  # ...nor leave a controller buzzing
            # Track the previous scene BEFORE any cleanup or setup
            self.previous_scene = self.active_scene
            self._reset_scene_timers()
            self._log_scene_switch(scene)
            was_in_progress, self._switch_in_progress = self._switch_in_progress, True
            self._switch_to_make_after_hand_back = None
            try:
                self._leave_current_scene(next_scene=scene)
                self._activate_new_scene(scene)
            finally:
                self._switch_in_progress = was_in_progress
            # What the hand-back's kept release asked for, now that the scene is back
            switch_after_hand_back = self._take_switch_to_make_after_hand_back()
            if switch_after_hand_back is not None:
                self.switch_to_scene(*switch_after_hand_back)

    def _take_switch_to_make_after_hand_back(self: Self) -> tuple[Scene | None] | None:
        """Return the switch a kept release asked for during the hand-back just made, and forget it.

        Returns:
            The scene asked for, in a tuple, or None for no switch.

        """
        asked, self._switch_to_make_after_hand_back = self._switch_to_make_after_hand_back, None
        return asked

    def _receive_kept_input_for(
        self: Self, *, scene: Scene, takeover: Scene | None = None
    ) -> tuple[Scene | None] | None:
        """Give a scene what was kept for it while a takeover was up; return the switch it asked.

        A switch a kept release's handler asks for is not made while the hand-back is under way,
        or it would be overwritten by the hand-back's own (and a dialog cleaned up twice, the
        scene asked for set up and never cleaned up). It is returned, for the caller to make once
        the scene is back. The last one asked for wins, as in any event. A stop is not touched:
        it is kept as always (``_stop_asked_for_in_event``).

        Args:
            scene: The scene being handed back.
            takeover: The takeover being left (None: whichever the scene waits behind).

        Returns:
            The scene asked for, in a tuple (None is the end of the run), or None for no switch.

        """
        was_handing_back, self._is_handing_back_kept_input = self._is_handing_back_kept_input, True
        asked_before, self._switch_asked_by_kept_input = self._switch_asked_by_kept_input, None
        try:
            scene.receive_input_kept_while_away(takeover=takeover)
        finally:
            self._is_handing_back_kept_input = was_handing_back
            asked, self._switch_asked_by_kept_input = self._switch_asked_by_kept_input, asked_before
        return asked

    def unpause_scene(self: Self, *, scene: Scene) -> None:
        """Hand a paused scene back (``Scene.unpause`` calls it; games call that).

        The scene first gets what was kept for it while the takeover was up, then the switch is
        made. Both wait, inside an event handler, for the event's end: until then the takeover
        keeps for the scene, so the rest of this event is not lost, and a handler that raises
        leaves the scene waiting as it was. A switch asked for earlier in the event is dropped;
        one asked for later is made too, after this.

        Args:
            scene: The paused scene.

        """
        if self._delivering_event:
            self._unpause_asked_for_in_event = scene
            self._switch_asked_for_in_event = None
            return
        asked_by_kept_input = self._receive_kept_input_for(scene=scene)
        self.switch_to_scene(scene)
        if asked_by_kept_input is not None:
            self.switch_to_scene(*asked_by_kept_input)

    def _deliver_input_kept_for_unpausing_scene(self: Self) -> None:
        """Give the scene an event unpaused what was kept for it, as that event ends.

        Still part of the event, so before the switch, as outside an event. The unpause and the
        switch asked for after it go on, and a switch a kept release's handler asks for is made
        after them, from the resumed scene: it is delivered last, so it is the later one and
        wins; a stop it asks for is kept.
        """
        unpausing_scene = self._unpause_asked_for_in_event
        if unpausing_scene is None:
            return
        switch_asked_for = self._switch_asked_for_in_event
        asked_by_kept_input = self._receive_kept_input_for(scene=unpausing_scene)
        self._unpause_asked_for_in_event = unpausing_scene
        self._switch_asked_for_in_event = (
            switch_asked_for if asked_by_kept_input is None else asked_by_kept_input
        )

    def _make_changes_asked_for_in_event(
        self: Self,
        *,
        unpausing_scene: Scene | None,
        switch_asked_for: tuple[Scene | None] | None,
        is_stopping: bool,
    ) -> None:
        """Make the scene changes an event asked for, now that it is over.

        Args:
            unpausing_scene: The scene to resume first (it has what was kept for it), or None.
            switch_asked_for: The scene to switch to then, in a tuple, or None for no switch.
            is_stopping: Whether the run ends instead of that switch.

        """
        if unpausing_scene is not None:
            self.switch_to_scene(unpausing_scene)
        if is_stopping:
            self.terminate()
        elif switch_asked_for is not None:
            self.switch_to_scene(*switch_asked_for)

    def _activate_new_scene(self: Self, scene: Scene | None) -> None:
        """Make a scene active (a switch, and a playback scope's rebuilt scene).

        It is set up first, unless it is the paused scene: that one still is.

        Args:
            scene: The scene (None ends the run).

        """
        unpausing = scene is not None and scene is self._paused_scene
        if unpausing:
            self._switch_to_make_after_hand_back = self._unpause_scene(scene=scene)
        else:
            self._setup_new_scene(scene)
        self._log_blocked_events(scene)
        self.active_scene = scene
        self._configure_active_scene(loads_resources=not unpausing)
        self._track_scene_performance(scene)

    @staticmethod
    def _track_scene_performance(scene: Scene | None) -> None:
        """Tell the performance manager which scene its frames are now (real scenes only).

        Args:
            scene: The scene made active.

        """
        from glitchygames.performance import AdaptiveClamping

        if scene:  # Only track performance for real scenes, not None
            AdaptiveClamping().set_current_scene(scene.NAME)

    def _switch_to_requested_scene(self: Self) -> None:
        """Make the change asked for, at the frame's end (``Scene.change_asked_for``)."""
        change = self.active_scene.change_asked_for if self.active_scene is not None else None
        if change is None:
            return
        next_scene, transition = change
        is_handed_back_to_leave = (
            next_scene is not None
            and next_scene is self._paused_scene
            and next_scene.change_after_takeover is not None
        )
        # A transition back to a scene that is leaving would run the scene's logic for its
        # picture: it is handed back plainly
        if transition is None or is_handed_back_to_leave:
            self.switch_to_scene(next_scene)
        else:
            self._start_transition(next_scene, transition)

    @override
    def play(self: Self) -> None:
        """Play the game."""
        return self.start()

    def _log_jitter_stats(self: Self, timer: object, wake_ns: int, deadline_ns: int) -> None:
        """Log timer jitter statistics if logging is enabled.

        Args:
            timer: The timer backend instance
            wake_ns: The actual wake time in nanoseconds
            deadline_ns: The target deadline in nanoseconds

        """
        # Cast timer to Any since it has dynamic methods (ns_now, etc.)
        timer_any: Any = timer
        jitter_ns = max(0, int(wake_ns - deadline_ns))
        # Log every fps_log_interval_ms
        interval_ns = int(float(self.fps_log_interval_ms) * 1_000_000)
        now_ns: int = timer_any.ns_now()
        buf = self._jitter_samples
        if not buf:
            # The first sample starts the first interval
            self._jitter_last_log_ns = now_ns
            self._jitter_interval_start_ns = now_ns
            self._jitter_late_frames = 0
        buf.append(jitter_ns)
        if len(buf) > JITTER_SAMPLE_BUFFER_MAX_SIZE:
            del buf[: len(buf) - JITTER_SAMPLE_BUFFER_MAX_SIZE]
        # Late frame if jitter > 0
        if jitter_ns > 0:
            self._jitter_late_frames += 1
        if now_ns - self._jitter_last_log_ns >= interval_ns:
            self._log_jitter_interval(buf, now_ns)

    def _log_jitter_interval(self: Self, buf: list[int], now_ns: int) -> None:
        """Log jitter statistics for the current interval and reset counters.

        Args:
            buf: Buffer of jitter sample values in nanoseconds
            now_ns: Current time in nanoseconds

        """
        data = sorted(buf)
        count = len(data)
        if count:
            p50 = data[int(0.50 * (count - 1))]
            p95 = data[int(0.95 * (count - 1))]
            p99 = data[int(0.99 * (count - 1))]
            p100 = data[-1]
            # Compute avg FPS and late-frame percentage over interval
            span_ns = max(1, now_ns - self._jitter_interval_start_ns)
            avg_fps = (count * 1_000_000_000) / span_ns
            late = self._jitter_late_frames
            late_pct = (late / count) * 100.0
            self.log.info(
                'Timer jitter ns: p50=%s p95=%s p99=%s max=%s frames=%s avg_fps=%.1f late=%.1f%%',
                p50,
                p95,
                p99,
                p100,
                count,
                avg_fps,
                late_pct,
            )
        self._jitter_last_log_ns = now_ns
        self._jitter_interval_start_ns = now_ns
        self._jitter_late_frames = 0

    def _handle_frame_pacing(
        self: Self,
        timer: object | None,
        period_ns: int,
        prev_deadline_ns: int | None,
        *,
        paced_seconds: float | None,
    ) -> None:
        """Wait for this frame's deadline on the timer (the engine's, or the fallback timer).

        Only paces: the frame is measured afterwards, by _finish_frame, with
        raw_counter_seconds().

        Args:
            timer: The timer backend instance (None only for an unpaced step)
            period_ns: Frame period in nanoseconds (0: no deadline to wait for)
            prev_deadline_ns: Previous frame deadline in nanoseconds (or None)
            paced_seconds: The doors' pacing for this frame (``paced_frame_seconds``): None
                paces to the target FPS, 0.0 (or less) never waits (a headless replay), a
                positive period paces to it (``period_ns`` already holds it).

        """
        # Unpaced: a headless replay's frame times come from the recording, so waiting would
        # only take real time
        if paced_seconds is not None and paced_seconds <= 0.0:
            return
        # A 0 ns period has no deadline: an uncapped run (target 0 FPS), or a positive paced
        # period shorter than half a nanosecond. Nothing waits, and no other clock is read
        if timer is not None and period_ns > 0:
            # Cast timer to Any since it has dynamic methods (compute_deadline, etc.)
            timer_any: Any = timer
            deadline_ns: int = timer_any.compute_deadline(prev_deadline_ns, period_ns)
            wake_ns: int = timer_any.sleep_until_next(deadline_ns)
            self._timer_prev_deadline_ns = deadline_ns
            # Deadlines use the timer's own clock; the frame is NOT measured with it. The pygame
            # backend's ns_now() is whole milliseconds (get_ticks() * 1_000_000), so a true
            # 16.67 ms cadence would be measured as 17, 17, 16 ms (58.8, 58.8, 62.5 FPS).
            # _finish_frame measures with raw_counter_seconds() instead (BUGS.md #26).
            # Optional jitter logging
            if self.engine_options.get('log_timer_jitter', False):
                self._log_jitter_stats(timer, wake_ns, deadline_ns)

    def _track_performance(self: Self, processing_time: float) -> None:
        """Feed this frame's FPS to the performance manager.

        Args:
            processing_time: Actual processing time in seconds

        """
        # Never a pygame.time.Clock's get_fps() (the manager once kept one for pacing):
        #   1. recomputes only every 10 tick() calls, so each value repeats for 10 frames,
        #   2. is 10000 / (milliseconds for the last 10 ticks), so values are quantized
        #      (357 = 10000/28, 385 = 10000/26, 500 = 10000/20, ...), and
        #   3. carries over from the previous scene (the clock is shared), so a new
        #      scene's first samples are stale.
        # The frame time _finish_frame measured with raw_counter_seconds() (the full
        # start-to-start period of the frame just finished), as the doors pass it on
        # (_performance_frame_seconds).
        performance_frame_seconds = self._performance_frame_seconds()
        current_fps = (1.0 / performance_frame_seconds) if performance_frame_seconds > 0 else 0.0
        self.performance_manager.track_fps_from_event(current_fps, processing_time)

    def start(self: Self) -> None:
        """Start the scene manager.

        Each frame starts at the previous frame's closing perf_counter() reading and ends in
        _finish_frame, which sets ``self.dt`` once, to that frame's start-to-start period, so
        logic in frame N receives the time frame N-1 took (engine audit #15).

        The blocking frame loop: ``begin_frames``, then ``run_frame_step`` while
        ``should_run_frames``, then ``end_frames``. An outer driver that must give control back
        between frames (a browser; glitchygames/host.py ``GameHost.run_async``) runs the same
        steps itself, one per tick, unpaced.
        """
        frame_start_seconds = self.begin_frames()
        while self.should_run_frames():
            frame_start_seconds = self.run_frame_step(frame_start_seconds=frame_start_seconds)
        self.end_frames()

    def begin_frames(self: Self) -> float:
        """Begin the run's frames: the frame clock's first reading and the first frame's dt.

        Returns:
            The perf_counter() reading the first frame starts at.

        """
        frame_start_seconds: float = clock.raw_counter_seconds()
        self._previous_fps_event_seconds = clock.frame_clock_seconds()
        # The first frame has no previous frame: its dt is the short time since the reading
        # above, as before (a replay's frame-time door returns the recorded first dt)
        self._set_frame_time(measured=clock.raw_counter_seconds() - frame_start_seconds)
        mark_frames_started()
        return frame_start_seconds

    def should_run_frames(self: Self) -> bool:
        """Return True while a scene is active, no quit was requested and the doors go on.

        Returns:
            Whether the frame loop continues.

        """
        return (
            self.active_scene is not None
            and self.quit_requested is False
            and not active_sources().stop_requested
        )

    def run_frame_step(self: Self, *, frame_start_seconds: float, paced: bool = True) -> float:
        """Run one step of the frame loop: one frame, or a held frame presented again.

        Args:
            frame_start_seconds: The perf_counter() reading this frame starts at (the previous
                step's return value, or ``begin_frames``').
            paced: True (``start``) paces the frame as always: the timer backend's deadline,
                else the pygame clock, or the doors' pacing. False (an outer driver that waits
                for its own tick, ``GameHost.run_async``) never waits or calibrates a timer:
                the wait for the next tick is the pacing, and is measured into the next
                frame's start-to-start dt like a pacing sleep.

        Returns:
            The perf_counter() reading the next frame starts at.

        """
        # The doors may hold the loop between frames (a paused watched replay): no frame
        # runs, the last one is presented again with the doors' overlay
        self.last_step_was_held = active_sources().hold_frame()
        if self.last_step_was_held:
            # Unless the hold ended the run (the viewer quit): nothing more to show
            if not active_sources().stop_requested:
                self._present_held_frame()
            # The hold is not part of the next frame's measured time
            return clock.raw_counter_seconds()

        # Frame pacing: the engine's timer backend, or the manager's own fallback timer without
        # one (a bare SceneManager, or the engine's timer failed to start); none when unpaced
        game_engine = self.game_engine
        timer = None
        if paced:
            engine_timer = game_engine.timer if game_engine is not None else None
            timer = engine_timer if engine_timer is not None else self.fallback_pacing_timer
        # The doors may pace the frame themselves (0.0: not at all, in a headless replay);
        # an unpaced step is never paced here
        paced_seconds = active_sources().paced_frame_seconds() if paced else 0.0
        period_ns = 0
        if timer is not None:
            period_ns = (
                timer.start_frame(self.target_fps)
                if paced_seconds is None
                else round(paced_seconds * 1_000_000_000)
            )

        # The frame's work starts here. A paced frame starts where the last one closed (after
        # its pacing sleep); an unpaced one now: the outer driver's wait since the last step's
        # closing reading is this frame's pacing, in its dt but never in its processing time
        work_start_seconds = frame_start_seconds if paced else clock.raw_counter_seconds()
        self._run_frame()

        # The frame's processing time: its work, without the pacing sleep that follows
        processing_seconds = clock.raw_counter_seconds() - work_start_seconds

        return self._finish_frame(
            frame_start_seconds=frame_start_seconds,
            timer=timer,
            period_ns=period_ns,
            paced_seconds=paced_seconds,
            processing_seconds=processing_seconds,
        )

    def end_frames(self: Self) -> None:
        """End the run's frames: log why they ended, empty the run's queue, terminate.

        The queue is emptied here, where every driver of the frame loop ends (``start``, the
        host, an inner game, the replay viewer), and not only in ``GameEngine``'s teardown: a
        frame posts some events after its own pump (FPSEVENT, at the end of ``_finish_frame``),
        so the last frame can leave one that no frame will take, depending on how long the run
        took (bugs/2026-11-26-a-test-left-its-event-for-the-next-one.md).
        """
        self._log_quit_info()
        discard_events_left_at_the_runs_end()
        self.terminate()

    def _present_held_frame(self: Self) -> None:
        """Present the latest frame while the doors hold the loop (a watched replay's outer tick).

        Nothing runs: no events are pumped (the doors read the viewer's keys in ``hold_frame``),
        no scene updates and the frame clock stands still. The display is flipped whole, with
        the debug overlay and the doors' overlay drawn on a copy as usual. The doors pace their
        holds (a watched replay's ``hold_frame`` sleeps until its viewer's next tick), so the
        loop does not spin.
        """
        self._show_frame(full_update=True)

    def _finish_frame(
        self: Self,
        *,
        frame_start_seconds: float,
        timer: object | None,
        period_ns: int,
        paced_seconds: float | None,
        processing_seconds: float,
    ) -> float:
        """End the frame: pace, measure it once, then record that one frame time.

        In order: pace (timer backend deadline on the timer's own clock, else the pygame
        clock; target 0 never sleeps, nor does a frame the doors leave unpaced) and log timer
        jitter; read raw_counter_seconds() once, which ends this frame and starts the next; set
        ``self.dt`` to the start-to-start period as the frame-time door returns it: the
        measurement when live, the recorded dt in a replay; add it to the frame clock; record
        it as the frame's FPS sample and post the FPS event when its interval of frame-clock
        time has passed (the frame clock replays exactly). Each frame's ``self.dt`` is set only
        here (_set_frame_time), so recorded frames sum exactly to elapsed time, and logic and the
        debug overlay in the next frame see the same value the statistics recorded (engine audit
        #15); the statistics take their frame time from _performance_frame_seconds, which is
        ``self.dt`` except in a ``--replay-fps real`` replay (this machine's measurement).

        The statistics are recorded after the closing reading, so their (microseconds of)
        work counts towards the next frame's period rather than going unmeasured.

        Args:
            frame_start_seconds: The perf_counter() reading this frame started at (the
                previous frame's closing reading).
            timer: The timer backend instance (or None).
            period_ns: Frame period in nanoseconds (0 if no timer or uncapped).
            paced_seconds: The doors' pacing for this frame (``paced_frame_seconds``, read when
                the frame started): None for the target FPS, 0.0 for none, else a period.
            processing_seconds: The frame's processing time, without pacing, in seconds.

        Returns:
            The closing perf_counter() reading: the next frame's start.

        """
        self._handle_frame_pacing(
            timer=timer,
            period_ns=period_ns,
            # The previous frame's deadline: only pacing sets it, after each frame's work
            prev_deadline_ns=self._timer_prev_deadline_ns,
            paced_seconds=paced_seconds,
        )

        closing_reading_seconds = clock.raw_counter_seconds()
        self._set_frame_time(measured=closing_reading_seconds - frame_start_seconds)
        # The frame clock (glitchygames/sources.py) is the sum of closed frames' dt: UI timing and
        # FPS events use it, so they replay exactly
        advance_frame_clock(seconds=self.dt)

        self._track_performance(processing_time=processing_seconds)
        frame_clock = clock.frame_clock_seconds()
        if self._should_post_fps_event(frame_clock, self._previous_fps_event_seconds):
            self._post_fps_event()
            self._previous_fps_event_seconds = frame_clock

        return closing_reading_seconds

    def _set_frame_time(self: Self, *, measured: float) -> None:
        """Set ``self.dt`` from a start-to-start measurement, through the frame-time door.

        The one writer of each frame's ``self.dt`` (start() for the first frame, _finish_frame
        for every later one); the measurement is kept for _performance_frame_seconds.

        Args:
            measured: The measured start-to-start time in seconds.

        """
        self._measured_frame_seconds = measured
        self.dt = active_sources().frame_seconds(measured=measured)

    def _performance_frame_seconds(self: Self) -> float:
        """The frame time FPS events, the performance manager and the debug overlay record.

        The one place the statistics get their frame time: the doors choose between the last
        measurement and ``self.dt`` (live play and a ``--replay-fps recorded`` replay use
        ``self.dt``, so a replay posts the recorded FPS; ``--replay-fps real`` uses the
        measurement; glitchygames/replay/driver.py).

        Returns:
            Seconds.

        """
        return active_sources().performance_frame_seconds(
            measured=self._measured_frame_seconds, frame_seconds=self.dt
        )

    def _run_frame(self: Self) -> None:
        """Run one frame (a transition frame or a scene frame), then end it at the doors.

        ``self.dt`` must already hold this frame's delta time. It is read before the frame
        runs and handed to the doors' ``end_frame`` as the frame's raw dt (a scene switch
        leaves the manager's ``self.dt`` alone: _reset_scene_timers resets only the scene
        timer). A transition's update receives it as is; scene
        logic and the camera aim receive it capped at the scene's MAX_FRAME_SECONDS
        (_scene_frame_seconds), which a replay re-derives from the scene class's attribute.
        The doors' ``end_frame`` (a recording samples the sprites there) runs after rendering,
        with the scene active at the end of the frame (after a switch, the new scene as set
        up), exactly as the golden-trace harness samples it.

        In-game playback (glitchygames/replay/playback.py): a requested scope is entered first,
        so its frame runs whole on the scoped doors. While a scope is in progress, an error in
        the frame (or in entering it) ends the scope: it is logged, the live game is restored,
        and the frame ends at the live doors. After ``end_frame`` the scope ends when its exit
        was requested or its recording ended or diverged. ``start()`` and the golden-trace
        harness share all of this.

        The instant-replay journal (glitchygames/instant_replay.py) begins or resumes at the
        top of the frame (``_begin_journal_frame``; inside a scope, a recorded resume is
        applied instead: ``_apply_resume_bridge``) and takes the frame after the doors ended
        it (``_journal_frame``).
        """
        self._frame_in_progress = True
        try:
            self._run_frame_steps()
        finally:
            self._frame_in_progress = False
        session = self._playback_session
        if session is not None and session.sources.end_reason is not None:
            self._exit_playback(reason=session.sources.end_reason)

    def _run_frame_steps(self: Self) -> None:
        """Run the frame and end it at the doors (``_run_frame``, with the frame in progress).

        The doors get the frame's processing time (glitchygames/replay/processing.py): its
        work from here to its end, without presenting it (``_present_frame``), without the
        doors' own ``end_frame`` and without the pacing that follows.
        """
        work_started_seconds = clock.measured_seconds()
        self._frame_present_seconds = 0.0
        audio_engine = _existing_audio_engine()
        if audio_engine is not None:
            audio_engine.begin_frame(frame_number=self.frame_number)
        self._enter_requested_playback()
        self._apply_resume_bridge()
        self._begin_scene_logic_frame()
        self._begin_journal_frame()
        frame_dt = self.dt
        installed_frame_dt = self._installed_doors_frame_seconds(frame_dt=frame_dt)
        # The onion skin's pairing clock (glitchygames/game_frames.py, rule 1): the scene whose
        # logic this frame runs, None for a transition's frame
        game_frame_clock().begin_frame(
            logic_scene=None if self._active_transition is not None else self.active_scene
        )
        self._run_in_playback_scope(step=self._run_frame_contents)
        processing_seconds = (
            clock.measured_seconds() - work_started_seconds - self._frame_present_seconds
        )
        # The frame's audio work, taken once whichever doors end the frame (the engine may
        # have been made during the frame)
        audio_engine = _existing_audio_engine()
        audio_frame = (
            None
            if audio_engine is None
            else audio_engine.take_frame_account(processing_seconds=processing_seconds)
        )
        session = self._playback_session
        if session is None:
            self._end_frame_at_doors(
                frame_dt=installed_frame_dt,
                processing_seconds=processing_seconds,
                audio_frame=audio_frame,
            )
            self._journal_frame(frame_dt=frame_dt)
        else:
            scoped_sources = session.sources
            # Only the comparison is the scope's: an error of the installed doors (a session
            # recorder that cannot write) propagates as it would outside a scope
            self._run_in_playback_scope(
                step=lambda: scoped_sources.compare_frame(
                    frame_number=self.frame_number,
                    dt=frame_dt,
                    scene=self.active_scene,
                    control_events=self._frame_control_events,
                )
            )
            scoped_sources.base.end_frame(
                frame_number=self.frame_number,
                dt=installed_frame_dt,
                scene=self.active_scene,
                control_events=self._frame_control_events,
                processing_seconds=processing_seconds,
                audio_frame=audio_frame,
            )
        self._frame_control_events = []
        self.frame_number += 1

    def _installed_doors_frame_seconds(self: Self, *, frame_dt: float) -> float:
        """Return the frame time the installed doors gave this frame, for their ``end_frame``.

        Outside a playback scope it is the frame's dt. Inside one the frame runs with the
        played recording's dt, while the installed doors answered with the live frame time (or,
        in a replay of the session, its recorded one): a recording of the session must hold
        that, because the scope's first frame's time was read as the live frame before it
        ended and advanced the live frame clock and FPS event timer (BUGS.md #196;
        glitchygames/replay/playback.py, rule 5).

        Args:
            frame_dt: The frame's dt, read before the frame ran.

        Returns:
            Seconds.

        """
        session = self._playback_session
        if session is None:
            return frame_dt
        installed_frame_seconds = session.sources.installed_frame_seconds
        # Entering the scope asks its doors for the frame time (_enter_playback), and every
        # later frame's time is asked as the frame before it ends (_finish_frame)
        return required(
            installed_frame_seconds, what='the frame time the playback scope asked its doors for'
        )

    def _begin_scene_logic_frame(self: Self) -> None:
        """Complete the active scene's start as its first logic frame begins (scene_start.py).

        At the top of a frame that will run the scene's logic (no transition plays), before
        any of its work: the streams, frame clock, FPS event timer and pending code-posted
        events are those the scene's logic begins with. Only the first such frame after the
        scene's setup counts (``SceneStartCapture.begin_first_logic_frame``).
        """
        if self._active_transition is not None:
            return
        if self.active_scene is None:
            return
        start_capture = self.active_scene.scene_start_capture
        if start_capture is not None:
            start_capture.begin_first_logic_frame(
                fps_event_seconds=self._previous_fps_event_seconds,
                earlier_internal_event_count=pending_code_post_count(),
                presses_dropped_before=self._held_presses.dropped,
            )

    def _enter_requested_playback(self: Self) -> None:
        """Enter the playback scope requested for this frame, if any (``request_playback``).

        A request made while a transition plays waits for the transition to end (the
        transition belongs to the live game, which the scope stashes). An error while entering
        is logged and undoes whatever was entered: the frame runs live.
        """
        request = self._requested_playback
        if (
            request is None
            or self._active_transition is not None
            or self._pending_transition is not None
        ):
            return
        self._requested_playback = None
        requesting_scene, self._playback_requesting_scene = self._playback_requesting_scene, None
        if self.active_scene is not requesting_scene:
            LOG.warning(
                'The %s playback was not started: the scene that asked for it has gone',
                request.kind,
            )
            return
        try:
            self._enter_playback(request=request)
        except Exception:
            LOG.exception('The %s playback could not start; the live game goes on', request.kind)
            # Its own line after the traceback (logged above), where a player reads last
            LOG.error(BUG_REPORT_HINT)  # ruff: ignore[error-instead-of-exception]
            self._exit_playback(reason='error')

    def _end_frame_at_doors(
        self: Self,
        *,
        frame_dt: float,
        processing_seconds: float,
        audio_frame: AudioFrameAccount | None,
    ) -> None:
        """Tell the active doors the frame ended (a recording writes it, a replay compares it).

        Args:
            frame_dt: The frame's raw dt, read before the frame ran.
            processing_seconds: The frame's processing time (``_run_frame_steps``).
            audio_frame: The frame's audio work, or None without an audio engine.

        """
        active_sources().end_frame(
            frame_number=self.frame_number,
            dt=frame_dt,
            scene=self.active_scene,
            control_events=self._frame_control_events,
            processing_seconds=processing_seconds,
            audio_frame=audio_frame,
        )

    def _run_in_playback_scope(self: Self, *, step: Callable[[], None]) -> None:
        """Run part of a frame; inside a playback scope, an error in it ends the scope.

        Outside a scope the error propagates as always. Inside one (including while it is
        entered), it is logged, the scope ends (``_exit_playback``: the live game comes back
        untouched) and the frame goes on at the live doors.

        Args:
            step: The part of the frame.

        """
        if self._playback_session is None:
            step()
            return
        try:
            step()
        except Exception:
            LOG.exception('Playback failed; returning to the live game')
            # Its own line after the traceback (logged above), where a player reads last
            LOG.error(BUG_REPORT_HINT)  # ruff: ignore[error-instead-of-exception]
            self._exit_playback(reason='error')

    def _run_frame_contents(self: Self) -> None:
        """Run the frame itself: a transition frame or a scene frame (``_run_frame``)."""
        # During a transition, render the transition effect instead of the scene
        if self._active_transition is not None:
            transition_done = self._active_transition.update(self.dt)
            self._process_transition_events()
            self._run_supervisor_slot()
            self._update_frame_services()
            # A transition frame presents, so the display surface exists
            screen = required(self.screen, what=MANAGER_SCREEN)
            self._active_transition.render(screen)
            self._present_frame(full_update=True)
            if transition_done:
                self._finalize_transition()
        else:
            self._run_scene_frame()

    def _begin_playback_session(self: Self, *, request: PlaybackRequest, live_scene: Scene) -> None:
        """Save what the scope's end restores, push the scoped doors and serve its flags.

        From the session on, an error ends the scope and ``_exit_playback`` restores all of it.

        Args:
            request: The scope to enter.
            live_scene: The active scene, stashed for the scope.

        """
        session = request.begin_session(
            live_scene=live_scene,
            previous_scene=self.previous_scene,
            fps_event_seconds=self._previous_fps_event_seconds,
        )
        push_scoped_sources(sources=request.sources)
        try:
            # Events an earlier scope held and has not delivered yet (it ended into a scene
            # that started this one) belong to the live game: held again, ahead of this scope's
            # own
            request.sources.held_live_events[:0] = take_redelivered_events()
            # From here on an error ends the scope, and _exit_playback restores all of the above
            self._playback_session = session
        except BaseException:
            # No session yet, so _exit_playback has nothing to end: pop the doors here, or they
            # stay pushed over the live game
            pop_scoped_sources()
            raise
        # The recording's gameplay flag values, before its scene is rebuilt (its setup() may
        # read one); _exit_playback puts the live run's back (rule 9 of replay/playback.py)
        session.serve_gameplay_flags()

    def _enter_playback(self: Self, *, request: PlaybackRequest) -> None:
        """Begin a playback scope, between frames (glitchygames/replay/playback.py).

        Saves what the scope's end restores (the random streams, the frame clock, the FPS event
        timer, ``previous_scene``) and stashes the live scene without ``cleanup()``; pushes the
        scoped doors (before the rebuild, so the rebuilt scene opens sandboxed saves and captures
        its own start); sets the live rumble controller aside (rule 8 there); records the
        ``playback`` control event; rebuilds the scene from its start, which sets the streams and
        frame clock it began with; makes it active by the steps a switch takes
        (``_activate_new_scene``), with no shake or rumble carried in, and repeats a transition's
        arrival step for a scene that arrived by one
        (``_capture_arriving_scene``). Then this frame is its first logic frame
        (glitchygames/scene_start.py, rule 7): the streams, frame clock and FPS event timer are set
        as that frame began, its dt and the polled input before it come from the scoped doors (the
        recording's).

        Args:
            request: The scope to enter.

        Raises:
            RuntimeError: If no scene is active (there is no live game to return to).

        """
        live_scene = self.active_scene
        # Never None in a run: frames run only while a scene is active, and the scope is
        # entered only while the scene that asked for it is active (_enter_requested_playback)
        if live_scene is None:  # pragma: no cover - a guard for callers outside the frame loop
            message = f'A {request.kind} playback needs an active scene to return to'
            raise RuntimeError(message)
        self._begin_playback_session(request=request, live_scene=live_scene)
        # The playback's rumble (its scene's pulses and shakes) goes to a controller of its own
        # that reaches no device (_update_frame_services), so the live game's waits untouched.
        # First of all: _exit_playback needs it back whatever fails below (the devices' opening)
        self._live_paused_scene_behind_scope = self._paused_scene
        self._paused_scene = None
        # The recording's presses are not the player's
        self._live_held_presses_behind_scope = self._held_presses
        self._held_presses = HeldPresses(
            down=_controls_down(snapshot=request.sources.replay.start_input),
            dropped=request.first_logic_frame.presses_dropped_before,
        )
        self._live_rumble_behind_scope = self.rumble
        self.rumble = RumbleController(intensity=self.rumble.intensity)
        # The played scene sees the recording's devices, opened through the scope's devices
        # door in the input mode it was recorded in; the live game's wait untouched (BUGS.md
        # #184.3; _exit_playback puts them back)
        game_engine = self.game_engine
        if game_engine is not None:
            replay = request.sources.replay
            game_engine.enter_playback_devices(
                recorded=recorded_devices(
                    options=replay.header.get('options'),
                    scene_start_devices=replay.header.get(SCENE_START_DEVICES_HEADER_FIELD),
                ),
                registry=replay.devices(),
            )
        LOG.info('Starting the %s playback of %s', request.kind, request.scene_class.__name__)
        self.record_control_event(
            kind=PLAYBACK_KIND, data={'source': request.kind, 'frames': request.frame_count}
        )
        scene = rebuild_scene(
            start=request.start, scene_class=request.scene_class, options=self.engine_options
        )
        self._clear_frame_effects()
        # Made active by the steps a switch takes (the live scene is stashed, not cleaned up)
        self._reset_scene_timers()
        self._log_scene_switch(scene)
        self._activate_new_scene(scene)
        # The display shows the live scene: the playback's first presented frame updates all
        # of it
        self._display_is_stale = True
        first_logic_frame = request.first_logic_frame
        if first_logic_frame.arrived_by_transition:
            self._capture_arriving_scene()
        restore_stream_states(states=first_logic_frame.random_states)
        # The first played frame's logic polls what the recorded one did, not the live input
        self._restore_logic_frame_state(
            frame_clock_seconds=first_logic_frame.frame_clock_seconds,
            fps_event_seconds=first_logic_frame.fps_event_seconds,
            input_before=request.sources.replay.start_input,
        )
        self._set_frame_time(measured=self._measured_frame_seconds)
        # The live scene's instant-replay journal waits behind the scope and resumes on the
        # first frame after it (glitchygames/instant_replay.py, rule 7). Last, once entered:
        # a scope that fails to start leaves no gap to bridge
        journal = self._instant_replay_journal
        if journal is not None:
            journal.suspend()

    def _exit_playback(
        self: Self, *, reason: PlaybackEndReason, switches_to_then: bool = True
    ) -> None:
        """End the playback scope in progress and return to the live game (nothing if none).

        Keeps the replay's result (``last_playback_result``) and the outcome with ``reason``
        (``last_playback_outcome``); cleans up the playback's active scene (an error doing so is
        logged); then, whatever happened, removes the supervisors added during the scope, pops
        the scoped doors, restores the random streams, the
        frame clock, the FPS event timer, ``previous_scene`` and the live polled input (the
        installed doors' latest), and makes the stashed live scene active again without setting it
        up again (its snap mode, the event proxies, the caption and a full redraw), with no shake or
        rumble carried out. The events the scope held for the live game (its own posts, the player's
        releases, each stick axis's and hat's latest value, device events and the notifications of
        ``PLAYBACK_HELD_EVENT_TYPES``) are delivered before the next pump in the order they
        were pumped (``sources.redeliver_events``), unless the run is ending (dropped: no frame
        follows). A ``then`` other than the live scene is then switched to normally (the live scene
        is cleaned up as it is left), unless the run is ending.

        The frame that ends the scope still finishes afterwards (``_finish_frame``), so the
        restored live frame clock resumes one frame later: it advances by that frame's dt.

        Args:
            reason: Why the scope ends (``PlaybackOutcome.reason``).
            switches_to_then: False when the run is ending (``terminate``): the live scene is
                restored, to be torn down, and ``then`` is not set up.

        """
        session = self._playback_session
        if session is None:
            return
        self._playback_session = None
        result = session.sources.replay.result
        self._last_playback_result = result
        self._last_playback_outcome = session.outcome(reason=reason)
        LOG.info('The %s playback ended: %s', session.kind, reason)
        LOG.debug('%s', result.report())
        if reason == 'diverged' and result.divergence is not None:
            LOG.warning('%s diverged: %s', session.kind, result.divergence.describe())
        try:
            # The live scene is active only when the scope failed before its scene was
            self._cleanup_playback_scenes(live_scene=session.live_scene)
        except Exception:
            LOG.exception('The playback scene failed to clean up')
        finally:
            # A transition the playback started belongs to it (none of the live game's runs:
            # a scope begins only between transitions)
            self._active_transition = None
            self._pending_transition = None
            # The motion it held is the playback's too: the live game's next ride must not give it
            self._motion_held_during_transition = []
            # Supervisors and handlers the scope's code added (its cleanup above included) end
            # with it (rule 4); the live ones stay
            self._remove_scope_supervision()
            # The live game's devices, set aside by _enter_playback, before its doors return
            game_engine = self.game_engine
            if game_engine is not None:
                game_engine.exit_playback_devices()
            pop_scoped_sources()
            # The random streams and the flag answers as the scope began (rule 9 of
            # replay/playback.py)
            session.restore_streams_and_flags()
            set_frame_clock_seconds(seconds=session.saved_frame_clock_seconds)
            self._previous_fps_event_seconds = session.saved_fps_event_seconds
            # The playback's own scene switches set it to playback scenes
            self.previous_scene = session.saved_previous_scene
            self._restore_live_paused_scene()
            self._held_presses = required(
                self._live_held_presses_behind_scope,
                what='the live presses the playback set aside',
            )
            self._live_held_presses_behind_scope = None
            # _enter_playback sets it right after the session, before anything that can fail (the
            # devices' opening comes after)
            self.rumble = required(
                self._live_rumble_behind_scope,
                what='the live rumble controller the playback set aside',
            )
            self._live_rumble_behind_scope = None
            self._clear_frame_effects()
            # The display shows the playback's last frame: the live scene's first presented
            # frame updates all of it, not only its own dirty rects
            self._display_is_stale = True
            set_current_input(snapshot=session.sources.last_base_snapshot)
            # In the order they were pumped; when the run ends no frame follows to deliver them
            if switches_to_then:
                redeliver_events(events=session.sources.held_live_events)
                # The playback scene's posts made after its frame's last pump (update(), its
                # event handlers, its cleanup above) are still queued: never the live game's.
                # The live doors' next read drops them, and they are no longer pending, so
                # nothing counts them as posted (a scene start's or resume bridge's earlier
                # events)
                scope_posts, queued_live_game_posts = self._forget_posts_still_pending(
                    session=session
                )
                # The live game's own supervisors' and handlers' posts are posted again, in
                # posting order: those the scope's pumps held, then those still queued (whose
                # queued copies are dropped like the scope's, so each arrives once). Pending
                # as the live scene resumes, they are what its journal's resume bridge counts
                # as earlier events (a later instant replay serves them, as no code of it
                # posts them)
                discard_scope_posts(posts=[*scope_posts, *queued_live_game_posts])
                live_game_posts().clear()
                # Each as it was posted: an input post (post_input_event) stays input
                for event, is_input in [
                    *session.sources.held_live_game_posts,
                    *(
                        (pygame.event.Event(*post), is_input_post(post=post))
                        for post in queued_live_game_posts
                    ),
                ]:
                    if is_input:
                        post_input_event(event)
                    else:
                        post_event(event)
            # Outside a scope every post is the live game's
            live_game_posts().clear()
            self._resume_live_scene(scene=session.live_scene)
        if switches_to_then and session.then is not session.live_scene:
            self.switch_to_scene(session.then)

    @staticmethod
    def _forget_posts_still_pending(
        *, session: PlaybackSession
    ) -> tuple[list[tuple[int, dict[str, Any]]], list[tuple[int, dict[str, Any]]]]:
        """Take the posts made inside a playback scope that no pump returned yet off the tracker.

        After the scope's first pump every pending post was made inside it (its pumps hold the
        live game's earlier posts and hand the rest to its replay): the scope's code's, or the
        live game's own supervisors' and handlers' (``recording.live_game_posts``: made in the
        frame that ends it, say right after ``end_playback()``). Before it, the live game's
        posts from before the scope come first; they stay pending, to arrive as usual.

        Args:
            session: The scope ending.

        Returns:
            The scope's code's posts and the live game's supervisors' and handlers' posts, each
            as (type, attributes), in posting order.

        """
        pending = pending_internal_posts()
        live_post_count = (
            0 if session.sources.has_pumped else len(session.sources.live_posts_before_scope)
        )
        posts_since_scope = pending[live_post_count:]
        del pending[live_post_count:]
        scope_posts = [post for post in posts_since_scope if not is_live_game_post(post=post)]
        queued_live_game_posts = [
            post for post in posts_since_scope if is_live_game_post(post=post)
        ]
        return scope_posts, queued_live_game_posts

    def _cleanup_playback_scenes(self: Self, *, live_scene: Scene) -> None:
        """Clean up the playback's active scene, and a game the playback itself paused.

        Args:
            live_scene: The stashed live scene, active only when the scope failed before its
                own scene was: never cleaned up here.

        """
        was_in_progress, self._switch_in_progress = self._switch_in_progress, True
        try:
            if self.active_scene is not None and self.active_scene is not live_scene:
                self._cleanup_current_scene()
        finally:
            try:
                self._cleanup_paused_scene()
            finally:
                self._switch_in_progress = was_in_progress

    def _restore_live_paused_scene(self: Self) -> None:
        """Put the live game's paused scene back behind its pause screen (a scope's end)."""
        self._paused_scene = self._live_paused_scene_behind_scope
        self._live_paused_scene_behind_scope = None

    def _resume_live_scene(self: Self, *, scene: Scene) -> None:
        """Make a stashed scene active again as it was: no setup(), only what is drawn anew.

        Args:
            scene: The live scene a playback scope stashed.

        """
        self._log_scene_switch(scene)
        self.active_scene = scene
        self._activate_scene_snap_mode(scene)
        self._set_display_caption()
        self._setup_event_proxies()
        self._force_scene_redraw()
        self._redraw_scene_background()
        self._track_scene_performance(scene)

    def _clear_frame_effects(self: Self) -> None:
        """Stop the SCREEN shake and sustained rumble (a playback scope's start and end)."""
        self.screen_shake.clear()
        self.rumble.clear_sustained()

    def _run_scene_frame(self: Self) -> None:
        """Run one non-transition frame of the active scene.

        Starts the camera's frame, updates the scene, processes events, runs the supervisor
        slot (glitchygames/supervision.py), updates frame services, aims the camera, positions
        world sprites, renders the frame, advances the WORLD shake of a camera nothing moved,
        presents the frame, then starts a pending transition or performs a requested scene
        switch. ``self.dt`` must already hold this
        frame's delta time. The aim and the still-camera shake step are skipped when the
        active scene was switched mid-frame (during its logic or events, as resuming from the
        pause screen does): that scene ran no logic this frame, so its camera waits for its
        first dt_tick.
        """
        # Order matters: begin_frame() first, so a camera.update() the game made last frame
        # does not count as this frame's (the double-update warning in aim_camera). Then
        # Scene.dt_tick, events, the supervisor slot (after logic and events, so supervisors read
        # the frame's final logic state; before the aim and positioning, so what they change is
        # drawn this frame), frame services (shake and rumble, so positioning uses this
        # frame's WORLD shake offset), the camera aim and positioning, so sprites spawned in
        # dt_tick are placed before their first render. Scene.update() and then the lighting
        # step (Scene.light_sprites) run inside _render_scene, after positioning.
        # A scene frame runs the active scene's logic (_update_scene): there is always one
        logic_scene = required(self.active_scene, what=ACTIVE_SCENE)
        logic_scene.camera.begin_frame()
        # Logic and the camera aim share one (possibly capped) dt; self.dt stays the raw frame
        # time for the frame services, pacing and FPS statistics
        scene_dt = self._scene_frame_seconds()
        self._update_scene(scene_dt=scene_dt)
        self._process_events()
        self._run_supervisor_slot()
        self._update_frame_services()
        # A scene switched to during this frame (resuming from the pause screen switches while
        # events are processed) ran no logic this frame, so its camera is not aimed either:
        # camera time stays in step with the scene's dt_tick, as when games moved the camera
        # in dt_tick. Its world sprites are still positioned for this frame's render.
        if self.active_scene is logic_scene:
            self._aim_active_camera(scene_dt=scene_dt)
        # The display surface may appear only after startup; positioning needs its size
        self.update_screen()
        self._position_active_world_sprites()
        self._render_scene()
        # After the render phase, where game code may still call camera.update() (in update()):
        # a WORLD shake that nothing advanced this frame advances now, once, so it decays on a
        # camera that stands still (sprites drawn from it settle on the next frame)
        if self.active_scene is logic_scene:
            self._advance_still_camera_shake(scene_dt=scene_dt)
        self._present_frame(full_update=False)

        waiting_scene = self._paused_scene
        is_leaving = waiting_scene is not None and waiting_scene.change_after_takeover is not None
        self._switch_to_requested_scene()
        if is_leaving and self.active_scene is waiting_scene:
            # Handed back only now, with a change of its own kept: made at once, or the scene would
            # run another frame's logic after it asked to leave (PaddleSlap saves its score there)
            self._switch_to_requested_scene()

    def _active_camera(self: Self) -> Camera2D | None:
        """Return the active scene's camera, or None without an active scene.

        Every Scene has a camera; without an active scene the engine's camera steps are
        skipped.

        Returns:
            The active scene's Camera2D, or None when there is no active scene.

        """
        if self.active_scene is None:
            return None
        return self.active_scene.camera

    def _scene_frame_seconds(self: Self) -> float:
        """The dt the active scene's logic and camera aim receive this frame.

        self.dt, capped at the scene's MAX_FRAME_SECONDS when it sets one. After a hitch the
        scene advances at most the cap, while self.dt keeps the whole frame for pacing, FPS
        statistics and services.

        Returns:
            The scene's dt in seconds.

        """
        cap = self.active_scene.MAX_FRAME_SECONDS if self.active_scene is not None else None
        if cap is None:
            return self.dt
        return min(self.dt, cap)

    def _aim_active_camera(self: Self, *, scene_dt: float) -> None:
        """Aim the active scene's camera at its camera target (glitchygames.world.aim_camera).

        Called only while the scene whose logic ran this frame is still active.

        Args:
            scene_dt: The scene's dt this frame (_scene_frame_seconds).

        """
        scene = required(self.active_scene, what=ACTIVE_SCENE)
        aim_camera(scene=scene, camera=scene.camera, dt=scene_dt)

    def _advance_still_camera_shake(self: Self, *, scene_dt: float) -> None:
        """Advance the active camera's WORLD shake if nothing advanced it this frame.

        The shake advances when the camera moves (the engine aim or a game camera.update()).
        A camera nobody moved this frame (no follow target and no game update, or
        camera_target() returned None, as games do after game over) gets the advance here, with
        the dt the aim would have used, so the shake decays and its rumble stops instead of
        staying at full strength. Exactly one advance per frame in every case.

        Args:
            scene_dt: The scene's dt this frame (_scene_frame_seconds).

        """
        camera = self._active_camera()
        if camera is None or camera.shake_advanced_this_frame:
            return
        camera.advance_shake(dt=scene_dt)

    def _position_active_world_sprites(self: Self) -> None:
        """Place the active scene's world sprites on screen from its camera, and cull them.

        Screen-space sprites are untouched (glitchygames.world.position_world_sprites). Uses
        self.screen as it is (callers refresh it with update_screen() first): without a display
        surface there is nothing to place sprites on, so nothing is done.
        """
        # The active scene's camera (_active_camera): None exactly when no scene is active
        scene = self.active_scene
        if scene is None or self.screen is None:
            return
        position_world_sprites(
            sprites=scene.all_sprites,
            camera=scene.camera,
            screen_size=self.screen.get_size(),
        )

    def stop(self: Self) -> None:
        """End the run after the frame in progress, without asking the scene (``terminate``).

        A game ends its run with ``quit``, which asks the active scene first
        (``Scene.agrees_to_quit``). This one no scene can refuse.
        """
        return self.terminate()

    @override
    def terminate(self: Self) -> None:
        """End the run: after the frame in progress, or at once when no frame is running.

        During a frame, wherever it is called, the frame is finished first: its scene stays
        active, gets the frame's remaining events, is drawn and recorded. Then the frame loop
        stops and ``end_frames`` tears the run down. Between frames, and as ``end_frames`` calls
        it, the run is torn down before this returns; a ``setup()`` or ``cleanup()`` that calls it
        has its switch finished first. A scene played in a demo or an instant replay ends
        only that playback (``_end_run_after_this_frame``).

        The teardown: a playback scope in progress ends first (the live game comes back, so its
        scene is the one torn down) and a requested one is dropped. The live voices are released
        last, persisting ones too: nothing updates them once the game has ended, and one left
        playing would play on into whatever the process runs next
        (bugs/2026-11-24-pygame-mixer-frees-a-queued-sound-twice.md).

        Inside an event handler it waits until the event is over (``switch_to_scene``), except
        in one the live game runs during a playback, set off by the played scene's event: that one
        marks the player's run as over at once. A stop once asked for is never lost to another
        scene: no switch or unpause asked for in the same event, by this handler or a later one,
        replaces it.
        """
        if self._delivering_event:
            if self.in_playback_scope and live_game_code_running():
                # The live game's own handler, run by the played scene's event: once the event is
                # over nothing tells whose stop it was. This tears nothing down, so it need not wait
                self.quit_requested = True
                return
            self._stop_asked_for_in_event = True
            return
        if self._frame_in_progress or self._switch_in_progress:
            self._end_run_after_this_frame()
            return
        self._requested_playback = None
        self._playback_requesting_scene = None
        self._exit_playback(reason='quit', switches_to_then=False)
        self._end_instant_replay_journal()
        self.switch_to_scene(None)
        self.release_live_voices()

    def _end_run_after_this_frame(self: Self) -> None:
        """Have the frame loop stop once the frame in progress is over, asking no scene.

        The rest of the frame needs its scene, so nothing is torn down here
        (bugs/2026-12-15-stop-during-a-frame-crashes-or-is-ignored.md). Asked by a playback
        scope's own scene it ends the playback, not the player's game, as that scene's ``quit``
        does (glitchygames/replay/playback.py, rule 4); a supervisor or handler of the live game
        that asks while a scope plays ends the run. Except for a ``switch_to_scene(None)`` by a
        live handler that the played scene's event handler set off: it is made once the event is
        over, as the played scene's (plans/future-work.md).
        """
        if not self._added_by_scope_code():
            self.quit_requested = True
            return
        session = self._playback_session
        # No session: the scope is already ending (its scene's cleanup asked)
        if session is not None and session.sources.end_reason is None:
            session.sources.end_reason = 'recording_quit'

    def quit(self: Self) -> None:
        """Quit the game."""
        return self.quit_game()

    def quit_game(self: Self) -> None:
        """Ask to end the run: post a QUIT, which ``on_quit_event`` takes in the next frame.

        Asked while SDL's repeat of a held key is being delivered (``deliver_event``), it posts
        nothing: the key's press asked already, and a repeat is no new press. So a scene or game
        that quits on a key's press (the pause and game-over screens' ESC, the games' Q) asks once
        per press however long the key is held, without asking ``is_key_repeat`` itself
        (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).

        The one gate, by design (the owner, 2026-12-19): a quit asked while a key's repeat is being
        delivered is dropped, whoever asks. A "hold a key to quit" feature must ask on the press,
        never on its repeats.
        """
        if self._delivering_key_repeat:
            self.log.info("Not posting QUIT: asked for by a held key's repeat, not a new press")
            return
        # put a quit event in the event queue.
        self.log.info('POSTING QUIT EVENT')
        post_event(pygame.event.Event(pygame.QUIT, {}))

    def on_quit_event(self: Self, event: events.HashableEvent) -> None:
        """End the run after this frame, unless the active scene says no.

        Every QUIT comes here: the window's close button, Cmd+Q on macOS (SDL sends both as
        QUIT), and the QUIT a scene posts when Q or Esc is released (``Scene.on_key_up_event``)
        or a game calls ``quit()``. The active scene is asked first
        (``Scene.agrees_to_quit``, yes by default), so an editor can keep unsaved work and ask
        instead. Signals never come here (the engine's own handlers), nor does a supervisor or
        harness that sets ``quit_requested`` itself, so nothing automated can be held up.

        Args:
            event (pygame.event.Event): The quit event.

        """
        # QUIT             none
        if self.active_scene is not None and not self.active_scene.agrees_to_quit(event):
            self.log.info('Quit declined by the active scene %s', self.active_scene)
            return
        self.quit_requested = True

    def on_fps_event(self: Self, event: events.FpsEvent) -> None:
        """Handle FPS events.

        Args:
            event (FpsEvent): The event to handle.

        """
        # FPSEVENT is pygame.USEREVENT + 1
        if self.active_scene:
            self.active_scene.on_fps_event(event)

    def on_game_event(self: Self, event: events.GameEvent) -> None:
        """Handle game events.

        Args:
            event (GameEvent): The event to handle.

        """
        # GAMEEVENT is pygame.USEREVENT + 2
        # Call the event callback if it's registered.
        game_engine = required(self.game_engine, what=GAME_ENGINE)
        try:
            event_subtype: int = getattr(event, 'subtype', 0)
            game_engine.registered_events[event_subtype](event)
        except KeyError:
            self.log.error(  # ruff: ignore[error-instead-of-exception]
                'Unregistered Event: %s '
                '(call self.register_game_event(<event subtype>, <event data>))',
                event,
            )

    def register_game_event(self: Self, event_type: int, callback: Callable[..., Any]) -> None:
        """Register a game event.

        Args:
            event_type (int): The event type to register.
            callback (Callable[..., Any]): The callback to call when the event is triggered.

        """
        game_engine = required(self.game_engine, what=GAME_ENGINE)
        game_engine.register_game_event(event_type=event_type, callback=callback)

    # If the game hasn't hooked a call, we should check if the scene manager has.
    #
    # This will allow scenes to get pygame events directly, but we can still
    # hook those events in this engine, or in the subclassed game object, too.
    #
    # This allows maximum flexibility of event processing, with low overhead
    # at the expense of a slight layer violation.
    @override
    def __getattr__(self: Self, attr: str) -> Callable[..., Any]:
        """Proxy calls to the active scene.

        Args:
            attr (str): The attribute to proxy.

        Returns:
            Callable[..., Any]: The callable object.

        Raises:
            AttributeError: If the attribute is not an on_*_event method.

        """
        # Attempt to proxy the call to the active scene.
        if not (attr.startswith('on_') and attr.endswith('_event')):
            message = f"'{type(self)}' object has no attribute '{attr}'"
            raise AttributeError(message)
        return self._active_scene_handler(attr=attr)

    def _active_scene_handler(self: Self, *, attr: str) -> Callable[..., Any]:
        """Return the active scene's handler, as the proxy hands it out (``__getattr__``).

        Args:
            attr (str): The handler's name.

        Returns:
            Callable[..., Any]: The handler: the game engine's with no scene that has it, and a
            takeover's wrapped to keep the input for the scene behind it.

        """
        try:
            # Pass it to the active scene for handling
            handler = getattr(self.active_scene, attr)
        except AttributeError:
            # Pass it to the game engine for suppression
            return getattr(self.game_engine, attr)
        receiving_scene = self.active_scene
        if receiving_scene is not None and receiving_scene.takes_over_input:
            # A scene taking over keeps what the scene behind it must learn (Scene.next_scene)
            return _keeping_input_for_scene_behind(scene=receiving_scene, handler=handler)
        return handler

    def on_mouse_button_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Note that the press reached the active scene, then hand it on as the proxy would.

        Noted before dispatch (``Scene.record_mouse_press``), so a scene that overrides the
        handler is covered too: its release then is not a lone one.

        There is always an active scene here: a press posted while none is active (during a
        ``transition_to(None, ...)``) is discarded before it gets to this handler
        (``TRANSITION_DISCARDED_EVENT_TYPES``). A press with none is a bug, so it raises
        (``MissingValueError``).

        Args:
            event: The press.

        """
        required(self.active_scene, what=ACTIVE_SCENE).record_mouse_press(button=event.button)
        self._active_scene_handler(attr='on_mouse_button_down_event')(event)

    def on_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Hand the release on as the proxy would, then end the press the scene noted.

        The mouse manager calls this after the button's own release handler, so the press is
        forgotten once both halves of the release are handed out (``Scene.forget_mouse_press``),
        also when a handler raises.

        Args:
            event: The release.

        """
        receiving_scene = self.active_scene
        try:
            self._active_scene_handler(attr='on_mouse_button_up_event')(event)
        finally:
            if receiving_scene is not None:
                receiving_scene.forget_mouse_press(button=event.button)

    def handle_event(self, event: events.HashableEvent) -> None:
        """Handle pygame events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # Check for focused sprites first
        if self.active_scene and self.active_scene.all_sprites:
            focused_sprites = [
                sprite
                for sprite in self.active_scene.all_sprites
                if hasattr(sprite, 'is_active') and sprite.is_active
            ]

            if focused_sprites and event.type == pygame.KEYDOWN:
                # Scene does not expose a handle_event() method; focused sprites
                # receive key events through the normal event dispatch pipeline.
                return

        # Only process other events if no focused sprites handled it
        if event.type == pygame.QUIT:
            self.log.info('POSTING QUIT EVENT')
            self.quit_requested = True

    def _should_post_fps_event(self, current_time: float, previous_fps_time: float) -> bool:
        """Check if FPS event should be posted.

        Args:
            current_time: Current time in seconds
            previous_fps_time: Previous FPS time in seconds

        Returns:
            True if FPS event should be posted

        """
        # Update FPS measurements at half the log interval for better accuracy
        # but still log at the specified interval
        update_interval_ms = float(self.engine_options['fps_log_interval_ms']) / 2.0
        return (current_time - previous_fps_time) * 1000 >= update_interval_ms

    def _post_fps_event(self) -> None:
        """Post FPS event."""
        # From the frame time alone, as _track_performance does: it comes through the doors
        # (_performance_frame_seconds), so a replay posts the recorded value (or, with
        # --replay-fps real, this machine's). A zero frame time posts 0.0, never a real-time
        # clock's FPS (stale, see _track_performance), which a replay cannot serve
        performance_frame_seconds = self._performance_frame_seconds()
        fps_value = 1.0 / performance_frame_seconds if performance_frame_seconds > 0 else 0.0

        post_event(pygame.event.Event(events.FPSEVENT, {'fps': fps_value}))

    def _update_scene(self, *, scene_dt: float) -> None:
        """Update the active scene.

        Args:
            scene_dt: The scene's dt this frame (_scene_frame_seconds).

        """
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        # Compiles from here on are the frame's, not the scene's setup (sound engine impl 6.5)
        self._awaiting_first_logic_frame = False
        audio_engine = _existing_audio_engine()
        if audio_engine is not None:
            audio_engine.begin_logic_frame()
        # Engine-owned, so a dt_tick override that skips super() still has game time
        active_scene.advance_game_time(seconds=scene_dt)
        active_scene.dt_tick(scene_dt)

    def deliver_event[EventType](
        self: Self, *, deliver: Callable[[EventType], bool], event: EventType
    ) -> bool:
        """Deliver one event to the active scene, then change scenes if it asked to.

        ``GameEngine.process_events`` delivers every event of the frame through here. A manager
        sends one event to several scene handlers (a release, then its chord), each looked up on
        the active scene, so these rules hold (docs/architecture/event_system.md):

        - Scenes change between events, never during one: a ``switch_to_scene``,
          ``Scene.unpause`` or ``stop`` call in a handler is kept until the event is over, and
          made here, all of it: none does a part at once.
        - A takeover that asked (``next_scene``) to hand back to the scene waiting behind it does
          so here, not at the frame's end, so the frame's later events reach that scene. Every
          other ``next_scene`` waits for the frame's end: a pause screen needs its picture. A
          scene that asked to leave in an event gets none of the frame's later releases
          (``_withholds_release_from_leaving_scene``).

        - A quit asked for while a key's repeat is delivered, by any of its handlers, posts no
          QUIT (``quit_game``): a held key asks once, for its press
          (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).

        When delivering raises, the error goes on unchanged, with no switch made and none left for
        the next event. An event delivered while another still is (a handler that has the engine
        process events) belongs to the outer one, whose end makes the switch.

        Args:
            deliver: Runs the event's handlers; returns whether the event was handled.
            event: The event.

        Returns:
            What ``deliver`` returned.

        """
        if self._delivering_event:
            return self._deliver_noting_key_repeat(deliver=deliver, event=event)
        self._delivering_event = True
        try:
            was_handled = self._deliver_noting_key_repeat(deliver=deliver, event=event)
            self._deliver_input_kept_for_unpausing_scene()
        finally:
            # Before any switch: one that raises must not leave the next event a switch to make
            self._delivering_event = False
            unpausing_scene, self._unpause_asked_for_in_event = (
                self._unpause_asked_for_in_event,
                None,
            )
            switch_asked_for, self._switch_asked_for_in_event = (
                self._switch_asked_for_in_event,
                None,
            )
            is_stopping, self._stop_asked_for_in_event = self._stop_asked_for_in_event, False
        self._make_changes_asked_for_in_event(
            unpausing_scene=unpausing_scene,
            switch_asked_for=switch_asked_for,
            is_stopping=is_stopping,
        )
        self._hand_back_to_paused_scene()
        return was_handled

    def _deliver_noting_key_repeat[EventType](
        self: Self, *, deliver: Callable[[EventType], bool], event: EventType
    ) -> bool:
        """Run an event's handlers, noting while they run whether it is a key's repeat.

        The one answer to "is this a repeat?" for the handlers: ``quit_game`` drops a quit asked
        meanwhile, and every ActionMap names no action for it (``is_key_repeat_being_delivered``,
        through ``is_key_repeat_in_the_current_context``). Outside a delivery the note is False.

        Args:
            deliver: Runs the event's handlers; returns whether the event was handled.
            event: The event.

        Returns:
            What ``deliver`` returned.

        """
        delivering_key_repeat_before = self._delivering_key_repeat
        self._delivering_key_repeat = (
            isinstance(event, pygame.event.Event)
            and event.type == pygame.KEYDOWN
            and self._held_presses.is_repeat_of_held_press(event=event)
        )
        try:
            return deliver(event)
        finally:
            self._delivering_key_repeat = delivering_key_repeat_before

    def _hand_back_to_paused_scene(self: Self) -> None:
        """Switch to the scene waiting behind the active takeover, if the takeover asked to.

        Not while a transition runs, which is not cut off. (One the takeover asked for is made at
        the frame's end: ``next_scene`` then says nothing.)
        """
        if (
            self._paused_scene is not None
            and self.active_scene is not None
            and self.active_scene.next_scene is self._paused_scene
            and self._active_transition is None
        ):
            self.switch_to_scene(self._paused_scene)

    def note_departure_asked(self: Self, *, scene: Scene, next_scene: Scene | None) -> None:
        """Note that the event being delivered made its scene ask to leave (``next_scene``).

        ``Scene.ask_for_change`` calls it. From then on the frame's releases are withheld from that
        scene (``_withholds_release_from_leaving_scene``). Only a departure counts: a scene that
        asks for a takeover keeps getting the frame's input, which the takeover then keeps for it.
        A takeover opening another takeover, or going back to the one under it, is a departure. A
        takeover handing back to the scene waiting behind it is made as its event ends
        (``_hand_back_to_paused_scene``), so it never has a release left to withhold. Games never
        call it.

        Args:
            scene: The scene that asked.
            next_scene: The scene it asked for.

        """
        if (
            self._delivering_event
            and scene is self.active_scene
            and next_scene is not None
            and (not is_takeover(scene=next_scene) or scene.takes_over_input is True)
        ):
            self._departure_asked_in_event = (scene, next_scene)

    def _withholds_release_from_leaving_scene(self: Self, *, event: pygame.event.Event) -> bool:
        """Report whether this release is withheld because its scene asked to leave in an event.

        The scene stays active until the frame's end, so Escape's release in the frame that
        Escape's press left the scene would reach its ``on_key_up_event``, which quits
        (bugs/2026-12-29-a-one-frame-escape-quits-after-a-next-scene-switch.md). Presses and
        motion still arrive: a pause pressed in the frame the game ends is shown first
        (the two-changes rule). ``HeldPresses`` has noted the release already, so the scene it
        goes to never gets it later as a lone release.

        Args:
            event: A raw pygame event.

        Returns:
            True for a release of a key or button, when the active scene asked to leave in an
            event of this frame (its asked-for departure is still the one noted).

        """
        asked = self._departure_asked_in_event
        return (
            asked is not None
            and event.type in TAKEOVER_RELEASE_EVENT_TYPES
            and asked[0] is self.active_scene
            and asked[0].change_asked_for is not None
            and asked[0].change_asked_for[0] is asked[1]
        )

    def _process_events(self) -> None:
        """Process game engine events."""
        if self.game_engine is not None:
            self.game_engine.process_events(should_discard=self._drops_outside_transition)

    def _drops_outside_transition(self: Self, event: pygame.event.Event) -> bool:
        """Report whether an ordinary frame keeps this event from the scene.

        Args:
            event: A raw pygame event.

        Returns:
            True for the release of a press no scene was given, and for a release withheld from
            a scene that asked to leave in this frame (``_withholds_release_from_leaving_scene``).

        """
        is_taking_over = self.active_scene is not None and self.active_scene.takes_over_input
        press_goes_to = PressGivenTo.TAKEOVER if is_taking_over else PressGivenTo.SCENE
        if (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.dict.get('button') in MOUSE_WHEEL_BUTTONS
            and self._wheel_press_is_nobodys()
        ):
            # The mouse manager withholds the press, which still comes to it
            # (withholds_wheel_notch), and its release is dropped here, wherever it lands
            press_goes_to = PressGivenTo.NOBODY
        release_of_dropped_press = self._held_presses.drops_release(
            event=event, press_goes_to=press_goes_to
        )
        return release_of_dropped_press or self._withholds_release_from_leaving_scene(event=event)

    def is_key_repeat(self: Self, *, event: events.KeyEvent) -> bool:
        """Report whether the key press being delivered is SDL's repeat of a key already down.

        A repeat is no new press: the key stays whoever's its first press made it
        (``HeldPresses``). ``on_key_down_event`` and ``Scene._handle_focused_sprite_events`` ask
        it. Games never call it.

        Args:
            event: The key press.

        Returns:
            True if it is a repeat (``HeldPresses.is_repeat_of_held_press``).

        """
        return self._held_presses.is_repeat_of_held_press(event=event)

    def is_key_repeat_being_delivered(self: Self, *, event: events.KeyEvent) -> bool:
        """Report whether this key press is SDL's repeat of a held key, and is being delivered now.

        The delivery-scoped answer (``deliver_event`` notes it for the whole of one event's
        delivery, ``_deliver_noting_key_repeat``): False between deliveries, so a repeat never
        leaks into a later frame. ``is_key_repeat_in_the_current_context`` (ActionMap) asks it.

        Args:
            event: The key press.

        Returns:
            True while a repeat of this key is being delivered.

        """
        return self._delivering_key_repeat and self.is_key_repeat(event=event)

    def is_release_of_takeover_press(self: Self, *, event: TakeoverInputEvent) -> bool:
        """Report whether the release being delivered is of a press only a takeover was given.

        ``Scene.keep_input_for_scene_behind`` asks it. Games never call it.

        Args:
            event: The release.

        Returns:
            True if it is (``HeldPresses``).

        """
        return self._held_presses.is_release_of_takeover_press(event=event)

    def _process_transition_events(self) -> None:
        """Drain the event queue during a transition frame.

        Presses (``TRANSITION_DISCARDED_EVENT_TYPES``) are discarded, so input pressed during a
        ride never acts when it ends, and so are their releases, also after it
        (``HeldPresses``). Of stick, trigger and hat motion the latest value of each
        axis and hat is held until then (``_takes_event_during_transition``). Everything else
        goes through the normal GameEngine dispatch: releases of what was held before (so held keys,
        including ActionMap state, are never left stuck), quit, window, focus and device events.
        ``_start_transition`` has already made the incoming scene the active scene, so the
        delivered events reach the scene that will be active after the transition; the outgoing
        scene has been cleaned up.
        """
        if self.game_engine is not None:
            self.game_engine.process_events(should_discard=self._takes_event_during_transition)

    def _takes_event_during_transition(self: Self, event: pygame.event.Event) -> bool:
        """Report whether a transition frame keeps this event from the scene: held, or dropped.

        Only the game knows what an axis value means (a stick rests at 0.0, a trigger on the
        joystick layer at -1.0, and the threshold is the binding's), so the engine does not judge
        it: it holds the latest value of each axis and hat by a playback scope's and a takeover's
        rule (``hold_latest_control``), which ``_finalize_transition`` delivers. A device's are
        delivered just before its removal, so nothing of a device comes after it.

        Args:
            event: A raw pygame event.

        Returns:
            True if the event is held or dropped, False if it is delivered now.

        """
        # Function-level import, for layering (see play_recording)
        from glitchygames.replay.playback import (
            PLAYBACK_LATEST_HELD_EVENT_TYPES,
            hold_latest_control,
            take_held_controls_of_device,
        )

        # Asked by type first: the rule also holds MIDI controls, which a ride delivers at once
        if event.type in PLAYBACK_LATEST_HELD_EVENT_TYPES:
            return hold_latest_control(event=event, held_events=self._motion_held_during_transition)
        if event.type in _DEVICE_REMOVED_EVENT_TYPES:
            self._deliver_held_motion(
                motions=take_held_controls_of_device(
                    instance_id=event.dict.get('instance_id'),
                    held_events=self._motion_held_during_transition,
                )
            )
        is_dropped_release = self._held_presses.drops_release(
            event=event, press_goes_to=PressGivenTo.NOBODY
        )
        return is_dropped_release or is_discarded_during_transition(event)

    def _render_scene(self) -> None:
        """Render the active scene."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        # Update screen reference if needed
        self.update_screen()
        active_scene.update()
        # After all of the frame's logic and movement, just before the repaint: each lit sprite
        # is lit at most once per frame (Scene.light_sprites)
        active_scene.light_sprites()
        if self.screen is not None:
            active_scene.render(self.screen)

    def _update_display(self) -> None:
        """Update the display based on update type."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        if self.update_type == 'update':
            # None asks for the whole screen (a scene drawing outside its sprites); a list sends
            # exactly those rects, an empty one nothing (no sprite changed: Scene.rects)
            if active_scene.rects is None:
                pygame.display.update()
            else:
                pygame.display.update(active_scene.rects)
        elif self.update_type == 'flip':  # pragma: no branch - --update-type: update or flip
            pygame.display.flip()

    def _log_quit_info(self) -> None:
        """Log quit information."""
        self.log.info(
            'Game Quitting: Active Scene: %s, Quit Requested: %s',
            self.active_scene,
            self.quit_requested,
        )

    def _reset_scene_timers(self) -> None:
        """Reset the scene timer.

        The manager's ``dt`` is left alone: _set_frame_time is its only per-frame writer, and
        _configure_active_scene seeds the new scene's own ``dt``.
        """
        self.timer = 0

    def _log_scene_switch(self, next_scene: Scene | None) -> None:
        """Log scene switch information."""
        self.log.info('Switching to scene "%s" from scene "%s"', next_scene, self.active_scene)

    @staticmethod
    def _keep_screenshot(*, scene: Scene) -> None:
        """Keep the picture of a scene being left or paused (a pause screen shows it).

        Args:
            scene: The scene.

        """
        scene._screenshot = scene.screenshot  # pyright: ignore[reportPrivateUsage]

    @staticmethod
    def _clean_up(*, scene: Scene) -> None:
        """Run a scene's cleanup() and record on the scene that it ended, even if it raised.

        Args:
            scene: The scene being left.

        """
        # Not at module level: glitchygames.ui imports the scenes
        from glitchygames.ui.input_settings import input_focus_holds_begun

        try:
            scene.cleanup()
        finally:
            scene.input_focus_holds_at_cleanup = input_focus_holds_begun()
            # What it asked for is made, replaced, or was asked for as it was left: it goes with
            # the scene, or the scene shown again would leave at once
            scene.forget_changes_asked_for()
            # Left for good: no sprite stays held by it, and a release after this is not its
            scene.forget_mouse_presses()
            scene.forget_key_captures()

    def _cleanup_current_scene(self) -> None:
        """Cleanup the current active scene."""
        if self.active_scene:
            self._keep_screenshot(scene=self.active_scene)
            self.log.info('Cleaning up active scene %s.', self.active_scene)
            self._clean_up(scene=self.active_scene)

    def _leave_current_scene(self: Self, *, next_scene: Scene | None) -> None:
        """Leave the active scene for another: pause it behind a pause screen, else clean it up.

        A scene already paused waits on while the next scene is it (unpausing) or another pause
        screen; left for any other, it is cleaned up, once, whatever the pause screen's own
        cleanup does.

        Args:
            next_scene: The scene about to become active (None ends the run).

        """
        pausing = next_scene is not None and next_scene.PAUSES_PREVIOUS_SCENE
        if pausing and next_scene is not None and self.active_scene is not None:
            # However the takeover began (next_scene, a switch, a transition): the one
            # registration path, which does nothing when next_scene already registered it
            self.active_scene.wait_behind_takeover(takeover=next_scene)
        if pausing and self._paused_scene is None and self.active_scene is not None:
            self.log.info('Pausing scene %s.', self.active_scene)
            self._keep_screenshot(scene=self.active_scene)
            self._paused_scene = self.active_scene
            self._paused_scene.waits_behind_shown_takeover = True
            # Made: the scene must not pause again as it is handed back
            self._paused_scene.takeover_asked_for = None
            # It is cleaned up when it is left for good, whatever cleaned it up before (it was
            # still active after a switch to a scene whose setup() raised)
            self._paused_scene.input_focus_holds_at_cleanup = None
            return
        try:
            self._cleanup_current_scene()
        finally:
            if not pausing and next_scene is not self._paused_scene:
                self._cleanup_paused_scene()

    def _cleanup_paused_scene(self: Self) -> None:
        """Clean up the scene behind the pause screen (nothing if none waits there)."""
        paused_scene, self._paused_scene = self._paused_scene, None
        if paused_scene is not None:
            self.log.info('Cleaning up paused scene %s.', paused_scene)
            paused_scene.waits_behind_shown_takeover = False
            self._clean_up(scene=paused_scene)

    def _unpause_scene(self: Self, *, scene: Scene | None) -> tuple[Scene | None] | None:
        """Take the scene from behind the pause screen: no setup(), it never was cleaned up.

        Args:
            scene: The paused scene.

        Returns:
            The switch a kept release asked for, in a tuple, for the caller to make once the
            scene is active (``_receive_kept_input_for``), or None.

        """
        unpaused = required(scene, what='the paused scene')
        self._paused_scene = None
        unpaused.waits_behind_shown_takeover = False
        # A press recorded before the pause (the key that paused it, released in the pause
        # scene) must not let a later release quit
        unpaused.forget_key_presses()
        # What changed while it waited: a dialog that switches back itself, not through the
        # scene's unpause(), hands it back here. Only what the takeover being left kept: after
        # unpause() delivered it, a takeover a delivered event asked for keeps its own
        asked_by_kept_input = self._receive_kept_input_for(
            scene=unpaused, takeover=self.previous_scene
        )
        self._activate_scene_snap_mode(unpaused)
        return asked_by_kept_input

    def _setup_new_scene(self, next_scene: Scene | None) -> None:
        """Set up the new scene.

        Every switch and transition passes through here but unpausing (``_unpause_scene``), so
        the incoming scene also forgets the key presses it recorded while it was last active.
        """
        if next_scene:
            self.log.info('Setting up new scene %s.', next_scene)
            if self.active_scene is None and self._transition_no_scene_holds is not None:
                first_scene_goes_to, transition = self._transition_no_scene_holds
                next_scene.ask_for_change(next_scene=first_scene_goes_to, transition=transition)
                self._transition_no_scene_holds = None
            next_scene.input_focus_holds_at_cleanup = None
            # A press recorded before the scene was left must not let a later release quit
            next_scene.forget_key_presses()
            # Each time it is shown, and here, so no scene's own setup() can leave it out
            next_scene.keep_game_class_shown_before(previous_scene=self.previous_scene)
            # Complete the scene's start before its first setup() (a later setup, of a scene
            # returned to, keeps the first); glitchygames/scene_start.py
            start_capture = next_scene.scene_start_capture
            if start_capture is not None:
                start_capture.complete(scene=next_scene)
            # Before setup(), so posts and the save stores setup() opens are seen
            self._prepare_instant_replay_journal(scene=next_scene)
            # The scene's snap mode is active from setup() on, so positions snapped while it
            # sets itself up (camera.snap_to, collision) use it, not the previous scene's mode
            self._activate_scene_snap_mode(next_scene)
            # Compiles until its first logic frame are its setup's (sound engine impl 6.5)
            self._awaiting_first_logic_frame = True
            audio_engine = _existing_audio_engine()
            if audio_engine is not None:
                audio_engine.begin_scene_setup()
            self._scene_in_setup = next_scene
            try:
                next_scene.setup()
            finally:
                self._scene_in_setup = None

    def _activate_scene_snap_mode(self, scene: Scene) -> None:
        """Make the scene's PIXEL_SNAP_MODE the default for sprites without their own mode.

        Every scene sets one (Scene's default is NEAREST_HALF_UP), so the previous scene's
        mode never leaks into it.

        Args:
            scene: The scene being activated.

        """
        set_active_default_snap_mode(mode=scene.PIXEL_SNAP_MODE)

    def _log_blocked_events(self, next_scene: Scene | None) -> None:
        """Log the event types blocked when switching to the scene, on one line.

        One line, not one per type: a replay blocks dozens (glitchygames/replay/input_blocking.py).
        """
        if next_scene:
            blocked_event_names = [
                events.event_type_name(event_type)
                for event_type in (*events.ALL_EVENTS, *events.SDL_ONLY_EVENT_TYPE_NAMES)
                if pygame.event.get_blocked(event_type)
            ]
            self.log.info(
                'Scene %s blocked events: %s',
                next_scene.name,
                ', '.join(blocked_event_names) if blocked_event_names else 'None',
            )

    def _configure_active_scene(self, *, loads_resources: bool = True) -> None:
        """Configure the active scene after switching.

        Args:
            loads_resources: False for a scene just unpaused, which has its resources.

        """
        if self.active_scene:
            # A new scene has not ticked yet; its first frame receives the real frame time
            self.active_scene.dt = 0.0
            self.active_scene.timer = self.timer  # type: ignore[attr-defined] # ty: ignore[invalid-assignment]
            # Don't call setup() here - it's already called in _setup_new_scene()

            self._set_display_caption()
            if loads_resources:
                self.active_scene.load_resources()
            self._configure_scene_fps()
            self._log_scene_rendering_info()
            self._setup_event_proxies()
            self._force_scene_redraw()
            self._redraw_scene_background()
            self._apply_scene_fps()

    def _set_display_caption(self) -> None:
        """Set the display caption for the active scene."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        caption = ''

        if active_scene.NAME:
            caption = f'{active_scene.NAME}'

        if active_scene.VERSION:
            # No NAME: the version alone, without a leading space
            caption = f'{caption} v{active_scene.VERSION}'.strip()

        # The window's caption is its owner's: an inner context never sets it (row S2 of
        # plans/2026-10-25-engine-context.md; glitchygames/render_target.py)
        if is_inner_context():
            return
        pygame.display.set_caption(caption, caption)

    def _configure_scene_fps(self) -> None:
        """Configure FPS for the scene."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        # Command line FPS takes precedence over scene FPS
        # Set the scene's target_fps to match the scene manager's target_fps
        # (which comes from the engine's options)
        active_scene.target_fps = self.target_fps

    def _log_scene_rendering_info(self) -> None:
        """Log scene rendering information."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        fps_display = 'unlimited' if active_scene.target_fps == 0 else f'{active_scene.target_fps}'
        self.log.info(
            'Rendering Scene "%s(%s)" at %s FPS',
            active_scene.NAME,
            type(active_scene),
            fps_display,
        )

    def _setup_event_proxies(self) -> None:
        """Set up event proxies for the scene."""
        # This controls how events are marshalled
        self.proxies = [self, self.active_scene]

    def _force_scene_redraw(self) -> None:
        """Force a scene redraw."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        active_scene.dirty = 1

    def _redraw_scene_background(self) -> None:
        """Redraw the scene background."""
        active_scene = required(self.active_scene, what=ACTIVE_SCENE)
        # Update screen reference if needed
        self.update_screen()
        # Redraw the new scene's background to clear out any artifacts
        if self.screen is not None:
            self.screen.blit(active_scene.background, (0, 0))
            # The whole surface changed: the next present flips it all, not only the new scene's
            # dirty rects, or the window keeps the old scene around its sprites (hidden by SCALED
            # windows, which present everything;
            # bugs/2026-11-21-a-resumed-scene-presents-only-its-dirty-rects.md)
            self._display_is_stale = True

    def _apply_scene_fps(self) -> None:
        """Apply scene-specific FPS configuration."""
        # Don't override the scene manager's target_fps with the scene's target_fps
        # The scene manager's target_fps comes from the engine's options and should be maintained
        # The scene's target_fps is already set by _configure_scene_fps()


def pin_dirty_rect_drawing(group: object) -> None:
    """Keep a LayeredDirty group drawing in dirty-rect mode, however long a draw takes.

    pygame's ``LayeredDirty.draw`` times itself (``pygame.time.get_ticks``) and draws the next
    frame in full-screen mode when a draw took longer than its threshold (1000/80 ms by
    default), dirty-rect mode otherwise, so which pixels a frame shows depended on the
    machine's speed: forcing full-screen mode changed the frames 184 tests present (BUGS.md
    #190), and the engine's own draws assume dirty-rect mode (``Scene.render`` returns only
    the dirty rects). An unreachable threshold keeps every draw after the first (always
    full-screen: nothing drawn yet) in dirty-rect mode, which is what a fast machine got.

    The engine's group (``RemovalNotingGroup``, a ``DirtyAreaGroup``) already has both. A plain
    ``LayeredDirty`` a game hands in becomes a ``DirtyAreaGroup`` (its class is changed in place:
    the scene holds that very object; ``DirtyAreaGroup`` has no per-instance state, so the swap is
    safe, which ``RemovalNotingGroup``'s walk logs would not allow). It then covers a frame of
    more than ``DIRTY_SPRITE_LIMIT`` dirty sprites with one rect instead of pygame's merge
    (glitchygames/dirty_area_group.py), and its walks ask membership per sprite (no removal log).
    A subclass a game defines, or anything else (a test's stand-in group), keeps its own class.

    Args:
        group: The group (pinned only if it is a ``LayeredDirty``).

    """
    if isinstance(group, pygame.sprite.LayeredDirty):
        layered_group = cast('pygame.sprite.LayeredDirty[Any]', group)
        layered_group.set_timing_threshold(math.inf)
        if type(layered_group) is pygame.sprite.LayeredDirty:
            layered_group.__class__ = DirtyAreaGroup


_NESTED_SPRITES_NAME = 'update_nested_sprites'


class _SpriteToUpdate(Protocol):
    """What ``Scene.update``'s update pass uses of a sprite of its group."""

    dirty: int
    is_playing: bool

    def update(self, *arguments: float) -> None:
        """Update the sprite (an AnimatedSprite is given the frame's dt)."""


class Scene(SceneInterface, SpriteInterface, events.AllEventStubs):
    """Scene object base class.

    Subclass this to properly receive on_*_event() messages automatically.
    """

    log = LOG
    FPS = 0
    NAME = 'Unnamed Scene'
    VERSION = '0.0'
    # A game's preferred default target FPS (0.0 = uncapped); None uses the engine default.
    # An explicit --target-fps on the command line always wins.
    TARGET_FPS: ClassVar[float | None] = None
    # A game's preferred default window size, (width, height) in pixels, or FitScreen(aspect=...),
    # the largest size of that aspect that fits the screen, resolved as the engine starts
    # (glitchygames/screen_fit.py); None keeps the engine's 800x480. An explicit --resolution on
    # the command line always wins.
    DEFAULT_RESOLUTION: ClassVar[tuple[int, int] | FitScreen | None] = None
    # How many inner games (Arcade tiles, glitchygames/inner_game.py) this game runs at once as a
    # host. Its engine declares their mixer channels with its own partition at construction, in
    # one growth before anything plays (glitchygames.audio.reserve_inner_game_channels, Arcade
    # sub-plan 4, decision 4); never declare them in setup(), after the CRT power-on's sound
    # started. 0: no inner games.
    INNER_GAMES: ClassVar[int] = 0
    # The longest frame time (seconds) this scene's dt_tick and camera aim receive; after a
    # hitch (a window drag, focus loss) they advance at most this much, so physics cannot
    # tunnel. None passes the real frame time. Pacing, FPS statistics and the frame services
    # (shake, rumble, the debug overlay) always see the real frame time.
    MAX_FRAME_SECONDS: ClassVar[float | None] = None
    # How sprites without their own pixel_snap_mode (and the camera and parallax layers) are
    # snapped to whole pixels while this scene runs.
    PIXEL_SNAP_MODE: ClassVar[PixelSnapMode] = PixelSnapMode.NEAREST_HALF_UP
    # False for a scene that cannot be rebuilt on its own from replay_arguments() (PauseScene
    # presents another scene): its start is never captured (glitchygames/scene_start.py)
    CAPTURES_SCENE_START: ClassVar[bool] = True
    # True for a pause screen: the scene it is switched to from is paused, still set up, rather
    # than left (SceneManager._leave_current_scene)
    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = False
    # Whether a notch of the mouse wheel is also a click here. pygame sends each notch twice: as a
    # MOUSEWHEEL (on_mouse_wheel_event), and as a press and release of button 4 (up) or 5 (down).
    # True, the default, hands those on as any button's (and as on_mouse_scroll_up_event and
    # on_mouse_scroll_down_event). False drops them before any handler, so a notch ends no drag and
    # takes no keyboard focus: the scene hears of the wheel from on_mouse_wheel_event alone. The
    # engine's dialogs (glitchygames/ui/dialogs.py) say False, so a game that opens one gets no
    # notch as a click there, and its own subclass of one gets none either, unless it says True
    WHEEL_NOTCHES_ARE_CLICKS: ClassVar[bool] = True
    # Seconds an instant replay of this scene shows, or None for no instant replay. Set, the
    # scene manager keeps the scene's frames in memory from its start (glitchygames/
    # instant_replay.py) and its start is captured in plain live play too
    INSTANT_REPLAY_SECONDS: ClassVar[float | None] = None
    # The most scene time an instant replay re-simulates from the scene's start before the
    # seconds it shows (plans/2026-10-19-gameplay-replay.md, section 5.4)
    MAX_INSTANT_REPLAY_FAST_FORWARD_SECONDS: ClassVar[float] = 60.0
    # True on a game's scene class (the one given to GameEngine) to receive the window system's
    # raw messages (SYSWMEVENT) in on_sys_wm_event; blocked by default, as SDL leaves them.
    # See allow_every_event_type in glitchygames/events/base.py
    NATIVE_WINDOW_MESSAGES: ClassVar[bool] = False
    # Where audio.sound('coin') looks short names up: a directory relative to the scene's
    # package directory (an absolute path is used as is), or None for no short names
    # (glitchygames/audio/engine.py; sound engine feature spec 3.2)
    SOUND_DIRECTORY: ClassVar[str | None] = 'sounds'
    # The scene changes asked for, each as its scene and its transition (None: a plain switch):
    # a takeover (a pause screen, a dialog), and the change made once any takeover has handed back.
    # Never to the scene itself, a reference cycle that only the cycle collector frees. Defaults of
    # the class, as are the three below: a scene whose __init__ never ran can still ask and be left
    takeover_asked_for: tuple[Scene | None, Transition | None] | None = None
    change_after_takeover: tuple[Scene | None, Transition | None] | None = None
    # Whether this scene is paused: the takeover it waits behind was shown, not only asked for
    # (_waits_for_hand_back). The engine's own: SceneManager sets it, and games never do
    waits_behind_shown_takeover: bool = False
    # The scene waiting behind this one, and whether this one waits (_start_with_no_takeover)
    _scene_behind: Scene | None = None
    _waits_for_hand_back: bool = False
    # Every sound the game plays, on the class it hands GameEngine: compiled when the game
    # starts, in the CRT power-on's idle time, so none compiles mid-frame (and under
    # --sound-cache disk a later launch reads them back). Complete sounds only: effects, a sound
    # file's 'path#name' entries, mixes (a score on catalog instruments: audio/mix.py), live
    # instruments (which compile nothing) and unpitched ones. A short name resolves through a
    # scene, and none is active yet; a pitched instrument that is not live needs a pitch, which
    # only a sound file's entry or a mix's part gives here (refused otherwise).
    # Empty: a game that declares none makes no audio engine for them
    # (glitchygames/audio/startup.py; plans/2026-11-14-sound-migration.md decision 6)
    SOUNDS: ClassVar[Sequence[SoundSource]] = ()
    # Every catalog font the game draws with, by id (the game's own fonts/catalog.toml, then the
    # engine's), on the class it hands GameEngine: the wrapper's loader fetches the ones not yet
    # cached before the game starts, so none downloads mid-frame. A --font-name that is a catalog
    # id is added by the engine (the default, Vera, is one); a system font name is not. An id in
    # neither catalog is refused at start. Whether a download session is made is decided by
    # what is missing, never by this list being empty: Vera is bundled, so a game declaring none
    # needs none (glitchygames/fonts/resolver.py declared_font_ids and missing_fonts)
    FONTS: ClassVar[Sequence[str]] = ()
    # The catalog font the engine's own screens draw this game's text in (the pause screen's
    # message, the game-over screen's lines: font_manager.screen_font), on the class it hands
    # GameEngine; declared like FONTS (made ready, pinned, credited). None, the default, keeps
    # the engine's current font (Vera Bold, or --font-name), so a game naming none draws as before
    SCREEN_FONT: ClassVar[str | None] = None
    # The scene manager's record of its cleanup() of this scene: how many times a widget had taken
    # the input focus when that cleanup() ended (glitchygames/ui/input_settings.py), so one that
    # took it later took it too late. None: not cleaned up since the manager last set it up or
    # paused it. The active scene is cleaned up again when it is left: one that stayed active after
    # its cleanup(), as the next scene's setup() raised, is not gone. Only the scene manager writes
    # it (public for that reason); glitchygames/testing/input_focus.py reads it
    input_focus_holds_at_cleanup: int | None = None
    # The top-level package whose fonts/catalog.toml is this game's catalog, on the class it
    # hands GameEngine. None, the default, is that class's own top-level package (a game in one
    # package needs nothing). A game spread over packages (a launcher, editions, shared core)
    # names the one holding its catalog on each class an entry hands the engine, so every entry
    # and replay reads the same catalog. A package that cannot be imported, has no catalog, or is
    # the engine's is refused at start (glitchygames/fonts/resolver.py game_font_package)
    FONT_CATALOG_PACKAGE: ClassVar[str | None] = None

    def __init__(
        self: Self,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the scene.

        Args:
            options (dict[str, Any] | None): The options passed to the game.
            groups (pygame.sprite.LayeredDirty[Any] | None): The sprite groups.

        """
        # First, before anything (a subclass's body after super().__init__() included) draws
        # random numbers: the streams and frame clock this scene began with, when its start is
        # captured (None otherwise; glitchygames/scene_start.py)
        self.scene_start_capture: SceneStartCapture | None = begin_scene_start_capture(
            scene_class=type(self)
        )

        if options is None:
            options = {'debug_events': False, 'no_unhandled_events': False}

        if groups is None:
            groups = RemovalNotingGroup()

        if self.NAME == 'Unnamed Scene':
            self.NAME = type(self).__name__  # pyright: ignore[reportConstantRedefinition]

        super().__init__()

        # Since SceneManager is a singleton, this will ensure that
        # any non-active scene which gets initialized will simply
        # get a copy of the scene manager, rather than overwriting
        # the active scene.
        #
        # This helps us keep the upper layers clean by not requiring
        # new scenes to care about the SceneManager when being
        # instantiated.
        self.target_fps: float = 0.0
        self.fps: float = 0.0
        self.dt: float = 0.0
        self.dt_timer: float = 0.0
        self.tweens: TweenManager = TweenManager()
        self.collisions: CollisionManager = CollisionManager()
        self.dirty = 1
        self.options = options
        self.scene_manager = SceneManager()
        # The class name as a string, like an unnamed Sprite's (BUGS.md #178 item 18)
        self.name: str = type(self).__name__
        self._background_color: tuple[int, ...] | None = None
        self._background_pattern: BackgroundPattern | None = None
        self._last_fps_log_time: float = 0.0
        self._screenshot: pygame.Surface | None = None
        # Keys whose key-down reached this scene and are not yet released (record_key_press)
        self._keys_pressed_in_scene: set[int] = set()
        # Key capture: the focused sprite each key's press was handed to, by the key; its repeats
        # and its release go to it (_handle_focused_sprite_events,
        # hand_key_release_to_pressed_sprite). Weak: a sprite killed while the key is held is not
        # kept alive by it
        self._sprite_given_key_press: weakref.WeakValueDictionary[int, Any] = (
            weakref.WeakValueDictionary()
        )
        # The mouse press whose focus change is done (_settle_focus_once)
        self._press_with_settled_focus: events.MouseButtonEvent | None = None
        # Pointer capture: the sprites under each mouse button's press, by the button and the
        # release handler paired with the press handler they got; the release goes to them, as
        # hand_press_to_sprites and hand_release_to_pressed_sprites say
        self._sprites_given_press: dict[tuple[int, str], list[Any]] = {}
        # Where each release went, with the release, by its button and handler: the drop that
        # ends a drag comes after it and goes there too (sprites_given_the_release)
        self._sprites_given_release: dict[
            tuple[int, str], tuple[events.MouseButtonEvent, list[Any]]
        ] = {}
        # Mouse buttons whose press reached this scene and are not yet released
        # (record_mouse_press), as _keys_pressed_in_scene notes keys
        self._mouse_buttons_pressed_in_scene: set[int] = set()
        # The release being handed out and the sprites its first half went to: the other half of
        # the same release, with no press noted, goes to them too (#407,
        # bugs/2026-12-16-a-plain-scene-raises-on-a-release-its-widget-took.md)
        self._release_handed_out: tuple[events.MouseButtonEvent, list[Any]] | None = None
        self._world_shake_warning_logged: bool = False
        # Logic seconds since this scene started (game_time); the scene manager adds each
        # frame's scene dt before dt_tick
        self._game_time_seconds: float = 0.0
        self._start_with_no_takeover()
        # What this frame's present sends to the window (SceneManager._update_display): None sends
        # the whole screen (a scene drawing outside its sprites sets it every frame: Brave
        # Adventurer's parallax and pits, Drawing Fire's world); a list sends those rects, and an
        # empty list means nothing changed. Every window the engine opens is SCALED and the
        # browser's canvas presents the whole surface on any update, so this decides only which call
        # is made, never the window's cost
        # (bugs/2026-11-21-a-resumed-scene-presents-only-its-dirty-rects.md). It never excuses the
        # drawing: a sprite changed without a dirty mark is stale on the surface
        # either way (glitchygames.testing.full_repaint)
        self.rects = None
        # Assigned from display_surface() itself, then checked: the type checkers infer the
        # attribute's type from this assignment, and it stays Surface | None as before the assert
        # sweep. Bitmappy's EditorContext and the scripts' Scene subclasses match that type;
        # assigning the checked Surface narrowed it and broke both.
        self.screen = display_surface()
        screen = required(self.screen, what=SCENE_SCREEN)
        self.screen_width = screen.get_width()
        self.screen_height = screen.get_height()
        # Identity camera for scenes that do not scroll (apply(x, y) returns (x, y)); scrolling
        # games replace it with their own. Never None, so callers need no guards.
        self.camera: Camera2D = Camera2D(
            screen_width=self.screen_width, screen_height=self.screen_height
        )

        # http://n0nick.github.io/blog/2012/06/03/quick-dirty-using-pygames-dirtysprite-layered/
        self.all_sprites = groups
        # What each sprite class needs from update(), decided on first sight (Scene.update)
        self._sprite_handler_plans = SpriteHandlerPlans(
            empty_defaults={_NESTED_SPRITES_NAME: SpriteInterface.update_nested_sprites}
        )
        # The plans' live table of which classes are AnimatedSprites, kept here so the update pass
        # does not ask the plans for it every frame (the table fills as classes are met)
        self._animated_class_answers = self._sprite_handler_plans.kind_answers(AnimatedSprite)

        # No lights: nothing is lit until the game gives the scene a light set
        # (glitchygames/lighting/scene.py); light_sprites(), the engine's lighting step after
        # update(), lights them
        self.lighting: SceneLighting = SceneLighting()

        # Initial screen state.

        screen = required(display_surface(), what=SCENE_SCREEN)
        self.screen = screen
        # In the display's format (BUGS.md #143: convert() returns the converted surface)
        self.background = pygame.Surface(screen.get_size()).convert()
        # A scene that sets no background shows the default pattern (glitchygames/backgrounds.py)
        # instead of black, which cannot be told from "nothing rendered"
        self.background_pattern = active_default_background_pattern()

        # This allows us to be treated like a sprite
        self.image = self.screen
        self.rect = self.screen.get_rect()

        self.dirty = 1

    @property
    def debug_subject(self: Self) -> Scene:
        """The scene the debug overlay inspects: normally this scene itself.

        A scene that only presents another scene (PauseScene shows a frozen screenshot of the
        paused game) returns that scene, so its hitboxes and physics stay visible and line up
        with the frozen picture.
        """
        return self

    def describe_for_ai(self: Self) -> dict[str, Any]:
        """Say what a game knows that its sprites don't show, for the AI console to read.

        Read only when asked, and it must change nothing.

        Returns:
            JSON-ready facts: the score, say. A scene without any says nothing.

        """
        return {}

    @property
    def scene_start(self: Self) -> SceneStart | None:
        """How this scene began, once set up (glitchygames/scene_start.py).

        None when its start was not captured (live play without recording, playback or
        instant replay) or before its first setup.
        """
        if self.scene_start_capture is None:
            return None
        return self.scene_start_capture.start

    def replay_arguments(self: Self) -> dict[str, Any]:
        """Return the constructor arguments that rebuild this scene as it began (besides options).

        A scene rebuilt for playback is ``type(scene)(**replay_arguments(), options=...)``
        (glitchygames/scene_start.py), so a scene built with arguments carried from the
        previous scene (a floor's score and lives) returns them as they were when it was built.
        They must read back from JSON exactly as returned. Asked once, before the scene's first
        setup, and only while its start is captured.

        Returns:
            The arguments by name; none by default.

        """
        return {}

    @property
    def input_devices(self: Self) -> InputDevices:
        """Every joystick and game controller the game sees, by instance id.

        Each ``InputDevice`` reads the frame's input snapshot on its joystick layer and, for a
        mapped pad, its controller layer; its events reach ``on_*_event`` from one layer only
        (glitchygames/input/input_devices.py). Empty without an engine.
        """
        return self.scene_manager.input_devices

    def on_input_device_added(self: Self, *, device: InputDevice) -> None:
        """Called while this scene is active when a device is connected; nothing by default.

        Args:
            device: The device (``input_devices`` holds it already).

        """

    def on_input_device_removed(self: Self, *, device: InputDevice) -> None:
        """Called while this scene is active when a device is disconnected; nothing by default.

        Args:
            device: The device (``input_devices`` no longer holds it).

        """

    @property
    def game_time(self: Self) -> float:
        """Logic seconds since this scene started: the sum of the dt its dt_tick received.

        Capped by MAX_FRAME_SECONDS where set, and it does not advance while the scene is not
        running (paused, or switched away), so cooldowns and timers measured with it pause with
        the game and replay exactly. Use it for gameplay timing instead of the wall clock.
        """
        return self._game_time_seconds

    def advance_game_time(self: Self, *, seconds: float) -> None:
        """Add one frame's scene dt to game_time.

        The engine calls this once per scene frame (SceneManager._update_scene, before
        dt_tick); games read game_time and never call it. It is public only because the scene
        manager, another class, calls it.

        Args:
            seconds: The scene's (possibly capped) dt this frame.

        """
        self._game_time_seconds += seconds

    @property
    def screenshot(self: Self) -> pygame.Surface:
        """A screenshot of the scene.

        Returns:
            pygame.Surface: The scene screenshot.

        """
        screen = required(self.screen, what=SCENE_SCREEN)
        # In the display's format (BUGS.md #143: convert() returns the converted surface)
        screenshot = pygame.Surface((self.screen_width, self.screen_height)).convert()
        # Opaque black, then the channel-wise maximum with the screen: its red, green and blue
        # are copied unblended and every pixel stays opaque, as the presented frame shows them
        # (glitchygames/opacity.py). A plain blit would blend away colours under alpha 0, and on
        # a display with per-pixel alpha (cocoa) leave alpha 0 behind: a black screenshot
        # (BUGS.md #142)
        screenshot.fill(BLACK)
        screenshot.blit(screen, (0, 0), special_flags=pygame.BLEND_RGBA_MAX)
        return screenshot

    @property
    def background_color(self: Self) -> tuple[int, ...] | None:
        """The background color.

        Returns:
            tuple[int, ...] | None: The background color, or None while the background is a
            pattern (background_pattern).

        """
        return self._background_color

    @background_color.setter
    def background_color(self: Self, new_color: tuple[int, ...]) -> None:
        """Set the background color.

        The background is the frame's bottom layer, so it is opaque: an RGB colour is
        normalized to RGBA with alpha 255. A translucent colour is refused: nothing is under the
        background to show through it, so the dummy and x11 drivers would show it opaque while
        cocoa, whose display has per-pixel alpha, shows alpha 0 as black (BUGS.md #142).

        Args:
            new_color (tuple[int, ...]): The new background color (RGB, or RGBA with alpha 255).

        Raises:
            ValueError: The colour is translucent, or has neither three nor four components.

        """
        if len(new_color) == RGB_COMPONENT_COUNT:
            new_color = (*new_color, OPAQUE)
        if len(new_color) != RGBA_COMPONENT_COUNT:
            message = f'A scene background colour is RGB or RGBA, not {new_color!r}'
            raise ValueError(message)
        if new_color[-1] != OPAQUE:
            message = (
                f'A scene background colour must be opaque: {new_color!r} has alpha '
                f'{new_color[-1]}, and nothing is under the background to show through it'
            )
            raise ValueError(message)
        self._background_color = new_color
        self._background_pattern = None
        screen = required(self.screen, what=SCENE_SCREEN)
        self.background.fill(new_color)
        self.all_sprites.clear(screen, self.background)
        # The next draw repaints the whole screen from the new background, not only the areas
        # sprites dirty (BUGS.md #166)
        self.all_sprites.repaint_rect(screen.get_rect())

    @property
    def background_pattern(self: Self) -> BackgroundPattern | None:
        """The built-in pattern the background shows (glitchygames/backgrounds.py).

        A scene that sets no background gets the active default pattern (the TV test
        pattern unless --default-background chose another).

        Returns:
            BackgroundPattern | None: The pattern, or None while the background is a colour
            (background_color).

        """
        return self._background_pattern

    @background_pattern.setter
    def background_pattern(self: Self, new_pattern: BackgroundPattern) -> None:
        """Show a built-in pattern as the background (it replaces any background colour).

        Args:
            new_pattern: The pattern.

        """
        self._background_pattern = new_pattern
        self._background_color = None
        screen = required(self.screen, what=SCENE_SCREEN)
        self.background.blit(
            background_pattern_surface(pattern=new_pattern, size=self.background.get_size()),
            (0, 0),
        )
        self.all_sprites.clear(screen, self.background)
        # The next draw repaints the whole screen from the new background (BUGS.md #166)
        self.all_sprites.repaint_rect(screen.get_rect())

    def transition_to(self: Self, next_scene: Scene | None, transition: Transition) -> None:
        """Switch to another scene with a visual transition effect.

        Args:
            next_scene: The scene to transition to.
            transition: A Transition object (FadeTransition, SlideTransition, etc.).

        """
        if self._waits_for_hand_back:
            # Called on the scene behind a takeover, which sends the player on from where they
            # are: the request is the takeover's
            self.scene_manager.request_transition(next_scene, transition)
        else:
            self.ask_for_change(
                next_scene=required_scene(next_scene=next_scene), transition=transition
            )

    def setup(self: Self) -> None:
        """Set up the scene."""

    def cleanup(self: Self) -> None:
        """Cleanup the scene."""

    def shake(self: Self, shake: Shake, *, targets: ShakeTarget = ShakeTarget.WORLD) -> None:
        """Start a shake on the world (camera), the whole screen, or both.

        Rumble, if the shake has it, is sent automatically by the scene manager.

        Args:
            shake: The shake to start.
            targets: ShakeTarget.WORLD, ShakeTarget.SCREEN, or both combined with |.

        Raises:
            RuntimeError: If WORLD is requested on a scene that is not active (for example
                from a transition cue, which runs after the scene was cleaned up).

        """
        if ShakeTarget.WORLD in targets:
            if self.scene_manager.active_scene is not self:
                message = f'{self.NAME} is not the active scene; use ShakeTarget.SCREEN'
                raise RuntimeError(message)
            self.camera.shake_effect.add(shake)
            if not self._world_shake_warning_logged and not self._world_shake_moves_anything():
                LOG.warning(
                    'WORLD shake on %s has no effect: no sprites are positioned through its '
                    'camera; use ShakeTarget.SCREEN',
                    self.NAME,
                )
                self._world_shake_warning_logged = True
        if ShakeTarget.SCREEN in targets:
            self.scene_manager.screen_shake.add(shake)

    def _world_shake_moves_anything(self: Self) -> bool:
        """Whether a WORLD shake on this scene's camera would move anything on screen.

        It does when a sprite is positioned through Camera2D.apply(), when the camera scrolls
        background layers, or when the scene has world sprites (the engine places them from
        the camera, shake included, without apply()). Decided when shake() is called.

        The warning only has to ask whether anything is drawn from the camera: whether the
        camera moves does not matter, because the engine advances a WORLD shake every frame
        even on a camera nothing moves (SceneManager._advance_still_camera_shake), so on a
        scene with world sprites it always shakes them and then decays.

        Returns:
            True if anything is drawn from this scene's camera.

        """
        return (
            self.camera.has_been_applied
            or self.camera.has_parallax_layers
            or any(is_world_positioned(sprite) for sprite in self.all_sprites)
        )

    def camera_target(self: Self) -> tuple[float, float] | None:
        """The world point the engine aims the camera at this frame, or None (manual camera).

        Override to aim the camera anywhere (a point between two players, a cutscene focus).
        The default returns the camera's follow target position (Camera2D.follow()). The
        engine applies the camera's follow axes to whatever point this returns.

        Returns:
            tuple[float, float] | None: The target's (world_x, world_y), or None when the
                camera follows nothing.

        """
        target = self.camera.follow_target
        if target is None:
            return None
        # Camera2D.follow() checked that the target has world_x and world_y
        return (float(target.world_x), float(target.world_y))

    def apply_camera_to_sprites(self: Self) -> None:
        """Reposition camera-relative sprites from the current camera.

        Default: nothing. Games that place sprites through Camera2D.apply() override this so
        the scene manager can refresh positions (for example, after clearing a WORLD shake
        before a transition screenshot).
        """

    def dt_tick(self: Self, dt: float) -> None:
        """Update the scene's delta time and active tweens.

        Args:
            dt (float): The delta time to update.

        """
        self.dt = dt
        self.dt_timer += self.dt
        self.tweens.update(dt)

    def tick_sprites(self: Self, *, dt: float) -> None:
        """Call ``dt_tick`` on each sprite of ``all_sprites``, the frame's logic walk.

        The one per-frame tick loop for a game that ticks its group (PaddleSlap, Brave
        Adventurer, Clockwork Keep). Each sprite is asked first: the group may hold a replay's
        ghost or a plain pygame sprite, which have no ``dt_tick``
        (bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md). A sprite an earlier
        sprite's tick removed this frame gets no tick (the owner, 2026-12-28, "removed means
        skipped", as for input and collisions: a ball that breaks a brick leaves the brick no tick
        that frame); one removed and added back is ticked; one added by a tick waits for the next
        frame, as the walk is of the group's own snapshot.

        What a sprite's class needs is decided once per class, on first sight, and kept on this
        scene (``_sprite_handler_plans``, as ``update`` does), so a frame makes no by-name lookup
        per sprite (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md).

        Presence is asked of the group's ``spritedict`` (pygame's own membership dict) and not
        with ``sprite in group``: that goes through ``has()`` and ``has_internal()`` for each
        sprite, which was most of the walk's time (about 4 times the old loop, against about 1.1).
        The engine's group (``RemovalNotingGroup``, the default) notes who leaves during the walk,
        so a frame where nothing left asks no sprite at all
        (bugs/2026-12-28-removal-hook-marks-who-left-during-a-walk.md); a group a game hands the
        scene that is not the engine's is asked per sprite as before.

        Args:
            dt: The frame's delta time, as ``dt_tick`` takes it.

        """
        group = self.all_sprites
        self._sprite_handler_plans.call_on_each_present(
            present=group,
            handler_name='dt_tick',
            arguments=(dt,),
        )

    @override
    def update(self: Self) -> None:
        """Update the active scene."""
        # Tweak to enable compound sprites to manage their own subsprites dirty states
        #
        # Ideally we'd just make dirty a property with a setter and getter on each
        # sprite object, but that doesn't work for some reason. Asked first: pygame's own
        # sprites have no update_nested_sprites (glitchygames/sprite_calls.py). What a sprite's
        # class needs is decided once per class, on first sight, and kept on this scene
        # (_sprite_handler_plans): the three passes, and their order, are unchanged
        plans = self._sprite_handler_plans
        plans.call_on_each_present(present=self.all_sprites, handler_name=_NESTED_SPRITES_NAME)

        # Update all sprites that are dirty. An AnimatedSprite is given the frame's dt, so it
        # animates by time, not by frames rendered (its update() defaults to 16 ms; BUGS.md
        # #115). Games that animate in dt_tick override update() as a no-op taking dt. A playing
        # AnimatedSprite updates even when clean: drawing resets dirty 1 to 0, so gating it on
        # dirty froze every animation not pinned at dirty 2 after its first frame change
        animated_classes = self._animated_class_answers
        # The group is typed LayeredDirty[Any], so its sprites are Any and type(sprite) reads as
        # type[Unknown] to the checker, which refuses it as a key: name what this pass uses of
        # a sprite instead (an annotation costs nothing per frame, a cast is a call; type(),
        # never __class__, is the key, as a test double may claim another class than its own)
        sprites_to_update: list[_SpriteToUpdate] = self.all_sprites.sprites()
        for sprite in sprites_to_update:
            animated = animated_classes.get(type(sprite))
            if animated is None:
                animated = plans.is_kind_of(sprite, AnimatedSprite)
            if animated:
                if sprite.dirty or sprite.is_playing:
                    sprite.update(self.dt)
                continue
            if sprite.dirty:
                sprite.update()

        # Make all of the new scene's sprites dirty to force a redraw, once: the request is spent
        # here (set again by SceneManager._force_scene_redraw). Left set, it marked every sprite
        # dirty every frame since 2021, redrawing everything and hiding any sprite changed
        # without a dirty mark (glitchygames.testing.full_repaint finds those)
        if self.dirty:
            for sprite in self.all_sprites:
                mark_dirty_for_redraw(sprite)
            self.dirty = 0

    def light_sprites(self: Self) -> None:
        """The frame's lighting step: light the scene's sprites once, just before the repaint.

        Engine-owned: SceneManager runs it after ``update()`` and before ``render()``, so a
        sprite is lit at most once per frame, after all logic and movement, from where it is
        this frame (glitchygames/lighting/scene.py). A scene without lights returns at once.
        Games never call it.
        """
        self.lighting.light_sprites(sprites=self.all_sprites)

    @property
    def all_sprites(self: Self) -> pygame.sprite.LayeredDirty[Any]:
        """The scene's sprites, the group it draws: dirty-rect drawing pinned (BUGS.md #190)."""
        return self._all_sprites

    @all_sprites.setter
    def all_sprites(self: Self, group: pygame.sprite.LayeredDirty[Any]) -> None:
        pin_dirty_rect_drawing(group)
        self._all_sprites = group

    @override
    def render(self: Self, screen: pygame.Surface) -> None:
        """Render the active scene.

        Args:
            screen (pygame.Surface): The screen to render to.

        """
        # Use LayeredDirty's clear method for proper background clearing and dirty rect management
        self.all_sprites.clear(screen, self.background)
        self.rects = self.all_sprites.draw(screen)

    def hand_press_to_sprites(
        self: Self,
        *,
        event: events.MouseButtonEvent,
        sprites: Sequence[Any],
        press_handler: str,
        release_handler: str,
    ) -> None:
        """Hand a mouse press to sprites, and note them as the ones its release goes to.

        Pointer capture, as desktop toolkits do it: the sprites under a press get its release,
        wherever the pointer is then (``hand_release_to_pressed_sprites``;
        bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md). Scene's own
        press handlers call it; a scene that hands out presses itself calls it too, so its
        releases follow them.

        A new press of the button replaces what an earlier one noted for the same release handler.
        Every sprite is noted, and gets the press if it has the handler: one with only a release
        handler still gets the release, as it did when releases were hit-tested.

        Args:
            event: The press.
            sprites: The sprites under it, in order.
            press_handler: The sprites' handler for it (``on_left_mouse_button_down_event``, ...).
            release_handler: The handler its release is handed to, from the same family.

        """
        self._sprites_given_press[event.button, release_handler] = list(sprites)
        for sprite in self.sprites_not_removed(sprites):
            call_sprite_handler(sprite, press_handler, event)

    def hand_release_to_pressed_sprites(
        self: Self, *, event: events.MouseButtonEvent, release_handler: str
    ) -> list[Any]:
        """Hand a mouse release to the sprites its press was handed to, and to no other.

        Wherever the pointer is: a slider let go of beside itself stops dragging, and a button
        pressed elsewhere and let go over another gives that one no release. Each gets it once:
        the record is gone after it. A sprite no longer in ``all_sprites`` gets none (it was
        removed, perhaps by a sprite that took the release before it); a hidden one still does, so
        it can end what the press began.

        A release with no press noted for its handler goes where ``_sprites_for_unnoted_release``
        says. A release kept while a takeover was up goes to none.

        Args:
            event: The release.
            release_handler: The sprites' handler for it (``on_left_mouse_button_up_event``, ...).

        Returns:
            The sprites it went to (those without the handler included): empty for none.

        """
        noted = self._sprites_given_press.pop((event.button, release_handler), None)
        if event is self._kept_event_being_delivered:
            # A release kept while a takeover was up reaches no sprite: where the pointer was
            # belonged to the takeover's screen (the owner, 2026-12-13). Its capture ends unused
            self._sprites_given_release[event.button, release_handler] = (event, [])
            return []
        if noted is None:
            noted = self._sprites_for_unnoted_release(event=event)
        self._release_handed_out = (event, noted)
        # The drop that ends a drag comes after the release: it goes where the release went
        self._sprites_given_release[event.button, release_handler] = (event, noted)
        for sprite in noted:
            # Asked as each is reached: an earlier one's release may have removed it
            if sprite in self.all_sprites:
                call_sprite_handler(sprite, release_handler, event)
        return noted

    def sprites_not_removed(self: Self, sprites: Iterable[Any]) -> Iterator[Any]:
        """Walk sprites an event is handed to, skipping each one a handler removed meanwhile.

        Removed means skipped (the owner, 2026-12-28): a click that closes a dialog does not
        reach the dialog's buttons later in the same dispatch. A sprite is removed when it is no
        longer in ``all_sprites`` as it is reached, having been in it when the walk began
        (``glitchygames.sprite_calls.skipping_removed_from_group``).

        Args:
            sprites: The sprites, in the order they are handed the event.

        Returns:
            An iterator of each sprite not removed since the walk began.

        """
        return skipping_removed_from_group(sprites, group=self.all_sprites)

    def sprites_holding_the_press(
        self: Self, *, button: int, release_handler: str, pos: tuple[int, int]
    ) -> list[Any]:
        """Return the sprites a drag of a held button goes to: those its press was handed to.

        Pointer capture for drags, as for releases (``hand_press_to_sprites``;
        bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md): wherever the
        pointer is, so a slider dragged past its end, or a scrollbar thumb dragged out of its box,
        follows it there. Every button and the generic drag follow this one rule.

        A sprite removed since the press gets none; a hidden one still does. A press noted with
        no sprites (one over nothing) sends its drags nowhere. Only a drag with no press noted
        for this handler at all (a press the scene's own override handed out without
        ``hand_press_to_sprites``, or one that never reached this scene) goes to the sprites
        under the pointer, as every drag did before capture.

        Args:
            button: The held button (the drag's trigger's).
            release_handler: The release handler of the press's family
                (``on_left_mouse_button_up_event``, or ``on_mouse_button_up_event`` for the
                generic press).
            pos: Where the pointer is.

        Returns:
            The sprites, in the order the press noted them.

        """
        noted = self._sprites_given_press.get((button, release_handler))
        if noted is None:
            return self.sprites_at_position(pos=pos)
        return [sprite for sprite in noted if sprite in self.all_sprites]

    def sprites_given_the_release(
        self: Self, *, event: events.MouseButtonEvent, release_handler: str
    ) -> list[Any]:
        """Return the sprites the drop that ends a drag goes to: those its release went to.

        The mouse manager hands out the drop after the release (and after the press is forgotten),
        so ``hand_release_to_pressed_sprites`` notes where each release went, with the release
        itself, and the drop of that same release goes there, once. So a drop goes where its
        release went, whatever was noted for its press: nowhere after a lone release or one kept
        while a takeover was up (both noted as going to no sprite). Only a drop whose release this
        scene never handed out (an override that hands out releases without
        ``hand_release_to_pressed_sprites``, or a hand call) goes to the sprites under it, as
        every drop did before capture.

        Args:
            event: The drop (the release that ends the drag).
            release_handler: The release handler of the drop's family.

        Returns:
            The sprites still in ``all_sprites``.

        """
        given = self._sprites_given_release.pop((event.button, release_handler), None)
        if given is None or given[0] is not event:
            return self.sprites_at_position(pos=event.pos)
        return [sprite for sprite in given[1] if sprite in self.all_sprites]

    def _sprites_for_unnoted_release(self: Self, *, event: events.MouseButtonEvent) -> list[Any]:
        """Return the sprites a release goes to when no press was noted for its handler.

        - The other half of the same release (the button's own handler, then the generic one)
          already went somewhere: there, so a widget the first half's callback opened under the
          pointer never gets the second (#407).
        - Its press reached this scene (``record_mouse_press``), but the scene's own press
          handler handed it out without ``hand_press_to_sprites``: the sprites under the release,
          as every release went before pointer capture.
        - Its press never reached this scene, a lone release (``release_is_lone``): none, as no
          sprite got its press (the owner, 2026-12-17).

        Returns:
            The sprites.

        """
        handed_out = self._release_handed_out
        if handed_out is not None and handed_out[0] is event:
            return handed_out[1]
        if self.release_is_lone(event=event):
            return []
        event_pos: tuple[int, int] = getattr(event, 'pos', (0, 0))
        return self.sprites_at_position(pos=event_pos)

    def release_is_lone(self: Self, *, event: events.MouseButtonEvent) -> bool:
        """Report whether a mouse release's press never reached this scene.

        Pressed before the scene began, on a scene left since, or on a takeover gone since: such a
        release goes nowhere, quietly (the owner, 2026-12-17;
        bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md), as a key release
        whose press never reached the scene does. A release kept while a takeover was up is not
        lone: its press was this scene's, noted before the takeover began.

        Args:
            event: The release, asked before the scene manager forgets its press (after both
                halves of it).

        Returns:
            True when the scene never noted the release's press.

        """
        return event.button not in self._mouse_buttons_pressed_in_scene

    def record_mouse_press(self: Self, *, button: int) -> None:
        """Note that a mouse button's press reached this scene.

        SceneManager calls this for every press it routes to the active scene, before the scene's
        own ``on_mouse_button_down_event``, so scenes that override it are covered, as
        ``record_key_press`` does for keys. ``forget_mouse_press`` ends it at the release.
        Games never call it; it is public only because the scene manager calls it.

        It also forgets where the button's last release went (``sprites_given_the_release``):
        the mouse manager hands out a drop within the release's own call, so by the next press
        none is coming, and a click with no drag keeps no sprite alive past it.

        Args:
            button: The mouse button.

        """
        self._mouse_buttons_pressed_in_scene.add(button)
        self._sprites_given_release = {
            key: given for key, given in self._sprites_given_release.items() if key[0] != button
        }

    def forget_mouse_press(self: Self, *, button: int) -> None:
        """Forget that a mouse button's press reached this scene: its release has been handed out.

        SceneManager calls this after the release's handlers, and a kept release's delivery does
        too. What the press handed to sprites is gone already: each release handler took its own.
        Games never call it; it is public only because the scene manager calls it.

        Args:
            button: The mouse button.

        """
        self._mouse_buttons_pressed_in_scene.discard(button)
        self._release_handed_out = None

    def forget_mouse_presses(self: Self) -> None:
        """Forget every mouse press this scene was given, and the sprites each was handed to.

        SceneManager calls this when the scene is left for good (cleaned up: by a switch or a
        transition, the press's release then goes to the next scene, ``HeldPresses``), not when
        it waits behind a takeover: a button held through a pause screen is still this scene's. A
        release it gets later, if it is shown again, is a lone one and reaches no sprite
        (``_sprites_for_unnoted_release``), and no sprite stays held by a scene that is gone.
        Games never call it; it is public only because the scene manager calls it.
        """
        # Set anew, not cleared: a test double built without __init__ is left too
        self._mouse_buttons_pressed_in_scene = set()
        self._sprites_given_press = {}
        self._sprites_given_release = {}
        self._release_handed_out = None

    def withholds_wheel_notch(self: Self, *, event: events.MouseButtonEvent) -> bool:
        """Answer the mouse manager as ``SceneManager.withholds_wheel_notch`` does, for this scene.

        For a mouse manager given a scene, not a scene manager. Nothing waits behind it then, and
        no press is noted: each half of a notch is judged by the frame's pointer when it comes (a
        game's scene manager decides at the press, for both halves).

        Args:
            event: The press or release.

        Returns:
            bool: True unless WHEEL_NOTCHES_ARE_CLICKS, or over a sprite that takes the wheel.

        """
        self.log.debug('%s: Wheel Notch: %s', type(self), event)
        if not self.WHEEL_NOTCHES_ARE_CLICKS:
            return True
        return sprite_taking_the_wheel(self, position=current_input().mouse_position) is not None

    def sprites_at_position(self: Self, pos: tuple[int, int]) -> list[Any]:
        """Return the sprites the mouse touches at a given position.

        A sprite with no mouse handlers at all (a replay's ghost) is never one of them
        (``sprites_under_pointer``, glitchygames/events/mouse.py).

        Args:
            pos (tuple[int, int]): The position to check.

        Returns:
            list[Any]: The sprites there that take mouse events, the lowest first.

        """
        return sprites_under_pointer(group=self.all_sprites, pos=pos)

    def _get_collided_sprites(self, position: tuple[int, int]) -> list[Any]:
        """Get sprites at the given position.

        Args:
            position: The position to check for sprites

        Returns:
            List of sprites at the position

        """
        return self.sprites_at_position(pos=position)

    def _get_focusable_sprites(self, collided_sprites: list[Any]) -> list[Any]:
        """Get focusable sprites from the collided sprites.

        Args:
            collided_sprites: List of sprites that were collided with

        Returns:
            List of focusable sprites

        """
        return [s for s in collided_sprites if hasattr(s, 'focusable') and s.focusable]

    def _get_focused_sprites(self) -> list[Any]:
        """Get currently focused sprites.

        Returns:
            List of currently focused sprites

        """
        return [
            sprite
            for sprite in self.all_sprites
            if hasattr(sprite, 'is_active') and sprite.is_active
        ]

    def _unfocus_sprites(self, focused_sprites: list[Any]) -> None:
        """Unfocus the given sprites.

        Args:
            focused_sprites: List of sprites to unfocus

        """
        # Every focused sprite has is_active (_get_focused_sprites)
        for sprite in self.sprites_not_removed(focused_sprites):
            self.log.debug('Unfocusing %s', type(sprite).__name__)
            sprite.is_active = False
            call_sprite_handler(sprite, 'on_focus_lost')

    def _handle_focus_management(self, collided_sprites: list[Any]) -> None:
        """Take the focus from every focused sprite that is not under a mouse press.

        One thing has the keyboard focus: what the player pressed last. A sprite under the press
        takes the focus itself, in its own press handler.

        Args:
            collided_sprites: List of sprites that were collided with

        """
        self._unfocus_sprites([
            sprite for sprite in self._get_focused_sprites() if sprite not in collided_sprites
        ])

    def _settle_focus_once(
        self, *, event: events.MouseButtonEvent, collided_sprites: list[Any]
    ) -> None:
        """Do a press's focus change in the first of its handlers, and never again for it.

        The mouse manager calls on_mouse_button_down_event, then the button's own handler, with
        the same event. A sprite that gave another one the focus in the first (a button that opens
        a text box) must not see it taken away in the second. A scene that overrides the first
        without calling it gets the change in the second.

        Args:
            event: The press.
            collided_sprites: The sprites under it.

        """
        if event is self._press_with_settled_focus:
            return
        self._press_with_settled_focus = event
        self._handle_focus_management(collided_sprites)

    def has_keyboard_focus(self: Self) -> bool:
        """Whether something in this scene has the keyboard focus.

        A key pressed then belongs to what has the focus: its release never quits. It is a sprite
        in ``all_sprites`` whose ``is_active`` is true: a text box being edited, and also a menu
        item while the mouse button is held on it. A scene that takes keys in something else (a
        box it keeps out of ``all_sprites``) overrides this.

        Returns:
            bool: True while a sprite of the scene has the keyboard focus.

        """
        return bool(self._get_focused_sprites())

    def record_key_press(self: Self, *, key: int) -> None:
        """Note that a key-down reached this scene.

        SceneManager calls this for every key-down it routes to the active scene, before the
        scene's own on_key_down_event, so subclasses that override that handler are covered.
        on_key_up_event quits only on the release of a key recorded here. A key pressed while a
        sprite has the focus is the sprite's and is not recorded: in a text box, Escape's press
        ends the typing, so by the release nothing is focused and it would quit
        (bugs/2026-12-16-escape-in-a-text-box-quits-the-game.md). Games never call it; it is public
        only because the scene manager, another class, calls it.

        Args:
            key: The pygame key code.

        """
        if not self.has_keyboard_focus():
            self._keys_pressed_in_scene.add(key)

    def forget_key_presses(self: Self) -> None:
        """Forget every key press recorded by record_key_press.

        SceneManager calls this whenever the scene becomes active (switched to, resumed, or
        the target of a transition), before setup(). A press whose release went to another
        scene would otherwise stay recorded, and a later release of that key (whose press was
        discarded during a transition) would quit.
        Games never call it; it is public only because the scene manager calls it.
        """
        self._keys_pressed_in_scene.clear()

    def consume_key_release(self: Self, *, key: int) -> None:
        """Take a key's release as this scene's own, so the base scene's quit never acts on it.

        A scene that acts on a key's press (the pause and game-over screens quit on Esc's press;
        Drawing Fire's Esc is a seat's Back) calls this from its own ``on_key_up_event`` for that
        key's release, instead of the base handler: this forgets the press ``record_key_press``
        noted, as every release consumes its press, and the base handler's quit on Q or Esc never
        runs for it. One Esc, pressed and let go, then asks to quit at most once
        (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md). The base
        ``on_key_up_event`` forgets each release's press through this too.

        Skipping the base handler also skips its key capture
        (``hand_key_release_to_pressed_sprite``). A scene whose press of that key reached a
        sprite that captured it (the base ``on_key_down_event`` handed it on) must still hand the
        release to that sprite, or the sprite keeps the key held. Today's callers never hand the
        key's press on, so no sprite captured it.

        Args:
            key: The released key.

        """
        self._keys_pressed_in_scene.discard(key)

    def _handle_quit_key_press(self) -> None:
        """Ask to quit for a Q or Esc release when no sprites are focused.

        Through ``scene_manager.quit()``, the one place that posts a QUIT
        (tests/test_quit_post_source_guard.py). A release is never a key's repeat, so it always
        posts.
        """
        self.log.info('Quit requested')
        self.scene_manager.quit()

    @override
    def on_audio_device_added_event(self: Self, event: events.AudioDeviceEvent) -> None:
        """Handle audio device added events.

        Args:
            event (AudioDeviceEvent): The event to handle.

        """
        # AUDIODEVICEADDED which, iscapture
        self.log.debug('%s: On Audio Device Added Event %s', type(self), event)

    @override
    def on_audio_device_removed_event(self: Self, event: events.AudioDeviceEvent) -> None:
        """Handle audio device removed events.

        Args:
            event (AudioDeviceEvent): The event to handle.

        """
        # AUDIODEVICEREMOVED which, iscapture
        self.log.debug('%s: On Audio Device Removed Event %s', type(self), event)

    # A pad plugged in, unplugged or remapped arrives whatever the game does, as an audio device
    # does, so a game that ignores it never fails, even under --no-unhandled-events. A game learns
    # of devices through on_input_device_added / on_input_device_removed, which follow the engine's
    # registry (input_devices), also across a pause
    # (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md). A game that wants the
    # raw event overrides these.

    @override
    def on_joy_device_added_event(self: Self, event: events.JoyDeviceAddedEvent) -> None:
        """Handle a joystick plugged in: the default does nothing (``on_input_device_added``).

        Args:
            event (JoyDeviceAddedEvent): The event to handle.

        """
        # JOYDEVICEADDED   device_index, guid
        self.log.debug('%s: Joy Device Added Event: %s', type(self), event)

    @override
    def on_joy_device_removed_event(self: Self, event: events.JoyDeviceRemovedEvent) -> None:
        """Handle a joystick unplugged: the default does nothing (``on_input_device_removed``).

        Args:
            event (JoyDeviceRemovedEvent): The event to handle.

        """
        # JOYDEVICEREMOVED instance_id
        self.log.debug('%s: Joy Device Removed Event: %s', type(self), event)

    @override
    def on_controller_device_added_event(
        self: Self, event: events.ControllerDeviceAddedEvent
    ) -> None:
        """Handle a game controller plugged in: nothing by default (``on_input_device_added``).

        Args:
            event (ControllerDeviceAddedEvent): The event to handle.

        """
        # CONTROLLERDEVICEADDED device_index, guid
        self.log.debug('%s: Controller Device Added Event: %s', type(self), event)

    @override
    def on_controller_device_removed_event(self: Self, event: events.ControllerDeviceEvent) -> None:
        """Handle a game controller unplugged: nothing by default (``on_input_device_removed``).

        Args:
            event (ControllerDeviceEvent): The event to handle.

        """
        # CONTROLLERDEVICEREMOVED instance_id
        self.log.debug('%s: Controller Device Removed Event: %s', type(self), event)

    @override
    def on_controller_device_remapped_event(
        self: Self, event: events.ControllerDeviceEvent
    ) -> None:
        """Handle a game controller's mapping changing: the default does nothing.

        The pad keeps its instance id and its layers, and its controller layer reads the
        ``CONTROLLER_*`` ids through the new mapping, so nothing a game sees changes.

        Args:
            event (ControllerDeviceEvent): The event to handle.

        """
        # CONTROLLERDEVICEREMAPPED instance_id
        self.log.debug('%s: Controller Device Remapped Event: %s', type(self), event)

    # pygame posts ACTIVEEVENT by itself, as the window takes or loses the focus or the pointer (at
    # startup too), so a game that ignores it never fails, even under --no-unhandled-events. A game
    # learns of the focus through on_window_focus_gained_event / on_window_focus_lost_event
    # (bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md). A game that wants
    # the raw event overrides this.

    @override
    def on_active_event(self: Self, event: events.ActiveEvent) -> None:
        """Handle SDL 1's focus event: the default does nothing (the window events replace it).

        Args:
            event (ActiveEvent): The event to handle.

        """
        # ACTIVEEVENT      gain, state
        self.log.debug('%s: Active Event: %s', type(self), event)

    @override
    def on_controller_button_down_event(self: Self, event: events.ControllerButtonEvent) -> None:
        """Handle controller button down events.

        Args:
            event (ControllerButtonEvent): The event to handle.

        """
        # CONTROLLERBUTTONDOWN which, button
        self.log.debug('%s: On Controller Button Down Event %s', type(self), event)

    @override
    def on_controller_button_up_event(self: Self, event: events.ControllerButtonEvent) -> None:
        """Handle controller button up events.

        Args:
            event (ControllerButtonEvent): The event to handle.

        """
        # CONTROLLERBUTTONUP which, button
        self.log.debug('%s: On Controller Button Up Event %s', type(self), event)

    @override
    def on_joy_button_down_event(self: Self, event: events.JoyButtonEvent) -> None:
        """Handle joy button down events.

        Args:
            event (JoyButtonEvent): The event to handle.

        """
        # JOYBUTTONDOWN    joy, button
        self.log.debug('%s: On Joy Button Down Event %s', type(self), event)

    @override
    def on_joy_button_up_event(self: Self, event: events.JoyButtonEvent) -> None:
        """Handle joy button up events.

        Args:
            event (JoyButtonEvent): The event to handle.

        """
        # JOYBUTTONUP      joy, button
        self.log.debug('%s: On Joy Button Up Event %s', type(self), event)

    @override
    def on_key_up_event(self, event: events.KeyEvent) -> None:
        """Handle key up events.

        Key capture first: the release goes to the focused sprite its press was handed to
        (``hand_key_release_to_pressed_sprite``), whether or not it still has the focus, so a text
        box lets go of the focus on a Tab or Escape release. Then Q or Escape quits, if its press
        reached this scene with no sprite focused.

        A scene that overrides this and calls it must not also hand the release to the sprite
        itself, or it gets it twice.

        Args:
            event (KeyEvent): The event to handle.

        """
        self.log.debug('%s: On Key Up Event %s', type(self), event)
        self.hand_key_release_to_pressed_sprite(event=event)

        # Check for focused sprites first
        focused_sprites = self._get_focused_sprites()

        # Only a release whose press this scene received can quit (record_key_press): a key
        # pressed during a transition (the press is discarded) or in a scene that has since
        # been left must not quit from here. Each release consumes its press.
        event_key: int | None = getattr(event, 'key', None)
        was_pressed_in_scene = event_key is not None and event_key in self._keys_pressed_in_scene
        if event_key is not None:  # pragma: no branch - a key release always has a key
            self.consume_key_release(key=event_key)

        # Only process quit keys if no sprites are focused
        if (
            not focused_sprites
            and was_pressed_in_scene
            and event_key in {pygame.K_q, pygame.K_ESCAPE}
        ):
            self._handle_quit_key_press()

    # The keyboard manager sends every key press and release twice: to on_key_down_event /
    # on_key_up_event, then as a chord with the keys held. The second arrives whatever keys the
    # game uses, so a game that ignores chords never fails, even under --no-unhandled-events
    # (bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md). A game that uses
    # chords overrides these.

    @override
    def on_key_chord_down_event(
        self: Self, event: events.KeyEvent, keys: tuple[events.KeyEvent, ...]
    ) -> None:
        """Handle a key pressed, with the keys held: the default does nothing.

        Args:
            event (KeyEvent): The event to handle.
            keys (tuple[KeyEvent, ...]): The KEYDOWN events of the keys held, in the order
                they were pressed.

        """
        # Synthesized event.
        self.log.debug('%s: Key Chord Down Event: %s, keys held: %s', type(self), event, keys)

    @override
    def on_key_chord_up_event(
        self: Self, event: events.KeyEvent, keys: tuple[events.KeyEvent, ...]
    ) -> None:
        """Handle a key released, with the keys still held: the default does nothing.

        Args:
            event (KeyEvent): The event to handle.
            keys (tuple[KeyEvent, ...]): The KEYDOWN events of the keys held, in the order
                they were pressed.

        """
        # Synthesized event.
        self.log.debug('%s: Key Chord Up Event: %s, keys held: %s', type(self), event, keys)

    @override
    def on_menu_item_event(self: Self, event: events.HashableEvent) -> None:
        """Handle menu item events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # MENUITEM         menu, item
        self.log.debug('%s: On Menu Item Event %s', type(self), event)

    @override
    def on_mouse_button_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.log.debug('=== Scene: Mouse Button Down ===')
        event_pos: tuple[int, int] = getattr(event, 'pos', (0, 0))
        self.log.debug('Click position: %s', event_pos)

        # Get sprites at click position
        collided_sprites = self._get_collided_sprites(event_pos)
        self.log.debug('Collided sprites: %s', [type(s).__name__ for s in collided_sprites])
        focusable_sprites = self._get_focusable_sprites(collided_sprites)
        self.log.debug('Focusable sprites: %s', focusable_sprites)

        # Diagnostics: log the top-most collided sprite and its active state
        if collided_sprites:
            top_sprite = collided_sprites[-1]
            self.log.debug(
                'Top sprite @ DOWN: %s, active=%s, pos=%s',
                type(top_sprite).__name__,
                getattr(top_sprite, 'active', None),
                event_pos,
            )

        # Find currently focused sprites
        focused_sprites = self._get_focused_sprites()
        self.log.debug('Currently focused sprites: %s', [type(s).__name__ for s in focused_sprites])

        # Handle focus management
        self._settle_focus_once(event=event, collided_sprites=collided_sprites)

        # Process the click for collided sprites: their release follows them (pointer capture)
        self.hand_press_to_sprites(
            event=event,
            sprites=collided_sprites,
            press_handler='on_mouse_button_down_event',
            release_handler='on_mouse_button_up_event',
        )

    @override
    def on_mouse_drag_event(
        self: Self, event: events.MouseMotionEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a drag to the sprites the press of its button was handed to.

        Pointer capture (``sprites_holding_the_press``): wherever the pointer is, so a slider
        dragged past its end follows it there.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The press the drag is of.

        """
        self.log.debug('%s: Mouse Drag Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_holding_the_press(
                button=trigger.button, release_handler='on_mouse_button_up_event', pos=event.pos
            )
        ):
            call_sprite_handler(sprite, 'on_mouse_drag_event', event, trigger)

    @override
    def on_mouse_drop_event(
        self: Self, event: events.MouseButtonEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a drop to the sprites its release was handed to.

        Pointer capture (``sprites_given_the_release``): the sprites the drag's press went to,
        wherever the pointer is.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The release (the mouse manager passes it as both).

        """
        self.log.debug('%s: Mouse Drop Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_given_the_release(event=event, release_handler='on_mouse_button_up_event')
        ):
            call_sprite_handler(sprite, 'on_mouse_drop_event', event, trigger)

    @override
    def on_left_mouse_drag_event(
        self: Self, event: events.MouseMotionEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a left drag to the sprites the press of its button was handed to.

        Pointer capture (``sprites_holding_the_press``): wherever the pointer is, so a slider
        dragged past its end follows it there.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The press the drag is of.

        """
        self.log.debug('%s: Left Mouse Drag Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_holding_the_press(
                button=trigger.button,
                release_handler='on_left_mouse_button_up_event',
                pos=event.pos,
            )
        ):
            call_sprite_handler(sprite, 'on_left_mouse_drag_event', event, trigger)

    @override
    def on_left_mouse_drop_event(
        self: Self, event: events.MouseButtonEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a left drop to the sprites its release was handed to.

        Pointer capture (``sprites_given_the_release``): the sprites the drag's press went to,
        wherever the pointer is.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The release (the mouse manager passes it as both).

        """
        self.log.debug('%s: Left Mouse Drop Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_given_the_release(
                event=event, release_handler='on_left_mouse_button_up_event'
            )
        ):
            call_sprite_handler(sprite, 'on_left_mouse_drop_event', event, trigger)

    @override
    def on_middle_mouse_drag_event(
        self: Self, event: events.MouseMotionEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a middle drag to the sprites the press of its button was handed to.

        Pointer capture (``sprites_holding_the_press``): wherever the pointer is, so a slider
        dragged past its end follows it there.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The press the drag is of.

        """
        self.log.debug('%s: Middle Mouse Drag Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_holding_the_press(
                button=trigger.button,
                release_handler='on_middle_mouse_button_up_event',
                pos=event.pos,
            )
        ):
            call_sprite_handler(sprite, 'on_middle_mouse_drag_event', event, trigger)

    @override
    def on_middle_mouse_drop_event(
        self: Self, event: events.MouseButtonEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a middle drop to the sprites its release was handed to.

        Pointer capture (``sprites_given_the_release``): the sprites the drag's press went to,
        wherever the pointer is.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The release (the mouse manager passes it as both).

        """
        self.log.debug('%s: Middle Mouse Drop Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_given_the_release(
                event=event, release_handler='on_middle_mouse_button_up_event'
            )
        ):
            call_sprite_handler(sprite, 'on_middle_mouse_drop_event', event, trigger)

    @override
    def on_right_mouse_drag_event(
        self: Self, event: events.MouseMotionEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a right drag to the sprites the press of its button was handed to.

        Pointer capture (``sprites_holding_the_press``): wherever the pointer is, so a slider
        dragged past its end follows it there.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The press the drag is of.

        """
        self.log.debug('%s: Right Mouse Drag Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_holding_the_press(
                button=trigger.button,
                release_handler='on_right_mouse_button_up_event',
                pos=event.pos,
            )
        ):
            call_sprite_handler(sprite, 'on_right_mouse_drag_event', event, trigger)

    @override
    def on_right_mouse_drop_event(
        self: Self, event: events.MouseButtonEvent, trigger: events.MouseButtonEvent
    ) -> None:
        """Hand a right drop to the sprites its release was handed to.

        Pointer capture (``sprites_given_the_release``): the sprites the drag's press went to,
        wherever the pointer is.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The release (the mouse manager passes it as both).

        """
        self.log.debug('%s: Right Mouse Drop Event: %s %s', type(self), event, trigger)
        for sprite in self.sprites_not_removed(
            self.sprites_given_the_release(
                event=event, release_handler='on_right_mouse_button_up_event'
            )
        ):
            call_sprite_handler(sprite, 'on_right_mouse_drop_event', event, trigger)

    @override
    def on_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Hand any button's release to the sprites its press was handed to (pointer capture).

        The mouse manager calls it after the left, middle or right button's own handler
        (``on_left_mouse_button_up_event``, ...), with the same release. Each goes to the sprites
        the matching press handler was handed to (``on_mouse_button_down_event`` here), wherever
        the pointer is now (``hand_release_to_pressed_sprites``): a sprite under the release that
        did not get the press gets nothing, so a widget a button's callback opens under the pointer
        does not get the release of the click that opened it.

        A release whose press reached this scene but went to no sprite goes on to the stub, which
        reports it: the mouse stays strict, so a game that means to ignore it says so. One whose
        press never reached this scene (``release_is_lone``) goes nowhere, quietly, as a key
        release whose press never reached the scene does (``on_key_up_event``). So does a release
        kept while a takeover was up and handed back (``_receive_kept_mouse_release``): it is
        consumed, as a pause the player let go in is a normal thing to do.

        A scene that overrides this and calls it must not also hand the release to its sprites
        itself, or they get it twice.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.debug('%s: Mouse Button Up Event: %s', type(self), event)
        if (
            not self.hand_release_to_pressed_sprites(
                event=event, release_handler='on_mouse_button_up_event'
            )
            and not self.release_is_lone(event=event)
            and event is not self._kept_event_being_delivered
        ):
            super().on_mouse_button_up_event(event)

    @override
    def on_left_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle left mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.debug('%s: Left Mouse Button Up Event: %s', type(self), event)
        self.hand_release_to_pressed_sprites(
            event=event, release_handler='on_left_mouse_button_up_event'
        )

    @override
    def on_middle_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle middle mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.debug('%s: Middle Mouse Button Up Event: %s', type(self), event)
        self.hand_release_to_pressed_sprites(
            event=event, release_handler='on_middle_mouse_button_up_event'
        )

    @override
    def on_right_mouse_button_up_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle right mouse button up events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONUP    pos, button
        self.log.info('%s: Right Mouse Button Up Event: %s', type(self), event)
        self.hand_release_to_pressed_sprites(
            event=event, release_handler='on_right_mouse_button_up_event'
        )

    @override
    def on_left_mouse_button_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle left mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        self.log.debug('=== Scene: Left Mouse Button Down ===')
        event_pos: tuple[int, int] = getattr(event, 'pos', (0, 0))
        self.log.debug('Click position: %s', event_pos)

        # Get sprites at click position
        collided_sprites = self._get_collided_sprites(event_pos)
        self.log.debug('Collided sprites: %s', [type(s).__name__ for s in collided_sprites])
        focusable_sprites = self._get_focusable_sprites(collided_sprites)
        self.log.debug('Focusable sprites: %s', focusable_sprites)

        # Find currently focused sprites
        focused_sprites = self._get_focused_sprites()
        self.log.debug('Currently focused sprites: %s', [type(s).__name__ for s in focused_sprites])

        # Handle focus management
        self._settle_focus_once(event=event, collided_sprites=collided_sprites)

        # Process the click for collided sprites: their release follows them (pointer capture)
        self.hand_press_to_sprites(
            event=event,
            sprites=collided_sprites,
            press_handler='on_left_mouse_button_down_event',
            release_handler='on_left_mouse_button_up_event',
        )

    @override
    def on_middle_mouse_button_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle middle mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN    pos, button
        self.log.debug('%s: Middle Mouse Button Down Event: %s', type(self), event)
        event_pos: tuple[int, int] = getattr(event, 'pos', (0, 0))

        self.hand_press_to_sprites(
            event=event,
            sprites=self.sprites_at_position(pos=event_pos),
            press_handler='on_middle_mouse_button_down_event',
            release_handler='on_middle_mouse_button_up_event',
        )

    @override
    def on_right_mouse_button_down_event(self: Self, event: events.MouseButtonEvent) -> None:
        """Handle right mouse button down events.

        Args:
            event (MouseButtonEvent): The event to handle.

        """
        # MOUSEBUTTONDOWN  pos, button
        self.log.info('%s: Right Mouse Button Down Event: %s', type(self), event)
        event_pos: tuple[int, int] = getattr(event, 'pos', (0, 0))

        self.hand_press_to_sprites(
            event=event,
            sprites=self._get_collided_sprites(event_pos),
            press_handler='on_right_mouse_button_down_event',
            release_handler='on_right_mouse_button_up_event',
        )

    @override
    def on_sys_wm_event(self: Self, event: events.HashableEvent) -> None:
        """Handle sys wm events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        self.log.debug('%s: Sys WM Event: %s', type(self), event)

    @override
    def on_text_editing_event(self: Self, event: events.TextEditingEvent) -> None:
        """Handle text editing events.

        Args:
            event (TextEditingEvent): The event to handle.

        """
        self.log.debug('%s: Text Editing Event: %s', type(self), event)

    @override
    def on_text_input_event(self: Self, event: events.TextInputEvent) -> None:
        """Handle text input events.

        Args:
            event (TextInputEvent): The event to handle.

        """
        self.log.debug('%s: Text Input Event: %s', type(self), event)

    @override
    def on_touch_down_event(self: Self, event: events.TouchFingerEvent) -> None:
        """Handle touch down events.

        Args:
            event (TouchFingerEvent): The event to handle.

        """
        # TOUCHBUTTONDOWN  touch, pos, button
        self.log.debug('%s: Touch Down Event: %s', type(self), event)

    @override
    def on_touch_motion_event(self: Self, event: events.TouchFingerEvent) -> None:
        """Handle touch motion events.

        Args:
            event (TouchFingerEvent): The event to handle.

        """
        # TOUCHMOTION      touch, pos
        self.log.debug('%s: Touch Motion Event: %s', type(self), event)

    @override
    def on_touch_up_event(self: Self, event: events.TouchFingerEvent) -> None:
        """Handle touch up events.

        Args:
            event (TouchFingerEvent): The event to handle.

        """
        # TOUCHBUTTONUP    touch, pos
        self.log.debug('%s: Touch Up Event: %s', type(self), event)

    @override
    def on_user_event(self: Self, event: events.HashableEvent) -> None:
        """Handle user events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # USEREVENT        code
        self.log.debug('%s: User Event: %s', type(self), event)

    @override
    def on_video_expose_event(self: Self, event: events.HashableEvent) -> None:
        """Handle video expose events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # VIDEOEXPOSE      none
        self.log.debug('%s: Video Expose Event: %s', type(self), event)

    @override
    def on_video_resize_event(self: Self, event: events.VideoResizeEvent) -> None:
        """Handle video resize events.

        Args:
            event (VideoResizeEvent): The event to handle.

        """
        # VIDEORESIZE      size, w, h
        self.log.debug('%s: Video Resize Event: %s', type(self), event)

    @override
    def on_window_close_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window close events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWCLOSE      none
        self.log.debug('%s: Window Close Event: %s', type(self), event)

    @override
    def on_window_enter_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window enter events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWENTER      none
        self.log.debug('%s: Window Enter Event: %s', type(self), event)

    @override
    def on_window_exposed_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window exposed events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWEXPOSED    none
        self.log.debug('%s: Window Exposed Event: %s', type(self), event)

    @override
    def on_window_focus_gained_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window focus gained events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWFOCUSGAINED none
        self.log.debug('%s: Window Focus Gained Event: %s', type(self), event)

    @override
    def on_window_focus_lost_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window focus lost events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWFOCUSLOST  none
        self.log.debug('%s: Window Focus Lost Event: %s', type(self), event)

    @override
    def on_window_hidden_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window hidden events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWHIDDEN     none
        self.log.debug('%s: Window Hidden Event: %s', type(self), event)

    @override
    def on_window_hit_test_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window hit test events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWHITTEST    pos
        self.log.debug('%s: Window Hit Test Event: %s', type(self), event)

    @override
    def on_window_leave_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window leave events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWLEAVE      none
        self.log.debug('%s: Window Leave Event: %s', type(self), event)

    @override
    def on_window_maximized_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window maximized events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWMAXIMIZED  none
        self.log.debug('%s: Window Maximized Event: %s', type(self), event)

    @override
    def on_window_minimized_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window minimized events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWMINIMIZED  none
        self.log.debug('%s: Window Minimized Event: %s', type(self), event)

    @override
    def on_window_moved_event(self: Self, event: events.WindowGeometryEvent) -> None:
        """Handle window moved events.

        Args:
            event (WindowGeometryEvent): The event to handle.

        """
        # WINDOWMOVED      pos
        self.log.debug('%s: Window Moved Event: %s', type(self), event)

    @override
    def on_window_resized_event(self: Self, event: events.WindowGeometryEvent) -> None:
        """Handle window resized events.

        Args:
            event (WindowGeometryEvent): The event to handle.

        """
        # WINDOWRESIZED    size, w, h
        self.log.debug('%s: Window Resized Event: %s', type(self), event)

    @override
    def on_window_restored_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window restored events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWRESTORED   none
        self.log.debug('%s: Window Restored Event: %s', type(self), event)

    @override
    def on_window_shown_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window shown events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWSHOWN      none
        self.log.debug('%s: Window Shown Event: %s', type(self), event)

    @override
    def on_window_size_changed_event(self: Self, event: events.WindowGeometryEvent) -> None:
        """Handle window size changed events.

        Args:
            event (WindowGeometryEvent): The event to handle.

        """
        # WINDOWSIZECHANGED size, w, h
        self.log.debug('%s: Window Size Changed Event: %s', type(self), event)

    @override
    def on_window_take_focus_event(self: Self, event: events.WindowEvent) -> None:
        """Handle window take focus events.

        Args:
            event (WindowEvent): The event to handle.

        """
        # WINDOWTAKEFOCUS  none
        self.log.debug('%s: Window Take Focus Event: %s', type(self), event)

    @override
    def on_window_display_changed_event(
        self: Self, event: events.WindowDisplayChangedEvent
    ) -> None:
        """Handle the window moving to another display (monitor).

        The engine has already checked the window against the new display's desktop. A game
        that draws for the display (a refresh-rate readout, a size chosen for the monitor)
        overrides this.

        Args:
            event (WindowDisplayChangedEvent): The event to handle.

        """
        # WINDOWDISPLAYCHANGED display_index
        self.log.debug('%s: Window Display Changed Event: %s', type(self), event)

    @override
    def on_clipboard_update_event(self: Self, event: events.HashableEvent) -> None:
        """Handle the clipboard changing: the default does nothing.

        It arrives whenever any program copies, so a game that ignores it must not fail.

        Args:
            event (HashableEvent): The event to handle.

        """
        # CLIPBOARDUPDATE  none
        self.log.debug('%s: Clipboard Update Event: %s', type(self), event)

    @override
    def on_locale_changed_event(self: Self, event: events.HashableEvent) -> None:
        """Handle the system's preferred locales changing: the default does nothing.

        Args:
            event (HashableEvent): The event to handle.

        """
        # LOCALECHANGED    none
        self.log.debug('%s: Locale Changed Event: %s', type(self), event)

    @override
    def on_keymap_changed_event(self: Self, event: events.HashableEvent) -> None:
        """Handle the keyboard layout changing: the default does nothing.

        A scene showing key names (``pygame.key.name`` follows the layout) draws them again here.

        Args:
            event (HashableEvent): The event to handle.

        """
        # KEYMAPCHANGED    none
        self.log.debug('%s: Keymap Changed Event: %s', type(self), event)

    @override
    def on_quit_event(self: Self, event: events.HashableEvent) -> None:
        """Handle quit events.

        Args:
            event (pygame.event.Event): The event to handle.

        """
        # QUIT             none
        self.log.debug('%s: %s', type(self), event)

    def agrees_to_quit(self: Self, event: events.HashableEvent) -> bool:
        """Say whether the game may end now, for a QUIT (``SceneManager.on_quit_event`` asks).

        The default says yes, so every game quits as it always has. A scene with something to
        lose (an editor's unsaved work) says no and asks the player instead, for example with
        ``glitchygames.ui.dialogs.ConfirmationDialogScene``; it ends the run later by posting
        QUIT again (``scene_manager.quit()``) once its answer is yes. A dialog scene shown over
        another scene passes the question on to that scene.

        Args:
            event: The QUIT event.

        Returns:
            bool: True to end the run after this frame, False to keep it running.

        """
        self.log.debug('%s: agrees to quit for %s', type(self), event)
        return True

    @override
    def on_fps_event(self: Self, event: events.FpsEvent) -> None:
        """Handle FPS events.

        Args:
            event (FpsEvent): The event to handle.

        """
        # FPSEVENT is pygame.USEREVENT + 1
        # Log FPS at the specified interval to reduce log spam. The frame clock starts at 0, so
        # the first log waits one full interval of play
        current_time = clock.frame_clock_seconds()

        # Use the configured log interval instead of hardcoded 1.0 second
        log_interval_seconds = float(self.scene_manager.fps_log_interval_ms) / 1000.0
        if current_time - self._last_fps_log_time >= log_interval_seconds:
            event_fps: float = getattr(event, 'fps', 0.0)
            self.log.info('Scene "%s" (%s) FPS: %s', self.NAME, type(self), event_fps)
            self._last_fps_log_time = current_time

        self.fps = getattr(event, 'fps', 0.0)

    def load_resources(self: Self) -> None:
        """Load the scene's resources."""
        self.log.debug('Implement load_resource() in %s.', type(self))

    @override
    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Handle key down events."""
        self.log.debug('%s: On Key Down Event %s', type(self), event)

        # Check if focused sprites handle the event
        if self._handle_focused_sprite_events(event):
            return

        # Only process scene-level key events if no focused sprite handled it
        self._handle_scene_key_events(event)

    def _handle_focused_sprite_events(self, event: events.KeyEvent) -> bool:
        """Handle events for focused sprites.

        A repeat of a key whose press a sprite took (key capture) goes to that sprite, focused or
        not, as its release will: SDL's repeat of a held Escape after it ended a text box's typing
        is the box's, never the scene's own key action. A new press of the key ends any capture
        left from before (one whose release a scene's own handler took without calling
        ``on_key_up_event``'s base).

        Args:
            event: The event to handle

        Returns:
            True if a focused sprite handled the event, False otherwise

        """
        if self.scene_manager.is_key_repeat(event=event):
            capturing_sprite = self._sprite_given_key_press.get(event.key)
            if capturing_sprite is not None and capturing_sprite in self.all_sprites:
                call_sprite_handler(capturing_sprite, 'on_key_down_event', event)
                return True
        else:
            self._sprite_given_key_press.pop(event.key, None)

        # Find the currently focused sprite
        focused_sprites = [
            sprite
            for sprite in self.all_sprites
            if hasattr(sprite, 'is_active') and sprite.is_active
        ]

        if focused_sprites:
            # If we have focused sprites, only they get the events
            for sprite in focused_sprites:
                press_handler = sprite_method(sprite, 'on_key_down_event')
                if press_handler is not None:
                    # Key capture: noted before the press, which may end the sprite's focus
                    # (Escape, Tab), so the release still finds it
                    self._sprite_given_key_press[event.key] = sprite
                    press_handler(event)
                    return True  # Stop event propagation after handling

        return False

    def hand_key_release_to_pressed_sprite(self: Self, *, event: events.KeyEvent) -> bool:
        """Hand a key release to the focused sprite its press was handed to, and to no other.

        Key capture, as the mouse's pointer capture (``hand_release_to_pressed_sprites``): the
        sprite that had the focus at the press gets the release, even when the press ended its
        focus (Escape in a ``MultiLineTextBox``) or another sprite has the focus now. Each release
        goes once: the record is gone after it. A sprite no longer in ``all_sprites`` gets none; a
        release whose press no focused sprite took goes to none. A sprite that took the press but
        has no release handler (pygame's own, with only ``on_key_down_event``) is passed over
        (glitchygames/sprite_calls.py). Scene's own ``on_key_up_event`` calls it; a scene that
        overrides that and hands releases out itself need not.

        Args:
            event: The release.

        Returns:
            True when a sprite was handed it: False for none, or one without the handler.

        """
        sprite = self._sprite_given_key_press.pop(event.key, None)
        if sprite is None or sprite not in self.all_sprites:
            return False
        # Asked first: a plain pygame sprite may take key presses and have no release handler
        return call_sprite_handler(sprite, 'on_key_up_event', event)

    def forget_key_captures(self: Self) -> None:
        """Forget which sprite each held key's press was handed to (key capture).

        SceneManager calls this when the scene is left for good, as ``forget_mouse_presses``: the
        release then goes to the next scene, and no sprite of a scene that is gone gets it. A
        scene waiting behind a takeover keeps them, so a kept release reaches the sprite that took
        its press. Games never call it; it is public only because the scene manager calls it.
        """
        # Set anew, not cleared: a test double built without __init__ is left too
        self._sprite_given_key_press = weakref.WeakValueDictionary()

    def _handle_scene_key_events(self, event: events.KeyEvent) -> None:
        """Handle a key press no focused sprite took: a hook for scenes; the base does nothing.

        Q and ESC quit on their release (on_key_up_event), once per press. BUGS.md #203: Q's
        press here logged "Quit requested" and set a quit_requested flag nothing read.

        Args:
            event: The event to handle

        """

    def _start_with_no_takeover(self: Self) -> None:
        """Set up the state a takeover keeps: this scene neither takes over nor waits behind one."""
        # Taking over (PAUSES_PREVIOUS_SCENE): the scene that waits behind this one, for which
        # the input this scene is handed is kept (next_scene, keep_input_for_scene_behind)
        self._scene_behind = None
        # What a game-over screen restarts unless it was told (keep_game_class_shown_before)
        self._game_class_shown_before: type[Scene] | None = None
        # The event last looked at: one mouse release reaches a scene through several handlers
        # (the button's own and the generic one), and is kept once
        self._input_last_seen_while_taking_over: object = None
        # Waiting behind a takeover: what is kept for this scene, which
        # receive_input_kept_while_away delivers once at the hand-back
        self._waits_for_hand_back = False
        self._input_kept_while_away: list[tuple[TakeoverInputEvent, str]] = []
        # Device changes with their place among the input (_kept_arrival_order): delivered in
        # arrival order, so nothing of a device comes after its removal
        self._device_changes_kept_while_away: list[tuple[int, InputDevice, bool]] = []
        self._kept_arrival_order: dict[int, int] = {}
        self._kept_arrival_count: int = 0
        # The takeover this scene waits behind (the latest of a chain of dialogs)
        self._takeover_waited_behind: Scene | None = None
        # The kept event being delivered: the base scene's mouse handlers hand it to no sprite
        self._kept_event_being_delivered: object = None

    @property
    def next_scene(self: Self) -> Scene | None:
        """The scene to switch to at the end of this frame; None: stay (never self).

        One switch comes sooner: a takeover handing back to the scene waiting behind it does so
        as the current event ends (or the frame's next one), so the frame's later events reach
        that scene (``SceneManager.deliver_event``). A scene that asked to leave in an event gets
        none of the frame's later key and button releases, though it stays active until the
        frame's end.

        Set to a scene that takes over and hands this one back (``PAUSES_PREVIOUS_SCENE``: the
        pause screen ``pause()`` asks for, a dialog scene), it makes this scene wait behind it:
        from then on the input that scene is handed is kept for this one
        (``keep_input_for_scene_behind``), and this scene gets it once as it is handed back
        (``receive_input_kept_while_away``). A scene that took over and asks for another
        takeover (a dialog opening the next) passes the waiting scene on: the new one keeps for
        it too. Any other value is only the switch.

        A takeover and a departure (any other scene, by ``next_scene`` or ``transition_to``) asked
        for in one frame are both made, whichever came first: the takeover, then, once it has
        handed back, the departure. Of two of one kind the later is made. None, or this scene
        itself, cancels what was asked for through ``next_scene``, except the departure of a scene
        already waiting behind a takeover, as a takeover clears only the request for itself.

        Read, it is the plain change made next: the takeover if both were asked for, then, while
        this scene waits behind it, the departure. None: none, or one with a transition. A
        subclass that overrides it goes through ``super()``: the scene manager makes the changes
        this setter keeps.
        """
        for change in (self.takeover_asked_for, self.change_after_takeover):
            if change is not None and change[1] is None:
                return change[0]
        return None

    @next_scene.setter
    def next_scene(self: Self, scene: Scene | None) -> None:
        if scene is not None and scene is not self:
            asked_for_transition = (
                self.change_after_takeover is not None and self.change_after_takeover[1] is not None
            )
            # Going back to the scene behind never replaces a transition asked for
            if scene is not self._scene_behind or not asked_for_transition:
                self.ask_for_change(next_scene=scene, transition=None)
            self.wait_behind_takeover(takeover=scene)
            return
        if self.takeover_asked_for is not None and self.takeover_asked_for[1] is None:
            self.takeover_asked_for = None
        if (
            self.change_after_takeover is not None
            and self.change_after_takeover[1] is None
            and not self.waits_behind_shown_takeover
        ):
            self.change_after_takeover = None

    def ask_for_change(
        self: Self, *, next_scene: Scene | None, transition: Transition | None
    ) -> None:
        """Keep a scene change to make at the frame's end, in place of an earlier one of its kind.

        The engine's own: games never call it, but set ``next_scene`` or call ``transition_to``. It
        is public only because SceneManager calls it. A scene that takes over itself has one
        change, whatever its kind: it hands back, or is left for good.

        Args:
            next_scene: The scene to change to.
            transition: How, or None for a plain switch.

        """
        if is_takeover(scene=next_scene) and not is_takeover(scene=self):
            self.takeover_asked_for = (next_scene, transition)
        else:
            self.change_after_takeover = (next_scene, transition)
        if transition is None:
            SceneManager().note_departure_asked(scene=self, next_scene=next_scene)

    def forget_changes_asked_for(self: Self) -> None:
        """Forget both the takeover and the departure, as the scene is left for good.

        The engine's own: games never call it, but set ``next_scene = None`` to stay. It is public
        only because SceneManager calls it. A change never asked for is left as it is (the
        class's default), so forgetting nothing changes nothing (``SceneManager.begin_run`` calls
        it on every engine build, which a failed build must be able to put back: rule 7 of
        glitchygames/engine_context.py).
        """
        if self.takeover_asked_for is not None:
            self.takeover_asked_for = None
        if self.change_after_takeover is not None:
            self.change_after_takeover = None

    @property
    def change_asked_for(self: Self) -> tuple[Scene | None, Transition | None] | None:
        """The change made first: the takeover asked for, else the departure (None: stay)."""
        return self.takeover_asked_for or self.change_after_takeover

    def on_takeover_begins(self: Self) -> None:
        """A takeover (a dialog, the pause screen) was asked for over this scene: it now waits.

        Called once, as the scene starts to wait behind the takeover, however it began (the
        ``next_scene`` setter, ``switch_to_scene``, ``transition_to``): when the takeover is
        asked for, which can be before the frame's remaining events reach this scene, not when it
        becomes active. Never for an ordinary switch, nor again when the takeover hands back or
        a dialog goes back to the one under it. Nothing is called at the hand-back: a scene puts
        back what it changed for its own screen on its next input (the Bitmappy canvas hides the
        mouse cursor again at the next motion over it). Give back what the scene changed in the
        process that another scene on screen must not inherit (the mouse cursor hidden over a
        canvas): a widget restores what it changes. Nothing by default.
        """

    def wait_behind_takeover(self: Self, *, takeover: Scene) -> None:
        """Make this scene wait behind a takeover: the one registration path.

        The ``next_scene`` setter calls it, and SceneManager as it switches or transitions to a
        takeover, so a takeover however begun keeps for the scene behind it; a second call for
        the same takeover does nothing. A scene that takes over itself (a dialog opening the
        next) passes on the scene waiting behind it. Anything but a takeover
        (``PAUSES_PREVIOUS_SCENE``) is ignored. Games never call it.

        Args:
            takeover: The scene about to take over.

        """
        if takeover is self or not is_takeover(scene=takeover):
            return
        passing_on = self.takes_over_input
        scene_behind = self._scene_behind if passing_on and self._scene_behind else self
        if takeover._scene_behind is scene_behind and scene_behind._waits_for_hand_back:
            # Already its keeper: still the takeover the scene now waits behind (a dialog the
            # one over it went back to), so its hand-back is the one that delivers
            scene_behind._takeover_waited_behind = takeover
            return
        if not passing_on:
            # This scene waits: nothing is left over from an earlier takeover
            self._waits_for_hand_back = True
            self._input_kept_while_away = []
            self._device_changes_kept_while_away = []
            self._kept_arrival_order = {}
            self.on_takeover_begins()
        scene_behind._takeover_waited_behind = takeover
        takeover._scene_behind = scene_behind

    def keep_game_class_shown_before(self: Self, *, previous_scene: Scene | None) -> None:
        """Keep which game was shown before this scene, for a game-over screen to restart.

        SceneManager calls it before every ``setup()``. Games never call it; it is public only
        because the scene manager calls it.

        Args:
            previous_scene: The scene shown before this one (None: there was none).

        """
        self._game_class_shown_before = (
            previous_scene._game_class_to_restart() if previous_scene is not None else None
        )

    def _game_class_to_restart(self: Self) -> type[Scene] | None:
        """Return the game a game-over screen shown after this scene restarts.

        Private, so a game may use any name of its own.

        Returns:
            This scene's class; for a pause screen or dialog, what the scene it was opened over
            answers; for a game-over screen, the game it restarts itself (None: it knows none).

        """
        if self.PAUSES_PREVIOUS_SCENE and self._scene_behind is not None:
            return self._scene_behind._game_class_to_restart()
        return type(self)

    @property
    def takes_over_input(self: Self) -> bool:
        """Whether this scene keeps the input it is handed for a scene waiting behind it."""
        return self._scene_behind is not None and self._scene_behind._waits_for_hand_back

    def keep_input_for_scene_behind(self: Self, *, event: object) -> None:
        """Keep, for the scene waiting behind this one, what it must learn from an input event.

        SceneManager calls it with every event it hands this scene, before the scene's handler;
        it does nothing unless this scene takes over (``takes_over_input``), and looks at each
        event once (a mouse release reaches it through several handlers). Kept: the release of
        a key, mouse or gamepad button, unless only a takeover was given its press
        (``HeldPresses``) or it is a wheel notch's and the scene behind takes none
        (``WHEEL_NOTCHES_ARE_CLICKS``), and the latest value of each stick axis and hat
        (``hold_latest_control``, the playback scope's rule: glitchygames/replay/playback.py). A
        press is never kept. Games never call it; it is public only because the scene manager
        calls it.

        Args:
            event: The event handed to this scene (anything but an input event is ignored).

        """
        scene_behind = self._scene_behind
        if (
            scene_behind is None
            or not scene_behind._waits_for_hand_back
            or not isinstance(event, _TAKEOVER_INPUT_EVENT_CLASSES)
            or event is self._input_last_seen_while_taking_over
        ):
            return
        self._input_last_seen_while_taking_over = event
        if event.type in TAKEOVER_PRESS_EVENT_TYPES:
            return
        if event.type in TAKEOVER_RELEASE_EVENT_TYPES:
            is_notch_it_ignores = (
                isinstance(event, events.MouseButtonEvent)
                and event.button in MOUSE_WHEEL_BUTTONS
                and not scene_behind.WHEEL_NOTCHES_ARE_CLICKS
            )
            if not is_notch_it_ignores and not self.scene_manager.is_release_of_takeover_press(
                event=event
            ):
                scene_behind._input_kept_while_away.append((event, EXTERNAL_ORIGIN))
                scene_behind._note_arrival(event=event)
        else:
            # Function-level import, for layering (see play_recording): the one latest-value rule
            # a playback scope holds its controls by
            from glitchygames.replay.playback import hold_latest_control

            hold_latest_control(event=event, held_events=scene_behind._input_kept_while_away)
            scene_behind._note_arrival(event=event)

    def _note_arrival(self: Self, *, event: object) -> int:
        """Give what was just kept for this scene its place in arrival order.

        Returns:
            Its place (for a device change, kept with it).

        """
        self._kept_arrival_count += 1
        self._kept_arrival_order[id(event)] = self._kept_arrival_count
        return self._kept_arrival_count

    def keep_device_change_for_scene_behind(
        self: Self, *, device: InputDevice, is_added: bool
    ) -> None:
        """Keep a device's arrival or departure for the scene waiting behind this one.

        SceneManager calls it before telling this scene; it does nothing unless this scene takes
        over (``takes_over_input``). Games never call it; it is public only because the scene
        manager calls it.

        Args:
            device: The device.
            is_added: True for a device connected, False for one disconnected.

        """
        scene_behind = self._scene_behind
        if scene_behind is not None and scene_behind._waits_for_hand_back:
            arrival = scene_behind._note_arrival(event=device)
            scene_behind._device_changes_kept_while_away.append((arrival, device, is_added))

    def receive_input_kept_while_away(self: Self, *, takeover: Scene | None = None) -> None:
        """Take, once, what was kept for this scene while another took over (the hand-back).

        SceneManager calls it for ``unpause()`` before switching back, and as it hands any
        paused scene back (a dialog switches back itself), naming the takeover it leaves: only
        what that takeover kept is delivered, so after ``unpause()`` the second call finds
        nothing, even when a delivered event asked for a new takeover (which registered anew and
        keeps its own). The registration ends and what was kept is taken before anything is
        delivered. The key presses this scene recorded are forgotten first, as at any hand-back,
        so no release delivered here quits. Then this scene's handlers get each kept event and
        device change (``on_input_device_added``, ``on_input_device_removed``) in the order they
        arrived. Games never call it.

        Args:
            takeover: The takeover being left (None: whichever this scene waits behind).

        """
        if not self._waits_for_hand_back or (
            takeover is not None and takeover is not self._takeover_waited_behind
        ):
            return
        self._waits_for_hand_back = False
        self._takeover_waited_behind = None
        arrival_order = self._kept_arrival_order
        # Each kept thing's place in arrival order, and how it is delivered
        arrivals: list[tuple[int, Callable[[], None]]] = [
            (arrival_order[id(event)], functools.partial(self._receive_kept_event, event=event))
            for event, _origin in self._input_kept_while_away
        ]
        arrivals.extend(
            (
                arrival,
                functools.partial(
                    self.on_input_device_added if is_added else self.on_input_device_removed,
                    device=device,
                ),
            )
            for arrival, device, is_added in self._device_changes_kept_while_away
        )
        arrivals.sort(key=operator.itemgetter(0))
        self._device_changes_kept_while_away = []
        self._input_kept_while_away = []
        self._kept_arrival_order = {}
        self.forget_key_presses()
        for _arrival, deliver in arrivals:
            deliver()

    def _receive_kept_event(self: Self, *, event: TakeoverInputEvent) -> None:
        """Hand a kept release or control value to this scene's handler for it."""
        self._kept_event_being_delivered = event
        try:
            self._dispatch_kept_event(event=event)
        finally:
            self._kept_event_being_delivered = None

    def _dispatch_kept_event(self: Self, *, event: TakeoverInputEvent) -> None:
        """Call this scene's handler for a kept event's kind."""
        if isinstance(event, events.KeyEvent):
            self.on_key_up_event(event)
        elif isinstance(event, events.MouseButtonEvent):
            self._receive_kept_mouse_release(event=event)
        elif isinstance(event, events.JoyButtonEvent):
            self.on_joy_button_up_event(event)
        elif isinstance(event, events.ControllerButtonEvent):
            self.on_controller_button_up_event(event)
        elif isinstance(event, events.JoyAxisEvent):
            self.on_joy_axis_motion_event(event)
        elif isinstance(event, events.ControllerAxisEvent):
            self.on_controller_axis_motion_event(event)
        else:
            self.on_joy_hat_motion_event(event)

    def _receive_kept_mouse_release(self: Self, *, event: events.MouseButtonEvent) -> None:
        """Hand a kept mouse release to this scene as the mouse manager hands one over.

        The released button's own handler first, then the generic one (MouseEventManager's
        order). The base scene's button handlers do not hit-test it against this scene's
        sprites, nor hand it to the sprites its press went to (``hand_release_to_pressed_sprites``):
        where the pointer was belonged to the takeover's screen (the owner, 2026-12-13). That is
        the ruling's boundary: a scene that overrides a button-up handler
        and hit-tests by itself still does so for a kept release. No drop event either: a drag
        this scene began and the player ended over the takeover ends here as the button's
        release only. The press it ends is forgotten after it (``forget_mouse_press``).
        """
        if event.button == MOUSE_BUTTON_LEFT:
            self.on_left_mouse_button_up_event(event)
        elif event.button == MOUSE_BUTTON_WHEEL:
            self.on_middle_mouse_button_up_event(event)
        elif event.button == MOUSE_BUTTON_RIGHT:
            self.on_right_mouse_button_up_event(event)
        self.on_mouse_button_up_event(event)
        self.forget_mouse_press(button=event.button)

    @override
    def pause(self: Self) -> None:
        """Pause the current scene.

        Default implementation requests a PauseScene for the end of this frame.
        Scenes can override this method to provide custom pause behavior.

        The switch happens after this frame renders (via next_scene), not immediately: pause()
        usually runs during event processing, after sprites have moved this frame, so an
        immediate switch would freeze the previous frame's picture one frame behind the game.

        """
        from .builtin_scenes.pause_scene import PauseScene

        self.next_scene = PauseScene(options=self.options)

        self.log.info('Scene pause requested')

    def unpause(self: Self) -> None:
        """Make this paused scene active again, as it was: it is not set up again.

        The pause screen calls it on the scene it paused. This scene first gets what was kept for
        it while the pause screen was up (``receive_input_kept_while_away``): releases, the
        latest stick and hat values and device changes, never a press made there. A scene that
        must catch up with more overrides it and calls ``super().unpause()``
        (tests/test_unpause_overrides_call_super.py holds every override to that).

        Called in an event handler, as the pause screen does, it only asks: the kept input and the
        switch both come once the event is over (``SceneManager.unpause_scene``), so the code
        after this call sees neither yet. Outside an event both are done when it returns.

        """
        self.scene_manager.unpause_scene(scene=self)
        self.log.info('Scene unpaused')

    def game_over(self: Self) -> None:
        """Handle game over for the current scene.

        Default implementation switches to a GameOverScene, which restarts this scene's class.
        Called on a pause screen or a dialog, it is the game behind it that restarts; called on a
        game-over screen, the game that screen restarts.
        Scenes can override this method to provide custom game over behavior.

        """
        from .builtin_scenes.game_over_scene import GameOverScene

        # Create the game over scene
        game_over_scene = GameOverScene(options=self.options)
        game_over_scene.ended_game_class = self._game_class_to_restart()

        # Switch to the game over scene
        self.scene_manager.switch_to_scene(game_over_scene)

        self.log.info('Game over')
