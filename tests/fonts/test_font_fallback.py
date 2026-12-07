"""Tests for glitchygames/fonts/fallback.py: which face draws a face that is unavailable.

The core faces are still bundled today (Task 16 makes them download-on-demand), so these tests
build the catalogs the chain will meet then: the engine catalog with every face but Vera made
remote-only (its bundled source dropped), a face "cached" only when a test stores its bytes in
the font cache. A stand-in game's catalog holds the fixture script faces the same way.
"""

from __future__ import annotations

import hashlib
import logging
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, get_args

import pytest

from glitchygames.engine_context import EngineContext
from glitchygames.fonts import resolver
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    FontKind,
    FontsourceSource,
    LicenseArtifact,
    engine_catalog,
)
from glitchygames.fonts.fallback import (
    CORE_FACE_FOR_ROLE,
    CORE_FACE_IDS,
    FALLBACK_ANSWERS_SLOT,
    VERA_FONT_ID,
    FallbackAnswer,
    FallbackStep,
    fallback_for_name,
    fallback_path,
    recorded_font,
    role_of,
)
from glitchygames.fonts.font_cache import (
    FONT_CACHE_ROOT_VARIABLE,
    CorruptBundledFontError,
    store_fetched,
)
from glitchygames.fonts.resolver import PYGAME_DEFAULT_FACE_ID, FontRecord
from tests.fonts.font_fixtures import engine_catalog_with_only_an_altered_vera, fixture_catalog

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture

ENGINE_FOLDER: Final[Path] = ENGINE_CATALOG_PATH.parent
VERA_FILE: Final[Path] = ENGINE_FOLDER / 'bitstream_vera' / 'Vera.ttf'
ARABIC_FACE_ID: Final[str] = 'noto-sans-arabic-regular'
UNIFONT_ID: Final[str] = 'unifont'
GAME_WITH_ARABIC: Final[str] = 'standin_game_with_arabic'
OTHER_GAME: Final[str] = 'standin_other_game'
SUBSTITUTION_WORDS: Final[str] = 'drawn with'
REASON: Final[str] = 'not on disk: no file of it is cached or bundled'


def is_vera(*, path: Path) -> bool:
    """Say whether a file is Vera's (bundled, or its copy in the font cache).

    Returns:
        bool: True when the bytes are Vera's.
    """
    return path.read_bytes() == VERA_FILE.read_bytes()


def _remote_only(*, entry: FontEntry) -> FontEntry:
    """Drop an entry's bundled sources, as Task 16 will (a Fontsource source when none is left).

    Returns:
        FontEntry: The same face, downloadable only.
    """
    placeholder = FontsourceSource(
        kind='fontsource',
        font_id=entry.id,
        version='1.0.0',
        subset='latin',
        weight=entry.weight,
        style='normal',
    )
    files = tuple(
        file.model_copy(
            update={
                'sources': tuple(
                    source for source in file.sources if not isinstance(source, BundledSource)
                )
                or (placeholder,)
            }
        )
        for file in entry.files
    )
    return entry.model_copy(update={'files': files})


def _unifont_fixture() -> FontEntry:
    """A stand-in Unifont (decision 4): a pixel face pinned to Vera's bytes, downloadable only."""
    vera = _engine_entry(font_id='vera')
    return _remote_only(
        entry=vera.model_copy(
            update={
                'id': UNIFONT_ID,
                'family': 'GNU Unifont',
                'kinds': frozenset({'pixel'}),
                'grid': 16,
            }
        )
    )


def _engine_entry(*, font_id: str) -> FontEntry:
    entry = engine_catalog().entry(font_id=font_id)
    assert entry is not None
    return entry


