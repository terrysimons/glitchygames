"""The wrapper's loader: a game's pre-game work, made ready before the game is built.

plans/2026-12-05-font-library.md, sub-plan 3 (the owner's decisions 1, 10, 11 and 15), made
generic pre-work by the owner on 2026-12-29: this package is not about fonts. The host
(``GameHost.prepare_fonts``, glitchygames/host.py) runs this before it builds the game, after
the CRT power-on has fully ended (its sound included). Two kinds of work run, in this order, behind
one screen: the fonts a game declares (``Scene.FONTS`` and a catalog ``--font-name``) are on disk
before any of its code asks for one (rules 1 to 7), then its declared sounds are compiled
(rule 8). Nothing here runs inside a game frame. This module decides and drives; it draws nothing
itself. The screens are ``FontScreens`` (glitchygames/loading/loading_screen.py's
``LoadingScreen``).

Rules:

1. The plan (``plan_declared_fonts``) is ``resolver.missing_fonts`` of ``declared_font_ids``. An
   empty plan (every declared font cached or bundled, as for every game declaring none: Vera is
   bundled) starts the game at once: no screen, no event pumped, nothing drawn.
2. A face whose catalog entry is fetch-only (its license forbids our redistributing it) is never
   downloaded without the player's yes (decision 10). When the plan holds one, downloads are
   allowed and someone can answer (``player_can_answer``: not ``--headless``, not the dummy
   driver), the screen asks first, per face, before any connection: "Download it", "Plain font",
   or the plain font and don't ask again (stored in the font cache's own folder,
   ``<root>/fonts/font-consent.toml``, never in the package). The file is read only when the plan
   holds a fetch-only face, and written with the font cache's atomic write. A file that cannot be
   read or is not a list of face ids remembers nothing (one WARNING naming it; every face is asked
   again), and an answer the cache cannot keep still applies to this run (one WARNING): neither
   ever stops the start. No font cache clear forgets these answers (``font_cache`` rule 9 says
   why). A face the player declined, now or for good, is
   drawn by the fallback whatever ``--missing-fonts`` says: the player's answer is the override.
   Where no one can be asked, a fetch-only face is not fetched, and is missing (rule 5).
   Redistributable faces are fetched without asking.
3. A session exists only when ``downloads.reason_there_is_no_session`` (the one decision) gives
   no reason: something is missing, downloads are allowed and the cache can store (enabled and not
   read-only: ``loading_screen_needed``). The loader then imports the session module and makes it
   with ``session.font_download_session`` (``_session_for``); ``FontLoader`` then
   runs one loader frame at a time: pump the events, step the session ``LOADER_STEP_SECONDS``,
   draw the progress line, and on the blocking path sleep what is left of
   ``LOADER_FRAME_SECONDS`` through glitchygames/clock.py. It ends when the session is ``done``
   (never on the bytes reaching their total), on Esc (the downloads are cancelled; nothing
   unfinished is stored), or on a window close (the run then ends normally without building the
   game, as a quit would end it).
4. On the browser's path (``prepare_fonts_async``, under ``GameHost.run_async``: decision 11) the
   session runs on the running loop (``start_on_running_loop``) and every loader frame is one
   awaited tick that also steps it, which is what enforces each download's deadline there. The
   blocking path and the awaited one are one flow (``_prepared``), driven by two frame drivers;
   the blocking driver never suspends, so the flow completes in one send
   (``completed_without_suspending``).
5. After the loader, the plan is asked again: each declared font still missing (a failed
   download, Esc, no connection, downloads off, the cache disabled, a fetch-only face no one could
   be asked about) is one ``FetchFailure`` with its reasons, and ``missing_fonts_outcome`` applies
   decision 15. ``error`` (the default): the game does not start; the report names each font,
   why, and the three fixes (connect and launch again, ``<game> --font-cache-fill``,
   ``<game> --missing-fonts fallback``); it is logged at ERROR, then shown on the screen until the
   player dismisses it, or written to standard error where no one can answer; the engine exits
   with ``ExitCode.SERVICE_UNAVAILABLE``. ``fallback``: the game starts and the fallback chain
   (glitchygames/fonts/fallback.py) draws each missing font. The loader logs each one's reasons at
   INFO and resolves the font at once through the path that draws it (``FontManager``'s
   ``bundled_font_path``, given the reasons), in the game's engine context. So the one WARNING the
   face gets (naming it, why it is missing and the face drawn in its place) is logged before the
   game starts, the game's own lookups find the answer remembered, and a damaged file (Vera
   included) is handled there as anywhere: it never stops the game. The session logs its failures
   at INFO for the same reason. The next launch tries again.
6. It is presentation: it runs before the game is built and before a requested recording starts,
   never in a replay (a replay has no host) and never with downloads off (no session), so nothing
   it draws or reads is recorded; a recording made after a loading screen equals one made with
   everything cached. It keeps no state between runs but the cache and the consent file. Per
   engine context it writes only rule 5's answers under ``fallback`` (the game's own context's
   resolved fonts); a session writes shared cache files only (``session``'s rule 5).
7. In the browser the player chooses (decision 15, Task 17; ``FontStart.asks_before_downloading``,
   which the engine sets from ``asks_before_downloading()``: a page has no command line). When a
   session would be made (rule 3) and a player can answer, the screen first asks, describing
   each font (decision 16: ``loading_screen.download_prompt_lines``), with two choices:
   **Download** makes the download client importable (the page installs httpx2 from its bundle
   only now: ``download_client``; one that cannot be installed is every face's reason), runs
   the session as rule 3 does and then rule 5 with the run's ``--missing-fonts`` (``error``
   unless the page's build passed another); **Play without**
   opens no connection and starts the game as under ``fallback``, each font's reason
   ``PLAYED_WITHOUT_REASON``. That answer is not remembered: the next visit asks again, and once
   the fonts are in the browser's storage nothing is missing and nothing is asked. This one
   prompt is also the player's yes for a fetch-only face (rule 2's per-face prompt is not shown;
   a face the player said never to ask about stays declined). Where rule 5 refuses, the
   browser's report names the fixes a page has (reload, or substitute fonts) and offers **Play
   with substitute fonts**: pressing it starts the game as under ``fallback``; nothing else
   answers it (a missed click must not leave a dead page), and closing the page's window
   refuses the run. Desktop, headless and CI never ask (rule 2's consent prompt aside).
8. Every other kind of work is a ``LoadStep`` (a ``done`` flag, ``step(seconds)`` and ``close()``):
   the font session is one (it has all three), the declared sounds' compile is another
   (``SoundLoadStep``), and the sprite cache will be a third. After the fonts (rules 1 to 7; a
   sound compile needs nothing from a font), each step with work left runs its own frames, the
   same ones on the desktop and in the browser (``StepLoader``): pump the events, step it
   ``LOADER_STEP_SECONDS``, draw its one progress line (``Loading sounds: 3 of 12``), which a step
   may hold back for a grace time (``SoundLoadStep.GRACE_SECONDS``: sounds read back from a warm
   disk cache are over in a few frames and must not flash a screen). The screen
   shows the line of the step that is running; a step with nothing to do shows nothing, and with
   no step having work there is no screen. Esc skips the step (what it did not finish the engine
   finishes before the first scene, ``StartupSounds.finish``) and the steps after it; closing the
   window quits. A step that fails has no failure of its own: a sound that does not compile
   raises as it does in the game's own first request.
"""

