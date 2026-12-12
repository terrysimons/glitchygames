# Bitmappy's Browser Page Imported httpx2 at Load, Through Its AI Worker

- **Description**: Every Bitmappy browser page would have stopped at import:
  `bitmappy/__init__.py` imports `ai_manager`, which imports `ai_worker`, which imported
  `ChatChoice` from `glitchygames.ai.local_service` at load (the controller-layers pull request's
  commit "Bitmappy: read the AI response through ChatResponse and ChatChoice"), and
  `local_service` imports httpx2 at its top. No page holds httpx2 as it loads (a page installs it
  only when the player presses Download for a font). `tests/test_build_browser_bundle.py`'s
  `test_every_browser_game_imports_with_only_the_browser_packages[bitmappy]` and
  `test_every_browser_game_is_found_by_its_command_with_only_the_bundle[bitmappy]` failed with
  "No module named httpx2"
- **Status**: Fixed (2026-12-08, branch `feature/bitmappy-controller-layers`)
- **Priority**: High (the Bitmappy page could not start)
- **Reporter**: Claude, 2026-12-08
- **Date Reported**: 2026-12-08
- **Root Cause**: a data type lived in the module that holds the HTTP client, so naming the
  type imported the client. `local_service`'s docstring says it is imported only when an AI
  request is made; Bitmappy's AI worker, loaded on every Bitmappy page, broke that to read one
  type
- **Solution**: the chat data and the `ChatClient` Protocols moved to
  `src/glitchygames/ai/chat_models.py`, which imports only pydantic and typing; `local_service`,
  `ai_worker`, the sprite generation service and the Bitmappy tests import them from there
- **Test gap**: the browser bundle test that caught it existed, but Bitmappy's targeted member run
  does not include `tests/test_build_browser_bundle.py`, so the commit landed with it failing.
  The guards also covered only each game's first module and the font start path, by importing
  them. Added: `TestBrowserCodePaths` (`tests/test_build_browser_bundle.py`) reads, without
  importing, every module that loads with what a page imports (each game's module, the page
  files' imports, the start path, and each one's parent packages: `tests/ast_scanning.py`
  `import_closure`), and fails on an import of httpx2 or of an engine subpackage the bundle leaves
  out, naming the chain, and on any thread or process start not listed with the gate that keeps
  it off the page (`BROWSER_UNREACHED_STARTS`). It failed on this bug with
  `bitmappy.editor -> bitmappy -> bitmappy.ai_worker -> glitchygames.ai.local_service -> httpx2`
- **Not covered**: imports inside functions are not followed by the static guard; they are listed
  with their gates in `plans/future-work.md` (Code quality, "Browser code paths"). The run-time
  guard (`test_every_browser_game_starts_no_thread_or_process_on_a_page`) runs each game's start
  on the browser's platform (faked before the game's import) with every thread and process start
  the static guard lists made to fail, multiprocessing included, but only the default start with
  no input, on a desktop Python rather than Pyodide (pygame and the standard-library modules the
  probe patches are imported before the platform is faked: pygame's emscripten path needs
  Pyodide's static build, and asyncio, subprocess and multiprocessing would take their POSIX
  branches on Windows), and without boot.py's install steps
  (`observe_disk_save_changes`, `install_clipboard`, `install_user_files`,
  `browser_font_client.install_from_boot_config`, `install_masterhub_bridge`,
  `install_frame_probe`), which need Pyodide's js module
- **Files**: `src/glitchygames/ai/chat_models.py`, `src/glitchygames/ai/local_service.py`,
  `src/apps/bitmappy/src/bitmappy/ai_worker.py`, `tests/ast_scanning.py`,
  `tests/test_build_browser_bundle.py`
