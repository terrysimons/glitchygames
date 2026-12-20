"""docs/architecture/argument_system.md lists every option the engine's Game Options group adds.

The page is where options are documented (memory: document new options in the same branch);
this checks the group whose options every game has, so a new one cannot land undocumented.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict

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


# argparse's own groups, not a layer's
ARGPARSE_OWN_GROUPS = frozenset({'positional arguments', 'options'})
# How the page writes a small count in prose
NUMBER_WORDS = ('no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten')


class ArgumentGroupCount(BaseModel):
    """One of the engine parser's groups, counted as ``--help`` shows it.

    Attributes:
        title: The group's title (``Graphics Options``).
        options: Its options (``--NAME`` / ``--no-NAME`` is one), hidden ones included.
        hidden: Those ``--help`` does not show.
        layer: 1 for the engine's own groups (up to the Feature Flags), 2 for the managers' and
            the fonts'.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    title: str
    options: int
    hidden: int
    layer: int


def engine_argument_groups() -> list[ArgumentGroupCount]:
    """Count every group ``GameEngine.args`` adds, in the order it adds them.

    Returns:
        Each group's counts.
    """
    parser = GameEngine.args(argparse.ArgumentParser(prog='game'))
    counts: list[ArgumentGroupCount] = []
    layer = 1
    for group in parser._action_groups:
        if group.title is None or group.title in ARGPARSE_OWN_GROUPS:
            continue
        actions = group._group_actions
        counts.append(
            ArgumentGroupCount(
                title=group.title,
                options=len(actions),
                hidden=sum(action.help == argparse.SUPPRESS for action in actions),
                layer=layer,
            )
        )
        if group.title == FEATURE_FLAG_GROUP_TITLE:
            layer = 2
    return counts


def page_text() -> str:
    """Return the page with its whitespace collapsed, so a count split over lines reads as one.

    Returns:
        The text.
    """
    return ' '.join(ARGUMENT_SYSTEM_PAGE.read_text(encoding='utf-8').split())


@pytest.mark.parametrize(
    'group',
    [group for group in engine_argument_groups() if group.options],
    ids=lambda group: group.title,
)
def test_the_page_counts_each_groups_options_as_the_parser_holds_them(group):
    """The diagram's count (all, and the hidden) and the help text's (shown, and more hidden).

    The diagram names a layer 1 group by its title and a layer 2 group by its first word. Each
    count said something else once: Feature Flags 1 with 2 declared, Graphics 20 beside 19,
    Diagnostics (62, 3 hidden) and 59 shown with the parser at 70 and 4, Game 4 with 5.
    """
    short_name = group.title.removesuffix(' Options')
    diagram_name = group.title if group.layer == 1 else short_name
    hidden = str(group.hidden) if group.hidden else ''

    diagram_counts = re.findall(
        rf'{re.escape(diagram_name)} \((\d+)(?:, (\d+) hidden)?\)', page_text()
    )
    help_counts = re.findall(
        rf'(\d+) {re.escape(short_name)}(?: \((\d+) more hidden\))?[ ,]', page_text()
    )

    assert diagram_counts == [(str(group.options), hidden)]
    assert help_counts == [(str(group.options - group.hidden), hidden)]


def test_the_page_counts_the_empty_groups_and_the_managers_groups():
    """Layer 2's groups: how many, and how many add no option yet (``--help`` leaves them out)."""
    layer_two = [group for group in engine_argument_groups() if group.layer == 2]
    empty = sum(not group.options for group in layer_two)
    document = page_text()

    assert f'the {len(layer_two)} event managers' in document
    assert f'(the {empty} without a count add empty groups)' in document
    assert f'and {empty} reserved groups with no options yet' in document
    assert f'the {NUMBER_WORDS[empty]} empty groups are left out' in document


def test_the_page_names_every_layer_two_group_in_its_order():
    """The diagram's Layer 2 note lists each group by its first word, as the parser adds them."""
    layer_two = [group for group in engine_argument_groups() if group.layer == 2]
    (note,) = re.findall(
        r'Note over MANAGERS: Layer 2, in this order<br/>(.*?)<br/>\(', page_text()
    )
    named = [
        re.sub(r' \(\d+\)$', '', name.strip()) for name in note.replace('<br/>', ' ').split(',')
    ]

    assert named == [group.title.removesuffix(' Options') for group in layer_two]


@pytest.mark.parametrize('name', sorted(FEATURE_FLAGS))
def test_each_feature_flag_is_listed_with_its_kind_and_effect(name):
    """One bullet per flag, naming its option pair, its kind and its effect."""
    declared = FEATURE_FLAGS[name]
    (bullet,) = [
        line for line in feature_flags_section().splitlines() if line.startswith(f'- `--{name},')
    ]

    assert f'`--{name}, --no-{name}`' in bullet
    assert f'`{declared.kind}`, `{declared.effect}`' in bullet.split(':', 1)[0]
