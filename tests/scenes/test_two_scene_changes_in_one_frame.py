"""Two scene changes asked for in one frame: neither is lost.

The rule (docs/architecture/event_system.md, "Two scene changes in one frame";
bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md), wherever in the frame
each is asked for:

- a takeover (a pause screen, a dialog), which hands back, is shown first; the departure asked for
  in the same frame, which does not come back, is made once the scene is handed back;
- of two of the same kind the later one is made, alone;
- the scene runs no more logic between asking to leave and leaving.

``switch_to_scene`` acts at once, so what it meets is different, and has its own test here.

Real scenes run on the real SceneManager through the harness engine's frame loop, and the events are
real posted ones.
"""

import itertools
from typing import TYPE_CHECKING, Any, Self, override

import pygame
import pytest

from glitchygames.engine_context import EngineContext
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
)
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.scenes.scene import SCENE_MANAGERS_SLOT
from glitchygames.sprites import Sprite
from glitchygames.testing.keys import qwerty_scancode
from glitchygames.transitions import FadeTransition
from glitchygames.ui.dialogs import (
    ConfirmationChoice,
    ConfirmationDialogScene,
    InputConfirmationDialogScene,
)
from tests.scenes.builtin_scenes.test_pause_screen import DIALOG_SIZED_ENGINE_ARGUMENTS
from tests.world.test_frame_integration import step

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.events.base import KeyEvent

RIDE_SECONDS = 0.1
# More than every ride of a case takes
FRAMES_TO_SETTLE = 30

PLACES = ('tick', 'event', 'update')
DEPARTURES = ('next_scene', 'fade')
TAKEOVERS = ('pause', 'dialog', 'fade to a pause')
KINDS = (*DEPARTURES, *TAKEOVERS)
PLACE_PAIRS = [
    (first, second)
    for first, second in itertools.product(PLACES, PLACES)
    if PLACES.index(first) <= PLACES.index(second)
]
# Every two changes a frame can ask for, each as (kind, place), in order
TWO_CHANGES = [
    pytest.param(
        (first_kind, first_place),
        (second_kind, second_place),
        id=f'{first_kind} in {first_place}, {second_kind} in {second_place}',
    )
    for first_kind, second_kind in itertools.product(KINDS, KINDS)
    for first_place, second_place in PLACE_PAIRS
]
ASK_KEY = pygame.K_x


def key(event_type: int, code: int) -> pygame.event.Event:
    """Return a key event to post.

    Returns:
        The event.

    """
    return pygame.event.Event(
        event_type, key=code, scancode=qwerty_scancode(key=code), mod=pygame.KMOD_NONE, unicode=''
    )


class TalliedScene(Scene):
    """A scene that counts its setups, cleanups and logic frames, and ignores keys."""

    NAME = 'Counting'
    VERSION = '1.0'

    def __init__(self: Self, *, label: str = 'game', options: dict[str, Any] | None = None) -> None:
        """Start with nothing counted."""
        super().__init__(options=options)
        self.background_color = (20, 60, 90)
        self.label = label
        self.setups = 0
        self.cleanups = 0
        self.ticks = 0

    @override
    def setup(self: Self) -> None:
        """Count it."""
        super().setup()
        self.setups += 1

    @override
    def cleanup(self: Self) -> None:
        """Count it."""
        self.cleanups += 1
        super().cleanup()

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Count it."""
        super().dt_tick(dt)
        self.ticks += 1

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Ignore it."""

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Ignore it."""


class AskingGame(TalliedScene):
    """A game that runs planted code at a place of its next frame, each place's once."""

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Start with nothing planted."""
        super().__init__(options=options)
        self.player: Sprite | None = None
        self.planted: dict[str, list[Callable[[], object]]] = {}

    def plant(self: Self, *, place: str, ask: Callable[[], object]) -> None:
        """Have ``ask`` run at ``place``: 'tick', 'event', 'update', 'release' or 'cleanup'."""
        self.planted.setdefault(place, []).append(ask)

    def _reach(self: Self, place: str) -> None:
        for ask in self.planted.pop(place, []):
            ask()

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Run what was planted in the logic."""
        super().dt_tick(dt)
        self._reach('tick')

    @override
    def update(self: Self) -> None:
        """Run what was planted in the drawing."""
        super().update()
        self._reach('update')

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Run what was planted in the event handler."""
        if event.key == ASK_KEY:
            self._reach('event')

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Run what was planted in the release's handler."""
        if event.key == ASK_KEY:
            self._reach('release')

    @override
    def cleanup(self: Self) -> None:
        """Run what was planted in the cleanup."""
        super().cleanup()
        self._reach('cleanup')


class PauseMenu(AskingGame):
    """A game's own pause screen, which a test leaves as it likes."""

    PAUSES_PREVIOUS_SCENE = True


@pytest.fixture
def scene_manager(mocker, tmp_path):
    """Give each test a fresh harness SceneManager and its own save directory.

    Yields:
        GoldenTraceSceneManager: The fresh scene manager.

    """
    mocker.patch(
        'glitchygames.state.manager.get_save_directory',
        side_effect=lambda app_name: tmp_path / app_name,
    )
    yield GoldenTraceSceneManager.install()
    GoldenTraceSceneManager.uninstall()
    pygame.event.clear()


