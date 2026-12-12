"""Tests for glitchygames/fonts/capabilities.py: what this pygame build can do with fonts."""

from typing import TYPE_CHECKING, cast

import pygame
import pygame.freetype
import pytest

from glitchygames.fonts.capabilities import (
    PROBE_CATALOG_PATH,
    PROBE_FONT_SIZE,
    PROBE_SCRIPT,
    PROBE_TEXT,
    FrontEndCapabilities,
    front_end_capabilities,
    probe_file_path,
)
from glitchygames.fonts.catalog import engine_catalog, load_catalog
from glitchygames.fonts.font_licenses import license_problems
from tests.fonts.catalog_checks import file_problems

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture

    from glitchygames.fonts.font_manager import GameFont


@pytest.fixture(autouse=True)
def fresh_capabilities() -> Iterator[None]:
    """Clear the probe's cached answer before and after each test, so none leaks.

    tests/front_end_probe_warm.py warms it again once the test's patches are gone.

    Yields:
        None: Control to the test.
    """
    front_end_capabilities.cache_clear()
    yield
    front_end_capabilities.cache_clear()


def test_this_desktop_build_shapes_text():
    """On this desktop build text is shaped.

    It holds for a pygame-ce wheel built with HarfBuzz (the macOS, Linux and Windows desktop
    wheels, 2026-12-05). The Raspberry Pi wheels are unverified: a to-do in plans/future-work.md
    runs this on the Pis.
    """
    capabilities = front_end_capabilities()

    assert capabilities == FrontEndCapabilities(shapes_text=True)


def test_the_answer_is_probed_once_per_process(mocker: MockerFixture):
    """A second call returns the cached answer without opening a font again."""
    front_end_capabilities()
    font_spy = mocker.spy(pygame.font, 'Font')

    front_end_capabilities()

    assert font_spy.call_count == 0


def test_the_probe_never_opens_a_woff2_file(mocker: MockerFixture):
    """No font constructor is given a WOFF2 file while the probe runs.

    Regression (#346): opening the probe's WOFF2 file with pygame.freetype.Font crashed the
    interpreter with a segmentation fault on CircleCI's Windows machines (Python 3.15.2), in
    glitchygames font-cache-fill and in every pytest worker the harness warmed. No except clause
    catches that, so the probe must not open a WOFF2 file in process at all.
    """
    pygame_font = mocker.spy(pygame.font, 'Font')
    freetype_font = mocker.spy(pygame.freetype, 'Font')

    front_end_capabilities()

    opened = [
        str(call.args[0]) for call in (*pygame_font.call_args_list, *freetype_font.call_args_list)
    ]
    assert opened, 'the probe opened no font at all: this check measured nothing'
    assert [path for path in opened if path.lower().endswith('.woff2')] == []


def test_the_capabilities_have_no_woff2_answer():
    """The capability object says nothing about WOFF2: the engine never prefers it (#346)."""
    assert set(FrontEndCapabilities.model_fields) == {'shapes_text'}


def test_a_missing_set_script_means_text_is_not_shaped(mocker: MockerFixture):
    """With set_script raising pygame.error, shapes_text is False and nothing propagates."""

    class BuildWithoutShaping(pygame.font.Font):
        """A real font whose set_script raises, as a build compiled without HarfBuzz does."""

        def set_script(self, script_code):
            """Refuse the script, as a build without shaping does.

            Raises:
                pygame.error: Always.
            """
            message = 'set_script is not available'
            raise pygame.error(message)

    # pygame.font.Font is an immutable type, so its method cannot be patched in place.
    mocker.patch('pygame.font.Font', new=BuildWithoutShaping)

    capabilities = front_end_capabilities()

    assert capabilities.shapes_text is False


def test_shaping_makes_the_probe_word_narrower_than_without():
    """The invariant the probe rests on: joined letters are narrower than unjoined ones."""
    pygame.font.init()
    font_path = str(probe_file_path(font_id='probe-ttf'))
    unshaped_font = pygame.font.Font(font_path, PROBE_FONT_SIZE)
    shaped_font = pygame.font.Font(font_path, PROBE_FONT_SIZE)
    shaped_font.set_script(PROBE_SCRIPT)
    shaped_font.set_direction(pygame.DIRECTION_RTL)

    unshaped_width = unshaped_font.render(
        PROBE_TEXT, antialias=True, color=(255, 255, 255)
    ).get_width()
    shaped_width = shaped_font.render(PROBE_TEXT, antialias=True, color=(255, 255, 255)).get_width()

    # Measured 2026-12-05 on desktop (pygame-ce 2.5.8): unshaped 85 px, shaped 61 px.
    assert shaped_width < unshaped_width


