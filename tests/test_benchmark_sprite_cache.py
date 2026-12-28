"""scripts/benchmark_sprite_cache.py times a cold sprite load, stage by stage, and exits honestly.

It loads every shipped sprite file (tracked, under ``src/``, QuickLook's fixtures left out) and
prints one row per group. It exits non-zero when no file matches or a shipped file does not load;
its timers wrap the loader's steps only while it runs.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pygame
import pytest
from scripts import benchmark_sprite_cache

from glitchygames.display_mode import set_display_mode
from glitchygames.exit_codes import ExitCode
from glitchygames.sprites import animated
from tests.ledger_repositories import git

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

SPRITE = '''[glitchygames]
kind = "sprite"
version = 1

[sprite]
name = "dot"
pixels = """
ab
"""

[colors."a"]
red = 10
green = 20
blue = 30

[colors."b"]
red = 40
green = 50
blue = 60
'''
NOT_A_COLOR_CHANNEL = SPRITE.replace('red = 10', 'red = 999')


@pytest.fixture
def display():
    """Give the sprite loader a display (nothing is drawn on it)."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


@pytest.fixture
def repository(display, tmp_path: Path) -> Path:
    """Return a git repository tracking a game's sprite, a mascot-demo one, and two left out.

    Returns:
        The repository.

    """
    git(repository=tmp_path, arguments=['init', '--quiet'])
    tracked = [
        'src/games/some-game/dot.toml',
        'src/demos/mascot-demo/art/dot.toml',
        'src/quicklook/tools/fixtures/dot.toml',
        'tests/fixtures/dot.toml',
    ]
    for name in tracked:
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        path.write_text(SPRITE, encoding='utf-8')
    git(repository=tmp_path, arguments=['add', *tracked])
    return tmp_path


def test_it_times_the_shipped_sprites_by_group_and_leaves_the_rest_out(repository, capsys):
    """A game's sprite and mascot-demo's each get a row of one sprite; QuickLook's and tests' no."""
    exit_code = benchmark_sprite_cache.benchmark(repository_root=repository, runs=1, match='')

    assert exit_code == ExitCode.SUCCESS
    rows = {
        line.split('  ')[0]: line for line in capsys.readouterr().out.splitlines() if 'ms' in line
    }
    assert set(rows) == {'mascot-demo', 'games, apps, engine assets'}
    for row in rows.values():
        assert (
            row.split()[-(len(benchmark_sprite_cache.STAGES) + 3)] == '1'
        )  # one sprite in each group
        assert 'n/a' not in row


def test_match_keeps_only_the_files_whose_path_holds_it(repository, capsys):
    """``--match`` narrows the run to one group's files."""
    exit_code = benchmark_sprite_cache.benchmark(
        repository_root=repository, runs=1, match='some-game'
    )

    assert exit_code == ExitCode.SUCCESS
    output = capsys.readouterr().out
    assert 'games, apps, engine assets' in output
    assert 'mascot-demo ' not in output


def test_no_matching_file_is_a_failure(repository, capsys):
    """A run that timed nothing says so and exits non-zero, never a table of zeros."""
    exit_code = benchmark_sprite_cache.benchmark(
        repository_root=repository, runs=1, match='nothing-is-called-this'
    )

    assert exit_code == ExitCode.MISSING_INPUT
    assert "no shipped sprite file matches 'nothing-is-called-this'" in capsys.readouterr().out


def test_a_shipped_file_that_does_not_load_fails_the_run(repository, capsys):
    """A refused file is listed by its path and the exit status is non-zero."""
    broken = repository / 'src/games/some-game/dot.toml'
    broken.write_text(NOT_A_COLOR_CHANNEL, encoding='utf-8')

    exit_code = benchmark_sprite_cache.benchmark(repository_root=repository, runs=1, match='')

    assert exit_code == ExitCode.UNUSABLE_INPUT
    assert 'FAIL src/games/some-game/dot.toml: ' in capsys.readouterr().out


def test_a_stage_this_code_lacks_prints_not_available(repository, capsys, mocker):
    """Run against an older tree, a stage whose step is missing reads ``n/a``, not 0.0 ms."""
    mocker.patch.object(
        benchmark_sprite_cache, 'stage_timers', return_value=contextlib.nullcontext({'parse'})
    )

    benchmark_sprite_cache.benchmark(repository_root=repository, runs=1, match='some-game')

    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith('games'))
    assert row.split().count('n/a') == len(benchmark_sprite_cache.STAGES) - 1


def test_a_missing_loader_step_is_left_out_of_the_stages(monkeypatch):
    """A timer is installed only for a step the loader has."""
    monkeypatch.delattr(animated.AnimatedSprite, '_frame_plan')

    with benchmark_sprite_cache.stage_timers(seconds_by_stage={}) as present:
        assert 'plan' not in present
        assert {'parse', 'frames', 'drawn'} <= present


def test_a_tree_without_frame_plans_times_no_image_stage_it_cannot_find(mocker):
    """An older tree has no ``frame_plan`` module: its image stage is the old step, or absent."""
    mocker.patch.object(benchmark_sprite_cache, 'has_frame_plans', return_value=False)

    with benchmark_sprite_cache.stage_timers(seconds_by_stage={}) as present:
        assert 'image' not in present  # this tree has neither frame_plan nor _create_toml_surface
        assert 'parse' in present


def test_this_tree_has_frame_plans():
    """The check answers yes where the module exists."""
    assert benchmark_sprite_cache.has_frame_plans() is True


def test_the_timers_leave_the_loader_as_they_found_it(repository):
    """The wrappers are removed when the run ends, so later loads are not timed or slowed."""
    before = {
        name: animated.AnimatedSprite.__dict__[name]
        for name in ('_frame_plan', '_create_optimized_surface', '_create_toml_frame')
    }

    benchmark_sprite_cache.benchmark(repository_root=repository, runs=1, match='')

    for name, original in before.items():
        assert animated.AnimatedSprite.__dict__[name] is original


def test_main_runs_on_this_repository_and_exits_zero(capsys):
    """The command-line entry loads the repository's own sprites and exits with status 0."""
    exit_code = benchmark_sprite_cache.main(['--runs', '1', '--match', 'dex.toml'])

    assert exit_code == ExitCode.SUCCESS
    assert 'games, apps, engine assets' in capsys.readouterr().out