@pytest.fixture
def game(scene_manager) -> AskingGame:
    """Start the asking game and run its first frame.

    Returns:
        The game, active.

    """
    with command_line(list(DIALOG_SIZED_ENGINE_ARGUMENTS)):
        engine = GoldenTraceEngine(game=AskingGame)
    engine.install_game(scene_class=AskingGame)
    started = scene_manager.active_scene
    assert isinstance(started, AskingGame)
    step(scene_manager)
    return started


def confirmation_dialog(game: Scene) -> ConfirmationDialogScene:
    """Return a dialog over the game with one choice, which goes back to it.

    Returns:
        The dialog.

    """
    return ConfirmationDialogScene(
        game,
        title='Sure?',
        message='',
        choices=[ConfirmationChoice(label='OK', on_choose=lambda: None)],
        cancel_choice=0,
        options=game.options,
    )


def ask_for(*, game: Scene, kind: str, target: Scene) -> None:
    """Ask for one scene change, as a game does.

    Args:
        game: The scene that asks.
        kind: One of KINDS, or 'switch_to_scene'.
        target: The scene to leave for (a takeover makes its own).

    """
    if kind == 'next_scene':
        game.next_scene = target
    elif kind == 'fade':
        game.transition_to(target, FadeTransition(duration=RIDE_SECONDS))
    elif kind == 'switch_to_scene':
        game.scene_manager.switch_to_scene(target)
    elif kind == 'pause':
        game.pause()
    elif kind == 'dialog':
        game.next_scene = confirmation_dialog(game)
    else:
        game.transition_to(PauseScene(options=game.options), FadeTransition(duration=RIDE_SECONDS))


def shown_name(scene: Scene | None) -> str:
    """Return what a scene on screen is called in these tests.

    Returns:
        A counting scene's label, else 'pause' or 'dialog'.

    """
    if isinstance(scene, TalliedScene):
        return scene.label
    return 'pause' if isinstance(scene, PauseScene) else 'dialog'


def press_and_release() -> tuple[pygame.event.Event, ...]:
    """Return the asking key's press and release.

    Returns:
        The events to post.

    """
    return (key(pygame.KEYDOWN, ASK_KEY), key(pygame.KEYUP, ASK_KEY))


def shown_until_settled(
    scene_manager: GoldenTraceSceneManager,
    *,
    posted: tuple[pygame.event.Event, ...] | None = None,
    arrived_by_transition: list[str] | None = None,
) -> list[str]:
    """Run the asking frame and all that follow, closing each takeover with SPACE.

    Args:
        scene_manager: The running scene manager.
        posted: What the first frame gets, or None for the asking key's press and release.
        arrived_by_transition: Gets the name of each scene a transition led to, if given.

    Returns:
        The scenes shown, in order, from the game that asked.

    """
    shown = [shown_name(scene_manager.active_scene)]
    frames_up = 0
    posted = press_and_release() if posted is None else posted
    last_transition = scene_manager._active_transition
    for _ in range(FRAMES_TO_SETTLE):
        step(scene_manager, *posted)
        posted = ()
        scene = scene_manager.active_scene
        transition = scene_manager._active_transition
        if transition is not None and transition is not last_transition:
            last_transition = transition
            if arrived_by_transition is not None:
                arrived_by_transition.append(shown_name(scene))
        name = shown_name(scene)
        if name != shown[-1]:
            shown.append(name)
            frames_up = 0
        # Once any ride to it is over (a ride drops presses)
        if name in {'pause', 'dialog'} and scene_manager._active_transition is None:
            frames_up += 1
            if frames_up == 2:
                posted = (key(pygame.KEYDOWN, pygame.K_SPACE), key(pygame.KEYUP, pygame.K_SPACE))
    return shown


