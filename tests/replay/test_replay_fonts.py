"""A recording's ``fonts`` header; a replay pins them or refuses (font sub-plan 3, Task 11).

Every declared font is recorded as it resolved at the game's start: by id and the drawn file's
SHA-256, or by the fallback face that drew it (``glitchygames/fonts/fallback.py``). A replay pins
those answers in its own engine context (``resolver.PINNED_FONTS_SLOT``), so it draws what the
recorded run drew whatever the font cache holds now, and refuses with ``ExitCode.UNUSABLE_INPUT``,
before any frame and without a connection, when a recorded file is not on disk (the owner's
decision 15: a replay never downloads; ``font-cache-fill`` fills the cache). A recording without
``fonts`` (every golden made before it) pins nothing and replays as it did.

The stand-in game declares a face only its own catalog holds: the Hebrew test fixture font, with
a Fontsource source only, so it is on disk only once the test stores it in the font cache.
"""

from __future__ import annotations

import importlib
import importlib.resources
import logging
import shutil
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames.audio import reserve_inner_game_channels
from glitchygames.audio.engine import DEFAULT_LIBRARY_CHANNELS, DEFAULT_LIVE_POOL, LEGACY_CHANNELS
from glitchygames.audio.voices import reserve_channels
from glitchygames.checks import required
from glitchygames.engine_context import default_context
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.catalog import ENGINE_CATALOG_PATH, FontFile, load_catalog
from glitchygames.fonts.fallback import FALLBACK_ANSWERS_SLOT
from glitchygames.fonts.font_cache import FONT_CACHE_ROOT_VARIABLE, FONTS_FOLDER, store_fetched
from glitchygames.fonts.font_manager import RESOLVED_FONT_PATHS_SLOT
from glitchygames.fonts.resolver import (
    PINNED_FONTS_SLOT,
    CorruptBundledFontError,
    FontRecord,
    resolve_font_file,
)
from glitchygames.inner_game import InnerGame, InnerGameState
from glitchygames.recording import FONTS_HEADER_FIELD
from glitchygames.replay.driver import (
    REBASELINE_REMEDY,
    ReplayRefusedError,
    font_record_refusal,
    pin_recorded_fonts,
    recorded_fonts,
)
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine
from glitchygames.tracing import TraceFormatError, read_trace_result
from tests import demo_runs
from tests.fonts.font_fixtures import fixture_catalog, fixture_font_path
from tests.replay.replay_helpers import rewrite_recording

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pytest_mock import MockerFixture

    from glitchygames.scenes import Scene

COMMAND_NAME = 'font-replay-game'
ENGINE_ARGUMENTS = ('--resolution', '320x240', '--log-level', 'warning', '--target-fps', '0')
FONT_ID = 'standin-hebrew'
PACKAGE_NAME = 'standin_font_replay_game'
HEBREW_FIXTURE_ID = 'noto-sans-hebrew-regular'
VERA_SHA256 = (
    required(load_catalog(path=ENGINE_CATALOG_PATH).entry(font_id='vera'), what='Vera')
    .files[0]
    .sha256
)
# A file hash no catalog lists (what a catalog upgrade leaves a recording pinned to)
UNLISTED_SHA256 = '0' * 64
# The rebaseline's one WARNING when it draws a pinned font with today's file (the owner, 2026-12-06)
REDRAWN_WORDS = 'the rebaseline draws it with'
# The rebaseline's one WARNING for a pin the game no longer declares: NEW's fonts are what it
# declares, so the pin is not carried over
DROPPED_WORDS = 'so NEW drops it'
# A face no catalog holds at all (removed or renamed by a catalog upgrade)
RETIRED_FONT_ID = 'retired-face'
# The fallback chain's one WARNING for the stand-in face, when it is not on disk
SUBSTITUTED_WORDS = f"Font '{FONT_ID}' is unavailable ("


def hebrew_fixture_file() -> FontFile:
    """Return the Hebrew fixture face's file, as the test fixture catalog pins it."""
    return required(
        fixture_catalog().entry(font_id=HEBREW_FIXTURE_ID), what='the Hebrew fixture face'
    ).files[0]


