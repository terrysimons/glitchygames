r"""Check that every browser game loads in Chrome and reaches its first frame, with no page error.

It builds the games site as the docs deploy does (``python -m scripts.build_browser_bundle all``,
by default into build/browser-load-check/site, never the site that is published), adds the
frame-phase probe to each game the site's stamp lists (scripts/measure_browser_frames.py's
``add_frame_probe``, set to report after the first frame), serves the site on localhost, and
loads each game in its own headless Chrome with a throwaway profile (a player's first visit),
through the measurement's own loading path (``run_chrome``): the page loads, the game says it is
ready, the start overlay is clicked, the font loader's download prompt (a game whose faces are
not bundled: Brave Adventurer's Tiny5) is answered with Download, and the probe reports once the
scene manager has run one whole frame (its logic, events, render and present).

A game fails when the page reports an error (``measure_browser_frames.page_problem``: an uncaught
exception, a Python log line at ERROR level such as the engine's report of a crashed game, a
file it could not fetch), when the font loader shows any other screen (a font still missing), or
when no frame comes within ``--timeout`` seconds.

The page loads PyScript and Pyodide from their CDNs (pyscript.net, cdn.jsdelivr.net), and a
prompted font from its own, so the check needs the network: offline, or with a CDN down, each
game fails at once, naming the address it could not fetch; it never passes without loading.

It prints one line per game and exits 0 only when every game reached its first frame; 1 when
any did not, when Chrome is missing, or when the site could not be built.

Usage:
    uv run python -m scripts.check_browser_games_load
    uv run python -m scripts.check_browser_games_load --game mr-muncher --echo-console
    uv run python -m scripts.check_browser_games_load \
        --wheel ../glitchygames/third_party/pygame-ce/dist-pyodide/pygame_ce-...whl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pydantic import BaseModel, ConfigDict

from scripts import build_browser_bundle
from scripts.build_browser_bundle import ALL_GAMES, REPOSITORY_DIRECTORY, SITE_STAMP_NAME, report
from scripts.measure_browser_frames import (
    ChromeRun,
    add_frame_probe,
    find_chrome,
    run_chrome,
    served,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

# Where the checked site is built by default (the probe is added to it, so it is never the
# published build/browser/site)
CHECK_SITE_DIRECTORY: Final = REPOSITORY_DIRECTORY / 'build' / 'browser-load-check' / 'site'
# The probe's settings: report after the first whole frame of any scene, with no warmup
FIRST_FRAME_PROBE: Final[dict[str, object]] = {
    'measure_seconds': 0.0,
    'warmup_seconds': 0.0,
    'scene_name': None,
}
# Seconds for one game to load and draw its first frame: Pyodide and the packages come from the
# CDNs afresh for each game (a throwaway profile), and headless Chrome draws in software
# (measured on an M-series Mac, 2026-12-19: 11 to 30 seconds a game)
DEFAULT_TIMEOUT_SECONDS: Final = 180.0


class GameLoad(BaseModel):
    """One game's load: whether it reached its first frame, and why not when it did not."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # The game's name in the site (its directory, scripts/build_browser_bundle.py's GAMES key)
    game: str
    # Why it failed, or None when it reached its first frame
    problem: str | None


def site_games(*, site_directory: Path) -> list[str]:
    """Return the games a built site lists in its stamp (``SITE_STAMP_NAME``), in its order.

    Returns:
        The games.

    Raises:
        RuntimeError: When the site has no stamp, or the stamp lists no games.

    """
    stamp_path = site_directory / SITE_STAMP_NAME
    if not stamp_path.is_file():
        message = f'{site_directory} has no {SITE_STAMP_NAME}: it is not a built games site'
        raise RuntimeError(message)
    stamp: dict[str, Any] = json.loads(stamp_path.read_text(encoding='utf-8'))
    listed: list[Any] = stamp.get('games') or []
    if not listed:
        message = f'{stamp_path} lists no games'
        raise RuntimeError(message)
    return [str(game) for game in listed]


def first_frame_problem(*, report_data: dict[str, Any]) -> str | None:
    """Return why the probe's report shows no frame, or None when it shows one or more.

    Returns:
        The reason, or None.

    """
    frames = report_data.get('summary', {}).get('frames', 0)
    if frames < 1:
        return f'the probe reported {frames} frames'
    return None


def load_problem(*, run: ChromeRun) -> str | None:
    """Load one game's page in Chrome and return why it did not reach its first frame.

    Returns:
        The reason (the page's error, a timeout, no frame), or None when it drew one.

    """
    try:
        report_data = run_chrome(run=run)
    except TimeoutError:
        return (
            f'no first frame within {run.timeout_seconds:g} s and no error from the page '
            "(--echo-console shows the page's console)"
        )
    except RuntimeError as error:
        return str(error)
    return first_frame_problem(report_data=report_data)


def check_site(
    *,
    site_directory: Path,
    games: Sequence[str],
    run_template: ChromeRun,
) -> list[GameLoad]:
    """Add the first-frame probe to each game, serve the site and load each game in turn.

    Args:
        site_directory: The built site (``python -m scripts.build_browser_bundle all``).
        games: The games to load, each a directory of the site.
        run_template: How to run Chrome; its ``url`` is replaced by each game's page.

    Returns:
        Each game's load, in order.

    """
    for game in games:
        add_frame_probe(bundle_directory=site_directory / game, probe_settings=FIRST_FRAME_PROBE)
    loads: list[GameLoad] = []
    with served(directory=site_directory) as url:
        for game in games:
            page = f'{url}{game}/'
            report(f'{game}: loading {page}')
            problem = load_problem(run=run_template.model_copy(update={'url': page}))
            report(f'{game}: ' + ('first frame drawn' if problem is None else 'FAILED'))
            loads.append(GameLoad(game=game, problem=problem))
    return loads


def summary_lines(*, loads: Sequence[GameLoad]) -> list[str]:
    """Return one line per game (its result) and a last line counting the failures.

    Returns:
        The lines.

    """
    lines = [
        f'  {load.game}: ' + ('first frame drawn' if load.problem is None else load.problem)
        for load in loads
    ]
    failed = sum(1 for load in loads if load.problem is not None)
    lines.append(
        f'{len(loads) - failed} of {len(loads)} browser games reached their first frame'
        + (f'; {failed} failed' if failed else '')
    )
    return lines


def main(argv: list[str] | None = None) -> int:
    """Build the games site, load every game and print the results.

    Returns:
        0 when every game reached its first frame; 1 otherwise, or when Chrome is missing or
        the site could not be built.

    """
    parser = argparse.ArgumentParser(
        description='Check that every browser game loads in Chrome and draws its first frame.'
    )
    parser.add_argument(
        '--game',
        action='append',
        choices=sorted(build_browser_bundle.GAMES),
        default=None,
        help="check only this game (repeatable; default: every game the site's stamp lists)",
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=CHECK_SITE_DIRECTORY,
        help='where to build the checked site (default: build/browser-load-check/site)',
    )
    parser.add_argument('--wheel', type=Path, default=None, help='use this pygame-ce wheel')
    parser.add_argument('--chrome', default=None, help='the Chrome or Chromium binary')
    parser.add_argument(
        '--no-sandbox',
        action='store_true',
        help="start Chrome without its sandbox (in a Docker container: CircleCI's deploy-docs)",
    )
    parser.add_argument(
        '--timeout',
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help='seconds for each game to load and draw its first frame',
    )
    parser.add_argument('--echo-console', action='store_true', help="print the pages' console")
    arguments = parser.parse_args(argv)
    chrome = arguments.chrome or find_chrome()
    if chrome is None:
        report('No Chrome or Chromium found: pass --chrome')
        return 1
    build_arguments = [ALL_GAMES, '--output', str(arguments.output)]
    if arguments.wheel is not None:
        build_arguments += ['--wheel', str(arguments.wheel)]
    if build_browser_bundle.main(build_arguments) != 0:
        report('The games site could not be built: no game was loaded')
        return 1
    listed = site_games(site_directory=arguments.output)
    loads = check_site(
        site_directory=arguments.output,
        games=listed
        if arguments.game is None
        else [game for game in listed if game in arguments.game],
        run_template=ChromeRun(
            chrome=chrome,
            url='',
            headed=False,
            timeout_seconds=arguments.timeout,
            trace_path=None,
            echo_console=arguments.echo_console,
            sandboxed=not arguments.no_sandbox,
        ),
    )
    for line in summary_lines(loads=loads):
        report(line)
    return 0 if all(load.problem is None for load in loads) else 1


if __name__ == '__main__':
    sys.exit(main())