PROBE_FONT_IDS = ('probe-ttf',)


def test_the_probe_is_not_in_the_engine_catalog():
    """Nobody selects the probe, so the engine catalog does not list it."""
    engine_ids = {entry.id for entry in engine_catalog().fonts}

    assert engine_ids.isdisjoint(PROBE_FONT_IDS)


@pytest.mark.parametrize('error_type', [AttributeError, TypeError, ValueError])
def test_any_error_from_set_script_means_text_is_not_shaped(
    mocker: MockerFixture, error_type: type[Exception]
):
    """A build whose set_script is absent or has another signature answers False, never raises."""

    class BuildWithOtherShaping(pygame.font.Font):
        """A real font whose set_script fails with the given error type."""

        def set_script(self, script_code):
            """Fail as a build with no or a different set_script does (the parametrized error)."""
            raise error_type

    mocker.patch('pygame.font.Font', new=BuildWithOtherShaping)

    assert front_end_capabilities().shapes_text is False


def test_a_missing_probe_file_is_a_packaging_defect_and_propagates(mocker: MockerFixture):
    """The probe's own lookup failure is not a build capability: it is not swallowed."""
    mocker.patch(
        'glitchygames.fonts.capabilities.probe_file_path', side_effect=ValueError('no probe file')
    )

    with pytest.raises(ValueError, match='no probe file'):
        front_end_capabilities()


@pytest.mark.parametrize('font_id', PROBE_FONT_IDS)
def test_probe_files_match_their_catalog_rows(font_id: str):
    """Each probe file's SHA-256 and size match its row in the probe catalog."""
    catalog = load_catalog(path=PROBE_CATALOG_PATH)
    entry = catalog.entry(font_id=font_id)

    assert entry is not None
    assert file_problems(catalog=catalog, entry=entry) == []


@pytest.mark.parametrize('font_id', PROBE_FONT_IDS)
def test_probe_licenses_have_no_problems(font_id: str):
    """The probe's license is accepted and its text file exists."""
    catalog = load_catalog(path=PROBE_CATALOG_PATH)
    entry = catalog.entry(font_id=font_id)

    assert entry is not None
    assert license_problems(entry=entry, catalog=catalog) == []


@pytest.mark.parametrize('font_id', PROBE_FONT_IDS)
def test_probe_files_have_a_glyph_for_every_probe_character(font_id: str):
    """The probe has no script to cover, so check the concrete need: its own text."""
    pygame.freetype.init()
    # Read through GameFont: pygame's stubs say get_metrics never returns None for a character
    # the face lacks, but it does (the same note as covered_scripts in fonts/scripts.py).
    font = cast(
        'GameFont', pygame.freetype.Font(str(probe_file_path(font_id=font_id)), PROBE_FONT_SIZE)
    )

    missing = [character for character in PROBE_TEXT if font.get_metrics(character)[0] is None]
    assert missing == []


PROBE_ENTRY_WITHOUT_BUNDLED_FILE = """
[[font]]
id = "probe-remote"
family = "Probe Remote"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = []

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "b7e8ec7356218c55c66634d08cf43e4d343066c8bde7eb41640bbd650bc5a73c"
bytes = 4536

[[font.files.sources]]
kind = "github"
repository = "example/probe"
tag = "v1"
asset = "probe.ttf"
"""


def test_an_unknown_probe_id_raises_naming_the_id():
    """The probe catalog has no such entry: a ValueError names the id."""
    with pytest.raises(ValueError, match='probe-nonexistent'):
        probe_file_path(font_id='probe-nonexistent')


def test_a_probe_entry_with_no_bundled_file_raises_naming_the_id(
    tmp_path: Path, mocker: MockerFixture
):
    """An entry whose files have no bundled source: a ValueError names the id."""
    catalog_path = tmp_path / 'catalog.toml'
    catalog_path.write_text(PROBE_ENTRY_WITHOUT_BUNDLED_FILE)
    mocker.patch('glitchygames.fonts.capabilities.PROBE_CATALOG_PATH', catalog_path)

    with pytest.raises(ValueError, match='probe-remote'):
        probe_file_path(font_id='probe-remote')
