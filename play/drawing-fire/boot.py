"""Start a GlitchyGames game in the browser (PyScript `<script type="py">`, main thread).

The page (browser/index.html) runs this file; everything it does is browser_boot.py's ``main``
(its docstring says what). PyScript runs the file in its event loop, so its top level may await.
This file is outside both type checkers (pyrightconfig.json, pyproject.toml's [tool.ty.src]):
a top-level ``await`` is invalid syntax to them, and nothing else is here.
"""

import browser_boot

await browser_boot.main()  # ruff: ignore[yield-outside-function, await-outside-async] - PyScript runs this file in its event loop
