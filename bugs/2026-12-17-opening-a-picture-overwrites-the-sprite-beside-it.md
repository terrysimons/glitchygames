# Opening a Picture Overwrites the Sprite Beside It

- **Description**: in Bitmappy, opening a picture (a PNG dropped on the canvas, named in the Load
  dialog, chosen in the browser's file picker or given with `--file`) wrote its conversion beside it
  as `<name>.toml`. A sprite of that name there, `hero.toml` beside `hero.png`, was replaced without a
  word, and every picture opened left a new file in its folder. A conversion that failed after
  writing (its check refused it) had replaced the sprite all the same.
- **Status**: Fixed 2026-12-17
- **Priority**: High. A hand-drawn sprite is lost by opening a picture of the same name.
- **Reproduction** (2026-12-17, macOS, dummy drivers, the running editor driven through
  `post_input_event`): with `pictures/hero.toml` written by hand beside `pictures/hero.png`, open
  the picture each of the four ways. Afterwards `hero.toml` holds the conversion, not the hand-drawn
  text. The builder of the "PNG overwrite" to-do row reproduced it the same way first.
- **Root Cause**: `FileIOManager._save_and_validate_toml` wrote to
  `Path(file_path).with_suffix('.toml')`, the picture's own folder and name, with no check for a file
  there. The canvas then loaded that file as if the player had opened it.
- **Fix** (the owner, 2026-12-17, option B: convert outside the player's folders; asking before
  overwriting and picking a free name were rejected. Then, on the review's recommendation, the
  owner chose the stricter form: in memory, with no temporary file):
  - `FileIOManager.converted_picture` returns the sprite file's text, converted and checked in
    memory (`convert_png_to_bitmappy` and `_validate_toml_content` work on text). Nothing is
    written anywhere until the player saves. The first version of the fix converted in a folder
    in Python's temporary folder and removed it afterwards.
  - Every way a picture arrives goes through the canvas's load (`_load_sprite_from_file`): a drop on
    the canvas hands the picture to it as Load does, instead of converting on its own first. The
    canvas loads the converted text with `load_text`, named by the picture, so the sprite has no
    `source_path`.
  - The sprite opens with no file name, as after File > New: quitting without a change asks nothing,
    as before, since the picture is still where it was; Save asks for a name, its box empty.
  - A picture dropped on a film strip, on a frame or off the frames (a new frame), was already
    read straight into the sprite; it writes nothing, and tests now say so.
  - The drop's own loader is renamed for what it takes: `_load_dropped_file` and
    `_load_into_canvas` (were `_load_converted_sprite` and `_load_toml_into_canvas`).
- **Tests**: `TestAPictureOpensWithNoFileNameAndWritesNothingBesideIt` in
  `src/apps/bitmappy/tests/test_bitmappy_file_io.py`: for each way in, the sprite beside the picture
  stays byte-identical, nothing new appears in its folder, the canvas shows the picture, and nothing
  is left in the temporary folder, also after a conversion its check refuses and after a `.png`
  that is no picture; from the editor's start to the picture on its canvas no file is opened to
  write and no folder made, in any folder (`test_opening_a_picture_writes_no_file_anywhere`,
  through Python's `open` and `os.mkdir` audit events, which every Python-level open raises,
  the builtin `open` included; a file written and removed again is caught too); the loaded sprite has no `source_path` and is named by the
  picture; the film strip drops, on a frame and off the frames; Save's box after a picture.
- **Test gap**: the conversion tests asserted the beside-the-picture file as the intended result
  (`assert output_path == str(tmp_path / 'two.toml')`), each in an empty folder, so none had a sprite
  of the same name to lose, and none looked at the folder afterwards.
- **Defect class**: a read that writes: opening or importing a file writes a derived file into the
  player's folders. Invariant, per way in: opening a file leaves the folder it came from as it was.
  Sweep (2026-12-17): the AI's answers already go through temporary files. Two writers put a file
  beside their input by a default name, each the asked-for output of a command, not a read:
  `sound-migrate` writes `<stem>.v1.toml` and replaces one already there (`output_refusal` refuses
  only a folder or an unwritable path), and a replay's saved bookmarks write
  `x.bookmarked.jsonl.gz` beside the recording (rule 16 in `replay/driver.py`). Whether those should
  refuse an existing file is left to the owner. Save in Bitmappy replaced a name already taken
  without asking; it asks since 2026-12-17 (bugs/2026-12-17-save-replaces-a-file-without-asking.md).
- **Related**: bugs/2026-11-24-replayed-png-drop-writes-and-reads-real-files.md (open): its write
  beside the PNG in a replay is gone with this fix; its unrecorded read is not.
- **Reporter**: The builder of fix/refused-dropped-sprite-file-carries-on ("PNG overwrite" to-do row)
- **Date Reported**: 2026-12-17
