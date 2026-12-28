#!/usr/bin/env python3
"""Generate the docs site's performance pages from the run ledger (docs/quality/performance.md).

Design: plans/2026-10-23-recording-metrics-1-frame-performance-history.md. Every mkdocs build
runs this through the hook scripts/mkdocs_hooks.py, after the complexity graphs. The pages
themselves are the engine's ``performance-pages`` tool (glitchygames/replay/tools/
performance_pages.py, moved there in Part 3, Stage D, Task D7); this script keeps only what is
our docs site's:

1. where the pages go: docs/<the published ledger's directory> (``METRICS_DIR``: our
   ``[tool.glitchygames]`` ``published-ledger`` is ``origin/gh-pages:quality/metrics/
   replay-ledger.jsonl``), so the deploy publishes the merged ledger at the path it is read back
   from: publishing is how the history persists. The engine merges our row files, the ledger
   published with the site (``git show`` of the local ref; a missing ref or file is an empty
   ledger, and nothing is fetched here: ``nox -s docs-deploy`` fetches first) and the rows
   ``nox -s replay-metrics`` measured since (our ``pending-ledger``), and writes the ledger file
   and one graph page per recording. Rows measured on uncommitted changes are left out of a
   published build (``include_uncommitted_changes`` False: the hook's ``gh-deploy``) and shown,
   labelled, in a local one; they stay in the pending file, since ``glitchygames
   clear-published`` removes only rows gh-pages holds;
2. the snippet docs/quality/performance.md includes (``performance_graphs.md``,
   ``performance_snippet``): the latest measurement of each recording on each machine, then
   the explorer (one chart with pickers for the recording, grouped by game, the chart, the
   statistics and the machines; docs/js/performance.js draws it from
   ``performance-explorer.json``, ``explorer_data``; ``?game=`` in the page's address picks
   a game's first recording, so a game can be linked), then a link to each recording's own
   graph page, by game.

Our settings are read once, from this repository's pyproject.toml, for the docs paths; the
functions are given them (``settings=``), never read them for another project.

Usage:
    uv run python scripts/generate_performance_graphs.py

Output (gitignored): docs/quality/metrics/
"""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
import tomllib
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from pydantic import BaseModel, ConfigDict, ValidationError

from glitchygames.checks import required
from glitchygames.code_tree import commit_code_tree, landed_commits, run_git
from glitchygames.recording_metrics import (
    MILLISECONDS_PER_SECOND,
    SHORT_COMMIT_DIGITS,
    LedgerRow,
    PlacedRow,
    PlacementCounts,
    fps_from_seconds,
    parse_ledger,
    place_rows,
    short_commit,
)
from glitchygames.replay.tools.performance_pages import (
    PLOTLY_JS_URL,
    SERIES_COLORS_DARK,
    SERIES_COLORS_LIGHT,
    LedgerInputs,
    UnreadableLedgerError,
    build_performance_pages,
    recording_charts,
    write_if_changed,
)
from glitchygames.replay.tools.settings import ProjectSettings, load_project_settings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from types import ModuleType

    from glitchygames.recording_history import RunSummary
    from glitchygames.recording_metrics import PerformanceSeries

LOG = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# This repository's [tool.glitchygames]: the ledgers, what a code tree holds, the moved recordings
PROJECT_SETTINGS = load_project_settings(project_root=PROJECT_ROOT)


def published_ledger_path(*, settings: ProjectSettings) -> str:
    """Return where the project publishes its ledger (the path of its ``published-ledger``).

    Args:
        settings: The project's settings.

    Returns:
        The path on the published ref.

    Raises:
        ValueError: If the project publishes no ledger (the docs pages are generated beside it).

    """
    path = settings.published_ledger_path
    if path is None:
        message = (
            '[tool.glitchygames] has no published-ledger: the performance pages are generated '
            'beside the published ledger'
        )
        raise ValueError(message)
    return path


