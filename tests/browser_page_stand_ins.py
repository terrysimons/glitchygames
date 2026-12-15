"""Stand-ins for the browser page that browser/*.py modules talk to, for desktop tests.

Built from the page's and Pyodide's contracts, not from what the modules expect:

- ``document.getElementById`` returns the element, or JavaScript's null when the page has none.
  Pyodide (314) hands that null to Python as ``pyodide.ffi.jsnull``: a distinct object that is
  falsy and is not None, and reading an attribute of it raises ``AttributeError: 'JsNull' object
  has no attribute ...`` (measured in Chrome:
  bugs/2026-12-13-browser-page-lookup-misses-js-null.md).
- Every lookup (``getElementById``, ``createElement``) hands Python a fresh JsProxy of the element:
  ``is`` between two of them is False, ``==`` (JavaScript's ``===``) compares the element.
- ``createElement`` makes a detached element; ``getElementById`` finds it only once it is
  appended to the document.
- ``window.setInterval(callback, milliseconds)`` returns an id; ``clearInterval(id)`` stops it.
  The stand-in runs nothing on its own: ``run_interval_callbacks`` calls each live one once, as
  one period passing does, so no wall-clock time decides an outcome.
- ``window.requestAnimationFrame(callback)`` calls the callback once, with the frame's timestamp
  in milliseconds, at the next display frame; the stand-in runs nothing on its own:
  ``run_animation_frame`` calls each pending callback once.
- ``Date.now()`` is milliseconds; the stand-in's is set by the test (``StandInDate.milliseconds``).
- ``navigator.clipboard`` exists only in a secure context: on a page served over plain HTTP the
  property is absent and reading it raises ``AttributeError`` (``getattr(..., None)`` then gives
  None). ``clipboard.writeText(text)`` returns a Promise: ``.catch(handler)`` calls the handler
  with the rejection (Safari refuses a write outside the key's own handler).
- A paste event's ``clipboardData.getData('text/plain')`` is a string, empty when the clipboard
  held no text.
- ``URL.createObjectURL(blob)`` returns a URL that works until ``URL.revokeObjectURL(url)``;
  ``anchor.click()`` on an anchor with ``download`` starts a download of what its ``href`` names
  at that moment (a revoked URL downloads nothing). ``setTimeout(callback, milliseconds)`` runs
  nothing on its own: ``run_timeouts`` runs each pending one.
- ``<input type=file>`` has a ``files`` FileList (empty until the player chooses); a chosen
  ``File`` has a ``name`` (never a directory) and an async ``arrayBuffer()``.
- ``pyodide.ffi.create_proxy`` wraps a callable for JavaScript; ``destroy()`` releases it, after
  which calling it fails (Pyodide raises "This borrowed proxy was automatically destroyed").
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import types
from typing import TYPE_CHECKING, Any

from tests.harness import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from pytest_mock import MockerFixture

BROWSER_DIRECTORY = PROJECT_ROOT / 'browser'


class StandInJsNull:
    """``pyodide.ffi.jsnull``: JavaScript's null in Python; falsy, not None, no attributes."""

    def __bool__(self) -> bool:
        """JavaScript's null is falsy.

        Returns:
            False.
        """
        return False

    def __repr__(self) -> str:
        """Pyodide's repr of it.

        Returns:
            ``jsnull``.
        """
        return 'jsnull'

    def __getattr__(self, name: str) -> Any:
        """Reading any attribute fails, as on the page.

        Raises:
            AttributeError: Always, worded as Pyodide words it.
        """
        message = f"'JsNull' object has no attribute '{name}'"
        raise AttributeError(message)

    def __setattr__(self, name: str, value: object) -> None:
        """Setting any attribute fails too (JavaScript: "Cannot set properties of null").

        Raises:
            AttributeError: Always.
        """
        del value
        message = f"'JsNull' object has no attribute '{name}'"
        raise AttributeError(message)


class StandInStyle:
    """An element's ``style``: only ``display`` is read here."""

    def __init__(self) -> None:
        """Start with no inline display."""
        self.display = ''