class TestTwoChangesAskedForInOneFrame:
    """The invariant, over every kind, order and place."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('earlier', 'later'), TWO_CHANGES)
    def test_a_takeover_is_shown_then_the_departure_is_made(
        self, scene_manager, game, earlier, later
    ):
        """One takeover at most, then one departure at most: the later of each."""
        first = TalliedScene(label='first', options=game.options)
        second = TalliedScene(label='second', options=game.options)
        asked = [(earlier[0], first), (later[0], second)]
        for (_kind, place), (kind, target) in zip((earlier, later), asked, strict=True):
            game.plant(
                place=place,
                ask=lambda kind=kind, target=target: ask_for(game=game, kind=kind, target=target),
            )
        ticks_before = game.ticks
        takeovers = [kind for kind, _target in asked if kind in TAKEOVERS]
        departures = [target for kind, target in asked if kind in DEPARTURES]
        expected = ['game']
        if takeovers:
            expected.append('dialog' if takeovers[-1] == 'dialog' else 'pause')
        if departures:
            expected.append(departures[-1].label)
        else:
            expected.append('game')
        expected_transitions = ['pause'] if takeovers[-1:] == ['fade to a pause'] else []
        if [kind for kind, _target in asked if kind in DEPARTURES][-1:] == ['fade']:
            expected_transitions.append(departures[-1].label)
        transitions: list[str] = []

        shown = shown_until_settled(scene_manager, arrived_by_transition=transitions)

        assert transitions == expected_transitions

        # A game handed back and left in one frame is shown for that frame only, by its event
        handed_back = ['game'] if takeovers and departures and shown[2:3] == ['game'] else []
        assert shown == expected[:2] + handed_back + expected[2:]
        if departures:
            assert game.ticks == ticks_before + 1
            assert game.cleanups == 1
            assert departures[-1].setups == 1
            assert departures[-1].cleanups == 0
        else:
            assert game.setups == 1
            assert game.cleanups == 0
        for replaced in {first, second} - set(departures[-1:]):
            assert replaced.setups == 0

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('first_place', 'second_place'), PLACE_PAIRS)
    @pytest.mark.parametrize('first_kind', KINDS)
    def test_a_direct_switch_is_made_at_once_and_alone(
        self, scene_manager, game, first_kind, first_place, second_place
    ):
        """``switch_to_scene`` leaves the game there and then, so it drops a pause too.

        The documented limit (plans/future-work.md): a takeover asked for earlier in the frame is
        lost. A departure asked for earlier is replaced, as the later one wins.
        """
        first = TalliedScene(label='first', options=game.options)
        second = TalliedScene(label='second', options=game.options)
        game.plant(place=first_place, ask=lambda: ask_for(game=game, kind=first_kind, target=first))
        game.plant(
            place=second_place,
            ask=lambda: ask_for(game=game, kind='switch_to_scene', target=second),
        )

        assert shown_until_settled(scene_manager) == ['game', 'second']
        assert (first.setups, second.setups, game.cleanups) == (0, 1, 1)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('second_kind', KINDS)
    def test_what_a_handler_asks_for_after_a_direct_switch_is_lost(
        self, scene_manager, game, second_kind
    ):
        """The other documented limit: the switch is made as the event ends, and drops the rest."""
        first = TalliedScene(label='first', options=game.options)
        second = TalliedScene(label='second', options=game.options)
        game.plant(
            place='event', ask=lambda: ask_for(game=game, kind='switch_to_scene', target=first)
        )
        game.plant(place='event', ask=lambda: ask_for(game=game, kind=second_kind, target=second))

        assert shown_until_settled(scene_manager) == ['game', 'first']
        assert second.setups == 0

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kinds', list(itertools.product(KINDS, repeat=3)), ids=', '.join)
    def test_three_changes_keep_the_last_of_each(self, scene_manager, game, kinds):
        """The last takeover, then the last departure, however they are mixed."""
        targets = [
            TalliedScene(label=label, options=game.options)
            for label in ('first', 'second', 'third')
        ]
        for kind, target in zip(kinds, targets, strict=True):
            game.plant(
                place='tick',
                ask=lambda kind=kind, target=target: ask_for(game=game, kind=kind, target=target),
            )
        takeovers = [kind for kind in kinds if kind in TAKEOVERS]
        departures = [
            target.label for kind, target in zip(kinds, targets, strict=True) if kind in DEPARTURES
        ]
        expected = ['dialog' if kind == 'dialog' else 'pause' for kind in takeovers[-1:]]
        expected += departures[-1:]
        expected_transitions = ['pause'] if takeovers[-1:] == ['fade to a pause'] else []
        if [kind for kind in kinds if kind in DEPARTURES][-1:] == ['fade']:
            expected_transitions.append(departures[-1])
        transitions: list[str] = []

        shown = shown_until_settled(scene_manager, arrived_by_transition=transitions)

        assert transitions == expected_transitions

        assert [name for name in shown if name != 'game'] == expected


class TestSettingNextSceneBack:
    """``next_scene = None`` (or the scene itself) means "stay"."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('names_itself', [False, True])
    @pytest.mark.parametrize('kinds', [('next_scene', 'pause'), ('pause', 'next_scene')])
    def test_it_cancels_the_pause_and_the_departure(self, scene_manager, game, kinds, names_itself):
        """Asked for in the same frame, after both: the game plays on."""
        target = TalliedScene(label='target', options=game.options)
        for kind in kinds:
            ask_for(game=game, kind=kind, target=target)
        game.next_scene = game if names_itself else None

        assert game.next_scene is None
        assert shown_until_settled(scene_manager) == ['game']
        assert target.setups == 0

    @pytest.mark.draws_frames
    def test_it_cancels_only_the_pause_where_a_ride_was_asked_for(self, scene_manager, game):
        """It never cancelled a transition, and still does not."""
        target = TalliedScene(label='target', options=game.options)
        ask_for(game=game, kind='fade', target=target)
        game.pause()
        game.next_scene = None

        assert shown_until_settled(scene_manager) == ['game', 'target']

    @pytest.mark.draws_frames
    def test_it_does_not_cancel_a_fade_to_a_pause(self, scene_manager, game):
        """A transition is never cancelled, to a takeover either."""
        ask_for(game=game, kind='fade to a pause', target=game)
        game.next_scene = None

        assert shown_until_settled(scene_manager) == ['game', 'pause', 'game']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', DEPARTURES)
    def test_a_screen_that_sets_it_back_as_it_closes_cancels_nothing(
        self, scene_manager, game, kind
    ):
        """Pause screens and dialogs clear the scene below's request for them: only that."""
        target = TalliedScene(label='target', options=game.options)
        ask_for(game=game, kind=kind, target=target)
        menu = PauseMenu(options=game.options)
        menu.label = 'menu'
        game.next_scene = menu
        step(scene_manager)
        assert scene_manager.active_scene is menu

        game.next_scene = None
        menu.next_scene = game

        assert shown_until_settled(scene_manager)[-1] == 'target'


