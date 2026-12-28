# After a Load, Only the First Film Strip Had Its Delete-Animation Tab

- **Description**: In Bitmappy, after `--file` or any load of a sprite with several animations,
  only the first film strip had the tab that deletes its animation. The others got it only after
  another strip was clicked.
- **Status**: Fixed (2026-12-27, `fix/bitmappy-animation-bookkeeping`).
- **Priority**: Low. A missing button; clicking a strip brought it.
- **Found by**: The undo triage (2026-12-16).
- **Root Cause**: Not the strip count, as the first note guessed: `_create_single_film_strip`
  built the strip's layout (`update_layout`, which builds the tabs) before it set the strip's
  `parent_scene`, and the delete tab is built only when the editor's sprite has another
  animation (`create_film_tabs` reads `parent_scene.canvas.animated_sprite`). The first strip
  got its tab from a later refresh of the selected strip; every other strip had none. A probe
  on `main` after `--file`: `{'a': 1, 'b': 0, 'c': 0}` delete tabs.
- **Test gap**: Every test of the delete tab opened a sprite and then clicked or refreshed a
  strip, or built a widget with its scene set by hand; none counted the tabs of every strip
  right after a load.
- **Fix**: `_create_single_film_strip` sets `parent_scene` before the layout.
- **Tests**: `TestEveryFilmStripHasItsDeleteTab` (`test_bitmappy_film_strip_undo_redo.py`), in
  the real editor: after `--file` and after opening a file, every strip has exactly one delete
  tab, and the only animation has none (the first two fail on `main`).
- **Defect class**: state a build step reads that is set after the step. Swept: the layout is the
  only build step that reads `parent_scene` (`create_film_tabs`; the rendering and event reads
  happen after the strip exists), and `_create_single_film_strip` is the only place a strip widget
  is built (covered).
- **Not fixed here (fixed 2026-12-28: bugs/2026-12-28-a-strip-the-editor-is-not-on-lost-its-own-animation-and-tabs.md)**: a strip the editor is not on can still have no
  tabs at all after an add, a delete or an undo (`FilmStripWidget.current_animation == ''`); a test
  of "every strip has its delete tab after an animation is added" fails for that reason, and was
  left out.
