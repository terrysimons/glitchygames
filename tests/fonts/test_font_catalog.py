"""Tests for glitchygames/fonts/catalog.py: the font catalog schema and loader."""

import hashlib
import re
import shutil
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pygame
import pygame.freetype
import pytest
import tomlkit
from pydantic import ValidationError

from glitchygames.checks import required
from glitchygames.fonts.catalog import (
    CORE_FACE_IDS,
    CORE_FAMILY_COUNT,
    ENGINE_CATALOG_PATH,
    FONT_FILE_SIGNATURES,
    FontCatalog,
    FontEntry,
    FontFile,
    GithubZipSource,
    LicenseArtifact,
    NotAFontFileError,
    UrlSource,
    download_bytes,
    download_url,
    engine_catalog,
    load_catalog,
    require_font_file,
)
from glitchygames.fonts.fallback import CORE_FACE_FOR_ROLE
from glitchygames.fonts.font_cache import FetchedContentMismatchError, FontCacheDisabledError
from glitchygames.fonts.font_licenses import (
    ACCEPTED_FONT_LICENSES,
    COPYRIGHT_LINE,
    LICENSE_NAMES,
    LICENSE_REQUIREMENTS,
    fetched_artifact_path,
    license_name,
    license_problems,
    missing_artifacts,
    store_artifact,
)
from glitchygames.fonts.scripts import covered_scripts
from tests.fonts.catalog_checks import file_problems, filled_engine_face_path
from tests.fonts.font_fixtures import (
    fixture_catalog,
    write_pinned_artifact,
    write_text_as_windows_does,
)

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

VALID_SHA256 = 'a' * 64


def _catalog_text(
    *,
    font_id: str = 'sample',
    extra_font_line: str = '',
    sha256: str = VALID_SHA256,
    kinds: str = '["readable"]',
) -> str:
    """Build one-entry catalog TOML text.

    Returns:
        str: The catalog text.
    """
    return f"""
[[font]]
id = "{font_id}"
family = "Sample"
designer = "Sample Designer"
description = "A sample face for the catalog tests."
weight = 400
italic = false
kinds = {kinds}
scripts = ["Latn"]
{extra_font_line}

[font.license]
spdx = "OFL-1.1"
text = "LICENSE.txt"

[[font.files]]
format = "ttf"
sha256 = "{sha256}"
bytes = 10

[[font.files.sources]]
kind = "bundled"
path = "Sample.ttf"
"""


def _write(*, directory: Path, text: str) -> Path:
    path = directory / 'catalog.toml'
    path.write_text(text)
    return path


def test_engine_catalog_holds_the_four_vera_faces():
    """The engine catalog starts with the four Bitstream Vera faces."""
    identifiers = {entry.id for entry in engine_catalog().fonts}

    assert {'vera', 'verabd', 'verait', 'verabi'} <= identifiers


CORE_FACE_KINDS = {
    'noto-sans-regular': {'readable'},
    'noto-sans-bold': {'readable'},
    'atkinson-hyperlegible-next-regular': {'readable'},
    'atkinson-hyperlegible-next-bold': {'readable'},
    'lexend-regular': {'readable'},
    'jetbrains-mono-regular': {'monospace'},
    'jetbrains-mono-bold': {'monospace'},
    'noto-sans-mono-regular': {'monospace'},
    'press-start-2p-regular': {'pixel'},
    'monogram-regular': {'pixel'},
    'pixelify-sans-regular': {'pixel'},
    'silkscreen-regular': {'pixel'},
    'bungee-regular': {'display'},
    'russo-one-regular': {'display'},
    'orbitron-regular': {'display'},
}
CORE_FONT_POINT_SIZE = 14
# The pixel grid each core face states (None: no grid stated); Silkscreen's 8 is the owner's
# decision of 2026-12-05
CORE_FACE_GRIDS = {
    'press-start-2p-regular': 8,
    'monogram-regular': 16,
    'pixelify-sans-regular': None,
    'silkscreen-regular': 8,
}


@pytest.mark.parametrize('font_id', sorted(CORE_FACE_KINDS))
def test_core_face_is_cataloged_with_its_kinds(font_id: str):
    """Each core face is in the engine catalog with the kinds the design names."""
    entry = engine_catalog().entry(font_id=font_id)

    assert entry is not None
    assert set(entry.kinds) == CORE_FACE_KINDS[font_id]


@pytest.mark.parametrize('font_id', sorted(CORE_FACE_GRIDS))
def test_core_pixel_face_states_its_grid(font_id: str):
    """Each core pixel face states the grid it is drawn on, or none."""
    entry = engine_catalog().entry(font_id=font_id)

    assert entry is not None
    assert entry.grid == CORE_FACE_GRIDS[font_id]


@pytest.mark.parametrize('font_id', sorted(CORE_FACE_KINDS))
def test_core_face_loads_and_renders_in_both_renderers(font_id: str):
    """Each core face, read from the filled font cache, loads in both renderers and draws."""
    cached_path = filled_engine_face_path(font_id=font_id)

    pygame.font.init()
    pygame.freetype.init()
    font = pygame.font.Font(str(cached_path), CORE_FONT_POINT_SIZE)
    freetype_font = pygame.freetype.Font(str(cached_path), CORE_FONT_POINT_SIZE)
    white = (255, 255, 255)

    def render_with_font(text: str) -> pygame.Surface:
        return font.render(text, antialias=True, color=white)

    def render_with_freetype(text: str) -> pygame.Surface:
        return freetype_font.render(text, white)[0]

    for render in (render_with_font, render_with_freetype):
        letters = render('Hamburgefonts')
        digits = render('Quick 7 fox 42')

        # Drawn ink, not a blank line; and different text draws differently (not one notdef box).
        assert pygame.mask.from_surface(letters).count() > 0
        assert pygame.mask.from_surface(digits).count() > 0
        assert pygame.image.tobytes(letters, 'RGBA') != pygame.image.tobytes(digits, 'RGBA')


# Task 16 (decision 12, the owner's ruling of 2026-12-08): only Vera ships; each core face is the
# full, uncut upstream TTF, so it declares every script it covered when it was bundled
VERA_FACE_IDS = frozenset({'vera', 'verabd', 'verait', 'verabi'})
CORE_FACE_SCRIPTS = {
    'noto-sans-regular': {'Cyrl', 'Deva', 'Grek', 'Latn'},
    'noto-sans-bold': {'Cyrl', 'Deva', 'Grek', 'Latn'},
    'atkinson-hyperlegible-next-regular': {'Latn'},
    'atkinson-hyperlegible-next-bold': {'Latn'},
    'lexend-regular': {'Latn'},
    'jetbrains-mono-regular': {'Cyrl', 'Grek', 'Latn'},
    'jetbrains-mono-bold': {'Cyrl', 'Grek', 'Latn'},
    'noto-sans-mono-regular': {'Cyrl', 'Grek', 'Latn'},
    'press-start-2p-regular': {'Cyrl', 'Grek', 'Latn'},
    'monogram-regular': {'Grek', 'Latn'},
    'pixelify-sans-regular': {'Latn'},
    'silkscreen-regular': {'Latn'},
    'bungee-regular': {'Latn'},
    'russo-one-regular': {'Cyrl', 'Latn'},
    'orbitron-regular': {'Latn'},
}
# What pygame.freetype names each style (the font's subfamily): its slant words (Vera calls its
# italics Oblique) and its weight words, each the OpenType weight class it names (the OS/2
# usWeightClass table's names). Matched exactly: a SemiBold file under a 700 row is a problem.
ITALIC_STYLE_WORDS = frozenset({'Italic', 'Oblique'})
STYLE_WORD_WEIGHTS = MappingProxyType({
    'Thin': 100,
    'Hairline': 100,
    'ExtraLight': 200,
    'UltraLight': 200,
    'Light': 300,
    'Regular': 400,
    'Roman': 400,
    'Normal': 400,
    'Book': 400,
    'Medium': 500,
    'SemiBold': 600,
    'DemiBold': 600,
    'Bold': 700,
    'ExtraBold': 800,
    'UltraBold': 800,
    'Black': 900,
    'Heavy': 900,
})
REGULAR_WEIGHT = 400


def test_only_vera_has_a_bundled_source_and_every_other_face_downloads():
    """Decision 12: Vera is the one bundled face; every other file has a remote source only."""
    catalog = engine_catalog()
    bundled = {
        entry.id
        for entry in catalog.fonts
        if any(catalog.bundled_path(file=font_file) is not None for font_file in entry.files)
    }

    assert bundled == VERA_FACE_IDS
    for entry in catalog.fonts:
        if entry.id in VERA_FACE_IDS:
            continue
        for font_file in entry.files:
            kinds = [source.kind for source in font_file.sources]
            assert kinds, entry.id
            assert 'bundled' not in kinds, entry.id


