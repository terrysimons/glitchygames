# Pinned Sprites Stop Redrawing After a Frame Change

- **Description**: a sprite pinned at `dirty = 2` (redrawn every frame) dropped to `dirty = 1` on
  any frame or look change, because `AnimatedSprite._update_surface_and_mark_dirty` and
  `_apply_look` (behind `mirrored`, `tint`, `alpha` and `set_look`) always wrote `self.dirty = 1`.
  `LayeredDirty` puts a sprite at 1 back to 0 after one draw, so from then on the sprite was
  redrawn only when something else marked it. A game that pins a sprite because it moves it by
  setting `rect` (which marks nothing) then left the sprite's old pixels on screen. The Mascot
  demo's owls are pinned and moved by `rect.center` (`src/demos/mascot-demo/src/mascot_demo/game.py`):
  a walking owl differed from a full repaint on 99 of 120 frames in the reviewer's probe. Brave
  Adventurer Papyrus's world sprites lost the pin too, but world positioning marks a moved world
  sprite itself, so nothing showed there.
- **Status**: Fixed on `feature/mascot-demo` (2026-11-24)
- **Priority**: Medium. Visible smearing in the Mascot demo; any game pinning an animated sprite
  and moving it by `rect` was affected.
- **Root Cause**: no shared rule for marking a sprite dirty. Each path wrote `dirty` itself, and
  some wrote 1 whatever the sprite's mode was. `_update_surface_and_mark_dirty`'s write dates from
  "Feature/animations (#54)", 2025-10-05; `_apply_look`'s came with this branch's flip and fade
  work. The engine already had the right rule in five places, each its own copy
  (`AnimatedSprite._mark_dirty_for_redraw`, `Sprite.width`/`height`, `Tween.update`, world
  positioning, `Scene.update`'s forced redraw), which is how the others drifted.
- **Test gap**: tests of these paths started from `dirty = 0` and checked the result was 1; none
  started from a pinned sprite. Nothing compared a moving, animating pinned sprite's frames with a
  full repaint (the full-repaint sweep runs the goldens, whose pinned sprites are world sprites,
  which positioning marks).
- **Fix**: one rule, `glitchygames.dirty_marks.mark_dirty_for_redraw(sprite)`: a clean sprite
  (0) is marked 1, and one already marked (1 or 2) keeps its mark, as pygame's own `visible`
  setter does. Every engine path that marks a sprite for a redraw calls it:
  `AnimatedSprite._update_surface_and_mark_dirty`, `_apply_look` and `_mark_dirty_for_redraw`
  (the lighting step's, which still leaves a hidden sprite unmarked), `Sprite.width`/`height`,
  `Tween.update`, `position_world_sprites`, `GhostSprite`'s image refresh,
  `SceneManager._finalize_transition`, `Scene.update`'s forced redraw, the file dialog's
  `dismiss`, `BallSprite.dt_tick`, every `BasePaddle` move, and the UI widgets' plain redraw
  marks (`ButtonSprite.x`/`y` and its mouse down and up, `CheckboxSprite`'s toggle,
  `ColorWellSprite.active_color`, `TextBoxSprite`'s mouse handlers, `InputDialog.update`'s marks
  of its text and buttons). The transition capture (`SceneManager._capture_outgoing_scene` and
  `_capture_arriving_scene`, from #91) records the player's mode before hiding it and gives it
  back afterwards, marked so the player is drawn again, instead of setting every player to 2.
  `world.py`'s `DIRTY_REDRAW_ONCE` and `DIRTY_ALWAYS_REDRAW` (used only there) moved to
  `dirty_marks.py`.
- **Sweep**: every engine write to `dirty` (`src/glitchygames`), checked for whether it keeps 2.
  - Lowered a pin, now fixed: `_update_surface_and_mark_dirty` and `_apply_look` (the reported
    two); `InputConfirmationDialogScene.dismiss` (closing a file dialog unpinned every sprite of
    the scene under it, since #54); `BallSprite.dt_tick` (the ball pins itself at 2 in
    `__init__` and unpinned itself every tick; harmless because the ball is a world sprite);
    `BasePaddle`'s moves (`left`, `right`, `up`, `down`, `stop`, `dt_tick`, `move_horizontal`,
    `move_vertical`, the sprite look's frame change: no paddle pins itself, but a game's pin
    would have been lost); the UI widgets' plain redraw marks listed under Fix (nothing pins
    those widgets today, but a game's pin would have been lost).
  - Raised a mode instead of keeping it, now fixed: the transition capture ended with
    `player.dirty = 2` whatever the player's mode was (since #91), so a player at 0 or 1 came
    out of every transition pinned.
  - Kept 2 already, now through the shared rule: `AnimatedSprite._mark_dirty_for_redraw`,
    `Sprite.width`/`height`, `Tween.update`, `position_world_sprites`, `GhostSprite`,
    `_finalize_transition`, `Scene.update`.
  - Write directly on purpose, listed with reasons in `tests/test_dirty_mark_source_guard.py`: a
    sprite's first mode in `__init__` (`AnimatedSprite`, `BasePaddle`, `ParallaxLayer`,
    `PauseOverlay`); the transition capture giving the player back its recorded mode; the
    scene's own redraw request (`Scene.dirty`, not a sprite); the widgets that unpin themselves
    on purpose (`TextSprite` when it stops being active, `MenuItem` on mouse exit,
    `TabControlSprite` after BUGS.md #155 item 2, `MultiLineTextBox`, which repins itself every
    update); and the `update_nested_sprites` copies of a widget's mode to its parts.
  - Writes of 0 or 2 choose a mode and are not marks.
  - Members (games, demos, Bitmappy) set their own sprites' modes: the games and demos pin their
    sprites at 2 in their own code (Brave Adventurer, Clockwork Keep, Mr. Muncher, Zombies, the
    dt, joystick and Mascot demos) or mark them 1 when they change (Mr. Muncher's scenery,
    Clockwork Keep's terrain, Zombies' laser, Brave Adventurer's title, Bitmappy's canvas, film
    strips and sliders). Not changed.
- **Tests**:
  - `TestAPinnedSpriteStaysPinned` (`tests/sprites/test_animated_sprite.py`): an animated sprite
    at 2 stays at 2 after a frame change, `mirrored`, `tint`, `alpha`, `set_look`, `update(dt)`
    playing its animation, an animation switch and a scale change; a clean one is marked 1.
  - `test_a_walking_owl_equals_a_full_repaint_on_every_frame`
    (`src/demos/mascot-demo/tests/test_mascot_demo.py`): the Mascot regression, a pinned owl
    walking diagonally (changing frames and moving by `rect`) equals a full repaint
    (`glitchygames.testing.full_repaint`) on each of 90 frames and stays at 2.
  - The invariant: `tests/test_dirty_marks.py` holds that a mark never lowers `dirty` (0 to 1,
    1 and 2 kept, idempotent, and a pinned sprite marked and moved each frame equals a full
    repaint); `tests/test_dirty_mark_source_guard.py` scans the engine's source so that every
    write of a redraw mark to `dirty` goes through the rule or is listed with its reason, reads
    tuple targets element by element and the mode constants (`DIRTY_CLEAN`,
    `DIRTY_ALWAYS_REDRAW`) as chosen modes, and proves its scan finds each kind of mark.
  - A pinned sprite stays at 2 through each fixed path: `test_a_pinned_target_stays_pinned`
    (tween), `test_dismiss_keeps_a_pinned_previous_scene_sprite_pinned` (dialogs),
    `test_a_new_image_keeps_a_pinned_ghost_pinned` (ghosts),
    `test_the_ball_stays_pinned_through_its_ticks`, `test_a_pinned_paddle_stays_pinned`,
    `test_a_pinned_widget_stays_pinned` and
    `test_an_input_dialogs_update_keeps_its_pinned_parts_pinned` (`tests/ui/test_widgets.py`).
  - `TestTransitionCaptureKeepsThePlayersMode` (`tests/scenes/test_scene.py`): a leaving and an
    arriving player at 0 or 1 end the capture at 1 (drawn once, not pinned); one at 2 stays at 2.
  - Each of these failed before the fix (run against the engine as committed before it).
- **Reporter**: found by a reviewer of the Mascot demo branch (probes on Papyrus `cobra.toml` and
  Mascot `nixie.toml`)
- **Date Reported**: 2026-11-24
- **Files**: `src/glitchygames/dirty_marks.py`, `src/glitchygames/sprites/animated.py`,
  `src/glitchygames/sprites/sprite.py`, `src/glitchygames/effects/tween.py`,
  `src/glitchygames/world.py`, `src/glitchygames/replay/ghosts.py`,
  `src/glitchygames/scenes/scene.py`, `src/glitchygames/ui/dialogs.py`,
  `src/glitchygames/game_objects/ball.py`, `src/glitchygames/game_objects/paddle.py`,
  `src/glitchygames/ui/buttons.py`, `src/glitchygames/ui/sliders.py`,
  `src/glitchygames/ui/text_widgets.py`, `src/glitchygames/ui/inputs.py`
