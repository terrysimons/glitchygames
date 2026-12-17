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
  and one hitbox.
- **Test gap**: Every test of a one-frame save read the pixels back, and those that looked the
  animation up expected the sprite's name.
- **Fix**: One predicate, `AnimatedSprite._still_form_gives_this_sprite_back`, read by `to_text`,
  which every save goes through; Bitmappy's copy of the choice is gone. A name nobody chose is not a
  loss: `unchosen_animation_name` holds the one the still form's load, or a blank canvas
  (`strip_1`, `default`), gave. No format change: every reader already loads one-frame
  `[[animation]]` files.
- **Tests**: `TestStillPictureForm` (`tests/sprites/test_animated_sprite.py`; its mixes of name,
  duration, looping, hitboxes and frame counts are the invariant "save then load gives the sprite
  back") and `TestSavingOneFrameInTheRunningEditor` (`test_bitmappy_animated_canvas_sprite.py`).
- **Defect class**: a save that picks a smaller form without asking whether it holds everything.
  Swept: the other writers (`BitmappySprite`, `sprite_text_from_frames`, the AI's strip) go through
  `to_text`. `sprite_text_from_frames` still writes one picture as a still and does not use its
  interval, as its docstring says.
- **Known limit**: a still picture sets no loop flag, and an `[[animation]]` always has one, so a
  still that is renamed loads back looping, as every animation made in the editor does.
