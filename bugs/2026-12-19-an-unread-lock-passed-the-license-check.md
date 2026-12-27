# A Lock syft Could Not Read Passed the License Check as "0 libraries"

- **Description**: for a lock file other than the root uv.lock, `nox -s security-scan` writes an
  SBOM with syft and checks its licenses. Nothing compared that SBOM with the lock, so a lock syft
  read as empty passed: "Wrote ...: 0 components", then "License policy OK: ..., 0 libraries",
  exit 0. The root lock was covered only by its drift check against the committed SBOM.
- **What was seen**: the independent review of the every-lock license check (2026-12-19) planted
  two locks in a scratch folder: a Package.resolved with `"pins": "broken"`, and a uv.lock with
  `[[packages]]` tables. Each passed. Reproduced here with syft 1.57.1. Those two plus a uv.lock
  with `version = 99` all gave 0 library components.
- **Status**: Fixed (branch fix/license-check-every-lock).
- **Fix**: `scripts/check_licenses.py --lock` now requires the SBOM to hold exactly the packages
  the lock pins, apart from the lock's own projects. The lock's packages come from
  `scripts/lock_files.locked_packages`: `[[package]]` names for uv, `pins[].identity` for
  Package.resolved. The check fails when:
  - a package is missing from the SBOM or extra in it, naming each;
  - the lock is not in its kind's format.

  The scan passes `--lock` for every lock, the root one included.
- **Root Cause**: the scan trusted syft's output to be complete. A lock format syft does not know
  (a future Package.resolved, a uv.lock revision, a dropped cataloger) gives an empty SBOM, not
  an error.
- **Test gap**: the tests drove generate_sbom with stand-in syft documents that always held the
  lock's packages. No test fed the license check an SBOM that lacked packages its lock pins.
- **Class**: a check that passes on an empty input it was handed, where emptiness means the
  producer failed. The conservation invariant: every package the lock pins is license-checked
  (`test_every_package_a_lock_pins_must_be_in_its_sbom`, and the planted-lock regression tests in
  tests/test_check_licenses.py). Swept in the security scan's other stages:
  - The root SBOM: covered, by its drift check, and now by `--lock uv.lock`.
  - grype: it scans the root SBOM only, whose completeness is now checked.
  - bandit: it scans named source folders. Whether it fails on an empty one was not checked:
    outside this item's scope, and noted in the report.
