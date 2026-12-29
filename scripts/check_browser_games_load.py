r"""Check that every browser game loads in Chrome and reaches its first frame, with no page error.

It builds the games site as the docs deploy does (``python -m scripts.build_browser_bundle all``,
by default into build/browser-load-check/site, never the site that is published; ``--game``
builds only the games named), adds the frame-phase probe to each game (scripts/
measure_browser_frames.py's ``add_frame_probe``, set to report after the first frame), serves
the site on localhost with no access log, and loads each game in its own headless Chrome with a
throwaway profile (a player's first visit), through the measurement's own loading path
(``run_chrome``): the page loads, the game says it is ready, the start overlay is clicked, the
font loader's download prompt (a game whose faces are not bundled: Brave Adventurer's Tiny5) is
answered with Download, and the probe reports once the scene manager has run one whole frame
(its logic, events, render and present), listing the loader screens that came first.

A game fails when:

- the page reports an error (``measure_browser_frames.page_problem``: an uncaught exception, a
  file it could not fetch, or a Python log line at ERROR level). That includes an error the
  engine handled: the ones a first visit can reach (a font replaced, a background task failed)
  are what a player would see go wrong, and no game logs one today (every game's first visit,
  2026-12-19: no ERROR line);
- the font loader's screens a first visit showed differ from the game's
  ``first_visit_loader_screens`` (scripts/build_browser_bundle.py ``GAMES``), so a game that
  starts prompting players, or stops, is a decision rather than a surprise; a screen the page
  does not answer (a missing-fonts report, a consent prompt) fails at once;
- no frame comes within ``--timeout`` seconds, Chrome's start included.

Each game's line names the loader screens it answered. ``--in-container`` runs Chrome as a
Docker container needs it (no sandbox, no /dev/shm): CircleCI's deploy-docs.

PyScript, Pyodide and Pyodide's packages are served by the site itself (the bundle's pyscript/
folder), and Chrome cannot reach any host a page used to load them from (``BLOCKED_HOSTS``:
pyscript.net, cdn.jsdelivr.net, and the package index PyScript falls back to for a package
Pyodide does not list), so a page that asks one for anything fails, as it would for a player
whose network blocks it, and a CDN outage cannot fail the check. The one exception is a game that
prompts for a font download (Brave Adventurer's Tiny5): the check answers Download, and that font
comes from cdn.jsdelivr.net, so that game's page may reach it (``blocked_hosts_for``).

It exits 0 only when every game reached its first frame as expected; 1 when any did not, when
Chrome is missing, or when the site could not be built.

Usage:
    uv run python -m scripts.check_browser_games_load
    uv run python -m scripts.check_browser_games_load --game mr-muncher --echo-console
    uv run python -m scripts.check_browser_games_load \
        --wheel ../glitchygames/third_party/pygame-ce/dist-pyodide/pygame_ce-...whl
"""

from __future__ import annotations

import argparse
import json
import shutil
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
# Hosts no game page may use: PyScript, Pyodide and its packages are served from the site itself
# (the bundle's pyscript/ folder and the site's shared pyodide/), so a page that asks one for
# anything fails here, as it would for a player whose network blocks it, and a CDN outage there
# can no longer fail the check.
# pypi.org and files.pythonhosted.org: where PyScript looks for a package Pyodide's lock lacks
# (tomlkit, before the bundle carried its wheel)
BLOCKED_HOSTS: Final = (
    'pyscript.net',
    '*.pyscript.net',
    'cdn.jsdelivr.net',
    'pypi.org',
    'files.pythonhosted.org',
)
# The host a prompted font comes from (src/glitchygames/fonts/catalog.py): the player presses
# Download, and the check answers it, so a game that prompts must reach it
FONT_DOWNLOAD_HOST: Final = 'cdn.jsdelivr.net'
# The font loader screen that answers Download
FONT_DOWNLOAD_SCREEN: Final = 'download_answer'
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
    # The font loader's screens the first visit showed and the page answered, in order (the
    # probe's report; empty when none came, or when the page failed before its report)
    loader_screens: tuple[str, ...] = ()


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


def loader_screens_problem(*, game: str, loader_screens: Sequence[str]) -> str | None:
    """Return why a first visit's font loader screens are not the game's expected ones.

    The expected ones are ``GameSpecification.first_visit_loader_screens`` (scripts/
    build_browser_bundle.py ``GAMES``): a game that starts prompting players, or stops, fails.

    Returns:
        The reason, or None when they match.

    """
    expected = build_browser_bundle.GAMES[game].first_visit_loader_screens
    if tuple(loader_screens) == expected:
        return None
    return (
        f'the font loader showed {", ".join(loader_screens) or "none"} on a first visit, where '
        f"{game}'s first_visit_loader_screens (scripts/build_browser_bundle.py GAMES) expect "
        f'{", ".join(expected) or "none"}'
    )


