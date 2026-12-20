"""The browser games' site: whether a build is this commit's, and the website composed with it.

``python -m scripts.build_browser_bundle all`` builds every browser game into one site
(``build/browser/site``: a folder per game, an ``index.html`` linking them) and stamps it with
``SITE_STAMP_NAME``: the commit it was built from and the games it holds. Two publishers take
that site, and both refuse one that is not the publishing commit's (``games_site_problem``, the
one check both run):

- the docs deploy (``scripts/mkdocs_hooks.py``), which copies it into the docs as ``play/``
  (bugs/2026-11-19-docs-deploy-published-a-stale-play-site.md: a deploy published a games site
  built six days earlier);
- the website's publisher (``glitchy_site.publish --games``), which serves it at
  ``play.glitchy.games/games/`` beside the website itself (``compose_site``).

Standard library only, and nothing else of ``glitchy_site``: mkdocs runs in the engine's
environment, without this project installed, so the docs hook loads this file by its path,
under this module's own name (``glitchy_site.games_site``) and only when no module of that name
is loaded yet: one module, so one ``GamesSiteRefusedError`` class, whichever loaded it. The
commit being published is each caller's to give (the docs hook asks git; ``nox -s site-publish``
passes ``git rev-parse HEAD`` as the publisher's ``--commit``).

It also checks the live site (``live_games_problem``, and ``main`` when run as a script): CircleCI's
``deploy-site``, when the docs deploy found its commit's docs already published and so built no
games, runs ``python3 infra/src/glitchy_site/games_site.py --commit <commit>`` (the image's
Python, before any project is installed) and stops, successfully, only when the live games'
stamp names that commit; otherwise the job fails, so CI goes red rather than leave the site
behind (the owner, 2026-12-19).
"""

from __future__ import annotations

import argparse
import http.client
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

# The stamp the builder writes into the games site (scripts/build_browser_bundle.py's
# SITE_STAMP_NAME, which a test holds equal)
SITE_STAMP_NAME = 'site_build.json'
# Where the website serves the games site: play.glitchy.games/games/ (its index) and
# play.glitchy.games/games/<game>/
GAMES_DIRECTORY_NAME = 'games'
# How to build a games site, for the refusals' messages (run from the repository root)
GAMES_BUILD_COMMAND = 'uv run python -m scripts.build_browser_bundle all'
# The live games' stamp: public HTTPS, so reading it needs no AWS access
LIVE_STAMP_URL = 'https://play.glitchy.games/games/site_build.json'
# How long one read of the live stamp may take
LIVE_STAMP_TIMEOUT_SECONDS = 20
# Reads of the live stamp before a transient failure (a timeout, no connection, a 5xx) fails the
# check. A stamp naming another commit, a malformed one or a 404 fails at once: deploy-site holds
# its serial-group lock, so the pipeline that publishes ran before this one, and waiting changes
# nothing (and holding the lock while polling would block that pipeline if it were queued)
LIVE_STAMP_ATTEMPTS = 3
# The pause between those reads
LIVE_STAMP_RETRY_SECONDS = 5
# The most of the live stamp read: a real stamp is a few hundred bytes
LIVE_STAMP_MAX_BYTES = 65536
# The lowest HTTP status a server error has: retried, as transient
SERVER_ERROR_STATUS = 500


class GamesSiteRefusedError(ValueError):
    """The games site, or the website composed with it, must not be published.

    Attributes:
        problem: What is wrong, without the advice the message adds.

    """

    def __init__(self, message: str, *, problem: str | None = None) -> None:
        """Keep the message, and what is wrong (the message itself unless given).

        Args:
            message: The refusal, as shown.
            problem: What is wrong (default: the message).

        """
        super().__init__(message)
        self.problem = message if problem is None else problem


