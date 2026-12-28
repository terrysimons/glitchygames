# Output Files: a Read-Only File, a Directory and a Dangling Link Behaved Differently on Windows

- **Description**: Bundle 8's new output-file rules (bugs/2026-12-27-record-trace-and-sound-render-replace-a-file.md)
  passed on macOS and Linux and failed four tests on CircleCI's Windows job (job 9104).
- **Status**: Fixed 2026-12-28
- **Priority**: Medium. On Windows a rebaseline onto a read-only NEW file exited 73, and the
  no-hard-links fallback could write through a dangling symbolic link.
- **Root Cause**: three real Windows differences in `glitchygames/output_files.py`:
  1. `Path.replace` over a read-only file raises `PermissionError` ([WinError 5]) on Windows;
     POSIX needs only the folder's permission.
  2. `os.open(O_CREAT | O_EXCL)` does not refuse a dangling symbolic link on Windows
     (`_publish_by_exclusive_copy`), so the "never follows a link" claim held only on POSIX.
  3. A directory at the destination gave `IsADirectoryError` ("Is a directory") on POSIX but only
     "Access is denied" on Windows.
- **Test gap**: the tests ran on POSIX only and asserted the platform's own behavior; nothing
  faked the Windows contract, and Windows CI was the first place the code ran.
- **Fix** (the owner's decision: the same behavior on every platform):
  1. `_replace_destination`: when the destination is a read-only regular file (not a link, not a
     directory; its `st_mode` has no `S_IWRITE`) and the rename raises `PermissionError` on
     Windows (`sys.platform == 'win32'`), only its read-only bit is cleared and the rename tried
     once more; if that fails too the bit is put back before the error is raised, so a failed
     publish leaves the destination as it was. A `PermissionError` on a writable file (another
     process holds it) is raised at once with no chmod. Any other failure is raised as itself.
  2. `_publish_by_exclusive_copy` refuses an existing path or link (`os.path.lexists`:
     `FileExistsError`) before the exclusive create, which still guards the race.
  3. `publish_aside` refuses a directory destination, a symbolic link to a directory included
     (Windows cannot replace one: WinError 5; owner 2026-12-28), with `IsADirectoryError` before the
     rename, on every platform. A link to a file is replaced itself and its target kept;
     `write_aside_then_replace` still removes the aside.
- **Defect class**: a rule enforced by a platform's own file-system behavior instead of in code.
  Sweep of the other `os.replace`/`.replace(` and `O_EXCL` users: `grep -rn "O_EXCL\|\.replace(" src`
  found `O_EXCL` only in `output_files.py`; every output goes through `publish_aside`, so
  they are covered by this fix (covered). Writers outside `output_files` that rename files
  themselves were not audited for Windows (uncovered).
- **Tests**: `TestReplacingAReadOnlyFileOnWindows`, `TestADirectoryDestinationIsRefusedTheSameEverywhere`
  and `test_without_hard_links_a_dangling_link_is_refused_even_where_exclusive_create_follows_it`
  (tests/test_output_files.py), faked from the Windows contract; four failed before the fix.
  A locked writable file (no chmod, one attempt) and a read-only locked file (bit restored) are
  tested too.

- **Second Windows run (job 9108)**: one test never pinned `sys.platform` and took the Windows retry
  on real Windows (now pinned to `linux`); a directory link was claimed replaceable on every
  platform (now refused).
