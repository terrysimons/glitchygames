"""The CRT power-on sequence: every game's canvas switches on like an analogue TV first.

Before control is handed to the game (``GameEngine.start`` and ``start_async``, between
``_begin_run`` and ``_build_game``, so every game started through the engine, Bitmappy
included), its canvas shows a CRT switching on: black, a bright dot in the centre, the dot
stretched into a line, the picture opening from the line, a warm-up flicker, then the
configured default background (glitchygames/backgrounds.py: the TV test pattern or the channel
3 screen). ``--crt-power-on`` chooses when it plays (``should_play``):

- ``auto`` (the default): when someone can see it and nothing is disturbed: not on SDL's dummy
  video driver (``--headless``, every test), and not before a replay, an audit, a rebaseline
  or a recording (events pumped before frame 0 would be input the game never saw);
- ``on``: always (refused with a replay or a recording); ``off``: never.

Unset, ``--crt-power-on`` falls back to the ``GLITCHYGAMES_CRT_POWER_ON`` environment variable,
then to ``auto`` (``resolve_mode``): the tests set the variable to ``off``
(tests/sdl_defaults.py), so no test plays it, the native-driver child run included, unless it
passes ``--crt-power-on on``.

Rules it keeps: visual only, before the game's first scene exists, so it changes no game state,
random stream, frame clock or scene clock, and is never in a recording or screenshot. It uses
no randomness: the flicker is a fixed table. Events are taken only through the doors and
dropped, except that a key or button press skips the rest and a QUIT is handed back to the
game, which then quits.

Sound (feature spec 12.1, impl spec 10.1): the players take ``sound_cues``, a
``PowerOnSoundCues`` (glitchygames/crt_power_on_sound.py's ``CrtPowerOnSound``; None plays
silently). This module stays a leaf with no audio import: each frame tells the cues the progress
it draws (``at_progress``), then its measured time (``frame``); a frame that ends the sequence
with a press or a QUIT calls ``skip`` instead of ``at_progress``. A sequence that ran its length
then plays its sound out on the settled picture (``finish``, then frames until ``is_sounding`` is
False; the owner, 2026-12-28), so the players return only when nothing they started is sounding.
"""

from __future__ import annotations

import enum
import logging
from typing import TYPE_CHECKING, Any, Protocol

import pygame

from glitchygames import clock
from glitchygames.backgrounds import active_default_background_pattern, background_pattern_surface
from glitchygames.checks import required
from glitchygames.opacity import make_opaque

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

LOG = logging.getLogger(__name__)

# The environment variable --crt-power-on falls back to when it is not given
CRT_POWER_ON_VARIABLE = 'GLITCHYGAMES_CRT_POWER_ON'
# The SDL video driver nobody can see (--headless; every test)
INVISIBLE_VIDEO_DRIVER = 'dummy'
# Options whose run must not have anything happen before frame 0
RUN_RECORDED_OR_REPLAYED_OPTIONS = ('replay_trace', 'record_trace', 'audit', 'rebaseline')


class CrtPowerOnMode(enum.StrEnum):
    """When the power-on sequence plays (``--crt-power-on``)."""

    AUTO = 'auto'
    ON = 'on'
    OFF = 'off'


def resolve_mode(*, option: str | None, environment: Mapping[str, str]) -> CrtPowerOnMode:
    """Return the mode: the option when given, else the environment variable, else auto.

    Args:
        option: ``--crt-power-on`` (None when not given).
        environment: The process environment.

    Returns:
        The mode; a variable naming no mode is logged as a warning and auto is used.

    """
    if option is not None:
        return CrtPowerOnMode(option)
    value = environment.get(CRT_POWER_ON_VARIABLE)
    if value is None:
        return CrtPowerOnMode.AUTO
    try:
        return CrtPowerOnMode(value)
    except ValueError:
        LOG.warning(
            '%s=%s is not one of %s; the CRT power-on sequence uses auto',
            CRT_POWER_ON_VARIABLE,
            value,
            ', '.join(mode.value for mode in CrtPowerOnMode),
        )
        return CrtPowerOnMode.AUTO


