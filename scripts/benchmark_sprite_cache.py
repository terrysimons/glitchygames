"""Time a cold sprite load, stage by stage, over every shipped sprite file.

The measurement behind plans/2026-12-28-persistent-sprite-compile-cache.md: where a sprite's
cold load goes (``AnimatedSprite.load_text`` from an emptied ``ENGINE_SPRITE_CACHE``, what a
launch pays once per sprite) and what a warm load (the memory cache's hit) costs. Every sprite
file the repository tracks under ``src/`` is loaded, except QuickLook's (test fixtures for a
Swift viewer); the groups are the games, apps and engine assets, and mascot-demo's art (43
sprites of 224 frames each). Each file is loaded ``--runs`` times and its best run counts, so
the table reads what the code costs and not what else the machine was doing.

The stages are the loader's own steps, each wrapped with a timer:

- ``parse``: the TOML text to a document (``sprite_toml.parse_sprite_toml_with_repairs``);
- ``schema``: the document's checks (``validate_sprite_file``);
- ``plan``: the text to each frame's plan (rows, colors, pixel tuples: ``_plan_toml_animations``);
- ``frames``: the plans to frames (``_frames_from_plans``), of which ``image`` is the part that
  builds each frame's image (``create_alpha_surface`` and ``create_indexed_surface``);
- ``compile``: the sprite's compile pack (``_compile_of_this_load``);
- ``drawn``: every drawn surface the load builds (``_create_optimized_surface``: the compile's
  one per frame, and the load's own first image).

A stage this code does not have (the run is against an older tree) prints ``n/a``. Stage times
nest (``image`` is inside ``frames``, ``drawn`` mostly inside ``compile``), so they do not add
up to the cold load. A load that raises is listed and the run exits non-zero: a shipped
file must load.

Run: ``uv run python -m scripts.benchmark_sprite_cache [--runs 5] [--match TEXT]``; ``--match``
keeps only files whose path holds TEXT (``--match dex.toml`` is Zombies' kid). Nothing is
queued here: on a shared machine run it through the machine's queue, and read the load average
this prints before trusting the milliseconds.
"""

from __future__ import annotations

import argparse
import collections
import importlib
import importlib.util
import os
import platform
import sys
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING

from glitchygames.exit_codes import ExitCode
from glitchygames.testing.sprite_fingerprints import sprite_loading_display

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

DEFAULT_RUNS = 5
REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
# QuickLook's sprites are fixtures for a Swift viewer, not shipped art
NOT_SHIPPED_PREFIXES = ('src/quicklook/',)
SHIPPED_PREFIX = 'src/'
# Group name, by the path prefix that puts a file in it; the first match wins
GROUPS = (
    ('mascot-demo', 'src/demos/mascot-demo'),
    ('games, apps, engine assets', SHIPPED_PREFIX),
)
STAGES = ('parse', 'schema', 'plan', 'frames', 'image', 'compile', 'drawn')
MILLISECONDS = 1000.0


def _say(line: str) -> None:
    """Write one line of the report."""
    sys.stdout.write(f'{line}\n')


def shipped_sprite_files(*, repository_root: Path, match: str) -> list[Path]:
    """Return the shipped sprite files, found by content, whose path holds ``match``.

    Args:
        repository_root: The repository (a git checkout).
        match: Text the file's path (from the root) must hold; empty keeps every file.

    Returns:
        The files, in path order.
    """
    from glitchygames.testing.sprite_files import repository_sprite_files

    shipped: list[Path] = []
    for file in repository_sprite_files(repository_root=repository_root):
        relative = file.relative_to(repository_root).as_posix()
        if (
            relative.startswith(SHIPPED_PREFIX)
            and not relative.startswith(NOT_SHIPPED_PREFIXES)
            and match in relative
        ):
            shipped.append(file)
    return shipped


def group_of(*, relative: str) -> str:
    """Return the group a file's path belongs to.

    Returns:
        The group's name.
    """
    for name, prefix in GROUPS:
        if relative.startswith(prefix):
            return name
    return GROUPS[-1][0]


def has_frame_plans() -> bool:
    """Return whether this tree has ``glitchygames.sprites.frame_plan`` (an older one has not)."""
    return importlib.util.find_spec('glitchygames.sprites.frame_plan') is not None