class StandInElement:
    """A page element: its id, text, inline style, attributes and listeners."""

    def __init__(
        self, *, tag: str, element_id: str = '', jsnull: StandInJsNull | None = None
    ) -> None:
        """Make a detached element."""
        self.tag = tag
        self.id = element_id
        self.textContent = ''
        # An <input>'s type and accept, an <a>'s href and download (empty until set)
        self.type = ''
        self.accept = ''
        self.href = ''
        self.download = ''
        self.style = StandInStyle()
        self.attributes: dict[str, str] = {}
        self.listeners: list[tuple[str, Callable[[object], None], object]] = []
        # An <input type=file>'s FileList: empty until the player chooses
        self.files = StandInFileList(
            files=[], jsnull=jsnull if jsnull is not None else StandInJsNull()
        )
        self.clicks = 0
        # What a click does (an anchor with ``download`` starts one); set by the document
        self.on_click: Callable[[StandInElement], None] | None = None
        # The DOM's names, bound to this element's methods
        self.setAttribute = self.set_attribute
        self.addEventListener = self.add_event_listener

    def set_attribute(self, name: str, value: str) -> None:
        """Set an attribute (``style`` included, as the DOM keeps it)."""
        self.attributes[name] = value

    def add_event_listener(
        self, event_type: str, listener: Callable[[object], None], options: object = None
    ) -> None:
        """Keep the listener."""
        self.listeners.append((event_type, listener, options))

    def click(self) -> None:
        """Click the element, as a script does."""
        self.clicks += 1
        if self.on_click is not None:
            self.on_click(self)

    def dispatch(self, *, event_type: str) -> None:
        """Call each listener for ``event_type`` once, as the page does for one event."""
        for entry in list(self.listeners):
            listened_type, listener, options = entry
            if listened_type != event_type:
                continue
            # A listener added with {once: true} is removed as it is called (the DOM's contract)
            if isinstance(options, dict) and options.get('once') and entry in self.listeners:
                self.listeners.remove(entry)
            listener(types.SimpleNamespace(type=event_type))


class StandInElementProxy:
    """What a lookup gives Python for an element: a fresh JsProxy each time.

    ``is`` between two proxies of one element is False; ``==`` and ``!=`` (JavaScript's ``===``
    and ``!==``) compare the elements. Reads and writes go to the element.
    """

    def __init__(self, element: StandInElement) -> None:
        """Wrap ``element``."""
        object.__setattr__(self, 'wrapped', element)

    def __eq__(self, other: object) -> bool:
        """``===`` on the elements (a proxy, or the element itself as a test holds it).

        Returns:
            Whether both are the same element.
        """
        return self.wrapped is getattr(other, 'wrapped', other)

    def __ne__(self, other: object) -> bool:
        """``!==`` on the elements.

        Returns:
            Whether they are different elements.
        """
        return not self == other

    def __hash__(self) -> int:
        """Hash the element, as ``==`` compares it.

        Returns:
            The element's identity hash.
        """
        return id(self.wrapped)

    def __getattr__(self, name: str) -> Any:
        """Read from the element.

        Returns:
            The attribute.
        """
        return getattr(self.wrapped, name)

    def __setattr__(self, name: str, value: object) -> None:
        """Write to the element."""
        setattr(self.wrapped, name, value)


class StandInArrayBuffer:
    """What ``file.arrayBuffer()`` resolves to: bytes with ``to_bytes()`` and ``byteLength``."""

    def __init__(self, data: bytes, *, to_bytes_error: BaseException | None = None) -> None:
        """Hold the bytes; with ``to_bytes_error``, copying them into Python fails.

        Args:
            data: The bytes.
            to_bytes_error: What ``to_bytes()`` raises instead (a ``MemoryError`` for a file too
                large for the page's 32-bit memory).
        """
        self.data = data
        self.byteLength = len(data)  # the DOM's name
        self._to_bytes_error = to_bytes_error

    def to_bytes(self) -> bytes:
        """Copy the contents into Python.

        Returns:
            The bytes (the buffer's ``to_bytes_error`` is raised instead, when it has one).
        """
        if self._to_bytes_error is not None:
            raise self._to_bytes_error
        return self.data


