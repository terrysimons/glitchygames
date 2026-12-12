"""Tests for the wrapper's font loader (glitchygames/fonts/loader.py) and its loading screen.

The loader runs in the host before the game is built (glitchygames/host.py ``prepare_fonts``):
it fetches the declared fonts not on disk with a ``FontDownloadSession``, one slice per loader
frame between event pumps, and then the owner's decision 15 (``--missing-fonts``) decides whether
the game starts. Every download goes to the host doubles in tests/fonts/font_hosts.py, injected
as the session's client; time is a counter the test sets or the frames' own (the harness clock
does not advance), and no frame sleeps (the sleep is a stand-in that only counts).
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import contextlib
import functools
import hashlib
import importlib
import importlib.resources
import logging
import os
import shutil
import sys
import tomllib
import types
from collections.abc import Callable, Mapping, Sequence  # PromptDriver's fields, at run time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pygame
import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.checks import required
from glitchygames.crt_power_on import PowerOnOutcome
from glitchygames.engine import game_engine as game_engine_module
from glitchygames.engine.game_engine import (
    CONTROLLER_DEVICE_EVENTS,
    CURRENT_ENGINE_SLOT,
    JOYSTICK_DEVICE_EVENTS,
    DeviceFollowingPump,
)
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.events.game import GameEventManager
from glitchygames.exit_codes import ExitCode
from glitchygames.feature_flags import take_flag_options
from glitchygames.fonts import loader as loader_module
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    BundledSource,
    FontCatalog,
    FontEntry,
    FontFile,
    FontLicense,
    FontsourceSource,
    GithubSource,
    GithubZipSource,
    LicenseArtifact,
    UrlSource,
    download_url,
)
from glitchygames.fonts.download_client import install_download_client_installer
from glitchygames.fonts.downloads import (
    FONT_DOWNLOADS_VARIABLE,
    reason_font_downloads_are_off,
    reason_there_is_no_session,
)
from glitchygames.fonts.fetch import font_client
from glitchygames.fonts.fetch_results import FetchFailure
from glitchygames.fonts.font_cache import (
    FONT_CACHE_READ_ONLY_ROOT_VARIABLE,
    FONT_CACHE_ROOT_VARIABLE,
    FONTS_FOLDER,
)
from glitchygames.fonts.font_licenses import license_name
from glitchygames.fonts.font_manager import (
    RESOLVED_FONT_PATHS_SLOT,
    bundled_font_path,
    pygame_default_font_path,
    render_line,
)
from glitchygames.fonts.loader import (
    BYTES_PER_KILOBYTE,
    CANCELLED_REASON,
    CONSENT_FILE_NAME,
    CONSENT_NOT_ASKED_REASON,
    LOADER_FRAME_SECONDS,
    PLAYED_WITHOUT_REASON,
    ConsentAnswer,
    FontLoader,
    FontPlan,
    FontStart,
    FontStartOutcome,
    LoaderResult,
    MissingFontsPolicy,
    asks_before_downloading,
    completed_without_suspending,
    consent_needed,
    face_site,
    faces_never_to_ask,
    loading_screen_needed,
    missing_fonts_outcome,
    plan_declared_fonts,
    planned_download_bytes,
    player_can_answer,
    prepare_fonts,
    prepare_fonts_async,
    progress_line,
    remember_consent,
)
from glitchygames.fonts.loader import _session_for as session_for_the_decision
from glitchygames.fonts.loading_screen import (
    BACKGROUND_COLOR,
    BUNDLED_TERMS_NOTE,
    DETAIL_SIZE,
    DOWNLOAD_CHOICE_LABELS,
    DOWNLOAD_PROMPT_PAGED_TITLE,
    MARGIN,
    NEXT_PAGE_LABEL,
    PAGE_TURN_ANSWER_HOLD_SECONDS,
    PREVIOUS_PAGE_LABEL,
    REPORT_CUT_NOTE,
    SUBSTITUTE_LABEL,
    SUBSTITUTE_NOTE,
    TEXT_COLOR,
    WIDEST_PAGED_TITLE,
    LoadingScreen,
    core_font,
    download_list_lines,
    download_prompt_lines,
    fitted_report,
    font_character_lines,
    font_description_lines,
    font_summary_line,
    kilobytes,
    line_height,
    prompt_pages,
    wrapped,
)
from glitchygames.fonts.resolver import FontRequest, missing_fonts, resolve_font_file
from glitchygames.fonts.session import FetchProgress, FontDownloadSession
from glitchygames.input.devices import CONTROLLER_COUNT_CALL, JOYSTICK_COUNT_CALL, EnumerationAnswer
from glitchygames.input.stand_in_devices import StandInDeviceRegistry, stand_in_registry
from glitchygames.recording import DEVICE_ENUMERATION_FIELD, DEVICES_HEADER_FIELD
from glitchygames.replay.tools import golden_traces as golden_traces_module
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine
from glitchygames.sources import active_sources
from glitchygames.tracing import read_trace_result
from tests import demo_runs
from tests.fonts.font_fixtures import engine_catalog_with_only_an_altered_vera
from tests.fonts.font_hosts import FontHosts
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK
from tests.replay.replay_helpers import replay_through_engine

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

    from pytest_mock import MockerFixture

    from glitchygames.engine import GameEngine
    from glitchygames.fonts.loader import ConsentChoice, DownloadChoice, SubstituteChoice
    from glitchygames.scenes import Scene

CHUNK_SIZE = 1024
# Stand-in font files: their bytes need only be pinned, never parsed
FONT_CONTENT = bytes(range(256)) * 16
ONLY_CONTENT = bytes(reversed(range(256))) * 8
FRAME_LIMIT = 400
ENGINE_ARGUMENTS = ('--resolution', '320x240', '--log-level', 'warning', '--target-fps', '0')
COMMAND_NAME = 'font-loading-game'

FETCHED_ID = 'standin-fetched'
FETCH_ONLY_ID = 'standin-fetch-only'
FETCHED_SOURCE = FontsourceSource(
    kind='fontsource', font_id=FETCHED_ID, version='5.0.0', subset='latin', weight=400,
    style='normal',
)  # fmt: skip
FETCH_ONLY_SOURCE = GithubSource(
    kind='github', repository='example/standin-only', tag='v1.0', asset='StandinOnly-Regular.ttf'
)
FETCHED_URL = download_url(source=FETCHED_SOURCE, file_format='ttf')
FETCH_ONLY_URL = download_url(source=FETCH_ONLY_SOURCE, file_format='ttf')
FETCH_ONLY_TERMS = 'Free to use in games; redistribution forbidden'
FETCH_ONLY_LICENSE_PAGE = 'https://example.com/standin-only/terms'
# The fallback chain's one WARNING for the stand-in face (glitchygames/fonts/fallback.py)
SUBSTITUTED_FETCHED_WORDS = f"Font '{FETCHED_ID}' is unavailable ("


# An engine face on disk without a download (Vera's bold: decision 12, only Vera ships) whose id
# the game's catalog reuses
ENGINE_ID_REUSED = 'verabd'


def warning_messages_naming(*, caplog: pytest.LogCaptureFixture, font_id: str) -> list[str]:
    """List the WARNING-or-above messages of the font logger that name a face.

    Returns:
        Their messages, in order.
    """
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == 'game.fonts'
        and record.levelno >= logging.WARNING
        and repr(font_id) in record.getMessage()
    ]


@contextlib.contextmanager
def running_game(*, game: type[Scene]) -> Generator[None]:
    """Run a fresh engine context whose engine's game is ``game``, as the engine's start does.

    Only the engine's ``game`` is read by the font lookups (``current_game_package``).
    """
    with EngineContext(name='running-game').active():
        stand_in_engine = cast('GameEngine', types.SimpleNamespace(game=game))
        current_context().value(slot=CURRENT_ENGINE_SLOT).engine = stand_in_engine
        yield


def engine_id_reused_in_the_games_catalog(*, package: str) -> Path:
    """Give the stand-in game's downloadable face an engine face's id.

    Returns:
        Path: The game's catalog file.
    """
    catalog_file = Path(str(importlib.resources.files(package).joinpath('fonts/catalog.toml')))
    text = catalog_file.read_text(encoding='utf-8')
    catalog_file.write_text(
        text.replace(f'id = "{FETCHED_ID}"', f'id = "{ENGINE_ID_REUSED}"', 1), encoding='utf-8'
    )
    return catalog_file


def sha256_of(content: bytes) -> str:
    """Hash bytes as the catalog pins them."""
    return hashlib.sha256(content).hexdigest()


GAME_CATALOG_TEXT = f"""
[[font]]
id = "{FETCHED_ID}"
family = "Stand-in Fetched Sans"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["readable"]
scripts = ["Latn"]

[font.license]
spdx = "OFL-1.1"
text = "OFL.txt"

[[font.files]]
format = "ttf"
sha256 = "{sha256_of(FONT_CONTENT)}"
bytes = {len(FONT_CONTENT)}

[[font.files.sources]]
kind = "fontsource"
font_id = "{FETCHED_ID}"
version = "5.0.0"
subset = "latin"
weight = 400
style = "normal"

[[font]]
id = "{FETCH_ONLY_ID}"
family = "Stand-in Only"
designer = "Stand-in Designer"
description = "A stand-in face for the tests."
weight = 400
italic = false
kinds = ["display"]
scripts = ["Latn"]
fetch_only = true

[font.license]
spdx = "LicenseRef-Standin-Only"
text = "{FETCH_ONLY_LICENSE_PAGE}"
review = "{FETCH_ONLY_TERMS}"

[[font.files]]
format = "ttf"
sha256 = "{sha256_of(ONLY_CONTENT)}"
bytes = {len(ONLY_CONTENT)}

[[font.files.sources]]
kind = "github"
repository = "example/standin-only"
tag = "v1.0"
asset = "StandinOnly-Regular.ttf"
"""

GAME_MODULE_TEXT = f'''"""A stand-in game declaring a font its own catalog holds."""

from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.scenes import Scene


class FontLoadingGame(Scene):
    """Notes the file its declared font resolves to when built, and quits in its first frame."""

    NAME = 'FontLoadingGame'
    VERSION = '1.0'
    FONTS = ('{FETCHED_ID}',)

    def __init__(self, options=None, groups=None):
        """Resolve the declared font as the game's own text would."""
        super().__init__(options=options, groups=groups)
        self.font_file_at_build = bundled_font_path(font_name=self.FONTS[0]) if self.FONTS else None

    def dt_tick(self, dt):
        """Quit in the first frame."""
        super().dt_tick(dt)
        self.scene_manager.quit()
