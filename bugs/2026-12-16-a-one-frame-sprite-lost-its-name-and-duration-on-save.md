# A One-Frame Sprite Lost Its Animation's Name and Duration on Save

- **Description**: A sprite of one animation with one frame was always saved as a still picture
  (`pixels` in `[sprite]`, no `[[animation]]`). Rename the only animation to `idle`, give its frame
  3.0 s, save and load: it was `animated_sprite` with 0.5 s. A game that plays `idle` did not find
  it.
- **Status**: Fixed (2026-12-16, `fix/one-frame-sprite-loses-its-name-on-save`).
- **Priority**: Medium. Work was lost silently, but only for sprites of one frame.
- **Found by**: `TestSeededRandomWalks`, whose model first expected the still form there.
- **Root Cause**: The writer chose the form by counting frames, not by what the sprite holds, and
  Bitmappy had a second copy of the choice (`_save_to_file`). Measured by writing a one-frame sprite
  in each form and loading it, the still form loses: the animation's name, a duration other than
  0.5 s, a loop flag (true as well: the load sets none, so the sprite plays once), the animation's
  own `frame_interval`, and the frame's hitbox when the sprite has a different one. It keeps the
  pixels, size, sprite name, description, tags, anchor, colors, transitions, a game's own tables,
  and one hitbox. The `[[animation]]` form had a loss of its own: a blank sprite name was written
  as `animated_sprite` (a fallback as old as the writer, though the name has always had that
  default, so it only ever replaced a name set to blank).
- **Test gap**: Every test of a one-frame save read the pixels back, and those that looked the
  animation up expected the sprite's name.
- **Fix**: One predicate, `AnimatedSprite._still_form_gives_this_sprite_back`, read by `to_text`,
  which every save goes through; Bitmappy's copy of the choice is gone. A name nobody chose is not a
  loss: `unchosen_animation_name` holds the one the still form's load, or a blank canvas
  (`strip_1`, `default`), gave. No format change: every reader already loads one-frame
  `[[animation]]` files. A blank sprite name is written as it is. With no loop flag, a one-frame
  animation is written as the sprite loops now (`_animation_loop_for_save`), so a renamed still
  loads as not looping, as before the rename; Bitmappy loops what it previews, so it notes what
  the opened sprite did (`looping_to_save`). Once a sprite that had one frame when Bitmappy opened it
  has more, it is saved as looping (`was_one_frame`): before, a renamed still was saved as a still, so
  frames added to it later looped, and a `loop = false` kept from the still would play them once.
- **Tests**: `TestStillPictureForm` (`tests/sprites/test_animated_sprite.py`; its mixes of name,
  duration, looping, hitboxes and frame counts are the invariant "save then load gives the sprite
  back") and `TestSavingOneFrameInTheRunningEditor` (`test_bitmappy_animated_canvas_sprite.py`).
- **Defect class**: a save that picks a smaller form without asking whether it holds everything.
  Swept: the other writers (`BitmappySprite`, `sprite_text_from_frames`, the AI's strip) go through
  `to_text`. `sprite_text_from_frames` still writes one picture as a still and does not use its
  interval, as its docstring says.
- **An AI answer the canvas refuses** (one with no pixels, say) changed the sprite that was open,
  whatever sprite that was, found in review of this fix. `on_load_file_event` catches its own errors
  and keeps its sprite, and `AIManager._load_ai_sprite` went on as if the answer had loaded:
  - already before this fix, the open sprite's description became the AI prompt, and the next save
    wrote it; the error in the text box was replaced by the prompt, so the user was not told; the
    answer joined the conversation sent with the next request; its temp file was deleted, though a
    refused answer's is kept for inspection;
  - with this fix, the open sprite was also marked `was_one_frame`, so a `loop = false` file could be
    saved as looping.

  Now one check follows the load: when the canvas still holds the sprite it held before, the error,
  the prompt and the answer are shown, and nothing else happens. `TestAnAnswerTheCanvasRefuses`
  (`test_bitmappy_ai_manager.py`) holds the invariant: the open sprite saves byte for byte as
  before. A refused dropped file went on the same way (`file_io.py`, `_load_toml_into_canvas`) and
  copied the first frame into the canvas's own pixel list, also when another frame was shown:
  fixed with bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md, where the check that
  follows the load became the canvas's own answer, so a load that fails late counts as refused too.
- **Known limits**:
  - The start canvas and a New canvas differ: with its one animation renamed, the start canvas saves
    `loop = true` (the editor loops it from the start) and a New canvas `loop = false`. With more
    frames, both loop.
  - On the start canvas, an animation renamed and then given the canvas's own name again by typing
    it (`strip_1`; `default` on a New canvas) is saved as a still picture, and loads named after
    the sprite. The save takes the name for the one nobody chose, as after an undo.
  - A one-frame file that says `loop = false` on purpose loops once Bitmappy saves it with more
    frames, and Bitmappy has no control for looping. Files of several frames keep what they say.
  - Sent a one-frame `loop = false` sprite, the AI can't ask for an animation that plays once: its
    answer is taken to repeat the flag, and loops.
  - A still picture holds no looping: one whose code sets `is_looping` loads as not looping.
  - A still whose sprite is renamed in code loads with its animation named after the new sprite
    name, while its transitions keep the old one. As before this fix; Bitmappy renames no sprite.
