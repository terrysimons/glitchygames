"""Tests for glitchygames.toml_text: strings, keys and scalars written as TOML text."""

import datetime as dt
import math
import tomllib
from typing import cast

import pytest

from glitchygames import toml_text


class TestTomlValueFormatting:
    """The TOML text writers produce values tomllib reads back unchanged."""

    @staticmethod
    def _read_back(written_value: str) -> object:
        """Parse one written TOML value.

        Returns:
            object: The value tomllib reads.

        """
        return tomllib.loads(f'value = {written_value}\n')['value']

    def test_basic_string_escapes_control_characters_and_delete(self):
        """Control characters without a short escape, and DEL, use unicode escapes."""
        original = 'a\x01b\x1fc\x7f'
        written = toml_text.toml_basic_string(original)
        assert written == '"a\\u0001b\\u001Fc\\u007F"'
        assert self._read_back(written) == original

    def test_multiline_string_escapes_control_characters_and_keeps_newlines(self):
        """A multi-line string keeps inner newlines literal and escapes other controls."""
        original = 'first\x02line\nsecond\x7fline'
        written = toml_text.toml_multiline_basic_string(original)
        assert '\\u0002' in written
        assert '\\u007F' in written
        assert 'line\nsecond' in written
        assert self._read_back(written) == original

    @pytest.mark.parametrize(
        ('key', 'expected'),
        [('idle_left-2', 'idle_left-2'), ('has space', '"has space"'), ('', '""')],
    )
    def test_key_is_bare_only_when_toml_allows_it(self, key, expected):
        """Keys with only bare-key characters stay bare; anything else is quoted."""
        assert toml_text.toml_key(key) == expected

    @pytest.mark.parametrize(
        ('value', 'expected'),
        [
            (True, 'true'),
            (False, 'false'),
            (42, '42'),
            (0.25, '0.25'),
            (float('inf'), 'inf'),
            (float('-inf'), '-inf'),
            ('a"b', '"a\\"b"'),
        ],
    )
    def test_scalar_round_trips(self, value, expected):
        """Booleans, integers, floats and strings are written in TOML syntax."""
        written = toml_text.toml_scalar(value)
        assert written == expected
        assert self._read_back(written) == value

    def test_scalar_nan_is_written_as_nan(self):
        """NaN is written as TOML's nan (which never equals itself)."""
        written = toml_text.toml_scalar(float('nan'))
        assert written == 'nan'
        assert math.isnan(cast('float', self._read_back(written)))

    def test_scalar_refuses_other_types(self):
        """A list (or any non-scalar) cannot be written as a scalar."""
        with pytest.raises(TypeError, match='list'):
            toml_text.toml_scalar([1, 2])

    @pytest.mark.parametrize(
        'value',
        [
            dt.date(2026, 12, 28),
            dt.time(1, 2, 3),
            dt.datetime(2026, 12, 28, 1, 2, 3, tzinfo=dt.UTC),
        ],
    )
    def test_scalar_writes_dates_and_times_as_toml_literals(self, value):
        """A date, time or datetime is written as its ISO 8601 literal, which tomllib reads back."""
        written = toml_text.toml_scalar(value)
        assert written == value.isoformat()
        assert self._read_back(written) == value
