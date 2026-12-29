"""The wrapper's loading screen: the font loader's frames, drawn before the game is built.

plans/2026-12-05-font-library.md, sub-plan 3 (the owner's decision 1; the animated vignettes and
polish are sub-plan 8's). ``LoadingScreen`` is the loader's ``FontScreens``
(glitchygames/loading/loader.py): the host makes one over the game's display surface. Rules:

1. Everything is drawn on a plain, opaque background (``BACKGROUND_COLOR``) with the core face,
   Vera, through ``FontManager`` (never a face being downloaded: Vera is bundled, so it is what
   the screen can draw before anything arrives), then made opaque (glitchygames/opacity.py) and
   presented. One call is one frame.
2. The progress screen is one centered line (``loader.progress_line``), and below it a note while
   the session is waiting for its first byte or a stalled host (``WAITING_NOTE``). Any other
   step's progress is the same centered line, with no note (``draw_line``: ``Loading sounds: 3 of
   12``); the screen shows the step that is running.
3. The consent prompt for a fetch-only face names the face, describes it as the browser's prompt
   does (``font_character_lines``, the one shared description: its description, the scripts it
   covers, its designer and the copyright line of its pinned ``copyright`` artifact), then the
   site it comes from, its license id and, when the catalog states the license on a page, that
   page's address (a license kept beside the catalog is a path in the package:
   ``BUNDLED_TERMS_NOTE`` instead). Nothing meant for the owner (the catalog's review note) is
   shown. The catalog has no use-terms field, so the prompt shows the license page only. It is
   laid out as rule 5's prompt, by the same code (``_draw_paged_prompt``): the title
   (``CONSENT_PROMPT_TITLE``) at the top, the choices as buttons along the bottom, answered by a
   key (D, P, A or 1, 2, 3) or a click inside a button (``choice_areas``, set when the prompt is
   drawn), and the text between, cut above the buttons. Text too long for the window is paged,
   turned by **Next** and **Previous** (N and B, or their buttons), the title saying which page
   of how many; **Download it** and **Plain font, don't ask again** are offered only on the last
   page (``consent_labels``), so every line was shown before the player says yes or answers for
   good, and **Plain font** on every page. No answer shares a key with a page turn, and a page
   turn ends the frame's reading: a press after it in the same frame is ignored (it would
   answer a page never shown), so paging with a held or doubled N never answers. A click
   answers nothing for ``PAGE_TURN_ANSWER_HOLD_SECONDS`` after a page turn (reviews F1, F3):
   Next's spot on the page before the last is an answer's on the last, so a double-click on
   Next never answers (both prompts; keys are not held, as each names its own button). The
   hold is time, whatever the frame rate (a browser ticks at its display's, 120 Hz or more),
   read on glitchygames/clock.py's raw counter: the frame clock stands still before the game,
   as no frame closes while the loader runs, and the loader is never recorded or replayed (it
   paces its frames on the same counter).
4. The missing-fonts report is drawn line by line from the top, each wrapped to the width, until
   a press (a key, a mouse or controller button) dismisses it. A report taller than the space
   it has ends with ``REPORT_CUT_NOTE`` (the whole report is in the log, where the loader wrote
   it: a browser's console).
5. The browser's prompt (the loader's rule 7, decisions 15 and 16) lists each font
   (``font_description_lines``: its family; its description; the scripts it covers in plain words;
   its designer and the copyright line of its pinned ``copyright`` artifact when that can be read
   before the download (``credits.font_notices``); its license by name, "Free license" for one the
   engine accepts, and for a fetch-only face that it comes only with the player's yes and where its
   terms are (``license_terms_line``, rule 3's line: its license page, or ``BUNDLED_TERMS_NOTE``);
   its size and the host it comes from), then ``SUBSTITUTE_NOTE`` with the total size when several
   are listed (``download_prompt_lines``). A face the page cannot download (every source on a host
   that refuses cross-site reads: ``browser_hosts``) is named with that reason instead, and its
   bytes are left out of the total. No sample of a face is drawn: it cannot be before the download.
   Two buttons at the bottom, **Download** and **Play without**, are answered by a key (D or 1, P or
   2) or a click inside a button (``download_choice_areas``). The title is drawn at the top and the
   note just above the buttons; the list fills the space between (review I2: a small window, or many
   fonts). A prompt never hides what the player agrees to (re-review R1, the Ledger's ruling): every
   font in full when that fits; else each face that needs no yes in one line (``font_summary_line``:
   family, size, host and license name) and each face that does (fetch-only:
   ``needs_the_players_yes``) still in full; else that list on pages (``prompt_pages``), turned by
   **Next** and **Previous** (N and B, or their buttons), the title saying which page of how many.
   **Download** is offered only on the last page, so every page was shown before it answers; **Play
   without** is on every page; and when not one line of the list fits, Play without alone. Buttons
   that do not fit one row wrap onto more. Nothing is drawn within ``MARGIN`` of the buttons, so a
   click on text never lands on a button.
6. The browser's report is rule 4's with a **Play with substitute fonts** button at the bottom:
   S or a click inside it (``substitute_area``) chooses substitutes, and nothing else answers it
   (a missed click must not end the game: the loader's rule 7); its text stops above the button
   as rule 4 cuts it.
7. A mapped game pad answers every screen, on its controller layer (``CONTROLLERBUTTONDOWN``,
   the same button ids on every mapped pad; the engine opens the devices before the power-on and
   the font step: ``GameEngine.open_input_devices_before_the_game``). As the engine's pause and
   game-over screens (``gamepad_choice``): A or Start says yes (Download, Download it, Play with
   substitute fonts), B or Back no (Play without, Plain font); Y is "don't ask again", a button
   no page turn shares; the shoulders and the d-pad's left and right turn the pages
   (``PAGE_TURN_PAD_BUTTONS``). A pad's button names its answer as a key does: it answers only
   where the page shows that button, a page turn by it ends the frame's reading (rule 3), and it
   is never held after a page turn as a click is. Any pad button dismisses the report (rule 4).
   A joystick SDL has no mapping for (its joystick layer only, or ``--input-mode joystick``)
   does not answer: its button numbers name nothing in common.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final, Literal

import pygame

from glitchygames import clock
from glitchygames.fonts.browser_hosts import face_unreadable_in_the_browser
from glitchygames.fonts.credits import font_notices
from glitchygames.fonts.font_licenses import ACCEPTED_FONT_LICENSES, license_name
from glitchygames.fonts.font_manager import DEFAULT_FONT_NAME, FontManager, render_line
from glitchygames.fonts.scripts import scripts_in_plain_words
from glitchygames.loading.loader import (
    BYTES_PER_KILOBYTE,
    face_site,
    planned_download_bytes,
    progress_line,
)
from glitchygames.opacity import make_opaque
from glitchygames.scenes.builtin_scenes.gamepad_choice import CONTINUE_BUTTONS, QUIT_BUTTONS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from glitchygames.fonts.catalog import FontEntry
    from glitchygames.fonts.font_manager import TextFont
    from glitchygames.fonts.resolver import FontRequest
    from glitchygames.fonts.session import FetchProgress
    from glitchygames.loading.loader import ConsentChoice, DownloadChoice, SubstituteChoice

# Rule 5: the browser's prompt's buttons: its two answers, and the page turns of a paged list;
# rule 3: the consent prompt's, its three answers and the same page turns
type PageTurn = Literal['next', 'previous']
type PromptButton = DownloadChoice | PageTurn
type ConsentButton = ConsentChoice | PageTurn

# Rule 1: the plain background and the text colors
BACKGROUND_COLOR: Final[tuple[int, int, int]] = (16, 18, 32)
TEXT_COLOR: Final[tuple[int, int, int]] = (236, 236, 240)
NOTE_COLOR: Final[tuple[int, int, int]] = (150, 156, 176)
CHOICE_COLOR: Final[tuple[int, int, int]] = (255, 214, 102)
# The progress line's size, and the size of the report's and the prompt's lines (points)
LINE_SIZE: Final[int] = 14
DETAIL_SIZE: Final[int] = 12
MARGIN: Final[int] = 8
# Rule 2: where the note sits, as a fraction of the screen's height
NOTE_HEIGHT_FRACTION: Final[float] = 0.7
WAITING_NOTE: Final[str] = 'Waiting for the font server...'

# Rule 3: a license stated on a page is shown by its address; one kept beside the catalog (a
# path inside the package) is named by this note instead
LICENSE_PAGE_SCHEMES: Final[tuple[str, ...]] = ('https://', 'http://')
BUNDLED_TERMS_NOTE: Final[str] = 'The full license text comes with this game.'

# Rule 3: the consent prompt's title (and its paged form and that form's widest), its choices
# in the order drawn, and the keys that answer each
CONSENT_PROMPT_TITLE: Final[str] = 'This game uses a font you download only if you say yes:'
CONSENT_PROMPT_PAGED_TITLE: Final[str] = (
    'This game uses a font you download only if you say yes (page {page} of {pages}):'
)
WIDEST_CONSENT_PAGED_TITLE: Final[str] = (
    'This game uses a font you download only if you say yes (page 999 of 999):'
)
CHOICE_LABELS: Final[dict[ConsentChoice, str]] = {
    'download': 'D: Download it',
    'plain': 'P: Plain font',
    'never_ask': "A: Plain font, don't ask again",
}
CHOICE_KEYS: Final[dict[int, ConsentChoice]] = {
    pygame.K_d: 'download',
    pygame.K_1: 'download',
    pygame.K_p: 'plain',
    pygame.K_2: 'plain',
    pygame.K_a: 'never_ask',
    pygame.K_3: 'never_ask',
}
# Rule 5: the browser's prompt: its title, the note under the list, and its buttons and keys
DOWNLOAD_PROMPT_TITLE: Final[str] = 'This game uses fonts your browser does not have yet:'
DOWNLOAD_PROMPT_PAGED_TITLE: Final[str] = (
    'This game uses fonts your browser does not have yet (page {page} of {pages}):'
)
# The paged title's widest form (DOWNLOAD_PROMPT_PAGED_TITLE at page 999 of 999), which the
# layout reserves room for whatever the page count
WIDEST_PAGED_TITLE: Final[str] = (
    'This game uses fonts your browser does not have yet (page 999 of 999):'
)
SUBSTITUTE_NOTE: Final[str] = "Without these fonts, the game's text uses a substitute font."
DOWNLOAD_CHOICE_LABELS: Final[dict[DownloadChoice, str]] = {
    'download': 'D: Download',
    'play_without': 'P: Play without',
}
DOWNLOAD_CHOICE_KEYS: Final[dict[int, DownloadChoice]] = {
    pygame.K_d: 'download',
    pygame.K_1: 'download',
    pygame.K_p: 'play_without',
    pygame.K_2: 'play_without',
}
# Rule 7: a mapped game pad's buttons (SDL's controller layer, the same on every mapped pad).
# The engine's other screens' buttons (gamepad_choice: pause, game over): A or Start says yes,
# B or Back no; Y says "don't ask again" (no page turn shares it); the shoulders and the d-pad's
# left and right turn the pages
CONSENT_PAD_BUTTONS: Final[dict[int, ConsentChoice]] = {
    **dict.fromkeys(CONTINUE_BUTTONS, 'download'),
    **dict.fromkeys(QUIT_BUTTONS, 'plain'),
    pygame.CONTROLLER_BUTTON_Y: 'never_ask',
}
DOWNLOAD_PAD_BUTTONS: Final[dict[int, DownloadChoice]] = {
    **dict.fromkeys(CONTINUE_BUTTONS, 'download'),
    **dict.fromkeys(QUIT_BUTTONS, 'play_without'),
}
SUBSTITUTE_PAD_BUTTONS: Final[frozenset[int]] = frozenset(CONTINUE_BUTTONS)
NEXT_PAGE_LABEL: Final[str] = 'N: Next'
PREVIOUS_PAGE_LABEL: Final[str] = 'B: Previous'
PAGE_TURN_KEYS: Final[dict[int, PageTurn]] = {pygame.K_n: 'next', pygame.K_b: 'previous'}
PAGE_TURN_PAD_BUTTONS: Final[dict[int, PageTurn]] = {
    pygame.CONTROLLER_BUTTON_RIGHTSHOULDER: 'next',
    pygame.CONTROLLER_BUTTON_DPAD_RIGHT: 'next',
    pygame.CONTROLLER_BUTTON_LEFTSHOULDER: 'previous',
    pygame.CONTROLLER_BUTTON_DPAD_LEFT: 'previous',
}
# Rules 3 and 5 (reviews F1, F3): seconds after a page turn in which no click answers. Next's
# button on the page before the last stands where an answer stands on the last page, so a
# double-click on Next would land on that answer; half a second is past a double-click (Windows'
# default interval is 500 ms)
PAGE_TURN_ANSWER_HOLD_SECONDS: Final[float] = 0.5
PAGE_TURN_BUTTONS: Final[frozenset[str]] = frozenset({'next', 'previous'})
FETCH_ONLY_LICENSE_NOTE: Final[str] = 'this font comes only if you say yes'
# Rule 5: a face the page cannot download, in full and in one line
UNREADABLE_IN_THE_BROWSER_NOTE: Final[str] = (
    'This font cannot be downloaded in a browser, so a substitute font draws its text'
)
UNREADABLE_IN_THE_BROWSER_SUMMARY: Final[str] = 'cannot be downloaded in a browser'
# The glyphs that reach highest and lowest in the screens' text (line_height)
LINE_HEIGHT_PROBE: Final[str] = 'ÁÇÖgjpqy|()'
# Rule 4: the last line of a report cut short
REPORT_CUT_NOTE: Final[str] = '... (the whole report is in the log)'
# Rule 6: the browser's report's button
SUBSTITUTE_LABEL: Final[str] = 'S: Play with substitute fonts'
BUTTON_PADDING: Final[int] = 3
# Rule 4: the presses that dismiss the desktop's report
DISMISSING_EVENT_TYPES: Final[frozenset[int]] = frozenset({
    pygame.KEYDOWN,
    pygame.MOUSEBUTTONDOWN,
    pygame.JOYBUTTONDOWN,
    pygame.CONTROLLERBUTTONDOWN,
})


def core_font(*, size: int) -> TextFont:
    """Return Vera at a size, through FontManager (rule 1).

    Returns:
        The font.
    """
    return FontManager.text_font(
        font_config={
            'font_name': DEFAULT_FONT_NAME,
            'font_size': size,
            'font_bold': False,
            'font_italic': False,
        }
    )


def wrapped(*, font: TextFont, text: str, width: int) -> list[str]:
    """Cut a line into lines no wider than ``width``, at spaces (rule 4).

    A word wider than the width stays whole on a line of its own (a long URL).

    Returns:
        The lines; one empty line for empty text.
    """
    lines: list[str] = []
    current = ''
    for word in text.split(' '):
        candidate = word if not current else f'{current} {word}'
        if current and font.size(candidate)[0] > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    return lines


def kilobytes(byte_count: int) -> int:
    """Round a size up to whole kilobytes, as the prompt states sizes.

    Returns:
        The kilobytes.
    """
    return math.ceil(byte_count / BYTES_PER_KILOBYTE)


def font_character_lines(*, request: FontRequest) -> tuple[str, ...]:
    """Describe a face the same way in both prompts (rule 3 and rule 5).

    Returns:
        Its description, the scripts it covers in plain words, and its credit: family and
            designer, then the copyright line of its pinned ``copyright`` artifact when that can
            be read before the download.
    """
    entry = request.entry
    (notice,) = font_notices(font_ids=(entry.id,), catalogs=(request.catalog,))
    credit = f'{entry.family}, by {entry.designer}'
    return (
        entry.description,
        scripts_in_plain_words(scripts=entry.scripts),
        credit if notice.copyright is None else f'{credit}, {notice.copyright}',
    )


def license_terms_line(*, entry: FontEntry) -> str:
    """Say where a face's license terms are, the same in both prompts (rules 3 and 5).

    Only what a player can use: the license's page when the catalog states one. A license text
    kept beside the catalog is a path in the package, not an address (``BUNDLED_TERMS_NOTE``
    says the text comes with the game), and the catalog's review note is the owner's.

    Returns:
        The line.
    """
    license_text = entry.license.text
    if license_text.startswith(LICENSE_PAGE_SCHEMES):
        return f'Read the terms: {license_text}'
    return BUNDLED_TERMS_NOTE


def font_description_lines(*, request: FontRequest) -> tuple[str, ...]:
    """Describe one font for the browser's prompt (rule 5, decision 16).

    Returns:
        The lines: family, description, scripts, credit, license (and for a fetch-only face
            where its terms are), size and host; for a face the page cannot download, its family
            and why (rule 5).
    """
    entry = request.entry
    unreadable_reason = face_unreadable_in_the_browser(request=request)
    if unreadable_reason is not None:
        return (entry.family, f'{UNREADABLE_IN_THE_BROWSER_NOTE}: {unreadable_reason}')
    name = license_name(spdx=entry.license.spdx)
    if entry.fetch_only:
        license_lines = (
            f'License: {name} ({FETCH_ONLY_LICENSE_NOTE})',
            license_terms_line(entry=entry),
        )
    elif entry.license.spdx in ACCEPTED_FONT_LICENSES:
        license_lines = (f'Free license: {name}',)
    else:
        license_lines = (f'License: {name}',)
    return (
        entry.family,
        *font_character_lines(request=request),
        *license_lines,
        (
            f'{kilobytes(planned_download_bytes(request=request))} KB from '
            f'{face_site(request=request)}, kept so it downloads once'
        ),
    )


def font_summary_line(*, request: FontRequest) -> str:
    """Describe one font in one line, for a prompt whose full list does not fit (rule 5).

    Returns:
        Its family, size, host and license name, or that the page cannot download it.
    """
    family = request.entry.family
    if face_unreadable_in_the_browser(request=request) is not None:
        return f'{family}: {UNREADABLE_IN_THE_BROWSER_SUMMARY}'
    kilobyte_count = kilobytes(planned_download_bytes(request=request))
    return (
        f'{family}: {kilobyte_count} KB from {face_site(request=request)}, '
        f'{license_name(spdx=request.entry.license.spdx)}'
    )


def needs_the_players_yes(*, request: FontRequest) -> bool:
    """Say whether pressing Download is the player's yes to this face (a fetch-only face).

    Returns:
        True for a fetch-only face the page can download: rule 5 never summarizes it.
    """
    return request.entry.fetch_only and face_unreadable_in_the_browser(request=request) is None


def download_list_lines(*, requests: Sequence[FontRequest]) -> tuple[str, ...]:
    """Describe every font the browser's prompt lists in full, a blank line between fonts.

    Returns:
        The lines.
    """
    return separated([font_description_lines(request=request) for request in requests])


def substitute_note_line(*, requests: Sequence[FontRequest]) -> str:
    """Say what playing without the fonts means, with the total when several will download.

    Returns:
        ``SUBSTITUTE_NOTE``, with the downloadable faces' total size when there are several.
    """
    downloadable = [
        request for request in requests if face_unreadable_in_the_browser(request=request) is None
    ]
    if len(downloadable) > 1:
        total = sum(planned_download_bytes(request=request) for request in downloadable)
        return f'{SUBSTITUTE_NOTE} ({kilobytes(total)} KB in all)'
    return SUBSTITUTE_NOTE


def download_prompt_lines(*, requests: Sequence[FontRequest]) -> tuple[str, ...]:
    """Describe every font the browser's prompt lists, then what playing without them means.

    Returns:
        Each font's lines (a blank line between fonts), a blank line, then the substitute note
            (rule 5).
    """
    return (*download_list_lines(requests=requests), '', substitute_note_line(requests=requests))


def line_height(*, font: TextFont) -> int:
    """Give the height one drawn line takes: its line spacing, or its glyphs' if they are taller.

    A rendered line is as tall as its own glyphs reach, which can be a pixel more than the font's
    line spacing (Vera at 12 points: 15 for a line with a descender, against 14), so a line
    placed by the spacing alone could reach into what is below it. ``LINE_HEIGHT_PROBE`` holds
    the tallest and deepest glyphs the screens draw.

    Returns:
        The height in pixels.
    """
    probe = render_line(font=font, text=LINE_HEIGHT_PROBE, color=TEXT_COLOR)
    return max(font.get_linesize(), probe.get_height())


def lines_height(*, lines: Sequence[str], font: TextFont, width: int) -> int:
    """Measure how tall lines are drawn, each wrapped to the width.

    Returns:
        The height in pixels.
    """
    pieces = sum(len(wrapped(font=font, text=line, width=width)) for line in lines)
    return pieces * line_height(font=font)


def prompt_items(
    *, requests: Sequence[FontRequest], summarize: bool
) -> tuple[tuple[str, ...], ...]:
    """Give each font's lines in the prompt's list: in full, or summarized when it may be.

    Returns:
        One tuple of lines a font; summarized, a face that needs no yes is its summary line,
            and one that does is still in full (rule 5).
    """
    return tuple(
        (font_summary_line(request=request),)
        if summarize and not needs_the_players_yes(request=request)
        else font_description_lines(request=request)
        for request in requests
    )


def separated(items: Sequence[Sequence[str]]) -> tuple[str, ...]:
    """Join fonts' lines with a blank line between fonts.

    Returns:
        The lines.
    """
    lines: list[str] = []
    for index, item in enumerate(items):
        if index:
            lines.append('')
        lines.extend(item)
    return tuple(lines)


def prompt_pages(
    *, requests: Sequence[FontRequest], font: TextFont, width: int, height: int
) -> tuple[tuple[str, ...], ...]:
    """Fit the browser's prompt's list into the space it has, on pages when it must (rule 5).

    A prompt never hides what the player agrees to: every face is named with its license, and a
    face that needs the player's yes is always in full. So the list is every font in full when
    that fits, else the summarized list (``prompt_items``) when that fits, else the summarized
    list's wrapped lines cut into pages, a font starting a page of its own when it would fit on
    one rather than straddle two.

    Returns:
        The pages, each a tuple of lines that fits; none when not one line fits.
    """
    if height // line_height(font=font) <= 0:
        return ()
    items: tuple[tuple[str, ...], ...] = ()
    for summarize in (False, True):
        items = prompt_items(requests=requests, summarize=summarize)
        joined = separated(items)
        if lines_height(lines=joined, font=font, width=width) <= height:
            return (joined,)
    return cut_into_pages(items=items, font=font, width=width, height=height)


def cut_into_pages(
    *, items: Sequence[Sequence[str]], font: TextFont, width: int, height: int
) -> tuple[tuple[str, ...], ...]:
    """Cut items' wrapped lines into pages that fit (rules 3 and 5).

    An item starts a page of its own when it would fit on one rather than straddle two, and
    items on one page are separated by a blank line.

    Returns:
        The pages, each a tuple of lines that fits; none when not one line fits.
    """
    lines_per_page = height // line_height(font=font)
    if lines_per_page <= 0:
        return ()
    pages: list[list[str]] = [[]]
    for item in items:
        pieces = [piece for line in item for piece in wrapped(font=font, text=line, width=width)]
        page = pages[-1]
        if page and len(page) + 1 + len(pieces) > lines_per_page:
            # It starts a page when it fits on one, or when not even its first line fits here
            if len(pieces) <= lines_per_page or len(page) + 1 >= lines_per_page:
                pages.append([])
            else:
                page.append('')
        elif page:
            page.append('')
        for piece in pieces:
            if len(pages[-1]) >= lines_per_page:
                pages.append([])
            pages[-1].append(piece)
    return tuple(tuple(page) for page in pages)


def page_turn_labels(*, page: int, pages: int) -> dict[PromptButton, str]:
    """Give the prompt's buttons for one page: Download only once every page was shown (rule 5).

    Returns:
        The labels in the order drawn: Previous after the first page, Next before the last,
            Download on the last, and Play without on every page. With no page (not one line
            fits), Play without alone.
    """
    labels: dict[PromptButton, str] = {}
    if page > 0:
        labels['previous'] = PREVIOUS_PAGE_LABEL
    if page < pages - 1:
        labels['next'] = NEXT_PAGE_LABEL
    elif pages:
        labels['download'] = DOWNLOAD_CHOICE_LABELS['download']
    labels['play_without'] = DOWNLOAD_CHOICE_LABELS['play_without']
    return labels


def consent_labels(*, page: int, pages: int) -> dict[ConsentButton, str]:
    """Give the consent prompt's buttons for one page: a yes only once every page was shown.

    Rule 3, laid out as rule 5's prompt is. The plain font is an answer on every page; Download
    it and the lasting "don't ask again" only on the last, after every line was shown.

    Returns:
        The labels in the order drawn: Previous after the first page, Next before the last,
            Download it on the last, the plain font on every page, and "don't ask again" on the
            last. With no page (not one line fits), the plain font alone.
    """
    labels: dict[ConsentButton, str] = {}
    if page > 0:
        labels['previous'] = PREVIOUS_PAGE_LABEL
    last_page = pages > 0 and page >= pages - 1
    if pages and not last_page:
        labels['next'] = NEXT_PAGE_LABEL
    if last_page:
        labels['download'] = CHOICE_LABELS['download']
    labels['plain'] = CHOICE_LABELS['plain']
    if last_page:
        labels['never_ask'] = CHOICE_LABELS['never_ask']
    return labels


def fitted_report(
    *, report: Sequence[str], font: TextFont, width: int, height: int
) -> tuple[str, ...]:
    """Cut a report's wrapped lines to the height it has (rule 4).

    Returns:
        The wrapped lines that fit; when some do not, the last that fits is ``REPORT_CUT_NOTE``.
    """
    pieces = [piece for line in report for piece in wrapped(font=font, text=line, width=width)]
    fitting = height // line_height(font=font)
    if len(pieces) <= fitting:
        return tuple(pieces)
    if fitting <= 0:
        return ()
    return (*pieces[: fitting - 1], REPORT_CUT_NOTE)


class LoadingScreen:
    """The loader's screens on one surface (rules in the module docstring)."""

    def __init__(
        self, *, screen: pygame.Surface, counter: Callable[[], float] | None = None
    ) -> None:
        """Draw on ``screen``.

        Args:
            screen: The game's display surface.
            counter: Reads seconds for the click hold after a page turn (rule 3); None is
                glitchygames/clock.py's raw counter, looked up when called.
        """
        self._counter = counter
        self.screen = screen
        # The consent prompt: its buttons as last drawn, and the page of its text shown
        self.consent_labels: dict[ConsentButton, str] = {}
        self.choice_areas: dict[ConsentButton, pygame.Rect] = {}
        self.consent_page = 0
        self._consent_prompt_font = ''
        # The browser's prompt: its buttons as last drawn, and the page of its list shown
        self.download_labels: dict[PromptButton, str] = {}
        self.download_choice_areas: dict[PromptButton, pygame.Rect] = {}
        self.download_page = 0
        self._download_prompt_fonts: tuple[str, ...] = ()
        self.substitute_area = pygame.Rect(0, 0, 0, 0)
        # When the click hold after the last page turn ends, on the counter (reviews F1 and F3)
        self.answer_hold_ends_at = -math.inf

    def draw_progress(self, progress: FetchProgress) -> None:
        """Draw the progress line, and the note while waiting (rule 2)."""
        self.screen.fill(BACKGROUND_COLOR)
        width, height = self.screen.get_size()
        line = render_line(
            font=core_font(size=LINE_SIZE), text=progress_line(progress=progress), color=TEXT_COLOR
        )
        self.screen.blit(line, line.get_rect(center=(width // 2, height // 2)))
        if progress.waiting:
            note = render_line(
                font=core_font(size=DETAIL_SIZE), text=WAITING_NOTE, color=NOTE_COLOR
            )
            self.screen.blit(
                note, note.get_rect(center=(width // 2, int(height * NOTE_HEIGHT_FRACTION)))
            )
        self._present()

    def draw_line(self, line: str) -> None:
        """Draw one step's progress line on the plain background (rule 2; the loader's rule 8)."""
        self.screen.fill(BACKGROUND_COLOR)
        width, height = self.screen.get_size()
        text = render_line(font=core_font(size=LINE_SIZE), text=line, color=TEXT_COLOR)
        self.screen.blit(text, text.get_rect(center=(width // 2, height // 2)))
        self._present()

    @staticmethod
    def consent_lines(*, request: FontRequest) -> tuple[str, ...]:
        """Say what the prompt tells the player about a fetch-only face (rule 3).

        Returns:
            The lines under the title (``CONSENT_PROMPT_TITLE``), before the choices.
        """
        entry = request.entry
        return (
            entry.family,
            *font_character_lines(request=request),
            f'From: {face_site(request=request)}',
            f'License: {entry.license.spdx}',
            license_terms_line(entry=entry),
        )

    def consent_answer(
        self, *, request: FontRequest, events: Sequence[pygame.event.Event]
    ) -> ConsentChoice | None:
        """Draw the prompt for a fetch-only face and read the frame's events (rule 3).

        Laid out as the browser's prompt (rule 5): the choices are buttons along the bottom, the
        text is cut above them, and text too long for the window is paged, turned by Next and
        Previous (N and B, or their buttons). Download it and "don't ask again" answer only on
        the last page; the plain font on any.

        Returns:
            The choice a key or a click inside a button made, or None.
        """
        if request.entry.id != self._consent_prompt_font:
            self._consent_prompt_font = request.entry.id
            self.consent_page = 0
        self._draw_consent_prompt(request=request)
        button = self._paged_prompt_press(
            events=events,
            labels=self.consent_labels,
            areas=self.choice_areas,
            keys=(CHOICE_KEYS, PAGE_TURN_KEYS),
            pad_buttons=(CONSENT_PAD_BUTTONS, PAGE_TURN_PAD_BUTTONS),
        )
        match button:
            case 'next' | 'previous':
                self.consent_page += 1 if button == 'next' else -1
                # The new page was never seen: the frame's later presses answer nothing
                self._draw_consent_prompt(request=request)
                return None
            case _:
                return button

    def _draw_consent_prompt(self, *, request: FontRequest) -> None:
        """Draw the consent prompt's current page: title, text and that page's buttons."""
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        lines = self.consent_lines(request=request)

        def pages_for(height: int) -> tuple[tuple[str, ...], ...]:
            if lines_height(lines=lines, font=font, width=width) <= height:
                return (lines,)
            return cut_into_pages(items=(lines,), font=font, width=width, height=height)

        self.consent_page, self.consent_labels, self.choice_areas = self._draw_paged_prompt(
            titles=(CONSENT_PROMPT_TITLE, CONSENT_PROMPT_PAGED_TITLE, WIDEST_CONSENT_PAGED_TITLE),
            note=(),
            pages_for=pages_for,
            labels_for=consent_labels,
            page=self.consent_page,
        )

    def report_dismissed(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> bool:
        """Draw the missing-fonts report and read the frame's events (rule 4).

        Returns:
            True once a press dismissed it.
        """
        self.screen.fill(BACKGROUND_COLOR)
        self._draw_report(report=report, bottom=self.screen.get_height() - MARGIN)
        self._present()
        return any(event.type in DISMISSING_EVENT_TYPES for event in events)

    def download_answer(
        self, *, requests: Sequence[FontRequest], events: Sequence[pygame.event.Event]
    ) -> DownloadChoice | None:
        """Draw the browser's prompt and read the frame's events (rule 5).

        A list on pages turns with Next and Previous (keys N and B, or their buttons); Download
        answers only on the last page, after every page was shown, and Play without on any.

        Returns:
            The choice a key or a click inside a button made, or None.
        """
        fonts = tuple(request.entry.id for request in requests)
        if fonts != self._download_prompt_fonts:
            self._download_prompt_fonts = fonts
            self.download_page = 0
        self._draw_download_prompt(requests=requests)
        button = self._paged_prompt_press(
            events=events,
            labels=self.download_labels,
            areas=self.download_choice_areas,
            keys=(DOWNLOAD_CHOICE_KEYS, PAGE_TURN_KEYS),
            pad_buttons=(DOWNLOAD_PAD_BUTTONS, PAGE_TURN_PAD_BUTTONS),
        )
        match button:
            case 'next' | 'previous':
                self.download_page += 1 if button == 'next' else -1
                # The new page was never seen: the frame's later presses answer nothing
                self._draw_download_prompt(requests=requests)
                return None
            case _:
                return button

    def _paged_prompt_press[Button: str](
        self,
        *,
        events: Sequence[pygame.event.Event],
        labels: dict[Button, str],
        areas: dict[Button, pygame.Rect],
        keys: Sequence[Mapping[int, Button]],
        pad_buttons: Sequence[Mapping[int, Button]],
    ) -> Button | None:
        """Read a paged prompt's one press this frame (rules 3 and 5; reviews N1 and F1).

        The first press of a button the page shows counts. A page turn ends the frame's reading
        (its later presses would answer a page never shown) and starts the hold: for
        ``PAGE_TURN_ANSWER_HOLD_SECONDS`` after it no click answers (a click on an answer is
        passed over), so a double-click on Next never presses what the next page shows in its
        place. Only clicks are held: a key or a pad button names its button wherever it
        stands, and a page turn by either ends the frame (N1). Page turns are never held.

        Returns:
            The button pressed, or None.
        """
        now = clock.raw_counter_seconds() if self._counter is None else self._counter()
        holding = now < self.answer_hold_ends_at
        for event in events:
            button = self._pressed_prompt_button(
                event=event, labels=labels, areas=areas, keys=keys, pad_buttons=pad_buttons
            )
            if button is None:
                continue
            if button in PAGE_TURN_BUTTONS:
                self.answer_hold_ends_at = now + PAGE_TURN_ANSWER_HOLD_SECONDS
                return button
            if not holding or event.type != pygame.MOUSEBUTTONDOWN:
                return button
        return None

    @staticmethod
    def _pressed_prompt_button[Button: str](
        *,
        event: pygame.event.Event,
        labels: dict[Button, str],
        areas: dict[Button, pygame.Rect],
        keys: Sequence[Mapping[int, Button]],
        pad_buttons: Sequence[Mapping[int, Button]],
    ) -> Button | None:
        """Read which of a drawn prompt's buttons an event pressed (a key, a pad button, a click).

        A key or a game pad's button (its controller layer, rule 7) answers for the first button
        it names that the page shows; one the page shows no button for answers nothing.

        Returns:
            The button, or None for a press of no button the page shows.
        """
        if event.type in {pygame.KEYDOWN, pygame.CONTROLLERBUTTONDOWN}:
            named = (
                (key_buttons.get(event.key) for key_buttons in keys)
                if event.type == pygame.KEYDOWN
                else (pad_map.get(event.button) for pad_map in pad_buttons)
            )
            return next(
                (button for button in named if button is not None and button in labels), None
            )
        if event.type == pygame.MOUSEBUTTONDOWN:
            for button, area in areas.items():
                if area.collidepoint(event.pos):
                    return button
        return None

    def _draw_download_prompt(self, *, requests: Sequence[FontRequest]) -> None:
        """Draw the prompt's current page: title, list, note and that page's buttons (rule 5)."""
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN

        def pages_for(height: int) -> tuple[tuple[str, ...], ...]:
            return prompt_pages(requests=requests, font=font, width=width, height=height)

        self.download_page, self.download_labels, self.download_choice_areas = (
            self._draw_paged_prompt(
                titles=(DOWNLOAD_PROMPT_TITLE, DOWNLOAD_PROMPT_PAGED_TITLE, WIDEST_PAGED_TITLE),
                note=(substitute_note_line(requests=requests),),
                pages_for=pages_for,
                labels_for=page_turn_labels,
                page=self.download_page,
            )
        )

    def _draw_paged_prompt[Button: str](
        self,
        *,
        titles: tuple[str, str, str],
        note: Sequence[str],
        pages_for: Callable[[int], tuple[tuple[str, ...], ...]],
        labels_for: Callable[..., dict[Button, str]],
        page: int,
    ) -> tuple[int, dict[Button, str], dict[Button, pygame.Rect]]:
        """Draw one page of a prompt: title, text, note and the page's buttons (rules 3 and 5).

        The one layout both prompts share. The buttons are drawn along the bottom first, the note
        just above them, the title at the top, and the text between, cut to fit; text that does
        not fit at once is paged (the title then says which page of how many, and room is kept
        for its widest form and for the widest page's buttons).

        Args:
            titles: The title, its paged form (``{page}`` and ``{pages}``), and that form's
                widest.
            note: The lines drawn just above the buttons (none for the consent prompt).
            pages_for: Cuts the text into pages that fit a height in pixels.
            labels_for: The buttons for a page (``page``, ``pages``).
            page: The page asked for, clamped to the pages there are.

        Returns:
            The page drawn, its buttons' labels, and each button's area.
        """
        title, paged_title, widest_paged_title = titles
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        pages = pages_for(
            self._list_height(note=note, labels=labels_for(page=0, pages=1), title=title)
        )
        if len(pages) > 1:
            paged_height = min(
                self._list_height(
                    note=note,
                    labels=labels_for(page=index, pages=3),
                    title=widest_paged_title,
                )
                for index in range(3)
            )
            pages = pages_for(paged_height)
        page = max(0, min(page, len(pages) - 1))
        shown_title = (
            paged_title.format(page=page + 1, pages=len(pages)) if len(pages) > 1 else title
        )
        self.screen.fill(BACKGROUND_COLOR)
        labels = labels_for(page=page, pages=len(pages))
        areas = self.draw_buttons(labels=labels)
        text_bottom = min(area.top for area in areas.values()) - MARGIN
        note_top = text_bottom - lines_height(lines=note, font=font, width=width)
        list_top = self._draw_lines(
            lines=(shown_title, ''), color=TEXT_COLOR, top=MARGIN, bottom=note_top
        )
        listed = pages[page] if pages else ()
        self._draw_lines(
            lines=listed, color=TEXT_COLOR, top=list_top, bottom=note_top - line_height(font=font)
        )
        self._draw_lines(
            lines=note, color=TEXT_COLOR, top=max(note_top, MARGIN), bottom=text_bottom
        )
        self._present()
        return page, labels, areas

    def _list_height[Button: str](
        self, *, note: Sequence[str], labels: dict[Button, str], title: str
    ) -> int:
        """Measure the room the prompt's list has between its title and its note (rule 5).

        Returns:
            The height in pixels, at least 0.
        """
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        text_bottom = (
            self.screen.get_height() - MARGIN - self.buttons_height(labels=labels) - MARGIN
        )
        note_top = text_bottom - lines_height(lines=note, font=font, width=width)
        list_top = MARGIN + lines_height(lines=(title, ''), font=font, width=width)
        return max(0, note_top - line_height(font=font) - list_top)

    def substitute_answer(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> SubstituteChoice | None:
        """Draw the browser's report with its substitute-fonts button and read the events (rule 6).

        Returns:
            ``substitute`` for S, a pad's A or Start, or a click inside the button, else None:
                nothing else answers.
        """
        self.screen.fill(BACKGROUND_COLOR)
        self.substitute_area = self.draw_buttons(labels={'substitute': SUBSTITUTE_LABEL})[
            'substitute'
        ]
        self._draw_report(report=report, bottom=self.substitute_area.top - MARGIN)
        self._present()
        for event in events:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_s:
                return 'substitute'
            if event.type == pygame.CONTROLLERBUTTONDOWN and event.button in SUBSTITUTE_PAD_BUTTONS:
                return 'substitute'
            if event.type == pygame.MOUSEBUTTONDOWN and self.substitute_area.collidepoint(
                event.pos
            ):
                return 'substitute'
        return None

    def button_rows[Choice: str](
        self, *, labels: dict[Choice, str]
    ) -> list[list[tuple[Choice, pygame.Surface]]]:
        """Lay buttons out in rows as wide as the screen, in order (rules 5 and 6).

        Returns:
            Each row's buttons and their rendered labels; a button too wide for any row has one
                of its own.
        """
        font = core_font(size=LINE_SIZE)
        rows: list[list[tuple[Choice, pygame.Surface]]] = [[]]
        left = MARGIN
        for choice, label in labels.items():
            rendered = render_line(font=font, text=label, color=CHOICE_COLOR)
            button_width = rendered.get_width() + 2 * BUTTON_PADDING
            if rows[-1] and left + button_width > self.screen.get_width() - MARGIN:
                rows.append([])
                left = MARGIN
            rows[-1].append((choice, rendered))
            left += button_width + MARGIN
        return rows

    def buttons_height[Choice: str](self, *, labels: dict[Choice, str]) -> int:
        """Measure how tall the buttons' rows are, the gaps between them included.

        Returns:
            The height in pixels.
        """
        row_count = len(self.button_rows(labels=labels))
        button_height = line_height(font=core_font(size=LINE_SIZE)) + 2 * BUTTON_PADDING
        return row_count * button_height + (row_count - 1) * MARGIN

    def draw_buttons[Choice: str](self, *, labels: dict[Choice, str]) -> dict[Choice, pygame.Rect]:
        """Draw one outlined button per label, in rows along the bottom (rules 5 and 6).

        Returns:
            Each choice's button area, where a click answers it.
        """
        button_height = line_height(font=core_font(size=LINE_SIZE)) + 2 * BUTTON_PADDING
        top = self.screen.get_height() - MARGIN - self.buttons_height(labels=labels)
        areas: dict[Choice, pygame.Rect] = {}
        for row in self.button_rows(labels=labels):
            left = MARGIN
            for choice, rendered in row:
                area = pygame.Rect(
                    left, top, rendered.get_width() + 2 * BUTTON_PADDING, button_height
                )
                pygame.draw.rect(self.screen, CHOICE_COLOR, area, width=1)
                self.screen.blit(rendered, (area.left + BUTTON_PADDING, area.top + BUTTON_PADDING))
                areas[choice] = area
                left = area.right + MARGIN
            top += button_height + MARGIN
        return areas

    def _draw_report(self, *, report: Sequence[str], bottom: int) -> None:
        """Draw a report from the top, cut to end above ``bottom`` (rule 4)."""
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        fitted = fitted_report(report=report, font=font, width=width, height=bottom - MARGIN)
        self._draw_lines(lines=fitted, color=TEXT_COLOR, top=MARGIN, bottom=bottom)

    def _draw_lines(
        self, *, lines: Sequence[str], color: tuple[int, int, int], top: int, bottom: int
    ) -> int:
        """Draw lines from ``top``, each wrapped to the width, none crossing ``bottom``.

        Returns:
            The height the next line would start at.
        """
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        line_step = line_height(font=font)
        for line in lines:
            for piece in wrapped(font=font, text=line, width=width):
                if top + line_step > bottom:
                    return top
                self.screen.blit(render_line(font=font, text=piece, color=color), (MARGIN, top))
                top += line_step
        return top

    def _present(self) -> None:
        """Make the frame opaque and show it (rule 1)."""
        make_opaque(surface=self.screen)
        pygame.display.flip()