def game_catalog_text() -> str:
    """Write the stand-in game's catalog: the Hebrew fixture font, downloadable only.

    Returns:
        str: The catalog's TOML.
    """
    fixture_file = hebrew_fixture_file()
    return f"""
[[font]]
id = "{FONT_ID}"
family = "Stand-in Hebrew"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Hebr"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "{fixture_file.sha256}"
bytes = {fixture_file.bytes}

[[font.files.sources]]
kind = "fontsource"
font_id = "noto-sans-hebrew"
version = "5.3.0"
subset = "hebrew"
weight = 400
style = "normal"
"""


GAME_MODULE_TEXT = f'''"""A stand-in game drawing a line with the font it declares."""

import pygame

from glitchygames.engine import GameEngine
from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.scenes import Scene

LINE = "\\u05e9\\u05dc\\u05d5\\u05dd"
LINE_SIZE = 24


def drawn_line(font_file):
    """Draw the line with a font file, on black, as RGBA bytes."""
    font = pygame.font.Font(str(font_file), LINE_SIZE)
    return pygame.image.tobytes(font.render(LINE, True, (255, 255, 255), (0, 0, 0)), "RGBA")


class FontReplayGame(Scene):
    """Draws its line with its declared font when built, and quits in its first frame."""

    NAME = "FontReplayGame"
    VERSION = "1.0"
    FONTS = ("{FONT_ID}",)

    def __init__(self, options=None, groups=None):
        """Draw the line as the game's own text would find its font."""
        super().__init__(options=options, groups=groups)
        self.font_file = bundled_font_path(font_name=self.FONTS[0])
        self.line_pixels = drawn_line(self.font_file)

    def dt_tick(self, dt):
        """Quit in the first frame."""
        super().dt_tick(dt)
        self.scene_manager.quit()


def main():
    """Start the game, as its console script would."""
    GameEngine(game=FontReplayGame).start()
'''


