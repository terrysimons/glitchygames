"""A real engine, a real scene and a real WebSocket: what AI does to a run, and what it can't.

The fake service is the one ``tests/test_ai_link.py`` uses, on a real local port, so everything but
the models is real. The install points at a real control script, never the machine's own service.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, ClassVar, Self, override

import pygame
import pytest
from websockets.sync.server import serve

from glitchygames import ai_link, feature_flags
from glitchygames.ai_console import AiConsole
from glitchygames.ai_host import AiHostSources
from glitchygames.ai_link import (
    INSTALL_ROOT_ENVIRONMENT_VARIABLE,
    AiLink,
    LinkState,
    ServiceLocations,
)
from glitchygames.checks import required
from glitchygames.engine import ExitCode, GameEngine
from glitchygames.host import HostSources
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import command_line
from glitchygames.scenes import Scene, SceneManager
from glitchygames.testing.keys import qwerty_scancode
from tests.ai_service_stand_in import install
from tests.replay.replay_helpers import rewrite_recording
from tests.test_ai_link import (
    KEY_PRESS,
    FakeService,
    make_stop_wait_a_hang_backstop,
    refuse_every_connection_at_once,
)
from tests.wait_for_work import WAIT_SECONDS

# These runs can't be --headless, which turns AI off, so on the dummy driver SCALED asks for a
# renderer it doesn't have (BUGS.md #178 item 32). Expected here, and harmless to what's tested
pytestmark = [
    pytest.mark.filterwarnings('ignore:no fast renderer available'),
    # Every install here runs its control script, on Windows too (tests/ai_service_stand_in.py)
    pytest.mark.usefixtures('stand_in_ai_control_scripts'),
]

# The discard port: nothing answers there
NOTHING_LISTENING_URL = 'ws://127.0.0.1:9/v1/session'
ARGUMENTS = ['--windowed', '--resolution', '320x240', '--log-level', 'warning']
# Paced, as uncapped frames would run out before the link had a moment to connect. A run that
# gets its proposal ends long before this: it only bounds a broken link, at about 10 s
MAXIMUM_FRAMES = 1200
# The watching scenes' pace
SCENE_FRAMES_PER_SECOND = 120.0
# Why a run that ends on the AI's key presents a different number of frames each time
PROPOSAL_ARRIVES_IN_REAL_TIME = (
    "the run quits on the frame the AI's key arrives, sent over a real socket from the link's "
    'thread: how many frames that takes depends on how fast the driver presents them'
)
# Why a run that ends as the link first tries to connect presents a different number of frames
LINK_TRIES_IN_REAL_TIME = (
    "the run quits on the frame the link's thread has run the control script and tried to connect: "
    'how many frames that takes depends on how fast the machine runs a child process'
)


class ProposalWatchingScene(Scene):
    """Quits once it's received the AI's key press, or after too many frames."""

    NAME = 'Proposal Watching Scene'
    TARGET_FPS = SCENE_FRAMES_PER_SECOND
    keys_received: ClassVar[list[int]] = []
    maximum_frames: ClassVar[int] = MAXIMUM_FRAMES

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Count frames, and end a run that's gone on too long."""
        super().dt_tick(dt)
        self.frames_run = getattr(self, 'frames_run', 0) + 1
        if self.frames_run >= type(self).maximum_frames:
            self.scene_manager.quit()

    @override
    def on_key_down_event(self: Self, event: Any) -> None:
        """Note the key, and quit on the one the AI proposes."""
        type(self).keys_received.append(event.key)
        if event.key == pygame.K_F13:
            self.scene_manager.quit()

    @override
    def on_key_up_event(self: Self, event: Any) -> None:
        """Nothing here reads a release."""


@pytest.fixture(autouse=True)
def stop_waits_as_a_hang_backstop(monkeypatch):
    """Make every link's stop here wait for its thread, bounded only as a hang."""
    make_stop_wait_a_hang_backstop(monkeypatch=monkeypatch)


@pytest.fixture
def scene():
    """Start each run with nothing received.

    Returns:
        The scene class.

    """
    ProposalWatchingScene.keys_received = []
    ProposalWatchingScene.maximum_frames = MAXIMUM_FRAMES
    return ProposalWatchingScene