# Where the deploy publishes the ledger on gh-pages (our published-ledger's path)
PUBLISHED_LEDGER_PATH = published_ledger_path(settings=PROJECT_SETTINGS)
# docs/<the published ledger's directory>: the deploy publishes it at PUBLISHED_LEDGER_PATH
METRICS_DIR = PROJECT_ROOT / 'docs' / Path(PUBLISHED_LEDGER_PATH).parent
LEDGER_NAME = Path(PUBLISHED_LEDGER_PATH).name
PENDING_LEDGER_PATH = PROJECT_ROOT / PROJECT_SETTINGS.pending_ledger
SNIPPET_NAME = 'performance_graphs.md'
# The page is served at quality/performance/ (mkdocs use_directory_urls), the graphs at
# quality/metrics/
GRAPHS_URL_FROM_PAGE = '../metrics'
# A markdown link is resolved from the page's source (docs/quality/performance.md) instead
LEDGER_LINK_FROM_PAGE_SOURCE = f'{METRICS_DIR.name}/{LEDGER_NAME}'
# What the page's explorer draws (docs/js/performance.js), written beside the graph pages
EXPLORER_DATA_NAME = 'performance-explorer.json'
# The synced copy of the performance bucket (``performance_store.DEFAULT_MIRROR``): what
# ``performance_store sync`` mirrors. mkdocs loads this file by path, so it cannot import the
# store: tests/test_generate_performance_graphs.py holds these equal to the store's own
MIRROR_DIRECTORY = PROJECT_ROOT / '.cache' / 'performance-rows'
# The mirror's row objects (``performance_store.ROWS_PREFIX``) and its placements manifest
# (``performance_store.PLACEMENTS_KEY``), as their keys name them
MIRROR_ROWS_PREFIX = 'replay-rows/v1/'
MIRROR_MANIFEST_KEY = 'history/v1/placements.jsonl'
# The module holding the manifest's one line format, loaded by path (see _placement_manifest_module)
PLACEMENT_MANIFEST_MODULE_NAME = 'placement_manifest_script'
ROW_OBJECT_SUFFIX = '.json'
# What a build with no synced rows shows in the explorer's place (docs/js/performance.js)
PLACEHOLDER_HEADING = 'Performance measurements are not in this build.'
PLACEHOLDER_NOTICE = (
    'No synced measurements: this build read no copy of the performance store. A pull request '
    'builds without one; locally, `nox -s docs-serve` syncs it when you are logged in.'
)
# A game's recordings live under src/games/<its directory>/
GAMES_PATH_PARTS = ('src', 'games')
# Where a recording outside that goes, so that it is still on the page
OTHER_RECORDINGS_SLUG = 'other-recordings'
OTHER_RECORDINGS_NAME = 'Other recordings'


class RowSource(StrEnum):
    """Where the pages' rows come from."""

    # The row files in git, the ledger published on gh-pages and the pending rows (today's path)
    GIT_HISTORY = 'git-history'
    # The synced copy of the performance bucket (``MIRROR_DIRECTORY``), placed at main's commits
    BUCKET = 'bucket'


# The one choice of source. Sub-plan 5's Task 6 (the cutover) flips it to BUCKET, deletes the row
# files from the tip and removes the GIT_HISTORY path; until then the bucket path is built and
# tested but not chosen (plans/2026-12-12-performance-data-in-s3-5-docs-from-the-bucket.md).
# noxfile.py reads this line (``_performance_row_source``) to decide whether a deploy syncs
ROW_SOURCE: Final = RowSource.GIT_HISTORY


class MachineCoverage(BaseModel):
    """How far one machine's measurements reach on main.

    Attributes:
        machine: The machine label (``LedgerRow.machine``).
        newest_commit: The newest main commit the machine has rows for (None: none placed).
        has_tip_code_tree: Whether the machine has rows for main's tip code tree, so a docs-only
            merge after its measurement leaves it current.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    machine: str
    newest_commit: str | None
    has_tip_code_tree: bool


class PerformancePage(BaseModel):
    """What one generation produced.

    Attributes:
        rows: Ledger rows after merging.
        repository_rows: Row files read from the repository (quality/replay-ledger/), landed or
            not.
        published_rows: Rows read from the published ledger.
        pending_rows: Rows read from the pending file.
        unreadable_lines: Lines of either that were not a readable row (skipped).
        graph_pages: The graph pages, one per recording.
        written: The files whose text changed (and were written).
        removed: Graph pages removed (their recording left the ledger).
        source: Where the rows came from.
        placed_rows: Rows placed at main commits from the bucket's mirror (0 from git history).
        newest_measured_at: When the newest row was measured (None without rows).
        behind_main: Each machine that lacks measurements for main's tip (empty from git history).
        synced: Whether a mirror was there (a BUCKET build without one wrote the placeholder).
        tip_commit: Main's tip, which ``behind_main`` is measured against (None: not looked up).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    rows: int
    repository_rows: int
    published_rows: int
    pending_rows: int
    unreadable_lines: int
    graph_pages: tuple[str, ...]
    written: tuple[str, ...]
    removed: tuple[str, ...]
    source: RowSource = RowSource.GIT_HISTORY
    placed_rows: int = 0
    newest_measured_at: str | None = None
    behind_main: tuple[MachineCoverage, ...] = ()
    synced: bool = True
    tip_commit: str | None = None


