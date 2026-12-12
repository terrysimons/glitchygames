# Joule Hid Two Emote Props by Drawing Them Below Its Frame

- **Description**: Joule, a Mascot demo owl, "hid" two props by stamping them on row 40, below its
  32x32 frame: the love emote's tiny heart before it appears, and the sad emote's tear after it
  has fallen (`OFF_FRAME_ROW = 40` in `owls/joule/emotes_a.py` and `emotes_b.py`). The canvas
  dropped those paints, so nothing showed, but only because the frame was 32 rows tall.
- **Status**: Fixed on `feature/mascot-demo` (2026-11-24), in the commit that grows each owl's
  frame to hold everything it draws
- **Priority**: Low. It was invisible at 32x32. It would have become visible the moment the frame
  grew: both props would have shown below Joule's feet, and Joule's frame would have stretched to
  58 rows to hold them.
- **Root Cause**: an off-frame position was used as a way to say "not drawn", which depends on the
  frame's size.
- **Test gap**: nothing checked that an owl's frame drops nothing. 27 of the 33 owls dropped
  paints off the 32x32 frame, so dropped paints looked normal.
- **Fix**: the props are simply not drawn on those frames: the tiny heart is added only after
  `TINY_HEART_AFTER`, and the tear only while it is falling (`0 <= fall < TEAR_FALL_FRAMES`). Every
  pixel visible at 32x32 is unchanged; only the 69 parked pixels are gone.
- **Sweep**: `triage clip` on all 33 owls, grown by a margin, found no other prop parked off the
  frame.
- **Tests**: `test_every_owls_frame_holds_everything_it_draws`
  (`src/demos/mascot-demo-art/tests/test_mascot_demo_art_sheet_and_triage.py`) requires every
  owl's frame to drop no paint, which holds the whole class: a prop parked outside a frame now
  fails it.
- **Reporter**: found by the agent growing the owls' frames
- **Date Reported**: 2026-11-24
- **Files**: `src/demos/mascot-demo-art/src/mascot_demo_art/owls/joule/emotes_a.py`,
  `src/demos/mascot-demo-art/src/mascot_demo_art/owls/joule/emotes_b.py`