def _unpause(*, menu: PauseMenu, game: AskingGame) -> None:
    game.unpause()


def _hand_back_by_next_scene(*, menu: PauseMenu, game: AskingGame) -> None:
    menu.next_scene = game


def _hand_back_by_a_ride(*, menu: PauseMenu, game: AskingGame) -> None:
    menu.transition_to(game, FadeTransition(duration=RIDE_SECONDS))


class TestWhileAChangeWaits:
    """A game waits behind a takeover with a departure of its own still to make."""

    @pytest.fixture(params=DEPARTURES)
    def target(self, request, game) -> TalliedScene:
        """Have the game ask for a departure of each kind.

        Returns:
            The scene it leaves for.

        """
        target = TalliedScene(label='target', options=game.options)
        ask_for(game=game, kind=request.param, target=target)
        return target

    @pytest.fixture
    def menu(self, scene_manager, game, target) -> PauseMenu:
        """Open a pause menu in the frame the departure was asked for in.

        Returns:
            The menu, active.

        """
        menu = PauseMenu(options=game.options)
        menu.label = 'menu'
        game.next_scene = menu
        step(scene_manager, frames=3)
        assert scene_manager.active_scene is menu
        assert target.setups == 0
        return menu

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('menu')
    def test_none_from_another_engine_context_cancels_nothing(self, scene_manager, target):
        """The scene itself knows that it waits: no other game's scene manager is asked or made."""
        game = scene_manager._paused_scene
        departure = game.change_after_takeover
        other = EngineContext(name='other')

        with other.active():
            game.next_scene = None

        assert other.value(slot=SCENE_MANAGERS_SLOT) == {}
        assert departure is not None
        assert departure[0] is target
        assert game.change_after_takeover == departure

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'hand_back', [_unpause, _hand_back_by_next_scene, _hand_back_by_a_ride]
    )
    @pytest.mark.parametrize('place', PLACES)
    def test_the_game_leaves_with_no_more_logic_however_it_is_handed_back(
        self, scene_manager, target, menu, place, hand_back
    ):
        """PaddleSlap would save its score again in one more logic frame."""
        game = scene_manager._paused_scene
        ticks = game.ticks
        menu.plant(place=place, ask=lambda: hand_back(menu=menu, game=game))

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is target
        assert game.ticks == ticks
        assert (game.setups, game.cleanups) == (1, 1)
        assert (menu.setups, menu.cleanups) == (1, 1)
        assert (target.setups, target.cleanups) == (1, 0)

    @pytest.mark.draws_frames
    def test_it_waits_through_a_dialog_opened_from_the_menu(
        self, scene_manager, game, target, menu
    ):
        """The menu opens a dialog, the dialog goes back to the menu, the menu to the game."""
        menu.next_scene = InputConfirmationDialogScene(menu, options=game.options)
        step(scene_manager, frames=2)
        dialog = scene_manager.active_scene
        assert isinstance(dialog, InputConfirmationDialogScene)
        dialog.dismiss()
        step(scene_manager, frames=2)
        assert scene_manager.active_scene is menu
        menu.next_scene = game

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is target

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', DEPARTURES)
    def test_the_menu_leaving_for_another_scene_drops_it(
        self, scene_manager, game, target, menu, kind
    ):
        """A "Quit to title": the game behind is left for good, and its change with it."""
        title = TalliedScene(label='title', options=game.options)
        ask_for(game=menu, kind=kind, target=title)

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is title
        assert target.setups == 0
        assert game.cleanups == 1
        assert game.change_after_takeover is None

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', [*DEPARTURES, 'switch_to_scene'])
    def test_a_later_change_asked_for_with_the_resume_wins(
        self, scene_manager, game, target, menu, kind
    ):
        """The menu resumes the game, then sends it to the title (a "Give up")."""
        title = TalliedScene(label='title', options=game.options)
        game.unpause()
        ask_for(game=game, kind=kind, target=title)

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is title
        assert target.setups == 0
        assert game.cleanups == 1

    @pytest.mark.draws_frames
    def test_a_later_change_set_on_the_waiting_game_wins(self, scene_manager, game, target, menu):
        """The menu gives the game another scene to go to, then resumes it."""
        title = TalliedScene(label='title', options=game.options)
        game.next_scene = title
        menu.next_scene = game

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is title
        assert target.setups == 0

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('ending', ['quit', 'stop', 'window close'])
    def test_the_run_ending_on_the_menu_drops_it(self, scene_manager, game, target, menu, ending):
        """The player quits from the pause screen: the run ends, and the change is never made."""
        if ending == 'quit':
            scene_manager.quit()
            step(scene_manager)
        elif ending == 'stop':
            # Between frames: the run ends at once
            scene_manager.stop()
        else:
            step(scene_manager, pygame.event.Event(pygame.QUIT))
        if ending != 'stop':
            assert scene_manager.should_run_frames() is False
            scene_manager.end_frames()

        assert scene_manager.active_scene is None
        assert target.setups == 0
        assert (game.cleanups, menu.cleanups) == (1, 1)
        assert game.change_after_takeover is None
        assert scene_manager._pending_transition is None

    @pytest.mark.draws_frames
    def test_a_kept_release_that_pauses_again_is_answered_first(
        self, scene_manager, game, target, menu
    ):
        """PaddleSlap pauses as SPACE is let go: the second pause shows, then the game leaves."""
        # Held since before the pause, as far as the menu knows
        game.plant(place='release', ask=game.pause)
        step(scene_manager, key(pygame.KEYUP, ASK_KEY))
        game.unpause()
        step(scene_manager)
        assert isinstance(scene_manager.active_scene, PauseScene)
        assert target.setups == 0

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is target

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', DEPARTURES)
    def test_a_kept_release_that_leaves_elsewhere_wins(
        self, scene_manager, game, target, menu, kind
    ):
        """What the game asks for as it is handed back is the later change."""
        title = TalliedScene(label='title', options=game.options)
        game.plant(place='release', ask=lambda: ask_for(game=game, kind=kind, target=title))
        step(scene_manager, key(pygame.KEYUP, ASK_KEY))
        menu.next_scene = game

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is title
        assert target.setups == 0

    @pytest.mark.draws_frames
    def test_a_scene_shown_again_later_does_not_leave_for_it(
        self, scene_manager, game, target, menu
    ):
        """The same game instance, left for the title and come back to, plays."""
        title = TalliedScene(label='title', options=game.options)
        menu.next_scene = title
        step(scene_manager, frames=2)
        title.next_scene = game

        shown_until_settled(scene_manager)

        assert scene_manager.active_scene is game
        assert target.setups == 0


