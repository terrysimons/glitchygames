# Browser Games Loaded Pyodide and Its Packages From Outside Hosts

- **Description**: after PyScript was served from each bundle
  (`2026-12-28-browser-games-loaded-pyscript-from-a-cdn.md`), every game page still loaded
  Pyodide (`pyodide.mjs`, the WebAssembly, the standard library, `pyodide-lock.json`) and its
  packages (numpy, pydantic, pydantic_core, annotated_types, typing_extensions,
  typing_inspection, micropip) from `cdn.jsdelivr.net`, and tomlkit from `pypi.org` and
  `files.pythonhosted.org`: tomlkit is not in Pyodide's lock, so PyScript asked the package
  index. A hiccup at any of them fails the browser load check of a PR that touched nothing in the
  browser (the PyScript CDN did twice that day, PR #436, jobs 9214 and 9217) and a player's page.
- **Status**: Fixed (owner, 2026-12-28: "Bundle Pyodide and its packages next" and "Cache it in
  CircleCI").
- **Root Cause**: the page named no address for Pyodide, so nothing in the repository said where
  its runtime came from: PyScript's default interpreter is a jsdelivr address, and a bare
  package name is looked up in Pyodide's lock, then on PyPI. Confirmed on the base: Chrome's net
  log of a Paddle Slap page showed 12 requests to `cdn.jsdelivr.net/pyodide/v314.0.3/full/`, plus
  `pypi.org/simple/tomlkit/` and `files.pythonhosted.org/.../tomlkit-0.15.3-py3-none-any.whl`.
- **Fix**: the release's offline zip (already fetched for PyScript) holds Pyodide's core, which
  is byte-identical to jsdelivr's for 314.0.3 (checked 2026-12-28); the packages are fetched at
  build time from the same pinned version and kept by SHA-256 (the lock's own), tomlkit comes
  from uv.lock's wheel as the font download client's do. Pyodide's core and packages go into one
  folder every game of a site shares (`<site>/pyodide/`, owner 2026-12-28: "One shared folder"),
  tomlkit's wheel into each bundle's `wheels/`, and each `pyscript.toml` names `interpreter =
  "../pyodide/pyodide.mjs"` and tomlkit as a local wheel. A bundle built alone is written as
  `<output>` with `pyodide/` beside it and served from the parent (`shared_pyodide_directory`:
  one layout, one code path). Measured: shared folder 18 MB; the site 55 MB (a copy per game
  would have been 161 MB); Paddle Slap 5.1 MB, Bitmappy 6.9 MB. One code path for all of it:
  `fetched_pyscript_files` (the zip) and `fetched_pinned_wheels` (hash-checked wheels); the pins
  are in `scripts/browser_runtime_pins.py`. The load check's Chrome cannot reach `pyscript.net`,
  `cdn.jsdelivr.net`, `pypi.org` or `files.pythonhosted.org` (except jsdelivr for a game that
  prompts for a font download, Brave Adventurer's Tiny5, which comes from there on the player's
  Download). CircleCI caches the fetched folders under keys that follow the pins
  (`scripts/browser_runtime_pins.py`, `uv.lock`): before, the 8 MB zip was refetched from GitHub
  on every fresh machine, and the toolchain cache's key never changed with a pin. The 2 GB toolchain cache now holds only the build script's `venv` and `xbuildenv` (key bumped to
  v2, owner 2026-12-28: "Narrow it"), so the fetched files are not stored twice.
- **Licences** (none AGPL; MPL-2.0's own text mentions the GNU licences it is compatible with):
  Pyodide and micropip MPL-2.0 (text shipped as `pyodide/LICENSE`, unmodified files),
  numpy BSD-3-Clause (and the permissive licences its wheel lists), pydantic, pydantic_core,
  annotated_types, typing_inspection and tomlkit MIT, typing_extensions PSF-2.0; each wheel
  carries its own licence files.
- **Test gap**: nothing bounded which hosts a page may reach: the PyScript guard named only
  `pyscript.net`, and the load check blocked only it. The tests that failed first: no built page
  or file names `pyscript.net`, `cdn.jsdelivr.net`, `pypi.org` or `files.pythonhosted.org`;
  `pyscript.toml` names the bundle's own interpreter and only files the bundle holds; a package
  whose bytes are not the pinned ones is refused and not kept; the load check blocks every one
  of those hosts; the CircleCI cache key is the checksum of the pins file and its save and
  restore agree.
- **Defect class**: a page (or a check of it) whose load depends on a host the project does not
  run, for a file it could ship. Invariants: `TestNoPageLoadsFromAnOutsideHost` (every game, every
  file the builder writes outside the runtime folder), the load check's `BLOCKED_HOSTS` (the
  real browser, all seven games), and `test_the_browser_runtime_cache_key_follows_the_pins`.
  Sweep: the font download still reads `cdn.jsdelivr.net` (and `raw.githubusercontent.com` for a
  GitHub source) after the player presses Download: uncovered, an owner decision (a strict
  Content-Security-Policy must allow them until those fonts ship in the bundle).
  MicroPython's `micropython.mjs` and `packages.pyscript.net` are named inside PyScript's core
  but no page uses them: the blocked hosts would fail the check on a use.