@pytest.mark.parametrize('font_id', CORE_FACE_IDS)
def test_each_core_face_is_a_full_upstream_ttf_never_a_fontsource_subset(font_id: str):
    """The owner, 2026-12-08: a release or a commit-pinned URL; TTF only until Task 17."""
    entry = required(engine_catalog().entry(font_id=font_id), what=font_id)

    assert [font_file.format for font_file in entry.files] == ['ttf']
    for font_file in entry.files:
        assert {source.kind for source in font_file.sources} <= {'github', 'github-zip', 'url'}


# A commit, as a repository host's raw-file URL names it: the full 40-hex SHA-1, never a branch,
# a tag or a short SHA, so the URL never changes what it serves (decision 12)
COMMIT_PATTERN = re.compile(r'[0-9a-f]{40}')
GITHUB_RAW_HOST = 'raw.githubusercontent.com'
GITLAB_HOST = 'gitlab.com'
GITLAB_RAW_MARKER = ('-', 'raw')


def url_commit_problem(*, url: str) -> str | None:
    """Say why a ``url`` source's URL is not a repository file pinned to a commit, if it is not.

    GitHub's raw form is ``raw.githubusercontent.com/<owner>/<name>/<commit>/<path>``, GitLab's
    ``gitlab.com/<owner>/<name>/-/raw/<commit>/<path>``.

    Returns:
        str | None: The problem, or None when the URL names a full commit SHA.
    """
    parts = urlsplit(url)
    segments = parts.path.strip('/').split('/')
    if parts.hostname == GITHUB_RAW_HOST:
        reference = segments[2] if len(segments) > 3 else None
    elif parts.hostname == GITLAB_HOST:
        markers = [
            index
            for index in range(len(segments) - 2)
            if tuple(segments[index : index + 2]) == GITLAB_RAW_MARKER
        ]
        reference = segments[markers[0] + 2] if markers and len(segments) > markers[0] + 3 else None
    else:
        return f'{url}: not a GitHub or GitLab raw file URL'
    if reference is None or COMMIT_PATTERN.fullmatch(reference) is None:
        return f'{url}: names {reference!r}, not a full commit SHA'
    return None


@pytest.mark.parametrize('font_id', CORE_FACE_IDS)
def test_each_core_url_source_is_pinned_to_a_commit(font_id: str):
    """Decision 12: a ``url`` source is a repository file at a commit, never a branch or a tag."""
    entry = required(engine_catalog().entry(font_id=font_id), what=font_id)
    urls = [
        source.url
        for font_file in entry.files
        for source in font_file.sources
        if isinstance(source, UrlSource)
    ]

    assert [problem for url in urls if (problem := url_commit_problem(url=url))] == []


PINNED_COMMIT = '1179807583d55291a13604e30b6affd988d08bb4'


@pytest.mark.parametrize(
    'url',
    [
        f'https://raw.githubusercontent.com/google/fonts/{PINNED_COMMIT}/ofl/a/A.ttf',
        f'https://gitlab.com/owner/name/-/raw/{PINNED_COMMIT}/source/A.ttf',
    ],
)
def test_a_url_at_a_full_commit_has_no_commit_problem(url: str):
    """GitHub's and GitLab's raw forms at a full commit pass."""
    assert url_commit_problem(url=url) is None


@pytest.mark.parametrize(
    'url',
    [
        # A branch, a tag, a short SHA, an upper-case SHA: each may serve other bytes tomorrow
        'https://raw.githubusercontent.com/google/fonts/main/ofl/a/A.ttf',
        'https://raw.githubusercontent.com/JetBrains/JetBrainsMono/v2.304/fonts/ttf/A.ttf',
        'https://raw.githubusercontent.com/google/fonts/1179807/ofl/a/A.ttf',
        f'https://raw.githubusercontent.com/google/fonts/{PINNED_COMMIT.upper()}/ofl/a/A.ttf',
        'https://gitlab.com/owner/name/-/raw/main/source/A.ttf',
        # No reference at all, and a host that is not a repository's raw files
        f'https://raw.githubusercontent.com/google/fonts/{PINNED_COMMIT}',
        f'https://gitlab.com/owner/name/blob/{PINNED_COMMIT}/A.ttf',
        f'https://example.com/{PINNED_COMMIT}/A.ttf',
    ],
)
def test_a_url_at_a_branch_a_tag_or_an_unknown_host_is_a_commit_problem(url: str):
    """Planted defects: the invariant above fails on each."""
    assert url_commit_problem(url=url) is not None


@pytest.mark.parametrize('font_id', CORE_FACE_IDS)
def test_each_core_face_declares_the_scripts_it_covered_when_bundled(font_id: str):
    """No core face lost a script in the move to downloads (an uncut file covers them all)."""
    entry = required(engine_catalog().entry(font_id=font_id), what=font_id)

    assert set(entry.scripts) == CORE_FACE_SCRIPTS[font_id]


def test_the_core_script_table_names_every_core_face():
    """The table above is the core list, not a stale subset of it."""
    assert set(CORE_FACE_SCRIPTS) == set(CORE_FACE_IDS)


@pytest.mark.parametrize('font_id', CORE_FACE_IDS)
def test_each_filled_core_face_equals_its_pin_and_covers_its_scripts(font_id: str):
    """Decision 14: the filled file is the catalog's (hash and size) and draws its scripts."""
    entry = required(engine_catalog().entry(font_id=font_id), what=font_id)
    cached_path = filled_engine_face_path(font_id=font_id)
    content = cached_path.read_bytes()

    assert hashlib.sha256(content).hexdigest() == entry.files[0].sha256
    assert len(content) == entry.files[0].bytes
    assert covered_scripts(font_path=cached_path) == entry.scripts


def style_name_problem(*, entry: FontEntry, style: str) -> str | None:
    """Compare a style name (a font's subfamily) with its row's weight and italic flag, exactly.

    Each word is a slant word or a weight word (``STYLE_WORD_WEIGHTS``); no weight word means
    Regular (``Italic`` alone is the regular italic). A word of neither kind is a problem too:
    never a guess.

    Returns:
        str | None: What disagrees, or None when the weight and the slant both match.
    """
    words = style.split()
    unknown = [
        word for word in words if word not in ITALIC_STYLE_WORDS and word not in STYLE_WORD_WEIGHTS
    ]
    if unknown:
        return f'{entry.id}: the file is {style!r}, with words naming no weight or slant {unknown}'
    weights = {STYLE_WORD_WEIGHTS[word] for word in words if word in STYLE_WORD_WEIGHTS}
    weight = weights.pop() if len(weights) == 1 else REGULAR_WEIGHT if not weights else None
    italic = any(word in ITALIC_STYLE_WORDS for word in words)
    if weight != entry.weight or italic != entry.italic:
        return (
            f'{entry.id}: the file is {style!r}, the catalog says weight {entry.weight}, '
            f'italic {entry.italic}'
        )
    return None


def style_problem(*, entry: FontEntry, font_path: Path) -> str | None:
    """Compare a font file's own style (its subfamily, as pygame.freetype reads it) with its row.

    Returns:
        str | None: What disagrees, or None when the weight and the slant both match.
    """
    pygame.freetype.init()
    return style_name_problem(
        entry=entry, style=str(pygame.freetype.Font(str(font_path)).style_name)
    )


@pytest.mark.parametrize('font_id', CORE_FACE_IDS)
def test_each_filled_core_face_is_the_style_its_entry_says(font_id: str):
    """The file's own subfamily agrees with the row's weight and italic flag.

    The bundled Monogram was its Italic style under a regular row until Task 16 replaced it.
    """
    entry = required(engine_catalog().entry(font_id=font_id), what=font_id)

    assert style_problem(entry=entry, font_path=filled_engine_face_path(font_id=font_id)) is None


@pytest.mark.parametrize('font_id', sorted(VERA_FACE_IDS))
def test_each_vera_face_is_the_style_its_entry_says(font_id: str):
    """The same check over the bundled faces."""
    catalog = engine_catalog()
    entry = required(catalog.entry(font_id=font_id), what=font_id)
    path = required(catalog.bundled_path(file=entry.files[0]), what=font_id)

    assert style_problem(entry=entry, font_path=path) is None


def test_an_oblique_file_under_an_upright_row_is_a_style_problem():
    """Planted defect: Vera's oblique file read as the upright face is reported."""
    catalog = engine_catalog()
    upright = required(catalog.entry(font_id='vera'), what='vera')
    oblique = required(catalog.entry(font_id='verait'), what='verait')
    oblique_path = required(catalog.bundled_path(file=oblique.files[0]), what='verait')

    problem = style_problem(entry=upright, font_path=oblique_path)

    assert problem is not None
    assert 'Oblique' in problem


# A row's slant, as the parametrized style tests name it
ITALIC = 'italic'
UPRIGHT = 'upright'