def should_play(*, mode: CrtPowerOnMode, video_driver: str, options: Mapping[str, Any]) -> bool:
    """Return whether the power-on sequence plays for this run.

    Args:
        mode: ``--crt-power-on``.
        video_driver: SDL's video driver (``pygame.display.get_driver()``).
        options: The run's options.

    Returns:
        True to play it.

    """
    if mode is CrtPowerOnMode.ON:
        return True
    if mode is CrtPowerOnMode.OFF:
        return False
    if video_driver == INVISIBLE_VIDEO_DRIVER:
        return False
    return not any(options.get(name) for name in RUN_RECORDED_OR_REPLAYED_OPTIONS)


# The sequence's stages, as fractions of its length (each stage ends where the next starts)
DOT_STAGE_START = 0.08
LINE_STAGE_START = 0.18
OPEN_STAGE_START = 0.30
WARM_UP_STAGE_START = 0.50
SETTLED_STAGE_START = 0.90
# The electron beam's colour: a slightly blue white, as a phosphor glows when first hit
BEAM_COLOR = (235, 240, 255)
BLACK = (0, 0, 0)
# The dot's largest radius, as a fraction of the screen's shorter side (at least one pixel)
DOT_RADIUS_FRACTION = 0.03
# The line's thickness, as a fraction of the screen's height (at least one pixel)
LINE_THICKNESS_FRACTION = 0.02
# How much brighter the picture is while it opens (added to each channel, fading out)
OPENING_GLOW = 60
# The warm-up's brightness, one factor per equal step: an overshoot, then sags and recoveries
# as the tube warms (a fixed table: the sequence uses no randomness)
WARM_UP_BRIGHTNESS = (1.35, 1.25, 0.70, 1.10, 0.85, 1.05, 0.92, 1.03, 0.97, 1.01)
# The warm-up steps whose picture rolls vertically, and by how much of the height
ROLL_STEPS = frozenset({2, 3})
ROLL_FRACTION = 0.12
# The warm-up steps with a colour wobble (degaussing), and the tint they multiply by
WOBBLE_STEPS = frozenset({4, 6})
WOBBLE_TINT = (255, 215, 235)
# Scanlines: every other row darkened by this factor at the warm-up's start, fading to none
SCANLINE_DARKENING = 0.65
# How much brighter than a channel's full value a brightness above 1 adds, per unit
BRIGHTENING_SCALE = 200


def _stage_fraction(*, progress: float, start: float, end: float) -> float:
    """Return how far ``progress`` is through the stage from ``start`` to ``end`` (0 to 1).

    Returns:
        The fraction.

    """
    return min(1.0, max(0.0, (progress - start) / (end - start)))


def _ease_out(fraction: float) -> float:
    """Return a quadratic ease-out of ``fraction``: fast at first, settling at the end.

    Returns:
        The eased fraction.

    """
    return 1.0 - (1.0 - fraction) ** 2


def _set_brightness(*, surface: pygame.Surface, brightness: float) -> None:
    """Scale a surface's brightness: darken below 1, brighten (towards white) above 1."""
    if brightness < 1.0:
        level = round(255 * brightness)
        surface.fill((level, level, level), special_flags=pygame.BLEND_RGB_MULT)
    elif brightness > 1.0:
        added = round(BRIGHTENING_SCALE * (brightness - 1.0))
        surface.fill((added, added, added), special_flags=pygame.BLEND_RGB_ADD)