class GameGraphs(BaseModel):
    """One game's entry in the page's list.

    Attributes:
        slug: Its directory under src/games/, which names it in the page's URL.
        name: What the list shows.
        pages: Each of its recordings' graph page name.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    slug: str
    name: str
    pages: dict[str, str]


def _game_slug(*, recording: str) -> str:
    parts = PurePosixPath(recording).parts
    games_parts = len(GAMES_PATH_PARTS)
    if parts[:games_parts] == GAMES_PATH_PARTS and len(parts) > games_parts + 1:
        return parts[games_parts]
    return OTHER_RECORDINGS_SLUG


def _game_name(*, slug: str, project_root: Path) -> str:
    """Return a game's name: its package description up to the colon, or else its directory.

    Returns:
        The name.

    """
    if slug == OTHER_RECORDINGS_SLUG:
        return OTHER_RECORDINGS_NAME
    pyproject = project_root.joinpath(*GAMES_PATH_PARTS, slug, 'pyproject.toml')
    if not pyproject.is_file():
        return slug
    description = tomllib.loads(pyproject.read_text(encoding='utf-8'))['project']['description']
    name, separator, _ = description.partition(':')
    return name if separator else slug


def games_with_graphs(*, pages: dict[str, str], project_root: Path) -> list[GameGraphs]:
    """Return the games the recordings belong to, by name.

    Args:
        pages: Each recording's graph page name.
        project_root: The repository, whose games name themselves.

    Returns:
        One entry per game, its recordings in the order given.

    """
    pages_by_slug: dict[str, dict[str, str]] = {}
    for recording, page_name in pages.items():
        pages_by_slug.setdefault(_game_slug(recording=recording), {})[recording] = page_name
    games = [
        GameGraphs(
            slug=slug, name=_game_name(slug=slug, project_root=project_root), pages=game_pages
        )
        for slug, game_pages in pages_by_slug.items()
    ]
    return sorted(games, key=lambda game: game.name.casefold())


class BucketPlacement(BaseModel):
    """The mirror's rows, placed at main commits (``bucket_placed_rows``).

    Attributes:
        rows: The rows shown, each at its main commit.
        manifest_placed: Rows placed by the placements manifest.
        commit_placed: Rows placed by the commit they recorded (``place_rows``).
        manifest_missing: Manifest lines naming a key the mirror lacks (not shown).
        counts: How many rows were placed and dropped, the manifest's drops included.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    rows: tuple[PlacedRow, ...]
    manifest_placed: int
    commit_placed: int
    manifest_missing: int
    counts: PlacementCounts


def _placement_manifest_module() -> ModuleType:
    """Return ``placement_manifest`` (the manifest's one format), loaded by path from here.

    The mkdocs hook loads this script by path and cannot import ``scripts.*``; the module imports
    only pydantic, so a docs build needs nothing else for it.

    Returns:
        The module (loaded once, then reused).

    Raises:
        ImportError: The module can't be loaded.

    """
    loaded = sys.modules.get(PLACEMENT_MANIFEST_MODULE_NAME)
    if loaded is not None:
        return loaded
    path = Path(__file__).resolve().with_name('placement_manifest.py')
    specification = importlib.util.spec_from_file_location(PLACEMENT_MANIFEST_MODULE_NAME, path)
    if specification is None or specification.loader is None:
        message = f'{path} is not a loadable Python module'
        raise ImportError(message)
    module = importlib.util.module_from_spec(specification)
    sys.modules[PLACEMENT_MANIFEST_MODULE_NAME] = module
    specification.loader.exec_module(module)
    return module


class PlacementManifestError(ValueError):
    """The placements manifest is missing, or holds a line that is not one, or a key twice.

    A page built from the bucket refuses to go on: without the manifest every off-main and
    no-commit row would silently drop (review of 2026-12-28), and a bad line would place its row
    by luck.
    """


def read_manifest(*, mirror: Path) -> dict[str, str]:
    """Read the placements manifest the sync mirrored: object key -> main commit.

    One ``placement_manifest.PlacementLine`` per line (sub-plan 4's migration writes it once): the
    commit is a full commit hash, or ``NO_COMMIT``.

    Args:
        mirror: The mirror's root.

    Returns:
        The placements (empty when the mirror holds no manifest: ``bucket_placed_rows`` decides
        whether that is allowed).

    Raises:
        PlacementManifestError: A line is not a placement line, or a key is named twice.

    """
    path = mirror / MIRROR_MANIFEST_KEY
    if not path.is_file():
        return {}
    manifest_module = _placement_manifest_module()
    manifest: dict[str, str] = {}
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), start=1):
        if not line.strip():
            continue
        try:
            placement = manifest_module.parse_placement_line(line=line)
        except ValidationError as error:
            # Not JSON, or not a line of the format (a commit that is neither a hash nor NO_COMMIT)
            message = (
                f'line {number} of the placements manifest ({MIRROR_MANIFEST_KEY}) is not a '
                f'placement line: {error.error_count()} problems'
            )
            raise PlacementManifestError(message) from error
        if placement.key in manifest:
            message = (
                f'line {number} of the placements manifest ({MIRROR_MANIFEST_KEY}) names '
                f'{placement.key} a second time'
            )
            raise PlacementManifestError(message)
        manifest[placement.key] = placement.commit
    return manifest