class StandInFile:
    """A ``File`` the player chose: a name (the browser gives no directory) and its bytes."""

    def __init__(
        self,
        *,
        name: str,
        data: bytes,
        read_error: BaseException | None = None,
        to_bytes_error: BaseException | None = None,
    ) -> None:
        """Make a file; with ``read_error``, reading it fails (the file changed or vanished).

        Args:
            name: The file's bare name.
            data: Its bytes.
            read_error: What awaiting ``arrayBuffer()`` raises instead: the Promise rejects (a
                ``NotReadableError`` DOMException), which Pyodide raises as ``JsException``.
            to_bytes_error: What its contents' ``to_bytes()`` raises (StandInArrayBuffer).
        """
        self.name = name
        self._data = data
        self._read_error = read_error
        self._to_bytes_error = to_bytes_error
        self.arrayBuffer = self.array_buffer  # the DOM's name

    async def array_buffer(self) -> StandInArrayBuffer:
        """Read the contents (a Promise on the page).

        Returns:
            The contents (the file's ``read_error`` is raised instead, when it has one).
        """
        if self._read_error is not None:
            raise self._read_error
        return StandInArrayBuffer(self._data, to_bytes_error=self._to_bytes_error)


class StandInFileList:
    """A ``FileList``: ``length`` and ``item(index)``."""

    def __init__(self, *, files: list[StandInFile], jsnull: StandInJsNull) -> None:
        """Hold the chosen files (none: the player chose nothing)."""
        self._files = files
        self._jsnull = jsnull
        self.length = len(files)

    def item(self, index: int) -> StandInFile | StandInJsNull:
        """Return the file at ``index``.

        Returns:
            The file, or JavaScript's null past the end (``jsnull`` in Python, never None).
        """
        return self._files[index] if 0 <= index < len(self._files) else self._jsnull


class StandInBody:
    """``document.body``: the elements appended to the page."""

    def __init__(self) -> None:
        """Start empty."""
        self.children: list[StandInElement] = []
        self.appendChild = self.append_child  # the DOM's name

    def append_child(self, element: StandInElement | StandInElementProxy) -> StandInElement:
        """Append an element (or the proxy of one) to the page.

        Returns:
            The element, as the DOM does.
        """
        appended = element.wrapped if isinstance(element, StandInElementProxy) else element
        self.children.append(appended)
        return appended


class StandInDocument:
    """``document``: elements found by id once they are in the page."""

    def __init__(self, *, jsnull: StandInJsNull, elements: list[StandInElement]) -> None:
        """Hold the page's elements (what index.html has)."""
        self._jsnull = jsnull
        self.body = StandInBody()
        # The DOM's names, bound to this document's methods
        # Replaceable: an older Pyodide answered None for null (tests/test_browser_page.py)
        self.getElementById: Callable[[str], StandInElementProxy | StandInJsNull | None] = (
            self.get_element_by_id
        )
        self.createElement = self.create_element
        self.addEventListener = self.add_event_listener
        self.listeners: list[tuple[str, Callable[[object], None]]] = []
        # Every element createElement made, in order (appended to the page or not)
        self.created_elements: list[StandInElement] = []
        # What a click on an anchor with ``download`` does (set by the page, which owns the URLs)
        self.on_anchor_click: Callable[[StandInElement], None] | None = None
        for element in elements:
            self.body.appendChild(element)
        self.lookups: list[str] = []

    def get_element_by_id(self, element_id: str) -> StandInElementProxy | StandInJsNull:
        """Return the page's element with this id, or JavaScript's null.

        Returns:
            A fresh proxy of the element, or ``jsnull`` (never None: Pyodide's conversion of
            null).
        """
        self.lookups.append(element_id)
        for element in self.body.children:
            if element.id == element_id:
                return StandInElementProxy(element)
        return self._jsnull

    def create_element(self, tag: str) -> StandInElementProxy:
        """Make a detached element.

        Returns:
            A proxy of the element, not yet in the page.
        """
        element = StandInElement(tag=tag, jsnull=self._jsnull)
        self.created_elements.append(element)
        if tag == 'a':
            element.on_click = self._click_anchor
        return StandInElementProxy(element)

    def _click_anchor(self, anchor: StandInElement) -> None:
        if self.on_anchor_click is not None:
            self.on_anchor_click(anchor)

    def add_event_listener(self, event_type: str, listener: Callable[[object], None]) -> None:
        """Keep the listener (``document.addEventListener``)."""
        self.listeners.append((event_type, listener))

    def dispatch(self, *, event_type: str, event: object) -> None:
        """Call each listener for ``event_type`` once, with ``event``."""
        for listened_type, listener in list(self.listeners):
            if listened_type == event_type:
                listener(event)


