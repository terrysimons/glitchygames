# A Drag Over a Frame Without a Pixel List Erased It

- **Status**: Resolved (2026-12-07, the Bitmappy hasattr sweep's batch 2). Latent: every frame the
  app makes today has a pixel list. The only path that could make such a frame is a history
  restore whose frame data has no pixels.
- **Found by**: the hasattr sweep (plans/future-work.md, Bitmappy's hasattr calls). The extent of
  the damage was found by batch 2's review.

## What happened

Dragging the brush over a frame built from a surface alone (a `SpriteFrame` whose pixel list is
empty and whose pixels are its image's) erased the frame's art. Only the stroke survived:
- The drag event wrote nothing to the frame, but it marked the frame as painted.
- On the editor's next update, `rebuild_frame_painted_by_drag` rebuilt the frame's image from its
  pixel list, `set_pixel_data([])`, which leaves the transparency key everywhere.
- On button up, `_flush_batched_drag_pixels` read the wiped image back (`get_pixel_data()`),
  painted the stroke onto it and saved it.

Undo restored only the stroke's pixels, so the rest of the frame was lost.

## Root cause

`AnimatedCanvasSprite._update_drag_frame_pixel` chose its path with `hasattr(frame, 'pixels')`.
Every `SpriteFrame` has `pixels`, even when the list is empty. So the slow path, which writes
through `get_pixel_data`/`set_pixel_data` and gives the frame a pixel list, never ran. The fast
path wrote into an empty list, which did nothing.

## Test gap

Every frame in the drag tests had a pixel list, or was a Mock built to reach one branch. No test
painted a surface-built frame through a whole stroke (drag, the editor's update, button up) and
then checked the pixels the stroke did not touch.

## Fix and tests

- `_update_drag_frame_pixel` writes in place only when the pixel list is non-empty. Otherwise it
  takes the slow path, so the frame gets a pixel list before anything rebuilds its image.
- `test_a_drag_over_a_frame_without_a_pixel_list_keeps_its_art` runs drag, update, button up and
  checks that an untouched pixel keeps its color while the stroke's pixel has the brush color.
  With the old probe planted, the untouched pixel reads the key (255, 0, 255, 255).
- `test_a_drag_paints_a_frame_without_a_pixel_list_as_it_goes`,
  `test_update_falls_back_to_set_pixel_data`, `test_update_drag_frame_pixel_slow_path` and
  `test_the_slow_path_forgets_the_drag_frames_surfaces` pin the slow path itself. All of them fail
  with the old probe.
- Still open (batch 2 review, M1): `_rebuild_frame_image_from_pixels` does not check for an empty
  pixel list. A drag write past the end of a smaller frame still marks it painted, so a canvas
  larger than its frame could wipe it the same way.
