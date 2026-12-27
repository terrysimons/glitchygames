"""The browser games' site: the publishers' check, the composed website, and the live check.

deploy-site runs the live check when its docs deploy found the docs already published.

Real folders (``tmp_path``), laid out as ``python -m scripts.build_browser_bundle all`` lays
them out and stamped as it stamps; the website is the real ``src/website``. The live site is
never read: ``urllib.request.urlopen`` is patched with answers built from urllib's own contract
(its response class, ``HTTPError``, ``URLError`` and the exceptions a read raises).
"""

from __future__ import annotations

import email.message
import http.client
import io
import json
import socket
import urllib.error
import urllib.request
import urllib.response
from pathlib import Path

import pytest

from glitchy_site import games_site
from glitchy_site.games_site import (
    GAMES_BUILD_COMMAND,
    LIVE_STAMP_ATTEMPTS,
    LIVE_STAMP_MAX_BYTES,
    LIVE_STAMP_RETRY_SECONDS,
    LIVE_STAMP_TIMEOUT_SECONDS,
    LIVE_STAMP_URL,
    SITE_STAMP_NAME,
    GamesSiteRefusedError,
    compose_site,
    games_site_problem,
    live_games_problem,
)

WEBSITE_DIRECTORY = Path(__file__).resolve().parents[2] / 'src' / 'website'
# The commit being published, in these tests, and another one
HEAD = 'a' * 40
OTHER_COMMIT = 'b' * 40


def make_games_site(
    directory: Path, *, commit: str = HEAD, games: tuple[str, ...] = ('paddleslap',)
) -> Path:
    """Write a games site with a page per game, an index and the builder's stamp.

    Returns:
        The directory.
    """
    for game in games:
        (directory / game).mkdir(parents=True)
        (directory / game / 'index.html').write_text(f'<title>{game}</title>', encoding='utf-8')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'index.html').write_text('<ul></ul>', encoding='utf-8')
    (directory / SITE_STAMP_NAME).write_text(
        json.dumps({'commit': commit, 'games': list(games)}), encoding='utf-8'
    )
    return directory


def write_stamp(directory: Path, text: str) -> Path:
    """Replace a games site's stamp with this text.

    Returns:
        The directory.
    """
    (directory / SITE_STAMP_NAME).write_text(text, encoding='utf-8')
    return directory


# Games sites neither publisher may publish, each with what its refusal names
REFUSED_GAMES_SITES = {
    'not-built': (lambda directory: directory, 'No browser games'),
    'unstamped': (
        lambda directory: (
            make_games_site(directory).joinpath(SITE_STAMP_NAME).unlink() or directory
        ),
        f'has no {SITE_STAMP_NAME}',
    ),
    'built-from-another-commit': (
        lambda directory: make_games_site(directory, commit=OTHER_COMMIT),
        f'built from {OTHER_COMMIT}, not {HEAD}',
    ),
    'short-a-game-its-stamp-lists': (
        lambda directory: write_stamp(
            make_games_site(directory),
            json.dumps({'commit': HEAD, 'games': ['paddleslap', 'zombies']}),
        ),
        'lacks games its stamp lists: zombies',
    ),
    'a-stamp-that-is-not-json': (
        lambda directory: write_stamp(make_games_site(directory), '{"commit": '),
        'is not JSON',
    ),
    'a-stamp-that-is-not-an-object': (
        lambda directory: write_stamp(make_games_site(directory), '[]'),
        'is not a JSON object',
    ),
    'games-that-are-not-a-list': (
        lambda directory: write_stamp(
            make_games_site(directory), json.dumps({'commit': HEAD, 'games': 'paddleslap'})
        ),
        "lists its games as 'paddleslap', not a list",
    ),
}


def test_a_games_site_built_from_the_commit_with_every_game_passes(tmp_path):
    """The builder's own layout, stamped with the commit being published: no problem."""
    games = make_games_site(tmp_path / 'games', games=('paddleslap', 'mr-muncher'))

    assert games_site_problem(games_directory=games, head_commit=HEAD) is None


@pytest.mark.parametrize(
    ('make_site', 'reason'), REFUSED_GAMES_SITES.values(), ids=REFUSED_GAMES_SITES.keys()
)
def test_a_games_site_that_is_not_this_commits_is_named_so(tmp_path, make_site, reason):
    """Each way a games site can be stale or broken is reported, by what is wrong."""
    games = make_site(tmp_path / 'games')

    problem = games_site_problem(games_directory=games, head_commit=HEAD)

    assert problem is not None
    assert reason in problem