class TestTheRunEndingInTheSameFrame:
    """A stop, a quit or a window close beside a pause and a departure."""

    @pytest.mark.draws_frames
    @pytest.mark.black_frame_expected(
        reason='the pause screen is set up on a black screen as the run ends, and never drawn'
    )
    @pytest.mark.parametrize('kind', DEPARTURES)
    @pytest.mark.parametrize('ending', ['stop in the tick', 'stop in a handler', 'window close'])
    def test_the_run_ends_with_the_departure_never_made(self, scene_manager, game, kind, ending):
        """The frame is finished, then every scene that was set up is cleaned up once."""
        target = TalliedScene(label='target', options=game.options)
        game.plant(place='tick', ask=lambda: ask_for(game=game, kind=kind, target=target))
        game.plant(place='event', ask=game.pause)
        if ending != 'window close':
            place = 'tick' if ending == 'stop in the tick' else 'event'
            game.plant(place=place, ask=scene_manager.stop)
        posted = [key(pygame.KEYDOWN, ASK_KEY)]
        if ending == 'window close':
            posted.append(pygame.event.Event(pygame.QUIT))

        step(scene_manager, *posted)

        assert scene_manager.should_run_frames() is False
        scene_manager.end_frames()
        assert scene_manager.active_scene is None
        assert target.setups == 0
        assert game.cleanups == 1


class LaterScene(TalliedScene):
    """The scene an arriving scene goes on to."""


class ArrivingScene(AskingGame):
    """A scene that asks to go on as it arrives: in its ``setup()``, first tick or on a release."""

    def __init__(
        self: Self, *, options: dict[str, Any], ask_in: str, kind: str, target: Scene
    ) -> None:
        """Plant the request."""
        super().__init__(options=options)
        self.label = 'arriving'
        self.plant(place=ask_in, ask=lambda: ask_for(game=self, kind=kind, target=target))

    @override
    def setup(self: Self) -> None:
        """Run what was planted in the setup."""
        super().setup()
        self._reach('setup')