def blocked_hosts_for(*, game: str) -> tuple[str, ...]:
    """Return the hosts ``game``'s page may not reach: ``BLOCKED_HOSTS``, less its font host.

    A game whose first visit prompts for a font download (``first_visit_loader_screens`` holds
    ``FONT_DOWNLOAD_SCREEN``) is answered Download, so the font's host stays reachable for it.

    Returns:
        The hosts.

    """
    prompts = FONT_DOWNLOAD_SCREEN in build_browser_bundle.GAMES[game].first_visit_loader_screens
    return tuple(host for host in BLOCKED_HOSTS if not (prompts and host == FONT_DOWNLOAD_HOST))


def load_game(*, game: str, run: ChromeRun) -> GameLoad:
    """Load one game's page in Chrome: whether it reached its first frame, and what it asked.

    Returns:
        Its load: the reason it failed (the page's error, a timeout, no frame, an unexpected
        font loader screen), or None, and the loader screens it answered.

    """
    try:
        report_data = run_chrome(run=run)
    except TimeoutError:
        problem = (
            f'no first frame within {run.timeout_seconds:g} s and no error from the page '
            "(--echo-console shows the page's console)"
        )
        return GameLoad(game=game, problem=problem)
    except RuntimeError as error:
        return GameLoad(game=game, problem=str(error))
    reported_screens: list[object] = report_data.get('loader_screens') or []
    loader_screens = tuple(str(screen) for screen in reported_screens)
    problem = first_frame_problem(report_data=report_data) or loader_screens_problem(
        game=game, loader_screens=loader_screens
    )
    return GameLoad(game=game, problem=problem, loader_screens=loader_screens)


def outcome_text(*, load: GameLoad) -> str:
    """Return a game's result as its line says it: drawn (and what it answered), or why not.

    Returns:
        The text.

    """
    if load.problem is not None:
        return load.problem
    if not load.loader_screens:
        return 'first frame drawn'
    return f"first frame drawn (answered the font loader's {', '.join(load.loader_screens)})"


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
            run = run_template.model_copy(
                update={'url': page, 'blocked_hosts': blocked_hosts_for(game=game)}
            )
            load = load_game(game=game, run=run)
            report(
                f'{game}: ' + ('FAILED' if load.problem is not None else outcome_text(load=load))
            )
            loads.append(load)
    return loads


def summary_lines(*, loads: Sequence[GameLoad]) -> list[str]:
    """Return one line per game (its result) and a last line counting the failures.

    Returns:
        The lines.

    """
    lines = [f'  {load.game}: {outcome_text(load=load)}' for load in loads]
    failed = sum(1 for load in loads if load.problem is not None)
    lines.append(
        f'{len(loads) - failed} of {len(loads)} browser games reached their first frame'
        + (f'; {failed} failed' if failed else '')
    )
    return lines


def build_checked_site(
    *, output_directory: Path, games: Sequence[str] | None, wheel: Path | None
) -> list[str] | None:
    """Build the site to check with the bundle builder, and return the games it holds.

    Without ``games`` the whole site (``python -m scripts.build_browser_bundle all``: every game,
    the index and the stamp, as the docs deploy builds it), whose games are the stamp's. With
    ``games``, only those, each into its own directory of a site emptied first: a per-game check
    costs one game's build.

    Returns:
        The games to load, in ``GAMES`` order; None when the builder failed.

    """
    wheel_arguments = [] if wheel is None else ['--wheel', str(wheel)]
    if games is None:
        if build_browser_bundle.main([
            ALL_GAMES,
            '--output',
            str(output_directory),
            *wheel_arguments,
        ]):
            return None
        return site_games(site_directory=output_directory)
    if output_directory.exists():
        shutil.rmtree(output_directory)
    chosen = [game for game in build_browser_bundle.GAMES if game in games]
    for game in chosen:
        if build_browser_bundle.main([
            game,
            '--output',
            str(output_directory / game),
            *wheel_arguments,
        ]):
            return None
    return chosen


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
        help='build and check only this game (repeatable; default: the whole site, every game)',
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
        '--in-container',
        action='store_true',
        help=(
            "Chrome runs in a Docker container (CircleCI's deploy-docs): without its sandbox, "
            'and without /dev/shm'
        ),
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
    games = build_checked_site(
        output_directory=arguments.output, games=arguments.game, wheel=arguments.wheel
    )
    if games is None:
        report('The games site could not be built: no game was loaded')
        return 1
    loads = check_site(
        site_directory=arguments.output,
        games=games,
        run_template=ChromeRun(
            chrome=chrome,
            url='',
            headed=False,
            timeout_seconds=arguments.timeout,
            trace_path=None,
            echo_console=arguments.echo_console,
            in_container=arguments.in_container,
            blocked_hosts=BLOCKED_HOSTS,
        ),
    )
    for line in summary_lines(loads=loads):
        report(line)
    return 0 if all(load.problem is None for load in loads) else 1


if __name__ == '__main__':
    sys.exit(main())
