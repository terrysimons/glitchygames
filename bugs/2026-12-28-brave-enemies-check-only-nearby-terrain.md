# Brave Adventurer's Scarabs Checked Every Terrain Piece Every Frame

- **Description**: `_resolve_enemy_terrain_collisions` (`brave_adventurer_core/scene.py`) walked
  every ground segment and every wall for every scarab each frame, asking each piece's snapped
  left edge (`_snapped_terrain_left`) each time, and re-reading the scarab's collision rect for
  every wall. The tick audit (2026-12-28, audit #8) measured 150 us a frame, 10.2% of a Brave
  frame, with 128 snapped-position and 112 left-edge calls a frame.
- **Status**: Fixed, timing pending (queued; see Timing).
- **Root Cause**: the pass was written for a handful of pieces; the levels now hold 31 ground
  segments and 11 walls, and the cost grew as scarabs x pieces with a full snap per piece.
- **Confirmed on the base**:
  `test_every_pieces_left_edge_is_asked_once_however_many_scarabs_there_are` (4 scarabs, 12
  segments, 8 walls) failed: 53 `_snapped_terrain_left` calls, expected 20.
- **Fix**: each piece's left edge is asked once per pass. A scarab finds "is my center over any
  ground" by bisecting the sorted left edges and reading a running maximum of the right edges (the
  answer is the same however segments overlap or are ordered, and landing on any one of them does
  the same thing, so the first-landing `break` is unchanged in effect). Walls act in list order
  and a hit moves the scarab, so they are read from the first wall that can touch the scarab to the
  first one right of it, when the list is left to right (the levels build it so), and whole, in
  order, when it is not. The scarab's rect is re-read only after a hit moves it.
- **Results identical**: `test_results_match_the_every_piece_check` (40 seeds, both editions,
  random, overlapping, unsorted and sorted terrain) compares every scarab's state with the old
  pass, kept in the test as the oracle; `glitchygames verify` and the member's tests unchanged.
- **Test gap**: no test counted the terrain queries, and none compared the pass with a reference.
- **Defect class**: an O(enemies x pieces) scan that recomputes a per-piece value the piece
  already holds for the frame. Invariant: the count test (each piece asked once per pass).
  `test_the_levels_lists_are_sorted_by_their_snapped_left_edge` pins the order the bisect uses.
- **Sweep**: `_resolve_player_ground_collision` and the pit-wall loop (scene.py) walk every ground
  segment once per frame, for one player: not an enemies x pieces product, left as is (covered by
  their existing tests); the wall pass for the player (`_resolve_player_wall_collision`) the same.
- **Timing**: `_resolve_enemy_terrain_collisions` on a fresh LEVEL_1 scene of each edition, old
  pass (the oracle) against the new, 40 alternating runs per side of 300 calls, 4 dropped each
  end (fixed beforehand), median and range of us per call, through the shared queue: pending.

| | median | range |
|---|---|---|
| base | pending | pending |
| after | pending | pending |

Benchmark: `test_benchmark_every_scarabs_terrain_pass_in_a_frame`
(`src/games/brave-adventurer/tests/test_brave_adventurer_benchmarks.py`). Timing script:
`/private/tmp/claude-501/s/879923648656/scratchpad/brave-enemies/timing.py`.