class TestAChangeAskedForOnArrival:
    """A scene may ask to go on as it arrives, however it arrives."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', [*DEPARTURES, 'pause', 'fade to a pause'])
    @pytest.mark.parametrize('ask_in', ['setup', 'tick', 'release'])
    @pytest.mark.parametrize('arrive_by', [*DEPARTURES, 'switch_to_scene'])
    def test_it_is_made(self, scene_manager, game, arrive_by, ask_in, kind):
        """A title fades to an intro whose ``setup()`` fades on to the level: the level comes.

        The key is pressed before the arrival: a transition drops a press made while it plays, so
        nothing that follows from one belongs here.
        """
        target = LaterScene(label='later', options=game.options)
        arriving = ArrivingScene(options=game.options, ask_in=ask_in, kind=kind, target=target)
        game.plant(place='tick', ask=lambda: ask_for(game=game, kind=arrive_by, target=arriving))

        step(scene_manager, key(pygame.KEYDOWN, ASK_KEY))
        # Switched to inside that frame, the arriving scene can be gone again by its end
        shown = shown_until_settled(scene_manager, posted=(key(pygame.KEYUP, ASK_KEY),))

        asked_for_pause = kind in TAKEOVERS
        assert [name for name in shown if name != 'arriving'] == (
            ['pause'] if asked_for_pause else ['later']
        )
        assert scene_manager.active_scene is (arriving if asked_for_pause else target)
        assert (arriving.setups, arriving.cleanups) == (1, 0 if asked_for_pause else 1)
        assert game.cleanups == 1

    @pytest.mark.draws_frames
    def test_a_later_plain_change_replaces_the_fade_asked_for_in_setup(self, scene_manager, game):
        """During the ride in, the arriving scene changes its mind: the later one is made."""
        faded_to = LaterScene(label='faded to', options=game.options)
        chosen = LaterScene(label='chosen', options=game.options)
        arriving = ArrivingScene(options=game.options, ask_in='setup', kind='fade', target=faded_to)
        arriving.plant(
            place='release', ask=lambda: ask_for(game=arriving, kind='next_scene', target=chosen)
        )
        ask_for(game=game, kind='fade', target=arriving)
        step(scene_manager, key(pygame.KEYDOWN, ASK_KEY))

        release = (key(pygame.KEYUP, ASK_KEY),)
        assert shown_until_settled(scene_manager, posted=release) == ['arriving', 'chosen']
        assert faded_to.setups == 0

    @pytest.mark.draws_frames
    def test_a_constructor_asking_to_go_on_leaves_the_fade_to_it_alone(self, scene_manager, game):
        """``next_scene`` set on a scene not shown yet says nothing about the game on screen."""
        later = LaterScene(label='later', options=game.options)
        arriving = TalliedScene(label='arriving', options=game.options)
        ask_for(game=game, kind='fade', target=arriving)
        arriving.next_scene = later

        assert shown_until_settled(scene_manager) == ['game', 'arriving', 'later']

    @pytest.mark.draws_frames
    def test_a_fade_a_constructor_asks_for_is_the_new_scenes(self, scene_manager, game):
        """A scene that fades on from its ``__init__`` is shown first, then fades."""
        later = LaterScene(label='later', options=game.options)
        arriving = TalliedScene(label='arriving', options=game.options)
        ask_for(game=arriving, kind='fade', target=later)
        ask_for(game=game, kind='next_scene', target=arriving)

        assert shown_until_settled(scene_manager) == ['game', 'arriving', 'later']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('left_by', 'place'), [('fade', 'update'), ('fade', 'cleanup'), ('next_scene', 'cleanup')]
    )
    def test_a_scene_being_left_sends_the_next_one_nowhere(
        self, scene_manager, game, left_by, place
    ):
        """What it asks for while it is being left (its picture, its cleanup) dies with it."""
        target = TalliedScene(label='target', options=game.options)
        stray = TalliedScene(label='stray', options=game.options)
        ask_for(game=game, kind=left_by, target=target)

        def ask_as_it_is_left() -> None:
            ask_for(game=game, kind='fade', target=stray)

        if place == 'cleanup':
            game.plant(place='cleanup', ask=ask_as_it_is_left)
        else:
            # A game with a player is drawn once more, without it, for the ride's picture: that
            # drawing asks, not the frame's own
            game.player = Sprite(x=0, y=0, width=20, height=20, groups=game.all_sprites)
            game.plant(
                place='update', ask=lambda: game.plant(place='update', ask=ask_as_it_is_left)
            )

        assert shown_until_settled(scene_manager) == ['game', 'target']
        assert game.planted == {}
        assert stray.setups == 0


class NextSceneReportingGame(AskingGame):
    """A game whose own ``next_scene`` wraps the engine's, to report each change it asks for."""

    @property
    @override
    def next_scene(self: Self) -> Scene | None:
        """The engine's."""
        return super().next_scene

    @next_scene.setter
    def next_scene(self: Self, scene: Scene | None) -> None:
        self.reported = [*getattr(self, 'reported', []), shown_name(scene)]
        Scene.next_scene.__set__(self, scene)


class WaitNotingGame(AskingGame):
    """Counts how often it is told that it waits."""

    waits_begun = 0

    @override
    def on_takeover_begins(self: Self) -> None:
        """Count it."""
        super().on_takeover_begins()
        self.waits_begun += 1


