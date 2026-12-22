"""A failed engine build leaves its context as it found it (rule 7 of engine_context.py).

``GameEngine.__init__`` captures every slot the context holds before it writes anything and
puts them all back if it raises (``_clear_a_half_made_engine``). The invariant here fingerprints
every slot the context holds, enumerated from the context itself (``capture_slots``), never from
a hand list: each value's identity and, through its attributes and items, the state below it.
Engines fail at several points of the build, live and replaying, with and without an earlier
engine, with an earlier run's audio engine and instant-replay journal present; every slot must
come out as it went in. A planted build write that is not restored shows the check fails.
"""

from __future__ import annotations

import weakref
from typing import TYPE_CHECKING, Any, cast

import pytest

from glitchygames.audio.engine import existing_audio_engine
from glitchygames.engine import NoRunningEngineError, current_engine
from glitchygames.engine_context import capture_nothing_in_place, current_context
from glitchygames.fonts.resolver import pinned_font
from glitchygames.instant_replay import InstantReplayJournal
from glitchygames.randomness import ENGINE_RANDOM_STATE_SLOT, engine_random_seed
from glitchygames.recording import INTERNAL_POSTS_SLOT
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine, command_line
from glitchygames.scenes import Scene, SceneManager
from tests import demo_runs

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    from pytest_mock import MockerFixture

ENGINE_ARGUMENTS = ('--headless', '--resolution', '320x240', '--log-level', 'warning')

# How far below each slot's value the fingerprint looks: past the scene manager a registry
# holds (slot value, registry, manager, its attributes, theirs)
FINGERPRINT_DEPTH = 5

# The build's steps a failure is planted at, in build order: before the replay starts, after it
# started (seed, pins and flags written), after the scene manager's run began and the earlier
# run's audio engine and journal were detached, and the build's last step
FAILURE_POINTS = (
    '_refuse_a_bad_font_downloads_variable',
    '_register_quit_with_pygame',
    'initialize_display',
    '_partition_a_host_now',
)

# Live, or replaying a recording (whose recorded run draws frames)
REPLAYING = (
    pytest.param(False, id='live'),
    pytest.param(True, id='replay', marks=pytest.mark.draws_frames),
)


class PlantedBuildFailureError(RuntimeError):
    """Raised by a build step a test makes fail."""


class QuickGame(Scene):
    """A game that quits on its first frame (for the recording a replay build reads)."""

    NAME = 'Failed Build Quick Game'

    def dt_tick(self, dt: float) -> None:
        """Quit."""
        super().dt_tick(dt)
        self.scene_manager.quit()


@pytest.fixture
def engine_run_environment(mocker: MockerFixture) -> Generator[None]:
    """Let a test build and start real engines, leaving pygame usable for later tests.

    Yields:
        None, while the environment is in place.

    """
    yield from demo_runs.engine_run_environment(mocker)


def fingerprint(value: object, *, depth: int = 0, seen: frozenset[int] = frozenset()) -> object:
    """Return a comparable picture of ``value``: its identity and the state below it.

    Plain values compare by value; containers by identity and items; other objects by identity
    and their attributes, to ``FINGERPRINT_DEPTH``. A test tool: the engine itself never reads
    state this way (rule 7 of glitchygames/engine_context.py names each capture's fields).

    Returns:
        The fingerprint.

    """
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if id(value) in seen or depth >= FINGERPRINT_DEPTH:
        return ('object', type(value).__name__, id(value))
    below = seen | {id(value)}

    def inner(item: object) -> object:
        return fingerprint(item, depth=depth + 1, seen=below)

    if isinstance(value, (dict, list, tuple, set, frozenset, weakref.WeakSet)):
        return container_fingerprint(value, inner=inner)
    attributes: dict[str, Any] = dict(getattr(value, '__dict__', {}))
    for name in getattr(type(value), '__slots__', ()):
        if hasattr(value, name):
            attributes[name] = getattr(value, name)
    return (
        type(value).__name__,
        id(value),
        tuple(sorted((name, inner(item)) for name, item in attributes.items())),
    )


def container_fingerprint(value: object, *, inner: Callable[[object], object]) -> object:
    """Fingerprint a container: its identity and its items (each through ``inner``).

    Returns:
        The fingerprint.

    """
    if isinstance(value, dict):
        return (
            'dict',
            id(value),
            tuple(sorted((repr(key), inner(item)) for key, item in value.items())),
        )
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, id(value), tuple(inner(item) for item in value))
    if isinstance(value, weakref.WeakSet):
        # By the objects it holds: each read of a WeakSet makes new weak references
        return ('weak set', id(value), tuple(sorted(id(item) for item in value)))
    members = cast('set[object] | frozenset[object]', value)
    return ('set', id(value), tuple(sorted(repr(item) for item in members)))