class StandInProxy:
    """What ``create_proxy`` returns: callable until destroyed."""

    def __init__(self, function: Callable[..., Any]) -> None:
        """Wrap ``function``."""
        self.function = function
        self.destroyed = False
        # How often destroy() was called, so a test can tell one release from a repeated one
        self.destroy_count = 0

    def __call__(self, *arguments: object) -> Any:
        """Call the wrapped function.

        Returns:
            Its result.

        Raises:
            RuntimeError: When the proxy was destroyed (Pyodide raises an Error there too).
        """
        if self.destroyed:
            message = 'This borrowed proxy was automatically destroyed'
            raise RuntimeError(message)
        return self.function(*arguments)

    def destroy(self) -> None:
        """Release the proxy."""
        self.destroyed = True
        self.destroy_count += 1


class StandInOnceProxy(StandInProxy):
    """What ``create_once_callable`` returns: it destroys itself after its first call."""

    def __call__(self, *arguments: object) -> Any:
        """Call the wrapped function, then release the proxy (a second call fails).

        Returns:
            Its result.
        """
        try:
            return super().__call__(*arguments)
        finally:
            self.destroy()


class StandInParentWindow:
    """``window.parent``: the messages posted to it."""

    def __init__(self) -> None:
        """Start with nothing posted."""
        self.posted: list[object] = []
        self.postMessage = self.post_message  # the DOM's name

    def post_message(self, message: object, target_origin: str) -> None:
        """Keep the message."""
        del target_origin
        self.posted.append(message)


class StandInWindowProxy:
    """What a read of ``js.window`` or ``window.parent`` gives Python: a fresh JsProxy each time.

    In Pyodide every attribute read makes a new proxy object, so ``is`` between two reads is always
    False; only ``==`` and ``!=`` (JavaScript's ``===`` and ``!==``) compare what they wrap.
    """

    def __init__(self, target: Any) -> None:
        """Wrap ``target`` (the page object behind the proxy)."""
        self.wrapped = target

    def __eq__(self, other: object) -> bool:
        """``===`` on the wrapped objects.

        Returns:
            Whether both wrap the same object.
        """
        return isinstance(other, StandInWindowProxy) and self.wrapped is other.wrapped

    def __ne__(self, other: object) -> bool:
        """``!==`` on the wrapped objects.

        Returns:
            Whether they wrap different objects.
        """
        return not self == other

    def __hash__(self) -> int:
        """Hash what is wrapped, as ``==`` compares it.

        Returns:
            The wrapped object's identity hash.
        """
        return id(self.wrapped)

    def __getattr__(self, name: str) -> Any:
        """Read from the wrapped object; ``parent`` is a fresh proxy again.

        Returns:
            The attribute, a method bound to the wrapped object, or a proxy for ``parent``. Reading
            ``parent`` raises the window's ``parent_read_error`` when a test set one (a
            cross-origin parent can refuse the read).
        """
        if name == 'parent':
            error = getattr(self.wrapped, 'parent_read_error', None)
            if error is not None:
                raise error
            return StandInWindowProxy(self.wrapped.parent)
        return getattr(self.wrapped, name)