@pytest.fixture
def game_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[types.ModuleType]:
    """Make the stand-in game package, importable, with its font catalog and license text.

    Yields:
        types.ModuleType: The game's module.
    """
    package = tmp_path / 'packages' / PACKAGE_NAME
    (package / 'fonts').mkdir(parents=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    (package / 'game.py').write_text(GAME_MODULE_TEXT, encoding='utf-8')
    (package / 'fonts' / 'catalog.toml').write_text(game_catalog_text(), encoding='utf-8')
    shutil.copy(fixture_font_path(font_id=HEBREW_FIXTURE_ID).parent / 'OFL.txt', package / 'fonts')
    monkeypatch.syspath_prepend(str(tmp_path / 'packages'))
    yield importlib.import_module(f'{PACKAGE_NAME}.game')
    for module_name in (f'{PACKAGE_NAME}.game', PACKAGE_NAME):
        sys.modules.pop(module_name, None)


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give the font cache a folder of the test's own.

    Returns:
        Path: The cache root.
    """
    root = tmp_path / 'cache'
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(root))
    return root


@pytest.fixture
def engine_run_environment(mocker: MockerFixture) -> Iterator[None]:
    """Let the test start real engines, leaving pygame usable for later tests.

    Yields:
        None, while the environment is in place.
    """
    yield from demo_runs.engine_run_environment(mocker)


@pytest.fixture
def no_connection(mocker: MockerFixture) -> Any:
    """Watch the one place a font connection is made (the download session's client).

    Returns:
        The stand-in for ``font_client``; a test asserts it was never called.
    """
    return mocker.patch('glitchygames.fonts.session.font_client')


def cache_the_font(*, root: Path) -> Path:
    """Store the stand-in face's file in the font cache, as a download would.

    Returns:
        Path: The cached file.
    """
    catalog = load_catalog(
        path=Path(str(importlib.resources.files(PACKAGE_NAME).joinpath('fonts/catalog.toml')))
    )
    entry = required(catalog.entry(font_id=FONT_ID), what='the stand-in face')
    return store_fetched(
        root=root,
        entry=entry,
        file=entry.files[0],
        content=fixture_font_path(font_id=HEBREW_FIXTURE_ID).read_bytes(),
    )


def forget_font_answers() -> None:
    """Forget what this context resolved, as the next run's new process would not know it."""
    default_context().reset_value(slot=RESOLVED_FONT_PATHS_SLOT)
    default_context().reset_value(slot=FALLBACK_ANSWERS_SLOT)
    default_context().reset_value(slot=PINNED_FONTS_SLOT)


def build_engine(
    mocker: MockerFixture, *, game: type[Scene], extra_arguments: tuple[str, ...] = ()
) -> GoldenTraceEngine:
    """Construct a real engine for ``game`` (not started).

    Returns:
        GoldenTraceEngine: The engine.
    """
    mocker.patch.object(sys, 'argv', [COMMAND_NAME, *ENGINE_ARGUMENTS, *extra_arguments])
    return GoldenTraceEngine(game=game)


def record(
    mocker: MockerFixture, *, game: type[Scene], path: Path, extra_arguments: tuple[str, ...] = ()
) -> dict[str, Any]:
    """Record a live run of the game, then forget its font answers (the replay is a new process).

    Returns:
        The recording's header (its trace without the frames).
    """
    demo_runs.serve_fixed_frame_time(mocker=mocker)
    engine = build_engine(
        mocker, game=game, extra_arguments=('--record-trace', str(path), *extra_arguments)
    )
    engine.start()
    forget_font_answers()
    trace = read_trace_result(path=path).trace
    return {name: value for name, value in trace.items() if name != 'frames'}


def replay(mocker: MockerFixture, *, game: type[Scene], path: Path) -> tuple[object, Any]:
    """Replay a recording headless through the real engine.

    Returns:
        The exit status and the game the replay built.
    """
    engine = build_engine(
        mocker, game=game, extra_arguments=('--replay-trace', str(path), '--headless')
    )
    with pytest.raises(SystemExit) as exit_information:
        engine.start()
    return exit_information.value.code, engine.running_game.instance


def pin_an_unlisted_file(*, path: Path) -> None:
    """Make the recording pin a file no catalog lists, as a catalog upgrade leaves it."""

    def unlist(trace: dict[str, Any]) -> None:
        for entry in trace[FONTS_HEADER_FIELD]:
            if entry['font_id'] == FONT_ID:
                entry['sha256'] = UNLISTED_SHA256

    rewrite_recording(recording_path=path, change=unlist)


def font_entry(*, header: dict[str, Any]) -> dict[str, Any]:
    """Return the stand-in face's entry of a header's ``fonts``."""
    return next(entry for entry in header[FONTS_HEADER_FIELD] if entry['font_id'] == FONT_ID)


def vera_file() -> Path:
    """Return the file Vera, the fallback chain's last face, is drawn from (cached or bundled)."""
    return required(resolve_font_file(font_name='vera', game_package=None), what="Vera's file")


def declare_tile_channels() -> None:
    """Partition the mixer and declare one tile's channels, as an Arcade does at startup."""
    reserve_channels(
        live_pool=DEFAULT_LIVE_POOL,
        library_channels=DEFAULT_LIBRARY_CHANNELS,
        legacy_channels=LEGACY_CHANNELS,
    )
    reserve_inner_game_channels(games=1)


@pytest.mark.usefixtures('engine_run_environment')
class TestTheFontsHeader:
    """Each declared font is recorded as it resolved at the game's start."""

    @pytest.mark.draws_frames
    def test_a_font_on_disk_is_named_by_id_and_hash(
        self, game_package, cache_root, tmp_path, mocker
    ):
        cache_the_font(root=cache_root)

        header = record(mocker, game=game_package.FontReplayGame, path=tmp_path / 'run.jsonl.gz')

        fixture_sha256 = hebrew_fixture_file().sha256
        # --font-name defaults to Vera, a catalog id, so every game declares it too
        assert header[FONTS_HEADER_FIELD] == [
            {'font_id': FONT_ID, 'sha256': fixture_sha256, 'fallback_id': None},
            {'font_id': 'vera', 'sha256': VERA_SHA256, 'fallback_id': None},
        ]

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_WORDS)
    def test_a_font_not_on_disk_is_named_by_the_fallback_face_that_drew_it(
        self, game_package, cache_root, tmp_path, mocker
    ):
        header = record(
            mocker,
            game=game_package.FontReplayGame,
            path=tmp_path / 'run.jsonl.gz',
            extra_arguments=('--missing-fonts', 'fallback'),
        )

        assert header[FONTS_HEADER_FIELD][0] == {
            'font_id': FONT_ID,
            'sha256': None,
            'fallback_id': 'vera',
        }
        # Each entry is a FontRecord as written
        assert [FontRecord.model_validate(entry) for entry in header[FONTS_HEADER_FIELD]]


@pytest.mark.usefixtures('engine_run_environment')
class TestTheReplayPinsTheFonts:
    """A replay draws what its recording drew, or refuses before any frame."""

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_WORDS)
    def test_a_fallback_recorded_is_drawn_even_after_the_font_is_cached(
        self, game_package, cache_root, tmp_path, mocker, no_connection
    ):
        path = tmp_path / 'run.jsonl.gz'
        game = game_package.FontReplayGame
        record(mocker, game=game, path=path, extra_arguments=('--missing-fonts', 'fallback'))
        cached = cache_the_font(root=cache_root)

        exit_status, replayed = replay(mocker, game=game, path=path)

        assert exit_status == ExitCode.SUCCESS
        assert replayed.font_file == vera_file()
        assert replayed.line_pixels == game_package.drawn_line(vera_file())
        # The cached face draws otherwise, so the comparison can tell the two apart
        assert game_package.drawn_line(cached) != game_package.drawn_line(vera_file())
        no_connection.assert_not_called()

    @pytest.mark.draws_frames
    def test_a_recorded_file_is_drawn_from_the_cache(
        self, game_package, cache_root, tmp_path, mocker, no_connection
    ):
        path = tmp_path / 'run.jsonl.gz'
        game = game_package.FontReplayGame
        cached = cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)

        exit_status, replayed = replay(mocker, game=game, path=path)

        assert exit_status == ExitCode.SUCCESS
        assert replayed.font_file == cached
        assert replayed.line_pixels == game_package.drawn_line(cached)
        no_connection.assert_not_called()

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_recorded_file_not_on_disk_refuses_before_any_frame_naming_the_fix(
        self, game_package, cache_root, mocker, no_connection, caplog
    ):
        path = cache_root.parent / 'run.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        shutil.rmtree(cache_root)
        frame_starts = mocker.spy(game, 'dt_tick')

        with (
            caplog.at_level(logging.ERROR, logger='game.engine'),
            pytest.raises(SystemExit) as exit_information,
        ):
            build_engine(
                mocker, game=game, extra_arguments=('--replay-trace', str(path), '--headless')
            )

        assert exit_information.value.code == ExitCode.UNUSABLE_INPUT
        refusal = next(
            record.getMessage()
            for record in caplog.records
            if 'Cannot replay' in record.getMessage()
        )
        assert repr(FONT_ID) in refusal
        assert 'font-cache-fill' in refusal
        frame_starts.assert_not_called()
        no_connection.assert_not_called()
        # Nothing of the face was fetched (Vera's bundled file may be copied into the cache)
        assert not (cache_root / FONTS_FOLDER / FONT_ID).exists()

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_WORDS)
    def test_a_recording_without_fonts_pins_nothing_and_replays_as_before(
        self, game_package, cache_root, tmp_path, mocker
    ):
        path = tmp_path / 'run.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        rewrite_recording(recording_path=path, change=lambda trace: trace.pop(FONTS_HEADER_FIELD))
        # A pin would refuse this replay: the font recorded is gone
        shutil.rmtree(cache_root)

        exit_status, replayed = replay(mocker, game=game, path=path)

        assert exit_status == ExitCode.SUCCESS
        assert default_context().value(slot=PINNED_FONTS_SLOT) == {}
        # Drawn as the font manager serves it now: the fallback chain's Vera
        assert replayed.font_file == vera_file()


