# Friction Slowed Bodies by Frame Count, Not by Time

- **Description**: `FrictionBehavior.compute_force` (`src/glitchygames/physics/behaviors.py`)
  multiplied a body's velocity by `1 - coefficient` once per update and ignored the `dt` it was
  given, so the same simulated time slowed a body more at a higher frame rate. Reproduced
  2026-11-24: one second from 100 px/s with coefficient 0.1 ended at 4.24 px/s at 30 Hz, 0.18 at
  60 Hz and 0.0003 at 120 Hz; the distance slid was 28.7, 15.0 and 7.5 px. Found by the quantity
  inventory (`.ledger/triage-tools/quantity-inventory/inventory.md`, row 33).
- **Status**: Fixed (branch `feature/mascot-demo`, not yet committed).
- **Priority**: Medium. No bundled game or demo uses `FrictionBehavior` or
  `PhysicsBody.top_down()` today, so no golden or player saw it; any top-down game built on them
  would play differently on a 120 Hz display.
- **Root Cause**: A per-update fraction applied with no time in it. `dt` already reaches every
  behavior (`PhysicsBody.tick(dt)` calls `compute_force(body, dt)`); friction marked the argument
  unused (a `ruff: ignore[unused-method-argument]`) instead of using it.
- **Test gap**: Friction was tested at one dt only (`dt=0.016`, "velocity went down"), and no
  test compared any behavior across frame rates, so a behavior stated per update rather than per
  second could not fail.
- **Solution**: Damping is `(1 - coefficient) ** (dt * REFERENCE_FRAMES_PER_SECOND)`, with
  `REFERENCE_FRAMES_PER_SECOND = 60.0` in `behaviors.py`: the coefficient keeps its meaning at
  60 Hz (one 1/60 s update multiplies by exactly `1 - coefficient`), so a game tuned at 60 Hz
  keeps its feel, and a zero dt changes nothing. A coefficient outside 0.0 to 1.0 is now refused
  (`ValueError`): above 1, `1 - coefficient` is negative and its fractional power is a complex
  number, which would have poisoned the velocity silently. The camera's smoothing already used
  the same form (`camera.py`, `REFERENCE_FPS`).
- **Known limits**: `**` with a fractional exponent is libm `pow` on a gameplay path: exact on one
  machine, but it may differ in the last bit across machines and the browser. Left for the
  fixed-point work (inventory row 33; the camera's row 35 has the same risk).
- **Sweep** (property: *a gameplay quantity that changes per update by a constant, or counts
  updates, rather than following dt*):
  - Covered: `camera.py` smooth follow (already `1 - (1 - f) ** (dt * 60)`);
    `GravityBehavior`, `AccelerationBehavior` (use dt; now under the frame-rate invariant);
    `FrictionBehavior` (fixed).
  - Uncovered, gameplay: PaddleSlap's `BALL_COLLISION_COOLDOWN_FRAMES = 10`
    (`src/games/paddleslap/src/paddleslap/__init__.py`), a ball-pair cooldown counted in frames;
    `AnimatedSprite._frame_timer` drops the remainder at each advance (inventory row 5, already
    planned as Task 0b).
  - Uncovered, presentation: `ui/text_widgets.py` cursor blink, `_cursor_timer += 1` against
    `CURSOR_BLINK_FRAME_INTERVAL` ("30 frames, 0.5 s at 60 fps").
  - Nothing else found: no other `*=` damping, lerp-by-constant or decay in the engine, games or
    demos (greps for `*= <constant>`, `lerp`, `smooth`, `damping`, `decay`, `drag`, `friction`,
    `% 60`, `/ 60`, `* 60`, `*_FRAMES`, and `+= 1` / `-= 1` counters).
- **Tests**: `tests/physics/test_physics.py`:
  `TestFrictionBehavior.test_one_second_of_slide_ends_at_the_same_speed_at_any_frame_rate`
  (failed before the fix), `test_at_the_reference_rate_one_update_damps_by_the_coefficient`,
  `test_a_zero_dt_changes_nothing` (failed before the fix),
  `test_a_coefficient_outside_zero_to_one_is_refused`; the class invariant
  `TestEveryBehaviorIsFrameRateIndependent` runs every behavior class the module defines (found
  by inspection) for the same simulated half second at 30, 60 and 120 Hz and requires the same
  velocity (it failed for `FrictionBehavior` before the fix).
- **Reporter**: The quantity inventory, 2026-11-24; fixed on the owner's approval.
- **Date Reported**: 2026-11-24
- **Files**: `src/glitchygames/physics/behaviors.py`, `src/glitchygames/physics/body.py`
  (`top_down` docstring), `tests/physics/test_physics.py`.