@contextmanager
def stage_timers(*, seconds_by_stage: dict[str, float]) -> Generator[set[str]]:
    """Wrap each loader step so the time it takes is added to its stage's total, until leaving.

    Yields:
        The stages this code has (a stage whose step does not exist is left out).
    """
    from glitchygames.sprites import animated, sprite_toml

    # An older tree has no frame plans: its frame images were made by _create_toml_surface
    frame_plan = (
        importlib.import_module('glitchygames.sprites.frame_plan') if has_frame_plans() else None
    )

    steps: tuple[tuple[str, object | None, str], ...] = (
        ('parse', sprite_toml, 'parse_sprite_toml_with_repairs'),
        ('schema', animated, 'validate_sprite_file'),
        ('plan', animated.AnimatedSprite, '_plan_toml_animations'),
        ('frames', animated.AnimatedSprite, '_frames_from_plans'),
        ('image', frame_plan, 'create_alpha_surface'),
        ('image', frame_plan, 'create_indexed_surface'),
        ('image', animated.AnimatedSprite, '_create_toml_surface'),
        ('compile', animated.AnimatedSprite, '_compile_of_this_load'),
        ('drawn', animated.AnimatedSprite, '_create_optimized_surface'),
    )
    present: set[str] = set()
    originals: list[tuple[object, str, object]] = []
    for stage, owner, name in steps:
        if owner is None or not hasattr(owner, name):
            continue
        present.add(stage)
        original = owner.__dict__.get(name, getattr(owner, name))
        is_static = isinstance(original, staticmethod)
        function: Callable[..., object] = original.__func__ if is_static else original

        def timed(
            *args: object,
            _function: Callable[..., object] = function,
            _stage: str = stage,
            **kwargs: object,
        ) -> object:
            started = time.perf_counter()
            try:
                return _function(*args, **kwargs)
            finally:
                seconds_by_stage[_stage] += time.perf_counter() - started

        originals.append((owner, name, original))
        setattr(owner, name, staticmethod(wraps(function)(timed)) if is_static else timed)
    try:
        yield present
    finally:
        for owner, name, original in reversed(originals):
            setattr(owner, name, original)


def best_of(
    *, text: str, source_name: str, runs: int, seconds_by_stage: dict[str, float]
) -> dict[str, float]:
    """Load one sprite ``runs`` times, cold each time, and return its best run.

    Returns:
        The best cold run's seconds: ``cold``, ``warm`` and each stage's.
    """
    from glitchygames.sprites.animated import AnimatedSprite
    from glitchygames.sprites.compiled_sprites import ENGINE_SPRITE_CACHE

    best: dict[str, float] | None = None
    for _ in range(runs):
        ENGINE_SPRITE_CACHE.clear()
        seconds_by_stage.clear()
        started = time.perf_counter()
        AnimatedSprite().load_text(text=text, source_name=source_name)
        cold = time.perf_counter() - started
        stages = dict(seconds_by_stage)
        started = time.perf_counter()
        AnimatedSprite().load_text(text=text, source_name=source_name)
        warm = time.perf_counter() - started
        if best is None or cold < best['cold']:
            best = {'cold': cold, 'warm': warm, **stages}
        else:
            best['warm'] = min(best['warm'], warm)
    return best or {}


def benchmark(*, repository_root: Path, runs: int, match: str) -> ExitCode:
    """Load every shipped sprite file cold, print one row per group, and say how it went.

    A display must be set (a sprite load needs one): ``main`` sets one.

    Returns:
        ExitCode: SUCCESS; MISSING_INPUT when no file matches; UNUSABLE_INPUT when a file did
        not load.
    """
    files = shipped_sprite_files(repository_root=repository_root, match=match)
    if not files:
        _say(f'no shipped sprite file matches {match!r}')
        return ExitCode.MISSING_INPUT
    seconds_by_stage: dict[str, float] = collections.defaultdict(float)
    load_average = os.getloadavg()[0] if hasattr(os, 'getloadavg') else float('nan')
    _say(f'machine: {platform.node()} {platform.machine()} {platform.python_version()}')
    _say(f'load average at start: {load_average:.1f}; best of {runs} runs per file')
    totals: dict[str, dict[str, float]] = collections.defaultdict(
        lambda: collections.defaultdict(float)
    )
    failures: list[str] = []
    with stage_timers(seconds_by_stage=seconds_by_stage) as present:
        for file in files:
            relative = file.relative_to(repository_root).as_posix()
            try:
                best = best_of(
                    text=file.read_text(encoding='utf-8'),
                    source_name=str(file),
                    runs=runs,
                    seconds_by_stage=seconds_by_stage,
                )
            except (ValueError, OSError, KeyError, TypeError) as error:
                failures.append(f'{relative}: {error}')
                continue
            group = totals[group_of(relative=relative)]
            group['sprites'] += 1
            for name, seconds in best.items():
                group[name] += seconds
    columns = ('cold', *STAGES, 'warm')
    _say(f'\n{"group":28s} {"sprites":>8s} ' + ' '.join(f'{column:>9s}' for column in columns))
    for name, group in totals.items():
        cells = [
            f'{"n/a":>9s}'
            if column in STAGES and column not in present
            else f'{group[column] * MILLISECONDS:7.1f}ms'
            for column in columns
        ]
        _say(f'{name:28s} {int(group["sprites"]):8d} ' + ' '.join(cells))
    load_average = os.getloadavg()[0] if hasattr(os, 'getloadavg') else float('nan')
    _say(f'load average at end: {load_average:.1f}')
    for failure in failures:
        _say(f'FAIL {failure}')
    return ExitCode.UNUSABLE_INPUT if failures else ExitCode.SUCCESS


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the benchmark on this repository.

    Returns:
        The exit status.
    """
    parser = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    parser.add_argument('--runs', type=int, default=DEFAULT_RUNS, help='runs per file (best kept)')
    parser.add_argument('--match', default='', help='only files whose path holds this text')
    options = parser.parse_args(arguments)
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    with sprite_loading_display():
        return int(
            benchmark(repository_root=REPOSITORY_ROOT, runs=options.runs, match=options.match)
        )


if __name__ == '__main__':
    sys.exit(main())