def _stand_in_face(
    *, font_id: str, kinds: frozenset[FontKind], scripts: frozenset[str], weight: int = 400
) -> FontEntry:
    """A face asked for that is not on disk: Vera's license, a downloadable file never stored."""
    vera = _engine_entry(font_id='vera')
    return _remote_only(
        entry=vera.model_copy(
            update={
                'id': font_id,
                'family': font_id,
                'kinds': kinds,
                'scripts': scripts,
                'weight': weight,
                'files': (
                    FontFile(
                        format='ttf',
                        sha256=hashlib.sha256(font_id.encode()).hexdigest(),
                        bytes=len(font_id),
                        sources=(BundledSource(kind='bundled', path='never/there.ttf'),),
                    ),
                ),
            }
        )
    )


def _bundled_bytes(*, catalog: FontCatalog, entry: FontEntry) -> bytes:
    path = catalog.bundled_path(file=entry.files[0])
    assert path is not None
    return path.read_bytes()


class Catalogs:
    """The engine's and the stand-in game's catalogs as Task 16 leaves them, and the font cache."""

    def __init__(self, *, mocker: MockerFixture, cache_root: Path) -> None:
        """Make the catalogs and answer them in place of the real ones."""
        self.cache_root = cache_root
        self.real_engine = engine_catalog()
        self.real_fixtures = fixture_catalog()
        engine_faces = tuple(
            entry if entry.id.startswith('vera') else _remote_only(entry=entry)
            for entry in self.real_engine.fonts
        )
        self.engine = FontCatalog(directory=ENGINE_FOLDER, fonts=engine_faces)
        self.game = FontCatalog(
            directory=self.real_fixtures.directory,
            fonts=tuple(_remote_only(entry=entry) for entry in self.real_fixtures.fonts),
        )
        mocker.patch.object(resolver, 'engine_catalog', side_effect=lambda: self.engine)
        mocker.patch.object(resolver, 'game_catalog', side_effect=self._game_catalog)

    def _game_catalog(self, *, game_package: str | None) -> FontCatalog | None:
        return self.game if game_package == GAME_WITH_ARABIC else None

    def add_engine_face(self, *, entry: FontEntry) -> None:
        """Add a face to the engine catalog (appended: last in catalog order)."""
        self.engine = self.engine.model_copy(update={'fonts': (*self.engine.fonts, entry)})

    def replace_engine_face(self, *, entry: FontEntry) -> None:
        """Put a changed face in place of the engine's face of its id."""
        self.engine = self.engine.model_copy(
            update={
                'fonts': tuple(entry if face.id == entry.id else face for face in self.engine.fonts)
            }
        )

    def cache_engine_face(self, *, font_id: str) -> Path:
        """Store an engine face's real bytes in the font cache, as a download would.

        Returns:
            Path: The cached file.
        """
        entry = self.engine.entry(font_id=font_id)
        assert entry is not None
        original = self.real_engine.entry(font_id=font_id)
        content = (
            VERA_FILE.read_bytes()
            if original is None
            else _bundled_bytes(catalog=self.real_engine, entry=original)
        )
        return store_fetched(
            root=self.cache_root, entry=entry, file=entry.files[0], content=content
        )

    def cache_game_face(self, *, font_id: str) -> Path:
        """Store a stand-in game face's fixture bytes in the font cache.

        Returns:
            Path: The cached file.
        """
        entry = self.game.entry(font_id=font_id)
        original = self.real_fixtures.entry(font_id=font_id)
        assert entry is not None
        assert original is not None
        return store_fetched(
            root=self.cache_root,
            entry=entry,
            file=entry.files[0],
            content=_bundled_bytes(catalog=self.real_fixtures, entry=original),
        )


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Turn the font cache on in a folder of the test's own.

    Returns:
        Path: The cache root.
    """
    root = tmp_path / 'cache'
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(root))
    return root


@pytest.fixture
def catalogs(mocker: MockerFixture, cache_root: Path) -> Catalogs:
    """The Task 16 catalogs, with nothing cached yet.

    Returns:
        Catalogs: The catalogs and the cache.
    """
    return Catalogs(mocker=mocker, cache_root=cache_root)


@pytest.fixture
def fresh_context() -> Iterator[EngineContext]:
    """Each test asks in an engine context of its own, so no answer is remembered from another.

    Yields:
        EngineContext: The active context.
    """
    context = EngineContext(name='fallback-chain')
    with context.active():
        yield context


PIXEL_FACE = _stand_in_face(
    font_id='standin-pixel', kinds=frozenset({'pixel'}), scripts=frozenset({'Latn'})
)
BOLD_LATIN_FACE = _stand_in_face(
    font_id='standin-bold',
    kinds=frozenset({'readable'}),
    scripts=frozenset({'Latn'}),
    weight=700,
)
ARABIC_FACE = _stand_in_face(
    font_id='standin-arabic', kinds=frozenset({'readable'}), scripts=frozenset({'Arab'})
)
DEVANAGARI_DISPLAY_FACE = _stand_in_face(
    font_id='standin-display', kinds=frozenset({'display'}), scripts=frozenset({'Latn', 'Deva'})
)


@pytest.mark.parametrize(
    ('kinds', 'role'),
    [
        (frozenset({'readable'}), 'readable'),
        (frozenset({'display', 'readable'}), 'display'),
        (frozenset({'monospace', 'display', 'readable'}), 'monospace'),
        (frozenset({'readable', 'monospace', 'display', 'pixel'}), 'pixel'),
    ],
)
def test_a_faces_role_is_its_first_kind_in_the_order_pixel_monospace_display_readable(
    kinds: frozenset[FontKind], role: FontKind
):
    """Rule 1: a face of several kinds plays the first of them in that order."""
    face = _stand_in_face(font_id='standin', kinds=kinds, scripts=frozenset({'Latn'}))

    assert role_of(entry=face) == role


def test_every_role_has_a_core_face_and_the_mapping_is_read_only():
    """Decision 3 names a core face for each of the four kinds, in a mapping no one can change."""
    assert set(CORE_FACE_FOR_ROLE) == set(get_args(FontKind))
    assert isinstance(CORE_FACE_FOR_ROLE, MappingProxyType)


def test_every_core_face_id_is_an_engine_catalog_entry_of_its_role():
    """The invariant: each id the chain may name is an engine face of the role it stands for."""
    catalog = engine_catalog()
    for role, face_ids in CORE_FACE_FOR_ROLE.items():
        for face_id in (face_id for face_id in face_ids if face_id is not None):
            entry = catalog.entry(font_id=face_id)
            assert entry is not None, face_id
            assert role in entry.kinds, face_id
            assert role_of(entry=entry) == role, face_id


def test_the_core_face_ids_are_every_face_the_role_table_names_once():
    """The faces a fill makes ready and a game's clear keeps: the role table's, in its order."""
    named = [
        face_id
        for face_ids in CORE_FACE_FOR_ROLE.values()
        for face_id in face_ids
        if face_id is not None
    ]

    assert tuple(dict.fromkeys(named)) == CORE_FACE_IDS


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=1)
def test_an_unavailable_pixel_face_falls_to_press_start_2p_when_it_is_cached(catalogs: Catalogs):
    """The pixel role's core face answers once it is in the font cache."""
    cached = catalogs.cache_engine_face(font_id='press-start-2p-regular')

    answer = fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON)

    assert answer == FallbackAnswer(
        path=cached, face_id='press-start-2p-regular', step=FallbackStep.CORE_FACE
    )


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=1)
def test_an_unavailable_pixel_face_falls_to_vera_when_press_start_2p_is_not_cached(
    catalogs: Catalogs,
):
    """Nothing cached covers the face but the bundled Vera, so Vera draws it."""
    del catalogs

    answer = fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON)

    assert answer.face_id == 'vera'
    assert is_vera(path=answer.path)


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=1)
def test_a_core_face_whose_license_artifact_is_missing_falls_through_like_a_missing_file(
    catalogs: Catalogs,
):
    """Press Start 2P's file is cached but an artifact it requires is not: it cannot answer."""
    catalogs.cache_engine_face(font_id='press-start-2p-regular')
    press_start = catalogs.engine.entry(font_id='press-start-2p-regular')
    assert press_start is not None
    needed = LicenseArtifact(
        kind='notice',
        origin='https://example.test/NOTICE',
        sha256=hashlib.sha256(b'notice').hexdigest(),
        bytes=len(b'notice'),
    )
    catalogs.replace_engine_face(
        entry=press_start.model_copy(
            update={'required_artifacts': (*press_start.required_artifacts, needed)}
        )
    )

    answer = fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON)

    assert answer.face_id == 'vera'
    assert is_vera(path=answer.path)


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=1)
def test_a_core_face_whose_bundled_file_is_absent_falls_through_to_vera(catalogs: Catalogs):
    """Today's shape: the core face is bundled, but its file is not on disk."""
    press_start = _engine_entry(font_id='press-start-2p-regular')
    absent = press_start.files[0].model_copy(
        update={'sources': (BundledSource(kind='bundled', path='core/absent/Absent.ttf'),)}
    )
    catalogs.replace_engine_face(entry=press_start.model_copy(update={'files': (absent,)}))

    answer = fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON)

    assert answer.face_id == 'vera'
    assert is_vera(path=answer.path)


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-bold' is unavailable", count=1)
def test_a_bold_readable_latin_face_falls_to_noto_sans_bold(catalogs: Catalogs):
    """Weight 700 takes the readable role's bold core face."""
    catalogs.cache_engine_face(font_id='noto-sans-regular')
    bold = catalogs.cache_engine_face(font_id='noto-sans-bold')

    answer = fallback_path(entry=BOLD_LATIN_FACE, game_package=None, reason=REASON)

    assert answer == FallbackAnswer(
        path=bold, face_id='noto-sans-bold', step=FallbackStep.CORE_FACE
    )


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-bold' is unavailable", count=1)
def test_a_bold_face_takes_the_regular_core_face_when_the_bold_one_is_not_cached(
    catalogs: Catalogs,
):
    """The bold core face missing, the regular one of the same role answers."""
    regular = catalogs.cache_engine_face(font_id='noto-sans-regular')

    answer = fallback_path(entry=BOLD_LATIN_FACE, game_package=None, reason=REASON)

    assert answer == FallbackAnswer(
        path=regular, face_id='noto-sans-regular', step=FallbackStep.CORE_FACE
    )


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=1)
def test_an_arabic_readable_face_falls_to_the_cached_arabic_catalog_face(catalogs: Catalogs):
    """Noto Sans lacks Arabic: the cached catalog face that covers it answers."""
    catalogs.cache_engine_face(font_id='noto-sans-regular')
    arabic = catalogs.cache_game_face(font_id=ARABIC_FACE_ID)

    answer = fallback_path(entry=ARABIC_FACE, game_package=GAME_WITH_ARABIC, reason=REASON)

    assert answer == FallbackAnswer(
        path=arabic, face_id=ARABIC_FACE_ID, step=FallbackStep.CATALOG_FACE
    )


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=1)
def test_an_arabic_readable_face_falls_to_vera_when_no_arabic_face_is_cached(catalogs: Catalogs):
    """No face on disk covers Arabic and there is no Unifont: Vera, the last step."""
    catalogs.cache_engine_face(font_id='noto-sans-regular')

    answer = fallback_path(entry=ARABIC_FACE, game_package=GAME_WITH_ARABIC, reason=REASON)

    assert (answer.face_id, answer.step) == ('vera', FallbackStep.VERA)
    assert is_vera(path=answer.path)


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=1)
def test_the_widest_covering_face_answers_first_and_catalog_order_breaks_a_tie(
    catalogs: Catalogs,
):
    """Two cached Arabic faces: the one covering more scripts wins; of equals, the first listed."""
    arabic = _engine_entry(font_id='vera').model_copy(
        update={'id': 'standin-arabic-latin', 'scripts': frozenset({'Arab', 'Latn'})}
    )
    catalogs.add_engine_face(entry=_remote_only(entry=arabic))
    catalogs.cache_game_face(font_id=ARABIC_FACE_ID)
    wider = catalogs.cache_engine_face(font_id='standin-arabic-latin')

    answer = fallback_path(entry=ARABIC_FACE, game_package=GAME_WITH_ARABIC, reason=REASON)

    assert answer == FallbackAnswer(
        path=wider, face_id='standin-arabic-latin', step=FallbackStep.CATALOG_FACE
    )


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-display' is unavailable", count=1)
def test_a_display_face_with_devanagari_falls_to_noto_sans(catalogs: Catalogs):
    """Russo One is cached but lacks Devanagari: the readable core face answers."""
    catalogs.cache_engine_face(font_id='russo-one-regular')
    noto = catalogs.cache_engine_face(font_id='noto-sans-regular')

    answer = fallback_path(entry=DEVANAGARI_DISPLAY_FACE, game_package=None, reason=REASON)

    assert answer == FallbackAnswer(
        path=noto, face_id='noto-sans-regular', step=FallbackStep.CORE_FACE
    )


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=1)
def test_a_cached_unifont_answers_before_vera(catalogs: Catalogs):
    """Decision 4: a cached Unifont (a fixture entry) answers what no face covers, before Vera."""
    catalogs.add_engine_face(entry=_unifont_fixture())
    unifont = catalogs.cache_engine_face(font_id=UNIFONT_ID)

    answer = fallback_path(entry=ARABIC_FACE, game_package=None, reason=REASON)

    assert answer == FallbackAnswer(path=unifont, face_id=UNIFONT_ID, step=FallbackStep.UNIFONT)


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=1)
def test_unifont_listed_but_not_cached_passes_to_vera(catalogs: Catalogs):
    """A Unifont entry not on disk is passed over, as today's catalog without one is."""
    catalogs.add_engine_face(entry=_unifont_fixture())

    answer = fallback_path(entry=ARABIC_FACE, game_package=None, reason=REASON)

    assert answer.step is FallbackStep.VERA


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=2)
def test_the_answer_never_names_a_face_of_another_games_catalog(catalogs: Catalogs):
    """The Arabic face is in one game's catalog and cached: another game never draws with it."""
    catalogs.cache_game_face(font_id=ARABIC_FACE_ID)

    for_the_other_game = fallback_path(entry=ARABIC_FACE, game_package=OTHER_GAME, reason=REASON)
    for_the_owning_game = fallback_path(
        entry=ARABIC_FACE, game_package=GAME_WITH_ARABIC, reason=REASON
    )

    assert for_the_other_game.face_id == 'vera'
    assert for_the_owning_game.face_id == ARABIC_FACE_ID