@pytest.mark.parametrize(
    ('style', 'weight', 'slant'),
    [
        # A near weight is not the weight: SemiBold and ExtraBold are not Bold
        ('SemiBold', 700, UPRIGHT),
        ('ExtraBold', 700, UPRIGHT),
        ('Bold', 600, UPRIGHT),
        ('Medium', 400, UPRIGHT),
        # The slant must match both ways
        ('Bold Italic', 700, UPRIGHT),
        ('Regular', 400, ITALIC),
        # Two weights, or a word naming neither weight nor slant, is never guessed
        ('Bold Light', 700, UPRIGHT),
        ('Condensed Bold', 700, UPRIGHT),
    ],
)
def test_a_style_name_off_its_row_is_a_style_problem(style: str, weight: int, slant: str):
    """Planted defects: exact matching, never 'Bold' somewhere in the name."""
    entry = required(engine_catalog().entry(font_id='vera'), what='vera')
    row = entry.model_copy(update={'weight': weight, 'italic': slant == ITALIC})

    assert style_name_problem(entry=row, style=style) is not None


@pytest.mark.parametrize(
    ('style', 'weight', 'slant'),
    [
        ('Regular', 400, UPRIGHT),
        ('Roman', 400, UPRIGHT),
        ('Italic', 400, ITALIC),
        ('Bold Oblique', 700, ITALIC),
        ('SemiBold', 600, UPRIGHT),
        ('Black Italic', 900, ITALIC),
    ],
)
def test_a_style_name_on_its_row_is_no_problem(style: str, weight: int, slant: str):
    """Each weight word names its weight exactly, with or without a slant."""
    entry = required(engine_catalog().entry(font_id='vera'), what='vera')
    row = entry.model_copy(update={'weight': weight, 'italic': slant == ITALIC})

    assert style_name_problem(entry=row, style=style) is None


def test_entry_lookup_ignores_case():
    """Looking up VERA finds the entry whose id is vera."""
    entry = engine_catalog().entry(font_id='VERA')

    assert entry is not None
    assert entry.id == 'vera'
    assert entry.license.spdx == 'Bitstream-Vera'


def test_entry_lookup_of_an_unknown_id_is_none():
    """An id the catalog does not hold gives None."""
    assert engine_catalog().entry(font_id='no-such-font') is None


def test_italic_vera_faces_are_marked_italic_with_css_weights():
    """Vera's italic faces are italic; bold faces weigh 700."""
    catalog = engine_catalog()
    expected = {'vera': (400, False), 'verabd': (700, False), 'verait': (400, True)}
    expected['verabi'] = (700, True)

    for font_id, (weight, italic) in expected.items():
        entry = catalog.entry(font_id=font_id)
        assert entry is not None
        assert (entry.weight, entry.italic) == (weight, italic)


def test_bundled_path_of_vera_is_under_the_catalog_folder():
    """Vera's bundled file resolves to bitstream_vera/Vera.ttf beside the catalog."""
    catalog = engine_catalog()
    entry = catalog.entry(font_id='vera')
    assert entry is not None

    bundled_path = catalog.bundled_path(file=entry.files[0])

    assert bundled_path == ENGINE_CATALOG_PATH.parent / 'bitstream_vera' / 'Vera.ttf'
    assert bundled_path is not None
    assert bundled_path.is_file()


def test_bundled_path_of_a_file_without_a_bundled_source_is_none(tmp_path: Path):
    """A file only available from a download has no bundled path."""
    text = _catalog_text().replace(
        'kind = "bundled"\npath = "Sample.ttf"',
        'kind = "github"\nrepository = "owner/name"\ntag = "v1"\nasset = "Sample.ttf"',
    )
    catalog = load_catalog(path=_write(directory=tmp_path, text=text))

    assert catalog.bundled_path(file=catalog.fonts[0].files[0]) is None


def test_a_valid_catalog_loads(tmp_path: Path):
    """A well-formed catalog loads with its folder recorded."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))

    assert isinstance(catalog, FontCatalog)
    assert catalog.directory == tmp_path
    assert catalog.fonts[0].kinds == frozenset({'readable'})


def test_an_unknown_field_fails_to_load(tmp_path: Path):
    """An unrecognized field is an error, not ignored."""
    path = _write(directory=tmp_path, text=_catalog_text(extra_font_line='surprise = 1'))

    with pytest.raises(ValidationError):
        load_catalog(path=path)


def test_a_bad_sha256_fails_to_load(tmp_path: Path):
    """A sha256 that is not 64 lowercase hex characters is rejected."""
    path = _write(directory=tmp_path, text=_catalog_text(sha256='ABC'))

    with pytest.raises(ValidationError):
        load_catalog(path=path)


def test_a_grid_on_a_non_pixel_face_fails_to_load(tmp_path: Path):
    """Only pixel faces have a grid."""
    path = _write(directory=tmp_path, text=_catalog_text(extra_font_line='grid = 8'))

    with pytest.raises(ValidationError, match='grid'):
        load_catalog(path=path)


def test_a_grid_on_a_pixel_face_loads(tmp_path: Path):
    """A pixel face may state its grid."""
    path = _write(
        directory=tmp_path,
        text=_catalog_text(extra_font_line='grid = 8', kinds='["pixel"]'),
    )

    assert load_catalog(path=path).fonts[0].grid == 8


def test_a_bad_id_fails_to_load(tmp_path: Path):
    """Ids are lowercase letters, digits and hyphens."""
    path = _write(directory=tmp_path, text=_catalog_text(font_id='Bad_Id'))

    with pytest.raises(ValidationError):
        load_catalog(path=path)


def test_a_file_without_sources_fails_to_load(tmp_path: Path):
    """Every file needs at least one source."""
    text = _catalog_text().replace(
        '[[font.files.sources]]\nkind = "bundled"\npath = "Sample.ttf"', ''
    )

    with pytest.raises(ValidationError):
        load_catalog(path=_write(directory=tmp_path, text=text))


def test_a_duplicate_id_fails_to_load_naming_the_id(tmp_path: Path):
    """Two entries with one id are an error that names the id."""
    text = _catalog_text() + _catalog_text()
    path = _write(directory=tmp_path, text=text)

    with pytest.raises(ValueError, match='sample'):
        load_catalog(path=path)


ZIP_SOURCE_LINES = """kind = "github-zip"
repository = "owner/name"
tag = "v1.2"
asset = "Fonts.zip"
member = "fonts/Sample.ttf"
asset_sha256 = "{asset_sha256}"
asset_bytes = 5000"""


def _zip_catalog_text(*, remove_line: str = '', asset_sha256: str = VALID_SHA256) -> str:
    """Build a one-entry catalog whose only source is a github-zip source.

    Returns:
        str: The catalog text.
    """
    zip_lines = ZIP_SOURCE_LINES.format(asset_sha256=asset_sha256)
    if remove_line:
        zip_lines = '\n'.join(
            line for line in zip_lines.splitlines() if not line.startswith(remove_line)
        )
    return _catalog_text().replace('kind = "bundled"\npath = "Sample.ttf"', zip_lines)


def _only_file(*, catalog: FontCatalog) -> FontFile:
    return catalog.fonts[0].files[0]


def test_a_github_zip_source_loads(tmp_path: Path):
    """A zip source loads with every one of its fields."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_zip_catalog_text()))

    source = _only_file(catalog=catalog).sources[0]
    assert isinstance(source, GithubZipSource)
    assert (source.member, source.asset_bytes, source.asset_sha256) == (
        'fonts/Sample.ttf',
        5000,
        VALID_SHA256,
    )


def test_a_github_zip_source_without_a_member_fails_to_load(tmp_path: Path):
    """A zip source must say which member of the archive is the font."""
    path = _write(directory=tmp_path, text=_zip_catalog_text(remove_line='member'))

    with pytest.raises(ValidationError, match='member'):
        load_catalog(path=path)


def test_a_github_zip_source_with_a_short_asset_sha256_fails_to_load(tmp_path: Path):
    """The archive's checksum is 64 lowercase hex characters like a file's."""
    path = _write(directory=tmp_path, text=_zip_catalog_text(asset_sha256='abc123'))

    with pytest.raises(ValidationError, match='asset_sha256'):
        load_catalog(path=path)


def _source_catalog(*, tmp_path: Path, source_lines: str) -> FontFile:
    text = _catalog_text().replace('kind = "bundled"\npath = "Sample.ttf"', source_lines)
    return _only_file(catalog=load_catalog(path=_write(directory=tmp_path, text=text)))