from __future__ import annotations

import enum
import logging
import math
import sys
import tomllib
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

import pygame
import tomlkit
from pydantic import BaseModel, ConfigDict, ValidationError

from glitchygames import browser_platform, clock
from glitchygames.fonts.browser_hosts import planned_file_download
from glitchygames.fonts.download_client import download_client_ready
from glitchygames.fonts.downloads import reason_there_is_no_session
from glitchygames.fonts.fetch_results import FetchFailure
from glitchygames.fonts.font_cache import (
    FONTS_FOLDER,
    font_cache_root,
    write_text_atomically,
)
from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.fonts.resolver import (
    FontRequest,
    MissingFontsPolicy,
    declared_font_ids,
    game_font_package,
    missing_fonts,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Sequence
    from pathlib import Path

    from glitchygames.audio.startup import StartupSounds
    from glitchygames.fonts.session import FetchProgress, FontDownloadSession
    from glitchygames.scenes import Scene

log: logging.Logger = logging.getLogger('game.fonts')

# Rule 3: one loader frame, and the slice of it the session's downloads may use (a few
# milliseconds: the rest is the frame's own pacing, so the loop never spins)
LOADER_FRAME_SECONDS: Final[float] = 1.0 / 60.0
LOADER_STEP_SECONDS: Final[float] = 0.004
BYTES_PER_KILOBYTE: Final[int] = 1024

# Rule 2: the consent file under the font cache root, and its one key
CONSENT_FILE_NAME: Final[str] = 'font-consent.toml'
NEVER_ASK_KEY: Final[str] = 'never_ask'

# Rule 5: why a declared font is still missing, when no download said why
CANCELLED_REASON: Final[str] = 'loading was cancelled (Esc) before it arrived'
# Rule 7: the player chose Play without at the browser's prompt
PLAYED_WITHOUT_REASON: Final[str] = 'the player chose to play without downloading it'
# Rule 2: a fetch-only face where no one can be asked (headless, the dummy driver)
CONSENT_NOT_ASKED_REASON: Final[str] = (
    "its license lets it be downloaded only with the player's yes, which this run cannot ask "
    '(no window to answer in)'
)
NOT_DOWNLOADED_REASON: Final[str] = 'it was not downloaded'

type ConsentChoice = Literal['download', 'plain', 'never_ask']
# Rule 7: the browser's prompt, and its error screen's choices
type DownloadChoice = Literal['download', 'play_without']
type SubstituteChoice = Literal['substitute']
type EventPump = Callable[[], Sequence[pygame.event.Event]]


class LoaderResult(BaseModel):
    """How a loader ended (rule 3).

    Attributes:
        completed: The session finished: every request stored or failed.
        skipped: The player pressed Esc; the downloads were cancelled.
        quit: The window was closed; the downloads were cancelled.
        unavailable: Every download that failed before the loader ended.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    completed: bool
    skipped: bool
    quit: bool
    unavailable: tuple[FetchFailure, ...] = ()


class ConsentAnswer(BaseModel):
    """The player's answer to the prompt for one fetch-only face (rule 2).

    Attributes:
        face_id: The face's catalog id.
        choice: ``download`` fetches it; ``plain`` lets the fallback draw it this launch;
            ``never_ask`` does that and is remembered, so the face is never asked about again.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    face_id: str
    choice: ConsentChoice


class FontPlan(BaseModel):
    """A game's declared fonts and what of them is missing (rule 1).

    Attributes:
        font_ids: Every declared font (``declared_font_ids``).
        game_package: The game's package (its own catalog is asked first), or None.
        requests: What must be fetched (``missing_fonts``), in declared order.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_ids: tuple[str, ...]
    game_package: str | None
    requests: tuple[FontRequest, ...]


class FontStart(BaseModel):
    """Everything the host's font step needs from the engine.

    Attributes:
        plan: The declared fonts and what is missing.
        policy: ``--missing-fonts``.
        command_name: The game's command, as the report's fixes name it.
        player_can_answer: Whether a player can see the window and answer it (rule 2).
        asks_before_downloading: Whether the player chooses before any download, and the
            report offers substitute fonts (rule 7: the browser).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    plan: FontPlan
    policy: MissingFontsPolicy
    command_name: str
    player_can_answer: bool
    asks_before_downloading: bool


class MissingFontsOutcome(BaseModel):
    """Decision 15 applied to what is still missing (rule 5).

    Attributes:
        starts_game: Whether the game starts.
        report: The lines naming each missing font, why, and the fixes; empty when it starts.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    starts_game: bool
    report: tuple[str, ...]


class FontStartOutcome(enum.StrEnum):
    """How the host's font step ended."""

    # Build and run the game
    START = 'start'
    # The window was closed: end the run normally, building nothing
    QUIT = 'quit'
    # A declared font is missing under --missing-fonts error: exit SERVICE_UNAVAILABLE
    REFUSED = 'refused'


class FontScreens(Protocol):
    """What the loader shows (glitchygames/loading/loading_screen.py ``LoadingScreen``).

    Each call draws one frame and presents it.
    """

    def draw_progress(self, progress: FetchProgress) -> None:
        """Draw the progress line (and the waiting note) for this loader frame."""
        ...

    def draw_line(self, line: str) -> None:
        """Draw one step's progress line for this loader frame (rule 8)."""
        ...

    def consent_answer(
        self, *, request: FontRequest, events: Sequence[pygame.event.Event]
    ) -> ConsentChoice | None:
        """Draw the prompt for a fetch-only face and read this frame's events.

        Returns:
            The player's choice, or None while unanswered.
        """
        ...

    def report_dismissed(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> bool:
        """Draw the missing-fonts report and read this frame's events.

        Returns:
            True once the player dismissed it.
        """
        ...

    def download_answer(
        self, *, requests: Sequence[FontRequest], events: Sequence[pygame.event.Event]
    ) -> DownloadChoice | None:
        """Draw the browser's prompt describing each font and read this frame's events (rule 7).

        Returns:
            The player's choice, or None while unanswered.
        """
        ...

    def substitute_answer(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> SubstituteChoice | None:
        """Draw the browser's report with its substitute-fonts button and read the events (rule 7).

        Returns:
            ``substitute`` for the button (or S), else None: no other press answers it.
        """
        ...


def progress_line(*, progress: FetchProgress) -> str:
    """Say where the downloads stand: fonts done, then kilobytes (received down, needed up).

    Returns:
        For example ``'Loading fonts: 2 of 5, 41 KB of 120 KB'``.
    """
    received = progress.bytes_received // BYTES_PER_KILOBYTE
    needed = math.ceil(progress.bytes_needed / BYTES_PER_KILOBYTE)
    return (
        f'Loading fonts: {progress.fonts_done} of {progress.fonts_needed}, '
        f'{received} KB of {needed} KB'
    )


def asks_before_downloading() -> bool:
    """Say whether this front end asks its player before any font download (rule 7).

    Read at each call, never at import.

    Returns:
        True in the browser (a page has no command line to choose ``--missing-fonts`` with),
            else False.
    """
    return browser_platform.in_browser()


def planned_download_bytes(*, request: FontRequest) -> int:
    """Count what downloading one face transfers, as its prompt states it (decision 16).

    Returns:
        Its file's planned download's bytes (``browser_hosts.planned_file_download``: the first
            remote source this platform can read; a release zip's whole size), or none without
            one, plus every license artifact it fetches.
    """
    planned = planned_file_download(request=request)
    file_bytes = 0 if planned is None else planned.byte_count
    return file_bytes + sum(
        artifact.bytes for artifact in request.entry.required_artifacts if artifact.is_fetched
    )


def player_can_answer(*, headless: bool, video_driver: str) -> bool:
    """Say whether a player can see the window and answer a prompt or dismiss a report (rule 2).

    Args:
        headless: ``--headless``.
        video_driver: SDL's video driver (``pygame.display.get_driver()``).

    Returns:
        False under ``--headless`` and on the dummy driver (no window anyone sees), else True.
    """
    return not headless and video_driver != 'dummy'


def plan_declared_fonts(*, game_class: type[Scene], font_name_option: str | None) -> FontPlan:
    """Plan a game's declared fonts (rule 1).

    Args:
        game_class: The game's scene class (as given to ``GameEngine``).
        font_name_option: ``--font-name``.

    An id in ``FONTS`` that no catalog holds raises ``UnknownFontError``
    (``declared_font_ids``).

    Returns:
        FontPlan: The declared ids, the game's package and what is missing.
    """
    font_ids = declared_font_ids(game_class=game_class, font_name_option=font_name_option)
    package_name = game_font_package(game_class=game_class)
    return FontPlan(
        font_ids=font_ids,
        game_package=package_name,
        requests=missing_fonts(font_ids=font_ids, game_package=package_name),
    )


def loading_screen_needed(*, requests: Sequence[FontRequest]) -> bool:
    """Say whether the plan gets a loading screen (rule 3).

    Args:
        requests: The missing fonts to fetch.

    Returns:
        False for an empty plan, downloads off, or a disabled or read-only cache; else True.
    """
    return reason_there_is_no_session(requests=requests, root=font_cache_root()) is None


class _ConsentRecord(BaseModel):
    """The consent file's content: the faces never to ask about again (rule 2)."""

    # Not strict: TOML's array arrives as a list. A string is still refused (never iterated)
    model_config = ConfigDict(frozen=True, extra='forbid')

    never_ask: tuple[str, ...] = ()


def _consent_path() -> Path | None:
    root = font_cache_root()
    return None if root is None else root / FONTS_FOLDER / CONSENT_FILE_NAME


def faces_never_to_ask() -> frozenset[str]:
    """Read the faces the player said never to ask about again (rule 2).

    Returns:
        Their ids; none without a cache root or a consent file, or when the file cannot be read
            or is not a list of face ids (then one WARNING names it).
    """
    path = _consent_path()
    if path is None or not path.is_file():
        return frozenset()
    try:
        stored = _ConsentRecord.model_validate(tomllib.loads(path.read_text(encoding='utf-8')))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, ValidationError) as error:
        log.warning(
            'Font consent file %s cannot be read (%s): every fetch-only face is asked about again',
            path,
            error,
        )
        return frozenset()
    return frozenset(stored.never_ask)


def remember_consent(*, answers: Sequence[ConsentAnswer], stored: frozenset[str]) -> None:
    """Add this launch's "never ask" answers to ``stored`` and write them under the cache root.

    Rule 2. The loader reads the file once (``faces_never_to_ask``) and passes what it held as
    ``stored``, so a damaged file warns once and is replaced by the answers. Nothing is stored
    without a cache root. Only ``never_ask`` is kept: a downloaded face is found cached next
    launch, and a ``plain`` one is asked about again. The file is written atomically; one that
    cannot be written logs one WARNING, and the answers still apply to this run.

    Args:
        answers: This launch's answers.
        stored: The faces the consent file already held.
    """
    path = _consent_path()
    never_ask = {answer.face_id for answer in answers if answer.choice == 'never_ask'}
    if path is None or not never_ask:
        return
    document = tomlkit.document()
    document[NEVER_ASK_KEY] = sorted(stored | never_ask)
    try:
        write_text_atomically(destination=path, text=tomlkit.dumps(document))
    except OSError as error:
        log.warning(
            'Font consent for %s is not remembered (%s cannot be written: %s): the answer holds '
            'for this run, and the face is asked about again next launch',
            ', '.join(sorted(never_ask)),
            path,
            error,
        )


def consent_needed(
    *, requests: Sequence[FontRequest], never_ask: frozenset[str]
) -> tuple[FontRequest, ...]:
    """List the requests the player must be asked about first (rule 2).

    Args:
        requests: The plan's requests.
        never_ask: The faces the player said never to ask about again (``faces_never_to_ask``,
            which the loader reads only when the plan holds a fetch-only face).

    Returns:
        The fetch-only faces' requests, but those in ``never_ask``.
    """
    return tuple(
        request
        for request in requests
        if request.entry.fetch_only and request.entry.id not in never_ask
    )


def face_site(*, request: FontRequest) -> str:
    """Name the site a face is downloaded from: its file's planned download's host.

    The planned download is ``browser_hosts.planned_file_download``'s: the first remote source
    this platform can read.

    Returns:
        The host name.

    Raises:
        ValueError: If the file has no remote source this platform can read (a plan's request
            always has one; in the browser the prompt names a face with none as one it cannot
            download, and never asks its site).
    """
    planned = planned_file_download(request=request)
    if planned is None:
        message = (
            f'font {request.entry.id!r} has no remote source this platform can read to name a '
            'site from'
        )
        raise ValueError(message)
    return planned.host


def missing_fonts_outcome(
    *,
    unavailable: Sequence[FetchFailure],
    policy: MissingFontsPolicy,
    command_name: str,
    in_browser: bool = False,
) -> MissingFontsOutcome:
    """Apply decision 15 to the declared fonts still missing (rule 5).

    Args:
        unavailable: One failure per missing font, with its reasons.
        policy: ``--missing-fonts``.
        command_name: The game's command, as the fixes name it.
        in_browser: Name the fixes a page has (reload, substitute fonts: rule 7), not commands.

    Returns:
        MissingFontsOutcome: Whether the game starts, and the report when it does not.
    """
    if not unavailable or policy is MissingFontsPolicy.FALLBACK:
        return MissingFontsOutcome(starts_game=True, report=())
    count = len(unavailable)
    fonts = 'a font it needs is' if count == 1 else f'{count} fonts it needs are'
    fixes = (
        (
            '  reload the page to try the download again, or',
            '  play with substitute fonts (S, or the button below)',
        )
        if in_browser
        else (
            '  connect to the internet and launch the game again, or',
            f'  fill the font cache: {command_name} --font-cache-fill, or',
            f'  play with a fallback font: {command_name} --missing-fonts fallback',
        )
    )
    return MissingFontsOutcome(
        starts_game=False,
        report=(
            f'The game cannot start: {fonts} missing.',
            *(f'  {failure.font_id}: {"; ".join(failure.reasons)}' for failure in unavailable),
            'To fix it:',
            *fixes,
        ),
    )


def _ends_in_a_quit(events: Sequence[pygame.event.Event]) -> bool:
    return any(event.type == pygame.QUIT for event in events)


def _presses_esc(events: Sequence[pygame.event.Event]) -> bool:
    return any(event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE for event in events)


def _run_paced[T](
    *,
    next_frame: Callable[[Sequence[pygame.event.Event]], T | None],
    pump_events: EventPump,
    counter: Callable[[], float] | None,
    sleep: Callable[[float], None] | None,
) -> T:
    """Run frames, blocking, until one returns an answer (rule 3).

    Each frame pumps the events, runs, then sleeps what is left of ``LOADER_FRAME_SECONDS``.

    Returns:
        The answer.
    """
    while True:
        started = clock.raw_counter_seconds() if counter is None else counter()
        answer = next_frame(pump_events())
        if answer is not None:
            return answer
        ended = clock.raw_counter_seconds() if counter is None else counter()
        left = max(0.0, LOADER_FRAME_SECONDS - (ended - started))
        if sleep is None:
            clock.raw_sleep(left)
        else:
            sleep(left)


async def _run_awaited[T](
    *,
    next_frame: Callable[[Sequence[pygame.event.Event]], T | None],
    pump_events: EventPump,
    wait_for_tick: Callable[[], Awaitable[float]],
) -> T:
    """Run frames, one per awaited tick, until one returns an answer (rule 4).

    Returns:
        The answer.
    """
    while True:
        answer = next_frame(pump_events())
        if answer is not None:
            return answer
        await wait_for_tick()


def draw_line_when_shown(*, screens: FontScreens, step: LineLoadStep) -> None:
    """Draw a step's line, unless it has nothing to show yet (a load that is over at once)."""
    line = step.line
    if line is not None:
        screens.draw_line(line)


class StepEnd(enum.Enum):
    """How one step's frames ended (rules 3 and 8)."""

    COMPLETED = 'completed'
    SKIPPED = 'skipped'
    QUIT = 'quit'


class LoadStep(Protocol):
    """One kind of pre-game work the loader steps a slice at a time (rule 8)."""

    @property
    def done(self) -> bool:
        """Whether the step has nothing left to do."""
        ...

    def step(self, seconds: float, /) -> None:
        """Work for about ``seconds`` (and always make progress)."""
        ...

    def close(self) -> None:
        """Stop, leaving what is unfinished unfinished (Esc, a window close)."""
        ...


class LineLoadStep(LoadStep, Protocol):
    """A step whose progress is one line of text."""

    @property
    def line(self) -> str | None:
        """Where the step stands, for the screen; None while there is nothing to show yet."""
        ...


class SoundLoadStep:
    """The game's declared sounds' compile, a sound at a time (rule 8)."""

    LABEL: Final[str] = 'Loading sounds'
    # A warm disk cache still reads each sound in a few frames: that must not flash a screen
    GRACE_SECONDS: Final[float] = 0.25

    def __init__(
        self,
        *,
        sounds: StartupSounds,
        grace_seconds: float = GRACE_SECONDS,
        counter: Callable[[], float] | None = None,
    ) -> None:
        """Hold the compile.

        Args:
            sounds: The game's start-up sounds (glitchygames/audio/startup.py); what is left to
                compile when this is made is the step's total.
            grace_seconds: How long the step may run before it shows a line, so a load that is
                over at once (every sound read back from the disk cache) shows no screen.
            counter: Reads seconds; None is glitchygames/clock.py's raw counter, looked up when
                called.
        """
        self._sounds = sounds
        self._total = sounds.remaining
        self._grace_seconds = grace_seconds
        self._counter = counter
        self._started_at: float | None = None

    @property
    def done(self) -> bool:
        """Whether every declared sound is compiled."""
        return self._sounds.remaining == 0

    @property
    def line(self) -> str | None:
        """Say where the compile stands, for example ``'Loading sounds: 3 of 12'``.

        Returns:
            The line, or None until the step has run for its grace time.
        """
        if self._started_at is None or self._now() - self._started_at < self._grace_seconds:
            return None
        return f'{self.LABEL}: {self._total - self._sounds.remaining} of {self._total}'

    def step(self, seconds: float) -> None:
        """Compile sounds for about ``seconds``, and always at least one."""
        if self._started_at is None:
            self._started_at = self._now()
        self._sounds.compile_for(seconds)

    def close(self) -> None:
        """Leave the rest to ``StartupSounds.finish``, which the engine runs before the game."""

    def _now(self) -> float:
        return clock.raw_counter_seconds() if self._counter is None else self._counter()


class StepLoader:
    """The loader frames of one step (rules 3, 4 and 8): the one frame loop for every kind."""

    def __init__(
        self,
        *,
        step: LoadStep,
        pump_events: EventPump,
        draw: Callable[[], None],
        counter: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """Hold a step and how each frame pumps, draws and paces.

        Args:
            step: The work.
            pump_events: The host's doors' event pump.
            draw: Draws and presents the step's progress.
            counter: Reads seconds for the blocking frames' pacing; None is the raw counter.
            sleep: Waits out the blocking frames' rest; None is the raw sleep.
        """
        self._step = step
        self._pump_events = pump_events
        self._draw = draw
        self._counter = counter
        self._sleep = sleep

    def run(self) -> StepEnd:
        """Run the frames, blocking.

        Returns:
            StepEnd: How it ended.
        """
        return _run_paced(
            next_frame=self._frame,
            pump_events=self._pump_events,
            counter=self._counter,
            sleep=self._sleep,
        )

    async def run_async(self, *, wait_for_tick: Callable[[], Awaitable[float]]) -> StepEnd:
        """Run the frames one per awaited tick (rule 4).

        Args:
            wait_for_tick: Waits for the next outer tick.

        Returns:
            StepEnd: How it ended.
        """
        return await _run_awaited(
            next_frame=self._frame, pump_events=self._pump_events, wait_for_tick=wait_for_tick
        )

    def _frame(self, events: Sequence[pygame.event.Event]) -> StepEnd | None:
        """Run one loader frame: the events, a slice of the work, the progress.

        Returns:
            StepEnd | None: How the step ended, or None while it goes on.
        """
        quit_requested = _ends_in_a_quit(events)
        if quit_requested or _presses_esc(events):
            self._step.close()
            return StepEnd.QUIT if quit_requested else StepEnd.SKIPPED
        self._step.step(LOADER_STEP_SECONDS)
        self._draw()
        return StepEnd.COMPLETED if self._step.done else None


class FontLoader:
    """The loader frames of one font session (rule 3): a ``StepLoader`` over the session."""

    def __init__(
        self,
        *,
        session: FontDownloadSession,
        pump_events: EventPump,
        draw: Callable[[FetchProgress], None],
        counter: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """Hold a session and how each frame pumps, draws and paces.

        Args:
            session: The downloads (made by ``session.font_download_session``).
            pump_events: The host's doors' event pump.
            draw: Draws and presents the progress line.
            counter: Reads seconds for the blocking frames' pacing; None is glitchygames/
                clock.py's raw counter, looked up when called.
            sleep: Waits out the blocking frames' rest; None is glitchygames/clock.py's raw
                sleep, looked up when called.
        """
        self._session = session
        self._steps = StepLoader(
            step=session,
            pump_events=pump_events,
            draw=lambda: draw(session.progress),
            counter=counter,
            sleep=sleep,
        )

    def run(self) -> LoaderResult:
        """Run the loader frames, blocking, on the session's private loop.

        Returns:
            LoaderResult: How it ended.
        """
        return self._result(self._steps.run())

    async def run_async(self, *, wait_for_tick: Callable[[], Awaitable[float]]) -> LoaderResult:
        """Run the loader frames one per awaited tick, the session on the running loop (rule 4).

        Args:
            wait_for_tick: Waits for the next outer tick.

        Returns:
            LoaderResult: How it ended.
        """
        self._session.start_on_running_loop()
        return self._result(await self._steps.run_async(wait_for_tick=wait_for_tick))

    def _result(self, end: StepEnd) -> LoaderResult:
        return LoaderResult(
            completed=end is StepEnd.COMPLETED,
            skipped=end is StepEnd.SKIPPED,
            quit=end is StepEnd.QUIT,
            unavailable=self._session.unavailable,
        )


class _FrameDrivers(Protocol):
    """How the one flow runs its frames: blocking, or one per awaited tick (rule 4)."""

    async def frames[T](self, next_frame: Callable[[Sequence[pygame.event.Event]], T | None]) -> T:
        """Run frames until one answers."""
        ...

    async def load(self, loader: FontLoader) -> LoaderResult:
        """Run a loader to its end."""
        ...

    def loader(
        self, *, session: FontDownloadSession, draw: Callable[[FetchProgress], None]
    ) -> FontLoader:
        """Make a loader over a session with these drivers' pump and pacing."""
        ...

    async def run_step(self, *, step: LineLoadStep, screens: FontScreens) -> StepEnd:
        """Run one step's frames, drawing its line, to their end (rule 8)."""
        ...


class _BlockingFrames:
    """Frames paced by sleeping; nothing awaited here ever suspends."""

    def __init__(
        self,
        *,
        pump_events: EventPump,
        counter: Callable[[], float] | None,
        sleep: Callable[[float], None] | None,
    ) -> None:
        self._pump_events = pump_events
        self._counter = counter
        self._sleep = sleep

    async def frames[T](self, next_frame: Callable[[Sequence[pygame.event.Event]], T | None]) -> T:
        return _run_paced(
            next_frame=next_frame,
            pump_events=self._pump_events,
            counter=self._counter,
            sleep=self._sleep,
        )

    async def load(self, loader: FontLoader) -> LoaderResult:
        return loader.run()

    def loader(
        self, *, session: FontDownloadSession, draw: Callable[[FetchProgress], None]
    ) -> FontLoader:
        return FontLoader(
            session=session,
            pump_events=self._pump_events,
            draw=draw,
            counter=self._counter,
            sleep=self._sleep,
        )

    async def run_step(self, *, step: LineLoadStep, screens: FontScreens) -> StepEnd:
        return StepLoader(
            step=step,
            pump_events=self._pump_events,
            draw=lambda: draw_line_when_shown(screens=screens, step=step),
            counter=self._counter,
            sleep=self._sleep,
        ).run()


class _AwaitedFrames:
    """Frames one per awaited tick (the browser)."""

    def __init__(
        self, *, pump_events: EventPump, wait_for_tick: Callable[[], Awaitable[float]]
    ) -> None:
        self._pump_events = pump_events
        self._wait_for_tick = wait_for_tick

    async def frames[T](self, next_frame: Callable[[Sequence[pygame.event.Event]], T | None]) -> T:
        return await _run_awaited(
            next_frame=next_frame, pump_events=self._pump_events, wait_for_tick=self._wait_for_tick
        )

    async def load(self, loader: FontLoader) -> LoaderResult:
        return await loader.run_async(wait_for_tick=self._wait_for_tick)

    def loader(
        self, *, session: FontDownloadSession, draw: Callable[[FetchProgress], None]
    ) -> FontLoader:
        return FontLoader(session=session, pump_events=self._pump_events, draw=draw)

    async def run_step(self, *, step: LineLoadStep, screens: FontScreens) -> StepEnd:
        return await StepLoader(
            step=step,
            pump_events=self._pump_events,
            draw=lambda: draw_line_when_shown(screens=screens, step=step),
        ).run_async(wait_for_tick=self._wait_for_tick)


class _FrameEnd(enum.Enum):
    """A prompt or report frame that ended without an answer."""

    QUIT = 'quit'
    DISMISSED = 'dismissed'


async def _consent_answers(
    *, requests: Sequence[FontRequest], screens: FontScreens, drivers: _FrameDrivers
) -> tuple[ConsentAnswer, ...] | None:
    """Ask the player about each fetch-only face, one prompt each (rule 2).

    Returns:
        The answers, or None when the window was closed at a prompt.
    """
    answers: list[ConsentAnswer] = []
    for request in requests:

        def prompt_frame(
            events: Sequence[pygame.event.Event], request: FontRequest = request
        ) -> ConsentChoice | _FrameEnd | None:
            if _ends_in_a_quit(events):
                return _FrameEnd.QUIT
            return screens.consent_answer(request=request, events=events)

        choice = await drivers.frames(prompt_frame)
        if isinstance(choice, _FrameEnd):
            # The window was closed at the prompt
            return None
        answers.append(ConsentAnswer(face_id=request.entry.id, choice=choice))
    return tuple(answers)


class _Consent(BaseModel):
    """Which faces the plan does not fetch, after the prompts (rule 2).

    Attributes:
        declined: The faces the player chose the plain font for, now or for good.
        not_asked: The fetch-only faces no one could be asked about.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    declined: frozenset[str]
    not_asked: frozenset[str]


async def _asked_consent(
    *, start: FontStart, screens: FontScreens, drivers: _FrameDrivers
) -> _Consent | None:
    """Settle the fetch-only faces: stored answers, then a prompt each where one can be shown.

    Returns:
        What the plan does not fetch, or None when the window was closed at a prompt.
    """
    requests = start.plan.requests
    if not any(request.entry.fetch_only for request in requests):
        return _Consent(declined=frozenset(), not_asked=frozenset())
    # Read once: a damaged file warns once, and the answers below are added to what it held
    never_ask = faces_never_to_ask()
    declined = {
        request.entry.id
        for request in requests
        if request.entry.fetch_only and request.entry.id in never_ask
    }
    to_ask = consent_needed(requests=requests, never_ask=never_ask)
    if not to_ask or (start.asks_before_downloading and start.player_can_answer):
        # Rule 7: in the browser the one download prompt is the player's yes for these too
        return _Consent(declined=frozenset(declined), not_asked=frozenset())
    if not (loading_screen_needed(requests=requests) and start.player_can_answer):
        return _Consent(
            declined=frozenset(declined),
            not_asked=frozenset(request.entry.id for request in to_ask),
        )
    answers = await _consent_answers(requests=to_ask, screens=screens, drivers=drivers)
    if answers is None:
        return None
    remember_consent(answers=answers, stored=never_ask)
    declined |= {answer.face_id for answer in answers if answer.choice != 'download'}
    return _Consent(declined=frozenset(declined), not_asked=frozenset())


def _reasons_still_missing(
    *,
    font_id: str,
    failures: dict[str, list[str]],
    consent: _Consent,
    result: LoaderResult | None,
    no_session_reason: str | None,
) -> tuple[str, ...]:
    """Say why a declared font is still missing after the loader (rule 5).

    Returns:
        The download's own reasons, else the reason no download happened.
    """
    if font_id in failures:
        return tuple(failures[font_id])
    if font_id in consent.not_asked:
        return (CONSENT_NOT_ASKED_REASON,)
    if result is not None and result.skipped:
        return (CANCELLED_REASON,)
    return (no_session_reason or NOT_DOWNLOADED_REASON,)


def _still_missing(
    *,
    plan: FontPlan,
    consent: _Consent,
    result: LoaderResult | None,
    no_session_reason: str | None,
) -> tuple[FetchFailure, ...]:
    """Ask the plan again: each declared font not on disk, but those the player declined.

    Returns:
        One failure per missing font, with why it is missing (rule 5).
    """
    failures: dict[str, list[str]] = {}
    for failure in () if result is None else result.unavailable:
        failures.setdefault(failure.font_id, []).extend(failure.reasons)
    return tuple(
        FetchFailure(
            font_id=request.entry.id,
            file=request.file,
            reasons=_reasons_still_missing(
                font_id=request.entry.id,
                failures=failures,
                consent=consent,
                result=result,
                no_session_reason=no_session_reason,
            ),
        )
        for request in missing_fonts(font_ids=plan.font_ids, game_package=plan.game_package)
        if request.entry.id not in consent.declined
    )


def _started_with_the_fallback(*, unavailable: Sequence[FetchFailure]) -> FontStartOutcome:
    """Start the game with the fallback chain drawing each missing font (rule 5's ``fallback``).

    Returns:
        START.
    """
    for missing in unavailable:
        log.info(
            'Font %r is missing (%s): the fallback chain draws it (--missing-fonts fallback)',
            missing.font_id,
            '; '.join(missing.reasons),
        )
        # Asked now, through the path that draws, in the game's engine context: its one
        # WARNING (naming this reason) is logged before the game starts, and the game's own
        # lookups find the answer remembered. A damaged file never raises here.
        bundled_font_path(font_name=missing.font_id, missing_reason='; '.join(missing.reasons))
    return FontStartOutcome.START


async def _decided(
    *,
    start: FontStart,
    unavailable: Sequence[FetchFailure],
    screens: FontScreens,
    drivers: _FrameDrivers,
    policy: MissingFontsPolicy,
) -> FontStartOutcome:
    """Apply decision 15, then log, show or write the report (rules 5 and 7).

    Returns:
        START, or REFUSED once the report was dismissed or written; in the browser, START when
            the player chose substitute fonts on it, REFUSED when the window closed first.
    """
    in_browser = start.asks_before_downloading and start.player_can_answer
    outcome = missing_fonts_outcome(
        unavailable=unavailable,
        policy=policy,
        command_name=start.command_name,
        in_browser=in_browser,
    )
    if outcome.starts_game:
        return _started_with_the_fallback(unavailable=unavailable)
    log.error('%s', '\n'.join(outcome.report))
    if not start.player_can_answer:
        sys.stderr.write('\n'.join(outcome.report) + '\n')
        return FontStartOutcome.REFUSED
    if in_browser:

        def substitute_frame(
            events: Sequence[pygame.event.Event],
        ) -> SubstituteChoice | _FrameEnd | None:
            if _ends_in_a_quit(events):
                return _FrameEnd.QUIT
            return screens.substitute_answer(report=outcome.report, events=events)

        if await drivers.frames(substitute_frame) is _FrameEnd.QUIT:
            return FontStartOutcome.REFUSED
        return _started_with_the_fallback(unavailable=unavailable)

    def report_frame(events: Sequence[pygame.event.Event]) -> _FrameEnd | None:
        if _ends_in_a_quit(events) or screens.report_dismissed(
            report=outcome.report, events=events
        ):
            return _FrameEnd.DISMISSED
        return None

    await drivers.frames(report_frame)
    return FontStartOutcome.REFUSED


async def _download_answer(
    *, requests: Sequence[FontRequest], screens: FontScreens, drivers: _FrameDrivers
) -> DownloadChoice | None:
    """Ask the browser's player whether to download these fonts (rule 7).

    Returns:
        The choice, or None when the window was closed at the prompt.
    """

    def prompt_frame(events: Sequence[pygame.event.Event]) -> DownloadChoice | _FrameEnd | None:
        if _ends_in_a_quit(events):
            return _FrameEnd.QUIT
        return screens.download_answer(requests=requests, events=events)

    choice = await drivers.frames(prompt_frame)
    return None if isinstance(choice, _FrameEnd) else choice


def _session_for(
    *, requests: Sequence[FontRequest], root: Path | None, no_session_reason: str | None
) -> FontDownloadSession | None:
    """Make the session when ``reason_there_is_no_session`` said there is one (rule 3).

    The session module imports httpx2, so it is imported here, only once a session will exist: in
    the browser after the player pressed Download and the page installed the client
    (``download_client.download_client_ready``), never for Play without.

    Returns:
        The session, which has opened nothing yet, or None for a reason (or a disabled cache).
    """
    # A None root always comes with a reason (reason_the_cache_cannot_store), so the second test
    # never decides alone: it narrows the type for the session below
    if no_session_reason is not None or root is None:
        return None
    from glitchygames.fonts.session import font_download_session

    return font_download_session(requests=requests, root=root)


async def _prepared(
    *,
    start: FontStart,
    screens: FontScreens,
    drivers: _FrameDrivers,
    steps: Sequence[LineLoadStep],
) -> FontStartOutcome:
    """The host's pre-game work, the one flow both paths run: the fonts, then each step (rule 8).

    Returns:
        FontStartOutcome: How it ended.
    """
    outcome = await _prepared_fonts(start=start, screens=screens, drivers=drivers)
    if outcome is not FontStartOutcome.START:
        return outcome
    for step in steps:
        if step.done:
            continue
        end = await drivers.run_step(step=step, screens=screens)
        if end is StepEnd.QUIT:
            return FontStartOutcome.QUIT
        if end is StepEnd.SKIPPED:
            break
    return FontStartOutcome.START


async def _prepared_fonts(
    *, start: FontStart, screens: FontScreens, drivers: _FrameDrivers
) -> FontStartOutcome:
    """The host's font step (rules 1 to 5).

    Returns:
        FontStartOutcome: How it ended.
    """
    plan = start.plan
    if not plan.requests:
        return FontStartOutcome.START
    consent = await _asked_consent(start=start, screens=screens, drivers=drivers)
    if consent is None:
        return FontStartOutcome.QUIT
    to_fetch = tuple(
        request
        for request in plan.requests
        if request.entry.id not in consent.declined | consent.not_asked
    )
    root = font_cache_root()
    no_session_reason = reason_there_is_no_session(requests=to_fetch, root=root)
    policy = start.policy
    if no_session_reason is None and start.asks_before_downloading and start.player_can_answer:
        choice = await _download_answer(requests=to_fetch, screens=screens, drivers=drivers)
        if choice is None:
            return FontStartOutcome.QUIT
        if choice == 'play_without':
            # Rule 7: no connection; the game starts as under fallback, and nothing is kept
            no_session_reason = PLAYED_WITHOUT_REASON
            policy = MissingFontsPolicy.FALLBACK
    if no_session_reason is None:
        # Rule 3: a session will be made, so the client is made importable now (the page installs
        # it from its bundle; the desktop has it and does not suspend here)
        no_session_reason = await download_client_ready()
    session = _session_for(requests=to_fetch, root=root, no_session_reason=no_session_reason)
    result: LoaderResult | None = None
    if session is not None:
        result = await drivers.load(drivers.loader(session=session, draw=screens.draw_progress))
        if result.quit:
            return FontStartOutcome.QUIT
    for font_id in sorted(consent.declined):
        log.info('Font %r: the player chose the plain font; the fallback draws it', font_id)
    unavailable = _still_missing(
        plan=plan, consent=consent, result=result, no_session_reason=no_session_reason
    )
    return await _decided(
        start=start, unavailable=unavailable, screens=screens, drivers=drivers, policy=policy
    )


def completed_without_suspending[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine that never suspends to its end, in one send (rule 4).

    Args:
        coroutine: The blocking path's flow: everything it awaits completes at once.

    Returns:
        Its result.

    Raises:
        RuntimeError: If it suspended after all (it is closed first).
    """
    try:
        coroutine.send(None)
    except StopIteration as finished:
        return finished.value
    coroutine.close()
    message = 'the blocking font start suspended on an await; it must never wait on a loop'
    raise RuntimeError(message)


def prepare_fonts(
    *,
    start: FontStart,
    screens: FontScreens,
    pump_events: EventPump,
    sleep: Callable[[float], None] | None = None,
    steps: Sequence[LineLoadStep] = (),
) -> FontStartOutcome:
    """Make the declared fonts, then each step, ready, blocking, before the game is built.

    Args:
        start: The plan, the policy and who can answer.
        screens: What is shown.
        pump_events: The host's doors' event pump.
        sleep: Waits out each frame's rest; None is the raw sleep.
        steps: The other work, run in order after the fonts (rule 8).

    Returns:
        FontStartOutcome: Whether the game starts, the run ends, or the engine refuses it.
    """
    drivers = _BlockingFrames(pump_events=pump_events, counter=None, sleep=sleep)
    return completed_without_suspending(
        _prepared(start=start, screens=screens, drivers=drivers, steps=steps)
    )


async def prepare_fonts_async(
    *,
    start: FontStart,
    screens: FontScreens,
    pump_events: EventPump,
    wait_for_tick: Callable[[], Awaitable[float]],
    steps: Sequence[LineLoadStep] = (),
) -> FontStartOutcome:
    """Make the declared fonts, then each step, ready one awaited tick per frame (the browser).

    Args:
        start: The plan, the policy and who can answer.
        screens: What is shown.
        pump_events: The host's doors' event pump.
        wait_for_tick: Waits for the next outer tick.
        steps: The other work, run in order after the fonts (rule 8).

    Returns:
        FontStartOutcome: Whether the game starts, the run ends, or the engine refuses it.
    """
    drivers = _AwaitedFrames(pump_events=pump_events, wait_for_tick=wait_for_tick)
    return await _prepared(start=start, screens=screens, drivers=drivers, steps=steps)


__all__ = [
    'CANCELLED_REASON',
    'CONSENT_FILE_NAME',
    'CONSENT_NOT_ASKED_REASON',
    'LOADER_FRAME_SECONDS',
    'LOADER_STEP_SECONDS',
    'PLAYED_WITHOUT_REASON',
    'ConsentAnswer',
    'ConsentChoice',
    'DownloadChoice',
    'FontLoader',
    'FontPlan',
    'FontScreens',
    'FontStart',
    'FontStartOutcome',
    'LineLoadStep',
    'LoadStep',
    'LoaderResult',
    'MissingFontsOutcome',
    'MissingFontsPolicy',
    'SoundLoadStep',
    'StepEnd',
    'StepLoader',
    'SubstituteChoice',
    'asks_before_downloading',
    'completed_without_suspending',
    'consent_needed',
    'face_site',
    'faces_never_to_ask',
    'loading_screen_needed',
    'missing_fonts_outcome',
    'plan_declared_fonts',
    'planned_download_bytes',
    'player_can_answer',
    'prepare_fonts',
    'prepare_fonts_async',
    'progress_line',
    'remember_consent',
]