@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=2)
def test_the_substitution_is_logged_once_per_face_per_context(
    catalogs: Catalogs, caplog: pytest.LogCaptureFixture
):
    """Rule 5: one WARNING per face in each context, however often the face is asked for."""
    catalogs.cache_engine_face(font_id='press-start-2p-regular')
    first = EngineContext(name='first')
    second = EngineContext(name='second')

    with caplog.at_level(logging.WARNING, logger='game.fonts'):
        with first.active():
            answers = [
                fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON) for _ in range(3)
            ]
        with second.active():
            answers.append(fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON))

    assert len(set(answers)) == 1
    substitutions = [
        record.getMessage()
        for record in caplog.records
        if SUBSTITUTION_WORDS in record.getMessage()
    ]
    expected = (
        f"Font 'standin-pixel' is unavailable ({REASON}): drawn with 'press-start-2p-regular' "
        '(the fallback chain answered at its core-face step)'
    )
    assert substitutions == [expected, expected]
    assert set(first.value(slot=FALLBACK_ANSWERS_SLOT)) == {('standin-pixel', None)}


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=1)
def test_a_remembered_answer_stands_after_the_face_it_chose_is_cached(catalogs: Catalogs):
    """Answers are per context: a face cached later does not change what this game draws with."""
    first = fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON)
    catalogs.cache_engine_face(font_id='press-start-2p-regular')

    assert fallback_path(entry=PIXEL_FACE, game_package=None, reason=REASON) == first


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-pixel' is unavailable", count=1)
def test_a_name_in_a_catalog_is_answered_by_the_chain_and_any_other_name_is_none(
    catalogs: Catalogs,
):
    """A catalog id is answered by the chain (any case); a system font name is not."""
    catalogs.add_engine_face(entry=PIXEL_FACE)
    cached = catalogs.cache_engine_face(font_id='press-start-2p-regular')

    answer = fallback_for_name(font_name='StandIn-Pixel', game_package=None, reason=REASON)

    assert answer is not None
    assert answer.path == cached
    assert fallback_for_name(font_name='Times', game_package=None, reason=REASON) is None