def test_fontsource_download_url_is_the_versioned_jsdelivr_url(tmp_path: Path):
    """A Fontsource file is fetched from the versioned jsDelivr path with the file's format."""
    file = _source_catalog(
        tmp_path=tmp_path,
        source_lines=(
            'kind = "fontsource"\nfont_id = "noto-sans"\nversion = "5.0.1"\n'
            'subset = "latin"\nweight = 400\nstyle = "normal"'
        ),
    )

    assert download_url(source=file.sources[0], file_format=file.format) == (
        'https://cdn.jsdelivr.net/fontsource/fonts/noto-sans@5.0.1/latin-400-normal.ttf'
    )


def test_github_download_url_is_the_release_asset_url(tmp_path: Path):
    """A GitHub release file is the release's asset."""
    file = _source_catalog(
        tmp_path=tmp_path,
        source_lines='kind = "github"\nrepository = "owner/name"\ntag = "v1"\nasset = "A.ttf"',
    )

    assert download_url(source=file.sources[0], file_format=file.format) == (
        'https://github.com/owner/name/releases/download/v1/A.ttf'
    )


def test_github_zip_download_url_is_the_archive_asset_url(tmp_path: Path):
    """A zip source downloads the archive, not the member."""
    file = _only_file(
        catalog=load_catalog(path=_write(directory=tmp_path, text=_zip_catalog_text()))
    )

    assert download_url(source=file.sources[0], file_format=file.format) == (
        'https://github.com/owner/name/releases/download/v1.2/Fonts.zip'
    )


PINNED_URL = 'https://raw.githubusercontent.com/owner/name/0123456789abcdef/fonts/A.ttf'


def test_url_download_url_is_the_source_url_itself(tmp_path: Path):
    """A ``url`` source is fetched from exactly the URL it records (a commit-pinned file)."""
    file = _source_catalog(tmp_path=tmp_path, source_lines=f'kind = "url"\nurl = "{PINNED_URL}"')

    assert download_url(source=file.sources[0], file_format=file.format) == PINNED_URL


@pytest.mark.parametrize(
    'url',
    [
        'http://example.com/A.ttf',
        'ftp://example.com/A.ttf',
        'fonts/A.ttf',
        'https://',
        'https://example.com',
        'https://example.com/',
        'https:///fonts/A.ttf',
        'https://exa mple.com/fonts/A.ttf',
        'https://example.com/fonts/A B.ttf',
    ],
)
def test_a_url_source_that_is_not_an_https_url_is_refused(tmp_path: Path, url: str):
    """Planted defects: a ``url`` source must name an https URL with a host and a path."""
    with pytest.raises(ValidationError, match='not an https URL with a host and a path'):
        _source_catalog(tmp_path=tmp_path, source_lines=f'kind = "url"\nurl = "{url}"')


@pytest.mark.parametrize(
    ('url', 'part'),
    [
        ('https://user@example.com/fonts/A.ttf', 'user info'),
        ('https://user:secret@example.com/fonts/A.ttf', 'user info'),
        ('https://example.com/fonts/A.ttf?raw=true', 'a query'),
        ('https://example.com/fonts/A.ttf?', 'a query'),
        ('https://example.com/fonts/A.ttf#top', 'a fragment'),
        ('https://example.com/fonts/A.ttf#', 'a fragment'),
    ],
)
def test_a_url_source_with_user_info_a_query_or_a_fragment_is_refused(
    tmp_path: Path, url: str, part: str
):
    """A pinned file's URL is a host and a path only: no secret to log, nothing to vary."""
    with pytest.raises(ValidationError, match=f'has {part}'):
        _source_catalog(tmp_path=tmp_path, source_lines=f'kind = "url"\nurl = "{url}"')


def test_a_url_source_with_a_percent_encoded_path_is_accepted(tmp_path: Path):
    """Orbitron's file name is percent-encoded (``Orbitron%5Bwght%5D.ttf``): kept as written."""
    url = 'https://raw.githubusercontent.com/owner/name/0123456789abcdef/A%5Bwght%5D.ttf'
    file = _source_catalog(tmp_path=tmp_path, source_lines=f'kind = "url"\nurl = "{url}"')

    assert download_url(source=file.sources[0], file_format=file.format) == url


def test_download_url_refuses_a_bundled_source(tmp_path: Path):
    """A bundled file has nothing to download."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))
    file = _only_file(catalog=catalog)

    with pytest.raises(ValueError, match='bundled'):
        download_url(source=file.sources[0], file_format=file.format)


def test_every_download_url_is_https(tmp_path: Path):
    """Invariant: no remote source kind yields a URL that is not https."""
    remote_lines = (
        (
            'kind = "fontsource"\nfont_id = "x"\nversion = "1"\nsubset = "latin"\n'
            'weight = 700\nstyle = "italic"'
        ),
        'kind = "github"\nrepository = "o/n"\ntag = "t"\nasset = "a.ttf"',
        ZIP_SOURCE_LINES.format(asset_sha256=VALID_SHA256),
        f'kind = "url"\nurl = "{PINNED_URL}"',
    )
    for source_lines in remote_lines:
        file = _source_catalog(tmp_path=tmp_path, source_lines=source_lines)
        assert download_url(source=file.sources[0], file_format=file.format).startswith('https://')


def test_download_bytes_counts_the_archive_for_a_zip_source(tmp_path: Path):
    """A zip source downloads the whole archive, so its size is the archive's."""
    file = _only_file(
        catalog=load_catalog(path=_write(directory=tmp_path, text=_zip_catalog_text()))
    )

    assert download_bytes(source=file.sources[0], file=file) == 5000


def test_download_bytes_counts_the_file_for_a_direct_source(tmp_path: Path):
    """Any other source downloads the font file itself."""
    file = _source_catalog(
        tmp_path=tmp_path,
        source_lines='kind = "github"\nrepository = "o/n"\ntag = "t"\nasset = "a.ttf"',
    )

    assert download_bytes(source=file.sources[0], file=file) == file.bytes == 10


def test_a_fetch_only_entry_with_only_remote_sources_loads(tmp_path: Path):
    """A face we may not redistribute loads when every source is remote."""
    text = _zip_catalog_text().replace(
        'scripts = ["Latn"]', 'scripts = ["Latn"]\nfetch_only = true'
    )

    catalog = load_catalog(path=_write(directory=tmp_path, text=text))

    assert catalog.fonts[0].fetch_only is True


def test_an_entry_is_not_fetch_only_by_default(tmp_path: Path):
    """Fetch-only is opt-in."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))

    assert catalog.fonts[0].fetch_only is False


def test_a_fetch_only_entry_with_a_bundled_source_is_refused(tmp_path: Path):
    """A face our license forbids redistributing must not be bundled."""
    text = _catalog_text(extra_font_line='fetch_only = true')

    with pytest.raises(ValidationError, match='fetch_only'):
        load_catalog(path=_write(directory=tmp_path, text=text))


def _checked_file_count(*, catalog: FontCatalog) -> int:
    """Count the bundled files whose hash and size the checks above compare.

    Returns:
        int: How many files across the catalog have a bundled path to check.
    """
    return sum(
        1
        for entry in catalog.fonts
        for font_file in entry.files
        if catalog.bundled_path(file=font_file) is not None
    )


def _vacuous_check_problems(*, catalog: FontCatalog) -> list[str]:
    """Find reasons the parametrized checks would pass or skip without checking anything.

    Returns:
        list[str]: One message per reason; empty when the checks have real work to do.
    """
    problems: list[str] = []
    if not catalog.fonts:
        problems.append('the catalog has no entries, so every parametrized check is skipped')
    if _checked_file_count(catalog=catalog) < 1:
        problems.append('no entry has a bundled file, so no hash or size is compared')
    problems.extend(
        f'{entry.id}: declares no script, so the coverage check passes on an empty set'
        for entry in catalog.fonts
        if not entry.scripts
    )
    return problems


def _bundled_files_scripts(*, catalog: FontCatalog, entry: FontEntry) -> frozenset[str]:
    """Find the scripts the entry's bundled files cover, together.

    Returns:
        frozenset[str]: The scripts any bundled file of the entry covers.
    """
    covered: set[str] = set()
    for font_file in entry.files:
        path = catalog.bundled_path(file=font_file)
        if path is not None:
            covered |= covered_scripts(font_path=path)
    return frozenset(covered)


def _missing_scripts(*, catalog: FontCatalog, entry: FontEntry) -> frozenset[str]:
    """Find declared scripts that no bundled file of the entry covers.

    Returns:
        frozenset[str]: The declared scripts the bundled files lack.
    """
    return entry.scripts - _bundled_files_scripts(catalog=catalog, entry=entry)


def _bundled_entries(*, catalog: FontCatalog) -> list[FontEntry]:
    """List the entries with at least one bundled file (the ones whose coverage can be measured).

    Returns:
        list[FontEntry]: The entries, in catalog order.
    """
    return [
        entry
        for entry in catalog.fonts
        if any(catalog.bundled_path(file=font_file) is not None for font_file in entry.files)
    ]


def _copy_vera_catalog(*, destination: Path, spdx: str = 'Bitstream-Vera', scripts: str = '"Latn"'):
    """Copy the Vera entry, its font and its license text into a new catalog folder.

    Returns:
        FontCatalog: The copied catalog, with the requested license id and scripts.
    """
    shutil.copytree(ENGINE_CATALOG_PATH.parent / 'bitstream_vera', destination / 'bitstream_vera')
    text = ENGINE_CATALOG_PATH.read_text(encoding='utf-8')
    first_entry = text.split('[[font]]')[1]
    first_entry = first_entry.replace('scripts = ["Latn"]', f'scripts = [{scripts}]')
    first_entry = first_entry.replace('spdx = "Bitstream-Vera"', f'spdx = "{spdx}"')
    catalog_path = destination / 'catalog.toml'
    catalog_path.write_text('[[font]]' + first_entry, encoding='utf-8')
    return load_catalog(path=catalog_path)


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_bundled_files_match_their_catalog_rows(entry: FontEntry):
    """Every bundled file's SHA-256 and size match its catalog row."""
    assert file_problems(catalog=engine_catalog(), entry=entry) == []


