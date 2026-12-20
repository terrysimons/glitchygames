"""docs/architecture/argument_system.md lists every option the engine's Game Options group adds.

The page is where options are documented (memory: document new options in the same branch);
this checks the group whose options every game has, so a new one cannot land undocumented.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest

from glitchygames.engine import GameEngine
from glitchygames.events.game import GameEventManager
from glitchygames.feature_flags import FEATURE_FLAG_GROUP_TITLE, FEATURE_FLAGS
from glitchygames.replay.tools.registry import tool_flags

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


def test_the_tool_flags_section_counts_the_tool_options():
    """The Tool flags section's count is the registry's: it said 59 long after it was not."""
    section = ARGUMENT_SYSTEM_PAGE.read_text(encoding='utf-8').split('#### Tool flags', 1)[1]
    section = ' '.join(section.split('\n#### ', 1)[0].split())

    count = re.search(r'(\d+) tool options', section)

    assert count is not None, section
    assert int(count.group(1)) == len(tool_flags())


def feature_flags_section() -> str:
    """Return the page's Feature Flags section, up to the next heading of its level.

    Returns:
        The section's text.
    """
    document = ARGUMENT_SYSTEM_PAGE.read_text(encoding='utf-8')
    return document.split('#### Feature Flags', 1)[1].split('\n#### ', 1)[0]


def engine_group_option_count(*, title: str) -> int:
    """Return how many options the engine's parser holds in one group, as ``--help`` shows it.

    Returns:
        The group's options (``--NAME`` / ``--no-NAME`` is one).
    """
    parser = GameEngine.args(argparse.ArgumentParser(prog='game'))
    (group,) = [group for group in parser._action_groups if group.title == title]
    return len(group._group_actions)


@pytest.mark.parametrize(
    ('title', 'help_word'),
    [(FEATURE_FLAG_GROUP_TITLE, 'Feature Flags'), ('Graphics Options', 'Graphics')],
)
def test_the_page_counts_a_groups_options_as_the_parser_holds_them(title, help_word):
    """The help's count and the diagram's are the parser's group's.

    Feature Flags said 1 with 2 declared, and the diagram's Graphics said 20 beside the text's 19.
    """
    document = ' '.join(ARGUMENT_SYSTEM_PAGE.read_text(encoding='utf-8').split())
    expected = str(engine_group_option_count(title=title))

    help_counts = re.findall(rf'(\d+) {help_word}[ ,]', document)
    diagram_counts = re.findall(rf'{title} \((\d+)\)', document)

    assert help_counts == [expected]
    assert diagram_counts == [expected]


@pytest.mark.parametrize('name', sorted(FEATURE_FLAGS))
def test_each_feature_flag_is_listed_with_its_kind_and_effect(name):
    """One bullet per flag, naming its option pair, its kind and its effect."""
    declared = FEATURE_FLAGS[name]
    (bullet,) = [
        line for line in feature_flags_section().splitlines() if line.startswith(f'- `--{name},')
    ]

    assert f'`--{name}, --no-{name}`' in bullet
    assert f'`{declared.kind}`, `{declared.effect}`' in bullet.split(':', 1)[0]
