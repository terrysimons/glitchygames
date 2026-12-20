# The parts of Pyodide's ``pyodide.ffi`` that browser/ uses, for the type checkers.
#
# It exists only in the browser (Pyodide). Signatures follow Pyodide's API reference,
# https://pyodide.org/en/stable/usage/api/python-api/ffi.html, narrowed to what browser/ calls;
# the JavaScript objects they return are ``Any``. Pyodide's own typed package (pyodide-py,
# MPL-2.0) is not used instead: its JsProxy has no dynamic attributes, so every browser/ read of
# a JavaScript attribute or number would fail the type checkers (46 errors measured 2026-12-19),
# while Pyodide converts JavaScript numbers, strings and booleans to Python ones on the way in
# and ``Any`` is the accurate type of what is left.

from collections.abc import Callable
from typing import Any

class JsProxy:
    # A JavaScript object seen from Python: its attributes are JavaScript values.

    def __getattr__(self, name: str) -> Any: ...  # ruff: ignore[any-type] - a JavaScript value: Pyodide converts it on the way in, so Any is the accurate type
    def __setattr__(self, name: str, value: object) -> None: ...

class JsException(JsProxy, Exception):  # ruff: ignore[error-suffix-on-exception-name] - Pyodide's own class name  # A JavaScript error raised into Python.
    ...

jsnull: Any

def create_proxy(obj: object, /, *, capture_this: bool = ..., roundtrip: bool = ...) -> Any: ...  # ruff: ignore[any-type] - a JavaScript value: Pyodide converts it on the way in, so Any is the accurate type
def create_once_callable(obj: Callable[..., object], /, *, _may_syncify: bool = ...) -> Any: ...  # ruff: ignore[any-type] - a JavaScript value: Pyodide converts it on the way in, so Any is the accurate type
def to_js(obj: object, /, **options: object) -> Any: ...  # ruff: ignore[any-type] - a JavaScript value: Pyodide converts it on the way in, so Any is the accurate type