def _mirrored_rows(*, mirror: Path) -> dict[str, tuple[LedgerRow, ...]]:
    """Read every row object of the mirror, by its object key, in key order.

    Returns:
        Object key -> its rows (a line that is not a row is skipped).

    Raises:
        UnreadableLedgerError: A row object can't be read (the build stops: a skipped object
            would read as a measurement that never happened).

    """
    keyed: dict[str, tuple[LedgerRow, ...]] = {}
    unreadable_lines = 0
    for path in sorted((mirror / MIRROR_ROWS_PREFIX).glob(f'**/*{ROW_OBJECT_SUFFIX}')):
        try:
            parsed = parse_ledger(text=path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError) as error:
            raise UnreadableLedgerError(path=path, cause=error) from error
        unreadable_lines += parsed.unreadable_lines
        keyed[path.relative_to(mirror).as_posix()] = tuple(parsed.rows)
    if unreadable_lines:
        LOG.warning('Skipped %d unreadable lines of the synced rows', unreadable_lines)
    return keyed


def bucket_placed_rows(*, mirror: Path, main_commits: Mapping[str, str]) -> BucketPlacement:
    """Place the mirror's rows at main commits: the manifest first, then each row's own commit.

    A key the manifest names is placed at the manifest's commit (a historical row: whatever
    commit it recorded, whether or not it measured uncommitted changes), dated from
    ``main_commits``. A manifest row at ``NO_COMMIT``, or at a commit not on main, is shown as it
    was recorded (``PlacedRow`` with no commit): today's page shows such rows as they are, and the
    migration places each row where today's page shows it. Every other row goes through
    ``place_rows``: shown when its recorded commit is on main and it measured no uncommitted
    changes. A manifest line naming a key the mirror lacks is counted and logged.

    Args:
        mirror: The mirror's root (``MIRROR_DIRECTORY``).
        main_commits: Full commit hash -> commit date, every commit on main
            (``code_tree.landed_commits``).

    Returns:
        The placed rows and how they were placed.

    Raises:
        PlacementManifestError: Row objects with no manifest, a manifest line that is not one, or
            a key named twice: the page is not built.

    A row object that can't be read raises ``UnreadableLedgerError`` (see ``_mirrored_rows``).

    """
    manifest_module = _placement_manifest_module()
    manifest = read_manifest(mirror=mirror)
    keyed = _mirrored_rows(mirror=mirror)
    if keyed and not (mirror / MIRROR_MANIFEST_KEY).is_file():
        message = (
            f'the synced copy holds {len(keyed)} row objects but no placements manifest '
            f'({MIRROR_MANIFEST_KEY}): without it every row that is off main or names no commit '
            'would drop. Sync with --include-placements (the migration writes the manifest once).'
        )
        raise PlacementManifestError(message)
    manifest_rows: list[PlacedRow] = []
    unmanifested: list[LedgerRow] = []
    for key, rows in keyed.items():
        commit = manifest.get(key)
        if commit is None:
            unmanifested.extend(rows)
        elif commit == manifest_module.NO_COMMIT or commit not in main_commits:
            # Shown as recorded, as today's page shows it: a row that names no commit, or a
            # published one whose commit never landed on main (owner: match today's page)
            manifest_rows.extend(PlacedRow(row=row, commit=None, committed_at=None) for row in rows)
        else:
            manifest_rows.extend(
                PlacedRow(row=row, commit=commit, committed_at=main_commits[commit]) for row in rows
            )
    commit_rows, commit_counts = place_rows(rows=unmanifested, main_commits=main_commits)
    manifest_missing = len(manifest.keys() - keyed.keys())
    if manifest_missing:
        LOG.warning(
            'The placements manifest names %d keys the synced rows lack (not shown)',
            manifest_missing,
        )
    return BucketPlacement(
        rows=(*manifest_rows, *commit_rows),
        manifest_placed=len(manifest_rows),
        commit_placed=len(commit_rows),
        manifest_missing=manifest_missing,
        counts=PlacementCounts(
            placed=len(manifest_rows) + len(commit_rows),
            dropped_off_main=commit_counts.dropped_off_main,
            dropped_uncommitted=commit_counts.dropped_uncommitted,
        ),
    )


def _instant(text: str) -> datetime:
    """Return an ISO 8601 time as an aware instant (a naive one is taken as UTC)."""
    instant = datetime.fromisoformat(text)
    return instant if instant.tzinfo is not None else instant.replace(tzinfo=UTC)


