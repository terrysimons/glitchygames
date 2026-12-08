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
   a press (a key, a mouse or controller button) dismisses it.
5. The browser's prompt (the loader's rule 7, decisions 15 and 16) lists each font
   (``font_description_lines``: its family; its description; the scripts it covers in plain
   words; its designer and the copyright line of its pinned ``copyright`` artifact when that can
   be read before the download (``credits.font_notices``); its license by name, "Free license"
   for one the engine accepts, and for a fetch-only face that it comes only with the player's
   yes; its size and the host it comes from), then ``SUBSTITUTE_NOTE`` with the total size when
   several are listed (``download_prompt_lines``). No sample of a face is drawn: it cannot be
   before the download. Two buttons at the bottom, **Download** and **Play without**, are
   answered by a key (D or 1, P or 2) or a click inside a button (``download_choice_areas``).
6. The browser's report is rule 4's with a **Play with substitute fonts** button at the bottom:
   S or a click inside it (``substitute_area``) chooses substitutes; any other press dismisses.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

import pygame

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
# Rule 6: the browser's report's button
SUBSTITUTE_LABEL: Final[str] = 'S: Play with substitute fonts'
BUTTON_PADDING: Final[int] = 3
# Rule 4: the presses that dismiss the report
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
        The lines: family, description, scripts, credit, license, size and host.
    """
    entry = request.entry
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


def download_prompt_lines(*, requests: Sequence[FontRequest]) -> tuple[str, ...]:
    """Describe every font the browser's prompt lists, then what playing without them means.

    Returns:
        Each font's lines (a blank line between fonts), then ``SUBSTITUTE_NOTE``, with the total
            size when several are listed (rule 5).
    """
    lines: list[str] = []
    for index, request in enumerate(requests):
        if index:
            lines.append('')
        lines.extend(font_description_lines(request=request))
    lines.append('')
    if len(requests) > 1:
        total = sum(planned_download_bytes(request=request) for request in requests)
        lines.append(f'{SUBSTITUTE_NOTE} ({kilobytes(total)} KB in all)')
    else:
        lines.append(SUBSTITUTE_NOTE)
    return tuple(lines)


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
        top = self._draw_lines(lines=self.consent_lines(request=request), color=TEXT_COLOR)
        font = core_font(size=DETAIL_SIZE)
        line_height = font.get_linesize()
        self.choice_areas = {}
        top += line_height
        for choice, label in CHOICE_LABELS.items():
            rendered = render_line(font=font, text=label, color=CHOICE_COLOR)
            self.screen.blit(rendered, (MARGIN, top))
            self.choice_areas[choice] = pygame.Rect(0, top, self.screen.get_width(), line_height)
            top += line_height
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
        self._draw_lines(lines=report, color=TEXT_COLOR)
        self._present()
        return any(event.type in DISMISSING_EVENT_TYPES for event in events)

    def download_answer(
        self, *, requests: Sequence[FontRequest], events: Sequence[pygame.event.Event]
    ) -> DownloadChoice | None:
        """Draw the browser's prompt and read the frame's events (rule 5).

        Returns:
            The choice a key or a click inside a button made, or None.
        """
        self._draw_lines(
            lines=(DOWNLOAD_PROMPT_TITLE, '', *download_prompt_lines(requests=requests)),
            color=TEXT_COLOR,
        )
        self.download_choice_areas = self._draw_buttons(labels=DOWNLOAD_CHOICE_LABELS)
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
            ``substitute`` for S or a click inside the button, ``dismissed`` for any other press,
                or None.
        """
        self._draw_lines(lines=report, color=TEXT_COLOR)
        self.substitute_area = self._draw_buttons(labels={'substitute': SUBSTITUTE_LABEL})[
            'substitute'
        ]
        self._present()
        for event in events:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_s:
                return 'substitute'
            if event.type == pygame.MOUSEBUTTONDOWN and self.substitute_area.collidepoint(
                event.pos
            ):
                return 'substitute'
            if event.type in DISMISSING_EVENT_TYPES:
                return 'dismissed'
        return None

    def _draw_buttons[Choice: str](self, *, labels: dict[Choice, str]) -> dict[Choice, pygame.Rect]:
        """Draw one outlined button per label in a row along the bottom (rules 5 and 6).

        Returns:
            Each choice's button area, where a click answers it.
        """
        font = core_font(size=LINE_SIZE)
        height = font.get_linesize() + 2 * BUTTON_PADDING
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

    def _draw_lines(self, *, lines: Sequence[str], color: tuple[int, int, int]) -> int:
        """Fill the background and draw lines from the top, each wrapped to the width.

        Returns:
            The height the next line would start at.
        """
        self.screen.fill(BACKGROUND_COLOR)
        font = core_font(size=DETAIL_SIZE)
        width = self.screen.get_width() - 2 * MARGIN
        top = MARGIN
        for line in lines:
            for piece in wrapped(font=font, text=line, width=width):
                self.screen.blit(render_line(font=font, text=piece, color=color), (MARGIN, top))
                top += font.get_linesize()
        return top

    def _present(self) -> None:
        """Make the frame opaque and show it (rule 1)."""
        make_opaque(surface=self.screen)
        pygame.display.flip()