'''


# --- the stand-in game, its catalog and the hosts


@pytest.fixture
def loading_game_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Make a stand-in game package with a font catalog and a game module, importable.

    Yields:
        str: The package name.
    """
    name = 'standin_font_loading_game'
    package = tmp_path / 'packages' / name
    (package / 'fonts').mkdir(parents=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    (package / 'game.py').write_text(GAME_MODULE_TEXT, encoding='utf-8')
    (package / 'fonts' / 'catalog.toml').write_text(GAME_CATALOG_TEXT, encoding='utf-8')
    shutil.copy(ENGINE_CATALOG_PATH.parent / 'bitstream_vera' / 'COPYRIGHT.TXT', package / 'fonts')
    monkeypatch.syspath_prepend(str(tmp_path / 'packages'))
    yield name
    for module_name in (f'{name}.game', name):
        sys.modules.pop(module_name, None)


def loading_game(*, package: str, fonts: tuple[str, ...] = (FETCHED_ID,)) -> type[Scene]:
    """Return the stand-in game's scene class, declaring ``fonts``.

    Returns:
        A subclass in the stand-in package's module, so its package is the stand-in's.
    """
    base = importlib.import_module(f'{package}.game').FontLoadingGame
    return type('FontLoadingGame', (base,), {'FONTS': fonts, '__module__': base.__module__})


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
def hosts(mocker: MockerFixture) -> FontHosts:
    """Serve both stand-in faces, and make every session's client talk to these doubles.

    Returns:
        FontHosts: The doubles.
    """
    font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
    font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
    font_hosts.serve_github_asset(url=FETCH_ONLY_URL, content=ONLY_CONTENT)
    mocker.patch(
        'glitchygames.fonts.session.font_client',
        side_effect=lambda: font_client(transport=font_hosts.transport()),
    )
    return font_hosts


@pytest.fixture
def gate_open(mocker: MockerFixture) -> None:
    """Open the download gate for a test with no engine running (the gate asks a run).

    Both modules that ask it read it by name, so both are given the same answer.
    """
    mocker.patch('glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=None)


@pytest.fixture
def downloads_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lift the harness's ``never``: the gate then asks the run (a test's hosts are doubles)."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)


def cached_files(*, root: Path) -> list[Path]:
    """List every file under the cache root.

    Returns:
        list[Path]: The files, sorted.
    """
    return sorted(path for path in root.rglob('*') if path.is_file()) if root.exists() else []


# A consent file a read must survive: an interrupted write's half, a file that is not TOML, and
# TOML whose key holds a string (iterated, it would be its characters)
DAMAGED_CONSENT = ('truncated', 'malformed', 'wrong-type')
UNREADABLE_CONSENT_WORDS = 'Font consent file'


def damaged_consent_file(*, root: Path, damage: str) -> Path:
    """Store a real "never ask" answer, then damage the file the loader wrote.

    Returns:
        Path: The damaged file (wherever the loader keeps it).
    """
    remember_consent(
        answers=(ConsentAnswer(face_id=FETCH_ONLY_ID, choice='never_ask'),),
        stored=faces_never_to_ask(),
    )
    (path,) = cached_files(root=root)
    written = path.read_text(encoding='utf-8')
    damaged = {
        'truncated': written[: len(written) // 2],
        'malformed': 'never_ask = [[[\n',
        'wrong-type': f'never_ask = "{FETCH_ONLY_ID}"\n',
    }[damage]
    path.write_text(damaged, encoding='utf-8')
    return path


# --- the loader's unit doubles


class SetCounter:
    """A seconds counter that moves on by a fixed step per read (0: it stays where it is)."""

    def __init__(self, *, step_per_read: float = 0.0) -> None:
        """Start at zero."""
        self.seconds = 0.0
        self.step_per_read = step_per_read

    def __call__(self) -> float:
        read = self.seconds
        self.seconds += self.step_per_read
        return read


class ScriptedEvents:
    """An event pump: each call returns the next scripted batch (then empty ones), counted."""

    def __init__(self, *, batches: Sequence[Sequence[pygame.event.Event]] = ()) -> None:
        """Hold the batches, in order."""
        self.batches = [list(batch) for batch in batches]
        self.pumps = 0

    def __call__(self) -> list[pygame.event.Event]:
        self.pumps += 1
        return self.batches.pop(0) if self.batches else []


class RecordedDraws:
    """A loader's ``draw``: keeps each progress it was given."""

    def __init__(self) -> None:
        """Start with nothing drawn."""
        self.progress: list[FetchProgress] = []

    def __call__(self, progress: FetchProgress) -> None:
        self.progress.append(progress)
        if len(self.progress) > FRAME_LIMIT:
            message = f'the loader was still going after {FRAME_LIMIT} frames'
            raise AssertionError(message)


def key_down(key: int) -> pygame.event.Event:
    """Make a key press."""
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode='', scancode=0)


def fetched_entry() -> FontEntry:
    """Make the stand-in redistributable face, as the game catalog states it."""
    return FontEntry(
        id=FETCHED_ID,
        family='Stand-in Fetched Sans',
        designer='Stand-in Designer',
        description='A stand-in face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'readable'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(spdx='OFL-1.1', text='OFL.txt'),
        files=(
            FontFile(
                format='ttf',
                sha256=sha256_of(FONT_CONTENT),
                bytes=len(FONT_CONTENT),
                sources=(FETCHED_SOURCE,),
            ),
        ),
    )


def fetch_only_entry() -> FontEntry:
    """Make the stand-in fetch-only face, as the game catalog states it."""
    return FontEntry(
        id=FETCH_ONLY_ID,
        family='Stand-in Only',
        designer='Stand-in Designer',
        description='A stand-in face for the tests.',
        weight=400,
        italic=False,
        kinds=frozenset({'display'}),
        scripts=frozenset({'Latn'}),
        license=FontLicense(
            spdx='LicenseRef-Standin-Only', text=FETCH_ONLY_LICENSE_PAGE, review=FETCH_ONLY_TERMS
        ),
        files=(
            FontFile(
                format='ttf',
                sha256=sha256_of(ONLY_CONTENT),
                bytes=len(ONLY_CONTENT),
                sources=(FETCH_ONLY_SOURCE,),
            ),
        ),
        fetch_only=True,
    )


def request_for(*, entry: FontEntry, tmp_path: Path) -> FontRequest:
    """Make the request a plan holds for a face's only file."""
    return FontRequest(
        catalog=FontCatalog(directory=tmp_path, fonts=(entry,)), entry=entry, file=entry.files[0]
    )


def unit_session(
    *, requests: Sequence[FontRequest], root: Path, hosts: FontHosts
) -> FontDownloadSession:
    """Make a session over the doubles whose every step is one loop iteration."""
    return FontDownloadSession(
        requests=requests,
        root=root,
        client_factory=lambda: font_client(transport=hosts.transport()),
        counter=SetCounter(step_per_read=1.0),
    )


def unit_loader(
    *, session: FontDownloadSession, events: ScriptedEvents, draws: RecordedDraws
) -> tuple[FontLoader, list[float]]:
    """Make a loader over a session, with frames that never sleep (the sleeps are kept).

    Returns:
        The loader, and every sleep it asked for.
    """
    sleeps: list[float] = []
    loader = FontLoader(
        session=session,
        pump_events=events,
        draw=draws,
        counter=SetCounter(),
        sleep=sleeps.append,
    )
    return loader, sleeps


# --- the option (decision 15)


class TestTheMissingFontsOption:
    """--missing-fonts is a game option: error (the default) or fallback."""

    @staticmethod
    def parse(*arguments: str) -> argparse.Namespace:
        """Parse arguments with the game options the engine adds.

        Returns:
            The parsed options.
        """
        return GameEventManager.args(argparse.ArgumentParser()).parse_args(list(arguments))

    def test_the_default_is_error(self):
        assert self.parse().missing_fonts == MissingFontsPolicy.ERROR.value

    @pytest.mark.parametrize('choice', [policy.value for policy in MissingFontsPolicy])
    def test_each_policy_parses(self, choice):
        assert MissingFontsPolicy(self.parse('--missing-fonts', choice).missing_fonts)

    def test_any_other_value_is_refused_naming_the_choices(self, capsys):
        with pytest.raises(SystemExit):
            self.parse('--missing-fonts', 'ignore')

        assert "choose from 'error', 'fallback'" in capsys.readouterr().err

    def test_a_replay_never_takes_the_recorded_value(self):
        """How a run treats a missing font at its start is the run's own: replay-local."""
        from glitchygames.replay.driver import REPLAY_LOCAL_OPTIONS

        assert 'missing_fonts' in REPLAY_LOCAL_OPTIONS


# --- the progress line and the screen


@pytest.mark.parametrize(
    ('progress', 'line'),
    [
        (
            FetchProgress(
                bytes_received=41 * 1024,
                bytes_needed=120 * 1024,
                fonts_done=2,
                fonts_needed=5,
                waiting=False,
            ),
            'Loading fonts: 2 of 5, 41 KB of 120 KB',
        ),
        # Received rounds down and needed rounds up: the line is full only when it is
        (
            FetchProgress(
                bytes_received=1023, bytes_needed=1025, fonts_done=0, fonts_needed=1, waiting=True
            ),
            'Loading fonts: 0 of 1, 0 KB of 2 KB',
        ),
        (
            FetchProgress(
                bytes_received=2048, bytes_needed=2048, fonts_done=1, fonts_needed=1, waiting=False
            ),
            'Loading fonts: 1 of 1, 2 KB of 2 KB',
        ),
    ],
)
def test_the_progress_line_names_fonts_and_kilobytes(progress, line):
    """Fonts done of needed, then kilobytes received of needed."""
    assert progress_line(progress=progress) == line


def screen_pixels(surface: pygame.Surface, area: pygame.Rect) -> set[tuple[int, ...]]:
    """Read the colors in an area of a surface.

    Returns:
        The distinct RGB colors there.
    """
    return {
        tuple(surface.get_at((x, y)))[:3]
        for x in range(area.left, area.right)
        for y in range(area.top, area.bottom)
    }


def band(surface: pygame.Surface, *, top_fraction: float, bottom_fraction: float) -> pygame.Rect:
    """Give a full-width band of a surface between two fractions of its height.

    Returns:
        The band.
    """
    top = int(surface.get_height() * top_fraction)
    bottom = int(surface.get_height() * bottom_fraction)
    return pygame.Rect(0, top, surface.get_width(), bottom - top)


WAITING = FetchProgress(
    bytes_received=0, bytes_needed=4096, fonts_done=0, fonts_needed=1, waiting=True
)
HALF_DONE = FetchProgress(
    bytes_received=2048, bytes_needed=4096, fonts_done=0, fonts_needed=1, waiting=False
)
FULL = FetchProgress(
    bytes_received=4096, bytes_needed=4096, fonts_done=1, fonts_needed=1, waiting=False
)


@pytest.mark.draws_frames
class TestTheLoadingScreen:
    """The screen: plain opaque background, a centered line, a note while waiting."""

    @pytest.fixture
    def screen(self) -> pygame.Surface:
        """Return the display the harness opened.

        Returns:
            pygame.Surface: The display surface.
        """
        return required(pygame.display.get_surface(), what='the harness display')

    def test_the_line_is_drawn_on_a_plain_background(self, screen):
        LoadingScreen(screen=screen).draw_progress(HALF_DONE)

        width, height = screen.get_size()
        for corner in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)):
            assert tuple(screen.get_at(corner))[:3] == BACKGROUND_COLOR
            assert screen.get_at(corner).a == 255
        middle = band(screen, top_fraction=0.4, bottom_fraction=0.6)
        assert screen_pixels(screen, middle) - {BACKGROUND_COLOR}

    def test_the_line_follows_the_progress(self, screen):
        loading_screen = LoadingScreen(screen=screen)
        middle = band(screen, top_fraction=0.4, bottom_fraction=0.6)

        loading_screen.draw_progress(HALF_DONE)
        half = pygame.image.tobytes(screen.subsurface(middle), 'RGB')
        loading_screen.draw_progress(FULL)
        full = pygame.image.tobytes(screen.subsurface(middle), 'RGB')

        assert half != full

    def test_a_note_is_drawn_only_while_waiting(self, screen):
        loading_screen = LoadingScreen(screen=screen)
        below = band(screen, top_fraction=0.6, bottom_fraction=0.8)

        loading_screen.draw_progress(WAITING)
        assert screen_pixels(screen, below) - {BACKGROUND_COLOR}
        loading_screen.draw_progress(HALF_DONE)
        assert screen_pixels(screen, below) == {BACKGROUND_COLOR}

    def test_the_report_stays_until_a_press_dismisses_it(self, screen):
        loading_screen = LoadingScreen(screen=screen)
        report = ('FontLoadingGame cannot start: a font is missing.', '  standin-fetched: gone')

        assert loading_screen.report_dismissed(report=report, events=()) is False
        assert screen_pixels(screen, band(screen, top_fraction=0.0, bottom_fraction=0.2)) - {
            BACKGROUND_COLOR
        }
        assert loading_screen.report_dismissed(report=report, events=(key_down(pygame.K_a),))
        click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(1, 1))
        assert loading_screen.report_dismissed(report=report, events=(click,))

    @pytest.mark.parametrize(
        ('key', 'choice'),
        [(pygame.K_d, 'download'), (pygame.K_p, 'plain'), (pygame.K_a, 'never_ask')],
    )
    def test_the_consent_prompt_is_answered_by_keys(self, screen, tmp_path, key, choice):
        loading_screen = LoadingScreen(screen=screen)
        request = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)

        assert loading_screen.consent_answer(request=request, events=()) is None
        assert screen_pixels(screen, band(screen, top_fraction=0.0, bottom_fraction=0.5)) - {
            BACKGROUND_COLOR
        }
        other_key = (key_down(pygame.K_SPACE),)
        assert loading_screen.consent_answer(request=request, events=other_key) is None
        assert loading_screen.consent_answer(request=request, events=(key_down(key),)) == choice

    def test_the_consent_prompt_is_answered_by_a_click_on_a_choice(self, screen, tmp_path):
        loading_screen = LoadingScreen(screen=screen)
        request = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)
        loading_screen.consent_answer(request=request, events=())

        for choice, area in loading_screen.choice_areas.items():
            click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=area.center)
            assert loading_screen.consent_answer(request=request, events=(click,)) == choice
        outside = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(0, 0))
        assert loading_screen.consent_answer(request=request, events=(outside,)) is None


def test_the_consent_prompt_names_the_face_its_site_and_terms(tmp_path):
    """The face, where it comes from, its license and the page stating its terms."""
    request = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)

    lines = LoadingScreen.consent_lines(request=request)

    text = '\n'.join(lines)
    assert 'Stand-in Only' in text
    assert 'github.com' in text
    assert FETCH_ONLY_LICENSE_PAGE in text
    assert 'LicenseRef-Standin-Only' in text


def test_the_consent_prompt_describes_the_face_as_the_browsers_prompt_does(tmp_path):
    """Owner 2026-12-07: the prompt shows the designer and the copyright line, one description."""
    entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path)
    request = request_for(entry=entry, tmp_path=tmp_path)

    lines = LoadingScreen.consent_lines(request=request)

    browser_request = request_for(
        entry=entry_with_a_copyright(entry=fetched_entry(), folder=tmp_path), tmp_path=tmp_path
    )
    for shared in font_character_lines(request=request):
        assert shared in lines
    for shared in font_character_lines(request=browser_request):
        assert shared in font_description_lines(request=browser_request)
    assert f'by Stand-in Designer, {VERA_COPYRIGHT_LINE_START}' in '\n'.join(lines)


@pytest.mark.draws_frames
def test_the_consent_prompt_draws_the_designer_and_copyright_lines_and_keeps_the_choices(
    tmp_path,
):
    """Read the screen: the credit line is on it, and every choice row is inside the window."""
    pygame.display.set_mode((640, 480))
    screen = required(pygame.display.get_surface(), what='the harness display')
    entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path)
    request = request_for(entry=entry, tmp_path=tmp_path)
    loading_screen = LoadingScreen(screen=screen)
    loading_screen.consent_answer(request=request, events=())

    credit = font_character_lines(request=request)[-1]
    font = core_font(size=DETAIL_SIZE)
    expected = render_line(
        font=font,
        text=wrapped(font=font, text=credit, width=screen.get_width() - 2 * MARGIN)[0],
        color=TEXT_COLOR,
    )
    width, height = expected.get_size()
    on_background = pygame.Surface((width, height))
    on_background.fill(BACKGROUND_COLOR)
    on_background.blit(expected, (0, 0))
    expected_bytes = pygame.image.tobytes(on_background, 'RGB')
    drawn_rows = [
        row
        for row in range(screen.get_height() - height)
        if pygame.image.tobytes(screen.subsurface((MARGIN, row, width, height)).convert(), 'RGB')
        == expected_bytes
    ]
    assert drawn_rows, 'the credit line (designer and copyright) is not drawn on the prompt'
    for area in loading_screen.choice_areas.values():
        assert area.bottom <= screen.get_height()


def test_the_consent_prompt_shows_players_no_review_note_and_no_catalog_path(tmp_path):
    """The owner's review note is internal; a license kept beside the catalog is no address."""
    entry = fetch_only_entry().model_copy(
        update={
            'license': FontLicense(
                spdx='LicenseRef-Standin-Only', text='standin_only/LICENSE.txt',
                review=FETCH_ONLY_TERMS,
            )
        }
    )  # fmt: skip
    request = request_for(entry=entry, tmp_path=tmp_path)

    text = '\n'.join(LoadingScreen.consent_lines(request=request))

    assert FETCH_ONLY_TERMS not in text
    assert 'LICENSE.txt' not in text
    assert 'standin_only' not in text
    assert 'LicenseRef-Standin-Only' in text


def test_a_long_line_is_wrapped_at_spaces_and_a_long_word_kept_whole():
    """The report and the prompt fit the window; a URL wider than it stays on one line."""
    font = core_font(size=12)
    word_width = font.size('word')[0]

    assert wrapped(font=font, text='word word word', width=word_width) == ['word'] * 3
    assert wrapped(font=font, text='a https://example.com/long', width=word_width) == [
        'a',
        'https://example.com/long',
    ]
    assert wrapped(font=font, text='', width=word_width) == ['']


def test_a_faces_site_is_its_first_remote_sources_host(tmp_path):
    """Bundled sources are passed over; a file with none remote names no site."""
    bundled = BundledSource(kind='bundled', path='Standin.ttf')
    file = fetched_entry().files[0].model_copy(update={'sources': (bundled, FETCHED_SOURCE)})
    entry = fetched_entry().model_copy(update={'files': (file,)})

    assert face_site(request=request_for(entry=entry, tmp_path=tmp_path)) == 'cdn.jsdelivr.net'
    only_bundled = entry.model_copy(
        update={'files': (file.model_copy(update={'sources': (bundled,)}),)}
    )
    with pytest.raises(ValueError, match='no remote source'):
        face_site(request=request_for(entry=only_bundled, tmp_path=tmp_path))


def test_the_prompt_states_the_first_source_the_platform_can_read(tmp_path, monkeypatch):
    """A release zip on github.com first, a raw file second: a page reads only the second.

    So in the browser the prompt states the raw file's size and host, not the zip's; the
    desktop, which reads both, states the zip's.
    """
    release_zip = GithubZipSource(
        kind='github-zip',
        repository='example/standin',
        tag='v1',
        asset='Standin.zip',
        member='Standin.ttf',
        asset_sha256='2' * 64,
        asset_bytes=50 * BYTES_PER_KILOBYTE,
    )
    raw = UrlSource(
        kind='url', url='https://raw.githubusercontent.com/example/standin/v1/Standin.ttf'
    )
    file = fetched_entry().files[0].model_copy(update={'sources': (release_zip, raw)})
    request = request_for(
        entry=fetched_entry().model_copy(update={'files': (file,)}), tmp_path=tmp_path
    )

    assert planned_download_bytes(request=request) == 50 * BYTES_PER_KILOBYTE
    assert face_site(request=request) == 'github.com'
    monkeypatch.setattr(sys, 'platform', 'emscripten')
    assert planned_download_bytes(request=request) == len(FONT_CONTENT)
    assert face_site(request=request) == 'raw.githubusercontent.com'


# --- the loader itself


class TestFontLoader:
    """Each loader frame pumps events, steps the session, then draws the progress."""

    def test_it_runs_until_the_session_is_done_and_ends_full(self, tmp_path):
        font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
        font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=font_hosts,
        )
        events, draws = ScriptedEvents(), RecordedDraws()
        loader, sleeps = unit_loader(session=session, events=events, draws=draws)

        result = loader.run()

        assert result == LoaderResult(completed=True, skipped=False, quit=False, unavailable=())
        assert events.pumps == len(draws.progress) == len(sleeps) + 1
        received = [progress.bytes_received for progress in draws.progress]
        assert received == sorted(received)
        assert received[0] < draws.progress[0].bytes_needed
        assert draws.progress[-1].bytes_received == draws.progress[-1].bytes_needed
        assert draws.progress[-1].fonts_done == draws.progress[-1].fonts_needed == 1
        assert all(0.0 <= seconds <= LOADER_FRAME_SECONDS for seconds in sleeps)
        assert [path.read_bytes() for path in cached_files(root=tmp_path / 'cache')] == [
            FONT_CONTENT
        ]

    def test_a_failed_fetch_ends_completed_naming_the_font(self, tmp_path):
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=FontHosts(chunk_size=CHUNK_SIZE),
        )
        loader, _ = unit_loader(session=session, events=ScriptedEvents(), draws=RecordedDraws())

        result = loader.run()

        assert result.completed
        (failure,) = result.unavailable
        assert failure.font_id == FETCHED_ID
        assert '404' in failure.reasons[0]

    @pytest.mark.parametrize(
        ('event', 'expected'),
        [
            (key_down(pygame.K_ESCAPE), LoaderResult(completed=False, skipped=True, quit=False)),
            (
                pygame.event.Event(pygame.QUIT),
                LoaderResult(completed=False, skipped=False, quit=True),
            ),
        ],
        ids=['esc-cancels', 'quit-quits'],
    )
    def test_esc_or_a_quit_ends_it_and_the_unfinished_download_leaves_nothing(
        self, tmp_path, event, expected
    ):
        font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
        font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
        font_hosts.pace_bodies()
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=font_hosts,
        )
        events = ScriptedEvents(batches=(*([],) * 9, [event]))
        loader, _ = unit_loader(session=session, events=events, draws=RecordedDraws())

        result = loader.run()

        assert result == expected
        assert events.pumps == 10
        assert font_hosts.requested == [FETCHED_URL]
        assert cached_files(root=tmp_path / 'cache') == []
        session.step(1.0)
        assert session.done is False

    def test_other_keys_neither_cancel_nor_reach_anything(self, tmp_path):
        font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
        font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=font_hosts,
        )
        events = ScriptedEvents(batches=([key_down(pygame.K_SPACE)], [key_down(pygame.K_a)]))
        loader, _ = unit_loader(session=session, events=events, draws=RecordedDraws())

        assert loader.run().completed

    def test_the_default_frames_pace_through_the_clock_module(self, tmp_path, mocker):
        """No sleep given: glitchygames/clock.py's raw sleep and counter, looked up when run."""
        sleep = mocker.patch('glitchygames.clock.raw_sleep')
        counter = mocker.patch('glitchygames.clock.raw_counter_seconds', return_value=5.0)
        font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
        font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=font_hosts,
        )
        loader = FontLoader(session=session, pump_events=ScriptedEvents(), draw=RecordedDraws())

        assert loader.run().completed
        assert sleep.call_count >= 1
        assert all(call.args == (LOADER_FRAME_SECONDS,) for call in sleep.call_args_list)
        assert counter.call_count >= 2 * sleep.call_count

    def test_run_async_starts_the_session_on_the_running_loop_and_awaits_ticks(self, tmp_path):
        """The browser's path: no private loop, no blocking; each tick steps the session."""
        font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
        font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=font_hosts,
        )
        events, draws = ScriptedEvents(), RecordedDraws()
        loader = FontLoader(session=session, pump_events=events, draw=draws)
        ticks: list[int] = []

        async def wait_for_tick() -> float:
            ticks.append(len(ticks))
            await asyncio.sleep(0)
            return float(len(ticks))

        async def run() -> LoaderResult:
            new_loops_before = asyncio.get_running_loop()
            result = await loader.run_async(wait_for_tick=wait_for_tick)
            assert asyncio.get_running_loop() is new_loops_before
            return result

        result = asyncio.run(run())

        assert result.completed
        assert len(ticks) >= 1
        assert events.pumps == len(draws.progress) == len(ticks) + 1
        assert draws.progress[-1].fonts_done == 1
        assert [path.read_bytes() for path in cached_files(root=tmp_path / 'cache')] == [
            FONT_CONTENT
        ]

    def test_run_async_esc_cancels_the_task_on_the_loop(self, tmp_path):
        font_hosts = FontHosts(chunk_size=CHUNK_SIZE)
        font_hosts.serve_jsdelivr(url=FETCHED_URL, content=FONT_CONTENT)
        font_hosts.pace_bodies()
        session = unit_session(
            requests=(request_for(entry=fetched_entry(), tmp_path=tmp_path),),
            root=tmp_path / 'cache',
            hosts=font_hosts,
        )
        events = ScriptedEvents(batches=(*([],) * 9, [key_down(pygame.K_ESCAPE)]))
        loader = FontLoader(session=session, pump_events=events, draw=RecordedDraws())

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            return 0.0

        async def run() -> LoaderResult:
            result = await loader.run_async(wait_for_tick=wait_for_tick)
            # Let the cancelled task unwind before the loop closes
            await asyncio.sleep(0)
            return result

        result = asyncio.run(run())

        assert result.skipped
        assert cached_files(root=tmp_path / 'cache') == []

    def test_a_result_is_frozen_and_refuses_unknown_fields(self):
        assert LoaderResult.model_config.get('frozen') is True
        with pytest.raises(ValidationError):
            LoaderResult.model_validate({
                'completed': True,
                'skipped': False,
                'quit': False,
                'extra': 1,
            })


# --- whether there is a loading screen at all


def decided_session(
    *, requests: Sequence[FontRequest], root: Path | None
) -> FontDownloadSession | None:
    """Decide and make the session as the loader's flow does (rule 3).

    Returns:
        The session, or None when the one decision gives a reason.
    """
    return session_for_the_decision(
        requests=requests,
        root=root,
        no_session_reason=reason_there_is_no_session(requests=requests, root=root),
    )


class TestLoadingScreenNeeded:
    """False for an empty plan, downloads off or a disabled cache; it agrees with the session."""

    def test_an_empty_plan_needs_none(self, downloads_allowed, cache_root):
        assert loading_screen_needed(requests=()) is False

    def test_downloads_off_need_none(self, tmp_path, cache_root):
        """The harness's GLITCHYGAMES_FONT_DOWNLOADS=never."""
        requests = (request_for(entry=fetched_entry(), tmp_path=tmp_path),)

        assert loading_screen_needed(requests=requests) is False

    def test_a_disabled_cache_needs_none(self, tmp_path, mocker):
        """The harness's empty GLITCHYGAMES_FONT_CACHE_ROOT; downloads allowed."""
        mocker.patch(
            'glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=None
        )
        requests = (request_for(entry=fetched_entry(), tmp_path=tmp_path),)

        assert loading_screen_needed(requests=requests) is False
        assert decided_session(requests=requests, root=None) is None

    def test_a_read_only_cache_needs_none(self, tmp_path, cache_root, monkeypatch, mocker):
        """The tests' filled cache (tests/filled_font_cache.py): nothing fetched could be stored."""
        mocker.patch(
            'glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=None
        )
        monkeypatch.setenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, str(cache_root))
        requests = (request_for(entry=fetched_entry(), tmp_path=tmp_path),)

        assert loading_screen_needed(requests=requests) is False
        assert decided_session(requests=requests, root=cache_root) is None

    def test_a_missing_font_with_downloads_allowed_and_a_cache_needs_one(
        self, tmp_path, cache_root, mocker
    ):
        mocker.patch(
            'glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=None
        )
        requests = (request_for(entry=fetched_entry(), tmp_path=tmp_path),)

        assert loading_screen_needed(requests=requests) is True
        session = decided_session(requests=requests, root=cache_root)
        assert session is not None
        session.close()


def test_a_player_can_answer_only_a_window_someone_can_see():
    """Never headless, never on the dummy driver."""
    assert player_can_answer(headless=False, video_driver='cocoa') is True
    assert player_can_answer(headless=True, video_driver='cocoa') is False
    assert player_can_answer(headless=False, video_driver='dummy') is False


# --- decision 15


def failure(*, font_id: str = FETCHED_ID, reason: str = 'https://x/y: 404') -> FetchFailure:
    """Make a face's failure as the session reports one."""
    return FetchFailure(font_id=font_id, file=fetched_entry().files[0], reasons=(reason,))


class TestMissingFontsOutcome:
    """Error stops the game naming each font, its reason and the three fixes; fallback starts."""

    def test_error_refuses_naming_each_font_its_reasons_and_the_fixes(self):
        outcome = missing_fonts_outcome(
            unavailable=(failure(), failure(font_id='other-face', reason='no connection')),
            policy=MissingFontsPolicy.ERROR,
            command_name=COMMAND_NAME,
        )

        assert outcome.starts_game is False
        report = '\n'.join(outcome.report)
        assert f'{FETCHED_ID}: https://x/y: 404' in report
        assert 'other-face: no connection' in report
        assert 'launch the game again' in report
        assert f'{COMMAND_NAME} --font-cache-fill' in report
        assert f'{COMMAND_NAME} --missing-fonts fallback' in report

    def test_fallback_starts_the_game(self):
        outcome = missing_fonts_outcome(
            unavailable=(failure(),), policy=MissingFontsPolicy.FALLBACK, command_name=COMMAND_NAME
        )

        assert outcome.starts_game is True
        assert outcome.report == ()

    @pytest.mark.parametrize('policy', list(MissingFontsPolicy))
    def test_nothing_missing_starts_the_game_under_either_policy(self, policy):
        outcome = missing_fonts_outcome(unavailable=(), policy=policy, command_name=COMMAND_NAME)

        assert outcome.starts_game is True


# --- consent for fetch-only faces (decision 10)


class TestConsentRecords:
    """Which fetch-only faces need the prompt, and the stored "don't ask again"."""

    def test_only_fetch_only_faces_need_consent(self, tmp_path, cache_root):
        fetched = request_for(entry=fetched_entry(), tmp_path=tmp_path)
        fetch_only = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)

        assert consent_needed(requests=(fetched, fetch_only), never_ask=frozenset()) == (
            fetch_only,
        )

    def test_a_face_said_never_to_ask_about_needs_no_consent(self, tmp_path):
        fetch_only = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)

        assert consent_needed(requests=(fetch_only,), never_ask=frozenset({FETCH_ONLY_ID})) == ()

    def test_never_ask_is_stored_under_the_cache_root_and_honored(self, tmp_path, cache_root):
        fetch_only = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)

        remember_consent(
            answers=(
                ConsentAnswer(face_id=FETCH_ONLY_ID, choice='never_ask'),
                ConsentAnswer(face_id='asked-once', choice='plain'),
                ConsentAnswer(face_id='fetched-once', choice='download'),
            ),
            stored=faces_never_to_ask(),
        )

        assert consent_needed(requests=(fetch_only,), never_ask=faces_never_to_ask()) == ()
        assert faces_never_to_ask() == frozenset({FETCH_ONLY_ID})
        stored = tomllib.loads(
            (cache_root / FONTS_FOLDER / CONSENT_FILE_NAME).read_text(encoding='utf-8')
        )
        assert stored == {'never_ask': [FETCH_ONLY_ID]}

    def test_a_later_answer_adds_to_what_is_stored(self, cache_root):
        remember_consent(
            answers=(ConsentAnswer(face_id='first-face', choice='never_ask'),),
            stored=faces_never_to_ask(),
        )
        remember_consent(
            answers=(ConsentAnswer(face_id='second-face', choice='never_ask'),),
            stored=faces_never_to_ask(),
        )

        assert faces_never_to_ask() == frozenset({'first-face', 'second-face'})

    def test_without_a_cache_root_nothing_is_stored_or_read(self, tmp_path, monkeypatch):
        """An empty root: no file anywhere, and every face is asked."""
        monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
        remember_consent(
            answers=(ConsentAnswer(face_id=FETCH_ONLY_ID, choice='never_ask'),),
            stored=faces_never_to_ask(),
        )

        assert faces_never_to_ask() == frozenset()

    def test_the_consent_file_sits_in_the_font_cache_folder(self, cache_root):
        """Beside the cached fonts (the font cache tools see it), not loose in the shared root."""
        remember_consent(
            answers=(ConsentAnswer(face_id=FETCH_ONLY_ID, choice='never_ask'),),
            stored=faces_never_to_ask(),
        )

        assert cached_files(root=cache_root) == [cache_root / FONTS_FOLDER / CONSENT_FILE_NAME]

    @pytest.mark.parametrize('damage', list(DAMAGED_CONSENT))
    @pytest.mark.expected_log('WARNING', 'game.fonts', UNREADABLE_CONSENT_WORDS, count=1)
    def test_an_unreadable_consent_file_remembers_nothing_and_warns_once(
        self, cache_root, damage, caplog
    ):
        path = damaged_consent_file(root=cache_root, damage=damage)

        assert faces_never_to_ask() == frozenset()
        assert str(path) in caplog.text

    @pytest.mark.expected_log('WARNING', 'game.fonts', UNREADABLE_CONSENT_WORDS, count=1)
    def test_an_unreadable_consent_file_is_replaced_by_the_next_answer(self, cache_root):
        damaged_consent_file(root=cache_root, damage='truncated')

        remember_consent(
            answers=(ConsentAnswer(face_id='later-face', choice='never_ask'),),
            stored=faces_never_to_ask(),
        )

        assert faces_never_to_ask() == frozenset({'later-face'})

    @pytest.mark.expected_log('WARNING', 'game.fonts', 'disk full', count=1)
    def test_an_interrupted_write_keeps_the_old_file_whole_and_warns(self, cache_root, mocker):
        """Written to a temporary file, then moved: a failed move leaves the old answers."""
        remember_consent(
            answers=(ConsentAnswer(face_id='first-face', choice='never_ask'),),
            stored=faces_never_to_ask(),
        )
        before = {path: path.read_text(encoding='utf-8') for path in cached_files(root=cache_root)}
        replace = mocker.patch('pathlib.Path.replace', side_effect=OSError('disk full'))

        remember_consent(
            answers=(ConsentAnswer(face_id='second-face', choice='never_ask'),),
            stored=faces_never_to_ask(),
        )

        replace.assert_called_once()
        after = {path: path.read_text(encoding='utf-8') for path in cached_files(root=cache_root)}
        assert after == before
        assert faces_never_to_ask() == frozenset({'first-face'})

    def test_an_answer_is_frozen_and_refuses_other_choices(self):
        assert ConsentAnswer.model_config.get('frozen') is True
        assert ConsentAnswer.model_config.get('extra') == 'forbid'
        with pytest.raises(ValidationError):
            ConsentAnswer.model_validate({'face_id': FETCH_ONLY_ID, 'choice': 'maybe'})


# --- the whole start: prepare_fonts with a stand-in screen


class RecordedScreens:
    """The loading screen's stand-in: records what was drawn, answers prompts as scripted."""

    def __init__(
        self,
        *,
        consent_choices: Sequence[ConsentChoice] = (),
        download_choices: Sequence[DownloadChoice | None] = (),
        substitute_choices: Sequence[SubstituteChoice | None] = (),
    ) -> None:
        """Hold the prompts' answers, in the order they are asked (None: a frame unanswered)."""
        self.consent_choices = list(consent_choices)
        self.download_choices = list(download_choices)
        self.substitute_choices = list(substitute_choices)
        self.progress: list[FetchProgress] = []
        self.prompts: list[str] = []
        self.download_prompts: list[tuple[str, ...]] = []
        self.reports: list[tuple[str, ...]] = []
        self.substitute_reports: list[tuple[str, ...]] = []

    def draw_progress(self, progress: FetchProgress) -> None:
        self.progress.append(progress)

    def consent_answer(
        self, *, request: FontRequest, events: Sequence[pygame.event.Event]
    ) -> ConsentChoice | None:
        del events
        self.prompts.append(request.entry.id)
        return self.consent_choices.pop(0)

    def report_dismissed(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> bool:
        """Dismiss the report on the second frame it is drawn (a press then)."""
        del events
        self.reports.append(tuple(report))
        return len(self.reports) % 2 == 0

    def download_answer(
        self, *, requests: Sequence[FontRequest], events: Sequence[pygame.event.Event]
    ) -> DownloadChoice | None:
        """Note the faces the browser's prompt lists, then answer as scripted."""
        del events
        self.download_prompts.append(tuple(request.entry.id for request in requests))
        return self.download_choices.pop(0)

    def substitute_answer(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> SubstituteChoice | None:
        """Note the report the browser's error screen shows, then answer as scripted."""
        del events
        self.substitute_reports.append(tuple(report))
        return self.substitute_choices.pop(0)


class ConnectionWatchingScreens(RecordedScreens):
    """Recorded screens that also note what the hosts were asked before each prompt."""

    def __init__(self, *, hosts: FontHosts, consent_choices: Sequence[ConsentChoice]) -> None:
        """Watch these hosts."""
        super().__init__(consent_choices=consent_choices)
        self.hosts = hosts
        self.requested_at_each_prompt: list[list[str]] = []

    def consent_answer(
        self, *, request: FontRequest, events: Sequence[pygame.event.Event]
    ) -> ConsentChoice | None:
        """Note every URL asked so far, then answer as scripted."""
        self.requested_at_each_prompt.append(list(self.hosts.requested))
        return super().consent_answer(request=request, events=events)


def is_type_checking_test(*, test: ast.expr) -> bool:
    """Say whether an ``if`` test is ``TYPE_CHECKING`` or ``typing.TYPE_CHECKING``.

    Returns:
        bool: True when the block under it never runs.
    """
    return (isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING') or (
        isinstance(test, ast.Attribute) and test.attr == 'TYPE_CHECKING'
    )


def module_level_imports(*, node: ast.AST) -> list[str]:
    """List the modules a module imports as it loads.

    Everything runs but function bodies and ``if TYPE_CHECKING:`` blocks (class bodies, ``with``,
    ``try``, ``match`` and loops are walked).

    ``import a.b.c`` lists ``a.b.c``; ``from a.b import c`` lists ``a.b`` and ``a.b.c`` (``c`` may
    be a module). Parent packages are not listed: the caller adds each prefix, since importing
    ``a.b.c`` runs every parent's ``__init__``.

    Returns:
        list[str]: The dotted names.
    """
    names: list[str] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(child, ast.If) and is_type_checking_test(test=child.test):
            for orelse_node in child.orelse:
                names.extend(
                    module_level_imports(node=ast.Module(body=[orelse_node], type_ignores=[]))
                )
            continue
        if isinstance(child, ast.Import):
            names.extend(alias.name for alias in child.names)
        elif isinstance(child, ast.ImportFrom) and child.module is not None and child.level == 0:
            names.append(child.module)
            names.extend(f'{child.module}.{alias.name}' for alias in child.names)
        else:
            names.extend(module_level_imports(node=child))
    return names


def start_for(
    *,
    package: str,
    fonts: tuple[str, ...],
    policy: MissingFontsPolicy = MissingFontsPolicy.ERROR,
    answerable: bool = True,
    asks_before_downloading: bool = False,
) -> FontStart:
    """Plan the stand-in game's declared fonts as the engine would (the desktop by default)."""
    return FontStart(
        plan=plan_declared_fonts(
            game_class=loading_game(package=package, fonts=fonts), font_name_option='Vera'
        ),
        policy=policy,
        command_name=COMMAND_NAME,
        player_can_answer=answerable,
        asks_before_downloading=asks_before_downloading,
    )


def blocking_start(
    *, start: FontStart, screens: RecordedScreens, events: ScriptedEvents | None = None
) -> FontStartOutcome:
    """Run the blocking start with frames that never sleep.

    Returns:
        How the start ended.
    """
    return prepare_fonts(
        start=start,
        screens=screens,
        pump_events=events or ScriptedEvents(),
        sleep=lambda _seconds: None,
    )


@pytest.mark.usefixtures('loading_game_package', 'cache_root')
class TestPrepareFonts:
    """The host's step before the game is built, on its own (no engine)."""

    def test_the_plan_lists_declared_fonts_not_on_disk(self, loading_game_package):
        plan = plan_declared_fonts(
            game_class=loading_game(package=loading_game_package), font_name_option='Vera'
        )

        assert plan == FontPlan(
            font_ids=(FETCHED_ID, 'vera'),
            game_package=loading_game_package,
            requests=plan.requests,
        )
        assert [request.entry.id for request in plan.requests] == [FETCHED_ID]

    def test_nothing_missing_starts_at_once_drawing_nothing(self, loading_game_package):
        screens = RecordedScreens()
        events = ScriptedEvents()
        start = start_for(package=loading_game_package, fonts=())

        assert start.plan.requests == ()
        assert blocking_start(start=start, screens=screens, events=events) is FontStartOutcome.START
        assert screens.progress == screens.prompts == screens.reports == []
        assert events.pumps == 0

    @pytest.mark.usefixtures('gate_open')
    def test_a_missing_font_is_loaded_then_the_game_starts(self, loading_game_package, hosts):
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert screens.progress[-1].fonts_done == 1
        assert missing_fonts(font_ids=(FETCHED_ID,), game_package=loading_game_package) == ()
        assert hosts.requested == [FETCHED_URL]

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_a_failed_fetch_with_error_refuses_after_the_report(self, loading_game_package, hosts):
        hosts.jsdelivr_files.clear()
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.REFUSED
        # Drawn each frame until the press: the same report both times
        (first, *rest), again = screens.reports
        assert again == (first, *rest)
        assert 'cannot start' in first
        assert any(FETCHED_ID in line and '404' in line for line in rest)

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_a_failed_fetch_with_fallback_starts_logging_it_once(
        self, loading_game_package, hosts, caplog
    ):
        """Decision 15's "each logged once": one WARNING names the face, why, and what draws it."""
        hosts.jsdelivr_files.clear()
        screens = RecordedScreens()
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), policy=MissingFontsPolicy.FALLBACK
        )

        with (
            running_game(game=loading_game(package=loading_game_package)),
            caplog.at_level(logging.INFO, logger='game.fonts'),
        ):
            assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
            # The game then draws the face: the same path, its answer remembered, not logged again
            drawn_with = bundled_font_path(font_name=FETCHED_ID)

        assert screens.reports == []
        assert drawn_with is not None
        (warning,) = warning_messages_naming(caplog=caplog, font_id=FETCHED_ID)
        # M3: the reason the face is missing, the download's, is in the one line
        assert FETCHED_URL in warning
        assert 'HTTP 404' in warning

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_downloads_off_report_on_standard_error_when_no_one_can_answer(
        self, loading_game_package, mocker, capsys
    ):
        """The harness's never: no session, no client, and the report on standard error."""
        make_client = mocker.patch('glitchygames.fonts.session.font_client')
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,), answerable=False)

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.REFUSED
        make_client.assert_not_called()
        assert screens.progress == screens.reports == []
        standard_error = capsys.readouterr().err
        assert FETCHED_ID in standard_error
        assert FONT_DOWNLOADS_VARIABLE in standard_error
        assert f'{COMMAND_NAME} --missing-fonts fallback' in standard_error

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_esc_with_error_refuses_naming_the_cancel(self, loading_game_package, hosts):
        hosts.pace_bodies()
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        outcome = blocking_start(
            start=start,
            screens=screens,
            events=ScriptedEvents(batches=([key_down(pygame.K_ESCAPE)],)),
        )

        assert outcome is FontStartOutcome.REFUSED
        assert any(CANCELLED_REASON in line for line in screens.reports[0])

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_esc_with_fallback_starts(self, loading_game_package, hosts):
        hosts.pace_bodies()
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), policy=MissingFontsPolicy.FALLBACK
        )

        with running_game(game=loading_game(package=loading_game_package)):
            outcome = blocking_start(
                start=start,
                screens=RecordedScreens(),
                events=ScriptedEvents(batches=([key_down(pygame.K_ESCAPE)],)),
            )

        assert outcome is FontStartOutcome.START

    @pytest.mark.usefixtures('gate_open')
    def test_a_quit_during_loading_quits(self, loading_game_package, hosts):
        hosts.pace_bodies()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        outcome = blocking_start(
            start=start,
            screens=RecordedScreens(),
            events=ScriptedEvents(batches=([pygame.event.Event(pygame.QUIT)],)),
        )

        assert outcome is FontStartOutcome.QUIT

    @pytest.mark.usefixtures('gate_open')
    def test_the_prompt_comes_before_any_connection_and_download_fetches(
        self, loading_game_package, hosts
    ):
        screens = ConnectionWatchingScreens(hosts=hosts, consent_choices=('download',))
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert screens.requested_at_each_prompt == [[]]
        # The release download, then the redirect it answered with
        assert hosts.requested[0] == FETCH_ONLY_URL
        # The next launch finds it cached: no prompt, nothing missing
        next_start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))
        assert next_start.plan.requests == ()

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.parametrize('choice', ['plain', 'never_ask'])
    def test_the_plain_font_makes_no_connection_and_starts_even_under_error(
        self, loading_game_package, hosts, choice, cache_root
    ):
        screens = RecordedScreens(consent_choices=(choice,))
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert hosts.requested == []
        assert screens.prompts == [FETCH_ONLY_ID]
        # Asked again next launch, unless the player said not to
        again = RecordedScreens(consent_choices=('plain',))
        assert blocking_start(start=start, screens=again) is FontStartOutcome.START
        assert again.prompts == ([FETCH_ONLY_ID] if choice == 'plain' else [])
        assert (cache_root / FONTS_FOLDER / CONSENT_FILE_NAME).exists() is (choice == 'never_ask')

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('WARNING', 'game.fonts', 'not remembered', count=1)
    # The font cache's own rule 4: one warning per lookup (the plan's, then rule 5's second
    # look at what is still missing), and the run goes on
    @pytest.mark.expected_log('WARNING', 'game.fonts', 'is not writable', count=2)
    def test_an_answer_the_cache_cannot_keep_still_applies_to_this_run(
        self, loading_game_package, hosts, cache_root
    ):
        """A cache root that cannot be written (here a file): the answer holds, with a warning."""
        cache_root.write_text('not a folder', encoding='utf-8')
        screens = RecordedScreens(consent_choices=('never_ask',))
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert hosts.requested == []
        assert screens.prompts == [FETCH_ONLY_ID]

    @pytest.mark.usefixtures('gate_open')
    def test_a_redistributable_face_is_fetched_with_no_prompt(self, loading_game_package, hosts):
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert screens.prompts == []

    @pytest.mark.usefixtures('gate_open')
    def test_a_plan_with_no_fetch_only_face_never_reads_the_consent_file(
        self, loading_game_package, hosts, cache_root, caplog
    ):
        """Not read at all: a damaged file warns nobody whose game asks nothing."""
        damaged_consent_file(root=cache_root, damage='malformed')
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert UNREADABLE_CONSENT_WORDS not in caplog.text

    @pytest.mark.usefixtures('gate_open')
    def test_a_quit_at_the_prompt_quits(self, loading_game_package, hosts):
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))

        outcome = blocking_start(
            start=start,
            screens=RecordedScreens(consent_choices=('download',)),
            events=ScriptedEvents(batches=([pygame.event.Event(pygame.QUIT)],)),
        )

        assert outcome is FontStartOutcome.QUIT
        assert hosts.requested == []

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    @pytest.mark.usefixtures('gate_open')
    def test_with_no_one_to_answer_a_fetch_only_face_is_neither_asked_nor_fetched(
        self, loading_game_package, hosts, capsys
    ):
        """Headless and the dummy driver: no prompt, no connection, and the face is missing."""
        screens = RecordedScreens(consent_choices=('download',))
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,), answerable=False)

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.REFUSED
        assert screens.prompts == []
        assert hosts.requested == []
        assert CONSENT_NOT_ASKED_REASON in capsys.readouterr().err

    @pytest.mark.parametrize('reason', ['--no-font-downloads', 'the variable'])
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_with_downloads_off_a_fetch_only_face_is_neither_asked_nor_fetched(
        self, loading_game_package, hosts, mocker, reason
    ):
        """The flag and the variable (a replay has no host, so no loader at all)."""
        if reason == '--no-font-downloads':
            mocker.patch(
                'glitchygames.fonts.downloads.reason_font_downloads_are_off', return_value=reason
            )
        screens = RecordedScreens(consent_choices=('download',))
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.REFUSED
        assert screens.prompts == []
        assert hosts.requested == []

    @pytest.mark.usefixtures('gate_open')
    def test_the_async_start_awaits_ticks(self, loading_game_package, hosts):
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))
        ticks: list[float] = []

        async def wait_for_tick() -> float:
            ticks.append(float(len(ticks)))
            await asyncio.sleep(0)
            return ticks[-1]

        outcome = asyncio.run(
            prepare_fonts_async(
                start=start,
                screens=screens,
                pump_events=ScriptedEvents(),
                wait_for_tick=wait_for_tick,
            )
        )

        assert outcome is FontStartOutcome.START
        assert ticks
        assert screens.progress[-1].fonts_done == 1

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_the_async_start_asks_and_reports_on_awaited_ticks(self, loading_game_package, hosts):
        """The prompt and the report are frames on ticks too; a failed download then refuses."""
        hosts.github_assets.clear()
        screens = RecordedScreens(consent_choices=('download',))
        start = start_for(package=loading_game_package, fonts=(FETCH_ONLY_ID,))

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            return 0.0

        outcome = asyncio.run(
            prepare_fonts_async(
                start=start,
                screens=screens,
                pump_events=ScriptedEvents(),
                wait_for_tick=wait_for_tick,
            )
        )

        assert outcome is FontStartOutcome.REFUSED
        assert screens.prompts == [FETCH_ONLY_ID]
        assert len(screens.reports) == 2

    @pytest.mark.usefixtures('gate_open')
    def test_one_contexts_loader_never_answers_for_another(self, loading_game_package, hosts):
        """The cache files are shared; no context's resolution answers are written."""
        first_game = EngineContext(name='first game')
        second_game = EngineContext(name='second game')
        memo_key = (FETCHED_ID, loading_game_package)
        second_answers = second_game.value(slot=RESOLVED_FONT_PATHS_SLOT)
        second_answers[memo_key] = None

        with first_game.active():
            start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))
            outcome = blocking_start(start=start, screens=RecordedScreens())

        assert outcome is FontStartOutcome.START
        assert first_game.value(slot=RESOLVED_FONT_PATHS_SLOT) == {}
        assert second_answers == {memo_key: None}


@pytest.mark.usefixtures('cache_root')
@pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'vera' failed", count=1)
def test_an_altered_vera_declared_under_error_still_starts_and_errs_once_when_drawn(
    loading_game_package, mocker, tmp_path, caplog
):
    """``--missing-fonts error``, Vera declared (``--font-name Vera``) and altered: the game starts.

    Vera has nothing to fetch, so it is not missing (decision 15 cannot apply); a broken font
    file never stops the game (the owner, 2026-12-05). Drawing it logs one ERROR.
    """
    mocker.patch(
        'glitchygames.fonts.resolver.engine_catalog',
        return_value=engine_catalog_with_only_an_altered_vera(folder=tmp_path / 'engine'),
    )

    with running_game(game=loading_game(package=loading_game_package, fonts=())):
        start = start_for(package=loading_game_package, fonts=())
        outcome = blocking_start(start=start, screens=RecordedScreens())
        drawn_with = bundled_font_path(font_name='vera')

    assert start.plan.font_ids == ('vera',)
    assert start.plan.requests == ()
    assert outcome is FontStartOutcome.START
    assert drawn_with == pygame_default_font_path()
    assert [record.levelname for record in caplog.records if record.levelno >= logging.ERROR] == [
        'ERROR'
    ]


@pytest.mark.usefixtures('loading_game_package', 'cache_root')
class TestTheDownloadClientLoadsOnlyForASession:
    """httpx2 loads only when a session is made: in the browser, then, through httpx2-jsfetch.

    Task 17 turned downloads on in the browser, whose bundle now installs httpx2 and its
    page-fetch transport (scripts/build_browser_bundle.py, pinned to uv.lock); a page that needs
    no download still never imports the client (the class behind the earlier browser crash).
    """

    def test_the_loaders_import_closure_holds_no_download_client(self):
        """What every start imports never needs httpx2: only a session's module imports it.

        Follows the imports that run as a module loads (see ``module_level_imports``, parent
        packages included) from three entry points only: the font loader, its screens and the
        engine, through every ``glitchygames`` module they reach. None may import httpx2: it is
        imported by ``glitchygames.fonts.session`` only, which the loader imports once a session
        will exist (``_session_for``). Other entry points are not checked.
        """
        source_root = Path(loader_module.__file__).parents[2]
        pending = [
            'glitchygames.fonts.loader',
            'glitchygames.fonts.loading_screen',
            'glitchygames.engine.game_engine',
        ]
        seen: set[str] = set()
        importers_of_the_client: list[str] = []
        while pending:
            module_name = pending.pop()
            if module_name in seen:
                continue
            seen.add(module_name)
            relative = Path(*module_name.split('.'))
            file = next(
                (
                    candidate
                    for candidate in (
                        source_root / relative.with_suffix('.py'),
                        source_root / relative / '__init__.py',
                    )
                    if candidate.is_file()
                ),
                None,
            )
            if file is None:
                continue
            for imported in module_level_imports(node=ast.parse(file.read_text())):
                parts = imported.split('.')
                if parts[0] in {'httpx2', 'httpx'}:
                    importers_of_the_client.append(module_name)
                elif parts[0] == 'glitchygames':
                    pending.extend('.'.join(parts[:length]) for length in range(1, len(parts) + 1))

        assert importers_of_the_client == []

    @pytest.mark.expected_log('WARNING', 'game.fonts', 'unavailable', count=1)
    def test_a_browser_start_with_no_session_never_imports_the_download_client(
        self, loading_game_package, mocker, monkeypatch
    ):
        """In the browser with downloads off no session exists, so httpx2 is never imported.

        The gate is the real one, in a running engine on the browser's platform, the run having
        asked ``--no-font-downloads``. httpx2's import is made to fail the way an absent module
        does (a None entry in ``sys.modules``), and the session and fetch modules, which import
        it, are dropped so a fresh import would hit that.
        """
        monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE, raising=False)
        monkeypatch.setattr(sys, 'platform', 'emscripten')
        mocker.patch.dict(sys.modules, {'httpx2': None})
        for client_module in ('glitchygames.fonts.session', 'glitchygames.fonts.fetch'):
            monkeypatch.delitem(sys.modules, client_module, raising=False)
        screens = RecordedScreens()
        start = start_for(
            package=loading_game_package,
            fonts=(FETCHED_ID,),
            policy=MissingFontsPolicy.FALLBACK,
            asks_before_downloading=True,
        )

        with EngineContext(name='browser-font-start').active():
            current_context().value(slot=CURRENT_ENGINE_SLOT).engine = cast(
                'GameEngine',
                types.SimpleNamespace(
                    game=loading_game(package=loading_game_package),
                    options={'headless': False},
                    replay_sources=None,
                ),
            )
            take_flag_options(options={'font_downloads': False})
            assert reason_font_downloads_are_off() is not None
            outcome = awaited_start(start=start, screens=screens)

        assert outcome is FontStartOutcome.START
        assert screens.progress == screens.reports == screens.download_prompts == []
        assert 'glitchygames.fonts.session' not in sys.modules

    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_play_without_in_the_browser_never_imports_the_download_client(
        self, loading_game_package, mocker, monkeypatch
    ):
        """Review M6: downloads on, the player presses Play without: still no httpx2 import."""
        monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE, raising=False)
        monkeypatch.setattr(sys, 'platform', BROWSER)
        mocker.patch.dict(sys.modules, {'httpx2': None})
        for client_module in ('glitchygames.fonts.session', 'glitchygames.fonts.fetch'):
            monkeypatch.delitem(sys.modules, client_module, raising=False)
        screens = RecordedScreens(download_choices=('play_without',))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        with EngineContext(name='browser-font-start').active():
            current_context().value(slot=CURRENT_ENGINE_SLOT).engine = cast(
                'GameEngine',
                types.SimpleNamespace(
                    game=loading_game(package=loading_game_package),
                    options={'headless': False},
                    replay_sources=None,
                ),
            )
            take_flag_options(options={'font_downloads': True})
            assert reason_font_downloads_are_off() is None
            outcome = awaited_start(start=start, screens=screens)

        assert outcome is FontStartOutcome.START
        assert screens.download_prompts == [(FETCHED_ID,)]
        assert screens.progress == screens.substitute_reports == []
        assert 'glitchygames.fonts.session' not in sys.modules


@pytest.mark.usefixtures('loading_game_package', 'cache_root')
class TestPrepareFontsUnderFallback:
    """``--missing-fonts fallback``: the loader warms the path that draws (review I1)."""

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log('ERROR', 'game.fonts', f"Font '{FETCHED_ID}' is unavailable", count=1)
    def test_a_broken_vera_under_fallback_still_starts_the_game(
        self, loading_game_package, hosts, mocker, tmp_path, caplog
    ):
        """A broken font file never stops the game (the owner, 2026-12-05).

        The face fails to download, nothing on disk covers it, and Vera, the chain's last face,
        is altered: the game starts, drawing it with pygame's own font, and one ERROR says so.
        """
        hosts.jsdelivr_files.clear()
        mocker.patch(
            'glitchygames.fonts.resolver.engine_catalog',
            return_value=engine_catalog_with_only_an_altered_vera(folder=tmp_path / 'engine'),
        )
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), policy=MissingFontsPolicy.FALLBACK
        )

        with (
            running_game(game=loading_game(package=loading_game_package)),
            caplog.at_level(logging.INFO, logger='game.fonts'),
        ):
            outcome = blocking_start(start=start, screens=RecordedScreens())
            drawn_with = bundled_font_path(font_name=FETCHED_ID)

        assert outcome is FontStartOutcome.START
        assert drawn_with == pygame_default_font_path()
        (message,) = warning_messages_naming(caplog=caplog, font_id=FETCHED_ID)
        assert 'Vera' in message
        assert 'HTTP 404' in message

    @pytest.mark.usefixtures('gate_open')
    @pytest.mark.expected_log(
        'WARNING', 'game.fonts', f"Font '{ENGINE_ID_REUSED}' is unavailable", count=1
    )
    def test_a_game_face_reusing_an_engine_id_warns_naming_the_face_drawn(
        self, loading_game_package, hosts, caplog
    ):
        """The game's own face of an engine id fails: the engine's face of that id draws it."""
        hosts.jsdelivr_files.clear()
        catalog_file = engine_id_reused_in_the_games_catalog(package=loading_game_package)
        start = start_for(
            package=loading_game_package,
            fonts=(ENGINE_ID_REUSED,),
            policy=MissingFontsPolicy.FALLBACK,
        )

        with (
            running_game(game=loading_game(package=loading_game_package)),
            caplog.at_level(logging.INFO, logger='game.fonts'),
        ):
            assert blocking_start(start=start, screens=RecordedScreens()) is FontStartOutcome.START
            drawn_with = bundled_font_path(font_name=ENGINE_ID_REUSED)

        engine_path = resolve_font_file(font_name=ENGINE_ID_REUSED, game_package=None)
        assert catalog_file.is_file()
        assert drawn_with == engine_path
        (message,) = warning_messages_naming(caplog=caplog, font_id=ENGINE_ID_REUSED)
        assert "the engine's face of that id" in message
        assert 'HTTP 404' in message


def test_the_blocking_start_refuses_a_step_that_suspends():
    """The one shared start runs blocking only if nothing it awaits suspends."""

    async def suspends() -> None:
        await asyncio.sleep(0)

    with pytest.raises(RuntimeError, match='suspended'):
        completed_without_suspending(suspends())


# --- the engine runs the loader before it builds the game


@pytest.fixture
def engine_run_environment(mocker: MockerFixture) -> Iterator[None]:
    """Let the test start a real engine, leaving pygame usable for later tests.

    Yields:
        None, while the environment is in place.
    """
    yield from demo_runs.engine_run_environment(mocker)


@pytest.fixture
def nobody_to_answer(mocker: MockerFixture) -> None:
    """The test windows are hidden and get no input (tests/hidden_test_windows.py), on any driver.

    On the dummy driver no one can answer anyway; on the native run of the drawing tests the
    window is real but hidden, so a screen waiting for a press would wait forever.
    """
    mocker.patch.object(loader_module, 'player_can_answer', return_value=False)


def build_engine(
    mocker: MockerFixture, *, game: type[Scene], extra_arguments: tuple[str, ...] = ()
) -> GoldenTraceEngine:
    """Construct a real engine for ``game`` (not started).

    Returns:
        GoldenTraceEngine: The engine.
    """
    mocker.patch.object(sys, 'argv', [COMMAND_NAME, *ENGINE_ARGUMENTS, *extra_arguments])
    return GoldenTraceEngine(game=game)


def built_game(engine: GoldenTraceEngine) -> Any:
    """Return the game the engine built, or None when it built none.

    ``Any``, as ``RunningGame.instance`` is: the stand-in's own attributes are read.
    """
    return engine.running_game.instance


@pytest.mark.usefixtures(
    'engine_run_environment', 'loading_game_package', 'cache_root', 'nobody_to_answer'
)
class TestTheEngineStart:
    """``GameEngine.start`` asks the host to prepare the declared fonts before the build."""

    @pytest.mark.draws_frames
    def test_all_fonts_on_disk_start_at_once_with_no_loader(self, loading_game_package, mocker):
        draw = mocker.spy(LoadingScreen, 'draw_progress')
        loader = mocker.spy(FontLoader, 'run')
        engine = build_engine(mocker, game=loading_game(package=loading_game_package, fonts=()))

        engine.start()

        assert built_game(engine) is not None
        draw.assert_not_called()
        loader.assert_not_called()

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    def test_a_missing_font_shows_the_screen_then_the_game_draws_with_it(
        self, loading_game_package, hosts, cache_root, mocker
    ):
        mocker.patch('glitchygames.clock.raw_sleep')
        draw = mocker.spy(LoadingScreen, 'draw_progress')
        engine = build_engine(mocker, game=loading_game(package=loading_game_package))

        engine.start()

        assert draw.call_count >= 1
        assert draw.call_args.args[1].fonts_done == 1
        game = built_game(engine)
        assert game is not None
        assert game.font_file_at_build.is_relative_to(cache_root)
        assert game.font_file_at_build.read_bytes() == FONT_CONTENT

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_a_failed_fetch_exits_unavailable_before_the_first_frame(
        self, loading_game_package, hosts, mocker, capsys
    ):
        mocker.patch('glitchygames.clock.raw_sleep')
        hosts.jsdelivr_files.clear()
        engine = build_engine(mocker, game=loading_game(package=loading_game_package))

        with pytest.raises(SystemExit) as exit_information:
            engine.start()

        assert exit_information.value.code == ExitCode.SERVICE_UNAVAILABLE
        assert built_game(engine) is None
        standard_error = capsys.readouterr().err
        assert FETCHED_ID in standard_error
        assert '404' in standard_error
        assert f'{COMMAND_NAME} --font-cache-fill' in standard_error

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    @pytest.mark.expected_log('WARNING', 'game.fonts', 'standin-fetched', count=1)
    def test_a_failed_fetch_with_fallback_starts_the_game(
        self, loading_game_package, hosts, mocker
    ):
        mocker.patch('glitchygames.clock.raw_sleep')
        hosts.jsdelivr_files.clear()
        engine = build_engine(
            mocker,
            game=loading_game(package=loading_game_package),
            extra_arguments=('--missing-fonts', 'fallback'),
        )

        engine.start()

        assert built_game(engine) is not None

    @pytest.mark.parametrize(
        ('fonts', 'value'),
        [((), ''), ((), 'always'), ((FETCHED_ID,), ''), ((FETCHED_ID,), 'always')],
        ids=['none-missing-empty', 'none-missing-typo', 'one-missing-empty', 'one-missing-typo'],
    )
    @pytest.mark.expected_log('ERROR', 'game.engine', FONT_DOWNLOADS_VARIABLE, count=1)
    def test_a_bad_downloads_variable_is_refused_at_start_naming_it_and_its_values(
        self, loading_game_package, mocker, caplog, fonts, value
    ):
        """A user's configuration error, not a crash: refused before anything runs.

        Whether or not a declared font is missing, so a typo is found on every game.
        """
        mocker.patch.dict('os.environ', {FONT_DOWNLOADS_VARIABLE: value})

        with pytest.raises(SystemExit) as exit_information:
            build_engine(mocker, game=loading_game(package=loading_game_package, fonts=fonts))

        assert exit_information.value.code == ExitCode.OPTIONS_REFUSED
        assert "must be unset or 'never'" in caplog.text
        assert repr(value) in caplog.text

    @pytest.mark.parametrize(
        'arguments',
        [(), ('--no-font-downloads',), ('--headless',)],
        ids=['the-variable', 'the-flag', 'headless'],
    )
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_downloads_off_show_no_screen_open_nothing_and_exit_unavailable(
        self, loading_game_package, hosts, mocker, arguments, capsys
    ):
        if arguments:
            mocker.patch.dict('os.environ')
            del os.environ[FONT_DOWNLOADS_VARIABLE]
        draw = mocker.spy(LoadingScreen, 'draw_progress')
        engine = build_engine(
            mocker, game=loading_game(package=loading_game_package), extra_arguments=arguments
        )

        with pytest.raises(SystemExit) as exit_information:
            engine.start()

        assert exit_information.value.code == ExitCode.SERVICE_UNAVAILABLE
        draw.assert_not_called()
        assert hosts.requested == []
        assert FETCHED_ID in capsys.readouterr().err

    @pytest.mark.parametrize('damage', list(DAMAGED_CONSENT))
    @pytest.mark.expected_log('WARNING', 'game.fonts', UNREADABLE_CONSENT_WORDS, count=1)
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_an_unreadable_consent_file_still_ends_in_the_missing_font_refusal(
        self, loading_game_package, cache_root, mocker, damage, capsys
    ):
        """Decision 15's outcome (69, naming the face and the fixes), never a crash (70)."""
        damaged_consent_file(root=cache_root, damage=damage)
        engine = build_engine(
            mocker, game=loading_game(package=loading_game_package, fonts=(FETCH_ONLY_ID,))
        )

        with pytest.raises(SystemExit) as exit_information:
            engine.start()

        assert exit_information.value.code == ExitCode.SERVICE_UNAVAILABLE
        assert FETCH_ONLY_ID in capsys.readouterr().err

    @pytest.mark.usefixtures('downloads_allowed')
    def test_a_quit_during_loading_ends_the_run_normally_unbuilt(
        self, loading_game_package, hosts, mocker
    ):
        mocker.patch('glitchygames.clock.raw_sleep')
        hosts.pace_bodies()
        engine = build_engine(mocker, game=loading_game(package=loading_game_package))
        pygame.event.post(pygame.event.Event(pygame.QUIT))

        engine.start()

        assert built_game(engine) is None

    @pytest.mark.usefixtures('downloads_allowed')
    def test_a_quit_during_an_async_load_ends_the_run_normally_unbuilt(
        self, loading_game_package, hosts, mocker
    ):
        hosts.pace_bodies()
        engine = build_engine(mocker, game=loading_game(package=loading_game_package))
        pygame.event.post(pygame.event.Event(pygame.QUIT))

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            return 0.0

        asyncio.run(engine.start_async(wait_for_tick=wait_for_tick))

        assert built_game(engine) is None

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    def test_start_async_loads_on_awaited_ticks(
        self, loading_game_package, hosts, cache_root, mocker
    ):
        engine = build_engine(mocker, game=loading_game(package=loading_game_package))
        ticks: list[float] = []

        async def wait_for_tick() -> float:
            ticks.append(len(ticks) / 60)
            await asyncio.sleep(0)
            if len(ticks) > FRAME_LIMIT:
                message = f'the run was still going after {FRAME_LIMIT} ticks'
                raise AssertionError(message)
            return ticks[-1]

        asyncio.run(engine.start_async(wait_for_tick=wait_for_tick))

        game = built_game(engine)
        assert game is not None
        assert game.font_file_at_build.is_relative_to(cache_root)
        assert ticks

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_start_async_refuses_a_missing_font_too(self, loading_game_package, hosts, mocker):
        hosts.jsdelivr_files.clear()
        engine = build_engine(mocker, game=loading_game(package=loading_game_package))

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            return 0.0

        with pytest.raises(SystemExit) as exit_information:
            asyncio.run(engine.start_async(wait_for_tick=wait_for_tick))

        assert exit_information.value.code == ExitCode.SERVICE_UNAVAILABLE

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    def test_a_recording_after_a_loading_screen_equals_one_with_everything_cached(
        self, loading_game_package, hosts, tmp_path, mocker
    ):
        """The loader is presentation: nothing it draws or reads is recorded."""
        mocker.patch('glitchygames.clock.raw_sleep')
        demo_runs.serve_fixed_frame_time(mocker=mocker)
        recordings: list[dict[str, Any]] = []
        for run in ('after-loading', 'all-cached'):
            path = tmp_path / f'{run}.jsonl.gz'
            engine = build_engine(
                mocker,
                game=loading_game(package=loading_game_package),
                extra_arguments=('--record-trace', str(path), '--random-seed', '7'),
            )
            engine.start()
            trace = read_trace_result(path=path).trace
            # A frame's processing time is measured (diagnostics), never what the game did
            for frame in trace['frames']:
                del frame['processing_seconds']
            recordings.append(trace)
        after_loading, all_cached = recordings

        assert hosts.requested == [FETCHED_URL]
        assert after_loading['frames'] == all_cached['frames']
        # Each run names its own file; every other option is the same
        assert {**after_loading['options'], 'record_trace': None} == {
            **all_cached['options'],
            'record_trace': None,
        }


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.expected_log('ERROR', 'game.engine', 'Runtime error during game execution')
@pytest.mark.expected_log('ERROR', 'game.engine', 'To report this, run the game again')
def test_the_engine_refuses_an_undeclared_catalog_font_at_start(
    loading_game_package: str, mocker: MockerFixture
):
    """An id in no catalog is the game's own bug, refused at start (``declared_font_ids``)."""
    engine = build_engine(
        mocker, game=loading_game(package=loading_game_package, fonts=('no-such-face',))
    )

    with pytest.raises(SystemExit) as exit_information:
        engine.start()

    assert exit_information.value.code == ExitCode.INTERNAL_ERROR
    assert built_game(engine) is None


# --- the browser asks first (decisions 15 and 16, Task 17)

BROWSER = BROWSER_PLATFORM
# Vera's copyright file, the stand-in face's pinned copyright artifact in the prompt's tests
VERA_COPYRIGHT_PATH = ENGINE_CATALOG_PATH.parent / 'bitstream_vera' / 'COPYRIGHT.TXT'
VERA_COPYRIGHT_LINE_START = 'Copyright (c) 2003 by Bitstream, Inc.'


def awaited_start(
    *, start: FontStart, screens: RecordedScreens, events: ScriptedEvents | None = None
) -> FontStartOutcome:
    """Run the browser's start, one awaited tick per frame.

    Returns:
        How the start ended.
    """

    async def wait_for_tick() -> float:
        await asyncio.sleep(0)
        return 0.0

    return asyncio.run(
        prepare_fonts_async(
            start=start,
            screens=screens,
            pump_events=events or ScriptedEvents(),
            wait_for_tick=wait_for_tick,
        )
    )


def browser_start_closed_at_the_report(
    *, start: FontStart, screens: RecordedScreens
) -> FontStartOutcome:
    """Run the browser's start, closing the page's window once its report is drawn.

    Returns:
        How the start ended.
    """

    def close_once_the_report_shows() -> list[pygame.event.Event]:
        return [pygame.event.Event(pygame.QUIT)] if screens.substitute_reports else []

    async def wait_for_tick() -> float:
        await asyncio.sleep(0)
        return 0.0

    return asyncio.run(
        prepare_fonts_async(
            start=start,
            screens=screens,
            pump_events=close_once_the_report_shows,
            wait_for_tick=wait_for_tick,
        )
    )


class RecordedInstaller:
    """The page's download client installer, as the loader awaits it (download_client rule 2)."""

    def __init__(self, *, hosts: FontHosts, reason: str | None = None) -> None:
        """Answer ``reason`` (None: installed), noting what the hosts were asked at each call."""
        self.hosts = hosts
        self.reason = reason
        self.requested_at_each_call: list[list[str]] = []

    async def __call__(self) -> str | None:
        """Install (a turn of the loop, as micropip's install takes), then answer.

        Returns:
            The scripted reason, or None.
        """
        self.requested_at_each_call.append(list(self.hosts.requested))
        await asyncio.sleep(0)
        return self.reason


@pytest.fixture
def installed_client_installer(hosts: FontHosts) -> Iterator[RecordedInstaller]:
    """Install a recording installer, as the page does, and remove it after the test.

    Yields:
        RecordedInstaller: The installer.
    """
    installer = RecordedInstaller(hosts=hosts)
    install_download_client_installer(installer=installer)
    yield installer
    install_download_client_installer(installer=None)


def entry_with_a_copyright(*, entry: FontEntry, folder: Path) -> FontEntry:
    """Give a face a committed copyright artifact (Vera's text) in its catalog's folder.

    Returns:
        The face, its artifact recorded.
    """
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(VERA_COPYRIGHT_PATH, folder / 'COPYRIGHT.TXT')
    content = VERA_COPYRIGHT_PATH.read_bytes()
    artifact = LicenseArtifact(
        kind='copyright', origin='COPYRIGHT.TXT', sha256=sha256_of(content), bytes=len(content)
    )
    return entry.model_copy(update={'required_artifacts': (artifact,)})


def test_only_the_browser_asks_before_downloading(monkeypatch):
    """The engine's start asks it: a page has no command line, so its player chooses."""
    monkeypatch.setattr(sys, 'platform', BROWSER)
    assert asks_before_downloading() is True

    monkeypatch.setattr(sys, 'platform', 'linux')
    assert asks_before_downloading() is False


@pytest.mark.usefixtures('loading_game_package', 'cache_root', 'gate_open')
class TestTheBrowserAsksFirst:
    """Download / Play without; a failed download offers substitute fonts (decision 15)."""

    def test_download_starts_the_session_and_the_game_starts(self, loading_game_package, hosts):
        """Download: the fonts download, and the game starts with --missing-fonts error."""
        screens = RecordedScreens(download_choices=(None, 'download'))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        assert start.policy is MissingFontsPolicy.ERROR
        assert awaited_start(start=start, screens=screens) is FontStartOutcome.START
        # The prompt is a frame until answered; nothing was asked of a host before the answer
        assert screens.download_prompts == [(FETCHED_ID,), (FETCHED_ID,)]
        assert hosts.requested == [FETCHED_URL]
        assert screens.progress[-1].fonts_done == 1
        assert screens.reports == screens.substitute_reports == []
        assert missing_fonts(font_ids=(FETCHED_ID,), game_package=loading_game_package) == ()

    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_play_without_starts_with_the_fallback_and_opens_no_connection(
        self, loading_game_package, hosts, caplog
    ):
        """Play without: nothing downloads, and the game starts as under fallback."""
        screens = RecordedScreens(download_choices=('play_without',))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        with running_game(game=loading_game(package=loading_game_package)):
            assert awaited_start(start=start, screens=screens) is FontStartOutcome.START
            drawn_with = bundled_font_path(font_name=FETCHED_ID)

        assert hosts.requested == []
        assert screens.progress == screens.reports == screens.substitute_reports == []
        assert drawn_with is not None
        (warning,) = warning_messages_naming(caplog=caplog, font_id=FETCHED_ID)
        assert PLAYED_WITHOUT_REASON in warning

    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_play_without_is_not_remembered(self, loading_game_package, hosts):
        """The next visit asks again, so the game can still get its real fonts."""
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )
        with running_game(game=loading_game(package=loading_game_package)):
            awaited_start(start=start, screens=RecordedScreens(download_choices=('play_without',)))
        again = RecordedScreens(download_choices=('download',))

        assert awaited_start(start=start, screens=again) is FontStartOutcome.START
        assert again.download_prompts == [(FETCHED_ID,)]
        assert hosts.requested == [FETCHED_URL]

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_a_failed_download_offers_substitute_fonts_and_pressing_it_starts_the_game(
        self, loading_game_package, hosts
    ):
        hosts.jsdelivr_files.clear()
        screens = RecordedScreens(
            download_choices=('download',), substitute_choices=(None, 'substitute')
        )
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        with running_game(game=loading_game(package=loading_game_package)):
            outcome = awaited_start(start=start, screens=screens)
            drawn_with = bundled_font_path(font_name=FETCHED_ID)

        assert outcome is FontStartOutcome.START
        assert drawn_with is not None
        assert screens.reports == []
        (first, *rest), again = screens.substitute_reports
        assert again == (first, *rest)
        assert 'cannot start' in first
        assert any(FETCHED_ID in line and '404' in line for line in rest)

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_the_browsers_report_waits_for_its_button_whatever_else_is_pressed(
        self, loading_game_package, hosts
    ):
        """Review I4: only the button answers; frames without it keep the report up."""
        hosts.jsdelivr_files.clear()
        screens = RecordedScreens(
            download_choices=('download',), substitute_choices=(None, None, None, 'substitute')
        )
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )
        presses = (
            [key_down(pygame.K_a)],
            [pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(1, 1))],
        )
        events = ScriptedEvents(batches=([], *([],) * 3, *presses))

        with running_game(game=loading_game(package=loading_game_package)):
            outcome = awaited_start(start=start, screens=screens, events=events)

        assert outcome is FontStartOutcome.START
        assert len(screens.substitute_reports) == 4

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_the_browsers_report_names_the_fixes_a_page_has(self, loading_game_package, hosts):
        """A page has no command line: reload, or substitute fonts, never a flag to type."""
        hosts.jsdelivr_files.clear()
        screens = RecordedScreens(download_choices=('download',), substitute_choices=(None,))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        browser_start_closed_at_the_report(start=start, screens=screens)

        text = '\n'.join(screens.substitute_reports[0])
        assert 'reload' in text.lower()
        assert 'substitute' in text.lower()
        assert '--missing-fonts' not in text
        assert '--font-cache-fill' not in text

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_the_window_closed_at_the_browsers_report_refuses(self, loading_game_package, hosts):
        """Closing the page's window at the report is no choice of substitutes."""
        hosts.jsdelivr_files.clear()
        screens = RecordedScreens(download_choices=('download',), substitute_choices=(None,))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        outcome = browser_start_closed_at_the_report(start=start, screens=screens)

        assert outcome is FontStartOutcome.REFUSED
        assert len(screens.substitute_reports) == 1

    def test_a_second_visit_with_the_font_stored_shows_no_prompt(self, loading_game_package, hosts):
        first = RecordedScreens(download_choices=('download',))
        awaited_start(
            start=start_for(
                package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
            ),
            screens=first,
        )
        second = RecordedScreens()

        outcome = awaited_start(
            start=start_for(
                package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
            ),
            screens=second,
        )

        assert outcome is FontStartOutcome.START
        assert second.download_prompts == second.progress == []
        assert hosts.requested == [FETCHED_URL]

    def test_the_browser_prompt_covers_a_fetch_only_face(self, loading_game_package, hosts):
        """The one prompt is the player's yes: no second, per-face consent prompt (Task 9's)."""
        screens = RecordedScreens(download_choices=('download',))
        start = start_for(
            package=loading_game_package,
            fonts=(FETCHED_ID, FETCH_ONLY_ID),
            asks_before_downloading=True,
        )

        assert awaited_start(start=start, screens=screens) is FontStartOutcome.START
        assert screens.prompts == []
        assert screens.download_prompts == [(FETCHED_ID, FETCH_ONLY_ID)]
        assert FETCH_ONLY_URL in hosts.requested

    def test_the_window_closed_at_the_prompt_ends_the_run(self, loading_game_package, hosts):
        screens = RecordedScreens(download_choices=(None,))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )
        events = ScriptedEvents(batches=([], [pygame.event.Event(pygame.QUIT)]))

        assert awaited_start(start=start, screens=screens, events=events) is FontStartOutcome.QUIT
        assert hosts.requested == []

    @pytest.mark.parametrize('awaited', [False, True], ids=['blocking', 'awaited'])
    def test_the_desktop_never_shows_the_download_prompt(
        self, loading_game_package, hosts, awaited
    ):
        """The other branch: the desktop downloads without asking, on either path."""
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))
        run = awaited_start if awaited else blocking_start

        assert run(start=start, screens=screens) is FontStartOutcome.START
        assert screens.download_prompts == []
        assert hosts.requested == [FETCHED_URL]


@pytest.mark.usefixtures('loading_game_package', 'cache_root', 'gate_open')
class TestTheClientIsInstalledOnlyForADownload:
    """Review I1: the page installs httpx2 only after Download (download_client rule 3)."""

    def test_download_installs_the_client_before_any_host_is_asked(
        self, loading_game_package, hosts, installed_client_installer
    ):
        screens = RecordedScreens(download_choices=('download',))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        assert awaited_start(start=start, screens=screens) is FontStartOutcome.START
        assert installed_client_installer.requested_at_each_call == [[]]
        assert hosts.requested == [FETCHED_URL]

    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_play_without_installs_nothing(
        self, loading_game_package, hosts, installed_client_installer
    ):
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        with running_game(game=loading_game(package=loading_game_package)):
            awaited_start(start=start, screens=RecordedScreens(download_choices=('play_without',)))

        assert installed_client_installer.requested_at_each_call == []
        assert hosts.requested == []

    def test_a_game_with_every_font_stored_installs_nothing(
        self, loading_game_package, hosts, installed_client_installer
    ):
        def start() -> FontStart:
            return start_for(
                package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
            )

        awaited_start(start=start(), screens=RecordedScreens(download_choices=('download',)))

        awaited_start(start=start(), screens=RecordedScreens())

        assert len(installed_client_installer.requested_at_each_call) == 1

    def test_a_game_declaring_no_font_installs_nothing(
        self, loading_game_package, installed_client_installer
    ):
        start = start_for(package=loading_game_package, fonts=(), asks_before_downloading=True)

        assert awaited_start(start=start, screens=RecordedScreens()) is FontStartOutcome.START
        assert installed_client_installer.requested_at_each_call == []

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_with_downloads_off_nothing_is_installed(
        self, loading_game_package, installed_client_installer, mocker
    ):
        mocker.patch(
            'glitchygames.fonts.downloads.reason_font_downloads_are_off',
            return_value='font-downloads is off',
        )
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        browser_start_closed_at_the_report(
            start=start, screens=RecordedScreens(substitute_choices=(None,))
        )

        assert installed_client_installer.requested_at_each_call == []

    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_a_client_that_cannot_be_installed_is_why_the_fonts_are_missing(
        self, loading_game_package, hosts, installed_client_installer
    ):
        """No session, no request; the report names the reason and offers substitutes."""
        installed_client_installer.reason = (
            'the bundle has no wheels/httpx2-2.16.2-py3-none-any.whl'
        )
        screens = RecordedScreens(download_choices=('download',), substitute_choices=(None,))
        start = start_for(
            package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
        )

        outcome = browser_start_closed_at_the_report(start=start, screens=screens)

        assert outcome is FontStartOutcome.REFUSED
        assert hosts.requested == screens.progress == []
        assert any(
            FETCHED_ID in line and 'httpx2-2.16.2' in line for line in screens.substitute_reports[0]
        )

    def test_the_desktop_installs_nothing_and_its_start_never_suspends(
        self, loading_game_package, hosts
    ):
        """The other branch: no installer (the desktop's), so the blocking start completes."""
        screens = RecordedScreens()
        start = start_for(package=loading_game_package, fonts=(FETCHED_ID,))

        assert blocking_start(start=start, screens=screens) is FontStartOutcome.START
        assert hosts.requested == [FETCHED_URL]


@pytest.mark.usefixtures('loading_game_package', 'cache_root')
@pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
def test_with_downloads_off_the_browser_does_not_ask_and_offers_substitutes(
    loading_game_package, mocker
):
    """No session (``--no-font-downloads``): nothing to ask; the report offers substitutes."""
    mocker.patch(
        'glitchygames.fonts.downloads.reason_font_downloads_are_off',
        return_value='font-downloads is off',
    )
    screens = RecordedScreens(substitute_choices=(None,))
    start = start_for(
        package=loading_game_package, fonts=(FETCHED_ID,), asks_before_downloading=True
    )

    assert browser_start_closed_at_the_report(start=start, screens=screens) is (
        FontStartOutcome.REFUSED
    )
    assert screens.download_prompts == []
    assert len(screens.substitute_reports) == 1


def test_the_prompt_describes_each_font(tmp_path):
    """Decision 16: each font's lines a player decides by.

    Family, description, scripts in plain words, designer and copyright line, license by name,
    size and host.
    """
    entry = entry_with_a_copyright(entry=fetched_entry(), folder=tmp_path)
    request = request_for(entry=entry, tmp_path=tmp_path)

    lines = font_description_lines(request=request)

    text = '\n'.join(lines)
    assert lines[0] == 'Stand-in Fetched Sans'
    assert 'A stand-in face for the tests.' in text
    assert 'Latin letters' in text
    assert f'by Stand-in Designer, {VERA_COPYRIGHT_LINE_START}' in text
    assert 'Free license: SIL Open Font License 1.1' in text
    assert '4 KB from cdn.jsdelivr.net' in text


def test_a_face_without_a_readable_copyright_line_is_described_without_one(tmp_path):
    """A copyright artifact fetched with the face cannot be read before it is downloaded."""
    request = request_for(entry=fetched_entry(), tmp_path=tmp_path)

    text = '\n'.join(font_description_lines(request=request))

    assert 'Stand-in Designer' in text
    assert 'Copyright' not in text


def readable_fetch_only_entry() -> FontEntry:
    """Make the stand-in fetch-only face downloadable in a page (its file on GitHub's raw host).

    The stand-in's own source is a GitHub release, which a page cannot read: its prompt lines
    would say so instead of describing it (review M2).

    Returns:
        The face.
    """
    entry = fetch_only_entry()
    source = UrlSource(
        kind='url',
        url='https://raw.githubusercontent.com/example/standin-only/v1.0/StandinOnly-Regular.ttf',
    )
    return entry.model_copy(
        update={'files': (entry.files[0].model_copy(update={'sources': (source,)}),)}
    )


def test_a_fetch_only_faces_license_says_it_comes_only_with_a_yes(tmp_path):
    """Task 9's consent, in the browser's one prompt: the license line says the yes is needed."""
    request = request_for(entry=readable_fetch_only_entry(), tmp_path=tmp_path)

    text = '\n'.join(font_description_lines(request=request))

    assert 'Free license' not in text
    assert 'LicenseRef-Standin-Only' in text
    assert 'only if you say yes' in text
    assert 'from raw.githubusercontent.com' in text


def test_a_fetch_only_faces_browser_lines_say_where_its_terms_are(tmp_path):
    """The owner (2026-12-08): the browser's prompt shows a fetch-only face's license page."""
    request = request_for(entry=readable_fetch_only_entry(), tmp_path=tmp_path)

    lines = font_description_lines(request=request)

    assert f'Read the terms: {FETCH_ONLY_LICENSE_PAGE}' in lines
    assert lines.index(f'Read the terms: {FETCH_ONLY_LICENSE_PAGE}') == (
        next(index for index, line in enumerate(lines) if 'only if you say yes' in line) + 1
    )


def test_both_prompts_give_a_fetch_only_faces_terms_in_the_same_words(tmp_path):
    """One wording for the terms line: the desktop's consent prompt and the browser's prompt."""
    request = request_for(entry=readable_fetch_only_entry(), tmp_path=tmp_path)

    terms = [line for line in font_description_lines(request=request) if 'terms' in line]

    assert terms == [
        line for line in LoadingScreen.consent_lines(request=request) if 'terms' in line
    ]


def test_a_fetch_only_face_whose_license_comes_with_the_game_says_so_in_the_browser(tmp_path):
    """A license text kept beside the catalog is a package path, never shown as an address."""
    entry = readable_fetch_only_entry()
    entry = entry.model_copy(
        update={'license': entry.license.model_copy(update={'text': 'licenses/standin/LICENSE'})}
    )

    lines = font_description_lines(request=request_for(entry=entry, tmp_path=tmp_path))

    assert BUNDLED_TERMS_NOTE in lines
    assert not any('licenses/standin' in line for line in lines)


def test_a_face_that_needs_no_yes_gets_no_terms_line(tmp_path):
    """Only a fetch-only face's terms are listed; a free face keeps its one license line."""
    lines = font_description_lines(request=request_for(entry=fetched_entry(), tmp_path=tmp_path))

    assert not any('terms' in line for line in lines)
    assert BUNDLED_TERMS_NOTE not in lines


def test_a_reviewed_license_the_engine_does_not_accept_is_named_without_free(tmp_path):
    """A redistributable face under a reviewed license is not called free."""
    entry = fetched_entry().model_copy(
        update={
            'license': FontLicense(
                spdx='LicenseRef-Reviewed', text='OFL.txt', review='Redistributable; reviewed'
            )
        }
    )

    text = '\n'.join(font_description_lines(request=request_for(entry=entry, tmp_path=tmp_path)))

    assert 'License: LicenseRef-Reviewed' in text
    assert 'Free license' not in text


def test_the_scripts_are_named_in_plain_words(tmp_path):
    """Decision 16's example: "Latin, Greek and Cyrillic letters"."""
    entry = fetched_entry().model_copy(update={'scripts': frozenset({'Latn', 'Grek', 'Cyrl'})})

    text = '\n'.join(font_description_lines(request=request_for(entry=entry, tmp_path=tmp_path)))

    assert 'Latin, Greek and Cyrillic letters' in text


def test_the_prompt_lists_every_font_then_the_substitute_note_with_the_total(tmp_path):
    """Under the list: without them the game uses a substitute font, with the total size."""
    requests = (
        request_for(entry=fetched_entry(), tmp_path=tmp_path),
        request_for(entry=readable_fetch_only_entry(), tmp_path=tmp_path),
    )

    lines = download_prompt_lines(requests=requests)

    assert 'Stand-in Fetched Sans' in lines
    assert 'Stand-in Only' in lines
    assert lines.index('Stand-in Fetched Sans') < lines.index('Stand-in Only')
    assert lines[-1] == f'{SUBSTITUTE_NOTE} (6 KB in all)'
    one = download_prompt_lines(requests=requests[:1])
    assert one[-1] == SUBSTITUTE_NOTE


@pytest.mark.draws_frames
class TestTheBrowserScreens:
    """The prompt and the error screen read the screen's pixels and the player's presses."""

    @pytest.fixture
    def screen(self) -> pygame.Surface:
        """Return the display the harness opened.

        Returns:
            pygame.Surface: The display surface.
        """
        return required(pygame.display.get_surface(), what='the harness display')

    @pytest.mark.parametrize(
        ('key', 'choice'),
        [
            (pygame.K_d, 'download'),
            (pygame.K_1, 'download'),
            (pygame.K_p, 'play_without'),
            (pygame.K_2, 'play_without'),
        ],
    )
    def test_the_download_prompt_is_drawn_and_answered_by_keys(self, screen, tmp_path, key, choice):
        loading_screen = LoadingScreen(screen=screen)
        requests = (request_for(entry=fetched_entry(), tmp_path=tmp_path),)

        assert loading_screen.download_answer(requests=requests, events=()) is None
        assert screen_pixels(screen, band(screen, top_fraction=0.0, bottom_fraction=0.3)) - {
            BACKGROUND_COLOR
        }
        assert screen.get_at((0, 0)).a == 255
        other = (key_down(pygame.K_SPACE),)
        assert loading_screen.download_answer(requests=requests, events=other) is None
        assert loading_screen.download_answer(requests=requests, events=(key_down(key),)) == choice

    def test_the_download_prompt_is_answered_by_a_click_on_a_button(self, screen, tmp_path):
        loading_screen = LoadingScreen(screen=screen)
        requests = (request_for(entry=fetched_entry(), tmp_path=tmp_path),)
        loading_screen.download_answer(requests=requests, events=())

        assert set(loading_screen.download_choice_areas) == {'download', 'play_without'}
        for choice, area in loading_screen.download_choice_areas.items():
            # The button is drawn where it is clicked
            assert screen_pixels(screen, area) - {BACKGROUND_COLOR}
            click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=area.center)
            assert loading_screen.download_answer(requests=requests, events=(click,)) == choice
        outside = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(0, 0))
        assert loading_screen.download_answer(requests=requests, events=(outside,)) is None

    def test_the_error_screen_offers_substitute_fonts(self, screen):
        loading_screen = LoadingScreen(screen=screen)
        report = ('The game cannot start: a font it needs is missing.', '  standin-fetched: gone')

        assert loading_screen.substitute_answer(report=report, events=()) is None
        area = loading_screen.substitute_area
        assert screen_pixels(screen, area) - {BACKGROUND_COLOR}
        assert loading_screen.substitute_answer(report=report, events=(key_down(pygame.K_s),)) == (
            'substitute'
        )
        click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=area.center)
        assert loading_screen.substitute_answer(report=report, events=(click,)) == 'substitute'

    def test_on_the_error_screen_only_its_button_answers(self, screen):
        """Review I4: a missed click or another key leaves the screen up, never a dead page."""
        loading_screen = LoadingScreen(screen=screen)
        report = ('The game cannot start: a font it needs is missing.', '  standin-fetched: gone')
        loading_screen.substitute_answer(report=report, events=())
        area = loading_screen.substitute_area
        just_above = pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, button=1, pos=(area.centerx, area.top - 1)
        )
        presses = (
            key_down(pygame.K_a),
            key_down(pygame.K_ESCAPE),
            key_down(pygame.K_RETURN),
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(1, 1)),
            just_above,
            pygame.event.Event(pygame.JOYBUTTONDOWN, joy=0, instance_id=0, button=0),
        )

        for press in presses:
            assert loading_screen.substitute_answer(report=report, events=(press,)) is None
        motion = pygame.event.Event(pygame.MOUSEMOTION, pos=(1, 1), rel=(0, 0), buttons=(0, 0, 0))
        assert loading_screen.substitute_answer(report=report, events=(motion,)) is None


# --- Review I2 and M2: the browser's screens fit their window; an unreadable face is named so


def many_requests(*, count: int, tmp_path: Path) -> tuple[FontRequest, ...]:
    """Make ``count`` distinct stand-in faces' requests, each described in full.

    Returns:
        The requests.
    """
    base = fetched_entry()
    return tuple(
        request_for(
            entry=base.model_copy(
                update={
                    'id': f'standin-{index}',
                    'family': f'Stand-in Family Number {index}',
                    'description': (
                        'A stand-in face whose description runs long enough to wrap at a small '
                        'window, as the catalog descriptions do.'
                    ),
                }
            ),
            tmp_path=tmp_path,
        )
        for index in range(count)
    )


def unreadable_entry() -> FontEntry:
    """Make a face whose only source is on a host a page cannot read (GitLab's raw files).

    Returns:
        The face.
    """
    return fetched_entry().model_copy(
        update={
            'id': 'standin-gitlab',
            'family': 'Stand-in GitLab Mono',
            'files': (
                fetched_entry()
                .files[0]
                .model_copy(
                    update={
                        'sources': (
                            UrlSource(
                                kind='url',
                                url='https://gitlab.com/example/standin/-/raw/v1/Standin.ttf',
                            ),
                        )
                    }
                ),
            ),
        }
    )


WINDOW_SIZES = [(320, 240), (640, 480), (800, 480)]


def rows_from(surface: pygame.Surface, *, top: int) -> bytes:
    """Read a surface's pixel rows from ``top`` to its bottom.

    Returns:
        Their RGB bytes.
    """
    height = surface.get_height() - top
    return pygame.image.tobytes(surface.subsurface((0, top, surface.get_width(), height)), 'RGB')


def buttons_alone[Choice: str](
    *, size: tuple[int, int], labels: dict[Choice, str]
) -> pygame.Surface:
    """Draw only a screen's buttons on its background (what the bottom rows must show).

    Returns:
        The surface.
    """
    surface = pygame.Surface(size)
    surface.fill(BACKGROUND_COLOR)
    LoadingScreen(screen=surface).draw_buttons(labels=labels)
    return surface


def pieces_on_screen(surface: pygame.Surface, *, pieces: set[str], bottom: int) -> set[str]:
    """Find which text lines are drawn at the left margin above ``bottom``, pixel for pixel.

    Returns:
        The lines found.
    """
    font = core_font(size=DETAIL_SIZE)
    found: set[str] = set()
    for piece in pieces:
        rendered = render_line(font=font, text=piece, color=TEXT_COLOR)
        expected = pygame.Surface(rendered.get_size())
        expected.fill(BACKGROUND_COLOR)
        expected.blit(rendered, (0, 0))
        expected_bytes = pygame.image.tobytes(expected, 'RGB')
        piece_width, piece_height = rendered.get_size()
        if MARGIN + piece_width > surface.get_width():
            piece_width = surface.get_width() - MARGIN
            expected_bytes = pygame.image.tobytes(
                expected.subsurface((0, 0, piece_width, piece_height)), 'RGB'
            )
        for top in range(bottom - piece_height + 1):
            drawn = surface.subsurface((MARGIN, top, piece_width, piece_height))
            if pygame.image.tobytes(drawn, 'RGB') == expected_bytes:
                found.add(piece)
                break
    return found


@pytest.mark.draws_frames
class TestTheBrowserScreensFit:
    """Review I2: no text runs into the buttons, and the note under the list is always shown."""

    @pytest.mark.parametrize('size', WINDOW_SIZES, ids=lambda size: f'{size[0]}x{size[1]}')
    @pytest.mark.parametrize('count', [1, 4, 12])
    def test_the_prompt_keeps_its_text_above_its_buttons_and_shows_the_note(
        self, tmp_path, size, count
    ):
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)

        loading_screen.download_answer(
            requests=many_requests(count=count, tmp_path=tmp_path), events=()
        )

        areas = list(loading_screen.download_choice_areas.values())
        buttons_top = min(area.top for area in areas)
        assert all(surface.get_rect().contains(area) for area in areas)
        assert not areas[0].colliderect(areas[1])
        # Below the gap over the buttons the screen is exactly the buttons on the background
        expected = buttons_alone(size=size, labels=loading_screen.download_labels)
        assert rows_from(surface, top=buttons_top - MARGIN) == rows_from(
            expected, top=buttons_top - MARGIN
        )
        # The note is the text just over that gap, and the title is at the top
        line_step = line_height(font=core_font(size=DETAIL_SIZE))
        over_the_gap = pygame.Rect(0, buttons_top - MARGIN - line_step, size[0], line_step)
        assert screen_pixels(surface, over_the_gap) - {BACKGROUND_COLOR}
        assert screen_pixels(surface, pygame.Rect(0, 0, size[0], MARGIN + line_step)) - {
            BACKGROUND_COLOR
        }

    def test_a_window_too_short_for_the_title_still_keeps_the_buttons_clear(self, tmp_path):
        """Not one line of the list fits: nothing to agree to, so only Play without is offered."""
        size = (320, 60)
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)
        requests = many_requests(count=1, tmp_path=tmp_path)

        loading_screen.download_answer(requests=requests, events=())

        buttons_top = min(area.top for area in loading_screen.download_choice_areas.values())
        assert loading_screen.download_labels == {
            'play_without': DOWNLOAD_CHOICE_LABELS['play_without']
        }
        assert (
            loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_d),))
            is None
        )
        expected = buttons_alone(size=size, labels=loading_screen.download_labels)
        assert rows_from(surface, top=buttons_top - MARGIN) == rows_from(
            expected, top=buttons_top - MARGIN
        )
        click = pygame.event.Event(
            pygame.MOUSEBUTTONDOWN,
            button=1,
            pos=loading_screen.download_choice_areas['play_without'].center,
        )
        assert loading_screen.download_answer(requests=requests, events=(click,)) == (
            'play_without'
        )

    @pytest.mark.parametrize('size', WINDOW_SIZES, ids=lambda size: f'{size[0]}x{size[1]}')
    def test_a_fetch_only_faces_terms_address_is_on_screen_before_download(self, tmp_path, size):
        """The owner (2026-12-08): the license page is drawn, within the pages, above buttons."""
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)
        requests = (
            *many_requests(count=4, tmp_path=tmp_path),
            *consent_requests(count=1, tmp_path=tmp_path),
        )
        font = core_font(size=DETAIL_SIZE)
        must_show = set(
            wrapped(
                font=font,
                text=f'Read the terms: {FETCH_ONLY_LICENSE_PAGE}',
                width=size[0] - 2 * MARGIN,
            )
        )
        seen: set[str] = set()

        assert loading_screen.download_answer(requests=requests, events=()) is None
        for _page in range(50):
            buttons_top = min(area.top for area in loading_screen.download_choice_areas.values())
            seen |= pieces_on_screen(surface, pieces=must_show, bottom=buttons_top - MARGIN)
            if 'download' in loading_screen.download_labels:
                break
            loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_n),))

        assert seen == must_show
        assert 'download' in loading_screen.download_labels

    @pytest.mark.parametrize(
        'size', [(320, 240), (800, 480)], ids=lambda size: f'{size[0]}x{size[1]}'
    )
    def test_every_yes_is_read_in_full_before_download_is_offered(self, tmp_path, size):
        """Re-review R1: many fonts needing a yes are paged; Download is on the last page."""
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)
        consent = consent_requests(count=6, tmp_path=tmp_path)
        plain = many_requests(count=6, tmp_path=tmp_path)
        requests = (*consent, *plain)
        width = size[0] - 2 * MARGIN
        font = core_font(size=DETAIL_SIZE)
        must_show = {
            piece
            for request in consent
            for line in font_description_lines(request=request)
            for piece in wrapped(font=font, text=line, width=width)
        } | {
            piece
            for request in plain
            for piece in wrapped(font=font, text=font_summary_line(request=request), width=width)
        }
        seen: set[str] = set()

        assert loading_screen.download_answer(requests=requests, events=()) is None
        for _page in range(200):
            labels = loading_screen.download_labels
            buttons_top = min(area.top for area in loading_screen.download_choice_areas.values())
            assert rows_from(surface, top=buttons_top - MARGIN) == rows_from(
                buttons_alone(size=size, labels=labels), top=buttons_top - MARGIN
            )
            seen |= pieces_on_screen(surface, pieces=must_show, bottom=buttons_top - MARGIN)
            if 'download' in labels:
                break
            assert set(labels) >= {'next', 'play_without'}
            # Download is not an answer before the last page, by key or anywhere
            assert (
                loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_d),))
                is None
            )
            assert (
                loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_n),))
                is None
            )
        assert seen == must_show
        assert 'next' not in loading_screen.download_labels
        assert loading_screen.download_answer(
            requests=requests, events=(key_down(pygame.K_d),)
        ) == ('download')

    def test_a_click_on_no_button_neither_answers_nor_turns_the_page(self, tmp_path):
        """A missed click, a mouse move or a key release does nothing: the page stays."""
        surface = pygame.Surface((320, 240))
        loading_screen = LoadingScreen(screen=surface)
        requests = consent_requests(count=3, tmp_path=tmp_path)
        loading_screen.download_answer(requests=requests, events=())
        before = rows_from(surface, top=0)
        missed = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(MARGIN, MARGIN))
        moved = pygame.event.Event(pygame.MOUSEMOTION, pos=(MARGIN, MARGIN), rel=(1, 1), buttons=())
        released = pygame.event.Event(pygame.KEYUP, key=pygame.K_d, mod=0, scancode=0)

        events = (missed, moved, released)
        assert loading_screen.download_answer(requests=requests, events=events) is None
        assert rows_from(surface, top=0) == before

    def test_previous_goes_back_and_a_click_on_next_turns_the_page(self, tmp_path):
        """Re-review R1: B or Previous goes back a page; Next by click as by key."""
        surface = pygame.Surface((320, 240))
        loading_screen = LoadingScreen(screen=surface)
        requests = consent_requests(count=3, tmp_path=tmp_path)

        loading_screen.download_answer(requests=requests, events=())
        first = rows_from(surface, top=0)
        assert 'previous' not in loading_screen.download_labels
        click = pygame.event.Event(
            pygame.MOUSEBUTTONDOWN,
            button=1,
            pos=loading_screen.download_choice_areas['next'].center,
        )
        loading_screen.download_answer(requests=requests, events=(click,))
        assert rows_from(surface, top=0) != first
        assert loading_screen.download_labels['previous'] == PREVIOUS_PAGE_LABEL
        assert loading_screen.download_labels['next'] == NEXT_PAGE_LABEL
        loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_b),))
        assert rows_from(surface, top=0) == first
        # Play without is an answer on any page
        loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_n),))
        assert (
            loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_p),))
            == 'play_without'
        )

    @pytest.mark.parametrize('size', WINDOW_SIZES, ids=lambda size: f'{size[0]}x{size[1]}')
    def test_the_error_screen_keeps_a_long_report_above_its_button(self, size):
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)
        report = (
            'The game cannot start: fonts it needs are missing.',
            *(
                f'  standin-{index}: https://gitlab.com/example/standin/-/raw/v1/Standin.ttf: '
                "skipped in the browser: GitLab's raw files allow no cross-site reads"
                for index in range(30)
            ),
            'To fix it:',
            '  reload the page to try the download again, or',
            '  play with substitute fonts (S, or the button below)',
        )

        loading_screen.substitute_answer(report=report, events=())

        area = loading_screen.substitute_area
        assert surface.get_rect().contains(area)
        expected = buttons_alone(size=size, labels={'substitute': SUBSTITUTE_LABEL})
        assert rows_from(surface, top=area.top - MARGIN) == rows_from(
            expected, top=area.top - MARGIN
        )


LONG_DESCRIPTION = (
    'A stand-in face for the tests whose description runs on long enough that the consent '
    'prompt cannot hold it, its credit and its terms above its choices in a small window.'
)


@pytest.mark.draws_frames
class TestTheConsentPromptFits:
    """The desktop's consent prompt shares the browser prompt's layout (the Ledger's ruling).

    Its choices are buttons anchored at the bottom, its text is cut above them, and a prompt too
    long for the window is paged: Download it (and don't ask again) only on the last page, so
    every line was shown before the player can say yes.
    """

    @pytest.mark.parametrize('size', WINDOW_SIZES, ids=lambda size: f'{size[0]}x{size[1]}')
    def test_the_choices_stay_on_screen_and_every_line_is_shown_before_download(
        self, tmp_path, size
    ):
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)
        entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path).model_copy(
            update={'description': LONG_DESCRIPTION}
        )
        request = request_for(entry=entry, tmp_path=tmp_path)
        font = core_font(size=DETAIL_SIZE)
        width = size[0] - 2 * MARGIN
        must_show = {
            piece
            for line in LoadingScreen.consent_lines(request=request)
            for piece in wrapped(font=font, text=line, width=width)
            if piece
        }
        seen: set[str] = set()

        assert loading_screen.consent_answer(request=request, events=()) is None
        for _page in range(50):
            labels = loading_screen.consent_labels
            areas = loading_screen.choice_areas
            assert all(surface.get_rect().contains(area) for area in areas.values())
            buttons_top = min(area.top for area in areas.values())
            assert rows_from(surface, top=buttons_top - MARGIN) == rows_from(
                buttons_alone(size=size, labels=labels), top=buttons_top - MARGIN
            )
            seen |= pieces_on_screen(surface, pieces=must_show, bottom=buttons_top - MARGIN)
            if 'download' in labels:
                break
            assert set(labels) >= {'next', 'plain'}
            assert (
                loading_screen.consent_answer(request=request, events=(key_down(pygame.K_d),))
                is None
            )
            assert (
                loading_screen.consent_answer(request=request, events=(key_down(pygame.K_n),))
                is None
            )
        assert seen == must_show
        assert 'never_ask' in loading_screen.consent_labels
        assert (
            loading_screen.consent_answer(request=request, events=(key_down(pygame.K_a),))
            == 'never_ask'
        )

    def test_the_plain_font_is_an_answer_on_every_page(self, tmp_path):
        surface = pygame.Surface((320, 240))
        loading_screen = LoadingScreen(screen=surface)
        entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path).model_copy(
            update={'description': LONG_DESCRIPTION}
        )
        request = request_for(entry=entry, tmp_path=tmp_path)

        loading_screen.consent_answer(request=request, events=())

        assert 'next' in loading_screen.consent_labels
        assert (
            loading_screen.consent_answer(request=request, events=(key_down(pygame.K_p),))
            == 'plain'
        )

    def test_a_window_too_short_for_any_line_offers_only_the_plain_font(self, tmp_path):
        """Nothing of the face can be shown, so nothing can be agreed to: Plain font alone."""
        size = (320, 60)
        surface = pygame.Surface(size)
        loading_screen = LoadingScreen(screen=surface)
        request = request_for(entry=fetch_only_entry(), tmp_path=tmp_path)

        loading_screen.consent_answer(request=request, events=())

        assert loading_screen.consent_labels == {'plain': 'P: Plain font'}
        assert (
            loading_screen.consent_answer(request=request, events=(key_down(pygame.K_d),)) is None
        )
        buttons_top = loading_screen.choice_areas['plain'].top
        assert rows_from(surface, top=buttons_top - MARGIN) == rows_from(
            buttons_alone(size=size, labels=loading_screen.consent_labels),
            top=buttons_top - MARGIN,
        )

    def long_prompt(self, *, tmp_path: Path) -> tuple[LoadingScreen, FontRequest]:
        """Make a 320x240 consent prompt long enough to page, drawn once.

        Returns:
            The screen and the request it asks about.
        """
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))
        entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path).model_copy(
            update={'description': LONG_DESCRIPTION}
        )
        request = request_for(entry=entry, tmp_path=tmp_path)
        loading_screen.consent_answer(request=request, events=())
        return loading_screen, request

    def test_paging_with_n_never_answers_even_twice_in_one_frame(self, tmp_path):
        """N, N in one frame turns one page and answers nothing (review N1)."""
        loading_screen, request = self.long_prompt(tmp_path=tmp_path)
        pages_before = loading_screen.consent_page

        answer = loading_screen.consent_answer(
            request=request, events=(key_down(pygame.K_n), key_down(pygame.K_n))
        )

        assert answer is None
        assert loading_screen.consent_page == pages_before + 1

    def test_a_held_n_pages_to_the_end_and_never_answers(self, tmp_path):
        """Key repeat sends N every frame: it stops on the last page, never storing an answer."""
        loading_screen, request = self.long_prompt(tmp_path=tmp_path)

        answers = [
            loading_screen.consent_answer(request=request, events=(key_down(pygame.K_n),))
            for _frame in range(20)
        ]

        assert answers == [None] * 20
        assert 'never_ask' in loading_screen.consent_labels
        assert 'next' not in loading_screen.consent_labels

    def test_a_press_after_a_page_turn_in_the_same_frame_is_ignored(self, tmp_path):
        """The page the press would answer was never drawn: nothing after the turn counts."""
        loading_screen, request = self.long_prompt(tmp_path=tmp_path)
        before_last = loading_screen.consent_page
        while 'next' in loading_screen.consent_labels:
            before_last = loading_screen.consent_page
            loading_screen.consent_answer(request=request, events=(key_down(pygame.K_n),))
        loading_screen.consent_answer(request=request, events=(key_down(pygame.K_b),))
        assert loading_screen.consent_page == before_last

        answer = loading_screen.consent_answer(
            request=request, events=(key_down(pygame.K_n), key_down(pygame.K_d))
        )

        assert answer is None

    def test_previous_goes_back_a_page(self, tmp_path):
        """B, as on the browser's prompt, turns back to the page shown before."""
        surface = pygame.Surface((320, 240))
        loading_screen = LoadingScreen(screen=surface)
        entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path).model_copy(
            update={'description': LONG_DESCRIPTION}
        )
        request = request_for(entry=entry, tmp_path=tmp_path)
        loading_screen.consent_answer(request=request, events=())
        first = rows_from(surface, top=0)

        loading_screen.consent_answer(request=request, events=(key_down(pygame.K_n),))
        assert rows_from(surface, top=0) != first
        assert loading_screen.consent_labels['previous'] == PREVIOUS_PAGE_LABEL
        loading_screen.consent_answer(request=request, events=(key_down(pygame.K_b),))

        assert rows_from(surface, top=0) == first
        assert 'previous' not in loading_screen.consent_labels


def test_nothing_is_listed_or_reported_where_not_one_line_fits(tmp_path):
    """Review I2: a space smaller than a line holds nothing, never a line cut through."""
    font = core_font(size=DETAIL_SIZE)
    requests = many_requests(count=2, tmp_path=tmp_path)

    assert prompt_pages(requests=requests, font=font, width=10_000, height=3) == ()
    assert fitted_report(report=('a line',), font=font, width=10_000, height=3) == ()


def test_a_report_cut_short_says_where_the_rest_is():
    """Review I2: a report taller than its space ends with where the whole report is."""
    font = core_font(size=DETAIL_SIZE)
    report = tuple(f'line {index}' for index in range(40))

    drawn = fitted_report(report=report, font=font, width=304, height=120)

    assert drawn[-1] == REPORT_CUT_NOTE
    assert len(drawn) * line_height(font=font) <= 120
    assert drawn[:-1] == report[: len(drawn) - 1]


def consent_requests(*, count: int, tmp_path: Path) -> tuple[FontRequest, ...]:
    """Make ``count`` distinct fetch-only faces a page can download (each needs the player's yes).

    Returns:
        The requests.
    """
    base = readable_fetch_only_entry()
    return tuple(
        request_for(
            entry=base.model_copy(
                update={'id': f'standin-only-{index}', 'family': f'Stand-in Only Number {index}'}
            ),
            tmp_path=tmp_path,
        )
        for index in range(count)
    )


def unblanked(pages: Sequence[Sequence[str]]) -> list[str]:
    """Read pages' lines in order without the blank lines between fonts.

    Returns:
        The lines.
    """
    return [line for page in pages for line in page if line]


def test_a_summary_keeps_the_faces_name_and_license_name(tmp_path):
    """Re-review R1: a face folded to one line still says what it is and under which license."""
    request = request_for(entry=fetched_entry(), tmp_path=tmp_path)
    entry = request.entry

    assert font_summary_line(request=request) == (
        f'{entry.family}: {kilobytes(len(FONT_CONTENT))} KB from {face_site(request=request)}, '
        f'{license_name(spdx=entry.license.spdx)}'
    )


def test_the_prompts_list_is_whole_when_it_fits_else_summarized_but_never_a_yes(tmp_path):
    """Re-review R1: all lines if they fit, else one line for each face that needs no yes."""
    font = core_font(size=DETAIL_SIZE)
    plain = many_requests(count=6, tmp_path=tmp_path)
    (consent,) = consent_requests(count=1, tmp_path=tmp_path)
    requests = (*plain[:3], consent, *plain[3:])
    line_step = line_height(font=font)
    consent_lines = font_description_lines(request=consent)

    assert prompt_pages(requests=requests, font=font, width=10_000, height=10_000) == (
        download_list_lines(requests=requests),
    )
    # Six summaries, the consent face in full, and a blank line between each two fonts
    space = (6 + len(consent_lines) + 6) * line_step
    (page,) = prompt_pages(requests=requests, font=font, width=10_000, height=space)
    summaries = [font_summary_line(request=request) for request in plain]
    assert unblanked([page]) == [*summaries[:3], *consent_lines, *summaries[3:]]


def test_the_layout_reserves_the_paged_titles_widest_form():
    """The room kept for the paged title is that title at the most pages a prompt shows."""
    assert DOWNLOAD_PROMPT_PAGED_TITLE.format(page=999, pages=999) == WIDEST_PAGED_TITLE


@pytest.mark.parametrize('lines_per_page', [3, 5, 9, 40])
def test_paged_lists_drop_nothing_and_each_page_fits(tmp_path, lines_per_page):
    """Re-review R1: pages hold every line the one-page list would (summaries and whole yeses)."""
    font = core_font(size=DETAIL_SIZE)
    width = 304
    requests = (
        *consent_requests(count=4, tmp_path=tmp_path),
        *many_requests(count=8, tmp_path=tmp_path),
    )
    height = lines_per_page * line_height(font=font)

    pages = prompt_pages(requests=requests, font=font, width=width, height=height)

    expected = [
        piece
        for request in requests
        for line in (
            font_description_lines(request=request)
            if request.entry.fetch_only
            else (font_summary_line(request=request),)
        )
        for piece in wrapped(font=font, text=line, width=width)
    ]
    assert unblanked(pages) == expected
    assert all(0 < len(page) <= lines_per_page for page in pages)
    assert all(page[0] and page[-1] for page in pages)


def test_a_face_the_browser_cannot_download_is_named_so_and_left_out_of_the_total(tmp_path):
    """Review M2: its reason is shown, and its bytes are neither promised nor counted."""
    readable = many_requests(count=2, tmp_path=tmp_path)
    unreadable = request_for(entry=unreadable_entry(), tmp_path=tmp_path)

    described = font_description_lines(request=unreadable)
    lines = download_prompt_lines(requests=(*readable, unreadable))

    assert described == (
        'Stand-in GitLab Mono',
        (
            'This font cannot be downloaded in a browser, so a substitute font draws its text: '
            "GitLab's raw files allow no cross-site reads (no Access-Control-Allow-Origin), so a "
            'browser page cannot read them'
        ),
    )
    assert lines[-1] == f'{SUBSTITUTE_NOTE} ({kilobytes(2 * len(FONT_CONTENT))} KB in all)'
    assert font_summary_line(request=unreadable) == (
        'Stand-in GitLab Mono: cannot be downloaded in a browser'
    )
    # One downloadable face beside it: no total to state
    assert download_prompt_lines(requests=(readable[0], unreadable))[-1] == SUBSTITUTE_NOTE


def mouse_click(position: tuple[int, int]) -> pygame.event.Event:
    """Make a left-button press at a position, as the mouse sends it.

    Returns:
        The event.
    """
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=position)


class PromptDriver(BaseModel):
    """One paged prompt, frame by frame: what a frame answers, its buttons and their areas."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    frame: Callable[[Sequence[pygame.event.Event]], str | None]
    labels: Callable[[], Mapping[str, str]]
    areas: Callable[[], Mapping[str, pygame.Rect]]


VERY_LONG_DESCRIPTION = ' '.join([LONG_DESCRIPTION] * 4)
# Frames between a double-click's two presses that the tests try: the same frame, the next, a few
DOUBLE_CLICK_GAPS = [0, 1, 2, 5]


@pytest.mark.draws_frames
class TestADoubleClickOnNextNeverAnswers:
    """Review F1: Next's spot on the page before the last is an answer's on the last page."""

    @staticmethod
    def consent_prompt(*, tmp_path: Path) -> PromptDriver:
        """Drive a 320x240 consent prompt for a face whose text takes three pages or more.

        Returns:
            The driver.
        """
        entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path).model_copy(
            update={'description': VERY_LONG_DESCRIPTION}
        )
        request = request_for(entry=entry, tmp_path=tmp_path)
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))

        def frame(events: Sequence[pygame.event.Event]) -> str | None:
            return loading_screen.consent_answer(request=request, events=events)

        return PromptDriver(
            frame=frame,
            labels=lambda: loading_screen.consent_labels,
            areas=lambda: loading_screen.choice_areas,
        )

    @staticmethod
    def browser_prompt(*, tmp_path: Path) -> PromptDriver:
        """Drive a 640x480 browser prompt whose list takes three pages or more.

        At 640 pixels the last page's buttons stay on one row, so Download stands where Next
        stood (at 320 they take two rows and the spot is empty).

        Returns:
            The driver.
        """
        requests = (
            *consent_requests(count=4, tmp_path=tmp_path),
            *many_requests(count=16, tmp_path=tmp_path),
        )
        loading_screen = LoadingScreen(screen=pygame.Surface((640, 480)))

        def frame(events: Sequence[pygame.event.Event]) -> str | None:
            return loading_screen.download_answer(requests=requests, events=events)

        return PromptDriver(
            frame=frame,
            labels=lambda: loading_screen.download_labels,
            areas=lambda: loading_screen.download_choice_areas,
        )

    @pytest.mark.parametrize('prompt', ['consent', 'browser'])
    @pytest.mark.parametrize('gap', DOUBLE_CLICK_GAPS)
    def test_a_double_click_on_the_last_next_never_answers(self, tmp_path, prompt, gap):
        """Two clicks on Next from the page before the last, ``gap`` frames apart: no answer."""
        make = self.consent_prompt if prompt == 'consent' else self.browser_prompt
        # A first copy counts the pages and shows where the last page's answers are
        probe = make(tmp_path=tmp_path)
        probe.frame(())
        pages = 1
        while 'next' in probe.labels():
            probe.frame((mouse_click(probe.areas()['next'].center),))
            pages += 1
        assert pages >= 3
        driver = make(tmp_path=tmp_path)
        driver.frame(())
        for _page in range(pages - 2):
            driver.frame((mouse_click(driver.areas()['next'].center),))
        position = driver.areas()['next'].center
        # The second click lands on an answer of the last page: the defect's own spot
        assert any(
            area.collidepoint(position)
            for button, area in probe.areas().items()
            if button not in {'next', 'previous'}
        )

        if gap == 0:
            answers = [driver.frame((mouse_click(position), mouse_click(position)))]
        else:
            answers = [driver.frame((mouse_click(position),))]
            answers.extend(driver.frame(()) for _frame in range(gap - 1))
            answers.append(driver.frame((mouse_click(position),)))

        assert answers == [None] * len(answers)
        assert 'next' not in driver.labels()

    @pytest.mark.parametrize('frames_a_second', [60, 120, 240])
    def test_the_hold_is_half_a_second_whatever_the_frame_rate(
        self, tmp_path, mocker, frames_a_second
    ):
        """Review F3: the hold is time, so a fast display (a 120 Hz browser tick) holds as long.

        A click on Download is passed over until ``PAGE_TURN_ANSWER_HOLD_SECONDS`` after the
        page turn, frame after frame, then answers. The test clock does not advance on its own:
        each frame moves the patched counter by one frame's time.
        """
        now = [100.0]
        mocker.patch('glitchygames.clock.raw_counter_seconds', side_effect=lambda: now[0])
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))
        requests = consent_requests(count=5, tmp_path=tmp_path)
        loading_screen.download_answer(requests=requests, events=())
        for _page in range(PAGE_LIMIT):
            if 'next' not in loading_screen.download_labels:
                break
            loading_screen.download_answer(
                requests=requests,
                events=(mouse_click(loading_screen.download_choice_areas['next'].center),),
            )
        turned_at = now[0]
        download = loading_screen.download_choice_areas['download'].center
        held_frames = 0

        answer = None
        while answer is None:
            now[0] += 1 / frames_a_second
            answer = loading_screen.download_answer(
                requests=requests, events=(mouse_click(download),)
            )
            held_frames += answer is None
            assert held_frames <= frames_a_second

        assert answer == 'download'
        assert now[0] - turned_at >= PAGE_TURN_ANSWER_HOLD_SECONDS
        assert now[0] - turned_at < PAGE_TURN_ANSWER_HOLD_SECONDS + 2 / frames_a_second

    def test_a_screen_given_its_own_counter_holds_on_it(self, tmp_path):
        """The counter is a parameter (CLAUDE.md's clocks rule); None reads the raw counter."""
        now = [0.0]
        loading_screen = LoadingScreen(screen=pygame.Surface((640, 480)), counter=lambda: now[0])
        requests = consent_requests(count=1, tmp_path=tmp_path)
        loading_screen.download_answer(requests=requests, events=())
        download = loading_screen.download_choice_areas['download'].center
        loading_screen.answer_hold_ends_at = PAGE_TURN_ANSWER_HOLD_SECONDS

        held = loading_screen.download_answer(requests=requests, events=(mouse_click(download),))
        now[0] = PAGE_TURN_ANSWER_HOLD_SECONDS

        assert held is None
        assert (
            loading_screen.download_answer(requests=requests, events=(mouse_click(download),))
            == 'download'
        )

    def test_a_page_turn_is_never_held(self, tmp_path):
        """Only answers wait: Previous and Next turn at once, frame after frame."""
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))
        requests = consent_requests(count=6, tmp_path=tmp_path)
        loading_screen.download_answer(requests=requests, events=())

        loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_n),))
        loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_n),))
        loading_screen.download_answer(requests=requests, events=(key_down(pygame.K_b),))

        assert loading_screen.download_page == 1


# --- a gamepad answers the font screens (the owner, 2026-12-08: "do it now")


# The most pages a test turns through before it fails (a page turn that never happens)
PAGE_LIMIT = 50


def pad_press(button: int) -> pygame.event.Event:
    """Make a game controller's button press, as SDL sends it for an opened mapped pad.

    Returns:
        The event (the stand-in pad's instance id).
    """
    return pygame.event.Event(
        pygame.CONTROLLERBUTTONDOWN, button=button, instance_id=STAND_IN_PAD.instance_id
    )


@pytest.mark.draws_frames
class TestAGamepadAnswersTheFontScreens:
    """A/Start says yes, B/Back no, shoulders and the d-pad turn pages, Y says don't ask again."""

    @staticmethod
    def paged_consent_prompt(*, tmp_path: Path) -> tuple[LoadingScreen, FontRequest]:
        """Make a 320x240 consent prompt whose text takes several pages, drawn once.

        Returns:
            The screen and its request.
        """
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))
        entry = entry_with_a_copyright(entry=fetch_only_entry(), folder=tmp_path).model_copy(
            update={'description': VERY_LONG_DESCRIPTION}
        )
        request = request_for(entry=entry, tmp_path=tmp_path)
        loading_screen.consent_answer(request=request, events=())
        return loading_screen, request

    @pytest.mark.parametrize(
        ('button', 'answer'),
        [
            (pygame.CONTROLLER_BUTTON_A, 'download'),
            (pygame.CONTROLLER_BUTTON_START, 'download'),
            (pygame.CONTROLLER_BUTTON_B, 'plain'),
            (pygame.CONTROLLER_BUTTON_BACK, 'plain'),
            (pygame.CONTROLLER_BUTTON_Y, 'never_ask'),
        ],
    )
    def test_the_consent_prompt_answers_on_its_last_page(self, tmp_path, button, answer):
        loading_screen, request = self.paged_consent_prompt(tmp_path=tmp_path)
        for _page in range(PAGE_LIMIT):
            if 'next' not in loading_screen.consent_labels:
                break
            loading_screen.consent_answer(
                request=request, events=(pad_press(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER),)
            )
        assert 'next' not in loading_screen.consent_labels

        assert loading_screen.consent_answer(request=request, events=(pad_press(button),)) == (
            answer
        )

    @pytest.mark.parametrize(
        'button',
        [pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_START, pygame.CONTROLLER_BUTTON_Y],
    )
    def test_a_yes_or_dont_ask_again_answers_nothing_before_the_last_page(self, tmp_path, button):
        loading_screen, request = self.paged_consent_prompt(tmp_path=tmp_path)

        assert loading_screen.consent_answer(request=request, events=(pad_press(button),)) is None
        assert loading_screen.consent_page == 0

    @pytest.mark.parametrize(
        ('forward', 'back'),
        [
            (pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, pygame.CONTROLLER_BUTTON_LEFTSHOULDER),
            (pygame.CONTROLLER_BUTTON_DPAD_RIGHT, pygame.CONTROLLER_BUTTON_DPAD_LEFT),
        ],
        ids=['shoulders', 'd-pad'],
    )
    def test_the_shoulders_and_the_d_pad_turn_the_pages(self, tmp_path, forward, back):
        loading_screen, request = self.paged_consent_prompt(tmp_path=tmp_path)

        loading_screen.consent_answer(request=request, events=(pad_press(forward),))
        loading_screen.consent_answer(request=request, events=(pad_press(forward),))
        loading_screen.consent_answer(request=request, events=(pad_press(back),))

        assert loading_screen.consent_page == 1

    def test_a_press_after_a_page_turn_in_one_frame_answers_nothing(self, tmp_path):
        """N1 on the pad: turning onto the last page and pressing A in one frame is no yes."""
        loading_screen, request = self.paged_consent_prompt(tmp_path=tmp_path)
        for _page in range(PAGE_LIMIT):
            loading_screen.consent_answer(request=request, events=())
            before = loading_screen.consent_page
            answer = loading_screen.consent_answer(
                request=request,
                events=(
                    pad_press(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER),
                    pad_press(pygame.CONTROLLER_BUTTON_A),
                    pad_press(pygame.CONTROLLER_BUTTON_Y),
                ),
            )
            assert answer is None
            assert loading_screen.consent_page == before + 1
            if 'next' not in loading_screen.consent_labels:
                break

    @pytest.mark.parametrize(
        ('button', 'answer'),
        [
            (pygame.CONTROLLER_BUTTON_A, 'download'),
            (pygame.CONTROLLER_BUTTON_START, 'download'),
            (pygame.CONTROLLER_BUTTON_B, 'play_without'),
            (pygame.CONTROLLER_BUTTON_BACK, 'play_without'),
            (pygame.CONTROLLER_BUTTON_Y, None),
        ],
    )
    def test_the_browsers_prompt_answers(self, tmp_path, button, answer):
        loading_screen = LoadingScreen(screen=pygame.Surface((640, 480)))
        requests = consent_requests(count=1, tmp_path=tmp_path)
        loading_screen.download_answer(requests=requests, events=())
        assert 'next' not in loading_screen.download_labels

        assert (
            loading_screen.download_answer(requests=requests, events=(pad_press(button),)) == answer
        )

    def test_the_browsers_paged_prompt_turns_with_the_pad_and_says_yes_only_at_its_end(
        self, tmp_path
    ):
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))
        requests = consent_requests(count=6, tmp_path=tmp_path)
        loading_screen.download_answer(requests=requests, events=())

        assert (
            loading_screen.download_answer(
                requests=requests, events=(pad_press(pygame.CONTROLLER_BUTTON_A),)
            )
            is None
        )
        for _page in range(PAGE_LIMIT):
            if 'next' not in loading_screen.download_labels:
                break
            loading_screen.download_answer(
                requests=requests, events=(pad_press(pygame.CONTROLLER_BUTTON_DPAD_RIGHT),)
            )
        assert 'next' not in loading_screen.download_labels
        assert (
            loading_screen.download_answer(
                requests=requests, events=(pad_press(pygame.CONTROLLER_BUTTON_A),)
            )
            == 'download'
        )

    @pytest.mark.parametrize(
        ('button', 'answer'),
        [
            (pygame.CONTROLLER_BUTTON_A, 'substitute'),
            (pygame.CONTROLLER_BUTTON_START, 'substitute'),
            (pygame.CONTROLLER_BUTTON_B, None),
        ],
    )
    def test_the_substitute_button_answers_to_a_and_start(self, button, answer):
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))

        assert (
            loading_screen.substitute_answer(report=('Missing',), events=(pad_press(button),))
            == answer
        )

    def test_any_pad_button_dismisses_the_report(self):
        loading_screen = LoadingScreen(screen=pygame.Surface((320, 240)))

        assert loading_screen.report_dismissed(
            report=('Missing',), events=(pad_press(pygame.CONTROLLER_BUTTON_X),)
        )


def pad_engine(
    mocker: MockerFixture, *, game: type[Scene], extra_arguments: tuple[str, ...] = ()
) -> GoldenTraceEngine:
    """Construct a real engine for ``game``, the stand-in stick and pad plugged in from its start.

    Returns:
        GoldenTraceEngine: The engine (not started).
    """
    mocker.patch.object(sys, 'argv', [COMMAND_NAME, *ENGINE_ARGUMENTS, *extra_arguments])
    return GoldenTraceEngine(game=game, stand_in_devices=[STAND_IN_STICK, STAND_IN_PAD])


class PadAtTheScreen:
    """Where a screen first ran: the pad's device as the engine held it, then the pad's press.

    Patched over one ``LoadingScreen`` method (or the engine's power-on): at its first call it
    notes the engine's stand-in pad (None when not opened yet) and posts ``button`` from the
    pad, which the screen's next frame pumps, as SDL queues a press of an opened pad.
    """

    def __init__(self, *, engine: GameEngine, original: Callable[..., Any], button: int) -> None:
        """Watch ``engine``; call ``original`` for every call."""
        self.engine = engine
        self.original = original
        self.button = button
        self.calls = 0
        self.device_at_first_call: Any = None
        self.results: list[Any] = []

    def __get__(self, instance: object, owner: type | None = None) -> Callable[..., Any]:
        """Bind to the screen as the method it stands over (patched over a class's method).

        Returns:
            The watcher, called with the screen first.
        """
        return functools.partial(self, instance)

    def __call__(self, *arguments: Any, **keyword_arguments: Any) -> Any:
        """Note the pad and post its press at the first call, then run the screen.

        Returns:
            What the screen returns.
        """
        if self.calls == 0:
            self.device_at_first_call = self.engine.input_devices.get(
                instance_id=STAND_IN_PAD.instance_id
            )
            pygame.event.post(pad_press(self.button))
        self.calls += 1
        result = self.original(*arguments, **keyword_arguments)
        self.results.append(result)
        return result


def pad_at(
    mocker: MockerFixture, *, engine: GameEngine, owner: object, name: str, button: int
) -> PadAtTheScreen:
    """Patch ``owner.name`` with a ``PadAtTheScreen`` over it.

    Returns:
        The watcher.
    """
    watcher = PadAtTheScreen(engine=engine, original=getattr(owner, name), button=button)
    mocker.patch.object(owner, name, watcher)
    return watcher


@pytest.mark.usefixtures('engine_run_environment', 'loading_game_package', 'cache_root')
class TestThePadIsOpenBeforeTheFontStep:
    """Devices open before the power-on and the font screens; the game gets the same ones."""

    @pytest.fixture
    def someone_to_answer(self, mocker: MockerFixture) -> None:
        """A player at the window (the dummy driver has none; the screens are what is tested)."""
        mocker.patch.object(loader_module, 'player_can_answer', return_value=True)

    @staticmethod
    def opened_controllers(mocker: MockerFixture) -> Any:
        """Spy on every controller the devices door opens.

        Returns:
            The spy.
        """
        return mocker.spy(type(active_sources().devices()), 'open_controller')

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('someone_to_answer', 'downloads_allowed')
    @pytest.mark.expected_log('WARNING', 'game.fonts', FETCH_ONLY_ID)
    def test_the_desktop_consent_prompt_reads_the_pad_and_the_game_gets_the_same_pad(
        self, loading_game_package, hosts, mocker
    ):
        engine = pad_engine(
            mocker, game=loading_game(package=loading_game_package, fonts=(FETCH_ONLY_ID,))
        )
        opens = self.opened_controllers(mocker)
        prompt = pad_at(
            mocker,
            engine=engine,
            owner=LoadingScreen,
            name='consent_answer',
            button=pygame.CONTROLLER_BUTTON_B,
        )

        engine.start()

        assert prompt.device_at_first_call is not None
        assert prompt.results[-1] == 'plain'
        assert built_game(engine) is not None
        assert engine.input_devices.get(instance_id=STAND_IN_PAD.instance_id) is (
            prompt.device_at_first_call
        )
        assert opens.call_count == 1

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('someone_to_answer', 'downloads_allowed')
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_the_desktop_report_is_dismissed_by_the_pad(self, loading_game_package, hosts, mocker):
        mocker.patch('glitchygames.clock.raw_sleep')
        hosts.jsdelivr_files.clear()
        engine = pad_engine(mocker, game=loading_game(package=loading_game_package))
        report = pad_at(
            mocker,
            engine=engine,
            owner=LoadingScreen,
            name='report_dismissed',
            button=pygame.CONTROLLER_BUTTON_A,
        )

        with pytest.raises(SystemExit) as exit_information:
            engine.start()

        assert exit_information.value.code == ExitCode.SERVICE_UNAVAILABLE
        assert report.device_at_first_call is not None
        assert report.results[-1] is True

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(reason='the power-on picture follows the real counter')
    def test_the_power_on_is_skipped_by_the_pad(self, loading_game_package, mocker):
        engine = pad_engine(mocker, game=loading_game(package=loading_game_package, fonts=()))
        mocker.patch.object(engine, '_power_on_plays', return_value=True)
        mocker.patch.object(engine, '_power_on_sound_cues', return_value=None)
        power_on = pad_at(
            mocker,
            engine=engine,
            owner=game_engine_module,
            name='play_power_on',
            button=pygame.CONTROLLER_BUTTON_START,
        )

        engine.start()

        assert power_on.device_at_first_call is not None
        assert power_on.results == [PowerOnOutcome.SKIPPED]
        assert built_game(engine) is not None

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('downloads_allowed')
    @pytest.mark.expected_log('WARNING', 'game.fonts', SUBSTITUTED_FETCHED_WORDS, count=1)
    def test_the_browsers_prompt_reads_the_pad(self, loading_game_package, hosts, mocker):
        mocker.patch.object(loader_module, 'asks_before_downloading', return_value=True)
        mocker.patch.object(loader_module, 'player_can_answer', return_value=True)
        engine = pad_engine(mocker, game=loading_game(package=loading_game_package))
        opens = self.opened_controllers(mocker)
        prompt = pad_at(
            mocker,
            engine=engine,
            owner=LoadingScreen,
            name='download_answer',
            button=pygame.CONTROLLER_BUTTON_B,
        )

        async def wait_for_tick() -> float:
            await asyncio.sleep(0)
            return 0.0

        asyncio.run(engine.start_async(wait_for_tick=wait_for_tick))

        assert prompt.device_at_first_call is not None
        assert prompt.results[-1] == 'play_without'
        assert built_game(engine) is not None
        assert engine.input_devices.get(instance_id=STAND_IN_PAD.instance_id) is (
            prompt.device_at_first_call
        )
        assert opens.call_count == 1

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    def test_a_recording_with_the_pad_after_a_loading_screen_equals_one_with_everything_cached(
        self, loading_game_package, hosts, tmp_path, mocker
    ):
        """Opening the devices before the font step changes nothing a recording holds.

        The door's answers and opened devices are in the header (taken as recording starts,
        after the game is built), the same whether the devices opened before a loading screen
        or with the game; the frames are the same too, so the replay is exact.
        """
        mocker.patch('glitchygames.clock.raw_sleep')
        demo_runs.serve_fixed_frame_time(mocker=mocker)
        recordings: list[dict[str, Any]] = []
        for run in ('after-loading', 'all-cached'):
            path = tmp_path / f'{run}.jsonl.gz'
            engine = pad_engine(
                mocker,
                game=loading_game(package=loading_game_package),
                extra_arguments=('--record-trace', str(path), '--random-seed', '7'),
            )
            engine.start()
            trace = read_trace_result(path=path).trace
            for frame in trace['frames']:
                del frame['processing_seconds']
            recordings.append(trace)
        after_loading, all_cached = recordings

        assert hosts.requested == [FETCHED_URL]
        assert after_loading[DEVICES_HEADER_FIELD] == all_cached[DEVICES_HEADER_FIELD]
        # The pad on both layers (its controller, then its joystick view) and the stick
        assert {device['instance_id'] for device in after_loading[DEVICES_HEADER_FIELD]} == {
            STAND_IN_STICK.instance_id,
            STAND_IN_PAD.instance_id,
        }
        assert after_loading[DEVICE_ENUMERATION_FIELD] == all_cached[DEVICE_ENUMERATION_FIELD]
        assert after_loading['frames'] == all_cached['frames']

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('someone_to_answer', 'downloads_allowed')
    @pytest.mark.expected_log('WARNING', 'game.fonts', FETCH_ONLY_ID)
    def test_a_pad_pulled_out_during_the_font_step_is_gone_from_the_game(
        self, loading_game_package, hosts, mocker
    ):
        """Device events the screens pump reach the managers, as the game's frames hand them."""
        engine = pad_engine(
            mocker, game=loading_game(package=loading_game_package, fonts=(FETCH_ONLY_ID,))
        )
        original = LoadingScreen.consent_answer
        posted: list[str] = []

        def pull_the_pad_out_then_answer(
            screen: LoadingScreen, *, request: FontRequest, events: Sequence[pygame.event.Event]
        ) -> str | None:
            if not posted:
                instance_id = STAND_IN_PAD.instance_id
                pygame.event.post(
                    pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id)
                )
                pygame.event.post(
                    pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id)
                )
                posted.append('removed')
            elif (
                len(posted) == 1
                and engine.input_devices.get(instance_id=STAND_IN_PAD.instance_id) is None
            ):
                pygame.event.post(key_down(pygame.K_p))
                posted.append('answered')
            return original(screen, request=request, events=events)

        mocker.patch.object(LoadingScreen, 'consent_answer', pull_the_pad_out_then_answer)

        engine.start()

        assert posted == ['removed', 'answered']
        assert built_game(engine) is not None
        assert engine.input_devices.get(instance_id=STAND_IN_PAD.instance_id) is None
        assert engine.input_devices.get(instance_id=STAND_IN_STICK.instance_id) is not None

    def test_the_screens_pump_the_doors_as_they_are_until_the_devices_open(
        self, loading_game_package, mocker
    ):
        """Before the devices open (a replay never opens them early) a pump is left alone."""
        engine = pad_engine(mocker, game=loading_game(package=loading_game_package, fonts=()))
        doors = active_sources()

        assert engine._pump_before_the_game(inner=doors) is doors
        engine.open_input_devices_before_the_game()
        following = engine._pump_before_the_game(inner=doors)
        assert isinstance(following, DeviceFollowingPump)
        assert following.inner is doors

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed')
    @pytest.mark.parametrize('change', ['pulled', 'added'])
    def test_a_device_pulled_or_added_during_a_recorded_loading_screen_replays(
        self, loading_game_package, hosts, tmp_path, mocker, change
    ):
        """Review F2: the game's devices after a hot-plug in the loader are its replay's too.

        Recording starts after the build, so the device event the loader followed is in no
        frame; the replay must still open the devices the recorded game had.
        """
        mocker.patch('glitchygames.clock.raw_sleep')
        demo_runs.serve_fixed_frame_time(mocker=mocker)
        if change == 'added':
            # Nothing plugged in at the start: the stick arrives during the loading screen
            mocker.patch.object(
                golden_traces_module,
                'stand_in_registry',
                functools.partial(stand_in_registry, plugged_in_at_start=False),
            )
        path = tmp_path / f'{change}.jsonl.gz'
        game = loading_game(package=loading_game_package)
        engine = pad_engine(
            mocker, game=game, extra_arguments=('--record-trace', str(path), '--random-seed', '7')
        )
        # Queued before the start, so the loader's first frame pumps it (the devices are open
        # by then: open_input_devices_before_the_game), before recording starts. SDL counts the
        # devices attached when asked: after the change, one (the stick, at device index 0). The
        # stand-ins repeat their last count, so the change's count is queued as SDL would give it
        registry = active_sources().devices()
        assert isinstance(registry, StandInDeviceRegistry)
        registry.add_enumeration_answers(
            answers=[
                EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=1),
                EnumerationAnswer(call=CONTROLLER_COUNT_CALL, device_index=None, value=1),
            ]
        )
        if change == 'pulled':
            instance_id = STAND_IN_PAD.instance_id
            pygame.event.post(
                pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id)
            )
            pygame.event.post(pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id))
        else:
            pygame.event.post(
                pygame.event.Event(pygame.JOYDEVICEADDED, device_index=STAND_IN_STICK.device_index)
            )
        draws = mocker.spy(LoadingScreen, 'draw_progress')
        recorded_game_devices: list[set[int]] = []
        build = GoldenTraceEngine._build_game

        def note_the_devices_at_the_build(
            built_engine: GoldenTraceEngine, *, paced_by_timer: bool
        ) -> None:
            build(built_engine, paced_by_timer=paced_by_timer)
            recorded_game_devices.append({
                device.instance_id for device in built_engine.input_devices
            })

        build_patch = mocker.patch.object(
            GoldenTraceEngine, '_build_game', note_the_devices_at_the_build
        )

        engine.start()
        mocker.stop(build_patch)
        recorded_device_events = [
            record['type']
            for frame in read_trace_result(path=path).trace['frames']
            for batch in frame.get('event_batches', [])
            for record in batch
            if record['type'] in JOYSTICK_DEVICE_EVENTS | CONTROLLER_DEVICE_EVENTS
        ]
        replay_devices: list[set[int]] = []
        initialize = GoldenTraceEngine._initialize_event_managers

        def note_the_replays_devices(replay_engine: GoldenTraceEngine) -> None:
            initialize(replay_engine)
            replay_devices.append({device.instance_id for device in replay_engine.input_devices})

        mocker.patch.object(
            GoldenTraceEngine, '_initialize_event_managers', note_the_replays_devices
        )
        replay = replay_through_engine(mocker=mocker, scene_class=game, path=path)

        assert draws.call_count >= 1
        # The loader followed the device event: no frame of the recording holds it
        assert recorded_device_events == []
        # Pulled: the pad went and the stick stayed; added: the stick came, alone
        expected = {STAND_IN_STICK.instance_id}
        assert recorded_game_devices == [expected]
        assert replay_devices == [expected]
        assert replay.exit_status == ExitCode.SUCCESS, replay.result.divergence

    @pytest.mark.draws_frames
    def test_the_engine_is_handed_to_the_scene_manager_once_per_start(
        self, loading_game_package, mocker, caplog
    ):
        """Review M1: the setter's lines are logged once, though the devices open first."""
        caplog.set_level(logging.INFO)
        engine = pad_engine(mocker, game=loading_game(package=loading_game_package, fonts=()))

        engine.start()

        assert built_game(engine) is not None
        assert caplog.text.count('Screen update type') == 1

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.usefixtures('downloads_allowed', 'hosts')
    def test_a_recording_that_reopens_its_devices_hands_the_engine_over_once(
        self, loading_game_package, tmp_path, mocker, caplog
    ):
        """Review M1a: the F2 reopen does not hand the engine to the scene manager again."""
        caplog.set_level(logging.INFO)
        mocker.patch('glitchygames.clock.raw_sleep')
        demo_runs.serve_fixed_frame_time(mocker=mocker)
        game = loading_game(package=loading_game_package)
        engine = pad_engine(
            mocker,
            game=game,
            extra_arguments=('--record-trace', str(tmp_path / 'run.jsonl.gz')),
        )
        reopen = mocker.spy(GoldenTraceEngine, 'open_input_devices_before_the_game')
        # A pad pulled before the build: the recorded run opens its devices again there
        instance_id = STAND_IN_PAD.instance_id
        pygame.event.post(
            pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id)
        )
        pygame.event.post(pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id))

        engine.start()

        assert built_game(engine) is not None
        # The early open and the reopen
        assert reopen.call_count == 2
        assert caplog.text.count('Screen update type') == 1