class TestWhoHoldsTheRequest:
    """Each scene holds what it asked for, and ``next_scene`` reads it back."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', ['pause', 'dialog'])
    def test_a_game_waits_from_the_moment_it_asks_for_a_takeover(self, scene_manager, game, kind):
        """``on_takeover_begins`` is called there, not at the frame's end, and once."""
        noting = WaitNotingGame(options=game.options)
        scene_manager.switch_to_scene(noting)
        ask_for(game=noting, kind=kind, target=noting)
        assert noting.waits_begun == 1

        step(scene_manager, frames=2)

        assert shown_name(scene_manager.active_scene) == kind
        assert noting.waits_begun == 1

    @pytest.mark.draws_frames
    def test_the_first_scene_takes_over_a_transition_no_scene_held(self, scene_manager, game):
        """Asked for before the first scene was shown, it waits for that scene's pause too."""
        target = TalliedScene(label='target', options=game.options)
        scene_manager.end_frames()
        scene_manager.begin_run()
        scene_manager.request_transition(target, FadeTransition(duration=RIDE_SECONDS))
        first = AskingGame(options=game.options)
        first.label = 'first'
        first.plant(place='tick', ask=first.pause)
        scene_manager.switch_to_scene(first)

        shown = shown_until_settled(scene_manager)

        assert [name for name in shown if name != 'first'] == ['pause', 'target']
        assert (first.setups, first.cleanups) == (1, 1)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('left_for_the_title', [False, True])
    def test_none_cancels_a_departure_again_once_the_pause_is_over(
        self, scene_manager, game, left_for_the_title
    ):
        """Handed back, or left for the title from the menu and shown again."""
        title = TalliedScene(label='title', options=game.options)
        target = TalliedScene(label='target', options=game.options)
        menu = PauseMenu(options=game.options)
        game.next_scene = menu
        step(scene_manager, frames=2)
        assert scene_manager.active_scene is menu
        if left_for_the_title:
            menu.next_scene = title
            step(scene_manager, frames=2)
            assert scene_manager.active_scene is title
            title.next_scene = game
        else:
            menu.next_scene = game
        step(scene_manager, frames=2)
        assert scene_manager.active_scene is game

        game.next_scene = target
        game.next_scene = None
        step(scene_manager, frames=2)

        assert scene_manager.active_scene is game
        assert target.setups == 0

    @pytest.mark.draws_frames
    def test_the_first_scene_takes_over_a_ride_to_a_pause_as_its_takeover(
        self, scene_manager, game
    ):
        """A departure it asks for does not replace the pause, but follows it."""
        target = TalliedScene(label='target', options=game.options)
        scene_manager.end_frames()
        scene_manager.begin_run()
        scene_manager.request_transition(
            PauseScene(options=game.options), FadeTransition(duration=RIDE_SECONDS)
        )
        first = TalliedScene(label='first', options=game.options)
        scene_manager.switch_to_scene(first)
        first.next_scene = target

        shown = shown_until_settled(scene_manager)

        assert [name for name in shown if name != 'first'] == ['pause', 'target']

    @pytest.mark.draws_frames
    def test_the_first_scene_can_replace_the_transition_it_took_over(self, scene_manager, game):
        """Its plain switch is the later request: no transition is pending any more."""
        other = TalliedScene(label='other', options=game.options)
        scene_manager.end_frames()
        scene_manager.begin_run()
        scene_manager.request_transition(game, FadeTransition(duration=RIDE_SECONDS))
        first = TalliedScene(label='first', options=game.options)
        scene_manager.switch_to_scene(first)
        assert scene_manager._pending_transition is not None

        first.next_scene = other

        assert scene_manager._pending_transition is None
        assert shown_until_settled(scene_manager)[-1] == 'other'

    @pytest.mark.draws_frames
    def test_the_transition_being_started_is_the_pending_one(self, scene_manager, game):
        """Also once the arriving scene has asked for another: recorders tell its frame by it."""
        arriving = AskingGame(options=game.options)
        later = LaterScene(label='later', options=game.options)
        pending: list[Scene | None] = []

        def ask_and_look() -> None:
            ask_for(game=arriving, kind='fade', target=later)
            started = scene_manager._pending_transition
            pending.append(started[0] if started is not None else None)

        arriving.plant(place='tick', ask=ask_and_look)
        ask_for(game=game, kind='fade', target=arriving)
        step(scene_manager)

        assert pending == [arriving]
        assert shown_until_settled(scene_manager) == ['game', 'later']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', DEPARTURES)
    def test_a_takeover_makes_its_last_request_alone(self, scene_manager, game, kind):
        """A menu that opens a dialog, then thinks better of it, is left: no dialog shows."""
        title = TalliedScene(label='title', options=game.options)
        menu = PauseMenu(options=game.options)
        menu.label = 'menu'
        game.next_scene = menu
        step(scene_manager)
        menu.plant(place='tick', ask=lambda: ask_for(game=menu, kind='dialog', target=title))
        menu.plant(place='tick', ask=lambda: ask_for(game=menu, kind=kind, target=title))

        assert shown_until_settled(scene_manager) == ['menu', 'title']

    @pytest.mark.draws_frames
    def test_a_pause_dropped_by_a_direct_switch_is_not_made_on_return(self, scene_manager, game):
        """The game, left for the title in the frame it paused, plays when it is shown again."""
        title = TalliedScene(label='title', options=game.options)
        game.pause()
        scene_manager.switch_to_scene(title)
        step(scene_manager)
        title.next_scene = game

        assert shown_until_settled(scene_manager) == ['title', 'game']

    @pytest.mark.draws_frames
    def test_a_release_that_pauses_a_game_handed_back_lets_it_draw_first(self, scene_manager, game):
        """With nothing waiting, the game runs a frame, so the pause shows a fresh picture."""
        menu = PauseMenu(options=game.options)
        game.next_scene = menu
        step(scene_manager)
        game.plant(place='release', ask=game.pause)
        step(scene_manager, key(pygame.KEYUP, ASK_KEY))
        ticks = game.ticks
        menu.plant(place='update', ask=lambda: _hand_back_by_next_scene(menu=menu, game=game))
        step(scene_manager)
        assert scene_manager.active_scene is game

        step(scene_manager)

        assert isinstance(scene_manager.active_scene, PauseScene)
        assert game.ticks == ticks + 1
        # Draw the pause screen: the switch left the screen black
        step(scene_manager)

    @pytest.mark.draws_frames
    def test_a_transition_to_something_that_is_no_scene_is_refused(self, game, mocker):
        """Where it is asked for, not at the frame's end."""
        with pytest.raises(TypeError, match='must be a Scene or None, not Mock'):
            game.transition_to(mocker.Mock(), FadeTransition(duration=RIDE_SECONDS))

        assert game.change_asked_for is None

    @pytest.mark.draws_frames
    def test_a_new_run_forgets_a_transition_no_scene_held(self, scene_manager, game):
        """Asked for after a run ended, it is not the next run's."""
        stray = TalliedScene(label='stray', options=game.options)
        scene_manager.end_frames()
        scene_manager.request_transition(stray, FadeTransition(duration=RIDE_SECONDS))
        scene_manager.begin_run()
        scene_manager.switch_to_scene(TalliedScene(label='first', options=game.options))

        assert shown_until_settled(scene_manager) == ['first']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kinds', [('next_scene', 'pause'), ('pause', 'next_scene')])
    def test_next_scene_reads_as_the_plain_change_made_next(self, scene_manager, game, kinds):
        """The pause until it is shown, then, while the game waits behind it, the departure."""
        target = TalliedScene(label='target', options=game.options)
        for kind in kinds:
            ask_for(game=game, kind=kind, target=target)
        assert isinstance(game.next_scene, PauseScene)

        step(scene_manager)

        assert isinstance(scene_manager.active_scene, PauseScene)
        assert game.next_scene is target
        # Draw the pause screen: the switch left the screen black
        step(scene_manager)

    @pytest.mark.draws_frames
    def test_next_scene_says_nothing_of_a_transition(self, game):
        """As ever: a game that fades reads None."""
        ask_for(game=game, kind='fade', target=TalliedScene(label='target', options=game.options))

        assert game.next_scene is None

    @pytest.mark.draws_frames
    def test_a_fade_the_menu_asks_the_waiting_game_for_is_the_menus(self, scene_manager, game):
        """A "Quit to title" that calls the game's ``transition_to``: it is not kept waiting."""
        title = TalliedScene(label='title', options=game.options)
        menu = PauseMenu(options=game.options)
        menu.label = 'menu'
        game.next_scene = menu
        step(scene_manager)
        menu.plant(place='tick', ask=lambda: ask_for(game=game, kind='fade', target=title))

        assert shown_until_settled(scene_manager) == ['menu', 'title']
        assert (game.cleanups, menu.cleanups) == (1, 1)

    @pytest.mark.draws_frames
    def test_a_fade_the_first_scene_is_constructed_with_is_made(self, scene_manager, game):
        """Asked for with no scene on screen yet, through the scene or through the manager."""
        target = TalliedScene(label='target', options=game.options)
        scene_manager.end_frames()
        scene_manager.begin_run()
        scene_manager.request_transition(target, FadeTransition(duration=RIDE_SECONDS))
        first = TalliedScene(label='first', options=game.options)
        scene_manager.switch_to_scene(first)

        assert shown_until_settled(scene_manager) == ['first', 'target']
        assert (first.setups, first.cleanups) == (1, 1)

    @pytest.mark.draws_frames
    def test_a_games_own_next_scene_property_keeps_both(self, scene_manager, game):
        """A subclass that overrides it goes through ``super()``, and loses nothing."""
        reporting = NextSceneReportingGame(options=game.options)
        scene_manager.switch_to_scene(reporting)
        target = TalliedScene(label='target', options=game.options)
        reporting.next_scene = target
        reporting.pause()

        assert reporting.reported == ['target', 'pause']
        shown = shown_until_settled(scene_manager)
        assert [name for name in shown if name != 'game'] == ['pause', 'target']


