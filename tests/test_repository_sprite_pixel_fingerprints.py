"""Every sprite file the repository tracks still draws the pixels its fingerprints recorded.

No other check looks at what a sprite file draws: the Papyrus review recolored one scarab pixel
and every test and every recording passed, since replays compare geometry and state, not pixels
(the owner, 2026-12-21). So each frame of each sprite file has a fingerprint (its size and a digest
of the RGBA pixels it draws through the engine's loader:
glitchygames/testing/sprite_fingerprints.py) in ``tests/fixtures/sprite_pixel_fingerprints.toml``,
and this compares:

- a frame whose size or pixels changed fails, naming its file, animation and frame;
- a sprite file with no fingerprint fails, and so does a fingerprint whose file is gone;
- each failure names the command that re-takes them (``scripts/record_sprite_fingerprints.py``),
  to run only for an intended change, reviewed in the diff as a golden's re-recording is.

The sprite files are the one discovery every repository sprite check uses (tests/
repository_sprite_files.py's ``REPOSITORY_SPRITE_FILES``: tracked files whose content is a
sprite's), listed ones included: they ship or tests rely on them too. Nothing is drawn on the
display: a sprite load only needs one set.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest
from scripts.record_sprite_fingerprints import FINGERPRINTS_PATH, HEADER, RETAKE_COMMAND

from glitchygames.display_mode import set_display_mode
from glitchygames.testing import sprite_fingerprints
from tests.repository_sprite_files import (
    QUICKLOOK_EDGE_CASE_SPRITE_FILES,
    REPOSITORY_SPRITE_FILES,
    repository_sprite_file_id,
)

if TYPE_CHECKING:
    from glitchygames.testing.sprite_fingerprints import SpriteFingerprint

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

RETAKE_ADVICE = f'If the change is intended, re-take the fingerprints with `{RETAKE_COMMAND}`'
# QuickLook's edge cases (tests/repository_sprite_files.py) load with the loader's pixel-row
# repairs, one warning per repaired part: how many each logs, by file name
PIXEL_ROW_REPAIRS_LOGGED = {
    'ragged-animated.toml': 1,
    'ragged-static.toml': 1,
    'rows-edge-cases.toml': 8,
    'rows-static-pyramid.toml': 1,
}


def sprite_file_cases() -> list[object]:
    """Return every repository sprite file, each edge case with the repairs it logs declared.

    Returns:
        The parametrize values: a path, or a ``pytest.param`` with its ``expected_log``.

    """
    cases: list[object] = []
    for sprite_file in REPOSITORY_SPRITE_FILES:
        repairs = PIXEL_ROW_REPAIRS_LOGGED.get(sprite_file.name, 0)
        if repository_sprite_file_id(sprite_file) in QUICKLOOK_EDGE_CASE_SPRITE_FILES and repairs:
            cases.append(
                pytest.param(
                    sprite_file,
                    marks=pytest.mark.expected_log(
                        'WARNING', 'game.sprites.animated', 'pixel rows repaired', count=repairs
                    ),
                )
            )
        else:
            cases.append(sprite_file)
    return cases


@pytest.fixture(scope='module')
def recorded_fingerprints() -> dict[str, SpriteFingerprint]:
    """Read the committed fingerprints once per module, by path.

    Returns:
        Path -> its recorded fingerprint.

    """
    return sprite_fingerprints.by_name(
        fingerprints=sprite_fingerprints.parse_fingerprints(
            text=FINGERPRINTS_PATH.read_text(encoding='utf-8')
        )
    )


@pytest.fixture
def display():
    """Give the sprite loader a display (nothing is drawn on it)."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


@pytest.mark.usefixtures('display')
@pytest.mark.parametrize('sprite_file', sprite_file_cases(), ids=repository_sprite_file_id)
def test_sprite_file_draws_its_recorded_pixels(sprite_file, recorded_fingerprints):
    """Every frame of the sprite file has its recorded size and pixels."""
    name = repository_sprite_file_id(sprite_file)
    current = sprite_fingerprints.sprite_fingerprint(sprite_file=sprite_file, name=name)

    problems = sprite_fingerprints.sprite_differences(
        recorded=recorded_fingerprints.get(name), current=current
    )

    assert not problems, '\n'.join([*problems, RETAKE_ADVICE])


def test_every_fingerprint_has_its_sprite_file(recorded_fingerprints):
    """No fingerprint is left for a sprite file that is gone (moved, deleted or no sprite now)."""
    problems = sprite_fingerprints.stale_fingerprints(
        recorded=recorded_fingerprints.values(),
        sprite_file_names=[repository_sprite_file_id(path) for path in REPOSITORY_SPRITE_FILES],
    )

    assert not problems, '\n'.join([*problems, RETAKE_ADVICE])


def test_the_recording_is_the_writers_text(recorded_fingerprints):
    """The committed file is exactly what the re-take writes for its fingerprints: never edited."""
    text = sprite_fingerprints.fingerprints_text(
        fingerprints=recorded_fingerprints.values(), header=HEADER
    )

    assert FINGERPRINTS_PATH.read_text(encoding='utf-8') == text