@pytest.mark.parametrize(
    'entry', _bundled_entries(catalog=engine_catalog()), ids=lambda entry: entry.id
)
def test_faces_cover_the_scripts_they_declare(entry: FontEntry):
    """Each bundled face has every character of every script its entry declares.

    A remote-only face is measured when the catalog tool adds it.
    """
    assert _missing_scripts(catalog=engine_catalog(), entry=entry) == frozenset()


@pytest.mark.parametrize(
    'entry', _bundled_entries(catalog=engine_catalog()), ids=lambda entry: entry.id
)
def test_declared_scripts_are_exactly_the_scripts_the_bundled_files_cover(entry: FontEntry):
    """A face declares every script it can draw, not only a subset of them.

    The text box leaves room for the marks of every script a face can draw (Noto Sans holds the
    whole Devanagari block, so its lines are spaced for Devanagari marks), so a catalog that
    under-declares a face's scripts misstates what the face does on screen.
    """
    assert entry.scripts == _bundled_files_scripts(catalog=engine_catalog(), entry=entry)


def test_the_engine_catalog_has_bundled_entries_to_compare():
    """The equality check above has real work to do."""
    assert _bundled_entries(catalog=engine_catalog())


def test_under_declaring_a_covered_script_fails_the_equality_check(tmp_path: Path):
    """Planted defect: Vera declaring none of its scripts fails it; the subset check passes."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0].model_copy(update={'scripts': frozenset()})

    assert _missing_scripts(catalog=catalog, entry=entry) == frozenset()
    assert entry.scripts != _bundled_files_scripts(catalog=catalog, entry=entry)


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_engine_licenses_have_no_problems(entry: FontEntry):
    """Each engine entry's license is accepted (or reviewed) and its text exists."""
    assert license_problems(entry=entry, catalog=engine_catalog()) == []


def test_one_changed_byte_fails_the_hash_check(tmp_path: Path):
    """Planted defect: flipping one byte of a copied font is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    font_path = tmp_path / 'bitstream_vera' / 'Vera.ttf'
    content = bytearray(font_path.read_bytes())
    content[-1] ^= 0xFF
    font_path.write_bytes(bytes(content))

    problems = file_problems(catalog=catalog, entry=catalog.fonts[0])

    assert any('SHA-256' in problem for problem in problems)


def test_a_truncated_file_fails_the_size_check(tmp_path: Path):
    """Planted defect: a shorter copied font is reported as a size mismatch."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    font_path = tmp_path / 'bitstream_vera' / 'Vera.ttf'
    font_path.write_bytes(font_path.read_bytes()[:-1])

    problems = file_problems(catalog=catalog, entry=catalog.fonts[0])

    assert any('size' in problem for problem in problems)


def test_a_missing_file_is_reported(tmp_path: Path):
    """Planted defect: a catalog row whose bundled file is gone is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    (tmp_path / 'bitstream_vera' / 'Vera.ttf').unlink()

    problems = file_problems(catalog=catalog, entry=catalog.fonts[0])

    assert any('missing' in problem for problem in problems)


def test_declaring_an_uncovered_script_fails_the_coverage_check(tmp_path: Path):
    """Planted defect: Vera declared as covering Greek is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path, scripts='"Latn", "Grek"')

    assert _missing_scripts(catalog=catalog, entry=catalog.fonts[0]) == {'Grek'}


def test_a_restricted_license_without_review_fails(tmp_path: Path):
    """Planted defect: a non-commercial license with no review note is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path, spdx='CC-BY-NC-4.0')

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('CC-BY-NC-4.0' in problem for problem in problems)


def test_a_restricted_license_with_review_passes(tmp_path: Path):
    """A license outside the accepted set is fine once the owner's review note is recorded."""
    catalog = _copy_vera_catalog(destination=tmp_path, spdx='CC-BY-NC-4.0')
    entry = catalog.fonts[0]
    reviewed = entry.model_copy(
        update={'license': entry.license.model_copy(update={'review': 'owner accepted'})}
    )

    assert license_problems(entry=reviewed, catalog=catalog) == []


def test_a_missing_license_text_file_fails(tmp_path: Path):
    """Planted defect: a license text path that does not exist is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    (tmp_path / 'bitstream_vera' / 'COPYRIGHT.TXT').unlink()

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('COPYRIGHT.TXT' in problem for problem in problems)


def test_a_license_text_url_is_not_checked_for_existence(tmp_path: Path):
    """A license stated on a page (https URL) needs no file."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0]
    linked = entry.model_copy(
        update={'license': entry.license.model_copy(update={'text': 'https://example.com/license'})}
    )

    assert license_problems(entry=linked, catalog=catalog) == []


def test_an_empty_reserved_font_name_fails(tmp_path: Path):
    """Planted defect: a blank Reserved Font Name is reported."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0]
    blank = entry.model_copy(
        update={'license': entry.license.model_copy(update={'reserved_font_name': '  '})}
    )

    problems = license_problems(entry=blank, catalog=catalog)

    assert any('reserved' in problem for problem in problems)


def test_a_named_reserved_font_name_passes(tmp_path: Path):
    """A non-empty Reserved Font Name is fine."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    entry = catalog.fonts[0]
    named = entry.model_copy(
        update={'license': entry.license.model_copy(update={'reserved_font_name': 'Vera'})}
    )

    assert license_problems(entry=named, catalog=catalog) == []


def test_engine_catalog_checks_are_not_vacuous():
    """The engine catalog has entries, bundled files to hash, and declared scripts to cover."""
    assert _vacuous_check_problems(catalog=engine_catalog()) == []