def test_the_composed_site_is_the_website_with_the_games_at_games(tmp_path):
    """The website stays the root; the games' index is games/ and each game games/<game>/."""
    games = make_games_site(tmp_path / 'games', games=('paddleslap', 'mr-muncher'))
    output = tmp_path / 'composed'

    compose_site(
        website_directory=WEBSITE_DIRECTORY,
        games_directory=games,
        head_commit=HEAD,
        output_directory=output,
    )

    composed = sorted(path.relative_to(output).as_posix() for path in output.rglob('*'))
    website = sorted(
        path.relative_to(WEBSITE_DIRECTORY).as_posix() for path in WEBSITE_DIRECTORY.rglob('*')
    )
    assert composed == sorted([
        *website,
        'games',
        'games/index.html',
        f'games/{SITE_STAMP_NAME}',
        'games/mr-muncher',
        'games/mr-muncher/index.html',
        'games/paddleslap',
        'games/paddleslap/index.html',
    ])
    assert (output / 'index.html').read_bytes() == (WEBSITE_DIRECTORY / 'index.html').read_bytes()


@pytest.mark.parametrize(
    ('make_site', 'reason'), REFUSED_GAMES_SITES.values(), ids=REFUSED_GAMES_SITES.keys()
)
def test_composing_refuses_games_that_are_not_this_commits_and_writes_nothing(
    tmp_path, make_site, reason
):
    """A refused games site stops the publish before any upload: no folder is written."""
    games = make_site(tmp_path / 'games')
    output = tmp_path / 'composed'

    with pytest.raises(GamesSiteRefusedError, match=GAMES_BUILD_COMMAND) as refusal:
        compose_site(
            website_directory=WEBSITE_DIRECTORY,
            games_directory=games,
            head_commit=HEAD,
            output_directory=output,
        )

    assert reason in str(refusal.value)
    assert not output.exists()


def test_composing_refuses_a_website_that_already_holds_games(tmp_path):
    """games/ is the games site's: a website folder of that name would be overwritten."""
    website = tmp_path / 'website'
    (website / 'games').mkdir(parents=True)
    (website / 'index.html').write_text('<!doctype html>', encoding='utf-8')
    games = make_games_site(tmp_path / 'games')

    with pytest.raises(GamesSiteRefusedError, match='must leave games/ to it'):
        compose_site(
            website_directory=website,
            games_directory=games,
            head_commit=HEAD,
            output_directory=tmp_path / 'composed',
        )


def test_composing_refuses_a_folder_that_is_not_empty(tmp_path):
    """A leftover file in the output would be published with the site."""
    games = make_games_site(tmp_path / 'games')
    output = tmp_path / 'composed'
    output.mkdir()
    (output / 'leftover.html').write_text('<!doctype html>', encoding='utf-8')

    with pytest.raises(GamesSiteRefusedError, match='is not empty'):
        compose_site(
            website_directory=WEBSITE_DIRECTORY,
            games_directory=games,
            head_commit=HEAD,
            output_directory=output,
        )


def test_composing_into_an_empty_folder_is_allowed(tmp_path):
    """An empty folder (a fresh temporary directory) is as good as none."""
    games = make_games_site(tmp_path / 'games')
    output = tmp_path / 'composed'
    output.mkdir()

    compose_site(
        website_directory=WEBSITE_DIRECTORY,
        games_directory=games,
        head_commit=HEAD,
        output_directory=output,
    )

    assert (output / 'games' / 'paddleslap' / 'index.html').is_file()


# --- The live games' check (deploy-site, when its docs were already published) ---


def stamp_answer(body: bytes) -> urllib.response.addinfourl:
    """Return a 200 answer with a body, as urlopen returns one (urllib's own response class)."""
    return urllib.response.addinfourl(
        io.BytesIO(body), headers=email.message.Message(), url=LIVE_STAMP_URL, code=200
    )


def live_stamp_body(commit: object) -> bytes:
    """Return the live stamp's body as the builder writes it, naming a commit."""
    return json.dumps({'commit': commit, 'games': ['paddleslap']}, indent=2).encode() + b'\n'


def http_error(code: int, reason: str) -> urllib.error.HTTPError:
    """Return the HTTPError urlopen raises for an answer of that status (with its body)."""
    return urllib.error.HTTPError(
        LIVE_STAMP_URL, code, reason, email.message.Message(), io.BytesIO(b'<html></html>')
    )


