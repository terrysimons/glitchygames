"""The shared checks of what the AI reads: they find a private path and a raised property."""

from __future__ import annotations

from pathlib import Path

import pytest

import glitchygames
from glitchygames.testing import ai_reads

ENGINE_FILE = str(Path(glitchygames.__file__).parent / 'assets' / 'raspberry.toml')


def test_every_string_is_found_keys_and_nested_values_included():
    """A path can hide in a key or deep in a list."""
    assert ai_reads.strings_anywhere({'a': ['b', {'c': ('d', 1)}], 2: None}) == [
        'a',
        'b',
        'c',
        'd',
    ]


def test_a_path_under_an_import_folder_is_reported_naming_the_subject():
    """The engine's own file, absolute, names the user's folders above the package."""
    with pytest.raises(AssertionError, match=r'cobra: the AI would be sent these private paths'):
        ai_reads.check_ai_read_names_no_private_path(
            description={'sprites': [{'source': ENGINE_FILE}]}, subject='cobra'
        )


def test_a_path_under_the_home_folder_is_reported(tmp_path, mocker):
    """A save in a user's folder, even where no import comes from."""
    mocker.patch.object(Path, 'home', return_value=tmp_path)

    with pytest.raises(AssertionError, match=r'slot1\.json'):
        ai_reads.check_ai_read_names_no_private_path(
            description={'save': str(tmp_path / 'slot1.json')}, subject='game'
        )


def test_relative_paths_and_routes_pass():
    """What the path rule sends is no leak."""
    ai_reads.check_ai_read_names_no_private_path(
        description={'source_path': 'glitchygames/assets/raspberry.toml', 'route': '/api/v1/x'},
        subject='sprite',
    )


def test_no_home_folder_or_a_root_home_still_checks(mocker):
    """A system with no home, or a container whose home is /, still has its import folders."""
    mocker.patch.object(Path, 'home', side_effect=RuntimeError('no home'))
    without_home = ai_reads.private_folders()
    mocker.patch.object(Path, 'home', return_value=Path('/'))

    assert without_home
    assert '/' not in ai_reads.private_folders()


def test_a_raised_property_is_reported_by_where_it_is():
    """The failure names the property, nested or not."""
    with pytest.raises(
        AssertionError, match=r"sprite: these properties raised: \['frame_manager.broken'\]"
    ):
        ai_reads.check_ai_read_has_no_raised_property(
            description={'frame_manager': {'broken': '<raised ValueError>'}, 'ok': [1, 'x']},
            subject='sprite',
        )


def test_a_reading_with_nothing_raised_passes():
    """Strings that merely mention raising are no property that raised."""
    ai_reads.check_ai_read_has_no_raised_property(
        description={'note': 'it raised <raised>', 'items': [{'name': 'x'}]}, subject='sprite'
    )
