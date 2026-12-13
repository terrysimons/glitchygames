"""The player's own files in the browser: a file picker to open, downloads to save.

The game's files live in Pyodide's in-memory file system, which the player cannot see
(glitchygames/user_files.py). browser/boot.py installs ``BrowserUserFiles``:

- ``open_file`` shows the browser's file picker; the chosen file is copied into
  ``directory`` and handed to the game between frames. A copy that fails (the browser cannot read
  the file, or the copy cannot be written) is logged on ``game.browser`` and handed to the game's
  ``on_failed`` instead, so the player is told
  (bugs/2026-12-13-browser-failed-file-open-is-silent.md).
- ``save_file`` hands a file the game saved to the player as a download.

Both start from the game's frame, a frame after the player's click. Measured 2026-10-24 in
Chromium 141 and WebKit 26 (../pygame-ce-wasm, the clipboard probe): the picker opens and the
download starts there; the click still counts as the player's gesture.
"""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import js
from browser_tasks import start_in_background
from pyodide.ffi import JsException, create_once_callable, create_proxy, to_js

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable, Sequence

    from pyodide.ffi import JsProxy

LOG = logging.getLogger('game.browser')

# How long a download's object URL is kept before it is released: the browser reads the file
# after the click returns
DOWNLOAD_URL_LIFETIME_MILLISECONDS = 60_000


class BrowserUserFiles:
    """Opens the player's files through the file picker and saves through downloads."""

    def __init__(self, *, directory: Path) -> None:
        """Copy opened files into ``directory``.

        Args:
            directory: Where opened files are copied (in Pyodide's file system).

        """
        self.directory = directory
        # Copies in flight: the event loop holds only weak references to tasks
        self._pending_copies: set[asyncio.Task[None]] = set()

    def open_file(
        self,
        *,
        accepted_extensions: Sequence[str],
        on_opened: Callable[[Path], None],
        on_failed: Callable[[str, Exception], None],
    ) -> None:
        """Show the file picker; ``on_opened`` gets the chosen file's copy (never if cancelled).

        Args:
            accepted_extensions: The extensions the picker offers.
            on_opened: Called with the copy's path.
            on_failed: Called with the chosen file's name and the error when it cannot be copied.

        """
        file_input = js.document.createElement('input')
        file_input.type = 'file'
        file_input.accept = ','.join(accepted_extensions)

        def release(_event: object = None) -> None:
            chosen_listener.destroy()
            cancel_listener.destroy()

        def chosen(_event: object) -> None:
            files = file_input.files
            if files.length:
                chosen_file = files.item(0)
                start_in_background(
                    work=self._copy_in(
                        chosen_file=chosen_file, on_opened=on_opened, on_failed=on_failed
                    ),
                    description=f'Opening {Path(chosen_file.name).name}',
                    keep_in=self._pending_copies,
                )
            release()

        chosen_listener = create_proxy(chosen)
        cancel_listener = create_proxy(release)
        file_input.addEventListener('change', chosen_listener)
        file_input.addEventListener('cancel', cancel_listener)
        file_input.click()

    async def _copy_in(
        self,
        *,
        chosen_file: JsProxy,
        on_opened: Callable[[Path], None],
        on_failed: Callable[[str, Exception], None],
    ) -> None:
        # Only the name: a browser gives no directories, but the name is the player's text
        name = Path(chosen_file.name).name
        path = self.directory / name
        try:
            # Rejects (JsException) when the browser cannot read the file: it changed or vanished
            contents = await chosen_file.arrayBuffer()
            self.directory.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents.to_bytes())
        except (JsException, OSError) as error:
            LOG.warning('Could not open %s: %s', name, error)
            on_failed(name, error)
            return
        LOG.info('Opened %s (%d bytes)', path.name, contents.byteLength)
        on_opened(path)

    def save_file(self, *, path: Path) -> None:
        """Download the file the game saved at ``path``, under its name."""
        contents = Path(path).read_bytes()
        array = js.Uint8Array.new(len(contents))
        array.assign(contents)
        blob = js.Blob.new(
            to_js([array]),
            to_js({'type': 'application/octet-stream'}, dict_converter=js.Object.fromEntries),
        )
        url = js.URL.createObjectURL(blob)
        anchor = js.document.createElement('a')
        anchor.href = url
        anchor.download = Path(path).name
        anchor.click()
        js.setTimeout(
            create_once_callable(lambda: js.URL.revokeObjectURL(url)),
            DOWNLOAD_URL_LIFETIME_MILLISECONDS,
        )
        LOG.info('Downloading %s (%d bytes)', anchor.download, len(contents))
