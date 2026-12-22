"""scripts/record_sprite_fingerprints.py re-takes every tracked sprite file's pixel fingerprints.

It prints each difference from the recording it replaces, writes the new one, and exits non-zero
on any error: git cannot list the files, the old recording cannot be read, or the new one cannot be
written.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest
from scripts import record_sprite_fingerprints

from glitchygames.display_mode import set_display_mode
from glitchygames.exit_codes import ExitCode
from glitchygames.testing import sprite_fingerprints
from tests.ledger_repositories import git

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

SPRITE = '''[glitchygames]
kind = "sprite"
version = 1

[sprite]
name = "dot"
pixels = """
ab
"""

[colors."a"]
red = 10
green = 20
blue = 30

[colors."b"]
red = 40
green = 50
blue = 60
'''


@pytest.fixture
def display():
    """Give the sprite loader a display (nothing is drawn on it)."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """Return a git repository tracking one sprite file, ``dot.toml``.

    Returns:
        The repository.

    """
    git(repository=tmp_path, arguments=['init', '--quiet'])
    (tmp_path / 'dot.toml').write_text(SPRITE, encoding='utf-8')
    git(repository=tmp_path, arguments=['add', 'dot.toml'])
    return tmp_path


@pytest.mark.usefixtures('display')
def test_a_first_take_writes_every_sprite_and_names_it_new(repository, capsys):
    """With no recording yet, each sprite is reported new and the written text reads back."""
    fingerprints_path = repository / 'fingerprints.toml'

    exit_code = record_sprite_fingerprints.record(
        repository_root=repository, fingerprints_path=fingerprints_path
    )

    assert exit_code == ExitCode.SUCCESS
    output = capsys.readouterr().out
    assert 'dot.toml: no fingerprint recorded\n' in output
    assert output.endswith(f'1 sprite files, 1 frames, 1 difference(s) -> {fingerprints_path}\n')
    text = fingerprints_path.read_text(encoding='utf-8')
    assert text == sprite_fingerprints.fingerprints_text(
        fingerprints=sprite_fingerprints.parse_fingerprints(text=text),
        header=record_sprite_fingerprints.HEADER,
    )
    assert [sprite.path for sprite in sprite_fingerprints.parse_fingerprints(text=text)] == [
        'dot.toml'
    ]


@pytest.mark.usefixtures('display')
def test_a_retake_reports_the_changed_frame(repository, capsys):
    """A recolored pixel is named in the re-take's report, and the new recording matches it."""
    fingerprints_path = repository / 'fingerprints.toml'
    record_sprite_fingerprints.record(
        repository_root=repository, fingerprints_path=fingerprints_path
    )
    (repository / 'dot.toml').write_text(SPRITE.replace('blue = 60', 'blue = 61'), encoding='utf-8')
    capsys.readouterr()

    exit_code = record_sprite_fingerprints.record(
        repository_root=repository, fingerprints_path=fingerprints_path
    )

    assert exit_code == ExitCode.SUCCESS
    assert capsys.readouterr().out.splitlines()[0] == (
        "dot.toml animation 'dot' frame 0: pixels changed"
    )


@pytest.mark.usefixtures('display')
def test_an_unreadable_recording_fails_and_is_left_as_it_was(repository, capsys):
    """A recording that is not the writer's TOML is refused, not overwritten."""
    fingerprints_path = repository / 'fingerprints.toml'
    fingerprints_path.write_text('[[sprite_file]]\nwidth = \n', encoding='utf-8')

    exit_code = record_sprite_fingerprints.record(
        repository_root=repository, fingerprints_path=fingerprints_path
    )

    assert exit_code == ExitCode.INTERNAL_ERROR
    assert capsys.readouterr().err.startswith(f'cannot read {fingerprints_path}: ')
    assert fingerprints_path.read_text(encoding='utf-8') == '[[sprite_file]]\nwidth = \n'


@pytest.mark.usefixtures('display')
def test_a_folder_git_cannot_list_fails(tmp_path, capsys):
    """Outside a git checkout no file can be listed: the run fails rather than record none."""
    exit_code = record_sprite_fingerprints.record(
        repository_root=tmp_path, fingerprints_path=tmp_path / 'fingerprints.toml'
    )

    assert exit_code == ExitCode.INTERNAL_ERROR
    assert capsys.readouterr().err.startswith('git ls-files failed in ')
    assert not (tmp_path / 'fingerprints.toml').exists()


@pytest.mark.usefixtures('display')
def test_a_recording_that_cannot_be_written_fails(repository, capsys):
    """A missing folder for the recording fails the run."""
    fingerprints_path = repository / 'missing' / 'fingerprints.toml'

    exit_code = record_sprite_fingerprints.record(
        repository_root=repository, fingerprints_path=fingerprints_path
    )

    assert exit_code == ExitCode.CANNOT_WRITE_OUTPUT
    assert capsys.readouterr().err.startswith(f'cannot write {fingerprints_path}: ')


@pytest.mark.usefixtures('display')
def test_main_re_takes_the_repositorys_recording_and_exits_zero(repository, mocker, capsys):
    """The command itself: it records the repository's sprites where the recording lives."""
    fingerprints_path = repository / 'tests' / 'fixtures' / 'fingerprints.toml'
    fingerprints_path.parent.mkdir(parents=True)
    mocker.patch.object(record_sprite_fingerprints, 'PROJECT_ROOT', repository)
    mocker.patch.object(record_sprite_fingerprints, 'FINGERPRINTS_PATH', fingerprints_path)

    with pytest.raises(SystemExit) as exit_info:
        record_sprite_fingerprints.main([])

    assert exit_info.value.code == ExitCode.SUCCESS
    assert capsys.readouterr().out.endswith(
        f'1 sprite files, 1 frames, 1 difference(s) -> {fingerprints_path}\n'
    )
    assert [
        sprite.path
        for sprite in sprite_fingerprints.parse_fingerprints(
            text=fingerprints_path.read_text(encoding='utf-8')
        )
    ] == ['dot.toml']
    assert pygame.display.get_surface() is not None


def test_help_prints_the_usage_and_records_nothing(capsys):
    """``--help`` exits 0 before any sprite loads, and leaves the committed recording untouched."""
    before = record_sprite_fingerprints.FINGERPRINTS_PATH.read_text(encoding='utf-8')

    with pytest.raises(SystemExit) as exit_info:
        record_sprite_fingerprints.main(['--help'])

    assert exit_info.value.code == ExitCode.SUCCESS
    assert 'Re-take the pixel fingerprints' in capsys.readouterr().out
    assert record_sprite_fingerprints.FINGERPRINTS_PATH.read_text(encoding='utf-8') == before


def test_an_unknown_argument_is_refused():
    """Any argument but ``--help`` is refused, recording nothing."""
    with pytest.raises(SystemExit) as exit_info:
        record_sprite_fingerprints.main(['--check'])

    assert exit_info.value.code == ExitCode.ARGUMENT_PARSER_ERROR