def _draw_dot(*, surface: pygame.Surface, fraction: float) -> None:
    width, height = surface.get_size()
    largest = max(1, round(min(width, height) * DOT_RADIUS_FRACTION))
    radius = max(1, round(largest * _ease_out(fraction)))
    pygame.draw.circle(surface, BEAM_COLOR, (width // 2, height // 2), radius)


def _line_thickness(*, height: int) -> int:
    return max(1, round(height * LINE_THICKNESS_FRACTION))


def _draw_line(*, surface: pygame.Surface, fraction: float) -> None:
    width, height = surface.get_size()
    thickness = _line_thickness(height=height)
    length = max(1, round(width * _ease_out(fraction)))
    line = pygame.Rect(0, 0, length, thickness)
    line.center = (width // 2, height // 2)
    surface.fill(BEAM_COLOR, line)


def _draw_opening(*, surface: pygame.Surface, picture: pygame.Surface, fraction: float) -> None:
    """The picture squashed into a band that opens from the line to the full height."""
    width, height = surface.get_size()
    thickness = _line_thickness(height=height)
    band_height = max(thickness, round(height * _ease_out(fraction)))
    band = pygame.transform.smoothscale(picture, (width, band_height))
    _set_brightness(surface=band, brightness=1.0 + OPENING_GLOW * (1.0 - fraction) / 255)
    top = (height - band_height) // 2
    surface.blit(band, (0, top))
    # The beam is brightest where it is still sweeping open: the band's edges
    surface.fill(BEAM_COLOR, pygame.Rect(0, top, width, 1))
    surface.fill(BEAM_COLOR, pygame.Rect(0, top + band_height - 1, width, 1))


def _draw_warm_up(*, surface: pygame.Surface, picture: pygame.Surface, fraction: float) -> None:
    """The full picture flickering, rolling and wobbling as the tube warms up."""
    width, height = surface.get_size()
    step = min(len(WARM_UP_BRIGHTNESS) - 1, int(fraction * len(WARM_UP_BRIGHTNESS)))
    offset = round(height * ROLL_FRACTION) if step in ROLL_STEPS else 0
    surface.blit(picture, (0, -offset))
    if offset:
        surface.blit(picture, (0, height - offset))
    _set_brightness(surface=surface, brightness=WARM_UP_BRIGHTNESS[step])
    if step in WOBBLE_STEPS:
        surface.fill(WOBBLE_TINT, special_flags=pygame.BLEND_RGB_MULT)
    darkening = SCANLINE_DARKENING + (1.0 - SCANLINE_DARKENING) * fraction
    level = round(255 * darkening)
    for row in range(1, height, 2):
        surface.fill(
            (level, level, level),
            pygame.Rect(0, row, width, 1),
            special_flags=pygame.BLEND_RGB_MULT,
        )


def draw_power_on(*, surface: pygame.Surface, picture: pygame.Surface, progress: float) -> None:
    """Draw the moment ``progress`` (0 to 1) of the power-on sequence onto ``surface``.

    Args:
        surface: Where to draw (the game's canvas), covered entirely.
        picture: The settled picture, at the surface's size (the default background pattern,
            ``backgrounds.background_pattern_surface``); only read.
        progress: How far through the sequence, from 0 (off) to 1 (settled).

    """
    surface.fill(BLACK)
    if progress >= SETTLED_STAGE_START:
        surface.blit(picture, (0, 0))
    elif progress >= WARM_UP_STAGE_START:
        _draw_warm_up(
            surface=surface,
            picture=picture,
            fraction=_stage_fraction(
                progress=progress, start=WARM_UP_STAGE_START, end=SETTLED_STAGE_START
            ),
        )
    elif progress >= OPEN_STAGE_START:
        _draw_opening(
            surface=surface,
            picture=picture,
            fraction=_stage_fraction(
                progress=progress, start=OPEN_STAGE_START, end=WARM_UP_STAGE_START
            ),
        )
    elif progress >= LINE_STAGE_START:
        _draw_line(
            surface=surface,
            fraction=_stage_fraction(
                progress=progress, start=LINE_STAGE_START, end=OPEN_STAGE_START
            ),
        )
    elif progress >= DOT_STAGE_START:
        _draw_dot(
            surface=surface,
            fraction=_stage_fraction(
                progress=progress, start=DOT_STAGE_START, end=LINE_STAGE_START
            ),
        )
    make_opaque(surface=surface)


# How long the sequence lasts, and the frame rate it is drawn at
SEQUENCE_SECONDS = 1.2
FRAME_SECONDS = 1 / 60
# The part of each frame the idle work may use (the game's sounds compiling during the sequence,
# plans/2026-11-14-sound-migration.md decision 6); the rest is left for drawing the next frame
IDLE_WORK_SECONDS = FRAME_SECONDS * 0.75
# A press of any of these skips the rest of the sequence (dropped: never the game's input)
SKIP_EVENT_TYPES = frozenset({
    pygame.KEYDOWN,
    pygame.MOUSEBUTTONDOWN,
    pygame.JOYBUTTONDOWN,
    pygame.CONTROLLERBUTTONDOWN,
})


class PowerOnOutcome(enum.StrEnum):
    """How the sequence ended."""

    FINISHED = 'finished'
    SKIPPED = 'skipped'
    # The window was closed: the engine hands the QUIT back to the game
    QUIT = 'quit'


class EventPump(Protocol):
    """The doors' event pump (``EngineSources.pump_events``), all the sequence takes."""

    def pump_events(self) -> Sequence[pygame.event.Event]:
        """Take every event from SDL's queue."""
        ...


def _ending(*, events: Sequence[pygame.event.Event]) -> PowerOnOutcome | None:
    """Return how a batch of events ends the sequence, or None to go on (the rest dropped).

    Returns:
        QUIT for a QUIT (it wins over a skip in the same batch), SKIPPED for a press, or None.

    """
    event_types = {event.type for event in events}
    if pygame.QUIT in event_types:
        return PowerOnOutcome.QUIT
    if event_types & SKIP_EVENT_TYPES:
        return PowerOnOutcome.SKIPPED
    return None


class PowerOnSoundCues(Protocol):
    """The power-on's sound, cued by its frames (impl spec 10.1).

    The sequence's progress drives both the picture and the sound, so the cues hear exactly
    the progress each frame draws. Tests pass a recording stand-in.
    """

    def at_progress(self, progress: float) -> None:
        """Start whatever is cued at or before ``progress`` (0 to 1) and has not started yet."""
        ...

    def frame(self, dt: float) -> None:
        """Move the sound by a power-on frame's measured time (no game frame has run yet)."""
        ...

    def skip(self) -> None:
        """Fade every sound the power-on started: a press (or a QUIT) ended the sequence."""
        ...

    def finish(self) -> None:
        """Fade the sound's tail: the sequence ran its length (a no-op after a skip)."""
        ...

    def is_sounding(self) -> bool:
        """Whether the sound still needs frames to play out (its tail is fading)."""
        ...


class _PowerOnFrames:
    """The frames of one play: what to draw and cue now, and when it is over."""

    def __init__(
        self, *, screen: pygame.Surface, sources: EventPump, sound_cues: PowerOnSoundCues | None
    ) -> None:
        self.screen = screen
        self.sources = sources
        self.sound_cues = sound_cues
        self.picture = background_pattern_surface(
            pattern=active_default_background_pattern(), size=screen.get_size()
        )
        self.started = clock.measured_seconds()
        # The elapsed time the last frame was cued at: each frame's time is the difference
        self.cued_elapsed = 0.0

    def next_frame(self) -> PowerOnOutcome | None:
        """Pump the events and present the next frame.

        Returns:
            How the sequence ended (the settled picture then shown), or None while it goes on.

        """
        ending = _ending(events=self.sources.pump_events())
        elapsed = clock.measured_seconds() - self.started
        if ending is None and elapsed >= SEQUENCE_SECONDS:
            ending = PowerOnOutcome.FINISHED
        progress = 1.0 if ending is not None else elapsed / SEQUENCE_SECONDS
        self._cue_the_sound(ending=ending, progress=progress, elapsed=elapsed)
        draw_power_on(surface=self.screen, picture=self.picture, progress=progress)
        pygame.display.flip()
        return ending

    def _cue_the_sound(
        self, *, ending: PowerOnOutcome | None, progress: float, elapsed: float
    ) -> None:
        """Cue the frame's progress (or the skip), then move the sound by the frame's time."""
        if self.sound_cues is None:
            return
        if ending is PowerOnOutcome.SKIPPED or ending is PowerOnOutcome.QUIT:
            # A press skips the picture to its end and the sound to silence; a QUIT ends the
            # game, so its sound goes the same way
            self.sound_cues.skip()
        else:
            self.sound_cues.at_progress(progress)
        self.sound_cues.frame(elapsed - self.cued_elapsed)
        self.cued_elapsed = elapsed

    def play_out_frame(self) -> PowerOnOutcome | None:
        """Run one frame of the sound's play-out on the settled picture.

        Events are pumped and dropped, except that a QUIT ends the play-out (handed back to the
        game, as during the sequence).

        Returns:
            QUIT when the window was closed (the sound skipped to silence), else None.

        """
        sound_cues = required(self.sound_cues, what='the sound to play out')
        elapsed = clock.measured_seconds() - self.started
        closed = _ending(events=self.sources.pump_events()) is PowerOnOutcome.QUIT
        if closed:
            sound_cues.skip()
        sound_cues.frame(elapsed - self.cued_elapsed)
        self.cued_elapsed = elapsed
        return PowerOnOutcome.QUIT if closed else None

    def begin_play_out(self, *, ending: PowerOnOutcome) -> bool:
        """Start fading the tail when the sequence ran its length.

        Returns:
            True when frames must go on until the sound ends.

        """
        if self.sound_cues is not None and ending is PowerOnOutcome.FINISHED:
            self.sound_cues.finish()
        return self.is_sounding()

    def is_sounding(self) -> bool:
        """Whether the sound still needs frames to play out (never, without cues).

        Returns:
            True while the sound is sounding.

        """
        return self.sound_cues is not None and self.sound_cues.is_sounding()


def play_power_on(
    *,
    screen: pygame.Surface,
    sources: EventPump,
    sleep: Callable[[float], None] | None = None,
    sound_cues: PowerOnSoundCues | None = None,
    idle_work: Callable[[float], None] | None = None,
) -> PowerOnOutcome:
    """Play the sequence on the game's canvas, blocking (``GameEngine.start``).

    Args:
        screen: The game's display surface.
        sources: The installed doors (their event pump).
        sleep: Waits a frame (tests pass one that does not wait); None is glitchygames/clock.py's
            raw sleep, looked up when called so a patch on ``glitchygames.clock`` reaches it.
        sound_cues: The sequence's sound, cued each frame; None plays it silently.
        idle_work: Work done in each frame's idle time, given ``IDLE_WORK_SECONDS`` to use (the
            game's sounds compiling); the frame then sleeps only what the work left of it, never
            less than nothing. None sleeps the whole frame.

    Returns:
        How it ended; the settled picture is on screen either way.

    """
    frame_sleep = clock.raw_sleep if sleep is None else sleep
    frames = _PowerOnFrames(screen=screen, sources=sources, sound_cues=sound_cues)
    while (ending := frames.next_frame()) is None:
        if idle_work is None:
            frame_sleep(FRAME_SECONDS)
            continue
        work_started = clock.raw_counter_seconds()
        idle_work(IDLE_WORK_SECONDS)
        frame_sleep(max(0.0, FRAME_SECONDS - (clock.raw_counter_seconds() - work_started)))
    # The sound plays out on the intro screen before the game (or its font prompt) begins
    if frames.begin_play_out(ending=ending):
        while (quit_outcome := frames.play_out_frame()) is None and frames.is_sounding():
            frame_sleep(FRAME_SECONDS)
        if quit_outcome is not None:
            return quit_outcome
    return ending


async def play_power_on_async(
    *,
    screen: pygame.Surface,
    sources: EventPump,
    wait_for_tick: Callable[[], Awaitable[float]],
    sound_cues: PowerOnSoundCues | None = None,
    idle_work: Callable[[float], None] | None = None,
) -> PowerOnOutcome:
    """Play the sequence one frame per outer tick (``GameEngine.start_async``, the browser).

    Args:
        screen: The game's display surface.
        sources: The installed doors (their event pump).
        wait_for_tick: Waits for the next outer tick (the next animation frame).
        sound_cues: The sequence's sound, cued each frame; None plays it silently.
        idle_work: As ``play_power_on``'s, done in each frame before its tick is awaited.

    Returns:
        How it ended; the settled picture is on screen either way.

    """
    frames = _PowerOnFrames(screen=screen, sources=sources, sound_cues=sound_cues)
    while (ending := frames.next_frame()) is None:
        if idle_work is not None:
            idle_work(IDLE_WORK_SECONDS)
        await wait_for_tick()
    # The sound plays out on the intro screen before the game (or its font prompt) begins
    if frames.begin_play_out(ending=ending):
        while (quit_outcome := frames.play_out_frame()) is None and frames.is_sounding():
            await wait_for_tick()
        if quit_outcome is not None:
            return quit_outcome
    return ending