@pytest.mark.usefixtures('game_package', 'cache_root')
class TestTheRefusalNamesTheFixForItsCause:
    """Each cause of a refusal names the fix that works for it (review I1)."""

    def test_a_listed_file_not_on_disk_names_the_fill(self):
        header = {
            FONTS_HEADER_FIELD: [
                {'font_id': FONT_ID, 'sha256': hebrew_fixture_file().sha256, 'fallback_id': None}
            ]
        }

        refusal = required(
            font_record_refusal(header=header, game_package=PACKAGE_NAME), what='a refusal'
        )

        assert repr(FONT_ID) in refusal
        assert 'font-cache-fill' in refusal
        assert REBASELINE_REMEDY not in refusal

    def test_a_file_no_catalog_lists_names_the_rebaseline(self):
        header = {
            FONTS_HEADER_FIELD: [
                {'font_id': FONT_ID, 'sha256': UNLISTED_SHA256, 'fallback_id': None}
            ]
        }

        refusal = required(
            font_record_refusal(header=header, game_package=PACKAGE_NAME), what='a refusal'
        )

        assert repr(FONT_ID) in refusal
        assert REBASELINE_REMEDY in refusal
        assert 'font-cache-fill' not in refusal

    def test_a_fallback_face_not_on_disk_names_the_fill(self):
        header = {FONTS_HEADER_FIELD: [{'font_id': 'vera', 'sha256': None, 'fallback_id': FONT_ID}]}

        refusal = required(
            font_record_refusal(header=header, game_package=PACKAGE_NAME), what='a refusal'
        )

        assert repr(FONT_ID) in refusal
        assert 'font-cache-fill' in refusal
        assert REBASELINE_REMEDY not in refusal

    def test_two_causes_name_both_fixes(self):
        header = {
            FONTS_HEADER_FIELD: [
                {'font_id': FONT_ID, 'sha256': UNLISTED_SHA256, 'fallback_id': None},
                {'font_id': 'vera', 'sha256': None, 'fallback_id': FONT_ID},
            ]
        }

        refusal = required(
            font_record_refusal(header=header, game_package=PACKAGE_NAME), what='a refusal'
        )

        assert REBASELINE_REMEDY in refusal
        assert 'font-cache-fill' in refusal