def test_an_empty_catalog_is_reported_as_vacuous(tmp_path: Path):
    """Planted defect: a catalog with no fonts fails the guard on purpose."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=''))

    problems = _vacuous_check_problems(catalog=catalog)

    assert len(problems) == 2


def test_an_entry_without_scripts_is_reported_as_vacuous(tmp_path: Path):
    """Planted defect: an entry declaring no script fails the guard on purpose."""
    catalog = _copy_vera_catalog(destination=tmp_path)
    scriptless = catalog.fonts[0].model_copy(update={'scripts': frozenset()})
    catalog = catalog.model_copy(update={'fonts': (scriptless,)})

    problems = _vacuous_check_problems(catalog=catalog)

    assert len(problems) == 1
    assert 'declares no script' in problems[0]


# License artifacts (decision 9): what a license requires beyond its text.

SAMPLE_LICENSE_TEXT = 'Copyright 2020 The Sample Authors\nThe license body.\n'
ARTIFACT_KINDS = ('license-text', 'copyright', 'attribution', 'notice', 'authors', 'fontlog')


def _artifact_lines(*, kind: str, origin: str, data: bytes, shown: bool = False) -> str:
    """Build one ``[[font.required_artifacts]]`` table pinning the given bytes.

    Returns:
        str: The TOML text.
    """
    return (
        '[[font.required_artifacts]]\n'
        f'kind = "{kind}"\norigin = "{origin}"\n'
        f'sha256 = "{hashlib.sha256(data).hexdigest()}"\nbytes = {len(data)}\n'
        f'shown_to_players = {"true" if shown else "false"}\n\n'
    )


def _artifact_catalog(
    *,
    directory: Path,
    spdx: str = 'OFL-1.1',
    kinds: tuple[str, ...] = ('license-text', 'copyright'),
    content: str = SAMPLE_LICENSE_TEXT,
    shown: bool = False,
) -> FontCatalog:
    """Write LICENSE.txt and a one-entry catalog recording one committed artifact per kind.

    Returns:
        FontCatalog: The catalog, whose artifacts all name LICENSE.txt.
    """
    data = write_pinned_artifact(path=directory / 'LICENSE.txt', text=content)
    artifacts = ''.join(
        _artifact_lines(kind=kind, origin='LICENSE.txt', data=data, shown=shown) for kind in kinds
    )
    text = _catalog_text().replace('spdx = "OFL-1.1"', f'spdx = "{spdx}"')
    text = text.replace('[[font.files]]', artifacts + '[[font.files]]', 1)
    return load_catalog(path=_write(directory=directory, text=text))


def _artifact_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        'kind': 'license-text',
        'origin': 'OFL.txt',
        'sha256': VALID_SHA256,
        'bytes': 10,
    }
    data.update(overrides)
    return data


def test_a_license_artifact_loads_with_shown_to_players_off_by_default():
    """The credit is not shown to players unless the entry says so."""
    artifact = LicenseArtifact.model_validate(_artifact_data())

    assert artifact.shown_to_players is False


@pytest.mark.parametrize(
    'overrides',
    [
        {'kind': 'readme'},
        {'sha256': 'ABC'},
        {'bytes': 0},
        {'origin': '/etc/passwd'},
        {'origin': '../outside/OFL.txt'},
        {'origin': 'http://example.test/OFL.txt'},
        {'surprise': 1},
    ],
)
def test_a_malformed_license_artifact_fails_to_load(overrides: dict[str, object]):
    """Planted defect: an unknown kind, bad hash, empty size, unsafe origin or extra field."""
    with pytest.raises(ValidationError):
        LicenseArtifact.model_validate(_artifact_data(**overrides))


def test_a_license_artifact_is_frozen():
    """An artifact row cannot be changed after loading."""
    artifact = LicenseArtifact.model_validate(_artifact_data())

    assert hash(artifact) == hash(LicenseArtifact.model_validate(_artifact_data()))


def test_an_entry_without_required_artifacts_loads_with_none(tmp_path: Path):
    """The field is optional in the schema; the license check is what demands the text."""
    catalog = load_catalog(path=_write(directory=tmp_path, text=_catalog_text()))

    assert catalog.fonts[0].required_artifacts == ()


def test_the_license_requirements_table_is_the_owners_minimum_and_read_only():
    """OFL needs text and copyright, CC-BY text and attribution, CC0 the text; no writes."""
    assert LICENSE_REQUIREMENTS['OFL-1.1'] == ('license-text', 'copyright')
    assert LICENSE_REQUIREMENTS['CC-BY-4.0'] == ('license-text', 'attribution')
    assert LICENSE_REQUIREMENTS['CC0-1.0'] == ('license-text',)
    assert LICENSE_REQUIREMENTS['Apache-2.0'] == ('license-text',)
    assert isinstance(LICENSE_REQUIREMENTS, MappingProxyType)


def test_every_requirement_names_a_known_artifact_kind():
    """Invariant: the table only ever asks for the six kinds."""
    for spdx, kinds in LICENSE_REQUIREMENTS.items():
        assert 'license-text' in kinds, spdx
        assert set(kinds) <= set(ARTIFACT_KINDS), spdx


def test_an_entry_with_all_its_artifacts_has_no_license_problems(tmp_path: Path):
    """The helper's well-formed OFL entry passes (the control for the planted defects)."""
    catalog = _artifact_catalog(directory=tmp_path)

    assert license_problems(entry=catalog.fonts[0], catalog=catalog) == []


def test_an_ofl_entry_without_a_copyright_artifact_fails(tmp_path: Path):
    """Planted defect: OFL requires the copyright notice."""
    catalog = _artifact_catalog(directory=tmp_path, kinds=('license-text',))

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('copyright' in problem for problem in problems)


def test_an_entry_without_its_license_text_artifact_fails(tmp_path: Path):
    """Planted defect: every entry records its license text as an artifact."""
    catalog = _artifact_catalog(directory=tmp_path, kinds=('copyright',))

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('license-text' in problem for problem in problems)


def test_a_cc_by_entry_without_attribution_fails(tmp_path: Path):
    """Planted defect: CC-BY-4.0 requires an attribution line."""
    catalog = _artifact_catalog(directory=tmp_path, spdx='CC-BY-4.0', kinds=('license-text',))
    reviewed = catalog.fonts[0].model_copy(
        update={'license': catalog.fonts[0].license.model_copy(update={'review': 'accepted'})}
    )

    problems = license_problems(entry=reviewed, catalog=catalog)

    assert any('attribution' in problem for problem in problems)


def test_a_cc_by_entry_with_attribution_passes(tmp_path: Path):
    """The attribution artifact satisfies CC-BY-4.0."""
    catalog = _artifact_catalog(
        directory=tmp_path, spdx='CC-BY-4.0', kinds=('license-text', 'attribution'), shown=True
    )
    reviewed = catalog.fonts[0].model_copy(
        update={'license': catalog.fonts[0].license.model_copy(update={'review': 'accepted'})}
    )

    assert license_problems(entry=reviewed, catalog=catalog) == []


def test_a_cc0_entry_needs_only_its_license_text(tmp_path: Path):
    """CC0-1.0 requires nothing beyond the text."""
    catalog = _artifact_catalog(directory=tmp_path, spdx='CC0-1.0', kinds=('license-text',))

    assert license_problems(entry=catalog.fonts[0], catalog=catalog) == []


def test_one_changed_byte_in_a_committed_artifact_fails_offline(tmp_path: Path):
    """Planted defect: a committed artifact edited after pinning fails; no network is used."""
    catalog = _artifact_catalog(directory=tmp_path)
    write_pinned_artifact(
        path=tmp_path / 'LICENSE.txt', text=SAMPLE_LICENSE_TEXT.replace('2020', '2021')
    )

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('hash' in problem for problem in problems)


def test_a_missing_committed_artifact_fails(tmp_path: Path):
    """Planted defect: a committed artifact that is not in the package is reported."""
    catalog = _artifact_catalog(directory=tmp_path)
    (tmp_path / 'LICENSE.txt').unlink()

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('absent' in problem for problem in problems)


def test_a_shown_credit_that_is_only_whitespace_fails(tmp_path: Path):
    """Planted defect: an artifact shown to players whose text is blank is an empty credit."""
    catalog = _artifact_catalog(
        directory=tmp_path, kinds=('license-text',), content='  \n', shown=True
    )

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('credit is empty' in problem for problem in problems)


def test_a_copyright_artifact_without_a_copyright_line_fails(tmp_path: Path):
    """Planted defect: a copyright artifact that holds no notice is a finding, not accepted."""
    catalog = _artifact_catalog(directory=tmp_path, content='Only the license body.\n')

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('copyright line' in problem for problem in problems)


def test_a_fetched_artifact_is_not_checked_by_the_offline_license_check(tmp_path: Path):
    """A URL-origin artifact needs the cache: the offline check leaves it to missing_artifacts."""
    catalog = _artifact_catalog(directory=tmp_path, kinds=('license-text',))
    entry = catalog.fonts[0]
    fetched = LicenseArtifact.model_validate(
        _artifact_data(kind='copyright', origin='https://example.test/COPYRIGHT.txt')
    )
    entry = entry.model_copy(update={'required_artifacts': (*entry.required_artifacts, fetched)})

    assert license_problems(entry=entry, catalog=catalog) == []


def _fetched_entry(*, root: Path, content: str | None) -> FontEntry:
    """Build an entry whose license text is committed nowhere but fetched into ``root``.

    Returns:
        FontEntry: The entry; when ``content`` is given the artifact file exists in the cache.
    """
    data = SAMPLE_LICENSE_TEXT.encode('utf-8')
    artifact = LicenseArtifact.model_validate(
        _artifact_data(
            origin='https://example.test/OFL.txt',
            sha256=hashlib.sha256(data).hexdigest(),
            bytes=len(data),
        )
    )
    entry = load_catalog(path=_write(directory=root, text=_catalog_text())).fonts[0]
    entry = entry.model_copy(update={'required_artifacts': (artifact,)})
    if content is not None:
        path = fetched_artifact_path(root=root, entry=entry, artifact=artifact)
        path.parent.mkdir(parents=True)
        write_pinned_artifact(path=path, text=content)
    return entry


def test_a_fetched_artifact_is_filed_under_the_font_cache_root(tmp_path: Path):
    """A fetched artifact lives at <root>/fonts/<id>/artifacts/, named by its hash and file."""
    entry = _fetched_entry(root=tmp_path, content=None)
    path = fetched_artifact_path(root=tmp_path, entry=entry, artifact=entry.required_artifacts[0])

    assert path.parent == tmp_path / 'fonts' / 'sample' / 'artifacts'
    assert path.name == f'{entry.required_artifacts[0].sha256[:16]}-OFL.txt'