class StandInWindow:
    """``window``: intervals, listeners and the parent frame.

    ``window.parent`` is the embedding page's window when the page is framed, and the window
    itself when it is the top page (the DOM's contract: ``window.parent === window`` at the top).
    """

    def __init__(self, *, framed: bool = True) -> None:
        """Start with no interval and no listener."""
        self.posted: list[object] = []
        self.postMessage = self.post_message  # the DOM's name
        # Set by a test: reading ``window.parent`` raises it (a cross-origin parent can refuse)
        self.parent_read_error: Exception | None = None
        self.parent: StandInParentWindow | StandInWindow = StandInParentWindow() if framed else self
        self.intervals: dict[int, tuple[Callable[[], None], int]] = {}
        self.cleared_intervals: list[int] = []
        self.animation_frame_callbacks: list[Callable[[float], None]] = []
        self.listeners: list[tuple[str, Callable[[object], None]]] = []
        self._next_interval_id = 1
        # The DOM's names, bound to this window's methods
        self.setInterval = self.set_interval
        self.clearInterval = self.clear_interval
        self.addEventListener = self.add_event_listener
        self.removeEventListener = self.remove_event_listener
        self.requestAnimationFrame = self.request_animation_frame

    def request_animation_frame(self, callback: Callable[[float], None]) -> int:
        """Ask for ``callback`` at the next display frame (once).

        Returns:
            A request id.
        """
        self.animation_frame_callbacks.append(callback)
        return len(self.animation_frame_callbacks)

    def run_animation_frame(self, *, timestamp_milliseconds: float) -> None:
        """One display frame arrives: each pending callback runs once, with its timestamp."""
        pending, self.animation_frame_callbacks = self.animation_frame_callbacks, []
        for callback in pending:
            callback(timestamp_milliseconds)

    def post_message(self, message: object, target_origin: str) -> None:
        """Keep the message (a top page posting to itself)."""
        del target_origin
        self.posted.append(message)

    def set_interval(self, callback: Callable[[], None], milliseconds: int) -> int:
        """Start an interval.

        Returns:
            Its id (a positive integer, as the page's).
        """
        interval_id = self._next_interval_id
        self._next_interval_id += 1
        self.intervals[interval_id] = (callback, milliseconds)
        return interval_id

    def clear_interval(self, interval_id: int) -> None:
        """Stop an interval (an unknown id is ignored, as on the page)."""
        self.intervals.pop(interval_id, None)
        self.cleared_intervals.append(interval_id)

    def add_event_listener(self, event_type: str, listener: Callable[[object], None]) -> None:
        """Keep the listener."""
        self.listeners.append((event_type, listener))

    def remove_event_listener(self, event_type: str, listener: Callable[[object], None]) -> None:
        """Drop the listener (an unknown one is ignored, as on the page)."""
        if (event_type, listener) in self.listeners:
            self.listeners.remove((event_type, listener))

    def dispatch(self, *, event_type: str, event: object) -> None:
        """Call each listener for ``event_type`` once, with ``event``."""
        for listened_type, listener in list(self.listeners):
            if listened_type == event_type:
                listener(event)

    def run_interval_callbacks(self) -> None:
        """Call each live interval's callback once: one period passes."""
        for callback, _milliseconds in list(self.intervals.values()):
            callback()


class StandInDate:
    """``Date``: ``Date.now()`` in milliseconds, set by the test."""

    def __init__(self) -> None:
        """Start at a fixed time."""
        self.milliseconds = 1_000_000.0

    def now(self) -> float:
        """The current time.

        Returns:
            Milliseconds.
        """
        return self.milliseconds


class StandInJsError(Exception):
    """``pyodide.ffi.JsException``: a JavaScript error seen from Python."""


class StandInArray:
    """JavaScript's ``Array``: ``Array.new()`` makes an empty one, ``push`` appends."""

    def __init__(self) -> None:
        """Start empty."""
        self.items: list[object] = []

    @classmethod
    def new(cls) -> StandInArray:
        """Make an empty array (Pyodide's ``js.Array.new()``).

        Returns:
            The array.
        """
        return cls()

    def push(self, item: object) -> None:
        """Append an item."""
        self.items.append(item)


