"""The AI console: a conversation with the local AI, around any game, that changes nothing but one.

It belongs to the AI's host layer (``glitchygames/ai_host.py``), so a game needs nothing to have
it, and a run without AI never imports this. The ` key opens and closes it, by the character or by
its US position (left of 1), so a layout without the key still has one. No game binds either.

The rules:

1. Read-only, but for one command. ``/ask`` and ``/inspect`` read the scene and print text.
   The exception is ``/sprite``, which adds one sprite to the game's scene, and only through a
   recorded spawn event (``events/sprite_spawn.py``; the engine adds it). Nothing else here
   changes the game.
2. Never in a recording, but for the spawn. These doors sit beneath the recorder, so the keys
   typed here are hidden from the recorder as they are from the game, and the console is drawn
   with the doors' overlay, which is never in a screenshot or a trace. ``/sprite``'s spawn event
   goes above the recorder on purpose (``recording.post_input_event``), so a recording of a run
   that used it replays with the sprite, and without the console, the AI or the saved file.
3. Typing never moves the player. While it's open every key goes here, from both the events and the
   polled snapshot. A key the game saw pressed gets its release as the console opens, and a key
   still held as it closes stays hidden until it's released, so the game never sees half a press.
   The debug overlay's keys still work. The mouse still reaches the game. A key press the game
   posts itself while the console is open (none of ours does) is hidden as typing would be. A key
   already hidden that arrives pressed again is SDL repeating it, which a game may have turned on,
   and is ignored: the console does its own repeating, on the raw clock, so it never depends on that
   setting and never changes it.
4. It doesn't pause the game. Pausing belongs to the game, so pause it first if that matters: the
   console works over the pause screen, and inspects the paused game.
5. The frame never waits. Requests, the model's stream, generating a sprite and saving it, the
   history file and the system clipboard (which can mean running another program) all live on a
   worker thread, which hands updates to the main thread through a deque. The main thread only
   posts a sprite's spawn. With the console closed and nothing to say, ``filter_events``
   is one truth test and a loop over the batch's keys, and nothing is drawn.
"""

from __future__ import annotations

import bisect
import collections
import dataclasses
import json
import logging
import threading
from collections.abc import Callable  # ruff: ignore[typing-only-standard-library-import] - pydantic reads it at runtime
from functools import partial
from typing import TYPE_CHECKING, Any

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.ai_introspection import with_paths_for_the_ai
from glitchygames.ai_link import LinkState
from glitchygames.checks import required
from glitchygames.clipboard import ClipboardUnavailableError, system_clipboard
from glitchygames.debug.overlay import OVERLAY_KEYS, load_debug_font
from glitchygames.debug.panels import HUD_TEXT_COLOR, blit_text
from glitchygames.fonts import FontManager
from glitchygames.output_files import write_aside_then_replace

if TYPE_CHECKING:
    from pathlib import Path

    from glitchygames.ai_link import AiLink, ServiceLocations
    from glitchygames.fonts.font_manager import TextFont
    from glitchygames.input.state import InputSnapshot
    from glitchygames.scenes import Scene
    from glitchygames.services.sprite_generation_service import SpriteGenerationService

LOG = logging.getLogger('game.ai_console')

TOGGLE_KEY = pygame.K_BACKQUOTE
TOGGLE_SCANCODE = pygame.KSCAN_GRAVE
KEYBOARD_EVENT_TYPES = frozenset({
    pygame.KEYDOWN,
    pygame.KEYUP,
    pygame.TEXTINPUT,
    pygame.TEXTEDITING,
})

BACKGROUND_COLOR = (10, 12, 24, 225)
INPUT_COLOR = (255, 255, 255)
YOU_COLOR = (120, 200, 255)
ANSWER_COLOR = HUD_TEXT_COLOR
NOTE_COLOR = (150, 160, 180)
ERROR_COLOR = (255, 120, 110)
MARGIN_PIXELS = 6
LINE_HEIGHT_PIXELS = 16
HEIGHT_FRACTION = 0.6
PAGE_LINES = 8

# A held key repeats after the delay, each repeat coming sooner than the last, down to the shortest
REPEATING_KEYS = frozenset({
    pygame.K_BACKSPACE,
    pygame.K_DELETE,
    pygame.K_LEFT,
    pygame.K_RIGHT,
    pygame.K_UP,
    pygame.K_DOWN,
    pygame.K_PAGEUP,
    pygame.K_PAGEDOWN,
})
REPEAT_DELAY_SECONDS = 0.35
REPEAT_FIRST_INTERVAL_SECONDS = 0.07
REPEAT_ACCELERATION = 0.9
REPEAT_SHORTEST_INTERVAL_SECONDS = 0.015
# So a stalled frame can't eat a whole line while the key is held
MAXIMUM_REPEATS_PER_BATCH = 8
KEYS_HELP = (
    'Keys: Up/Down recall, Shift+Up/Down scroll a line, Page Up/Down scroll a page, Tab completes, '
    'Ctrl-A/Ctrl-E start/end of line, Alt-Left/Alt-Right move a word, Ctrl-K/Ctrl-U/Ctrl-W cut to '
    'the end, to the start or a word, Ctrl-Y paste what was cut, Ctrl-C cancel or clear the line, '
    'Ctrl-R search earlier input (Esc leaves the search)'
)
# A clipboard can hold anything, and this much is already far more than one line can show
MAXIMUM_PASTED_CHARACTERS = 4000

MAXIMUM_TRANSCRIPT_LINES = 500
MAXIMUM_RECALLED_INPUTS = 100
# Earlier questions and answers sent along, so a follow-up question makes sense
MAXIMUM_CONVERSATION_MESSAGES = 8
MAXIMUM_DESCRIBED_SPRITES = 40
MAXIMUM_HISTORY_RECORDS = 1000
MAXIMUM_HISTORY_LINES_SHOWN = 20
QUESTION_PREVIEW_CHARACTERS = 100
# Reasoning can run for minutes on the biggest model, so an interactive question asks for the least
REASONING_EFFORT = 'low'
SYSTEM_PROMPT = (
    'You are a helper inside a running video game, talking to its developer in a small console. '
    'You can see only the state given below, and you cannot change anything. Answer briefly, in '
    'plain text, without Markdown. If the state does not say, say that you do not know.'
)


@dataclasses.dataclass(eq=False)
class TranscriptLine:
    """One entry on screen. A running request changes its own."""

    text: str
    color: tuple[int, int, int]


@dataclasses.dataclass(eq=False)
class KeyRepeat:
    """The key being held, and when it next repeats."""

    key: int
    action: Callable[[], None]
    next_seconds: float
    interval_seconds: float