@pytest.fixture
def fake_service(monkeypatch):
    """Run the fake service, and have new links use it.

    Yields:
        The fake.

    """
    fake = FakeService()
    server = serve(fake.handle, '127.0.0.1', 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f'ws://127.0.0.1:{server.socket.getsockname()[1]}/v1/session'
    links_connect_to(url=url, monkeypatch=monkeypatch)
    yield fake
    server.shutdown()
    thread.join(timeout=5)


def links_connect_to(*, url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Have every new link use this URL: never the real service's port."""
    real_init = ai_link.AiLink.__init__

    def init_with_url(self: ai_link.AiLink, **arguments: Any) -> None:
        arguments['session_url'] = url
        real_init(self, **arguments)

    monkeypatch.setattr(ai_link.AiLink, '__init__', init_with_url)


@pytest.fixture
def installed(tmp_path: Path, monkeypatch) -> Path:
    """Point the engine at a real, stand-in install.

    Returns:
        The file its control script records its calls in.

    """
    calls = install(root=tmp_path)
    monkeypatch.setenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE, str(tmp_path))
    return calls


@pytest.mark.usefixtures('installed')
def test_ai_is_on_by_default_and_gets_the_ai_doors(scene):
    """With the service installed, a plain run has a link and the AI's subclass of the doors."""
    with command_line(ARGUMENTS):
        engine = GameEngine(game=scene)

    assert isinstance(required(engine.host, what="the engine's host").sources, AiHostSources)
    assert engine.ai_link is not None
    assert required(engine.ai_link, what="the engine's AI link").state is LinkState.NOT_STARTED


@pytest.mark.usefixtures('installed')
@pytest.mark.parametrize('arguments', [(), ('--lucid-circuit',)])
def test_asking_for_lucid_circuit_is_its_default(scene, arguments):
    """Typed or not, the options show a plain True and the run has its link."""
    with command_line([*ARGUMENTS, *arguments]):
        engine = GameEngine(game=scene)

    assert engine.options['lucid_circuit'] is True
    assert engine.ai_link is not None


@pytest.mark.usefixtures('installed')
def test_no_lucid_circuit_gets_the_plain_doors(scene):
    """It never touches the service: the doors are exactly the host's own, with no console."""
    with command_line([*ARGUMENTS, '--no-lucid-circuit']):
        engine = GameEngine(game=scene)

    assert type(required(engine.host, what="the engine's host").sources) is HostSources
    assert engine.ai_link is None
    assert engine.ai_console is None


@pytest.mark.usefixtures('installed')
@pytest.mark.parametrize('arguments', [(), ('--lucid-circuit',)])
def test_a_browser_gets_the_plain_doors(scene, mocker, arguments):
    """The flag is unavailable there, whatever was asked, even with a service found."""
    # Only the flags' module sees a page, as their availability asks it
    mocker.patch.object(
        feature_flags, 'browser_platform', mocker.Mock(in_browser=mocker.Mock(return_value=True))
    )
    with command_line([*ARGUMENTS, *arguments]):
        engine = GameEngine(game=scene)

    assert type(required(engine.host, what="the engine's host").sources) is HostSources
    assert engine.ai_link is None
    assert engine.ai_console is None


@pytest.mark.usefixtures('installed')
def test_headless_gets_the_plain_doors(scene):
    """Scripted sessions, golden traces and tools run headless, so AI can't enter a golden."""
    with command_line([*ARGUMENTS, '--headless', '--lucid-circuit']):
        engine = GameEngine(game=scene)

    assert type(required(engine.host, what="the engine's host").sources) is HostSources
    assert engine.ai_link is None
    assert engine.ai_console is None


def test_a_machine_without_the_service_gets_the_plain_doors(scene):
    """The usual case: no install, no link, no cost. The harness points the install nowhere."""
    with command_line(ARGUMENTS):
        engine = GameEngine(game=scene)

    assert type(required(engine.host, what="the engine's host").sources) is HostSources
    assert engine.ai_link is None


@pytest.mark.draws_frames
@pytest.mark.frames_vary(reason=PROPOSAL_ARRIVES_IN_REAL_TIME)
def test_a_proposal_reaches_the_scene_and_the_session_ends_with_the_run(
    scene, fake_service, installed
):
    """The whole path: the models start, the game connects, a key arrives, the session closes."""
    fake_service.to_send = [KEY_PRESS]
    with command_line(ARGUMENTS):
        engine = GameEngine(game=scene)

    engine.start()

    assert pygame.K_F13 in scene.keys_received
    assert installed.read_text(encoding='utf-8').strip() == 'start'
    assert required(engine.ai_link, what="the engine's AI link").state is LinkState.STOPPED
    assert fake_service.sessions_closed.wait(timeout=WAIT_SECONDS), 'hung: the session never closed'


class LinkWatchingScene(ProposalWatchingScene):
    """Quits once the link has tried to connect, so its control script has run.

    RECONNECTING is reached only after the control script returned success and a connection was
    refused: the run then ends ordered by the link's own work, never by a frame count
    (bugs/2026-12-11-ai-link-stop-reported-stopped-with-its-thread-alive.md). The frame limit only
    ends a run that hung.
    """

    NAME = 'Link Watching Scene'
    tried_to_connect: ClassVar[bool] = False
    # A hang backstop, not a deadline: WAIT_SECONDS of frames at the scene's own rate
    HANG_BACKSTOP_FRAMES = int(WAIT_SECONDS * SCENE_FRAMES_PER_SECOND)

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Quit on the frame the link reports it tried to connect."""
        super().dt_tick(dt)
        engine = self.scene_manager.game_engine
        link = None if engine is None else engine.ai_link
        if link is not None and link.state is LinkState.RECONNECTING:
            type(self).tried_to_connect = True
            self.scene_manager.quit()


@pytest.mark.draws_frames
@pytest.mark.frames_vary(reason=LINK_TRIES_IN_REAL_TIME)
def test_a_service_that_never_answers_leaves_the_game_running(installed, monkeypatch, mocker):
    """Nothing listening is only a state: the run plays out, and ends as it would have.

    Refused at once, as a closed port refuses on a Mac: on Windows a real refused connect takes
    seconds (CI job 4022), which no backstop here should have to cover.
    """
    links_connect_to(url=NOTHING_LISTENING_URL, monkeypatch=monkeypatch)
    refuse_every_connection_at_once(mocker)
    LinkWatchingScene.keys_received = []
    LinkWatchingScene.maximum_frames = LinkWatchingScene.HANG_BACKSTOP_FRAMES
    LinkWatchingScene.tried_to_connect = False
    with command_line(ARGUMENTS):
        engine = GameEngine(game=LinkWatchingScene)

    engine.start()

    assert LinkWatchingScene.tried_to_connect, (
        f'hung: the link never tried to connect in {LinkWatchingScene.HANG_BACKSTOP_FRAMES} frames'
    )
    assert installed.read_text(encoding='utf-8').strip() == 'start'
    assert LinkWatchingScene.keys_received == []
    assert required(engine.ai_link, what="the engine's AI link").state is LinkState.STOPPED


@pytest.mark.draws_frames
@pytest.mark.frames_vary(reason=PROPOSAL_ARRIVES_IN_REAL_TIME)
def test_a_run_with_ai_replays_exactly_with_no_service(scene, fake_service, tmp_path, monkeypatch):
    """The core promise: AI input is recorded, so a replay needs no AI, model or service."""
    root = tmp_path / 'install'
    root.mkdir()
    install(root=root)
    monkeypatch.setenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE, str(root))
    fake_service.to_send = [KEY_PRESS]
    recording = tmp_path / 'run.jsonl.gz'
    with command_line([*ARGUMENTS, '--record-trace', str(recording)]):
        GameEngine(game=scene).start()
    assert pygame.K_F13 in scene.keys_received

    # No service from here on: the install goes too, so nothing could answer
    monkeypatch.setenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE, str(tmp_path / 'gone'))
    scene.keys_received.clear()
    with (
        command_line([*ARGUMENTS, '--replay-trace', str(recording), '--headless']),
        pytest.raises(SystemExit) as ended,
    ):
        GameEngine(game=scene).start()

    assert ended.value.code == ExitCode.SUCCESS
    assert pygame.K_F13 in scene.keys_received


class TypingScene(ProposalWatchingScene):
    """Opens the console at frame 5, types while a real key is held, closes it, then quits."""

    NAME = 'Typing Scene'
    KEYS: ClassVar[dict[int, list[tuple[int, int, str]]]] = {
        3: [(pygame.KEYDOWN, pygame.K_w, 'w')],
        5: [(pygame.KEYDOWN, pygame.K_BACKQUOTE, '`')],
        6: [(pygame.KEYUP, pygame.K_BACKQUOTE, '')],
        7: [(pygame.KEYDOWN, pygame.K_q, 'q')],
        8: [(pygame.KEYUP, pygame.K_q, ''), (pygame.KEYUP, pygame.K_w, '')],
        9: [(pygame.KEYDOWN, pygame.K_BACKQUOTE, '`')],
        10: [(pygame.KEYUP, pygame.K_BACKQUOTE, '')],
        12: [(pygame.KEYDOWN, pygame.K_F13, '')],
    }
    releases_received: ClassVar[list[int]] = []
    console_frames: ClassVar[int] = 0

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Post this frame's keys, as a player would press them."""
        super().dt_tick(dt)
        for event_type, key, unicode in self.KEYS.get(self.frames_run, []):
            post_input_event(
                pygame.event.Event(
                    event_type,
                    key=key,
                    scancode=qwerty_scancode(key=key),
                    mod=0,
                    unicode=unicode,
                )
            )

    @override
    def on_key_up_event(self: Self, event: Any) -> None:
        """Note the release."""
        type(self).releases_received.append(event.key)


@pytest.mark.draws_frames
def test_typing_in_the_console_reaches_neither_the_game_nor_the_recording(
    tmp_path, monkeypatch, mocker
):
    """The whole path on a real engine: the game sees one clean press and release of its own key.

    The recording then replays exactly, with no AI, no console and no service. The link is made,
    with its console, but its thread is not started: the console's typing never reads it, and a
    thread running a real child process beside the frames would end the run at no fixed frame
    (or quit with its control script still running), so the drawn frames could not be compared
    between drivers.
    """
    # An install is what makes the engine build a link (and its console) at all
    root = tmp_path / 'install'
    root.mkdir()
    install(root=root)
    monkeypatch.setenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE, str(root))
    link_start = mocker.patch.object(AiLink, 'start', autospec=True)
    recording = tmp_path / 'typed.jsonl.gz'
    TypingScene.keys_received = []
    TypingScene.releases_received = []
    TypingScene.maximum_frames = MAXIMUM_FRAMES
    with command_line([*ARGUMENTS, '--record-trace', str(recording)]):
        GameEngine(game=TypingScene).start()

    link_start.assert_called_once()
    assert TypingScene.keys_received == [pygame.K_w, pygame.K_F13]
    assert TypingScene.releases_received == [pygame.K_w]

    monkeypatch.setenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE, str(tmp_path / 'gone'))
    TypingScene.keys_received = []
    TypingScene.releases_received = []
    with (
        command_line([*ARGUMENTS, '--replay-trace', str(recording), '--headless']),
        pytest.raises(SystemExit) as ended,
    ):
        GameEngine(game=TypingScene).start()

    assert ended.value.code == ExitCode.SUCCESS
    assert TypingScene.keys_received == [pygame.K_w, pygame.K_F13]
    assert TypingScene.releases_received == [pygame.K_w]


