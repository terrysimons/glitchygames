"""Tests for scripts/build_sprite_glyphs.py, the dev script that derives the frozen glyph runs."""

import pytest
from scripts import build_sprite_glyphs as script

from glitchygames.sprites import glyphs

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def test_the_frozen_runs_are_what_the_script_derives_on_this_python():
    """The committed runs equal a fresh derivation: a rule or exclusion change must regenerate."""
    tiers = script.build_tiers()

    assert ''.join(tiers['ASCII_PUNCTUATION']) == glyphs.ascii_punctuation_glyphs()
    assert ''.join(tiers['ACCENTED_LATIN']) == glyphs.accented_latin_glyphs()
    assert ''.join(tiers['GREEK_AND_CYRILLIC']) == glyphs.greek_and_cyrillic_glyphs()
    assert ''.join(tiers['OTHER_SINGLE_CELL']) == glyphs.other_single_cell_glyphs()
    assert ''.join(tiers['DOUBLE_WIDTH']) == glyphs.double_width_glyphs()
    assert script.main(['--check']) == 0


def test_the_glyph_rules_refuse_what_they_should():
    """Each rule can fail: a quote, a space, a combining mark, a Hebrew letter and a wrong width."""
    assert script.is_allowed_glyph('e')
    assert script.is_allowed_glyph('é')
    assert script.is_allowed_glyph('一', double_width=True)
    assert not script.is_allowed_glyph('"')
    assert not script.is_allowed_glyph(' ')
    assert not script.is_allowed_glyph('́')
    assert not script.is_allowed_glyph('א')  # reads right to left: it would reorder a row
    assert not script.is_allowed_glyph('豈', double_width=True)  # NFKC changes it
    assert not script.is_allowed_glyph('一')  # two cells wide, not a single-cell tier
    assert not script.is_allowed_glyph('e', double_width=True)


def test_the_core_glyphs_and_the_ascii_punctuation_order_are_checked(mocker):
    """A wrong punctuation order is refused, and the runs compress and expand to the same glyphs."""
    assert script.ascii_punctuation()[0] == '!'
    assert len(script.ascii_punctuation()) == 27
    assert script.compress_to_runs(glyphs='abcxyz') == [(0x61, 0x63), (0x78, 0x7A)]
    mocker.patch.object(script, 'ASCII_PUNCTUATION_ORDER', script.ASCII_PUNCTUATION_ORDER[1:])
    with pytest.raises(ValueError, match='must list exactly'):
        script.ascii_punctuation()
    mocker.stopall()


def test_confusables_data_excludes_a_character_that_maps_to_an_earlier_glyph():
    """With a confusables line mapping a Greek letter to ``z``, that letter leaves tier 3."""
    sample = '03B6 ;\t007A ;\tMA\t# ( zeta to z ) GREEK SMALL LETTER ZETA to LATIN SMALL LETTER Z\n'

    assert 'ζ' in script.build_tiers()['GREEK_AND_CYRILLIC']
    assert 'ζ' not in script.build_tiers(confusables_text=sample)['GREEK_AND_CYRILLIC']
    assert script.parse_confusables(text=sample, earlier={'z'}) == frozenset({'ζ'})
    assert not script.parse_confusables(text='not a data line\n', earlier={'z'})


def test_a_hand_picked_symbol_that_breaks_a_rule_is_refused(mocker):
    """A tier 4 symbol that fails a glyph rule stops the script instead of shipping."""
    mocker.patch.object(script, 'OTHER_SYMBOLS', ('"',))

    with pytest.raises(ValueError, match='breaks the glyph rules'):
        script.build_tiers()
