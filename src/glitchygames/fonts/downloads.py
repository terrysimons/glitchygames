"""The one gate every font download asks: may this process fetch a font now?

Font downloads (sub-plan 3 of the font library) are network requests to third parties. Rules:

1. One gate for every use (rule 3 of ``glitchygames/feature_flags.py``):
   ``reason_font_downloads_are_off()``, asked at each use, never kept from import time. It returns
   None when a download may happen, else why it may not, in this order: the variable, a replay,
   ``--headless``, the ``font-downloads`` flag (``--font-downloads`` / ``--no-font-downloads``,
   available in the browser too: a page downloads its fonts through its own fetch, after its
   player says yes; Task 17). With no engine there is no run to ask, so nothing downloads.
2. ``GLITCHYGAMES_FONT_DOWNLOADS`` is read at call time. Unset means the gate goes on to the rest.
   ``never`` means no download in this process or its children, whatever was asked. Any other value
   (empty included) is refused with ``FontDownloadsVariableError``, so a typo never leaves
   downloads on by accident. A game refuses such a value as its engine is made, on every run,
   with ``ExitCode.OPTIONS_REFUSED`` and the error's message (which names the variable and the
   values it allows), and ``font-cache-fill`` refuses it the same way. The test harness sets it
   to ``never`` for the whole session (tests/harness.py, checked by
   tests/test_font_download_isolation_guard.py), so no test, and no child of one, reaches the
   network.
3. A caller that must not depend on a running engine (the ``font-cache-fill`` tool, which
   downloads even with ``--no-font-downloads``) asks only the variable:
   ``reason_the_variable_forbids_font_downloads()``.
4. ``FontDownloadsDisabledError`` is what a client raises when the variable is ``never`` and no
   transport was injected.
5. ``reason_there_is_no_session`` is the one decision whether a download session is made (nothing
   missing, the gate above, or a cache that cannot store); it imports no httpx2, so the loader
   asks it before importing the session module, which imports the client. httpx2 is loaded only
   once a session will exist: on the desktop with its own transport, in the browser through
   ``httpx2-jsfetch`` (the page's fetch, which httpx2 picks under Emscripten).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final

from glitchygames.feature_flags import (
    FONT_DOWNLOADS,
    flag_state,
    reason_a_replay_forbids,
    reason_headless_forbids,
)
from glitchygames.fonts.font_cache import reason_the_cache_cannot_store

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from glitchygames.fonts.resolver import FontRequest

FONT_DOWNLOADS_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_DOWNLOADS'
NEVER: Final[str] = 'never'
NO_ENGINE_REASON: Final[str] = 'no game engine is running'


class FontDownloadsDisabledError(RuntimeError):
    """A font download was attempted where the gate says none may happen."""


class FontDownloadsVariableError(ValueError):
    """The variable holds a value that is neither unset nor ``never`` (rule 2)."""


def reason_the_variable_forbids_font_downloads() -> str | None:
    """Say whether ``GLITCHYGAMES_FONT_DOWNLOADS`` forbids downloads, reading it now (rule 2).

    Returns:
        The reason when the variable is ``never``, or None when it is unset.

    Raises:
        FontDownloadsVariableError: If it holds any other value.

    """
    configured = os.environ.get(FONT_DOWNLOADS_VARIABLE)
    if configured is None:
        return None
    if configured == NEVER:
        return f'{FONT_DOWNLOADS_VARIABLE} is {NEVER}'
    message = (
        f'{FONT_DOWNLOADS_VARIABLE} is {configured!r}: it must be unset or {NEVER!r} '
        '(no download in this process or its children)'
    )
    raise FontDownloadsVariableError(message)


def reason_font_downloads_are_off() -> str | None:
    """Say why a font may not be downloaded now, wherever the host is (rule 1).

    The engine imports are made here because the engine imports the font package (the way
    ``font_manager.current_game_package`` does).

    A variable holding a value other than ``never`` raises ``FontDownloadsVariableError`` (rule 2).

    Returns:
        The reason, or None when a download may happen.

    """
    from glitchygames.engine.game_engine import (
        NoRunningEngineError,
        current_engine,
    )
    from glitchygames.sources import is_replaying

    variable_reason = reason_the_variable_forbids_font_downloads()
    if variable_reason is not None:
        return variable_reason
    try:
        engine = current_engine()
    except NoRunningEngineError:
        return NO_ENGINE_REASON
    in_replay = is_replaying(replay_sources=engine.replay_sources)
    return (
        reason_a_replay_forbids(in_replay=in_replay)
        or reason_headless_forbids(options=engine.options)
        or flag_state(name=FONT_DOWNLOADS).off_reason
    )


def reason_there_is_no_session(*, requests: Sequence[FontRequest], root: Path | None) -> str | None:
    """Say why these requests get no download session, or None when one is made (rule 5).

    The one decision: the font loader asks it, then makes the session with
    ``session.font_download_session`` only when it gives no reason. It lives here, which imports
    no httpx2 (the session module does), so the loader can decide before it imports the session,
    and a start that needs no download never loads the client.

    Args:
        requests: What is missing (``resolver.missing_fonts``).
        root: The font cache root (``font_cache.font_cache_root``), or None when it is disabled.

    Returns:
        The reason (nothing is missing, downloads are off, or the cache cannot store), or None.
    """
    if not requests:
        return 'no declared font is missing'
    off_reason = reason_font_downloads_are_off()
    if off_reason is not None:
        return f'font downloads are off ({off_reason})'
    return reason_the_cache_cannot_store(root=root)
