# A Film Strip Thumbnail's Picture Sat Off Center

- **Description**: Bitmappy's film strip thumbnails drew the frame's picture one pixel right of
  center: the thumbnail's gray bevel showed on the left, while on the right the picture ran into
  the white selection border. The animation preview beside it was centered. Reported by the owner
  with a screenshot of a 32x32 owl sprite.
- **Status**: Fixed (2026-11-26, `feature/mascot-demo`, #346: "Bitmappy: a film strip thumbnail centers its picture, by the preview's one rule").
- **Priority**: Low. A visual misalignment in the editor; no data was affected.
- **Root Cause**: `FilmStripRendering._draw_scaled_image`
  (`src/apps/bitmappy/src/bitmappy/film_strip_rendering.py`) placed the scaled picture at
  `(frame_width - new_width) // 2 + 1`, commented "nudged right by 1 pixel". The nudge came in
  with a coverage refactor (#55, 2025-10) with no reason given; the thumbnail's border is a
  symmetric 2-pixel rectangle, so nothing needed it. The preview had its own copy of the same
  scale-to-fit-and-center code (`_draw_scaled_preview_image`), without the nudge: two copies of
  one rule had drifted apart.
- **Evidence**: The real editor with a 32x32 sprite drawn as a one-pixel red border: the picture
  is scaled to 56x56 in the 64x64 thumbnail, centered it starts at x 4; it started at x 5 (left
  margin 5, right 3). Probe and logs: `.ledger/triage-tools/film-strip-thumbnail-alignment/`
  (not in git).
- **Fix**: One function, `FilmStripRendering._draw_fitted_image`, scales a frame's picture to fit
  an area less its padding and centers it (an odd pixel of margin to the right or bottom); the
  thumbnail and the preview both use it, and both copies are gone.
- **Test gap**: The thumbnail tests checked which pixels change, never where the picture sits. No
  test compared a thumbnail's margins. Regression test (seen failing before the fix, and again
  with the nudge planted back):
  `src/apps/bitmappy/tests/test_bitmappy_film_strip_rendering.py::TestTheFramePictureIsCentered::test_the_thumbnail_and_the_preview_center_the_picture`
  (sizes 32, 16 and 8; reads the screen of the real editor).
- **Defect class**: mirrored copies of one layout rule that drift. Swept: the thumbnail and the
  preview were the two copies of scale-to-fit-and-center in the film strip; the placeholder
  (`draw_placeholder`) centers a fixed image with the same arithmetic and no nudge. Not covered: a
  frame's picture still scales by a fraction (1.75 for a 32-pixel sprite), so its pixels draw one
  or two screen pixels wide in both places; the owner chose to keep that.
