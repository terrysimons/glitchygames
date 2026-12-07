"""The one gate every font download asks: may this process fetch a font now?

Font downloads (sub-plan 3 of the font library) are network requests to third parties. Rules:

1. One gate for every use (rule 3 of ``glitchygames/feature_flags.py``):
   ``reason_font_downloads_are_off()``, asked at each use, never kept from import time. It returns
   None when a download may happen, else why it may not, in this order: the variable, a replay,
   ``--headless``, the ``font-downloads`` flag (``--font-downloads`` / ``--no-font-downloads``,
   unavailable in the browser, whose game carries its fonts in its bundle). With no engine there
   is no run to ask, so nothing downloads.
2. ``GLITCHYGAMES_FONT_DOWNLOADS`` is read at call time. Unset means the gate goes on to the rest.
   ``never`` means no download in this process or its children, whatever was asked. Any other value
   (empty included) is refused with ``FontDownloadsVariableError``, so a typo never leaves
   downloads on by accident. The test harness sets it to ``never`` for the whole session
   (tests/harness.py, checked by tests/test_font_download_isolation_guard.py), so no test, and no
   child of one, reaches the network.
3. A caller that must not depend on a running engine (the ``font-cache-fill`` tool, which
   downloads even with ``--no-font-downloads``) asks only the variable:
   ``reason_the_variable_forbids_font_downloads()``.
4. ``FontDownloadsDisabledError`` is what a client raises when the variable is ``never`` and no
   transport was injected.
"""

from __future__ import annotations

import os
from typing import Final

from glitchygames.feature_flags import flag_state

FONT_DOWNLOADS_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_DOWNLOADS'
FONT_DOWNLOADS_FLAG: Final[str] = 'font-downloads'
NEVER: Final[str] = 'never'
REPLAY_REASON: Final[str] = 'never used in a replay'
HEADLESS_REASON: Final[str] = 'never used with --headless'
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
    from glitchygames.sources import has_scoped_sources

    variable_reason = reason_the_variable_forbids_font_downloads()
    if variable_reason is not None:
        return variable_reason
    try:
        engine = current_engine()
    except NoRunningEngineError:
        return NO_ENGINE_REASON
    if engine.replay_sources is not None or has_scoped_sources():
        return REPLAY_REASON
    if engine.options.get('headless'):
        return HEADLESS_REASON
    return flag_state(name=FONT_DOWNLOADS_FLAG).reason