def test_missing_artifacts_reports_an_absent_fetched_artifact(tmp_path: Path):
    """Planted defect: a fetched artifact never fetched is reported absent."""
    entry = _fetched_entry(root=tmp_path, content=None)

    reasons = missing_artifacts(entry=entry, root=tmp_path)

    assert len(reasons) == 1
    assert 'absent' in reasons[0]


def test_missing_artifacts_accepts_a_verified_fetched_artifact(tmp_path: Path):
    """A fetched artifact whose bytes match its pinned hash is not reported."""
    entry = _fetched_entry(root=tmp_path, content=SAMPLE_LICENSE_TEXT)

    assert missing_artifacts(entry=entry, root=tmp_path) == ()


def test_missing_artifacts_reports_a_fetched_artifact_with_another_hash(tmp_path: Path):
    """Planted defect: a fetched artifact with a changed byte fails its pin."""
    entry = _fetched_entry(root=tmp_path, content=SAMPLE_LICENSE_TEXT.replace('2020', '2021'))

    reasons = missing_artifacts(entry=entry, root=tmp_path)

    assert len(reasons) == 1
    assert 'hash' in reasons[0]


def test_missing_artifacts_without_a_cache_root_reports_every_fetched_artifact(tmp_path: Path):
    """No disk cache (an empty root) means a fetched artifact cannot be present."""
    entry = _fetched_entry(root=tmp_path, content=SAMPLE_LICENSE_TEXT)

    reasons = missing_artifacts(entry=entry, root=None)

    assert len(reasons) == 1
    assert 'absent' in reasons[0]


def test_the_artifact_fixtures_pass_their_pins_where_text_mode_writes_crlf(
    tmp_path: Path, mocker: MockerFixture
):
    """The fixtures write the bytes they pin, so Windows' CRLF text mode cannot break a pin."""
    write_text_as_windows_does(mocker=mocker)
    committed_folder = tmp_path / 'committed'
    committed_folder.mkdir()
    catalog = _artifact_catalog(directory=committed_folder)
    fetched_root = tmp_path / 'fetched'
    fetched_root.mkdir()
    entry = _fetched_entry(root=fetched_root, content=SAMPLE_LICENSE_TEXT)

    assert license_problems(entry=catalog.fonts[0], catalog=catalog) == []
    assert missing_artifacts(entry=entry, root=fetched_root) == ()


def test_missing_artifacts_reads_committed_artifacts_from_the_catalog_folder(tmp_path: Path):
    """A committed artifact is read from the catalog's folder, whatever the cache root is."""
    catalog = _artifact_catalog(directory=tmp_path)
    entry = catalog.fonts[0]

    assert missing_artifacts(entry=entry, root=None, directory=catalog.directory) == ()
    (tmp_path / 'LICENSE.txt').write_text('changed', encoding='utf-8')
    reasons = missing_artifacts(entry=entry, root=None, directory=catalog.directory)
    assert len(reasons) == 2
    assert all('hash' in reason for reason in reasons)


def test_missing_artifacts_defaults_to_the_engine_catalog_folder():
    """Engine faces need no directory: every engine entry's artifacts are all present."""
    for entry in engine_catalog().fonts:
        assert missing_artifacts(entry=entry, root=None) == (), entry.id


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_every_engine_entry_records_the_artifacts_its_license_requires(entry: FontEntry):
    """Invariant (R7): each engine face records each kind its SPDX id requires, exists, matches."""
    recorded = {artifact.kind for artifact in entry.required_artifacts}
    required = set(LICENSE_REQUIREMENTS.get(entry.license.spdx, ('license-text',)))

    assert required <= recorded
    for artifact in entry.required_artifacts:
        content = (ENGINE_CATALOG_PATH.parent / artifact.origin).read_bytes()
        assert content
        assert hashlib.sha256(content).hexdigest() == artifact.sha256
        assert len(content) == artifact.bytes


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_every_engine_copyright_artifact_holds_a_copyright_line(entry: FontEntry):
    """The named file really carries a copyright notice line (R6), not just a name for one."""
    for artifact in entry.required_artifacts:
        if artifact.kind == 'copyright':
            text = (ENGINE_CATALOG_PATH.parent / artifact.origin).read_text(encoding='utf-8')
            assert COPYRIGHT_LINE.search(text), entry.id


def test_every_engine_license_text_artifact_is_the_entrys_license_text_file():
    """The recorded license-text artifact and the license's own text path name one file."""
    for entry in engine_catalog().fonts:
        texts = [a.origin for a in entry.required_artifacts if a.kind == 'license-text']
        assert texts == [entry.license.text], entry.id


def test_a_committed_artifact_with_the_pinned_hash_but_another_size_fails(tmp_path: Path):
    """Planted defect: a catalog row whose pinned size is wrong is reported, hash aside."""
    catalog = _artifact_catalog(directory=tmp_path, kinds=('license-text',))
    entry = catalog.fonts[0]
    wrong_size = entry.required_artifacts[0].model_copy(
        update={'bytes': entry.required_artifacts[0].bytes + 1}
    )
    entry = entry.model_copy(update={'required_artifacts': (wrong_size,)})

    problems = license_problems(entry=entry, catalog=catalog)

    assert any('size' in problem for problem in problems)


def test_an_artifact_whose_file_cannot_be_read_is_a_problem_not_an_error(tmp_path: Path):
    """Planted defect: a path that is a folder (unreadable as a file) is reported, not raised."""
    catalog = _artifact_catalog(directory=tmp_path, kinds=('license-text',))
    (tmp_path / 'LICENSE.txt').unlink()
    (tmp_path / 'LICENSE.txt').mkdir()

    assert any('absent' in p for p in license_problems(entry=catalog.fonts[0], catalog=catalog))


def test_an_artifact_that_vanishes_while_being_read_is_a_problem_not_an_error(
    tmp_path: Path, mocker: MockerFixture
):
    """Planted defect: a file that exists but fails to open (locked) is reported, not raised."""
    catalog = _artifact_catalog(directory=tmp_path, kinds=('license-text',))
    mocker.patch.object(Path, 'read_bytes', side_effect=PermissionError('locked'))

    problems = license_problems(entry=catalog.fonts[0], catalog=catalog)

    assert any('unreadable' in problem for problem in problems)


def test_a_stored_fetched_artifact_makes_the_face_complete(tmp_path: Path):
    """store_artifact writes where missing_artifacts looks: the face is then verified."""
    entry = _fetched_entry(root=tmp_path, content=None)
    assert missing_artifacts(entry=entry, root=tmp_path) != ()

    stored = store_artifact(
        root=tmp_path,
        entry=entry,
        artifact=entry.required_artifacts[0],
        content=SAMPLE_LICENSE_TEXT.encode('utf-8'),
    )

    assert stored == fetched_artifact_path(
        root=tmp_path, entry=entry, artifact=entry.required_artifacts[0]
    )
    assert missing_artifacts(entry=entry, root=tmp_path) == ()


def test_store_artifact_refuses_bytes_of_another_hash(tmp_path: Path):
    """An altered artifact is refused before anything is written."""
    entry = _fetched_entry(root=tmp_path, content=None)
    with pytest.raises(FetchedContentMismatchError):
        store_artifact(
            root=tmp_path, entry=entry, artifact=entry.required_artifacts[0], content=b'altered'
        )
    assert missing_artifacts(entry=entry, root=tmp_path) != ()


def test_store_artifact_with_the_cache_disabled_refuses_clearly(tmp_path: Path):
    """No cache root, nowhere to store."""
    entry = _fetched_entry(root=tmp_path, content=None)
    with pytest.raises(FontCacheDisabledError):
        store_artifact(
            root=None,
            entry=entry,
            artifact=entry.required_artifacts[0],
            content=SAMPLE_LICENSE_TEXT.encode('utf-8'),
        )


# The owner's core (2026-12-06, decision 12): the twelve core families, each face of them
CORE_FAMILIES = (
    'Noto Sans',
    'Atkinson Hyperlegible Next',
    'Lexend',
    'JetBrains Mono',
    'Noto Sans Mono',
    'Press Start 2P',
    'Monogram',
    'Pixelify Sans',
    'Silkscreen',
    'Bungee',
    'Russo One',
    'Orbitron',
)


def test_the_core_faces_are_every_face_of_the_twelve_core_families():
    """15 faces, each an engine entry, and together every engine face of the twelve families."""
    catalog = engine_catalog()
    entries = [catalog.entry(font_id=font_id) for font_id in CORE_FACE_IDS]

    assert len(CORE_FACE_IDS) == len(set(CORE_FACE_IDS)) == 15
    assert all(entry is not None for entry in entries), CORE_FACE_IDS
    assert len(CORE_FAMILIES) == CORE_FAMILY_COUNT
    assert {entry.family for entry in entries if entry is not None} == set(CORE_FAMILIES)
    assert {entry.id for entry in catalog.fonts if entry.family in CORE_FAMILIES} == set(
        CORE_FACE_IDS
    )