def machine_coverage(
    *, rows: Sequence[PlacedRow], tip_commit: str, tip_code_tree: str
) -> list[MachineCoverage]:
    """Return how far each machine's placed rows reach: its newest main commit, and the tip.

    A machine has the tip when a row of it is placed at the tip commit or measured the tip's
    code tree: a docs-only merge after its measurement changes no code, so it is not behind.

    Args:
        rows: The placed rows.
        tip_commit: Main's tip.
        tip_code_tree: The tip's code tree (``code_tree.commit_code_tree``).

    Returns:
        One entry per machine with rows, by machine name.

    """
    newest: dict[str, tuple[datetime, str]] = {}
    has_tip: dict[str, bool] = {}
    for placed in rows:
        if placed.commit is None or placed.committed_at is None:
            continue  # shown at no commit: it reaches no commit
        machine = placed.row.machine
        instant = _instant(placed.committed_at)
        if machine not in newest or instant > newest[machine][0]:
            newest[machine] = (instant, placed.commit)
        has_tip[machine] = has_tip.get(machine, False) or (
            placed.commit == tip_commit or placed.row.code_tree == tip_code_tree
        )
    return [
        MachineCoverage(
            machine=machine, newest_commit=newest[machine][1], has_tip_code_tree=has_tip[machine]
        )
        for machine in sorted(newest)
    ]


def _cell_milliseconds(seconds: float) -> str:
    return f'{seconds * MILLISECONDS_PER_SECOND:.3f}'


def _cell_fps(*, paced: bool, summary: RunSummary) -> str:
    """Return a run's FPS cell: its average, then its 5% low and 5% high when it has them.

    The same FPS the graphs plot (docs/quality/performance.md, "FPS by commit"): a live (paced)
    run's achieved FPS, 1 / its frame times; a replay's headroom, 1 / its processing times.

    Args:
        paced: Whether the run paced its frames (a live recording) or not (a replay).
        summary: The run's summary.

    Returns:
        ``110 (77-337)``, whole frames per second; the average alone when either slice is
        unknown; empty when the average is (a live run without frame times, or from before
        their mean).

    """
    if paced:
        frame_time = summary.frame_time
        if frame_time is None:
            return ''
        mean_seconds = frame_time.mean_seconds
        slowest_seconds = frame_time.slowest_5_percent_mean_seconds
        fastest_seconds = frame_time.fastest_5_percent_mean_seconds
    else:
        mean_seconds = summary.mean_processing_seconds
        slowest_seconds = summary.slowest_5_percent_mean_processing_seconds
        fastest_seconds = summary.fastest_5_percent_mean_processing_seconds
    average = fps_from_seconds(seconds=mean_seconds)
    if average is None:
        return ''
    low = fps_from_seconds(seconds=slowest_seconds)
    high = fps_from_seconds(seconds=fastest_seconds)
    if low is None or high is None:
        return f'{average:.0f}'
    return f'{average:.0f} ({low:.0f}-{high:.0f})'


def latest_table(*, series_list: Sequence[PerformanceSeries]) -> list[str]:
    """Return the markdown table of each series' latest measurement.

    Its FPS column is the FPS the explorer's FPS chart plots (``_cell_fps``): a live run's
    achieved FPS, a replay's headroom, each its average with the 5% low and 5% high.

    Returns:
        The table's lines.

    """
    lines = [
        (
            '| Recording | Machine | Commit | Frames | p50 ms | p99 ms | Max ms | Over budget | '
            'FPS (5% low-high) |'
        ),
        '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |',
    ]
    for series in series_list:
        row = series.rows[-1]
        # performance_series keeps only summarised rows
        summary = required(row.summary, what="the series' latest summary")
        commit = short_commit(run=row.run) or ''
        if row.measured_uncommitted_changes:
            commit = f'{commit} (uncommitted changes)'
        over_budget = '' if summary.frames_over_budget is None else str(summary.frames_over_budget)
        lines.append(
            f'| `{series.recording}` | {series.label} | `{commit}` | {summary.measured_frames} | '
            f'{_cell_milliseconds(summary.p50_processing_seconds)} | '
            f'{_cell_milliseconds(summary.p99_processing_seconds)} | '
            f'{_cell_milliseconds(summary.max_processing_seconds)} | {over_budget} | '
            f'{_cell_fps(paced=series.paced, summary=summary)} |'
        )
    return lines


