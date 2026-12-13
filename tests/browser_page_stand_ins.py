"""Stand-ins for the browser page that browser/*.py modules talk to, for desktop tests.

Built from the page's and Pyodide's contracts, not from what the modules expect:

- ``document.getElementById`` returns the element, or JavaScript's null when the page has none.
  Pyodide (314) hands that null to Python as ``pyodide.ffi.jsnull``: a distinct object that is
  falsy and is not None, and reading an attribute of it raises ``AttributeError: 'JsNull' object
  has no attribute ...`` (measured in Chrome:
  bugs/2026-12-13-browser-page-lookup-misses-js-null.md).
- ``createElement`` makes a detached element; ``getElementById`` finds it only once it is
  appended to the document.
- ``window.setInterval(callback, milliseconds)`` returns an id; ``clearInterval(id)`` stops it.
  The stand-in runs nothing on its own: ``run_interval_callbacks`` calls each live one once, as
  one period passing does, so no wall-clock time decides an outcome.
- ``Date.now()`` is milliseconds; the stand-in's is set by the test (``StandInDate.milliseconds``).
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

    def __init__(self, *, tag: str, element_id: str = '') -> None:
        """Make a detached element."""
        self.tag = tag
        self.id = element_id
        self.textContent = ''
        self.style = StandInStyle()
        self.attributes: dict[str, str] = {}
        self.listeners: list[tuple[str, Callable[[object], None], object]] = []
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

    def dispatch(self, *, event_type: str) -> None:
        """Call each listener for ``event_type`` once, as the page does for one event."""
        for listened_type, listener, _options in list(self.listeners):
            if listened_type == event_type:
                listener(types.SimpleNamespace(type=event_type))


class StandInBody:
    """``document.body``: the elements appended to the page."""

    def __init__(self) -> None:
        """Start empty."""
        self.children: list[StandInElement] = []
        self.appendChild = self.append_child  # the DOM's name

    def append_child(self, element: StandInElement) -> StandInElement:
        """Append an element to the page.

        Returns:
            The element, as the DOM does.
        """
        self.children.append(element)
        return element


class StandInDocument:
    """``document``: elements found by id once they are in the page."""

    def __init__(self, *, jsnull: StandInJsNull, elements: list[StandInElement]) -> None:
        """Hold the page's elements (what index.html has)."""
        self._jsnull = jsnull
        self.body = StandInBody()
        # The DOM's names, bound to this document's methods
        # Replaceable: an older Pyodide answered None for null (tests/test_browser_page.py)
        self.getElementById: Callable[[str], StandInElement | StandInJsNull | None] = (
            self.get_element_by_id
        )
        self.createElement = self.create_element
        for element in elements:
            self.body.appendChild(element)
        self.lookups: list[str] = []

    def get_element_by_id(self, element_id: str) -> StandInElement | StandInJsNull:
        """Return the page's element with this id, or JavaScript's null.

        Returns:
            The element, or ``jsnull`` (never None: Pyodide's conversion of null).
        """
        self.lookups.append(element_id)
        for element in self.body.children:
            if element.id == element_id:
                return element
        return self._jsnull

    def create_element(self, tag: str) -> StandInElement:
        """Make a detached element.

        Returns:
            The element, not yet in the page.
        """
        return StandInElement(tag=tag)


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
        self.listeners: list[tuple[str, Callable[[object], None]]] = []
        self._next_interval_id = 1
        # The DOM's names, bound to this window's methods
        self.setInterval = self.set_interval
        self.clearInterval = self.clear_interval
        self.addEventListener = self.add_event_listener
        self.removeEventListener = self.remove_event_listener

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


class StandInPage:
    """One page: its ``js`` module, ``pyodide.ffi`` and the objects behind them."""

    def __init__(self, *, element_ids: tuple[str, ...] = (), framed: bool = True) -> None:
        """Make a page holding elements with these ids (none: an empty page).

        ``framed`` is whether another page embeds this one (``window.parent !== window``).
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
        self.js = stand_in_module(
            'js',
            # Each read of js.window is a new proxy, so it is not an attribute (one object)
            __getattr__=self.read_window,
            document=self.document,
            Date=self.date,
            Array=StandInArray,
            Uint8Array=StandInUint8Array,
            Object=types.SimpleNamespace(new=types.SimpleNamespace, fromEntries=dict),
        )
        self.pyodide_ffi = stand_in_module(
            'pyodide.ffi',
            jsnull=self.jsnull,
            create_proxy=self.create_proxy,
            create_once_callable=self.create_proxy,
            JsException=StandInJsError,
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

    def create_proxy(self, function: Callable[..., Any]) -> StandInProxy:
        """``create_proxy``: a proxy the page keeps until destroyed.

        Returns:
            The proxy.
        """
        proxy = StandInProxy(function)
        self.proxies.append(proxy)
        return proxy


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
    """Load browser/<module_name>.py on ``page``, with browser_page.py loaded beside it.

    The bundle ships every browser/ module at the page's top level, imported by its own name, so
    browser_page is put in ``sys.modules`` first (for the module's ``import browser_page``).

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
    loaded = types.ModuleType(module_name)
    for name in ('browser_page', module_name):
        specification = importlib.util.spec_from_file_location(
            name, BROWSER_DIRECTORY / f'{name}.py'
        )
        assert specification is not None
        assert specification.loader is not None
        loaded = importlib.util.module_from_spec(specification)
        mocker.patch.dict('sys.modules', {name: loaded})
        specification.loader.exec_module(loaded)
    return loaded
