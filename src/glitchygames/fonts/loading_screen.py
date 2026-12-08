"""The wrapper's loading screen: the font loader's frames, drawn before the game is built.

plans/2026-12-05-font-library.md, sub-plan 3 (the owner's decision 1; the animated vignettes and
polish are sub-plan 8's). ``LoadingScreen`` is the loader's ``FontScreens``
(glitchygames/fonts/loader.py): the host makes one over the game's display surface. Rules:

1. Everything is drawn on a plain, opaque background (``BACKGROUND_COLOR``) with the core face,
   Vera, through ``FontManager`` (never a face being downloaded: Vera is bundled, so it is what
   the screen can draw before anything arrives), then made opaque (glitchygames/opacity.py) and
   presented. One call is one frame.
2. The progress screen is one centered line (``loader.progress_line``), and below it a note while
   the session is waiting for its first byte or a stalled host (``WAITING_NOTE``).
3. The consent prompt for a fetch-only face names the face, the site it comes from, its license
   id and, when the catalog states the license on a page, that page's address (a license kept
   beside the catalog is a path in the package: ``BUNDLED_TERMS_NOTE`` instead). Nothing meant
   for the owner (the catalog's review note) is shown. Then three choices, answered by a key (D,
   P, N or 1, 2, 3) or a click on the choice's row (``choice_areas``, set when the prompt is
   drawn). The catalog does not record a face's designer, foundry or use terms yet, so the
   prompt cannot show them.
4. The missing-fonts report is drawn line by line from the top, each wrapped to the width, until
   a press (a key, a mouse or controller button) dismisses it. A report taller than the space
   it has ends with ``REPORT_CUT_NOTE`` (the whole report is in the log, where the loader wrote
   it: a browser's console).
5. The browser's prompt (the loader's rule 7, decisions 15 and 16) lists each font
   (``font_description_lines``: its family; its description; the scripts it covers in plain
   words; its designer and the copyright line of its pinned ``copyright`` artifact when that can
   be read before the download (``credits.font_notices``); its license by name, "Free license"
   for one the engine accepts, and for a fetch-only face that it comes only with the player's
   yes; its size and the host it comes from), then ``SUBSTITUTE_NOTE`` with the total size when
   several are listed (``download_prompt_lines``). A face the page cannot download (every
   source on a host that refuses cross-site reads: ``browser_hosts``) is named with that reason
   instead, and its bytes are left out of the total. No sample of a face is drawn: it cannot be
   before the download. Two buttons at the bottom, **Download** and **Play without**, are
   answered by a key (D or 1, P or 2) or a click inside a button (``download_choice_areas``).
   The title is drawn at the top and the note just above the buttons; the list fills the space
   between (review I2: a small window, or many fonts): every font in full when that fits, else
   one line a font (``font_summary_line``: family, size and host), else as many of those as
   fit and how many more (``prompt_list_lines``). Nothing is drawn within ``MARGIN`` of the
   buttons, so a click on text never lands on a button.
6. The browser's report is rule 4's with a **Play with substitute fonts** button at the bottom:
   S or a click inside it (``substitute_area``) chooses substitutes, and nothing else answers it
   (a missed click must not end the game: the loader's rule 7); its text stops above the button
   as rule 4 cuts it.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

import pygame

from glitchygames.fonts.browser_hosts import face_unreadable_in_the_browser
from glitchygames.fonts.credits import font_notices
from glitchygames.fonts.font_licenses import ACCEPTED_FONT_LICENSES, license_name
from glitchygames.fonts.font_manager import DEFAULT_FONT_NAME, FontManager, render_line
from glitchygames.fonts.loader import (
    BYTES_PER_KILOBYTE,
    face_site,
    planned_download_bytes,
    progress_line,
)
from glitchygames.fonts.scripts import scripts_in_plain_words
from glitchygames.opacity import make_opaque

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.fonts.font_manager import TextFont
    from glitchygames.fonts.loader import ConsentChoice, DownloadChoice, SubstituteChoice
    from glitchygames.fonts.resolver import FontRequest
    from glitchygames.fonts.session import FetchProgress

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

# Rule 3: the choices, in the order drawn, and the keys that answer each
CHOICE_LABELS: Final[dict[ConsentChoice, str]] = {
    'download': 'D: Download it',
    'plain': 'P: Use the plain font',
    'never_ask': "N: Use the plain font, and don't ask again",
}
CHOICE_KEYS: Final[dict[int, ConsentChoice]] = {
    pygame.K_d: 'download',
    pygame.K_1: 'download',
    pygame.K_p: 'plain',
    pygame.K_2: 'plain',
    pygame.K_n: 'never_ask',
    pygame.K_3: 'never_ask',
}
# Rule 5: the browser's prompt: its title, the note under the list, and its buttons and keys
DOWNLOAD_PROMPT_TITLE: Final[str] = 'This game uses fonts your browser does not have yet:'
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


def font_description_lines(*, request: FontRequest) -> tuple[str, ...]:
    """Describe one font for the browser's prompt (rule 5, decision 16).

    Returns:
        The lines: family, description, scripts, credit, license, size and host; for a face the
            page cannot download, its family and why (rule 5).
    """
    entry = request.entry
    unreadable_reason = face_unreadable_in_the_browser(request=request)
    if unreadable_reason is not None:
        return (entry.family, f'{UNREADABLE_IN_THE_BROWSER_NOTE}: {unreadable_reason}')
    (notice,) = font_notices(font_ids=(entry.id,), catalogs=(request.catalog,))
    credit = f'{entry.family}, by {entry.designer}'
    name = license_name(spdx=entry.license.spdx)
    if entry.fetch_only:
        license_line = f'License: {name} ({FETCH_ONLY_LICENSE_NOTE})'
    elif entry.license.spdx in ACCEPTED_FONT_LICENSES:
        license_line = f'Free license: {name}'
    else:
        license_line = f'License: {name}'
    return (
        entry.family,
        entry.description,
        scripts_in_plain_words(scripts=entry.scripts),
        credit if notice.copyright is None else f'{credit}, {notice.copyright}',
        license_line,
        (
            f'{kilobytes(planned_download_bytes(request=request))} KB from '
            f'{face_site(request=request)}, kept so it downloads once'
        ),
    )


def font_summary_line(*, request: FontRequest) -> str:
    """Describe one font in one line, for a prompt whose full list does not fit (rule 5).

    Returns:
        Its family, size and host, or that the page cannot download it.
    """
    family = request.entry.family
    if face_unreadable_in_the_browser(request=request) is not None:
        return f'{family}: {UNREADABLE_IN_THE_BROWSER_SUMMARY}'
    kilobyte_count = kilobytes(planned_download_bytes(request=request))
    return f'{family}: {kilobyte_count} KB from {face_site(request=request)}'


def download_list_lines(*, requests: Sequence[FontRequest]) -> tuple[str, ...]:
    """Describe every font the browser's prompt lists in full, a blank line between fonts.

    Returns:
        The lines.
    """
    lines: list[str] = []
    for index, request in enumerate(requests):
        if index:
            lines.append('')
        lines.extend(font_description_lines(request=request))
    return tuple(lines)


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


def prompt_list_lines(
    *, requests: Sequence[FontRequest], font: TextFont, width: int, height: int
) -> tuple[str, ...]:
    """Fit the browser's prompt's list into the space it has (rule 5).

    Returns:
        Every font in full when that fits, else one line a font, else as many of those as fit
            and how many more (nothing when not even that line fits).
    """
    full = download_list_lines(requests=requests)
    if lines_height(lines=full, font=font, width=width) <= height:
        return full
    summaries = tuple(font_summary_line(request=request) for request in requests)
    if lines_height(lines=summaries, font=font, width=width) <= height:
        return summaries
    for shown in range(len(summaries) - 1, -1, -1):
        candidate = (*summaries[:shown], f'and {len(summaries) - shown} more fonts')
        if lines_height(lines=candidate, font=font, width=width) <= height:
            return candidate
    return ()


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

    def __init__(self, *, screen: pygame.Surface) -> None:
        """Draw on ``screen``.

        Args:
            screen: The game's display surface.
        """
        self.screen = screen
        self.choice_areas: dict[ConsentChoice, pygame.Rect] = {}
        self.download_choice_areas: dict[DownloadChoice, pygame.Rect] = {}
        self.substitute_area = pygame.Rect(0, 0, 0, 0)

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

    @staticmethod
    def consent_lines(*, request: FontRequest) -> tuple[str, ...]:
        """Say what the prompt tells the player about a fetch-only face (rule 3).

        Returns:
            The lines, before the choices.
        """
        entry = request.entry
        # Only what a player can use: the license's page when it is one. The catalog's review
        # note is the owner's, and a license text kept beside the catalog is a path in the
        # package, not an address (BUNDLED_TERMS_NOTE says the text comes with the game)
        license_text = entry.license.text
        terms = (
            (f'Read the terms: {license_text}',)
            if license_text.startswith(LICENSE_PAGE_SCHEMES)
            else (BUNDLED_TERMS_NOTE,)
        )
        return (
            'This game uses a font you download only if you say yes:',
            entry.family,
            f'From: {face_site(request=request)}',
            f'License: {entry.license.spdx}',
            *terms,
        )

    def consent_answer(
        self, *, request: FontRequest, events: Sequence[pygame.event.Event]
    ) -> ConsentChoice | None:
        """Draw the prompt for a fetch-only face and read the frame's events (rule 3).

        Returns:
            The choice a key or a click on a choice's row made, or None.
        """
        self.screen.fill(BACKGROUND_COLOR)
        top = self._draw_lines(
            lines=self.consent_lines(request=request),
            color=TEXT_COLOR,
            top=MARGIN,
            bottom=self.screen.get_height(),
        )
        font = core_font(size=DETAIL_SIZE)
        line_step = line_height(font=font)
        self.choice_areas = {}
        top += line_step
        for choice, label in CHOICE_LABELS.items():
            rendered = render_line(font=font, text=label, color=CHOICE_COLOR)
            self.screen.blit(rendered, (MARGIN, top))
            self.choice_areas[choice] = pygame.Rect(0, top, self.screen.get_width(), line_step)
            top += line_step
        self._present()
        for event in events:
            if event.type == pygame.KEYDOWN and event.key in CHOICE_KEYS:
                return CHOICE_KEYS[event.key]
            if event.type == pygame.MOUSEBUTTONDOWN:
                for choice, area in self.choice_areas.items():
                    if area.collidepoint(event.pos):
                        return choice
        return None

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

        Returns:
            The choice a key or a click inside a button made, or None.
        """
        self.screen.fill(BACKGROUND_COLOR)
        self.download_choice_areas = self.draw_buttons(labels=DOWNLOAD_CHOICE_LABELS)
        text_bottom = min(area.top for area in self.download_choice_areas.values()) - MARGIN
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        line_step = line_height(font=font)
        note = (substitute_note_line(requests=requests),)
        note_top = text_bottom - lines_height(lines=note, font=font, width=width)
        list_top = self._draw_lines(
            lines=(DOWNLOAD_PROMPT_TITLE, ''), color=TEXT_COLOR, top=MARGIN, bottom=note_top
        )
        listed = prompt_list_lines(
            requests=requests,
            font=font,
            width=width,
            height=max(0, note_top - line_step - list_top),
        )
        self._draw_lines(lines=listed, color=TEXT_COLOR, top=list_top, bottom=note_top)
        self._draw_lines(
            lines=note, color=TEXT_COLOR, top=max(note_top, MARGIN), bottom=text_bottom
        )
        self._present()
        for event in events:
            if event.type == pygame.KEYDOWN and event.key in DOWNLOAD_CHOICE_KEYS:
                return DOWNLOAD_CHOICE_KEYS[event.key]
            if event.type == pygame.MOUSEBUTTONDOWN:
                for choice, area in self.download_choice_areas.items():
                    if area.collidepoint(event.pos):
                        return choice
        return None

    def substitute_answer(
        self, *, report: Sequence[str], events: Sequence[pygame.event.Event]
    ) -> SubstituteChoice | None:
        """Draw the browser's report with its substitute-fonts button and read the events (rule 6).

        Returns:
            ``substitute`` for S or a click inside the button, else None: nothing else answers.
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
            if event.type == pygame.MOUSEBUTTONDOWN and self.substitute_area.collidepoint(
                event.pos
            ):
                return 'substitute'
        return None

    def draw_buttons[Choice: str](self, *, labels: dict[Choice, str]) -> dict[Choice, pygame.Rect]:
        """Draw one outlined button per label in a row along the bottom (rules 5 and 6).

        Returns:
            Each choice's button area, where a click answers it.
        """
        font = core_font(size=LINE_SIZE)
        height = line_height(font=font) + 2 * BUTTON_PADDING
        top = self.screen.get_height() - MARGIN - height
        left = MARGIN
        areas: dict[Choice, pygame.Rect] = {}
        for choice, label in labels.items():
            rendered = render_line(font=font, text=label, color=CHOICE_COLOR)
            area = pygame.Rect(left, top, rendered.get_width() + 2 * BUTTON_PADDING, height)
            pygame.draw.rect(self.screen, CHOICE_COLOR, area, width=1)
            self.screen.blit(rendered, (area.left + BUTTON_PADDING, area.top + BUTTON_PADDING))
            areas[choice] = area
            left = area.right + MARGIN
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
