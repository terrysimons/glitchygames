# BUGS.md #120's release route had no test that only it could pass

Found 2026-12-17, closed 2026-12-29. No defect in the editor: a test gap.

`BitmapEditorScene.on_left_mouse_button_up_event` hands the canvas a left release when the
canvas was not among the sprites the press was handed to (BUGS.md #120: a canvas drag released
outside the canvas must finish). With real input a press on the canvas gives it pointer capture
(`hand_release_to_pressed_sprites`), so `test_a_drag_released_outside_the_canvas_is_finished`
passed with the route disabled (checked 2026-12-29: `if False and self.canvas not in sprites`),
and its docstring described the old path.

- **Test gap:** the one test named for #120 started its stroke on the canvas, a path the route
  does not serve.
- **Defect class:** a test named for a guard that never exercises the guard. Sweep: with the
  route disabled, the whole Bitmappy tests/ directory fails 5 tests (the new one, three
  animated-canvas tests whose press is off the canvas, and
  `test_a_release_with_no_stroke_is_submitted_by_the_editor_alone`); the four old ones now name
  #120. Other guards of that kind were not swept.
- **Route still needed:** yes. A player can press off the canvas (an empty place), drag across the
  canvas and let go outside it: the canvas then has no pointer capture, was never handed the
  press, and without the route stays in `_drag_active` with the stroke unwritten.
- **Tests:** `test_a_stroke_begun_off_the_canvas_and_released_outside_it_is_finished`
  (test_bitmappy_editor_scene.py, real posted input), failing with the route disabled
  (`assert True is False` on `_drag_active`).