def slot_fingerprints() -> dict[str, object]:
    """Fingerprint every slot the current context holds, enumerated from the context.

    Returns:
        Each held slot's fingerprint, by slot name.

    """
    held = current_context().capture_slots().held
    return {slot.name: fingerprint(value) for slot, (value, _restore) in held.items()}


def changed_slots(*, before: dict[str, object], after: dict[str, object]) -> list[str]:
    """Return the slots whose fingerprints differ, or that only one side holds.

    Returns:
        Their names, sorted.

    """
    return sorted(
        name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    )


def _is_named_items(fingerprinted: tuple[object, ...]) -> bool:
    """Tell whether a fingerprint part is (name, fingerprint) pairs: attributes or dict items.

    Returns:
        True for a non-empty tuple of such pairs.

    """
    return bool(fingerprinted) and all(
        isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str)
        for item in fingerprinted
    )


def differences(*, before: object, after: object, path: str) -> list[str]:
    """Return where two fingerprints differ, as readable paths (for a failure's message).

    Returns:
        One line per difference found, its path first.

    """
    if before == after:
        return []
    if (
        isinstance(before, tuple)
        and isinstance(after, tuple)
        and _is_named_items(before)
        and _is_named_items(after)
    ):
        named_before = dict(before)
        named_after = dict(after)
        found = []
        for name in sorted(named_before.keys() | named_after.keys(), key=repr):
            found.extend(
                differences(
                    before=named_before.get(name, '<absent>'),
                    after=named_after.get(name, '<absent>'),
                    path=f'{path}.{name}',
                )
            )
        return found
    if (
        isinstance(before, tuple)
        and isinstance(after, tuple)
        and len(before) == len(after)
        and before[:1] == after[:1]
    ):
        found: list[str] = []
        for index, (item_before, item_after) in enumerate(zip(before, after, strict=True)):
            found.extend(differences(before=item_before, after=item_after, path=f'{path}[{index}]'))
        return found
    return [f'{path}: {before!r:.300} -> {after!r:.300}']


def unchanged_or_explained(*, before: dict[str, object], after: dict[str, object]) -> str:
    """Return each changed slot with where it changed, or an empty string when none did.

    Returns:
        The explanation.

    """
    lines = []
    for name in changed_slots(before=before, after=after):
        lines.append(name)
        lines.extend(
            f'    {line}'
            for line in differences(before=before.get(name), after=after.get(name), path='')[:6]
        )
    return '\n'.join(lines)


def record_a_run(*, tmp_path: Path) -> Path:
    """Record a one-frame run of QuickGame.

    Returns:
        The recording.

    """
    recording = tmp_path / 'run.jsonl.gz'
    with command_line([*ENGINE_ARGUMENTS, '--record-trace', str(recording)]):
        GoldenTraceEngine(game=QuickGame).start()
    return recording


def build_an_earlier_engine_with_audio_and_a_journal() -> tuple[GoldenTraceEngine, Any]:
    """Build an engine whose run has an audio engine and an instant-replay journal.

    Returns:
        The engine, and the journal its scene manager keeps.

    """
    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)
    engine.install_game(scene_class=QuickGame)
    manager = engine.scene_manager
    # The scene manager makes the context's audio engine on first use
    _ = manager.audio
    scene = manager.active_scene
    assert scene is not None
    journal = InstantReplayJournal(scene=scene, game=None)
    manager._instant_replay_journal = journal
    return engine, journal