@pytest.mark.usefixtures('fresh_context')
@pytest.mark.expected_log('WARNING', 'game.fonts', "'standin-arabic' is unavailable", count=1)
# The broken catalog's own line, once, though the chain and Vera's resolution both read it
@pytest.mark.expected_log(
    'WARNING', 'game.fonts', 'fonts/catalog.toml cannot be read (not a catalog)', count=1
)
def test_a_games_catalog_that_cannot_be_read_offers_no_face(
    catalogs: Catalogs, mocker: MockerFixture
):
    """The game's broken catalog is skipped: the engine's faces still answer."""
    del catalogs
    mocker.patch.object(resolver, 'game_catalog', side_effect=ValueError('not a catalog'))

    answer = fallback_path(entry=ARABIC_FACE, game_package=GAME_WITH_ARABIC, reason=REASON)

    assert answer.step is FallbackStep.VERA
    assert is_vera(path=answer.path)


def test_a_face_with_no_kind_has_no_role():
    """A face with no kind cannot be given a role (a catalog entry always has one)."""
    face = _stand_in_face(font_id='standin-kindless', kinds=frozenset(), scripts=frozenset())

    with pytest.raises(ValueError, match='has no kind'):
        role_of(entry=face)


# --- what a recording writes for a declared font (sub-plan 3, Task 11)