@pytest.mark.usefixtures('engine_run_environment')
class TestARebaselineResolvesAnUnobtainableFontAgain:
    """Under --rebaseline only a pin no catalog lists any more is drawn with today's file (owner).

    A listed file or face that is only not on disk refuses the rebaseline, as a plain replay, and
    so does a declared font resolved afresh whose file is not on disk (no fallback face in NEW by
    accident). A pin the game no longer declares is dropped, never resolved.
    """

    @staticmethod
    def rebaseline(
        mocker: MockerFixture, *, game: type[Scene], path: Path, destination: Path
    ) -> object:
        """Rebaseline a recording headless through the real engine.

        Returns:
            The exit status.
        """
        engine = build_engine(
            mocker,
            game=game,
            extra_arguments=(
                '--replay-trace',
                str(path),
                '--rebaseline',
                str(destination),
                '--headless',
            ),
        )
        with pytest.raises(SystemExit) as exit_information:
            engine.start()
        return exit_information.value.code

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.replay', REDRAWN_WORDS)
    def test_an_unlisted_file_is_drawn_with_todays_and_new_records_it(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        pin_an_unlisted_file(path=path)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        exit_status = self.rebaseline(mocker, game=game, path=path, destination=destination)

        assert exit_status == ExitCode.SUCCESS
        warnings = [
            record.getMessage() for record in caplog.records if REDRAWN_WORDS in record.getMessage()
        ]
        # One WARNING per redrawn font
        assert len(warnings) == 1
        warning = warnings[0]
        assert repr(FONT_ID) in warning
        assert UNLISTED_SHA256[:16] in warning
        assert hebrew_fixture_file().sha256[:16] in warning
        new_header = read_trace_result(path=destination).trace
        assert font_entry(header=new_header) == {
            'font_id': FONT_ID,
            'sha256': hebrew_fixture_file().sha256,
            'fallback_id': None,
        }

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.replay', REDRAWN_WORDS)
    def test_a_fallback_face_no_catalog_holds_is_drawn_with_todays_file(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)

        def fallen_to_a_lost_face(trace: dict[str, Any]) -> None:
            entry = font_entry(header=trace)
            entry['sha256'], entry['fallback_id'] = None, 'retired-face'

        rewrite_recording(recording_path=path, change=fallen_to_a_lost_face)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        exit_status = self.rebaseline(mocker, game=game, path=path, destination=destination)

        assert exit_status == ExitCode.SUCCESS
        warnings = [
            record.getMessage() for record in caplog.records if REDRAWN_WORDS in record.getMessage()
        ]
        assert len(warnings) == 1
        warning = warnings[0]
        assert "the fallback face 'retired-face'" in warning
        assert hebrew_fixture_file().sha256[:16] in warning
        new_header = read_trace_result(path=destination).trace
        assert font_entry(header=new_header)['sha256'] == hebrew_fixture_file().sha256

    @staticmethod
    def refusal_of_rebaseline(
        mocker: MockerFixture,
        caplog: pytest.LogCaptureFixture,
        *,
        game: type[Scene],
        path: Path,
        destination: Path,
    ) -> str:
        """Rebaseline a recording the engine refuses, before any frame.

        Returns:
            The refusal (the engine's ``Cannot replay`` line), after checking the exit status.
        """
        with (
            caplog.at_level(logging.ERROR, logger='game.engine'),
            pytest.raises(SystemExit) as exit_information,
        ):
            build_engine(
                mocker,
                game=game,
                extra_arguments=(
                    '--replay-trace',
                    str(path),
                    '--rebaseline',
                    str(destination),
                    '--headless',
                ),
            )
        assert exit_information.value.code == ExitCode.UNUSABLE_INPUT
        return next(
            record.getMessage()
            for record in caplog.records
            if 'Cannot replay' in record.getMessage()
        )

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_an_unlisted_file_whose_new_file_is_not_on_disk_refuses_naming_the_fill(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        """Today's answer must be a file: NEW never pins a fallback face by accident (N2)."""
        caplog.set_level('WARNING', logger='game.replay')
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        pin_an_unlisted_file(path=path)
        # A catalog bump of a download-only face, rebaselined before font-cache-fill
        shutil.rmtree(cache_root)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        refusal = self.refusal_of_rebaseline(
            mocker, caplog, game=game, path=path, destination=destination
        )

        assert repr(FONT_ID) in refusal
        assert 'font-cache-fill' in refusal
        assert REBASELINE_REMEDY not in refusal
        assert not destination.exists()
        assert not any(REDRAWN_WORDS in record.getMessage() for record in caplog.records)

    @pytest.mark.usefixtures('game_package', 'cache_root')
    def test_a_declared_font_whose_file_cannot_be_used_refuses_naming_the_fill(self, mocker):
        """An altered or unreadable file today would draw a fallback into NEW, so it refuses."""
        mocker.patch(
            'glitchygames.replay.driver.resolve_font',
            side_effect=CorruptBundledFontError('stand-in: altered bundled file'),
        )

        with pytest.raises(ReplayRefusedError) as refusal:
            pin_recorded_fonts(
                header={}, game_package=PACKAGE_NAME, game_font_ids=('vera',), is_rebaseline=True
            )

        assert "'vera'" in str(refusal.value)
        assert 'font-cache-fill' in str(refusal.value)

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_fallback_face_not_on_disk_still_refuses_naming_the_fill(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        """A recorded fallback face a catalog lists can be had (font-cache-fill), so it refuses."""
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)

        def vera_fell_to_the_stand_in(trace: dict[str, Any]) -> None:
            entry = next(entry for entry in trace[FONTS_HEADER_FIELD] if entry['font_id'] == 'vera')
            entry['sha256'], entry['fallback_id'] = None, FONT_ID

        rewrite_recording(recording_path=path, change=vera_fell_to_the_stand_in)
        shutil.rmtree(cache_root)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        refusal = self.refusal_of_rebaseline(
            mocker, caplog, game=game, path=path, destination=destination
        )

        assert "'vera'" in refusal
        assert 'font-cache-fill' in refusal
        assert REBASELINE_REMEDY not in refusal
        assert not destination.exists()

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.replay', DROPPED_WORDS)
    def test_a_pin_no_catalog_holds_that_the_game_no_longer_declares_is_dropped(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        """A face a catalog upgrade removed, that the game stopped declaring: no crash (N1)."""
        caplog.set_level('WARNING', logger='game.replay')
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)

        def pin_a_retired_face(trace: dict[str, Any]) -> None:
            trace[FONTS_HEADER_FIELD].append({
                'font_id': RETIRED_FONT_ID,
                'sha256': UNLISTED_SHA256,
                'fallback_id': None,
            })

        rewrite_recording(recording_path=path, change=pin_a_retired_face)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        exit_status = self.rebaseline(mocker, game=game, path=path, destination=destination)

        assert exit_status == ExitCode.SUCCESS
        warnings = [
            record.getMessage() for record in caplog.records if DROPPED_WORDS in record.getMessage()
        ]
        assert len(warnings) == 1
        warning = warnings[0]
        assert repr(RETIRED_FONT_ID) in warning
        assert UNLISTED_SHA256[:16] in warning
        assert 'no catalog' in warning
        assert not any(REDRAWN_WORDS in record.getMessage() for record in caplog.records)
        new_header = read_trace_result(path=destination).trace
        assert RETIRED_FONT_ID not in {entry['font_id'] for entry in new_header[FONTS_HEADER_FIELD]}

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_listed_file_not_on_disk_still_refuses_naming_the_fill(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        """The file is obtainable (font-cache-fill): redrawing it would hide a fallback in NEW."""
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        shutil.rmtree(cache_root)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        with (
            caplog.at_level(logging.ERROR, logger='game.engine'),
            pytest.raises(SystemExit) as exit_information,
        ):
            build_engine(
                mocker,
                game=game,
                extra_arguments=(
                    '--replay-trace',
                    str(path),
                    '--rebaseline',
                    str(destination),
                    '--headless',
                ),
            )

        assert exit_information.value.code == ExitCode.UNUSABLE_INPUT
        refusal = next(
            record.getMessage()
            for record in caplog.records
            if 'Cannot replay' in record.getMessage()
        )
        assert repr(FONT_ID) in refusal
        assert 'font-cache-fill' in refusal
        assert REBASELINE_REMEDY not in refusal
        assert not destination.exists()

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    def test_a_plain_replay_of_it_still_refuses_naming_the_rebaseline(
        self, game_package, cache_root, tmp_path, mocker, caplog
    ):
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        pin_an_unlisted_file(path=path)

        with (
            caplog.at_level(logging.ERROR, logger='game.engine'),
            pytest.raises(SystemExit) as exit_information,
        ):
            build_engine(
                mocker, game=game, extra_arguments=('--replay-trace', str(path), '--headless')
            )

        assert exit_information.value.code == ExitCode.UNUSABLE_INPUT
        refusal = next(
            record.getMessage()
            for record in caplog.records
            if 'Cannot replay' in record.getMessage()
        )
        assert REBASELINE_REMEDY in refusal

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_WORDS)
    def test_a_pin_that_can_be_had_is_kept_as_recorded(
        self, game_package, cache_root, tmp_path, mocker
    ):
        """NEW's fonts are this run's: a pinned fallback stays the fallback, though now cached."""
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        record(mocker, game=game, path=path, extra_arguments=('--missing-fonts', 'fallback'))
        cache_the_font(root=cache_root)
        destination = tmp_path / 'rebaselined.jsonl.gz'

        exit_status = self.rebaseline(mocker, game=game, path=path, destination=destination)

        assert exit_status == ExitCode.SUCCESS
        new_header = read_trace_result(path=destination).trace
        assert font_entry(header=new_header) == {
            'font_id': FONT_ID,
            'sha256': None,
            'fallback_id': 'vera',
        }

    @pytest.mark.draws_frames
    def test_a_recording_without_fonts_gets_them_fresh(
        self, game_package, cache_root, tmp_path, mocker
    ):
        """NEW's fonts are written from what resolved, never copied from OLD."""
        path = tmp_path / 'golden.jsonl.gz'
        game = game_package.FontReplayGame
        cache_the_font(root=cache_root)
        record(mocker, game=game, path=path)
        rewrite_recording(recording_path=path, change=lambda trace: trace.pop(FONTS_HEADER_FIELD))
        destination = tmp_path / 'rebaselined.jsonl.gz'

        exit_status = self.rebaseline(mocker, game=game, path=path, destination=destination)

        assert exit_status == ExitCode.SUCCESS
        new_header = read_trace_result(path=destination).trace
        assert font_entry(header=new_header)['sha256'] == hebrew_fixture_file().sha256


@pytest.mark.usefixtures('engine_run_environment')
class TestAnArcadeTile:
    """A tile's replay pins its fonts in its own context, and refuses as a replay does."""

    @staticmethod
    def tile(*, game_package: types.ModuleType, path: Path, mocker: MockerFixture) -> InnerGame:
        """Replay the recording in a tile (an inner game), the stand-in's ``main`` its command."""
        mocker.patch(
            'glitchygames.inner_game.game_entry_point',
            return_value=types.SimpleNamespace(load=lambda: game_package.main),
        )
        declare_tile_channels()
        return InnerGame.replay(command=COMMAND_NAME, path=path, name='tile', size=(320, 240))

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_WORDS)
    def test_the_pins_are_the_tiles_alone(self, game_package, cache_root, tmp_path, mocker):
        path = tmp_path / 'run.jsonl.gz'
        record(
            mocker,
            game=game_package.FontReplayGame,
            path=path,
            extra_arguments=('--missing-fonts', 'fallback'),
        )
        cache_the_font(root=cache_root)

        tile = self.tile(game_package=game_package, path=path, mocker=mocker)
        while tile.step():
            pass
        outcome = tile.finish()

        assert outcome.state == InnerGameState.ENDED
        assert outcome.diverged is False
        pins = tile.context.value(slot=PINNED_FONTS_SLOT)
        assert pins[FONT_ID].fallback_id == 'vera'
        assert tile.context.value(slot=RESOLVED_FONT_PATHS_SLOT)[FONT_ID, PACKAGE_NAME] == (
            vera_file()
        )
        assert default_context().value(slot=PINNED_FONTS_SLOT) == {}

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
    @pytest.mark.expected_log('ERROR', 'game.inner_game', 'UNUSABLE_INPUT')
    def test_a_recorded_file_not_on_disk_fails_the_tile(
        self, game_package, cache_root, tmp_path, mocker, no_connection
    ):
        path = tmp_path / 'run.jsonl.gz'
        cache_the_font(root=cache_root)
        record(mocker, game=game_package.FontReplayGame, path=path)
        shutil.rmtree(cache_root)

        tile = self.tile(game_package=game_package, path=path, mocker=mocker)

        assert tile.outcome.state == InnerGameState.FAILED
        assert 'UNUSABLE_INPUT' in required(tile.outcome.error, what='the failure')
        assert tile.outcome.frames_run == 0
        assert not (cache_root / FONTS_FOLDER / FONT_ID).exists()
        no_connection.assert_not_called()
        assert default_context().value(slot=PINNED_FONTS_SLOT) == {}


class TestRecordedFonts:
    """A header's ``fonts`` is read as font records, or the header is malformed."""

    def test_a_header_without_fonts_holds_none(self):
        assert recorded_fonts(header={}) == ()
        assert font_record_refusal(header={}, game_package=None) is None

    def test_the_records_are_read_in_order(self):
        entries = [
            {'font_id': 'verabd', 'sha256': None, 'fallback_id': 'vera'},
            {'font_id': 'vera', 'sha256': VERA_SHA256, 'fallback_id': None},
        ]

        records = recorded_fonts(header={FONTS_HEADER_FIELD: entries})

        assert [record.model_dump(mode='json') for record in records] == entries

    @pytest.mark.parametrize(
        'fonts',
        [
            {'font_id': 'vera'},
            [{'font_id': 'vera', 'sha256': None, 'fallback_id': None}],
            ['vera'],
        ],
        ids=['not-a-list', 'neither-answer', 'not-a-record'],
    )
    def test_a_malformed_fonts_is_a_malformed_header(self, fonts):
        with pytest.raises(TraceFormatError, match=FONTS_HEADER_FIELD):
            recorded_fonts(header={FONTS_HEADER_FIELD: fonts})
