"""The parts of Pyodide's ``pyodide.ffi`` that browser/ uses, for the type checkers.

It exists only in the browser (Pyodide). Signatures follow Pyodide's API reference,
https://pyodide.org/en/stable/usage/api/python-api/ffi.html, narrowed to what browser/ calls;
the JavaScript objects they return are ``Any``.
"""

from collections.abc import Callable
from typing import Any

class JsProxy:
    """A JavaScript object seen from Python: its attributes are JavaScript values."""

    def __getattr__(self, name: str) -> Any: ...
    def __setattr__(self, name: str, value: object) -> None: ...

class JsException(JsProxy, Exception):
    """A JavaScript error raised into Python."""

jsnull: Any

def create_proxy(obj: object, /, *, capture_this: bool = ..., roundtrip: bool = ...) -> Any: ...
def create_once_callable(obj: Callable[..., object], /, *, _may_syncify: bool = ...) -> Any: ...
def to_js(obj: object, /, **options: object) -> Any: ...
