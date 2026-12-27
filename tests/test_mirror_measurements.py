"""The mirror measurements' shared replay (scripts/mirror_measurements/common.py), on a stand-in.

Each measurement replays a recording headless in its own process and hooks each frame's end
(``replay_with_hook``). A replay that stops early (a headless replay stops at its first
divergence) would leave a measurement of only the frames before it: the run must fail, naming the
recording and the replay's exit code, never pass on part of the recording.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from scripts.mirror_measurements import live_stream_cost
from scripts.mirror_measurements.common import Recording, ReplayCutShortError, replay_with_hook

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command, start_command, stop_command
from glitchygames.replay.tools import children
from tests.connected_child import PLAIN_PYTHON, connected_child, running_program
from tests.replay.replay_helpers import tamper_first_sprite_rect
from tests.stand_in_games import record_stand_in_game, use_stand_in_game, write_stand_in_game
from tests.wait_for_work import wait_until

if TYPE_CHECKING:
    from tests.stand_in_games import StandInGame

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The stand-in game draws a sprite on this frame and every frame after it
TAMPERED_FRAME = 10
# A child replaying the stand-in's 20 frames ends in a second or two
CHILD_TIMEOUT_SECONDS = 120.0
# Replays one recording through replay_with_hook, counting the frames it hooked
HOOKED_REPLAY = """\
import sys
from pathlib import Path

from scripts.mirror_measurements.common import Recording, replay_with_hook

console_script, path = sys.argv[1:]
frames = []
replay_with_hook(
    recording=Recording(name='stand-in', console_script=console_script, path=Path(path)),
    on_frame=lambda frame, _scene, _seconds: frames.append(frame),
)
print(f'HOOKED {len(frames)} FRAMES')
"""


@pytest.fixture
def stand_in_game(tmp_path_factory, monkeypatch) -> StandInGame:
    """Install the stand-in game (tests/stand_in_games.py) for this test and its children.

    Returns:
        The stand-in game.

    """
    install_directory = tmp_path_factory.mktemp('site-packages')
    game = write_stand_in_game(directory=install_directory)
    use_stand_in_game(install_directory=install_directory, monkeypatch=monkeypatch)
    return game


def hooked_replay(*, console_script: str, path: Path):
    """Run ``HOOKED_REPLAY`` in a child from the repository's root (where ``scripts`` imports).

    Returns:
        The finished child, its output and errors together.

    """
    return run_command(
        command=[sys.executable, '-c', HOOKED_REPLAY, console_script, str(path)],
        environment=os.environ,
        timeout_seconds=CHILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=PROJECT_ROOT,
    )


def test_a_measured_replay_that_diverges_fails_naming_the_recording_and_exit_code(
    tmp_path, stand_in_game
):
    """A divergence at frame 10 of 20 fails the run, rather than measuring 11 frames as all."""
    recording = record_stand_in_game(game=stand_in_game, path=tmp_path / 'rally.jsonl.gz')
    tampered = tmp_path / 'tampered.jsonl.gz'
    shutil.copy(recording, tampered)
    tamper_first_sprite_rect(recording_path=tampered, frame_number=TAMPERED_FRAME)

    completed = hooked_replay(console_script=stand_in_game.console_script, path=tampered)

    assert completed.returncode != ExitCode.SUCCESS, completed.stdout
    assert 'HOOKED' not in completed.stdout
    assert 'ReplayCutShortError' in completed.stdout
    assert f'stand-in: the replay of {tampered} exited REPLAY_DIVERGED (1)' in completed.stdout


def test_a_measured_replay_that_matches_hooks_every_frame(tmp_path, stand_in_game):
    """The same run on the untouched recording hooks each of its frames and ends normally."""
    recording = record_stand_in_game(game=stand_in_game, path=tmp_path / 'rally.jsonl.gz')

    completed = hooked_replay(console_script=stand_in_game.console_script, path=recording)

    assert completed.returncode == ExitCode.SUCCESS, completed.stdout
    assert 'HOOKED 20 FRAMES' in completed.stdout


@pytest.mark.parametrize(
    'exit_code',
    [code for code in ExitCode if code is not ExitCode.SUCCESS],
    ids=lambda code: code.name,
)
def test_every_unsuccessful_exit_of_a_measured_replay_is_raised(mocker, exit_code):
    """Whatever ends the replay early (a refusal, a crash, a signal) is raised with its code."""
    entry_point = mocker.Mock()
    entry_point.load.return_value = mocker.Mock(side_effect=SystemExit(exit_code))
    mocker.patch.object(children, 'game_entry_point', return_value=entry_point)
    recording = Recording(name='stale', console_script='paddleslap', path=Path('stale.jsonl.gz'))

    with pytest.raises(ReplayCutShortError, match=f'^stale: .* exited {exit_code.name} ') as raised:
        replay_with_hook(recording=recording, on_frame=lambda _frame, _scene, _seconds: None)

    assert raised.value.exit_code is exit_code
    assert raised.value.recording == recording


def test_a_measured_replay_that_succeeds_returns_and_restores_the_end_of_frame_door(mocker):
    """SUCCESS returns normally, and the hooked door is the replay sources' own again."""
    from glitchygames.replay import driver

    real_end = driver.ReplaySources.end_frame
    entry_point = mocker.Mock()
    entry_point.load.return_value = mocker.Mock(side_effect=SystemExit(ExitCode.SUCCESS))
    mocker.patch.object(children, 'game_entry_point', return_value=entry_point)
    recording = Recording(name='fine', console_script='paddleslap', path=Path('fine.jsonl.gz'))

    replay_with_hook(recording=recording, on_frame=lambda _frame, _scene, _seconds: None)

    assert driver.ReplaySources.end_frame is real_end