class StandInUint8Array:
    """JavaScript's ``Uint8Array``: ``new(length)`` then ``assign(bytes)``."""

    def __init__(self, length: int) -> None:
        """Make a zeroed array of ``length`` bytes."""
        self.data = bytes(length)

    @classmethod
    def new(cls, length: int) -> StandInUint8Array:
        """Make an array (Pyodide's ``js.Uint8Array.new(length)``).

        Returns:
            The array.
        """
        return cls(length)

    def assign(self, data: bytes) -> None:
        """Copy bytes in."""
        self.data = bytes(data)


class StandInPasteEvent:
    """A paste event: ``clipboardData.getData('text/plain')`` is the text, '' when there is none."""

    def __init__(self, *, text: str) -> None:
        """Carry ``text``."""
        self.clipboardData = types.SimpleNamespace(getData=lambda _format: text)  # the DOM's names


class StandInRejectablePromise:
    """A Promise from ``writeText``: ``.catch(handler)`` runs the handler if it is rejected."""

    def __init__(self) -> None:
        """Start with no handler and no rejection."""
        self.handlers: list[Callable[[object], None]] = []
        # ``catch`` is the DOM's name (a keyword-like word in Python, still a valid attribute)
        self.catch = self.add_catch_handler

    def add_catch_handler(self, handler: Callable[[object], None]) -> StandInRejectablePromise:
        """Keep the handler.

        Returns:
            This promise (``catch`` returns a new promise on the page; nothing here reads it).
        """
        self.handlers.append(handler)
        return self

    def reject(self, *, error: object) -> None:
        """Reject the promise: each handler gets the error."""
        for handler in self.handlers:
            handler(error)


class StandInSystemClipboard:
    """``navigator.clipboard``: ``writeText`` keeps the text and returns a Promise."""

    def __init__(self) -> None:
        """Start with nothing written."""
        self.written: list[str] = []
        self.promises: list[StandInRejectablePromise] = []
        self.writeText = self.write_text  # the DOM's name

    def write_text(self, text: str) -> StandInRejectablePromise:
        """Write to the system clipboard.

        Returns:
            The write's Promise.
        """
        self.written.append(text)
        promise = StandInRejectablePromise()
        self.promises.append(promise)
        return promise


class StandInNavigator:
    """``navigator``: ``clipboard`` is there only in a secure context, absent otherwise."""

    def __init__(self, *, clipboard: StandInSystemClipboard | None) -> None:
        """Hold the clipboard, or have none (reading it then raises AttributeError)."""
        if clipboard is not None:
            self.clipboard = clipboard

    def __getattr__(self, name: str) -> Any:
        """Reading a property the page lacks fails, as a JsProxy's does.

        Raises:
            AttributeError: Always (only called for names this object does not have).
        """
        message = f"'navigator' object has no attribute '{name}'"
        raise AttributeError(message)


class StandInBlob:
    """A ``Blob``: the parts it was made from and its options."""

    def __init__(self, parts: list[StandInUint8Array], options: object) -> None:
        """Keep the parts and the options a plain object gives (a ``Map`` gives none)."""
        self.parts = parts
        self.options: dict[str, str] = options if isinstance(options, dict) else {}

    @classmethod
    def new(cls, parts: list[StandInUint8Array], options: object) -> StandInBlob:
        """Make a blob (Pyodide's ``js.Blob.new(parts, options)``).

        Returns:
            The blob.
        """
        return cls(parts, options)

    @property
    def contents(self) -> bytes:
        """The blob's bytes: its parts joined.

        Returns:
            The bytes.
        """
        return b''.join(part.data for part in self.parts)