@dataclasses.dataclass(eq=False)
class AiRequest:
    """One question, from asked to answered. Only the main thread changes its text."""

    number: int
    question: str
    started_seconds: float
    answer: str = ''
    reasoning_pieces: int = 0
    answer_pieces: int = 0
    line: TranscriptLine | None = None
    # A /sprite request: its service call has no stream to close, so /cancel only drops it
    makes_sprite: bool = False
    # Set by the main thread, read by the worker, which stops reading the stream when it can
    cancelled: threading.Event = dataclasses.field(default_factory=threading.Event)


class ConsoleCommand(BaseModel):
    """One slash command. The help and the completion both come from these."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    usage: str
    summary: str
    run: Callable[[str], None]


def describe_sprite(*, sprite: object) -> dict[str, Any]:
    """Describe one sprite from what the engine knows of every sprite.

    Args:
        sprite: The sprite, read and never changed.

    Returns:
        JSON-ready facts: its name and class, and whichever of the rest it has.

    """
    description: dict[str, Any] = {
        'name': getattr(sprite, 'name', None) or type(sprite).__name__,
        'class': type(sprite).__name__,
    }
    rect = getattr(sprite, 'rect', None)
    if rect is not None:
        description['rect'] = [rect.x, rect.y, rect.width, rect.height]
    for attribute in ('visible', 'world_x', 'world_y', 'velocity_x', 'velocity_y'):
        value = getattr(sprite, attribute, None)
        if value is not None:
            description[attribute] = round(value, 2) if isinstance(value, float) else value
    return description


def describe_scene(*, scene: Scene | None) -> dict[str, Any]:
    """Describe the scene for the player and the model, from its own state.

    Args:
        scene: The scene on screen, or None before the first frame has ended.

    Returns:
        JSON-ready facts. A pause screen describes the game it paused, as the debug overlay does.
        Every path in them follows the AI's path rule (``ai_introspection``, rule 6): the game's
        own description (``describe_for_ai``) and the sprites' names may name files.

    """
    if scene is None:
        return {'scene': None}
    subject = scene.debug_subject
    sprites = list(subject.all_sprites)
    described: dict[str, Any] = {
        'scene': subject.NAME,
        'class': type(subject).__name__,
        'paused': subject is not scene,
        'game_time_seconds': round(subject.game_time, 2),
        'screen': [subject.screen_width, subject.screen_height],
        'game': subject.describe_for_ai(),
        'sprite_count': len(sprites),
        'sprites': [
            describe_sprite(sprite=sprite) for sprite in sprites[:MAXIMUM_DESCRIBED_SPRITES]
        ],
    }
    return {key: with_paths_for_the_ai(value=item) for key, item in described.items()}


def wrapped_lines(*, text: str, font: TextFont, width: int) -> list[str]:
    """Wrap text to a pixel width, on spaces, breaking any word too long to fit.

    Args:
        text: The text, which may hold newlines.
        font: The font it will be drawn in.
        width: The width in pixels.

    Returns:
        The lines. A blank line of the text stays one.

    """
    lines: list[str] = []
    for paragraph in text.split('\n'):
        line = ''
        for word in paragraph.split(' '):
            candidate = f'{line} {word}' if line else word
            if font.size(candidate)[0] <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            line = word
            while font.size(line)[0] > width and len(line) > 1:
                fitting = len(line) - 1
                while fitting > 1 and font.size(line[:fitting])[0] > width:
                    fitting -= 1
                lines.append(line[:fitting])
                line = line[fitting:]
        lines.append(line)
    return lines


def fitting_tail(*, text: str, font: TextFont, width: int) -> str:
    """Return as much of the end of the text as fits a pixel width.

    Args:
        text: The text.
        font: The font it will be drawn in.
        width: The width in pixels.

    Returns:
        The tail, without measuring more than a pixel a character can hold.

    """
    earliest = max(0, len(text) - width)
    starts = range(earliest, len(text) + 1)
    first_fitting = bisect.bisect_left(
        starts, x=True, key=lambda start: font.size(text[start:])[0] <= width
    )
    return text[earliest + first_fitting :]


class AiConsole:
    """The console's state, input, drawing and requests."""

    def __init__(
        self,
        *,
        link: AiLink,
        locations: ServiceLocations,
        service_url: str | None = None,
        sprite_service: SpriteGenerationService | None = None,
        sprites_folder: Path | None = None,
    ) -> None:
        """Prepare the console, closed. Nothing is loaded until it's first drawn or used.

        Args:
            link: The game's session with the service: its state, and the models it reported.
            locations: Where the service is installed, and where history is kept.
            service_url: Where its REST API listens. None is the client's default.
            sprite_service: Generates ``/sprite``'s sprites. None: built on first use.
            sprites_folder: Where ``/sprite`` saves. None: the running game's package's
                ``sprites`` folder (``sprites.saved_sprites.game_sprites_folder``).

        """
        self.link = link
        self.locations = locations
        self.service_url = service_url
        self.sprites_folder = sprites_folder
        self._sprite_service = sprite_service
        self.is_open = False
        self.hidden_scancodes: set[int] = set()
        self.input_text = ''
        self.cursor = 0
        # What Ctrl-K cut, for Ctrl-Y. The console's own: the system clipboard is never touched
        self.cut_text = ''
        self.running: AiRequest | None = None
        self.requests_made = 0
        self.requests_failed = 0
        self.requests_cancelled = 0
        self.last_seconds: float | None = None
        self.last_pieces = 0
        self.last_answer = ''
        self.unread_answer = False
        self.scene: Scene | None = None
        self._held: dict[int, pygame.event.Event] = {}
        self._repeating: KeyRepeat | None = None
        self._updates: collections.deque[Callable[[], object]] = collections.deque()
        self._transcript: collections.deque[TranscriptLine] = collections.deque(
            maxlen=MAXIMUM_TRANSCRIPT_LINES
        )
        self._recalled: collections.deque[str] = collections.deque(maxlen=MAXIMUM_RECALLED_INPUTS)
        self._recall_position: int | None = None
        # Ctrl-R's search: its text (None when not searching), the match, and what to go back to
        self._search_query: str | None = None
        self._search_index: int | None = None
        self._search_original = ''
        self._search_failed = False
        self._past_questions: list[str] = []
        self._past_questions_requested = False
        self._conversation: list[dict[str, str]] = []
        self._scroll_lines = 0
        self._rendered_line_count = 0
        self._font: TextFont | None = None
        self._panel: pygame.Surface | None = None
        self._notice: pygame.Surface | None = None
        self.commands = {
            command.name: command
            for command in (
                ConsoleCommand(
                    name='ask',
                    usage='/ask QUESTION',
                    summary='ask the AI about what is on screen (or just type the question)',
                    run=self._ask,
                ),
                ConsoleCommand(
                    name='sprite',
                    usage='/sprite DESCRIPTION',
                    summary="make a sprite, save it in the game's sprites folder, and add it",
                    run=self._sprite,
                ),
                ConsoleCommand(
                    name='inspect',
                    usage='/inspect [NAME]',
                    summary='show the scene, or the sprites with NAME in their name',
                    run=self._inspect,
                ),
                ConsoleCommand(
                    name='ai',
                    usage='/ai',
                    summary='show the connection, the models and the requests so far',
                    run=self._status,
                ),
                ConsoleCommand(
                    name='cancel',
                    usage='/cancel',
                    summary='stop the request that is running',
                    run=self._cancel,
                ),
                ConsoleCommand(
                    name='history',
                    usage='/history [TEXT | clear]',
                    summary="this game's past questions, those holding TEXT, or forget them",
                    run=self._history,
                ),
                ConsoleCommand(
                    name='copy',
                    usage='/copy',
                    summary='copy the last answer to the system clipboard',
                    run=self._copy,
                ),
                ConsoleCommand(
                    name='paste',
                    usage='/paste',
                    summary='put the system clipboard on the input line, to edit before Enter',
                    run=self._paste,
                ),
                ConsoleCommand(
                    name='clear',
                    usage='/clear',
                    summary='empty this screen, and start the conversation over',
                    run=self._clear,
                ),
                ConsoleCommand(
                    name='help',
                    usage='/help [COMMAND]',
                    summary='list the commands, or show one',
                    run=self._help,
                ),
            )
        }
        self._editing_keys: dict[int, Callable[[], None]] = {
            pygame.K_ESCAPE: self._close,
            pygame.K_RETURN: self._submit,
            pygame.K_KP_ENTER: self._submit,
            pygame.K_BACKSPACE: self._delete_left,
            pygame.K_DELETE: self._delete_right,
            pygame.K_LEFT: lambda: self._move_cursor(self.cursor - 1),
            pygame.K_RIGHT: lambda: self._move_cursor(self.cursor + 1),
            pygame.K_HOME: lambda: self._move_cursor(0),
            pygame.K_END: lambda: self._move_cursor(len(self.input_text)),
            pygame.K_UP: lambda: self._recall(step=-1),
            pygame.K_DOWN: lambda: self._recall(step=1),
            pygame.K_PAGEUP: lambda: self._scroll(PAGE_LINES),
            pygame.K_PAGEDOWN: lambda: self._scroll(-PAGE_LINES),
            pygame.K_TAB: self._complete,
        }
        self._control_keys: dict[int, Callable[[], None]] = {
            pygame.K_a: lambda: self._move_cursor(0),
            pygame.K_e: lambda: self._move_cursor(len(self.input_text)),
            pygame.K_k: lambda: self._cut(start=self.cursor, end=len(self.input_text)),
            pygame.K_u: lambda: self._cut(start=0, end=self.cursor),
            pygame.K_w: lambda: self._cut(start=self._previous_word_start(), end=self.cursor),
            pygame.K_y: lambda: self._type(text=self.cut_text),
            pygame.K_c: self._interrupt,
            pygame.K_r: self._search_earlier,
        }
        self._shift_keys: dict[int, Callable[[], None]] = {
            pygame.K_UP: lambda: self._scroll(1),
            pygame.K_DOWN: lambda: self._scroll(-1),
        }
        self._alt_keys: dict[int, Callable[[], None]] = {
            pygame.K_LEFT: lambda: self._move_cursor(self._previous_word_start()),
            pygame.K_RIGHT: lambda: self._move_cursor(self._next_word_end()),
        }
        self._add_line(text='AI console. /help lists commands. Esc or ` closes.')

    # The doors' side: called on the main thread, every frame

    @property
    def needs_drawing(self) -> bool:
        """Whether anything is on screen: the console, or word of an answer waiting in it."""
        return self.is_open or self.unread_answer

    def filter_events(self, *, events: list[pygame.event.Event]) -> list[pygame.event.Event]:
        """Apply what the worker sent, then take this batch's keys that belong to the console.

        Args:
            events: The host's batch.

        Returns:
            What the game should see: the batch without those keys, plus a release for each key the
            game saw pressed if the console opened.

        """
        while self._updates:
            self._updates.popleft()()
        kept: list[pygame.event.Event] = []
        for event in events:
            if event.type not in KEYBOARD_EVENT_TYPES:
                kept.append(event)
            elif event.type == pygame.KEYDOWN:
                self._filter_key_down(event=event, kept=kept)
            elif event.type == pygame.KEYUP:
                self._filter_key_up(event=event, kept=kept)
            elif not self.is_open and not self.hidden_scancodes:
                # Text from a key the console took would arrive just after that key
                kept.append(event)
        if self._repeating is not None:
            self._repeat_held_key(repeating=self._repeating)
        return kept

    def masked_snapshot(self, *, snapshot: InputSnapshot) -> InputSnapshot:
        """Hide the console's keys from the frame's polled input.

        Args:
            snapshot: The host's snapshot.

        Returns:
            The snapshot the game should see: the same one when the console has nothing to hide.

        """
        if not self.is_open and not self.hidden_scancodes:
            return snapshot
        return dataclasses.replace(
            snapshot,
            pressed_scancodes=snapshot.pressed_scancodes - self.hidden_scancodes,
            modifiers=0 if self.is_open else snapshot.modifiers,
        )

    def draw(self, *, surface: pygame.Surface) -> None:
        """Draw the console, or the note that an answer is waiting, over the presented frame.

        Args:
            surface: The presented frame.

        """
        self._loaded_font()
        if not self.is_open:
            if self._notice is None:
                self._notice = self._rendered(text='AI replied: ` to read', color=NOTE_COLOR)
            blit_text(
                surface=surface, text_surface=self._notice, position=(MARGIN_PIXELS, MARGIN_PIXELS)
            )
            return
        if self._panel is None or self._panel.get_width() != surface.get_width():
            self._panel = self._rendered_panel(
                width=surface.get_width(), height=surface.get_height()
            )
        surface.blit(self._panel, (0, surface.get_height() - self._panel.get_height()))

    def status_lines(self) -> list[str]:
        """Describe the AI for this console's ``/ai`` and the debug overlay's AI panel.

        Returns:
            Lines of text.

        """
        lines = [f'Link: {self.link.state.value}, {self.link.round_trips} round trips']
        lines += [f'Model {model.get("id")}: {model.get("state")}' for model in self.link.models]
        lines.append(
            f'Requests: {self.requests_made} asked, {self.requests_failed} failed, '
            f'{self.requests_cancelled} cancelled'
        )
        if self.running is not None:
            lines.append(f'Running: {self._progress(request=self.running)}')
        if self.last_seconds is not None:
            lines.append(f'Last: {self.last_pieces} tokens in {self.last_seconds:.1f} s')
        return lines

    def stop(self) -> None:
        """Abandon what's running, as the run ends. Its daemon thread is never waited on."""
        if self.running is not None:
            self.running.cancelled.set()

    # Keys

    def _filter_key_down(
        self, *, event: pygame.event.Event, kept: list[pygame.event.Event]
    ) -> None:
        """Take a press that belongs to the console, or pass it to the game and remember it."""
        # A game's own posted key press may have no scancode
        scancode = getattr(event, 'scancode', None)
        if scancode in self.hidden_scancodes:
            # Pressed again with no release: SDL's own repeat, if a game has turned it on
            return
        if event.key == TOGGLE_KEY or scancode == TOGGLE_SCANCODE:
            self._set_open(is_open=not self.is_open, kept=kept)
            if scancode is not None:
                self.hidden_scancodes.add(scancode)
        elif not self.is_open or event.key in OVERLAY_KEYS:
            if not self.is_open and scancode is not None:
                self._held[scancode] = event
            kept.append(event)
        else:
            if scancode is not None:
                self.hidden_scancodes.add(scancode)
            self._edit(event=event)

    def _filter_key_up(self, *, event: pygame.event.Event, kept: list[pygame.event.Event]) -> None:
        """Take a release whose press was hidden from the game, or pass it on."""
        if self._repeating is not None and event.key == self._repeating.key:
            self._repeating = None
        scancode: int | None = getattr(event, 'scancode', None)
        if scancode is None:
            kept.append(event)
        elif scancode in self.hidden_scancodes:
            self.hidden_scancodes.discard(scancode)
        else:
            self._held.pop(scancode, None)
            kept.append(event)

    def _set_open(self, *, is_open: bool, kept: list[pygame.event.Event]) -> None:
        """Open or close it. Opening releases, for the game, what the game saw pressed."""
        self.is_open = is_open
        self._panel = None
        self._repeating = None
        self._search_query = None
        if not is_open:
            return
        self.unread_answer = False
        for scancode, press in self._held.items():
            kept.append(
                pygame.event.Event(
                    pygame.KEYUP,
                    key=press.key,
                    scancode=scancode,
                    mod=0,
                    unicode='',
                    window=None,
                )
            )
            self.hidden_scancodes.add(scancode)
        self._held.clear()

    def _edit(self, *, event: pygame.event.Event) -> None:
        """Act on one key press while open."""
        self._panel = None
        # A new key takes over from one being held, as on any keyboard
        self._repeating = None
        if self._search_query is not None and self._edit_search(event=event):
            return
        action = self._action_for(event=event)
        if action is None:
            self._type(text=getattr(event, 'unicode', ''))
            return
        action()
        if event.key in REPEATING_KEYS:
            self._repeating = KeyRepeat(
                key=event.key,
                action=action,
                next_seconds=clock.raw_counter_seconds() + REPEAT_DELAY_SECONDS,
                interval_seconds=REPEAT_FIRST_INTERVAL_SECONDS,
            )

    def _action_for(self, *, event: pygame.event.Event) -> Callable[[], None] | None:
        """Find what a key press does, its modifiers first.

        Returns:
            The action, or None for a key that only types.

        """
        modifiers = getattr(event, 'mod', 0)
        has_control = bool(modifiers & pygame.KMOD_CTRL)
        has_alt = bool(modifiers & pygame.KMOD_ALT)
        action = None
        # Windows reports AltGr as Ctrl+Alt, and AltGr+E types a character on many layouts
        if has_control and not has_alt:
            action = self._control_keys.get(event.key)
        elif has_alt and not has_control:
            action = self._alt_keys.get(event.key)
        elif modifiers & pygame.KMOD_SHIFT:
            action = self._shift_keys.get(event.key)
        return action or self._editing_keys.get(event.key)

    def _repeat_held_key(self, *, repeating: KeyRepeat) -> None:
        """Repeat the held key as many times as have come due, each interval shorter."""
        now = clock.raw_counter_seconds()
        repeats = 0
        while repeating.next_seconds <= now and repeats < MAXIMUM_REPEATS_PER_BATCH:
            repeating.action()
            repeating.interval_seconds = max(
                REPEAT_SHORTEST_INTERVAL_SECONDS,
                repeating.interval_seconds * REPEAT_ACCELERATION,
            )
            repeating.next_seconds += repeating.interval_seconds
            repeats += 1
            self._panel = None
        if repeating.next_seconds <= now:
            repeating.next_seconds = now + repeating.interval_seconds

    def _close(self) -> None:
        """Close it, with Esc."""
        self.is_open = False
        self._repeating = None

    def _cut(self, *, start: int, end: int) -> None:
        """Cut part of the line for Ctrl-Y. Nothing to cut keeps what was cut before."""
        cut = self.input_text[start:end]
        if cut:
            self.cut_text = cut
            self.input_text = self.input_text[:start] + self.input_text[end:]
            self.cursor = start

    def _previous_word_start(self) -> int:
        """Find where the word before the cursor starts, past any spaces in between.

        Returns:
            The position.

        """
        before = self.input_text[: self.cursor].rstrip(' ')
        return before.rfind(' ') + 1

    def _next_word_end(self) -> int:
        """Find where the word after the cursor ends, past any spaces in between.

        Returns:
            The position.

        """
        after = self.input_text[self.cursor :]
        word_start = len(after) - len(after.lstrip(' '))
        space = after.find(' ', word_start)
        return self.cursor + (len(after) if space < 0 else space)

    def _interrupt(self) -> None:
        """Ctrl-C: stop the running request, or with none running, empty the line."""
        if self.running is not None:
            self._cancel('')
        else:
            self._set_input(text='')
            self._recall_position = None

    # Ctrl-R's search of earlier input, newest first: this run's, then past runs' questions

    def _search_earlier(self) -> None:
        """Begin a search, or find the next older match of the one under way."""
        if self._search_query is not None:
            self._find_match(before=self._search_index)
            return
        self._search_query = ''
        self._search_index = None
        self._search_original = self.input_text
        self._search_failed = False
        if not self._past_questions_requested:
            self._past_questions_requested = True
            self._on_worker(work=partial(self._read_past_questions, self._history_path()))

    def _edit_search(self, *, event: pygame.event.Event) -> bool:
        """Act on a key press during a search.

        Returns:
            Whether the search took it. A key it doesn't take ends the search, keeping the match,
            and then does what it always does, so Enter runs the match and Left starts editing it.

        """
        search_query = required(self._search_query, what="the AI console's search query")
        if event.key == pygame.K_ESCAPE:
            self._set_input(text=self._search_original)
            self._search_query = None
            return True
        if event.key == pygame.K_BACKSPACE:
            self._search_query = search_query[:-1]
            self._find_match(before=None)
            return True
        action = self._action_for(event=event)
        if action == self._search_earlier:
            self._search_earlier()
            return True
        if action is not None:
            self._search_query = None
            return False
        text = getattr(event, 'unicode', '')
        if text and text.isprintable():
            self._search_query = search_query + text
            self._find_match(before=None)
        return True

    def _find_match(self, *, before: int | None) -> None:
        """Put the newest match older than an index on the line, one differing from the current."""
        query = (self._search_query or '').casefold()
        if not query:
            self._search_index = None
            self._search_failed = False
            self._set_input(text=self._search_original)
            return
        candidates = [*self._past_questions, *self._recalled]
        newest = len(candidates) if before is None else before
        for index in range(newest - 1, -1, -1):
            text = candidates[index]
            if query in text.casefold() and (before is None or text != candidates[before]):
                self._search_index = index
                self._search_failed = False
                self._set_input(text=text)
                return
        self._search_failed = True

    def _input_prompt(self) -> str:
        """Say what the input line is doing.

        Returns:
            What goes before the input's text.

        """
        if self._search_query is None:
            return '> '
        label = 'no match' if self._search_failed else 'search'
        return f'({label}: {self._search_query}) '

    def _delete_left(self) -> None:
        """Delete the character before the cursor."""
        if self.cursor > 0:
            self.input_text = self.input_text[: self.cursor - 1] + self.input_text[self.cursor :]
            self.cursor -= 1

    def _delete_right(self) -> None:
        """Delete the character after the cursor."""
        self.input_text = self.input_text[: self.cursor] + self.input_text[self.cursor + 1 :]

    def _move_cursor(self, position: int) -> None:
        """Move the cursor, staying within the line."""
        self.cursor = max(0, min(len(self.input_text), position))

    def _scroll(self, lines: int) -> None:
        """Move the transcript. Drawing limits it, as only drawing knows how lines wrap."""
        self._scroll_lines = max(0, self._scroll_lines + lines)

    def _type(self, *, text: str) -> None:
        """Insert printable text at the cursor."""
        if text and text.isprintable():
            self.input_text = self.input_text[: self.cursor] + text + self.input_text[self.cursor :]
            self.cursor += len(text)

    def _set_input(self, *, text: str) -> None:
        """Replace the input line, with the cursor at its end."""
        self.input_text = text
        self.cursor = len(text)

    def _recall(self, *, step: int) -> None:
        """Move through what was typed before; past the newest is an empty line."""
        if not self._recalled:
            return
        newest = len(self._recalled)
        position = newest if self._recall_position is None else self._recall_position
        position = max(0, min(newest, position + step))
        self._recall_position = position
        self._set_input(text='' if position == newest else self._recalled[position])

    def _complete(self) -> None:
        """Complete a command name, or list the choices when there are several."""
        if not self.input_text.startswith('/') or ' ' in self.input_text:
            return
        choices = [name for name in self.commands if name.startswith(self.input_text[1:])]
        if len(choices) == 1:
            self._set_input(text=f'/{choices[0]} ')
        elif choices:
            self._add_line(text=' '.join(f'/{name}' for name in choices), color=NOTE_COLOR)

    def _submit(self) -> None:
        """Run what's on the input line. Text without a slash is a question."""
        text = self.input_text.strip()
        self._set_input(text='')
        self._recall_position = None
        self._scroll_lines = 0
        if not text:
            return
        if not self._recalled or self._recalled[-1] != text:
            self._recalled.append(text)
        self._add_line(text=f'> {text}', color=YOU_COLOR)
        if not text.startswith('/'):
            self._ask(text)
            return
        name, _, argument = text[1:].partition(' ')
        command = self.commands.get(name)
        if command is None:
            self._add_line(text=f'No command /{name}: try /help', color=ERROR_COLOR)
        else:
            command.run(argument.strip())

    # Commands

    def _help(self, argument: str) -> None:
        """List the commands, or show one."""
        command = self.commands.get(argument.removeprefix('/'))
        if command is not None:
            self._add_line(text=f'{command.usage}: {command.summary}', color=NOTE_COLOR)
        elif argument:
            self._add_line(text=f'No command {argument}: try /help', color=ERROR_COLOR)
        else:
            for command in self.commands.values():
                self._add_line(text=f'{command.usage}: {command.summary}', color=NOTE_COLOR)
            self._add_line(text=KEYS_HELP, color=NOTE_COLOR)

    def _clear(self, _argument: str) -> None:
        """Empty the screen, and forget the conversation so far."""
        self._transcript.clear()
        self._conversation.clear()

    def _status(self, _argument: str) -> None:
        """Print the AI's state."""
        for line in self.status_lines():
            self._add_line(text=line, color=NOTE_COLOR)

    def _inspect(self, argument: str) -> None:
        """Print the scene, or the sprites whose name holds the argument."""
        description = describe_scene(scene=self.scene)
        if description['scene'] is None:
            self._add_line(text='No scene yet', color=ERROR_COLOR)
            return
        sprites: list[dict[str, Any]] = description.pop('sprites')
        if argument:
            matches = [
                sprite for sprite in sprites if argument.casefold() in sprite['name'].casefold()
            ]
            for sprite in matches:
                self._add_line(text=json.dumps(sprite), color=ANSWER_COLOR)
            if not matches:
                self._add_line(text=f'No sprite named like {argument}', color=ERROR_COLOR)
            return
        self._add_line(text=json.dumps(description), color=ANSWER_COLOR)
        for sprite in sprites:
            self._add_line(text=json.dumps(sprite), color=ANSWER_COLOR)

    def _cancel(self, _argument: str) -> None:
        """Stop the running request. Closing its stream is what stops the model's work."""
        if self.running is None:
            self._add_line(text='Nothing is running', color=NOTE_COLOR)
            return
        self.running.cancelled.set()
        self.requests_cancelled += 1
        cancelled = f'#{self.running.number} cancelled'
        if self.running.makes_sprite:
            cancelled += ': the AI service finishes it, and the sprite is dropped'
        self._add_line(text=cancelled, color=NOTE_COLOR)
        self.running = None

    def _start_refusal(self) -> str | None:
        """Say why no request can start now: one at a time, and only with an AI this run.

        Returns:
            The reason, or None when a request can start.

        """
        if self.running is not None:
            return f'#{self.running.number} is still running: /cancel to stop it'
        if self.link.state in {
            LinkState.NOT_ENOUGH_MEMORY,
            LinkState.UNAVAILABLE,
            LinkState.REFUSED,
        }:
            return f'No AI this run: {self.link.state.value}'
        return None

    def _ask(self, question: str) -> None:
        """Start a question on the worker, with the scene as it is right now."""
        refusal = self._start_refusal()
        if not question:
            self._add_line(text='/ask QUESTION', color=NOTE_COLOR)
        elif refusal is not None:
            self._add_line(text=refusal, color=ERROR_COLOR)
        else:
            self.requests_made += 1
            request = AiRequest(
                number=self.requests_made,
                question=question,
                started_seconds=clock.raw_counter_seconds(),
            )
            self.running = request
            request.line = self._add_line(text=f'#{request.number} thinking...', color=NOTE_COLOR)
            game_state = json.dumps(describe_scene(scene=self.scene))
            messages = [
                {
                    'role': 'system',
                    'content': f'{SYSTEM_PROMPT}\n\nThe game right now: {game_state}',
                },
                *self._conversation[-MAXIMUM_CONVERSATION_MESSAGES:],
                {'role': 'user', 'content': question},
            ]
            self._on_worker(work=partial(self._run_request, request, messages))

    def _sprite(self, description: str) -> None:
        """Start generating a sprite on the worker; it is added when it arrives (rule 1)."""
        refusal = self._start_refusal()
        if not description:
            self._add_line(text='/sprite DESCRIPTION', color=NOTE_COLOR)
        elif refusal is not None:
            self._add_line(text=refusal, color=ERROR_COLOR)
        elif self.scene is None:
            self._add_line(text='No scene yet', color=ERROR_COLOR)
        else:
            self.requests_made += 1
            request = AiRequest(
                number=self.requests_made,
                question=description,
                started_seconds=clock.raw_counter_seconds(),
                makes_sprite=True,
            )
            self.running = request
            request.line = self._add_line(
                text=f'#{request.number} generating {description}...', color=NOTE_COLOR
            )
            self._on_worker(work=partial(self._generate_sprite, request))

    def _sprite_generated(self, request: AiRequest, toml_text: str, sprite_name: str) -> None:
        """Post the sprite's spawn at the center of the camera's view, then save it on the worker.

        Text the sprite loader refuses spawns nothing and is not saved: a recording never
        carries a spawn that cannot build.
        """
        from glitchygames.events.sprite_spawn import SpriteSpawn, post_sprite_spawn
        from glitchygames.replay.tools.identity import game_package
        from glitchygames.sprites.saved_sprites import sprite_file_name
        from glitchygames.sprites.spawned import SpawnedSprite

        if request is not self.running:
            return
        if self.scene is None:
            self._failed(request, 'no scene to add it to')
            return
        game = self.scene.debug_subject
        try:
            SpawnedSprite.from_text(
                text=toml_text, source_name=f'#{request.number}', center_x=0.0, center_y=0.0
            )
        except ValueError as error:
            self._failed(request, str(error))
            return
        camera = game.camera
        post_sprite_spawn(
            spawn=SpriteSpawn(
                toml_text=toml_text,
                sprite_name=sprite_name,
                world_x=camera.world_x + camera.screen_width / 2,
                world_y=camera.world_y + camera.screen_height / 2,
            )
        )
        self.running = None
        self._set_request_line(
            request=request, text=f'#{request.number} {sprite_name} added', color=ANSWER_COLOR
        )
        file_stem = sprite_file_name(sprite_name=sprite_name, description=request.question)
        self._on_worker(
            work=partial(
                self._save_generated_sprite, request, toml_text, file_stem, game_package(game=game)
            )
        )

    def _history(self, argument: str) -> None:
        """Print or forget this game's past questions, reading the file on the worker."""
        path = self._history_path()
        if argument == 'clear':
            self._on_worker(work=partial(self._forget_history, path))
        else:
            self._on_worker(work=partial(self._read_history, path, argument))

    def _copy(self, _argument: str) -> None:
        """Copy the last answer to the system clipboard, on the worker."""
        if self.last_answer:
            self._on_worker(work=partial(self._write_clipboard, self.last_answer))
        else:
            self._add_line(text='No answer to copy yet', color=NOTE_COLOR)

    def _paste(self, _argument: str) -> None:
        """Bring the system clipboard to the input line, on the worker."""
        self._on_worker(work=self._read_clipboard)

    # The worker's side: these never touch console state directly, except through self._updates

    def _on_worker(self, *, work: Callable[[], None]) -> None:
        """Run work on a thread of its own, reporting anything it raises as text."""

        def guarded() -> None:
            try:
                work()
            except Exception as error:
                LOG.exception('The AI console failed')
                self._updates.append(partial(self._add_line, text=str(error), color=ERROR_COLOR))

        threading.Thread(target=guarded, name='ai-console', daemon=True).start()

    def _generate_sprite(self, request: AiRequest) -> None:
        """Ask the sprite service for the sprite; hand the main thread its text or why not."""
        # Imported here, on this thread: a run that makes no sprite never loads them
        from glitchygames.ai.local_service import DEFAULT_BASE_URL
        from glitchygames.services import SpriteGenerationService
        from glitchygames.services.exceptions import AIProviderError

        try:
            if self._sprite_service is None:
                self._sprite_service = SpriteGenerationService()
            result = self._sprite_service.generate_sprite(prompt=request.question)
        except AIProviderError as error:
            reason = f'the AI service at {DEFAULT_BASE_URL} cannot be reached ({error})'
            self._updates.append(partial(self._failed, request, reason))
            return
        # Anything else must still end the request, or every later one is refused as running
        except Exception as error:
            LOG.exception('Generating a sprite failed')
            self._updates.append(partial(self._failed, request, str(error)))
            return
        if request.cancelled.is_set():
            return
        if not result.success or not result.toml_content:
            reason = result.error or 'the service gave no sprite'
            self._updates.append(partial(self._failed, request, reason))
            return
        sprite_name = result.sprite_name or request.question
        self._updates.append(
            partial(self._sprite_generated, request, result.toml_content, sprite_name)
        )

    def _save_generated_sprite(
        self, request: AiRequest, toml_text: str, file_stem: str, package: str
    ) -> None:
        """Save a sprite that was added; say where, or why it was not saved."""
        from glitchygames.sprites.saved_sprites import game_sprites_folder, save_sprite

        folder = self.sprites_folder or game_sprites_folder(package=package)
        if folder is None:
            text = f'#{request.number} not saved: the game {package!r} has no folder'
            self._updates.append(partial(self._add_line, text=text, color=ERROR_COLOR))
            return
        try:
            path = save_sprite(toml_text=toml_text, file_stem=file_stem, sprites_folder=folder)
        except OSError as error:
            text = f'#{request.number} not saved: {error}'
            self._updates.append(partial(self._add_line, text=text, color=ERROR_COLOR))
            return
        self._updates.append(
            partial(self._add_line, text=f'#{request.number} saved {path}', color=NOTE_COLOR)
        )

    def _run_request(self, request: AiRequest, messages: list[dict[str, str]]) -> None:
        """Stream one answer to the main thread, then keep a record of it."""
        # Imported here, on this thread: a run that asks nothing never loads it
        from glitchygames.ai.local_service import LocalAIServiceError

        outcome = 'answered'
        answer = ''
        try:
            answer = self._read_stream(request=request, messages=messages)
        # ValueError: a stream line that wasn't JSON. Either way the request must end
        except (LocalAIServiceError, ValueError) as error:
            outcome = 'failed'
            self._updates.append(partial(self._failed, request, str(error)))
        if request.cancelled.is_set():
            outcome = 'cancelled'
        elif outcome == 'answered':
            self._updates.append(partial(self._finished, request))
        self._write_history(request=request, outcome=outcome, answer=answer, messages=messages)

    def _read_stream(self, *, request: AiRequest, messages: list[dict[str, str]]) -> str:
        """Pass each piece of the answer to the main thread, until it ends or is cancelled.

        Returns:
            The answer so far.

        """
        from glitchygames.ai.local_service import (
            DEFAULT_BASE_URL,
            REASONING_MODEL,
            LocalAIClient,
        )

        client = LocalAIClient(
            locations=self.locations, base_url=self.service_url or DEFAULT_BASE_URL
        )
        answer = ''
        for piece in client.stream(
            model=REASONING_MODEL, messages=messages, reasoning_effort=REASONING_EFFORT
        ):
            if request.cancelled.is_set():
                break
            if piece.is_answer:
                answer += piece.text
            self._updates.append(
                partial(self._received, request, text=piece.text, is_answer=piece.is_answer)
            )
        return answer

    def _write_history(
        self, *, request: AiRequest, outcome: str, answer: str, messages: list[dict[str, str]]
    ) -> None:
        """Append a record, with the game state the model saw, trimming the oldest."""
        path = self._history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            'at': clock.raw_wall_clock_time().isoformat(),
            'request': request.number,
            'outcome': outcome,
            'question': request.question,
            'seconds': round(clock.raw_counter_seconds() - request.started_seconds, 1),
            'answer': answer,
            'prompt': messages[0]['content'],
        }
        lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
        lines.append(json.dumps(record))
        text = '\n'.join(lines[-MAXIMUM_HISTORY_RECORDS:]) + '\n'
        # Aside then into place: a reader (or a crash mid-write) never finds the file part written
        write_aside_then_replace(
            destination=path, write=lambda aside: aside.write_text(text, encoding='utf-8')
        )

    def _read_history(self, path: Path, text: str) -> None:
        """Send the newest records holding the text to the transcript."""
        records = self._history_records(path=path)
        matching = [
            record for record in records if text.casefold() in record['question'].casefold()
        ]
        for record in matching[-MAXIMUM_HISTORY_LINES_SHOWN:]:
            question = record['question'][:QUESTION_PREVIEW_CHARACTERS]
            line = f'{record["at"][:19]} {record["outcome"]} {record["seconds"]} s: {question}'
            self._updates.append(partial(self._add_line, text=line, color=NOTE_COLOR))
        if not matching:
            self._updates.append(partial(self._add_line, text='No history', color=NOTE_COLOR))

    @staticmethod
    def _history_records(*, path: Path) -> list[dict[str, Any]]:
        """Read this game's history file.

        Returns:
            Its records, oldest first.

        """
        lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
        return [json.loads(line) for line in lines]

    def _read_past_questions(self, path: Path) -> None:
        """Send past runs' questions to Ctrl-R's search."""
        questions = [record['question'] for record in self._history_records(path=path)]
        self._updates.append(partial(self._take_past_questions, questions))

    def _write_clipboard(self, text: str) -> None:
        """Put text on the system clipboard, and say how that went."""
        try:
            system_clipboard().copy(text)
        except ClipboardUnavailableError as error:
            self._updates.append(partial(self._add_line, text=str(error), color=ERROR_COLOR))
        else:
            self._updates.append(
                partial(self._add_line, text='Copied the last answer', color=NOTE_COLOR)
            )

    def _read_clipboard(self) -> None:
        """Send the system clipboard's text to the input line."""
        try:
            text = system_clipboard().paste()
        except ClipboardUnavailableError as error:
            self._updates.append(partial(self._add_line, text=str(error), color=ERROR_COLOR))
        else:
            self._updates.append(partial(self._paste_text, text))

    def _forget_history(self, path: Path) -> None:
        """Delete this game's history file."""
        path.unlink(missing_ok=True)
        self._updates.append(partial(self._add_line, text='History forgotten', color=NOTE_COLOR))

    def _history_path(self) -> Path:
        """Return this game's history file, named for its package, so its scenes share it."""
        subject = None if self.scene is None else self.scene.debug_subject
        package = 'unknown' if subject is None else type(subject).__module__.partition('.')[0]
        return self.locations.history_directory / f'{package}.jsonl'

    # Applied on the main thread, from self._updates

    def _take_past_questions(self, questions: list[str]) -> None:
        """Keep past runs' questions, and search them if a search is under way."""
        self._past_questions = questions
        if self._search_query:
            self._find_match(before=None)
        self._panel = None

    def _paste_text(self, text: str) -> None:
        """Insert the clipboard's text at the cursor, as one line."""
        one_line = ''.join(
            character if character.isprintable() else ' '
            for character in ' '.join(text.splitlines())
        )
        if not one_line:
            self._add_line(text='The clipboard holds no text', color=NOTE_COLOR)
            return
        if len(one_line) > MAXIMUM_PASTED_CHARACTERS:
            self._add_line(
                text=f'Pasted only the first {MAXIMUM_PASTED_CHARACTERS} characters',
                color=NOTE_COLOR,
            )
        self._type(text=one_line[:MAXIMUM_PASTED_CHARACTERS])
        self._panel = None

    def _received(self, request: AiRequest, *, text: str, is_answer: bool) -> None:
        """Take one piece of a running request's stream."""
        if request is not self.running:
            return
        if is_answer:
            request.answer += text
            request.answer_pieces += 1
            self._show_answer_so_far(request=request)
        else:
            request.reasoning_pieces += 1
            if request.reasoning_pieces % 8 == 1:
                self._set_request_line(
                    request=request, text=self._progress(request=request), color=NOTE_COLOR
                )

    def _show_answer_so_far(self, *, request: AiRequest) -> None:
        """Show the answer as it grows, replacing the line that said it was thinking."""
        self._set_request_line(request=request, text=request.answer, color=ANSWER_COLOR)

    def _finished(self, request: AiRequest) -> None:
        """Finish a request that wasn't cancelled."""
        if request is not self.running:
            return
        self.running = None
        self.last_seconds = clock.raw_counter_seconds() - request.started_seconds
        self.last_pieces = request.answer_pieces + request.reasoning_pieces
        if not request.answer:
            self._set_request_line(
                request=request, text='The model gave no answer', color=ERROR_COLOR
            )
            self.requests_failed += 1
            return
        self.last_answer = request.answer
        self._conversation += [
            {'role': 'user', 'content': request.question},
            {'role': 'assistant', 'content': request.answer},
        ]
        self._add_line(
            text=f'#{request.number}: {self.last_pieces} tokens in {self.last_seconds:.1f} s',
            color=NOTE_COLOR,
        )
        if not self.is_open:
            self.unread_answer = True

    def _failed(self, request: AiRequest, reason: str) -> None:
        """Report a request that failed."""
        if request is not self.running:
            return
        self.running = None
        self.requests_failed += 1
        self._set_request_line(
            request=request, text=f'#{request.number} failed: {reason}', color=ERROR_COLOR
        )
        if not self.is_open:
            self.unread_answer = True

    # Text and drawing

    def _progress(self, *, request: AiRequest) -> str:
        """Describe a running request.

        Returns:
            A line of text.

        """
        seconds = clock.raw_counter_seconds() - request.started_seconds
        pieces = request.reasoning_pieces + request.answer_pieces
        return f'#{request.number} thinking: {pieces} tokens, {seconds:.0f} s'

    def _add_line(self, *, text: str, color: tuple[int, int, int] = NOTE_COLOR) -> TranscriptLine:
        """Add an entry to the transcript.

        Returns:
            The entry.

        """
        line = TranscriptLine(text=text, color=color)
        self._transcript.append(line)
        self._panel = None
        return line

    def _loaded_font(self) -> TextFont:
        """Return the console's font, loading it the first time it is needed.

        Returns:
            The debug font.

        """
        if self._font is None:
            self._font = load_debug_font()
        return self._font

    def _set_request_line(
        self, *, request: AiRequest, text: str, color: tuple[int, int, int]
    ) -> None:
        """Change a request's own line, wherever it is now: other commands may have run since."""
        line = required(request.line, what="the AI request's transcript line")
        line.text = text
        line.color = color
        self._panel = None

    def _rendered(self, *, text: str, color: tuple[int, int, int]) -> pygame.Surface:
        """Render a line of text.

        Returns:
            The rendered text.

        """
        return self._loaded_font().render(text, antialias=FontManager.antialias(), color=color)

    def _rendered_panel(self, *, width: int, height: int) -> pygame.Surface:
        """Render the whole console. Kept until something in it changes.

        Returns:
            The panel: the newest lines that fit, above the input line.

        """
        font = self._loaded_font()
        panel_height = round(height * HEIGHT_FRACTION)
        panel = pygame.Surface((width, panel_height), pygame.SRCALPHA)
        panel.fill(BACKGROUND_COLOR)
        text_width = width - 2 * MARGIN_PIXELS
        lines = [
            (wrapped, line.color)
            for line in self._transcript
            for wrapped in wrapped_lines(text=line.text, font=font, width=text_width)
        ]
        input_top = panel_height - LINE_HEIGHT_PIXELS - MARGIN_PIXELS
        fitting = max(1, input_top // LINE_HEIGHT_PIXELS)
        # Scrolled back, new lines arriving below shouldn't move what's being read
        if self._scroll_lines:
            self._scroll_lines += max(0, len(lines) - self._rendered_line_count)
        self._rendered_line_count = len(lines)
        self._scroll_lines = min(self._scroll_lines, max(0, len(lines) - fitting))
        end = len(lines) - self._scroll_lines
        top = input_top - LINE_HEIGHT_PIXELS * min(fitting, len(lines))
        for line, color in lines[max(0, end - fitting) : end]:
            if line:
                panel.blit(self._rendered(text=line, color=color), (MARGIN_PIXELS, top))
            top += LINE_HEIGHT_PIXELS
        if self._scroll_lines:
            note = self._rendered(
                text=f'scrolled back {self._scroll_lines} (Enter returns)', color=NOTE_COLOR
            )
            note_rect = note.get_rect(topright=(width - MARGIN_PIXELS, 0))
            panel.fill(BACKGROUND_COLOR, note_rect)
            panel.blit(note, note_rect)
        self._draw_input_line(panel=panel, input_top=input_top, text_width=text_width)
        return panel

    def _draw_input_line(self, *, panel: pygame.Surface, input_top: int, text_width: int) -> None:
        """Draw the prompt and input. It follows the cursor, what's right of it clipped."""
        font = self._loaded_font()
        # Drawn in pieces so the cursor sits between them
        prefix = self._input_prompt()
        room = max(1, text_width - font.size(prefix)[0])
        before = fitting_tail(text=self.input_text[: self.cursor], font=font, width=room)
        prompt = f'{prefix}{before}'
        panel.blit(self._rendered(text=prompt, color=INPUT_COLOR), (MARGIN_PIXELS, input_top))
        cursor_left = MARGIN_PIXELS + font.size(prompt)[0]
        pygame.draw.line(
            panel,
            INPUT_COLOR,
            (cursor_left, input_top),
            (cursor_left, input_top + LINE_HEIGHT_PIXELS - 2),
        )
        rest = self.input_text[self.cursor : self.cursor + room]
        if rest:
            panel.blit(self._rendered(text=rest, color=INPUT_COLOR), (cursor_left + 1, input_top))
