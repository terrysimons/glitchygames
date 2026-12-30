"""Tests for the disk_sound_cache and disk_sprite_cache fixtures: they cannot be fooled.

The test harness turns the sound cache's disk layer off (GLITCHYGAMES_SOUND_CACHE_ROOT empty), so
a test of the disk layer must turn it on, and must prove it touched it: a test that asked for
the disk but ran on the memory cache would otherwise pass without testing the disk at all
(plans/2026-11-14-sound-cache-on-first-use.md, decision 7). The sprite cache's fixture
(tests/disk_sprite_cache.py, plans/2026-12-28-persistent-sprite-compile-cache.md, decision 10)
is the same and is checked the same way.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.inner_pytest_run import run_inner_pytest

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 120.0

FIXTURES = {
    'disk_sound_cache': ('tests.disk_sound_cache', 'glitchygames.audio.disk_cache', 'SOUND'),
    'disk_sprite_cache': ('tests.disk_sprite_cache', 'glitchygames.sprites.disk_cache', 'SPRITE'),
}

INNER_TESTS = """
import pytest
import os

from MODULE import KIND_CACHE_ROOT_VARIABLE


def test_writes_a_file(FIXTURE):
    (FIXTURE / 'sounds').mkdir(parents=True)
    (FIXTURE / 'sounds' / 'a.wav').write_bytes(b'RIFF')


def test_touches_nothing(FIXTURE):
    pass


def test_the_root_is_the_fixtures_folder(FIXTURE):
    assert os.environ[KIND_CACHE_ROOT_VARIABLE] == str(FIXTURE)
    (FIXTURE / 'b.wav').write_bytes(b'RIFF')
"""


def _run_inner_tests(pytester: pytest.Pytester, *, fixture: str) -> pytest.RunResult:
    """Run INNER_TESTS in a fresh interpreter with only the fixture's plugin.

    The flags are tests/inner_pytest_run.py's (the rootdir and confcutdir are the
    test's own directory: BUGS.md #259), with the fixture's plugin in place of the harness.

    Returns:
        The inner run's result.
    """
    plugin, module, kind = FIXTURES[fixture]
    source = INNER_TESTS.replace('MODULE', module).replace('KIND', kind).replace('FIXTURE', fixture)
    pytester.makepyfile(test_inner=source)
    return run_inner_pytest(
        pytester=pytester,
        plugins=(plugin,),
        arguments=[str(pytester.path / 'test_inner.py')],
        timeout_seconds=SUBPROCESS_TIMEOUT_SECONDS,
    )


@pytest.mark.parametrize('fixture', FIXTURES)
def test_a_test_that_touched_no_cache_file_fails_and_one_that_did_passes(
    pytester: pytest.Pytester, fixture: str
) -> None:
    """Two tests that wrote a file pass; the one that touched nothing errors at teardown."""
    result = _run_inner_tests(pytester, fixture=fixture)

    result.assert_outcomes(passed=3, errors=1)
    result.stdout.fnmatch_lines(['*test_touches_nothing*', '*no file was written or read*'])
