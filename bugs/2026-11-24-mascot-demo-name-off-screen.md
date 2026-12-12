# The Mascot Demo Drew Byte's Name One Pixel Off Screen

- **Description**: at the bottom edge of the window, the Mascot demo drew the owl Byte's name one
  pixel below the screen. `name_room()` (`src/demos/mascot-demo/src/mascot_demo/game.py`) kept
  room for the font's line height (14 pixels), but "Byte" renders 15 pixels tall: its "y" descends
  below the line.
- **Status**: Fixed on `feature/mascot-demo` (2026-11-24), in the commit that grows each owl's
  frame
- **Priority**: Low. One pixel of one letter, for owls whose names descend, at the window's bottom
  edge.
- **Root Cause**: the room below the figure assumed every name fits the font's line height.
- **Test gap**: the edge test ran only with Nixie, whose name has no descender.
- **Fix**: `name_room()` keeps the larger of the line height and the name's own rendered height.
- **Tests**: `test_every_owl_size_stops_at_the_edges_of_the_window` (the Mascot demo's tests),
  parametrized over Wyrd, Ferro and Byte, failed before the fix.
- **Reporter**: found by the agent growing the owls' frames
- **Date Reported**: 2026-11-24
- **Files**: `src/demos/mascot-demo/src/mascot_demo/game.py`
