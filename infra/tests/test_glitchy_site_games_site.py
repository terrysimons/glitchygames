"""The browser games' site: the check both publishers run, and the website composed with it.

Real folders (``tmp_path``), laid out as ``python -m scripts.build_browser_bundle all`` lays
them out and stamped as it stamps; the website is the real ``src/website``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from glitchy_site.games_site import (
    GAMES_BUILD_COMMAND,
    SITE_STAMP_NAME,
    GamesSiteRefusedError,
    compose_site,
    games_site_problem,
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
