# Pyodide's ``js`` module, for the type checkers: the page's JavaScript global scope.
#
# It exists only in the browser (Pyodide); browser/ imports it. Every name is a JavaScript object
# whose shape the type checkers cannot know, so each is ``Any``. Pyodide documents the module at
# https://pyodide.org/en/stable/usage/api/python-api.html (``js``).

from typing import Any

def __getattr__(name: str) -> Any: ...  # ruff: ignore[any-type] - a JavaScript value: Pyodide converts it on the way in, so Any is the accurate type