def explorer_data(
    *, series_list: Sequence[PerformanceSeries], games: Sequence[GameGraphs]
) -> dict[str, Any]:
    """Return what the page's explorer draws: each recording's charts, as its graph page has them.

    The charts are the engine's (``recording_charts``, over the recording's series in the order
    its graph page groups them, so each trace's ``meta`` slot indexes ``series``), less the
    heatmaps, which stay on the recording's own page (``page``).

    Args:
        series_list: Every series.
        games: The games and their recordings' graph pages (``games_with_graphs``), in the
            order the explorer offers them.

    Returns:
        The plotly.js URL, the series palettes and one entry per recording, naming its game
        (``game``: the slug the page's ``?game=`` takes; ``game_name``: what the picker shows).

    """
    recordings: list[dict[str, Any]] = []
    offered = [(game, recording, name) for game in games for recording, name in game.pages.items()]
    for recording_game, recording, name in offered:
        recording_series = [series for series in series_list if series.recording == recording]
        charts = recording_charts(series_list=recording_series)
        del charts['heatmaps']
        recordings.append({
            'game': recording_game.slug,
            'game_name': recording_game.name,
            'recording': recording,
            'page': name,
            'series': [series.label for series in recording_series],
            'charts': charts,
        })
    return {
        'plotly': PLOTLY_JS_URL,
        'colors': {'light': list(SERIES_COLORS_LIGHT), 'dark': list(SERIES_COLORS_DARK)},
        'recordings': recordings,
    }


def performance_snippet(
    *,
    page: PerformancePage,
    series_list: Sequence[PerformanceSeries],
    games: Sequence[GameGraphs],
) -> str:
    """Return the markdown docs/quality/performance.md includes.

    Args:
        page: The generation's counts.
        series_list: Every series.
        games: The games and their recordings' graph pages (``games_with_graphs``).

    Returns:
        The markdown.

    """
    lines = [built_from_line(page=page), '']
    if page.source is RowSource.BUCKET:
        lines.extend(behind_main_lines(page=page))
    if not series_list:
        lines.append(
            'No measurements yet: `nox -s replay-metrics` measures the recordings on this machine.'
        )
        return '\n'.join(lines) + '\n'
    lines.extend((
        '## Latest measurements',
        '',
        *latest_table(series_list=series_list),
        '',
    ))
    # One explorer instead of a frame per recording (docs/js/performance.js fills it)
    lines.extend((
        '## Explore',
        '',
        explorer_element(),
        '',
        '## Each recording on its own page',
        '',
        'Every chart at once, with the slowest-frame heatmap per machine:',
        '',
    ))
    lines.extend(
        f'- {game.name}: [`{recording}`]({METRICS_DIR.name}/{name})'
        for game in games
        for recording, name in game.pages.items()
    )
    lines.append('')
    return '\n'.join(lines)


def explorer_element() -> str:
    """Return the page's explorer element, which docs/js/performance.js fills.

    Returns:
        The HTML.

    """
    return (
        f'<div class="performance-explorer" '
        f'data-source="{GRAPHS_URL_FROM_PAGE}/{EXPLORER_DATA_NAME}" '
        f'data-pages="{GRAPHS_URL_FROM_PAGE}/"></div>'
    )


def built_from_line(*, page: PerformancePage) -> str:
    """Return the line saying what the page was built from.

    From the bucket's rows: how many and when the newest was measured; never the bucket's name
    or the account (the master plan's decision 11).

    Returns:
        The markdown line.

    """
    ledger_link = f'The ledger: [{LEDGER_NAME}]({LEDGER_LINK_FROM_PAGE_SOURCE}).'
    if page.source is RowSource.GIT_HISTORY:
        return (
            f'Generated from {page.rows} ledger rows ({page.repository_rows} in the repository, '
            f'{page.published_rows} published, {page.pending_rows} pending). {ledger_link}'
        )
    newest = 'none yet' if page.newest_measured_at is None else page.newest_measured_at
    return (
        f'Built from {page.rows} measurements in the performance store, the newest measured at '
        f'{newest}. {ledger_link}'
    )


def behind_main_lines(*, page: PerformancePage) -> list[str]:
    """Return one line per machine whose measurements stop short of main's tip.

    Returns:
        The markdown lines, each followed by a blank line at the end (none for no machine).

    """
    if page.tip_commit is None or not page.behind_main:
        return []
    tip = page.tip_commit[:SHORT_COMMIT_DIGITS]
    lines = [
        (
            f'- {coverage.machine}: no measurement for `{tip}` yet'
            + (
                ''
                if coverage.newest_commit is None
                else f' (newest: `{coverage.newest_commit[:SHORT_COMMIT_DIGITS]}`)'
            )
        )
        for coverage in page.behind_main
    ]
    return [*lines, '']


def placeholder_snippet() -> str:
    """Return the markdown a build with no synced rows includes in place of the pages.

    ``PLACEHOLDER_HEADING``, then the explorer element, whose data (``placeholder_data``) makes
    the explorer show the notice: the built page passes the docs hook's explorer check
    (``missing_explorer_files``) as a deployed one does.

    Returns:
        The markdown.

    """
    return '\n'.join((f'**{PLACEHOLDER_HEADING}**', '', explorer_element(), ''))