def fail_a_build(
    *, mocker: MockerFixture, failure_point: str, replay: Path | None
) -> pytest.ExceptionInfo[PlantedBuildFailureError]:
    """Build an engine that raises at ``failure_point``; replaying ``replay`` when given.

    Returns:
        The failure, raised out of the build.

    """
    planted = mocker.patch.object(
        GoldenTraceEngine, failure_point, side_effect=PlantedBuildFailureError
    )
    arguments = (
        [*ENGINE_ARGUMENTS]
        if replay is None
        else [*ENGINE_ARGUMENTS, '--replay-trace', str(replay)]
    )
    with command_line(arguments), pytest.raises(PlantedBuildFailureError) as failure:
        GoldenTraceEngine(game=QuickGame)
    mocker.stop(planted)
    return failure


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize('failure_point', FAILURE_POINTS)
@pytest.mark.parametrize('replaying', REPLAYING)
@pytest.mark.parametrize('earlier', [False, True], ids=['first-engine', 'earlier-engine'])
def test_a_failed_build_leaves_every_slot_as_it_found_it(
    mocker, tmp_path, failure_point, replaying, earlier
):
    """The invariant: every slot the context holds, unchanged, whatever the build reached."""
    replay = record_a_run(tmp_path=tmp_path) if replaying else None
    if earlier:
        build_an_earlier_engine_with_audio_and_a_journal()
    before = slot_fingerprints()

    fail_a_build(mocker=mocker, failure_point=failure_point, replay=replay)

    explanation = unchanged_or_explained(before=before, after=slot_fingerprints())
    assert not explanation, explanation


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_write_left_unrestored_is_found(mocker, tmp_path):
    """The plant: the streams' capture puts nothing back, so the failed build's seed stays."""
    replay = record_a_run(tmp_path=tmp_path)
    build_an_earlier_engine_with_audio_and_a_journal()
    mocker.patch.object(ENGINE_RANDOM_STATE_SLOT, 'capture', capture_nothing_in_place)
    before = slot_fingerprints()

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=replay)

    assert changed_slots(before=before, after=slot_fingerprints()) == [
        ENGINE_RANDOM_STATE_SLOT.name
    ]


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_replay_build_leaves_no_font_pin_and_the_earlier_seed(mocker, tmp_path):
    """The replay's pins and seed (start_replay's writes) go with the failed build."""
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--random-seed', '7']):
        GoldenTraceEngine(game=QuickGame)

    fail_a_build(mocker=mocker, failure_point='initialize_display', replay=replay)

    assert pinned_font(font_id='vera') is None
    assert engine_random_seed() == 7


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_replay_build_gives_its_internal_post_owner_back(mocker, tmp_path):
    """The replay's tracking owner is given back: tracking can stop again after the failure.

    A replay build adds an owner on top of the run's (its sources' tracking), so before the fix
    each failed replay build left one more owner. Recorded in
    bugs/2026-12-21-failed-engine-build-left-its-writes-in-the-context.md. A live build resets
    the count before taking its owner, so only a replay showed the leak.
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)
    owners_before = current_context().value(slot=INTERNAL_POSTS_SLOT).owner_count

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=replay)

    assert current_context().value(slot=INTERNAL_POSTS_SLOT).owner_count == owners_before


@pytest.mark.usefixtures('engine_run_environment')
def test_the_earlier_engine_is_current_again_after_a_failed_build(mocker):
    """Not cleared to none: the engine that was current before the build is put back."""
    with command_line([*ENGINE_ARGUMENTS]):
        earlier_engine = GoldenTraceEngine(game=QuickGame)

    fail_a_build(mocker=mocker, failure_point='initialize_display', replay=None)

    assert current_engine() is earlier_engine


@pytest.mark.usefixtures('engine_run_environment')
def test_a_first_engine_that_fails_leaves_no_engine_current(mocker):
    """With no engine before the build, none is current after it."""
    fail_a_build(mocker=mocker, failure_point='initialize_display', replay=None)

    with pytest.raises(NoRunningEngineError):
        current_engine()


@pytest.mark.usefixtures('engine_run_environment')
def test_a_change_the_active_scene_asked_for_is_put_back_after_a_failed_build(mocker):
    """begin_run forgets the earlier run's asked changes; a failed build asks them again."""
    engine, _journal = build_an_earlier_engine_with_audio_and_a_journal()
    scene = engine.scene_manager.active_scene
    assert scene is not None
    takeover = (None, None)
    departure = (None, None)
    scene.takeover_asked_for = takeover
    scene.change_after_takeover = departure

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert scene.takeover_asked_for is takeover
    assert scene.change_after_takeover is departure


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_puts_the_earlier_runs_audio_engine_and_journal_back_open(mocker):
    """Detached by the build, but closed only once it cannot fail: so never, here."""
    engine, journal = build_an_earlier_engine_with_audio_and_a_journal()
    audio_engine = existing_audio_engine()

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert audio_engine is not None
    assert existing_audio_engine() is audio_engine
    assert not audio_engine._closed
    # Read directly: the public property answers None until the scene's first logic frame
    assert SceneManager()._instant_replay_journal is journal
    assert not journal._is_closed
    assert current_engine() is engine


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_succeeds_closes_the_earlier_runs_audio_engine_and_journal():
    """The success path: the next run starts without them, and both are closed."""
    _engine, journal = build_an_earlier_engine_with_audio_and_a_journal()
    audio_engine = existing_audio_engine()

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert audio_engine is not None
    assert audio_engine._closed
    assert existing_audio_engine() is not audio_engine
    assert journal._is_closed
    assert SceneManager()._instant_replay_journal is None