def _read_stamp(*, games_directory: Path) -> dict[str, object] | str:
    """Return a games site's stamp, or why it has none that can be read.

    Args:
        games_directory: The games site.

    Returns:
        The stamp, or the reason (no stamp, not JSON, not a JSON object).

    """
    stamp_path = games_directory / SITE_STAMP_NAME
    if not stamp_path.is_file():
        return (
            f'{games_directory} has no {SITE_STAMP_NAME}: it was built before games sites '
            'were stamped'
        )
    try:
        stamp = json.loads(stamp_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        return f'{stamp_path} is not JSON ({error})'
    if not isinstance(stamp, dict):
        return f'{stamp_path} is not a JSON object'
    return stamp


def games_site_problem(*, games_directory: Path, head_commit: str) -> str | None:
    """Return why a games site is not this commit's games, or None when it is.

    Args:
        games_directory: The games site (``build/browser/site``).
        head_commit: The commit being published (its full hash).

    Returns:
        The reason (no site, no stamp or an unreadable one, another commit's, a game it lists
        missing), or None.

    """
    if not (games_directory / 'index.html').is_file():
        return f'No browser games in {games_directory}'
    stamp = _read_stamp(games_directory=games_directory)
    if isinstance(stamp, str):
        return stamp
    commit = stamp.get('commit')
    if commit != head_commit:
        return f'{games_directory} was built from {commit}, not {head_commit}'
    games = stamp.get('games', [])
    if not isinstance(games, list):
        return f'{games_directory}/{SITE_STAMP_NAME} lists its games as {games!r}, not a list'
    missing = [
        str(game) for game in games if not (games_directory / str(game) / 'index.html').is_file()
    ]
    if missing:
        return f'{games_directory} lacks games its stamp lists: {", ".join(missing)}'
    return None


def refuse_unless_this_commits_games(
    *, games_directory: Path, head_commit: str, destination: str
) -> None:
    """Raise unless a games site is this commit's games (``games_site_problem``).

    The one refusal both publishers raise: the docs hook (``destination`` ``play/``) and
    ``compose_site`` (``the games``).

    Args:
        games_directory: The games site.
        head_commit: The commit being published.
        destination: What would be published, for the message.

    Raises:
        GamesSiteRefusedError: The games site is not this commit's; ``problem`` says why.

    """
    problem = games_site_problem(games_directory=games_directory, head_commit=head_commit)
    if problem is not None:
        message = (
            f'Not publishing {destination}: {problem}. Build the games with {GAMES_BUILD_COMMAND}'
        )
        raise GamesSiteRefusedError(message, problem=problem)


def compose_site(
    *, website_directory: Path, games_directory: Path, head_commit: str, output_directory: Path
) -> None:
    """Write the folder the website's publisher uploads: the website, with the games at games/.

    Nothing is written when the games site is refused, so a refusal comes before any upload.

    Args:
        website_directory: The website (``src/website``): the site's root.
        games_directory: The games site (``build/browser/site``), copied to ``games/``.
        head_commit: The commit being published; the games must have been built from it.
        output_directory: Where to write the folder; it must not exist yet, or be empty.

    Raises:
        GamesSiteRefusedError: The games site is not this commit's (``games_site_problem``),
            the website already holds a ``games`` entry, or the output folder is not empty.

    """
    refuse_unless_this_commits_games(
        games_directory=games_directory, head_commit=head_commit, destination='the games'
    )
    if (website_directory / GAMES_DIRECTORY_NAME).exists():
        message = (
            f'{website_directory / GAMES_DIRECTORY_NAME} exists: the games site is served '
            f'there, so the website must leave {GAMES_DIRECTORY_NAME}/ to it'
        )
        raise GamesSiteRefusedError(message)
    if output_directory.exists() and any(output_directory.iterdir()):
        message = f'{output_directory} is not empty: the composed site would mix with it'
        raise GamesSiteRefusedError(message)
    shutil.copytree(website_directory, output_directory, dirs_exist_ok=True)
    shutil.copytree(games_directory, output_directory / GAMES_DIRECTORY_NAME)


class LiveStampReadError(Exception):
    """The live stamp could not be read.

    Attributes:
        transient: Whether reading again may succeed (a timeout, no connection, a 5xx).

    """

    def __init__(self, message: str, *, transient: bool) -> None:
        """Keep the reason and whether it may pass.

        Args:
            message: Why the stamp could not be read.
            transient: Whether reading again may succeed.

        """
        super().__init__(message)
        self.transient = transient


def read_live_stamp() -> bytes:
    """Return the live games' stamp's bytes (``LIVE_STAMP_URL``), at most one byte past the cap.

    Returns:
        The body, up to ``LIVE_STAMP_MAX_BYTES`` + 1 bytes (one more says it is too long).

    Raises:
        LiveStampReadError: The read failed; ``transient`` says whether to try again.

    """
    try:
        with urllib.request.urlopen(LIVE_STAMP_URL, timeout=LIVE_STAMP_TIMEOUT_SECONDS) as response:
            return response.read(LIVE_STAMP_MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        # A 404 is the distribution's error response for a key S3 lacks (site_stack.py's
        # MISSING_FILE_STATUSES): no stamp is published (no games publish yet, or a
        # --without-games publish removed it). Every publish invalidates /*, error responses
        # included, so a 404 is no cache left over from before the publishing deploy: not
        # transient, unlike a server error
        error.close()
        message = f'{LIVE_STAMP_URL} answered HTTP {error.code} ({error.reason})'
        raise LiveStampReadError(message, transient=error.code >= SERVER_ERROR_STATUS) from error
    except urllib.error.URLError as error:
        # No connection: the name did not resolve, the connection was refused, or connecting
        # timed out (the reason is then a TimeoutError)
        message = f'{LIVE_STAMP_URL} could not be reached ({error.reason})'
        raise LiveStampReadError(message, transient=True) from error
    except (TimeoutError, OSError, http.client.HTTPException) as error:
        # Reading the answer timed out, or the connection broke off mid-answer
        message = f'{LIVE_STAMP_URL} could not be read ({type(error).__name__}: {error})'
        raise LiveStampReadError(message, transient=True) from error


def live_stamp_commit_problem(*, body: bytes, commit: str) -> str | None:
    """Return why the live stamp is not ``commit``'s, or None when it names that commit.

    Args:
        body: The live stamp's bytes, as read (``read_live_stamp``).
        commit: The commit whose games should be live (its full hash).

    Returns:
        The reason (too long, not JSON, not a stamp, another commit's), or None.

    """
    if len(body) > LIVE_STAMP_MAX_BYTES:
        return f'the live stamp is longer than {LIVE_STAMP_MAX_BYTES} bytes: it is no stamp'
    try:
        stamp = json.loads(body)
    except ValueError as error:
        # JSONDecodeError and UnicodeDecodeError are both ValueErrors
        return f'the live stamp is not JSON ({error}): {body[:200]!r}'
    live_commit = stamp.get('commit') if isinstance(stamp, dict) else None
    if not isinstance(live_commit, str):
        return f'the live stamp names no commit: {body[:200]!r}'
    if live_commit != commit:
        return f"the live games are {live_commit}'s, not {commit}'s"
    return None


def live_games_problem(*, commit: str, sleep: Callable[[float], None] | None = None) -> str | None:
    """Return why the live games are not ``commit``'s, or None when they are.

    A transient read failure is tried again, ``LIVE_STAMP_ATTEMPTS`` reads in all,
    ``LIVE_STAMP_RETRY_SECONDS`` apart; anything else is the answer at once.

    Args:
        commit: The commit whose games should be live (its full hash).
        sleep: Waits between reads (default ``time.sleep``, resolved at call time).

    Returns:
        The reason, or None.

    """
    wait = time.sleep if sleep is None else sleep
    attempt = 1
    while True:
        try:
            body = read_live_stamp()
        except LiveStampReadError as error:
            if not error.transient or attempt == LIVE_STAMP_ATTEMPTS:
                return f'{error} (read {attempt} of {LIVE_STAMP_ATTEMPTS})'
            sys.stdout.write(f'Read {attempt} of {LIVE_STAMP_ATTEMPTS}: {error}; trying again\n')
            wait(LIVE_STAMP_RETRY_SECONDS)
            attempt += 1
            continue
        return live_stamp_commit_problem(body=body, commit=commit)


def republish_advice(*, commit: str) -> str:
    """Return how to republish ``commit``'s site, for the check's failure.

    Args:
        commit: The commit whose site should be live.

    Returns:
        The advice, a line per way.

    """
    return (
        f'Its docs were published by an earlier pipeline, whose deploy-site should have '
        f'published the site. To republish:\n'
        f'- in CircleCI, "Rerun from failed" on the earlier pipeline that published '
        f"{commit}'s docs (its workspace holds the games; this one's holds none); or\n"
        f'- from a checkout of main at {commit}: {GAMES_BUILD_COMMAND}, then nox -s site-publish.\n'
        f'"Rerun workflow from start" of this pipeline fails here again: its docs deploy finds '
        f'the docs published and builds no games.\n'
    )


def main(
    arguments: Sequence[str] | None = None, *, sleep: Callable[[float], None] | None = None
) -> int:
    """Check the live games are a commit's: exit 0 when they are, else 1 with how to republish.

    Args:
        arguments: The command line (default: ``sys.argv[1:]``).
        sleep: Waits between reads (default ``time.sleep``, resolved at call time).

    Returns:
        The exit status.

    """
    parser = argparse.ArgumentParser(
        description=f"Check the live games' stamp ({LIVE_STAMP_URL}) names a commit."
    )
    parser.add_argument('--commit', required=True, help='The commit whose games should be live')
    commit = parser.parse_args(arguments).commit
    problem = live_games_problem(commit=commit, sleep=sleep)
    if problem is None:
        sys.stdout.write(f"The live games are {commit}'s: nothing to publish\n")
        return 0
    sys.stderr.write(f"The live site is not {commit}'s: {problem}.\n")
    sys.stderr.write(republish_advice(commit=commit))
    return 1


if __name__ == '__main__':
    sys.exit(main())
