"""Every tracked recording lives in a place something replays, so a rebaseline cannot miss one.

Brave's AI behaviour recording (``scripts/ai_behaviour/recordings``) was left behind when its
four goldens and demos were rebaselined for the parallax bands (4fde8c7d9): it is neither a golden
nor a bundled demo, so the lists a rebaseline works from (``every_golden_and_bundled_demo``) did
not hold it, and only the whole suite noticed (bugs/2026-12-28-parallax-layers-draw-less.md,
"Regression of this fix"). A recording kept anywhere not listed here fails, so a new kind of
recording is added to this table, with what replays it, before it can be forgotten.
"""

from __future__ import annotations

from pathlib import PurePosixPath

import pytest

from tests.test_our_stored_paths import tracked_files

RECORDING_SUFFIX = '.jsonl.gz'

# Where tracked recordings may live, each with what replays them (a path prefix, or a directory
# name that a path must have as a component)
RECORDING_HOMES: dict[str, str] = {
    'tests/world/golden/': 'tests/world/test_golden_traces.py (sprite rect baselines)',
    'tests/fixtures/provenance/': 'a fixture read by the recording-history tests, never replayed',
    'scripts/ai_behaviour/recordings/': (
        'tests/test_ai_behaviour.py::test_every_ai_behaviour_recording_replays_to_its_end'
    ),
    '/tests/fixtures/replays/': 'goldens: every_games_golden (tests/replay, glitchygames verify)',
    '/demos/': 'bundled demos: bundled_demos (tests/replay, glitchygames verify)',
}


def home_of(*, name: str) -> str | None:
    """Return the home a tracked recording's path belongs to, or None when it has none.

    Args:
        name: The recording's path relative to the repository (POSIX spelling).

    Returns:
        The ``RECORDING_HOMES`` key that matches, or None.

    """
    for home in RECORDING_HOMES:
        if home.startswith('/'):
            if home in f'/{PurePosixPath(name).parent.as_posix()}/':
                return home
        elif name.startswith(home):
            return home
    return None


def tracked_recordings() -> list[str]:
    """Return every tracked recording's path, relative to the repository.

    Returns:
        The paths, sorted.

    """
    return sorted(name for name in tracked_files() if name.endswith(RECORDING_SUFFIX))


def test_every_tracked_recording_is_in_a_place_something_replays():
    """No tracked recording sits outside ``RECORDING_HOMES``."""
    recordings = tracked_recordings()

    homeless = [name for name in recordings if home_of(name=name) is None]

    assert len(recordings) >= 20, 'few recordings found: this check would pass on zero'
    assert not homeless, f'recordings kept where nothing is known to replay them: {homeless}'


def test_every_home_holds_a_recording():
    """A home nothing is kept in is a stale row."""
    homes = {home_of(name=name) for name in tracked_recordings()}

    assert homes == set(RECORDING_HOMES)


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        ('scripts/ai_behaviour/recordings/a.jsonl.gz', 'scripts/ai_behaviour/recordings/'),
        ('src/games/x/tests/fixtures/replays/golden.jsonl.gz', '/tests/fixtures/replays/'),
        ('src/games/x/src/x/demos/demo.jsonl.gz', '/demos/'),
        ('tests/world/golden/brave.jsonl.gz', 'tests/world/golden/'),
        ('src/games/x/new_kind/recordings/loose.jsonl.gz', None),
        ('scripts/recordings/loose.jsonl.gz', None),
    ],
)
def test_a_recording_in_an_unlisted_place_has_no_home(name, expected):
    """The matcher itself: a planted recording in a new place is homeless."""
    assert home_of(name=name) == expected