class StandInUrl:
    """``URL``: object URLs that work until revoked."""

    def __init__(self) -> None:
        """Start with no live URL."""
        self.live: dict[str, StandInBlob] = {}
        self.revoked: list[str] = []
        self._next_number = 1
        self.createObjectURL = self.create_object_url  # the DOM's names
        self.revokeObjectURL = self.revoke_object_url

    def create_object_url(self, blob: StandInBlob) -> str:
        """Make a URL for the blob.

        Returns:
            The URL (``blob:`` and a unique tail).
        """
        url = f'blob:https://stand-in.example/{self._next_number}'
        self._next_number += 1
        self.live[url] = blob
        return url

    def revoke_object_url(self, url: str) -> None:
        """Release the URL (an unknown one is ignored, as on the page)."""
        self.live.pop(url, None)
        self.revoked.append(url)


class StandInDownload:
    """One download the page started: the file name and what the URL held when it was clicked."""

    def __init__(self, *, name: str, contents: bytes | None) -> None:
        """Record it (``contents`` None: the URL was no longer live, so nothing downloaded)."""
        self.name = name
        self.contents = contents


class StandInPage:
    """One page: its ``js`` module, ``pyodide.ffi`` and the objects behind them."""

    def __init__(
        self,
        *,
        element_ids: tuple[str, ...] = (),
        framed: bool = True,
        secure_context: bool = True,
    ) -> None:
        """Make a page holding elements with these ids (none: an empty page).

        ``framed`` is whether another page embeds this one (``window.parent !== window``);
        ``secure_context`` False is a page served over plain HTTP, which has no
        ``navigator.clipboard``.
        """
        self.jsnull = StandInJsNull()
        self.document = StandInDocument(
            jsnull=self.jsnull,
            elements=[
                StandInElement(tag='div', element_id=element_id) for element_id in element_ids
            ],
        )
        self.window = StandInWindow(framed=framed)
        self.date = StandInDate()
        self.proxies: list[StandInProxy] = []
        self.system_clipboard = StandInSystemClipboard()
        self.navigator = StandInNavigator(
            clipboard=self.system_clipboard if secure_context else None
        )
        self.url = StandInUrl()
        self.downloads: list[StandInDownload] = []
        self.timeouts: list[tuple[Callable[[], None], int]] = []
        self.document.on_anchor_click = self.start_download
        self.js = stand_in_module(
            'js',
            # Each read of js.window is a new proxy, so it is not an attribute (one object)
            __getattr__=self.read_window,
            document=self.document,
            Date=self.date,
            Array=StandInArray,
            Uint8Array=StandInUint8Array,
            navigator=self.navigator,
            Blob=StandInBlob,
            URL=self.url,
            setTimeout=self.set_timeout,
            Object=types.SimpleNamespace(new=types.SimpleNamespace, fromEntries=dict),
        )
        self.pyodide_ffi = stand_in_module(
            'pyodide.ffi',
            jsnull=self.jsnull,
            create_proxy=self.create_proxy,
            create_once_callable=self.create_once_callable,
            JsException=StandInJsError,
            to_js=stand_in_to_js,
        )
        self.pyodide = stand_in_module('pyodide', ffi=self.pyodide_ffi)

    def read_window(self, name: str) -> StandInWindowProxy:
        """Module ``__getattr__`` of ``js``: ``js.window``, a fresh proxy per read.

        Returns:
            The proxy.

        Raises:
            AttributeError: For any other missing name.
        """
        if name == 'window':
            return StandInWindowProxy(self.window)
        message = f"module 'js' has no attribute '{name}'"
        raise AttributeError(message)

    def start_download(self, anchor: StandInElement) -> None:
        """Click on an anchor: a download starts when it has a ``download`` name."""
        if not anchor.download:
            return
        blob = self.url.live.get(anchor.href)
        self.downloads.append(
            StandInDownload(name=anchor.download, contents=None if blob is None else blob.contents)
        )

    def set_timeout(self, callback: Callable[[], None], milliseconds: int) -> int:
        """``setTimeout``: keeps the callback until ``run_timeouts``.

        Returns:
            A timer id.
        """
        self.timeouts.append((callback, milliseconds))
        return len(self.timeouts)

    def run_timeouts(self) -> None:
        """Run each pending timeout once: their time has passed."""
        pending, self.timeouts = self.timeouts, []
        for callback, _milliseconds in pending:
            callback()

    def create_once_callable(self, function: Callable[..., Any]) -> StandInProxy:
        """``create_once_callable``: a proxy that destroys itself after one call.

        Returns:
            The proxy.
        """
        proxy = StandInOnceProxy(function)
        self.proxies.append(proxy)
        return proxy

    def create_proxy(self, function: Callable[..., Any]) -> StandInProxy:
        """``create_proxy``: a proxy the page keeps until destroyed.

        Returns:
            The proxy.
        """
        proxy = StandInProxy(function)
        self.proxies.append(proxy)
        return proxy