class LiveSite:
    """Stands in for ``urlopen``: answers each read in turn, the last repeated, and records it.

    Attributes:
        answers: What each read returns (a response) or raises (an exception).
        reads: Each read's URL and timeout.
        sleeps: Each wait between reads, in seconds.

    """

    def __init__(self, answers: list[object]) -> None:
        """Keep the answers."""
        self.answers = answers
        self.reads: list[tuple[str, float]] = []
        self.sleeps: list[float] = []

    def urlopen(self, url: str, *, timeout: float) -> object:
        """Answer one read, as urlopen does."""
        self.reads.append((url, timeout))
        answer = self.answers[min(len(self.reads), len(self.answers)) - 1]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def sleep(self, seconds: float) -> None:
        """Record a wait; no time passes."""
        self.sleeps.append(seconds)


@pytest.fixture
def live_site(mocker):
    """Return a function that makes urlopen answer as a ``LiveSite`` with the given answers.

    The patch is autospecced, so a call urlopen's own signature would refuse fails the test.
    """

    def answering(*answers: object) -> LiveSite:
        site = LiveSite(list(answers))
        mocker.patch.object(urllib.request, 'urlopen', autospec=True, side_effect=site.urlopen)
        return site

    return answering


def test_the_live_games_of_the_commit_pass_after_one_read(live_site):
    """The stamp names the commit: no problem, one read of the stamp's address, no wait."""
    site = live_site(stamp_answer(live_stamp_body(HEAD)))

    assert live_games_problem(commit=HEAD, sleep=site.sleep) is None
    assert site.reads == [(LIVE_STAMP_URL, LIVE_STAMP_TIMEOUT_SECONDS)]
    assert site.sleeps == []


def test_the_live_stamp_is_the_published_games_stamp():
    """The address read is where the website serves the games' stamp, over HTTPS."""
    served_at = f'https://play.glitchy.games/{games_site.GAMES_DIRECTORY_NAME}/{SITE_STAMP_NAME}'
    assert served_at == LIVE_STAMP_URL


# Answers that fail at once, with what the problem says: waiting changes none of them
# (deploy-site's lock means the pipeline that publishes ran first)
FINAL_ANSWERS = {
    'another-commit': (
        stamp_answer(live_stamp_body(OTHER_COMMIT)),
        f"the live games are {OTHER_COMMIT}'s, not {HEAD}'s",
    ),
    'not-found': (http_error(404, 'Not Found'), 'answered HTTP 404 (Not Found)'),
    'forbidden': (http_error(403, 'Forbidden'), 'answered HTTP 403 (Forbidden)'),
    'not-json': (stamp_answer(b'<html>Nothing here</html>'), 'the live stamp is not JSON'),
    'not-utf8': (stamp_answer(b'\xff\xfe'), 'the live stamp is not JSON'),
    'empty': (stamp_answer(b''), 'the live stamp is not JSON'),
    'a-list': (stamp_answer(json.dumps([HEAD]).encode()), 'the live stamp names no commit'),
    'commit-not-a-string': (stamp_answer(live_stamp_body(7)), 'the live stamp names no commit'),
    'no-commit': (stamp_answer(b'{"games": []}'), 'the live stamp names no commit'),
    'too-long': (
        stamp_answer(b' ' * LIVE_STAMP_MAX_BYTES + live_stamp_body(HEAD)),
        f'longer than {LIVE_STAMP_MAX_BYTES} bytes',
    ),
}


@pytest.mark.parametrize(('answer', 'reason'), FINAL_ANSWERS.values(), ids=FINAL_ANSWERS.keys())
def test_a_live_stamp_that_is_not_the_commits_fails_at_once(live_site, answer, reason):
    """Another commit's, missing or malformed: the problem is named after one read."""
    site = live_site(answer)

    problem = live_games_problem(commit=HEAD, sleep=site.sleep)

    assert problem is not None
    assert reason in problem
    assert len(site.reads) == 1
    assert site.sleeps == []


