"""A watched 1x replay of every committed recording presents every one of its frames.

A watched replay's viewer (glitchygames/replay/viewer.py) runs recorded frames from an
accumulator on a 60 Hz tick and presents only the last frame a tick ran. Up to 1x a tick runs at
most one frame unless the replay is genuinely behind (rule 2), so a frame the live game ran
long and the short frame its pacing caught up with are each presented. This runs the schedule
tool's simulation (scripts/replay_schedule.py: the viewer's real accumulator on an ideal clock)
over every tracked recording but the golden traces' baselines (tests/world/golden, which no
viewer replays), and fails naming each recording and frame a watched 1x replay hides: never
presented because a later frame ran in its tick while the replay was not behind
(``RecordingSchedule.hidden``, the tool's rule, on the viewer's own behind condition; frames a
tick skipped while the replay was behind are not failures).
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from scripts.replay_schedule import (
    main,
    milliseconds,
    recorded_frame_seconds,
    simulate_schedule,
)

from glitchygames.bundled_demos import bundled_demos
from glitchygames.exit_codes import ExitCode
from glitchygames.live_sources import LiveSources
from glitchygames.replay.pacer import RecordedFramePacer
from glitchygames.replay.tools.golden_traces import FRAME_SECONDS
from glitchygames.replay.tools.scripted_sessions import record_scripted_session
from tests.stand_in_harness_games import SteeredPaddleScene, steered_paddle_script
from tests.test_our_stored_paths import tracked_files
from tests.workspace_expectations import MEMBER_PACKAGES
from tests.workspace_goldens import every_games_golden

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
RECORDING_SUFFIX = '.jsonl.gz'
# The golden traces' baselines (tests/world/test_golden_traces.py): sprite rects frame by frame,
# never replayed through the viewer
GOLDEN_TRACE_BASELINES = 'tests/world/golden/'
NORMAL_SPEED = 1.0
TWICE_THE_SPEED = 2.0
# The recording made for the weakened-condition tests (planted_long_frame_recording): every
# frame lasts the harness's 60 Hz tick but two. PLANTED_LONG_FRAME lasts PLANTED_LONG_SECONDS,
# between one tick and two, as a frame the live game ran long does; the frame after it lasts
# PLANTED_CATCH_UP_SECONDS, as the short frame the game's pacing caught up with does. The real
# behind condition presents the long frame at 1x; one that owes the next frame alone runs the
# catch-up frame in the same tick and hides it. Made for the tests, so no re-record of a real
# recording can take it away (a measured slow frame, golden-classic's 460 and then rally's 286,
# did: owner, 2026-12-19)
PLANTED_FRAME_COUNT = 60
PLANTED_LONG_FRAME = 30
PLANTED_LONG_SECONDS = 0.03
PLANTED_CATCH_UP_SECONDS = 0.005
PLANTED_RECORDING_NAME = 'planted-long-frame.jsonl.gz'


def committed_recordings() -> list[Path]:
    """Return every tracked recording but the golden traces' baselines.

    Returns:
        Their paths, sorted.

    """
    return sorted(
        PROJECT_ROOT / name
        for name in tracked_files()
        if name.endswith(RECORDING_SUFFIX) and not name.startswith(GOLDEN_TRACE_BASELINES)
    )


def recording_problems(*, recording: Path, name: str, speed: float) -> list[str]:
    """Return a recording's hidden frames, and the frames the viewer's behind flag disagrees on.

    Args:
        recording: The recording.
        name: How the lines name it.
        speed: The replay speed simulated.

    Returns:
        ``<name>: frame N (X ms) is hidden`` and ``<name>: the viewer disagrees on whether frame
        N ran behind`` lines.

    """
    schedule = simulate_schedule(frame_seconds=recorded_frame_seconds(path=recording), speed=speed)
    return [
        *(
            f'{name}: frame {frame} '
            # A frame lasts its next frame's dt; a hidden frame always has a next frame
            f'({milliseconds(seconds=schedule.frame_seconds[frame + 1])}) is hidden'
            for frame in schedule.hidden
        ),
        *(
            f'{name}: the viewer disagrees on whether frame {frame} ran behind'
            for frame in schedule.behind_disagreements
        ),
    ]


def schedule_problems(*, speed: float) -> list[str]:
    """Return every committed recording's problems (``recording_problems``), by recording.

    Args:
        speed: The replay speed simulated.

    Returns:
        The lines, by recording.

    """
    return [
        line
        for recording in committed_recordings()
        for line in recording_problems(
            recording=recording,
            name=recording.relative_to(PROJECT_ROOT).as_posix(),
            speed=speed,
        )
    ]


def test_every_committed_recording_presents_every_frame_at_normal_speed():
    """No frame of a golden replay, a bundled demo or a fixture is hidden in a 1x watch."""
    assert schedule_problems(speed=NORMAL_SPEED) == []


def test_every_committed_recording_presents_its_long_frames_at_twice_the_speed():
    """At 2x every frame lasting at least a tick of inner time (33.3 ms) is shown (rule 2)."""
    assert schedule_problems(speed=TWICE_THE_SPEED) == []


def weakened_owes_beyond_a_tick(
    pacer: RecordedFramePacer, *, frame_seconds: float, speed: float
) -> bool:
    """A broken behind condition: owing the frame alone (rule 2's deferral then never applies).

    Returns:
        True when the accumulator holds the frame's duration.

    """
    del speed
    return pacer.accumulated_seconds >= frame_seconds


@pytest.fixture
def planted_long_frame_recording(mocker, tmp_path) -> Path:
    """Record the steered paddle stand-in with one long frame planted, through the engine.

    The engine's scripted-session recorder (the one scripts/record_scripted_session.py calls)
    records the stand-in (tests/stand_in_harness_games.py) in this process. The live frame-time
    door, which the harness pins to FRAME_SECONDS, serves PLANTED_LONG_SECONDS and then
    PLANTED_CATCH_UP_SECONDS once, so the recording holds those dts where a frame the live game
    ran long and its catch-up frame would (.claude/rules/testing.md, "Live frames take a fixed
    frame time").

    Returns:
        The recording's path.

    """
    # GameEngine._shutdown quits pygame; later tests on this worker still need it
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    # A frame lasts its next frame's dt (the time from its start to the next one's)
    served_frames = itertools.count()
    planted_seconds = {
        PLANTED_LONG_FRAME + 1: PLANTED_LONG_SECONDS,
        PLANTED_LONG_FRAME + 2: PLANTED_CATCH_UP_SECONDS,
    }

    def frame_seconds(_sources: LiveSources, *, measured: float) -> float:
        del measured
        return planted_seconds.get(next(served_frames), FRAME_SECONDS)

    mocker.patch.object(LiveSources, 'frame_seconds', autospec=True, side_effect=frame_seconds)
    path = tmp_path / PLANTED_RECORDING_NAME
    record_scripted_session(
        scene_class=SteeredPaddleScene,
        script=steered_paddle_script(),
        frame_count=PLANTED_FRAME_COUNT,
        path=path,
    )
    recorded = recorded_frame_seconds(path=path)
    assert len(recorded) == PLANTED_FRAME_COUNT
    assert {
        frame: seconds for frame, seconds in enumerate(recorded) if seconds != FRAME_SECONDS
    } == planted_seconds
    return path


@pytest.mark.draws_frames
def test_a_weakened_behind_condition_is_caught_by_the_guard(mocker, planted_long_frame_recording):
    """A broken viewer behind condition hides the planted long frame; the guard names it.

    The guard derives behind itself, so the viewer's own condition (and rule 2 built on it)
    breaking cannot hide the frame from it. With the real condition the frame is presented.
    """
    problems_with_the_real_condition = recording_problems(
        recording=planted_long_frame_recording, name=PLANTED_RECORDING_NAME, speed=NORMAL_SPEED
    )
    mocker.patch.object(
        RecordedFramePacer,
        '_owes_beyond_a_tick',
        autospec=True,
        side_effect=weakened_owes_beyond_a_tick,
    )

    problems = recording_problems(
        recording=planted_long_frame_recording, name=PLANTED_RECORDING_NAME, speed=NORMAL_SPEED
    )

    assert problems_with_the_real_condition == []
    assert [line for line in problems if line.endswith(' is hidden')] == [
        (
            f'{PLANTED_RECORDING_NAME}: frame {PLANTED_LONG_FRAME} '
            f'({milliseconds(seconds=PLANTED_LONG_SECONDS)}) is hidden'
        )
    ]


@pytest.mark.draws_frames
def test_a_weakened_behind_condition_is_caught_by_the_tool(
    mocker, capsys, planted_long_frame_recording
):
    """The schedule tool, on the same broken viewer, names the planted long frame and fails."""
    arguments = [str(planted_long_frame_recording), '--summary']
    exit_code_with_the_real_condition = main(arguments=arguments)
    capsys.readouterr()
    mocker.patch.object(
        RecordedFramePacer,
        '_owes_beyond_a_tick',
        autospec=True,
        side_effect=weakened_owes_beyond_a_tick,
    )

    exit_code = main(arguments=arguments)

    output = capsys.readouterr().out
    assert exit_code_with_the_real_condition == ExitCode.SUCCESS
    assert exit_code == ExitCode.REPLAY_DIVERGED
    assert f'hidden: {PLANTED_LONG_FRAME},' in output


def test_every_golden_and_bundled_demo_is_checked():
    """The tracked recordings checked hold every golden and every bundled demo of our members.

    A golden is found in the repository, so it is matched by its path. A bundled demo is found
    where its package is installed: in the repository under ``uv sync`` (editable), in
    site-packages under nox (not editable). So it is matched by its install name
    (``paddleslap/demos/rally.jsonl.gz``), which is the same under any install.
    """
    checked = committed_recordings()
    checked_paths = {recording.resolve() for recording in checked}
    checked_names = [recording.as_posix() for recording in checked]

    missing_goldens = [
        golden
        for golden in every_games_golden(project_root=PROJECT_ROOT)
        if golden.resolve() not in checked_paths
    ]
    demos = bundled_demos(packages=MEMBER_PACKAGES)
    missing_demos = [
        demo.install_name
        for demo in demos
        if not any(name.endswith(f'/{demo.install_name}') for name in checked_names)
    ]

    # Found at all: with the members not installed, nothing would be missing either
    assert demos
    assert missing_goldens == []
    assert missing_demos == []
