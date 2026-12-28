# --record-trace and sound-render --sound-output Replace a File Already There

- **Description**: `<game> --record-trace PATH` (and `glitchygames record-trace GAME PATH`) and
  `glitchygames sound-render SOURCE --sound-output PATH` silently replaced a file already at PATH.
  `--record-trace` truncated it the moment the recorder opened it.
- **Status**: Fixed 2026-12-27
- **Priority**: Medium. A recording or a rendered WAV is lost with no warning.
- **Root Cause**: both asked `output_refusal` (glitchygames/output_files.py) whether the path could be
  written. It opens for append, so it accepts an existing file; `TraceWriter.__init__` then opened
  `PATH` with `'wb'` (truncating), and `render_to_file` published with `write_aside_then_replace`
  (replacing). Found in the sweep of bugs/2026-12-17-sound-migrate-replaces-a-file-already-there.md.
- **Fix**: `output_refusal(path=..., replace_existing=...)` takes a required `replace_existing`.
  False refuses a name already taken (a dangling link too) with
  `<path>: already exists; not replacing it` (`already_exists_message`) before anything is opened;
  the exit code is `CANNOT_WRITE_OUTPUT` (73). Callers:

  | Caller | Output | `replace_existing` |
  | --- | --- | --- |
  | `GameEngine._refuse_unwritable_outputs`, `--record-trace` | the recording | `False`, unless the engine's `replaces_an_existing_recording` is set (below) |
  | same, `--rebaseline` | `NEW.partial` (a scratch file moved over NEW) | `True` |
  | same, `--replay-digest` | the digest file | `True` |
  | `sound_render` | `--sound-output` | `False` |
  | `sound_migrate` | the migrated file | `False` (its own copy of the check is gone; same message) |

  `GoldenTraceEngine(replaces_an_existing_recording=True)` keeps the golden harness and
  `record-session` (which record through the engine with `--record-trace`) replacing as before.
  Help text, docs/architecture/gameplay_replay.md and sound.md say so.
- **Tests**: `test_a_recording_over_a_file_already_there_is_refused_and_leaves_it_as_it_was` (tests/world/test_gameplay_recording.py),
  `test_sound_render_refuses_to_replace_a_file_that_is_already_there` (tests/replay/tools/test_sound_tools.py)
  and the `replace_existing=False` cases in tests/test_output_files.py; the first two failed before the fix.
- **Test gap**: tests covered an output that is a directory and one that is new, never an existing file.
- **Window between check and write** (review finding): the pre-run check alone left a window: a file
  that appeared after it was truncated by `TraceWriter` (`'wb'`) or replaced by `render_to_file`, and a
  dangling symbolic link was followed. Every output now goes through ONE publish step,
  `output_files.publish_aside` (`write_aside_then_replace` is that step after writing a side file):
  `replace_existing=True` renames the side file over the destination (atomic), `False` hard-links it, which
  fails on any name taken (`FileExistsError`) and never follows a link. `TraceWriter` streams into
  `<path>.partial` and publishes on close; `render_to_file(replace_existing=False)` (sound-render) publishes
  the same way and `sound_render` turns `FileExistsError` into the one-line refusal and exit 73. A new-file
  recording whose name is taken meanwhile exits 73 and keeps the finished recording as `PATH.partial`.
- **Owner decision, 2026-12-27**: the re-recording tools keep replacing, atomically, with no new option.
  Built: `record-golden-trace` and `scripts/record_golden_traces.py` (`write_trace`), `record-session` and
  `scripts/record_scripted_session.py` (the engine's recording with `replaces_an_existing_recording`), and
  `--replay-digest` (`write_digest_file`) write a side file and swap it in; a failure while writing leaves
  the old file's bytes and no side file (a re-recording that failed discards its partial file). Tests:
  `TestATraceIsWrittenAsideAndMovedIntoPlace` (tests/test_tracing.py), the `..._whole` and
  `..._replaces_the_file_there_whole` tests in tests/replay/tools/test_golden_trace_harness.py and
  test_scripted_sessions.py, and the digest pair in tests/world/test_gameplay_replay.py.
  `--rebaseline` was atomic by its own move; it now streams into `NEW.partial` through the same shared
  publish (a first version streamed into `NEW.partial.partial`, found in review). A rebaseline that ends
  early or whose final move fails leaves the old NEW and no partial file; NEW is refused up front only when
  it is a directory (a read-only NEW in a writable folder can be replaced, and the check never opens or
  creates NEW). Tests: `TestARebaselinesPartialFile` (tests/world/test_gameplay_replay.py).
- **Review round, 2026-12-27**: the hard-link fallback runs only for the errors that mean "no hard links"
  (EPERM, ENOTSUP, EOPNOTSUPP, EXDEV, EMLINK, ENOSYS; on Windows `winerror` 1 and 50, read on a
  `sys.platform == 'win32'` branch); any other link error is raised as itself. A `zlib.error` while writing or
  closing a recording is a failed write like a full disk (`as_an_os_error`), so a rebaseline never prints
  success after it.
- **Owner rulings, 2026-12-27**: (1) a killed `--record-trace` run leaves its frames in `PATH.partial`,
  not at PATH, and that stays: the engine logs the partial file's path when recording starts, `*.partial`
  is in `.gitignore`, and `--replay-trace PATH.partial` replays to the cut-off (exit 65;
  `test_a_partial_file_a_killed_run_left_replays_to_its_cut_off`). (2) Where the file system cannot
  hard-link, `publish_aside` falls back to an exclusive create (`O_CREAT | O_EXCL`: fails on any taken
  name, a dangling link included) and a copy, so the no-replace guarantee holds there too and
  sound-migrate, sound-render and `--record-trace` work on FAT/exFAT and cloud-sync mounts.
  The claimed name is removed by an `except BaseException` around the copy (a full disk or an interrupt
  leaves nothing at the final name); only a kill with no chance to clean up (SIGKILL, power loss) can leave
  a half-written file there, with the finished `.partial` beside it; and a reader may see the name
  partly written while the copy runs, which a link does not allow. `NoReplaceWriteUnsupportedError` is gone.
- **More tests**: `TestAPlainEngineRecordsOnlyANewFile` (a plain `GameEngine`, which every game builds, refuses
  an existing file; a planted class default of True failed it), `test_a_file_that_appears_during_the_run_is_kept_...`
  and `test_sound_render_refuses_a_file_that_appears_while_it_renders` (file and dangling link).
- **Defect class**: a tool writes a file the user named without asking whether it exists, or truncates the
  file it will replace before the new content is whole (see the sound-migrate record). Sweep: the new-file
  outputs (`--record-trace`, `sound-render`, `sound-migrate`) never replace; the re-recording outputs
  replace atomically; the bookmarked copy and `--rebaseline` already did. Covered. Not swept: other
  writers that truncate in place and are not outputs a command line names (ledger files, caches).
- **Reporter**: the Ledger
- **Date Reported**: 2026-12-17 (owner's to-do); fixed 2026-12-27
