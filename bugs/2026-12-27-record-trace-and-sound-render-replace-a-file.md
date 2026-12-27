# --record-trace and sound-render --sound-output Replace a File Already There

- **Description**: `<game> --record-trace PATH` (and `glitchygames record-trace GAME PATH`) and
  `glitchygames sound-render SOURCE --sound-output PATH` silently replaced a file already at PATH.
  `--record-trace` truncated it the moment the recorder opened it.
- **Status**: Fixed 2026-12-27 (golden-tool decision still open, see below)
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
- **Defect class**: a tool writes a file the user named without asking whether it exists (see the sound-migrate
  record). Remaining members, outputs that are replaced on purpose, owner's decision (row in plans/future-work.md):

  | Tool | Writes | Replaces today | Write |
  | --- | --- | --- | --- |
  | `record-golden-trace` | the golden trace (`write_trace`) | yes | truncates in place (`TraceWriter` opens `'wb'`) |
  | `record-session` | the recording, through the engine's `--record-trace` | yes (kept by `replaces_an_existing_recording`) | truncates in place |
  | `--rebaseline NEW` | `NEW.partial`, then `Path.replace` onto NEW | yes | atomic (partial, then move) |
  | `--replay-digest` | the digest file (`write_digest_file`, `Path.write_text`) | yes | truncates in place |
  | `scripts/record_golden_traces.py`, `record_scripted_session.py` | goldens and demos | yes | the first truncates in place (`write_trace`); the second goes through the engine, as `record-session` |
  | bookmarked copy (`write_aside_then_replace`) | a copy of a recording | yes | atomic |
- **Not covered**: `render_to_file` still publishes by replacing, so a file that appears between the check and
  the publish is replaced (sound-migrate's hard-link publish closes that window; not done here).
- **Reporter**: the Ledger
- **Date Reported**: 2026-12-17 (owner's to-do); fixed 2026-12-27