# Failures that may pass (no connection, a timeout, a server error), as urllib raises them
TRANSIENT_FAILURES = {
    'unresolved': (
        urllib.error.URLError(socket.gaierror(8, 'nodename nor servname provided')),
        'could not be reached',
    ),
    'refused': (
        urllib.error.URLError(ConnectionRefusedError(61, 'Connection refused')),
        'could not be reached',
    ),
    'connect-timed-out': (urllib.error.URLError(TimeoutError('timed out')), 'could not be reached'),
    'read-timed-out': (TimeoutError('The read operation timed out'), 'TimeoutError'),
    'disconnected': (
        http.client.RemoteDisconnected('Remote end closed connection without response'),
        'RemoteDisconnected',
    ),
    'bad-gateway': (http_error(502, 'Bad Gateway'), 'answered HTTP 502 (Bad Gateway)'),
    'unavailable': (
        http_error(503, 'Service Unavailable'),
        'answered HTTP 503 (Service Unavailable)',
    ),
}


@pytest.mark.parametrize(
    ('failure', 'reason'), TRANSIENT_FAILURES.values(), ids=TRANSIENT_FAILURES.keys()
)
def test_a_transient_failure_is_read_again_then_fails(live_site, failure, reason):
    """Every read is made, the retry pause apart, before the failure is named."""
    site = live_site(failure)

    problem = live_games_problem(commit=HEAD, sleep=site.sleep)

    assert problem is not None
    assert reason in problem
    assert f'(read {LIVE_STAMP_ATTEMPTS} of {LIVE_STAMP_ATTEMPTS})' in problem
    assert len(site.reads) == LIVE_STAMP_ATTEMPTS
    assert site.sleeps == [LIVE_STAMP_RETRY_SECONDS] * (LIVE_STAMP_ATTEMPTS - 1)


def test_a_transient_failure_that_passes_reads_the_stamp(live_site):
    """A timeout, then a server error, then the commit's stamp: it passes on the last read."""
    site = live_site(
        TimeoutError('The read operation timed out'),
        http_error(503, 'Service Unavailable'),
        stamp_answer(live_stamp_body(HEAD)),
    )

    assert live_games_problem(commit=HEAD, sleep=site.sleep) is None
    assert len(site.reads) == LIVE_STAMP_ATTEMPTS
    assert site.sleeps == [LIVE_STAMP_RETRY_SECONDS] * (LIVE_STAMP_ATTEMPTS - 1)


def test_a_transient_failure_then_another_commit_fails_on_that_commit(live_site):
    """The read after a timeout answers: what it says is final, with no further reads."""
    site = live_site(TimeoutError('timed out'), stamp_answer(live_stamp_body(OTHER_COMMIT)))

    problem = live_games_problem(commit=HEAD, sleep=site.sleep)

    assert problem == f"the live games are {OTHER_COMMIT}'s, not {HEAD}'s"
    assert len(site.reads) == 2


def test_the_command_passes_when_the_live_games_are_the_commits(live_site, capsys):
    """Run as deploy-site runs it: exit 0 and say so."""
    live_site(stamp_answer(live_stamp_body(HEAD)))

    assert games_site.main(['--commit', HEAD]) == 0
    output = capsys.readouterr()
    assert output.out == f"The live games are {HEAD}'s: nothing to publish\n"
    assert not output.err


def test_the_command_fails_naming_both_commits_and_how_to_republish(live_site, capsys):
    """Another commit's games are live: exit 1, with both commits and the ways to republish."""
    live_site(stamp_answer(live_stamp_body(OTHER_COMMIT)))

    assert games_site.main(['--commit', HEAD]) == 1
    error = capsys.readouterr().err
    assert f"The live site is not {HEAD}'s: the live games are {OTHER_COMMIT}'s" in error
    assert '"Rerun from failed" on the earlier pipeline' in error
    assert (
        f'- from a checkout of main at {HEAD}: {GAMES_BUILD_COMMAND}, then nox -s site-publish'
        in error
    )
    assert '"Rerun workflow from start" of this pipeline fails here again' in error


def test_the_command_waits_between_reads(live_site, capsys):
    """A transient failure is read again after the pause, and each retry is reported."""
    site = live_site(TimeoutError('timed out'), stamp_answer(live_stamp_body(HEAD)))

    assert games_site.main(['--commit', HEAD], sleep=site.sleep) == 0
    assert site.sleeps == [LIVE_STAMP_RETRY_SECONDS]
    assert f'Read 1 of {LIVE_STAMP_ATTEMPTS}: ' in capsys.readouterr().out


def test_the_command_needs_a_commit(capsys):
    """No commit to check is a usage error, before any read."""
    with pytest.raises(SystemExit) as stopped:
        games_site.main([])

    assert stopped.value.code == 2
    assert '--commit' in capsys.readouterr().err