class TestASceneBuiltWithoutItsConstructor:
    """A test double made with ``__new__`` can ask for a change, take it back and be left."""

    @pytest.fixture
    def bare_scene(self, game) -> Scene:
        """Build a scene whose ``__init__`` never ran.

        Returns:
            The scene.

        """
        return Scene.__new__(Scene)

    @pytest.mark.draws_frames
    def test_it_asks_for_nothing_until_told(self, game, bare_scene):
        """``next_scene`` reads None, and can be set to None and to a scene."""
        assert bare_scene.next_scene is None
        bare_scene.next_scene = None
        bare_scene.next_scene = game

        assert bare_scene.next_scene is game

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kinds', [['next_scene'], ['dialog'], ['next_scene', 'dialog']])
    def test_it_can_take_back_what_it_asked_for(self, game, bare_scene, kinds):
        """None after a scene, a takeover or both: it stays."""
        for kind in kinds:
            bare_scene.next_scene = game if kind == 'next_scene' else confirmation_dialog(game)
            assert bare_scene.next_scene is not None
        bare_scene.next_scene = None

        assert bare_scene.next_scene is None
        assert bare_scene.change_asked_for is None

    @pytest.mark.draws_frames
    def test_it_can_ask_for_a_transition(self, game, bare_scene):
        """Held by the scene, as any scene's."""
        ride = FadeTransition(duration=RIDE_SECONDS)
        bare_scene.transition_to(game, ride)

        assert bare_scene.change_asked_for == (game, ride)

    @pytest.mark.draws_frames
    def test_leaving_it_forgets_what_it_asked_for(self, scene_manager, game, bare_scene, mocker):
        """The scene manager cleans it up and clears the request."""
        mocker.patch.object(bare_scene, 'cleanup')
        bare_scene.next_scene = game

        scene_manager._clean_up(scene=bare_scene)

        assert bare_scene.next_scene is None
