# The Multi-Ball Tests Wrote the Rect of World-Space Balls

- **Description**: The multi-ball simulation tests (`tests/game_objects/test_multi_ball_*.py`)
  placed each ball and pushed overlapping pairs apart by writing `ball.rect.x/y`. A `BallSprite` is
  a world sprite: its position is `world_x`/`world_y` and the engine rebuilds `rect` from them
  before every render, so the writes never moved the ball.
- **What was seen**: every ball started at its `reset()` serve position, not the drawn random one,
  and the separation after a collision moved nothing the ball moves from. The tests passed while
  checking less than they claimed. The same write sat in seven more ball tests
  (`test_ball_collision_energy_transfer`, `test_ball_collision_physics`,
  `test_collision_scenarios`, `test_ball_bounce_configuration`, `test_logging`,
  `benchmarks/test_benchmarks`) and in four tests of other sprites (below).
- **Status**: Fixed.
- **Root Cause**: Tests written before ball positions moved to world space kept writing the rect,
  and nothing failed when it stopped mattering.
- **Fix**: balls are placed with `place_ball`, `place_ball_image_center` and `separate_balls`
  (`tests/game_objects/ball_helpers.py`), which set `world_x`/`world_y` and let the engine's
  positioning step draw the rect there. `MultiBallTestBase` draws from its own seeded generator
  (the global one moved with the test order). Four tests that wrote a world sprite's rect to show a
  stale or missing rect now leave it alone and assert the precondition (paddleslap's spawn test,
  `test_positioning`) or use the engine's own step (`test_panels_world`) or `mocker.patch.object`
  (`test_ghosts`); one ghost test wrote a rect the ghost already had (`test_scene_mouse_events`).
  No threshold changed: every multi-ball test passes with balls where they are drawn.
- **Test gap**: no test checked that a ball starts where the test put it, and nothing flagged a
  rect write on a sprite whose rect the engine owns. `test_setup_balls_puts_each_ball_where_the_
  test_drew_it` fails on the old base (balls at (391, 461) not the drawn (470, 243)).
- **Class**: a test writes a property the code under test never reads back (an output, not an
  input). Sibling swept: every rect write in every test under `tests/` and each member's
  `tests/` (covered by `tests/test_world_sprite_rect_writes_guard.py`, which fails any write to
  the rect of a world sprite, found from the source: world classes under `src/`, then the names,
  lists, loops, parameters and factories that hold one). Not covered: a world sprite reached only
  at run time, and a sprite whose class the file never names; the guard's docstring lists them.
- **Also found, then fixed**: `test_multi_ball_extreme.py`, `_frame_rates.py` and
  `_high_density.py` were scripts (`run_*_tests()` under `__main__`), not pytest tests: nothing in
  the suite ran them, and the base class they share was covered only by the placement test. They
  are collected tests now (the owner, 2026-12-28): each runs a short, seeded case of what its
  script claimed (every ball survives, total energy conserved, balls meet in a crowd) through
  `run_scenario` in `test_multi_ball_base.py`, with the seeds from `regressed_seeds`; no wall-clock
  assertion. The scripts' long sweeps are benchmarks
  (`tests/benchmarks/test_multi_ball_benchmarks.py`, `nox -s performance-test`), and the `__main__` blocks are gone. Every claim holds with balls
  where they are drawn. The 2000- and 5000-ball sizes of the extreme sweep are not in the
  benchmark (the all-pairs collision pass makes them hours long; the file's docstring says so).
