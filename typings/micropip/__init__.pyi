"""The part of Pyodide's ``micropip`` that browser/ uses, for the type checkers.

It exists only in the browser (Pyodide). The signature follows micropip's API reference,
https://micropip.pyodide.org/en/stable/project/api.html, narrowed to what browser/ calls.
"""

async def install(
    requirements: str | list[str], /, *, keep_going: bool = ..., deps: bool = ...
) -> None: ...
