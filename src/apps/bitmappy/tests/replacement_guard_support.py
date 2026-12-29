"""A stand-in for the editor's guard on replacing the sprite, for tests of a manager alone.

The managers (the AI's, the file I/O's) hand the editor ``replace_content_after_asking``
(``protocols.ReplacesContentAfterAsking``). A stand-in editor with nothing unsaved lets the
replacement through at once, as the real editor does; the real prompt is tested in
``test_bitmappy_replace_prompt.py`` with the real editor.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


class EditorWithNothingUnsaved:
    """The guard of an editor whose drawing has no unsaved changes: ``proceed`` runs at once."""

    replacement_is_waiting = False

    def replace_content_after_asking(
        self,
        *,
        what: str,
        proceed: Callable[[], object],
        declined: Callable[[], object] | None = None,
        replaces_ai_result: bool = False,
    ) -> None:
        """Run ``proceed``: there is nothing to ask about."""
        proceed()

    def remember_content_as_ai_result(self) -> None:
        """Note nothing: this editor never asks, so it has no use for the AI's last result."""