def test_the_debug_overlay_shows_the_consoles_status(scene):
    """The AI panel's lines come from the console; without one there are none."""
    with command_line(ARGUMENTS):
        engine = GameEngine(game=scene)
    manager = SceneManager()
    manager.game_engine = engine
    assert manager._ai_status() == ()

    engine.ai_console = AiConsole(
        link=AiLink(locations=ServiceLocations.in_one_folder(root=Path())),
        locations=ServiceLocations.in_one_folder(root=Path()),
    )
    assert manager._ai_status()[0].startswith('Link: ')

    manager.game_engine = None
    assert manager._ai_status() == ()


@pytest.mark.draws_frames
@pytest.mark.usefixtures('installed')
@pytest.mark.parametrize('option', ['ai', 'lucid_circuit'])
@pytest.mark.parametrize('recorded', [True, False])
def test_a_watched_replay_has_no_link_and_says_why_whatever_its_recording_holds(
    scene, tmp_path, caplog, option, recorded
):
    """With the service installed and the flag on: only its being a replay stops it."""
    scene.maximum_frames = 2
    recording = tmp_path / 'run.jsonl.gz'
    with command_line([*ARGUMENTS, '--headless', '--record-trace', str(recording)]):
        GameEngine(game=scene).start()
    rewrite_recording(
        recording_path=recording,
        change=lambda trace: trace['options'].update({option: recorded}),
    )

    caplog.clear()
    with (
        caplog.at_level(logging.INFO, logger=ai_link.LOG.name),
        command_line([*ARGUMENTS, '--replay-trace', str(recording)]),
    ):
        replay = GameEngine(game=scene)

    assert replay.ai_link is None
    assert replay.ai_console is None
    assert replay.options['lucid_circuit'] is True
    said = [message for message in caplog.messages if message.startswith('Lucid Circuit')]
    assert said == ['Lucid Circuit is off: never used in a replay']