class StandInMap:
    """JavaScript's ``Map``: what ``to_js(dict)`` makes without a ``dict_converter``."""

    def __init__(self, entries: dict[object, object]) -> None:
        """Hold the entries."""
        self.entries = dict(entries)


def stand_in_to_js(value: object, *, dict_converter: Callable[..., Any] | None = None) -> object:
    """``pyodide.ffi.to_js``: a dict becomes a ``Map``, or what ``dict_converter`` makes of it.

    Pyodide's documented behavior: without ``dict_converter`` a dict converts to a JavaScript
    ``Map``, which is not a plain object (an API reading options from one sees none). With
    ``js.Object.fromEntries`` as the converter the dict becomes a plain object (a dict here). A
    list becomes an Array (a list here).

    Returns:
        The converted value.
    """
    if isinstance(value, dict):
        if dict_converter is None:
            return StandInMap(value)
        return dict_converter(list(value.items()))
    return value


def stand_in_module(name: str, **attributes: object) -> types.ModuleType:
    """Make a module holding the given attributes.

    Returns:
        The module.
    """
    module = types.ModuleType(name)
    module.__spec__ = importlib.machinery.ModuleSpec(name, loader=None)
    for attribute, value in attributes.items():
        setattr(module, attribute, value)
    return module


def load_browser_module(
    *,
    mocker: MockerFixture,
    page: StandInPage,
    module_name: str,
    other_modules: dict[str, types.ModuleType] | None = None,
) -> types.ModuleType:
    """Load browser/<module_name>.py on ``page``, with the shared modules loaded beside it.

    The bundle ships every browser/ module at the page's top level, imported by its own name, so
    the shared ones (browser_page.py, browser_tasks.py) are put in ``sys.modules`` first (for the
    module's ``import browser_page``).

    Args:
        mocker: The test's mocker (``sys.modules`` is restored after the test).
        page: The page the module talks to.
        module_name: The module's file name without ``.py``.
        other_modules: More modules the page has (stand-ins for the module's other imports).

    Returns:
        The module.
    """
    modules: dict[str, types.ModuleType] = {
        'js': page.js,
        'pyodide': page.pyodide,
        'pyodide.ffi': page.pyodide_ffi,
        **(other_modules or {}),
    }
    mocker.patch.dict('sys.modules', modules)
    loaded: dict[str, types.ModuleType] = {}
    # Each once, the shared ones first (the asked-for module may be one of them)
    for name in dict.fromkeys(('browser_page', 'browser_tasks', module_name)):
        specification = importlib.util.spec_from_file_location(
            name, BROWSER_DIRECTORY / f'{name}.py'
        )
        assert specification is not None
        assert specification.loader is not None
        loaded[name] = importlib.util.module_from_spec(specification)
        mocker.patch.dict('sys.modules', {name: loaded[name]})
        specification.loader.exec_module(loaded[name])
    return loaded[module_name]


def page_log_records(*, caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, str]]:
    """Return what was logged on ``game.browser`` and asyncio's logger, as (name, level, text).

    asyncio's logger is where a task's unobserved exception goes ("Task exception was never
    retrieved"), so a test that expects nothing there sees it if one is lost.

    Returns:
        One tuple per record, in order.
    """
    return [
        (record.name, record.levelno, record.getMessage())
        for record in caplog.records
        if record.name in {'game.browser', 'asyncio'}
    ]