def test_every_face_the_fallback_chain_draws_with_is_a_core_face():
    """The role table's faces are among the core faces a fill makes ready and a clear keeps."""
    named = {
        face_id
        for face_ids in CORE_FACE_FOR_ROLE.values()
        for face_id in face_ids
        if face_id is not None
    }

    assert named <= set(CORE_FACE_IDS)


# Task 14: designer and description (decision 16), remote-only faces, the Noto script faces


@pytest.mark.parametrize(
    ('designer', 'description', 'expected'),
    [
        pytest.param(None, 'A face.', 'designer', id='no_designer'),
        pytest.param('Someone', None, 'description', id='no_description'),
        pytest.param('Someone', 'Two\nlines.', 'one line', id='two_line_description'),
        pytest.param('Some\none', 'A face.', 'one line', id='two_line_designer'),
        pytest.param('Someone', '   ', 'blank', id='blank_description'),
        pytest.param('', 'A face.', 'blank', id='blank_designer'),
        pytest.param('Someone', 'A\tface.', 'one line', id='control_character'),
    ],
)
def test_an_entrys_designer_and_description_are_one_line_of_text(
    tmp_path: Path, designer: str | None, description: str | None, expected: str
):
    """Both are required, and each is one line of plain text: no break, control or blank."""
    lines = _catalog_text().splitlines()
    lines = [line for line in lines if not line.startswith(('designer = ', 'description = '))]
    extra = [
        f'{key} = {tomlkit_string(value)}'
        for key, value in (('designer', designer), ('description', description))
        if value is not None
    ]
    index = lines.index('family = "Sample"') + 1
    text = '\n'.join([*lines[:index], *extra, *lines[index:]])

    with pytest.raises(ValidationError, match=expected):
        load_catalog(path=_write(directory=tmp_path, text=text))


def tomlkit_string(value: str) -> str:
    """Write a string as a TOML basic string, escapes and all."""
    return tomlkit.string(value).as_string()


def test_every_engine_entry_has_a_designer_and_a_description():
    """Decision 16: each face says who made it and what it looks like, for the download prompt."""
    for entry in engine_catalog().fonts:
        assert entry.designer.strip(), entry.id
        assert len(entry.description) >= MINIMUM_DESCRIPTION_LENGTH, entry.id


@pytest.mark.parametrize(
    'entry',
    [
        entry
        for entry in engine_catalog().fonts
        if all(engine_catalog().bundled_path(file=font_file) is None for font_file in entry.files)
    ],
    ids=lambda entry: entry.id,
)
def test_every_engine_entry_without_a_bundled_file_can_be_fetched_and_credited(entry: FontEntry):
    """Invariant: a remote source per file, a committed license text, every artifact required."""
    catalog = engine_catalog()
    for font_file in entry.files:
        assert [source for source in font_file.sources if source.kind != 'bundled'], entry.id
    assert not entry.license.text.startswith('https://'), entry.id
    assert (catalog.directory / entry.license.text).is_file(), entry.id
    recorded = {artifact.kind for artifact in entry.required_artifacts if not artifact.is_fetched}
    assert set(LICENSE_REQUIREMENTS.get(entry.license.spdx, ('license-text',))) <= recorded
    assert missing_artifacts(entry=entry, root=None) == (), entry.id
    assert license_problems(entry=entry, catalog=catalog) == [], entry.id


@pytest.mark.parametrize('entry', engine_catalog().fonts, ids=lambda entry: entry.id)
def test_every_engine_family_pins_its_copyright_line(entry: FontEntry):
    """Players are shown each face's copyright holder beside its designer (the owner, 2026-12-07).

    The holder is read from the family's pinned ``copyright`` artifact, never a second copy in the
    catalog, so every engine entry, whatever its license requires, has a committed, verified
    ``copyright`` artifact holding a copyright line.
    """
    catalog = engine_catalog()
    copyright_artifacts = [
        artifact
        for artifact in entry.required_artifacts
        if artifact.kind == 'copyright' and not artifact.is_fetched
    ]

    assert copyright_artifacts, f'{entry.family} has no pinned copyright artifact'
    for artifact in copyright_artifacts:
        text = (catalog.directory / artifact.origin).read_text(encoding='utf-8')
        assert COPYRIGHT_LINE.search(text), artifact.origin
    assert license_problems(entry=entry, catalog=catalog) == [], entry.id


def test_the_engine_has_entries_without_a_bundled_file():
    """The invariant above is not vacuous: the four Noto script faces have no bundled file."""
    catalog = engine_catalog()
    remote_only = {
        entry.id
        for entry in catalog.fonts
        if all(catalog.bundled_path(file=font_file) is None for font_file in entry.files)
    }

    assert remote_only >= NOTO_SCRIPT_FACE_IDS


NOTO_SCRIPT_FACE_IDS = frozenset({
    'noto-sans-arabic-regular',
    'noto-sans-hebrew-regular',
    'noto-sans-devanagari-regular',
    'noto-sans-thai-regular',
})
MINIMUM_DESCRIPTION_LENGTH = 30


# The Noto script faces (NOTO_SCRIPT_FACE_IDS) are no core face (the fill does not make
# them ready), but the tests keep their pinned files as fixtures (tests/fonts/fixtures/<family>/),
# so their styles are checked too
FONT_FIXTURES_FOLDER = Path(__file__).parent / 'fixtures'


@pytest.mark.parametrize('font_id', sorted(NOTO_SCRIPT_FACE_IDS))
def test_each_noto_script_face_is_the_style_its_entry_says(font_id: str):
    """Its fixture is its pinned file, byte for byte, and that file is the style its row says."""
    entry = required(engine_catalog().entry(font_id=font_id), what=font_id)
    pinned = entry.files[0].sha256
    (fixture,) = [
        path
        for path in sorted(FONT_FIXTURES_FOLDER.glob('*/*.ttf'))
        if hashlib.sha256(path.read_bytes()).hexdigest() == pinned
    ]

    assert style_problem(entry=entry, font_path=fixture) is None


@pytest.mark.parametrize('font_id', sorted(NOTO_SCRIPT_FACE_IDS))
def test_each_noto_script_face_is_a_fontsource_entry_pinned_as_the_fixture(font_id: str):
    """Decision 6: Fontsource sources only, the same file the test fixture holds (hash, size)."""
    engine_entry = required(engine_catalog().entry(font_id=font_id), what=font_id)
    fixture_entry = required(fixture_catalog().entry(font_id=font_id), what=font_id)

    (engine_file,) = engine_entry.files
    assert {source.kind for source in engine_file.sources} == {'fontsource'}
    fixture_file = fixture_entry.files[0]
    assert (engine_file.format, engine_file.sha256, engine_file.bytes) == (
        fixture_file.format,
        fixture_file.sha256,
        fixture_file.bytes,
    )
    assert engine_entry.scripts == fixture_entry.scripts
    assert engine_entry.license.spdx == 'OFL-1.1'
    assert engine_entry.license.text.startswith('licenses/')


def test_every_accepted_license_but_a_custom_text_has_a_name_players_read():
    """The download prompt names a license ("Free license: SIL Open Font License 1.1")."""
    named = {spdx for spdx in ACCEPTED_FONT_LICENSES if not spdx.startswith('LicenseRef-')}

    assert named <= set(LICENSE_NAMES)
    assert license_name(spdx='OFL-1.1') == 'SIL Open Font License 1.1'
    assert license_name(spdx='LicenseRef-Misaki') == 'LicenseRef-Misaki'


@pytest.mark.parametrize('signature', sorted(FONT_FILE_SIGNATURES))
def test_a_file_starting_with_a_font_signature_is_a_font_file(tmp_path: Path, signature: bytes):
    """TrueType, Apple TrueType, CFF OpenType, a collection, WOFF and WOFF2 all pass."""
    path = tmp_path / 'face.bin'
    path.write_bytes(signature + b'rest of the file')

    require_font_file(path=path)


@pytest.mark.parametrize(
    'content',
    [b'not a font', b'', b'OTT', b'<!DOCTYPE html>'],
    ids=['text', 'empty', 'short', 'html'],
)
def test_a_file_with_no_font_signature_is_refused(tmp_path: Path, content: bytes):
    """Text, an empty or cut-off file, or an error page saved as a font is no font file."""
    path = tmp_path / 'face.ttf'
    path.write_bytes(content)

    with pytest.raises(NotAFontFileError, match='is not a font file'):
        require_font_file(path=path)


def test_every_engine_catalog_file_has_a_font_signature():
    """The check refuses no face the engine ships (Vera's four bundled files)."""
    catalog = engine_catalog()
    bundled = [
        path
        for entry in catalog.fonts
        for font_file in entry.files
        if (path := catalog.bundled_path(file=font_file)) is not None
    ]

    assert bundled
    for path in bundled:
        require_font_file(path=path)