def test_a_live_run_whose_clone_ended_early_fails_naming_the_clone_and_its_exit(
    tmp_path, stand_in_game, mocker, monkeypatch
):
    """A clone whose replay diverged and ended is no load: the with-clone run fails, not passes.

    The clone (a stand-in for clone_loop: the same hooked replay, of a recording that diverges)
    ends before the live session does; the run raises naming the clone's recording and exit
    status, with the clone's output (its divergence report). The live session is a stand-in (it
    needs the machine's own display) that lasts until the clone has ended, as a long golden would.
    """
    recording = record_stand_in_game(game=stand_in_game, path=tmp_path / 'rally.jsonl.gz')
    tampered = tmp_path / 'tampered.jsonl.gz'
    shutil.copy(recording, tampered)
    tamper_first_sprite_rect(recording_path=tampered, frame_number=TAMPERED_FRAME)
    # The clone imports scripts.*, as clone_loop does from the repository's root
    monkeypatch.setenv('PYTHONPATH', os.pathsep.join((str(PROJECT_ROOT), os.environ['PYTHONPATH'])))
    mocker.patch.object(
        live_stream_cost,
        'clone_command',
        return_value=[
            sys.executable,
            '-c',
            HOOKED_REPLAY,
            stand_in_game.console_script,
            str(tampered),
        ],
    )
    mocker.patch.object(live_stream_cost, 'CLONE_START_SECONDS', 0.0)
    started = mocker.spy(live_stream_cost, 'start_clone')

    def live_session(**_arguments: object) -> None:
        clone = started.spy_return
        wait_until(lambda: clone.poll() is not None, what='the diverging clone to end')

    mocker.patch('scripts.record_scripted_session.record_golden_session', side_effect=live_session)

    with pytest.raises(live_stream_cost.CloneEndedError) as raised:
        live_stream_cost.run_live(game='paddleslap', output=tmp_path, clone_load='stand-in')

    message = str(raised.value)
    assert message.startswith("clone load 'stand-in' ended (exit status 1) before the live run")
    assert f'Replay diverged at frame {TAMPERED_FRAME}' in message
    assert 'exited REPLAY_DIVERGED (1)' in message


def test_a_clone_still_running_is_load_and_is_not_a_failure():
    """A clone that is still replaying when the live run ends passes the check."""
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as clone_output:
        clone = start_command(
            command=[sys.executable, '-c', 'import time; time.sleep(600)'],
            environment=os.environ,
            output=clone_output,
        )
        try:
            live_stream_cost.fail_if_the_clone_ended(
                clone=clone, clone_output=clone_output, clone_load='stand-in'
            )
        finally:
            stop_command(process=clone)


# The tool with a stand-in clone, waiting in its live session
TOOL_WITH_A_CLONE = """\
import sys, time
from pathlib import Path
from scripts import record_scripted_session
from scripts.mirror_measurements import live_stream_cost
live_stream_cost.clone_command = lambda *, clone_load: [{python!r}, '-c', {program!r}]
record_scripted_session.record_golden_session = lambda **_arguments: time.sleep(60)
live_stream_cost.run_live(game='paddleslap', output=Path(sys.argv[1]), clone_load='stand-in')
"""


def test_a_killed_measurement_leaves_no_clone(tmp_path):
    """A clone replays for ever at full speed.

    bugs/2026-12-16-hand-run-tools-leave-their-children-running.md.
    """
    with connected_child() as clone:
        source = TOOL_WITH_A_CLONE.format(python=PLAIN_PYTHON, program=clone.program())
        with running_program(command=[sys.executable, '-c', source, str(tmp_path)]) as tool:
            clone.wait_for_its_start()
            tool.kill()

            clone.wait_for_its_end()


def test_an_end_as_the_clone_starts_stops_it(tmp_path, mocker):
    """The wait for it to start was outside the block that stops it, so Ctrl-C then left it."""
    mocker.patch.object(
        live_stream_cost,
        'clone_command',
        return_value=[sys.executable, '-c', 'import time; time.sleep(60)'],
    )
    # A wait that raises, as Ctrl-C makes it
    mocker.patch.object(live_stream_cost, 'CLONE_START_SECONDS', -1.0)
    started = mocker.spy(live_stream_cost, 'start_clone')

    with pytest.raises(ValueError, match='sleep length'):
        live_stream_cost.run_live(game='paddleslap', output=tmp_path, clone_load='stand-in')

    assert started.spy_return.returncode is not None
