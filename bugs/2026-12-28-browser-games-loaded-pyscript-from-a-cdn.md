# Browser Games Loaded PyScript From a CDN

- **Description**: every browser game page loaded `core.js` and `core.css` from
  `https://pyscript.net/releases/<release>/`, so a failure of that CDN failed the page for
  players and the browser load check for any PR, whatever it changed. PR #436 (Bundle 9, which
  touched nothing in the browser) failed twice in a row on 2026-12-28: job 9214, Drawing Fire,
  `net::ERR_CERT_VERIFIER_CHANGED (https://pyscript.net/releases/2026.7.3/core-7nKZylPm.js)`,
  and job 9217, Brave Adventurer, `net::ERR_CONNECTION_CLOSED
  (https://pyscript.net/releases/2026.7.3/core.css)`. Every other job passed, and the same check
  had passed four times on `bundle/9` that day.
- **Status**: Fixed (owner, 2026-12-28: "Serve PyScript ourselves"). Pyodide and its packages
  still come from `cdn.jsdelivr.net` (listed in `plans/future-work.md`).
- **Root Cause**: `browser/index.html` named the CDN's address, so the page and the check
  depended on a host the repository does not run. Confirmed on the base: the template held two
  `pyscript.net` addresses and the built page named them.
- **Fix**: the build fetches the release's own offline zip once (GitHub's release, kept in
  `~/.cache/glitchygames-pyodide-build/pyscript`), reads each pinned file from it and checks
  its SHA-256 (`PYSCRIPT_FILES`: the 29 script and style files, identical to the ones
  `pyscript.net` serves for 2026.7.3), refuses a file with other bytes, and writes them with the
  release's Apache-2.0 licence into each bundle's `pyscript/`. The page names `pyscript/core.js`.
  The load check starts Chrome with `pyscript.net` and its subdomains unresolvable
  (`--host-resolver-rules`, `BLOCKED_HOSTS`), so a page that asks for anything there fails it.
- **Test gap**: nothing said where a page may load its own runtime from, and the check's network
  dependence was documented, not bounded. The tests that failed first: the page template and
  every game's built bundle name no `pyscript.net` address; a wrong hash, a missing file, a
  failed answer and a non-zip answer are refused; the load check's Chrome blocks the host.
- **Defect class**: a page (or a check of it) whose load depends on a third-party host for a
  file the project could ship. Invariant: `TestNoPageLoadsFromPyScriptDotNet` (every game, every
  file the builder writes outside `pyscript/`) and the load check's blocked hosts. Sweep: Pyodide
  and its packages (cdn.jsdelivr.net), and `packages.pyscript.net` (named inside PyScript's
  core for MicroPython packages, which no page uses; the blocked host would show a use) are the
  remaining outside addresses: uncovered, an owner decision.
