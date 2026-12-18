# Save Replaces a File Without Asking

- **Description**: in Bitmappy, Save under a name a file has already (File > Save, or Save... in the
  quit prompt) replaced that file without a word. A hand-drawn `hero.toml` was lost to a typo or a
  habit, and since a picture opens with no file name, saving it as `hero.toml` beside `hero.png`
  replaced the sprite there, which the picture-conversion fix had just stopped the opening from
  doing (bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md). Main has it too.
- **Status**: Fixed 2026-12-17
- **Priority**: High. One Enter loses a drawing, with no undo outside the editor.
- **Reproduction** (2026-12-17, macOS, dummy drivers, the running editor driven through
  `post_input_event`): with `hero.toml` drawn by hand in the working folder, open `hero.png`,
  click Save in the menu, type `hero.toml`, press Enter: the editor is back at once and
  `hero.toml` holds the picture. `TestSaveAsksBeforeReplacingAFile`, run on the tree before the
  fix: 4 of its 5 tests fail ("No question was asked: BitmapEditorScene is showing"); the fifth,
  a new name saving without a question, passes, as it should.
- **Root Cause**: `SaveDialogScene.on_confirm_event` (`src/glitchygames/ui/dialogs.py`) handed the
  path to `on_save` with no check for a file there; `AnimatedCanvasSprite.on_save_file_event` and
  the engine's save (`AnimatedSprite.save`, `write_text_whole`) replace by contract, keeping the old
  file's comments, so the dialog is the one place that knows a player chose the name.
- **Fix** (the owner, 2026-12-17: ask, with the editor's existing confirmation dialog):
  - `SaveDialogScene` asks before replacing a file (`save_path.is_file()`), with the engine's
    `ConfirmationDialogScene`, the dialog Bitmappy's quit prompt uses: "Replace `<name>`?", "A file
    of that name is there already.", **Replace** and **Cancel**, the focus on Cancel, so an Enter
    pressed by habit keeps the file. Cancel (Esc, controller B) writes nothing and comes back to
    the Save dialog with the name kept; Replace saves as a save that needed no question does
    (written, handed over in a browser, `on_saved`), then goes back to the editor. From the quit
    prompt's Save..., Replace saves, then the run ends.
  - The save itself moved, unchanged, into `SaveDialogScene._save`, shared by both paths.
  - A folder of that name asks nothing: the save fails and says so, as before.
  - In a browser (user files installed) it asks nothing: the file Save writes is the page's own
    copy in Pyodide's in-memory file system, and the player gets a download, which the browser
    names apart from an earlier one, so nothing of the player's is replaced. Asking there was
    spurious for a name saved earlier in the same page (the review's R2-M4, read from
    `browser/browser_user_files.py`: Save writes `~/<name>`, a picked file is copied to
    `~/opened/<name>`).
- **Tests**: `TestSaveDialogAsksBeforeReplacing` in `tests/ui/test_dialogs.py`, the engine's own,
  a stand-in game in the frame harness driven through `post_input_event`: the question names the
  choices with the focus on Cancel and writes nothing while it asks; Cancel writes nothing and
  keeps the name; Replace writes once, runs `on_saved` and goes back to the game; a new name and
  a folder of that name ask nothing; in a browser a name saved before asks nothing (fails with
  the browser check removed). `TestSaveAsksBeforeReplacingAFile` in
  `src/apps/bitmappy/tests/test_bitmappy_file_io.py`,
  the real editor driven through `post_input_event`: Esc on the question leaves the file
  byte-identical, and the Save dialog keeps the name; an Enter at once (the focus on Cancel) keeps
  the file; a click on Replace writes the drawing over it, and the drawing counts as saved; a new
  name saves without a question; the quit prompt's Save... asks too, and Replace saves and ends
  the run.
- **Test gap**: every Save test typed a name nothing had yet (a fresh `tmp_path`), so none had a
  file to lose; the unit tests saved to a stand-in that wrote nothing.
- **Defect class**: a writer that replaces a file the player named without asking. Invariant: a
  player-chosen destination that holds a file is written only after the player says yes. Sweep
  (2026-12-17) of the writers in `src/`:
  - Covered: Bitmappy's Save, from the menu and from the quit prompt (this fix); opening a picture
    writes nothing (in memory since 2026-12-17); a sprite the AI made is saved under a free name,
    never over one (`save_sprite`, numbered by `find_available_path`); the AI's frames go to
    temporary files; a picture dropped on a film strip writes nothing.
  - Not covered, outputs a command line names, replaced without asking (`output_refusal` refuses
    only a folder or an unwritable path): `--record-trace PATH` (`TraceWriter` opens the path to
    write), `sound-migrate`'s `<stem>.v1.toml`, and a replay's saved bookmarks,
    `x.bookmarked.jsonl.gz` beside the recording (by design, rule 16 in `replay/driver.py`).
    Whether a command-line output should refuse an existing file is left to the owner.
  - Not player files: caches, build and art tools' generated outputs, the AI console's own history,
    replay digest files, metrics rows: each rewrites its own file by design.
- **Reporter**: the review of fix/png-conversion-overwrites-a-sprite-file (I1)
- **Date Reported**: 2026-12-17
