"""docs/architecture/argument_system.md lists every option the engine's Game Options group adds.

The page is where options are documented (memory: document new options in the same branch);
this checks the group whose options every game has, so a new one cannot land undocumented.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest

from glitchygames.events.game import GameEventManager

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

ARGUMENT_SYSTEM_PAGE = (
    Path(__file__).resolve().parent.parent / 'docs' / 'architecture' / 'argument_system.md'
)


def game_options_section() -> str:
    """Return the page's Game Options section, up to the next heading of its level.

    Returns:
        The section's text.
    """
    document = ARGUMENT_SYSTEM_PAGE.read_text(encoding='utf-8')
    return document.split('#### Game Options', 1)[1].split('\n#### ', 1)[0]


def game_option_flags() -> list[str]:
    """List every long flag ``GameEventManager.args`` adds, as its help names them.

    Returns:
        The flags, as written on the command line, each once.
    """
    parser = GameEventManager.args(argparse.ArgumentParser(add_help=False))
    return list(dict.fromkeys(re.findall(r'--[a-z][a-z-]*', parser.format_help())))


@pytest.mark.parametrize('flag', game_option_flags())
def test_every_game_option_is_listed_in_the_game_options_section(flag):
    """Each flag starts one bullet of the section, in backticks."""
    bullets = [line for line in game_options_section().splitlines() if line.startswith('- ')]

    assert any(flag in bullet.split('(', 1)[0] for bullet in bullets), flag


def test_missing_fonts_is_documented_with_both_values_and_its_default():
    """Decision 15's option: error (the default) or fallback."""
    section = game_options_section().splitlines()
    (bullet,) = [line for line in section if line.startswith('- `--missing-fonts')]

    assert '{error,fallback}' in bullet
    assert 'default `error`' in bullet
