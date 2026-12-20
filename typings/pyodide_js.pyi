# Pyodide's ``pyodide_js`` module, for the type checkers: the JavaScript ``pyodide`` object.
#
# It exists only in the browser (Pyodide); browser/ reads its ``FS`` (Emscripten's file system).
# Each name is a JavaScript object, so ``Any``. Pyodide documents it at
# https://pyodide.org/en/stable/usage/api/python-api.html.

from typing import Any

def __getattr__(name: str) -> Any: ...  # ruff: ignore[any-type] - a JavaScript value: Pyodide converts it on the way in, so Any is the accurate type