def test_a_recorded_font_on_disk_names_its_files_hash():
    """A face on disk is recorded by its file's catalog SHA-256."""
    vera = engine_catalog().entry(font_id='vera')
    assert vera is not None

    record = recorded_font(font_id='Vera', game_package=None)

    assert record == FontRecord(font_id='vera', sha256=vera.files[0].sha256, fallback_id=None)


def test_a_recorded_vera_whose_file_is_damaged_names_pygames_font(
    mocker: MockerFixture, tmp_path: Path
):
    """As the draw path does, a damaged Vera is drawn with pygame's own font."""
    catalog = engine_catalog_with_only_an_altered_vera(folder=tmp_path)
    mocker.patch.object(resolver, 'engine_catalog', return_value=catalog)

    record = recorded_font(font_id='vera', game_package=None)

    assert record.fallback_id == PYGAME_DEFAULT_FACE_ID


def test_a_recorded_face_whose_file_is_damaged_names_vera(mocker: MockerFixture):
    """As the draw path does, any other face whose file cannot be used is drawn with Vera."""
    mocker.patch(
        'glitchygames.fonts.fallback.resolve_font',
        side_effect=CorruptBundledFontError('stand-in: altered bundled file'),
    )

    record = recorded_font(font_id='verabd', game_package=None)

    assert record.fallback_id == VERA_FONT_ID
