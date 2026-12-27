# Each Load Adds Another Up Scroll Arrow

- **Description**: In Bitmappy, every sprite load (File > Load, a drop, `--file`) adds one more up
  `ScrollArrowSprite` to the editor's `all_sprites` and never removes the last one. Only the
  newest is the editor's `scroll_up_arrow`, the one `update_scroll_arrows` shows and hides; the
  older ones stay in the group as they were. An arrow that was showing when the load came (the
  strip list scrolled down) stays drawn for good, over the arrow that now follows the scroll.
- **Status**: Open (found 2026-12-17, by the review of `test/bitmappy-input-through-the-engine`;
  not fixed there, by the coordinator's decision).
- **Priority**: Low to medium. One sprite per load: a slow leak of drawing and hit testing, and a
  stray arrow on the screen after a load made while scrolled.
- **Reproduction** (a probe on the running editor, `running_editor_support.py`, dummy driver; the
  probe file was not kept): open the editor, load a sprite of four one-frame animations
  (`real_editor_support.write_sprite_of_colored_animations`) with `scene.load_opened_file`, settle,
  and count the `ScrollArrowSprite`s in `scene.all_sprites` after each step:

  | Step | Up arrows | Shown | Which is `scroll_up_arrow` |
  | --- | --- | --- | --- |
  | Start | 1 | none | the one |
  | First load, scrolled down one (`film_strip_scroll_offset = 1`) | 2 | the newest | the newest |
  | Second load | 3 | the second (orphaned) | the newest, hidden |
  | Third load | 4 | the second (orphaned) | the newest, hidden |

  Every arrow sits at (360, -6, 20, 20). An unscrolled run gives 1, 2, 3 and 4 arrows after
  three loads, all hidden.
- **Root Cause (suspected, not traced further)**: `FilmStripCoordinator._create_scroll_arrows`
  (`src/apps/bitmappy/src/bitmappy/film_strip_coordinator.py:434`), called on every
  `on_sprite_loaded` (`:127`), builds a new `ScrollArrowSprite` into `all_sprites` and assigns it
  to `editor.scroll_up_arrow` without killing the one it replaces. The film strips themselves are
  killed before the new ones are made (`:1065`); the arrow is not.
- **Test gap**: The up arrow's tests (`test_bitmappy_event_handlers.py:574`, `test_bitmappy_editor_scene.py:2938`)
  look only at visible arrows, so extra hidden arrows pass. Nothing counts the
  editor's sprites across a load.
- **Defect class**: a sprite rebuilt on a load (or a new canvas) without the old one killed.
  Conservation invariant: the editor's sprites, by class, are the same after a second identical
  load as after the first.
- **Sweep** (to finish with the fix): the other sprites made into `all_sprites` after the editor
  starts, read but not probed: the film strip sprites (`film_strip_coordinator.py:247`, killed at
  `:1065` on a load), the strip added for a new animation (`:609`) and the controllers' slider
  indicators (`controllers/visual_indicators.py:345`). The setup-time sprites
  (`editor_setup.py`, `slider_manager.py`) are made once per editor.
- **Tests to add with the fix**: on the running editor, two loads of one sprite leave one up
  arrow in `all_sprites`; a load made while scrolled leaves no arrow drawn at the top; and the
  conservation invariant above over every sprite class.