def placeholder_data() -> dict[str, Any]:
    """Return the explorer's data for a build with no synced rows: no recordings, the notice.

    Returns:
        The data.

    """
    return {
        'placeholder': PLACEHOLDER_NOTICE,
        'plotly': PLOTLY_JS_URL,
        'colors': {'light': list(SERIES_COLORS_LIGHT), 'dark': list(SERIES_COLORS_DARK)},
        'recordings': [],
    }


class RowLocation(BaseModel):
    """Where a build's rows come from.

    Attributes:
        source: The kind of source (``ROW_SOURCE`` for ours).
        mirror: The synced copy of the performance bucket (``MIRROR_DIRECTORY`` for ours); a
            ``BUCKET`` build without it (no directory) writes the placeholder and calls no AWS.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    source: RowSource
    mirror: Path


class PageRequest(BaseModel):
    """What one generation is asked to build (``generate_performance_page``'s arguments).

    Attributes:
        project_root: The repository.
        settings: Its settings.
        metrics_directory: Where the files go.
        pending_path: The pending rows.
        include_uncommitted_changes: A local build.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    project_root: Path
    settings: ProjectSettings
    metrics_directory: Path
    pending_path: Path
    include_uncommitted_changes: bool


def generate_performance_page(
    *,
    project_root: Path,
    settings: ProjectSettings,
    metrics_directory: Path,
    pending_path: Path,
    include_uncommitted_changes: bool,
) -> PerformancePage:
    """Write the engine's performance pages, then the snippet (see the module docstring).

    The rows come from this repository's ``ROW_SOURCE`` (and ``MIRROR_DIRECTORY``), read when
    called; ``generate_pages_from`` takes them as an argument.

    Args:
        project_root: The repository (its published ref holds the published ledger).
        settings: Its settings (the ledger directory, code-tree paths, published ledger and
            moved recordings): ``PROJECT_SETTINGS`` for ours.
        metrics_directory: Where the files go (created when missing).
        pending_path: The pending rows.
        include_uncommitted_changes: Keep rows that measured other code than their commit
            (``LedgerRow.from_uncommitted_changes``), labelled: a local build. False for a
            build that is published: they leave the ledger file and every graph.

    Returns:
        What was generated.

    """
    return generate_pages_from(
        request=PageRequest(
            project_root=project_root,
            settings=settings,
            metrics_directory=metrics_directory,
            pending_path=pending_path,
            include_uncommitted_changes=include_uncommitted_changes,
        ),
        rows_from=RowLocation(source=ROW_SOURCE, mirror=MIRROR_DIRECTORY),
    )


def generate_pages_from(*, request: PageRequest, rows_from: RowLocation) -> PerformancePage:
    """Write the pages from the rows' source: git history, or the bucket's synced copy.

    Args:
        request: What to build.
        rows_from: Where the rows come from.

    Returns:
        What was generated.

    """
    if rows_from.source is RowSource.GIT_HISTORY:
        return build_pages(request=request, placement=None)
    if not rows_from.mirror.is_dir():
        return write_placeholder(request=request)
    return build_pages(
        request=request,
        placement=main_placement(
            project_root=request.project_root,
            settings=request.settings,
            mirror=rows_from.mirror,
        ),
    )


class MainPlacement(BaseModel):
    """The mirror's rows placed against main, and how far each machine reaches (BUCKET source).

    Attributes:
        placement: The rows placed at main commits.
        tip_commit: Main's tip.
        behind_main: The machines lacking the tip's code tree.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    placement: BucketPlacement
    tip_commit: str
    behind_main: tuple[MachineCoverage, ...]


def main_placement(*, project_root: Path, settings: ProjectSettings, mirror: Path) -> MainPlacement:
    """Place the mirror's rows against the project's landed ref (``settings.landed_ref``).

    Args:
        project_root: The repository (a full clone with the landed ref: ``landed_commits``).
        settings: Its settings.
        mirror: The synced copy of the performance bucket.

    Returns:
        The placement and each machine's reach.

    """
    main_commits = landed_commits(repository=project_root, landed_ref=settings.landed_ref)
    placement = bucket_placed_rows(mirror=mirror, main_commits=main_commits)
    tip_commit = run_git(repository=project_root, arguments=['rev-parse', settings.landed_ref])
    tip_code_tree = commit_code_tree(
        repository=project_root, commit=tip_commit, paths=settings.code_tree_paths
    )
    coverage = machine_coverage(
        rows=placement.rows, tip_commit=tip_commit, tip_code_tree=tip_code_tree
    )
    return MainPlacement(
        placement=placement,
        tip_commit=tip_commit,
        behind_main=tuple(machine for machine in coverage if not machine.has_tip_code_tree),
    )


def newest_measured_at(*, rows: Sequence[LedgerRow]) -> str | None:
    """Return when the newest row was measured, as it was recorded.

    Returns:
        The row's ``measured_at``, or None without rows.

    """
    if not rows:
        return None
    return max(rows, key=lambda row: _instant(row.run.measured_at)).run.measured_at


def build_pages(*, request: PageRequest, placement: MainPlacement | None) -> PerformancePage:
    """Build the engine's pages and our snippet from git history, or from placed bucket rows.

    Args:
        request: What to build.
        placement: The bucket's rows placed against main (None: git history).

    Returns:
        What was generated.

    """
    # The engine's one build: a deploy's pages are glitchygames performance-pages --published's
    build = build_performance_pages(
        ledger=LedgerInputs(
            project_root=request.project_root,
            settings=request.settings,
            pending_path=request.pending_path,
            placed_rows=None if placement is None else placement.placement.rows,
        ),
        directory=request.metrics_directory,
        published=not request.include_uncommitted_changes,
    )
    sources, pages = build.sources, build.pages
    counts = PerformancePage(
        rows=len(sources.rows),
        repository_rows=sources.repository_rows,
        published_rows=sources.published_rows,
        pending_rows=sources.pending_rows,
        unreadable_lines=sources.unreadable_lines,
        graph_pages=tuple(pages.pages.values()),
        written=pages.written,
        removed=pages.removed,
        source=RowSource.GIT_HISTORY if placement is None else RowSource.BUCKET,
        placed_rows=sources.placed_rows,
        newest_measured_at=newest_measured_at(rows=sources.rows),
        behind_main=() if placement is None else placement.behind_main,
        tip_commit=None if placement is None else placement.tip_commit,
    )
    games = games_with_graphs(pages=pages.pages, project_root=request.project_root)
    explorer = json.dumps(
        explorer_data(series_list=pages.series, games=games), separators=(',', ':')
    )
    snippet = performance_snippet(page=counts, series_list=pages.series, games=games)
    return write_snippet_files(
        counts=counts,
        metrics_directory=request.metrics_directory,
        explorer=explorer,
        snippet=snippet,
    )


def write_snippet_files(
    *, counts: PerformancePage, metrics_directory: Path, explorer: str, snippet: str
) -> PerformancePage:
    """Write the explorer's data and the snippet, each only when its text changed.

    Returns:
        The counts, with the files written added.

    """
    written = [
        name
        for name, text in ((EXPLORER_DATA_NAME, explorer), (SNIPPET_NAME, snippet))
        if write_if_changed(path=metrics_directory / name, text=text)
    ]
    if written:
        counts = counts.model_copy(update={'written': (*counts.written, *written)})
    return counts


def write_placeholder(*, request: PageRequest) -> PerformancePage:
    """Write the placeholder: a build with no synced rows (a pull request's) shows a notice.

    The engine builds an empty ledger first, so no graph page of an earlier build is left in the
    site; then the explorer's data and the snippet say nothing was synced. No AWS, no git.

    Args:
        request: What to build.

    Returns:
        What was generated.

    """
    build = build_performance_pages(
        ledger=LedgerInputs(
            project_root=request.project_root,
            settings=request.settings,
            pending_path=request.pending_path,
            placed_rows=(),
        ),
        directory=request.metrics_directory,
        # Published: a local build's pending rows would otherwise make the "placeholder" a page
        published=True,
    )
    counts = PerformancePage(
        rows=0,
        repository_rows=0,
        published_rows=0,
        pending_rows=0,
        unreadable_lines=0,
        graph_pages=(),
        written=build.pages.written,
        removed=build.pages.removed,
        source=RowSource.BUCKET,
        synced=False,
    )
    return write_snippet_files(
        counts=counts,
        metrics_directory=request.metrics_directory,
        explorer=json.dumps(placeholder_data(), separators=(',', ':')),
        snippet=placeholder_snippet(),
    )


def main() -> None:
    """Generate the performance graphs for the documentation site."""
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    # Run by hand, this is a local build: rows from uncommitted changes are shown, labelled
    page = generate_performance_page(
        project_root=PROJECT_ROOT,
        settings=PROJECT_SETTINGS,
        metrics_directory=METRICS_DIR,
        pending_path=PENDING_LEDGER_PATH,
        include_uncommitted_changes=True,
    )
    LOG.info(
        'Graphed %d recordings from %d ledger rows (%d in the repository, %d published, '
        '%d pending) into %s',
        len(page.graph_pages),
        page.rows,
        page.repository_rows,
        page.published_rows,
        page.pending_rows,
        METRICS_DIR,
    )


if __name__ == '__main__':
    main()
