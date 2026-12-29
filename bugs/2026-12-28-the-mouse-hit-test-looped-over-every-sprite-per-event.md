# The Mouse Hit Test Looped Over Every Sprite for Every Mouse Event

- **Description**: `sprites_under_pointer` (`src/glitchygames/events/mouse.py`), the one hit test
  of the mouse manager, the scene and the menus, called `pygame.sprite.spritecollide` on the
  scene's group once per mouse event. That is a Python loop reading each sprite's Python-level
  `rect` property and calling `colliderect`. The performance round's audit found it at 57% of a
  frame with 1,000 sprites and 60 motion events a frame (33% at 60 sprites and 10 events).
- **Status**: Fixed (a speed item: no result changes).
- **Test gap**: the hit test was checked only for what it returned, never for what it cost, so
  nothing failed when it read every sprite's rect on every event.
- **Confirmed on the base**: `test_a_batch_of_events_reads_each_rect_at_most_once` (40 sprites,
  30 events) failed first with `assert 30 <= 1`: each rect was read once per event. The
  correctness tests passed on the base (they are the spec, `spritecollide`'s answer).
- **Fix**: `glitchygames/hit_test_rects.py` keeps one list of rect objects per group and asks
  `Rect.collidelistall` (C) which the pointer touches; hits are mapped back to the group's
  drawing order and filtered by `takes_mouse_events`, as before. Invalidation, decided from the
  four cases the item named:
  - sprites added, removed or re-layered: the list is rebuilt when `group.sprites()` differs from
    the list it was read for (compared on every call, so a handler's change mid-batch counts);
  - a rect replaced (`sprite.rect = new`): `RootSprite` and `AnimatedSprite` rect setters bump one
    count per engine context (`HIT_TEST_RECTS_SLOT`); a changed count rebuilds every list;
  - a rect moved in place, and a world sprite repositioned by the engine
    (`world.position_world_sprites` writes `rect.topleft`): needs nothing, the list holds the rect
    objects themselves;
  - a group holding a sprite that is not a `RootSprite` (a plain pygame sprite, a replay's ghost)
    cannot report a replaced rect: it keeps the `spritecollide` loop.
  A frame boundary is not part of the rule: nothing is stale across frames, and a frame that
  replaces no rect reuses its list.
- **Tests** (`TestTheHitTestKeepsAPerGroupRectList`, tests/events/test_mouse_events.py): the
  count test above; a replaced rect, an added sprite, a removed sprite, a layer change and the
  random-change sequence (8 seeds, 300 steps, every answer equal to `spritecollide`'s) each fail
  on a naive list (planted: never rebuilt: 12 failed; without the replacement count: 7 failed;
  without the sprite-list comparison: 7 failed); an in-place move, an engine-positioned world
  sprite, a float rect and a plain pygame sprite pass on the base and must keep passing; the
  invariant `test_every_sprite_class_that_replaces_its_rect_says_so` fails when a `RootSprite`
  subclass overrides `rect` without the report. The slot has an isolation check
  (`check_hit_test_rects`) and the harness resets it. Benchmarks:
  `test_benchmark_mouse_hit_test_cached_rect_list_for_one_thousand_sprites` and its
  `spritecollide` twin (tests/benchmarks/test_benchmarks.py).
- **Defect class**: a per-event loop over every sprite in Python. Swept: the other
  `spritecollide`/`rect` loops (`Scene.sprites_at_position` and the menus already go through
  `sprites_under_pointer`; `collision/` loops are per-frame, not per-event, and not changed).
  Not covered: `RootSprite.is_release_over_sprite` is one rect per sprite, not a loop.
- **Speed** (old = `spritecollide` + `takes_mouse_events`, new = `sprites_under_pointer`, 40
  alternating rounds of 200 events each, the 4 fastest and 4 slowest of each side dropped (10%,
  fixed beforehand), microseconds per event, dummy driver; script kept out of the repository):

  | Sprites | Old median | Old range | New median | New range | New / old |
  |---|---|---|---|---|---|
  | 60 | 2.18 | 1.94-5.38 | 0.92 | 0.82-2.07 | 0.42x |
  | 300 | 8.22 | 7.89-12.11 | 2.00 | 1.92-2.10 | 0.24x |
  | 1000 | 31.83 | 30.56-39.35 | 6.44 | 6.08-8.65 | 0.20x |
  | 3000 | 95.90 | 91.65-124.32 | 19.32 | 18.32-20.14 | 0.20x |

  **Load**: not run through the shared queue. It was held 20 minutes by other projects' passes
  with three more waiting, so by the brief's rule this was timed directly, with the machine at a
  load average of about 25 (before 24.6, after 25.7). Old and new alternate, so both sides saw the
  same load, but the absolute numbers are inflated; the prototype's 11-12x on a quiet machine is
  5x here. The rest of the new cost is the group's sprite-list copy and comparison, the pointer's
  rect and the `takes_mouse_events` filter.

## Regression of this fix: a failed engine build left the hit-test slot changed

- **Cause**: the slot's restore (`_capture_hit_test_rects`, `src/glitchygames/hit_test_rects.py`)
  put back `captured count + 1` and cleared every list, so each failed engine build left
  `HIT_TEST_RECTS_SLOT` different from how it was found, against rule 7 of
  `glitchygames/engine_context.py` (a failed build puts every slot back as it found it). 21 tests
  in `tests/engine/test_failed_engine_build.py` failed on bundle/10 (main passed: the slot did
  not exist there).
- **Test gap**: the item's checks never ran `tests/engine`, which holds the invariant over every
  slot, and `tests/test_engine_context.py` only checked the slot's isolation between contexts,
  not its capture and restore.
- **Fix**: the restore puts back the exact captured count. The lists captured come back too when
  no rect was replaced since the capture (the count did not move); otherwise every list is dropped
  (each is re-read on demand), so no list read before a replaced rect can look fresh.
- **Tests** (`tests/test_engine_context.py`, both failed first on the old restore):
  `test_hit_test_capture_restore_puts_back_the_exact_count_and_lists` and
  `test_hit_test_capture_restore_drops_lists_when_a_rect_was_replaced_during_the_build`; the 21
  tests above pass again.
- **Sweep**: Bundle 10 adds no other `ContextSlot` (checked against main's slot list: only
  `glitchygames.hit_test_rects.lists` is new), so no sibling restore is affected.
