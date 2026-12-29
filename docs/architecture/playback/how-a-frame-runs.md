# How a Frame Runs

One frame of `SceneManager`, in the order the code runs it, and where each input comes from.
Everything here is in `src/glitchygames/scenes/scene.py` unless another file is named; the doors'
interface is `EngineSources` in `src/glitchygames/sources.py`.

## The loop

`SceneManager.start` is the blocking loop: `begin_frames`, then `run_frame_step` while
`should_run_frames`, then `end_frames`. A browser host runs the same steps itself, one per tick,
unpaced (`GameHost.run_async`, `src/glitchygames/host.py`).

- `begin_frames` takes the first reading of the raw counter (`clock.raw_counter_seconds()`,
  `src/glitchygames/clock.py`). The first frame has no previous frame, so its `dt` is the short
  time since that reading (a replay's frame-time door returns the recorded first `dt` instead).
- `run_frame_step` runs one frame, or presents a held one again (below). The browser host calls
  it unpaced (`paced=False`): its wait for the next tick is the pacing, measured into the next
  frame's `dt`.
- `should_run_frames` goes on while a scene is active, no quit was requested and the doors do
  not ask to stop (`stop_requested`: a replay reached its end). `SceneManager.stop()` during a
  frame requests the quit too, so the frame that asked runs, and is recorded, to its end.

## Before the first frame

A live run's host gets the game ready before the loop starts (`GameEngine._run_game`, and
`start_async` the same way): the CRT power-on plays, then the host's loader stages
(`GameHost.load_before_the_game`, or `load_before_the_game_async` in a browser): the font stage
fetches the declared fonts not on disk behind a loading screen, then the declared sounds' compile
runs on the same screen; then the game is built and a requested recording starts. Neither
runs inside a frame, so neither is recorded. The font step pumps the host's doors each loader
frame and discards what it pumped (Esc cancels the downloads; a window close ends the run with
nothing built); a
missing font under `--missing-fonts error` ends it with `ExitCode.SERVICE_UNAVAILABLE`
(`src/glitchygames/fonts/font_loader.py`; the stages are `src/glitchygames/loading/loader.py`). A replay has no host and runs neither.

## One frame step

```mermaid
flowchart TD
    hold{"hold_frame()?<br/>door"}
    held["present the last frame again<br/>(_present_held_frame)"]
    pace_q["paced_frame_seconds()<br/>door, asked once"]
    period["the frame period: timer.start_frame(target_fps)<br/>when the doors answered None, else theirs<br/>src/glitchygames/timing.py"]
    steps["_run_frame -> _run_frame_steps<br/>(the frame's work, below)"]
    proc["processing time =<br/>the work, without pacing"]
    finish["_finish_frame:<br/>pace, one raw counter reading,<br/>dt through frame_seconds() door,<br/>advance frame clock, FPS sample"]
    next(["next frame starts at<br/>that same reading"])

    hold -- "yes (a paused watched replay)" --> held --> next
    hold -- no --> pace_q --> period --> steps --> proc --> finish --> next
```

`run_frame_step` first asks the doors whether to hold (`hold_frame`): a paused watched replay
holds, and the last frame is presented again with the doors' overlays; nothing runs and the frame
clock stands still. Otherwise it asks `paced_frame_seconds` once (None: the target FPS; 0.0: no
pacing; a positive number: that period), runs the frame (`_run_frame`), measures its processing
time and ends it in `_finish_frame`. `_run_frame` marks the frame in progress around
`_run_frame_steps`, then ends an in-game playback scope whose recording ended, diverged or was
asked to exit.

## Inside the frame: `_run_frame_steps`

1. Start the processing-time clock (`measured_seconds()`, `src/glitchygames/clock.py`), and
   begin the audio engine's frame if one exists (`src/glitchygames/audio/`).
2. Enter a requested in-game playback scope, if any (`_enter_requested_playback`;
   `src/glitchygames/replay/playback.py`), and apply a recorded resume (`_apply_resume_bridge`).
3. Complete the active scene's start on its first logic frame (`_begin_scene_logic_frame`;
   `src/glitchygames/scene_start.py`) and begin the instant-replay journal's frame
   (`_begin_journal_frame`; `src/glitchygames/instant_replay.py`).
4. Begin the game-frame clock (`src/glitchygames/game_frames.py`), which pairs onion-skin frames.
5. Run the frame's contents (`_run_frame_contents`, inside the playback scope when one is in
   progress): a transition frame (the transition's update and render, its events, the
   supervisor slot and frame services; the last one ends by delivering the stick, trigger and hat
   motion held during the transition, `_finalize_transition`), or a scene frame
   (`_run_scene_frame`, below).
6. The processing time the doors get is the work since step 1, less the time spent presenting
   (`_frame_present_seconds`); the audio engine's account of the frame is taken with it.
7. End the frame at the doors (`_end_frame_at_doors` -> `end_frame`): a recorder samples the
   sprites and writes the frame here; a replay compares the frame here. Then the journal takes
   the frame (`_journal_frame`). Inside a playback scope, the scope compares the frame with
   its recording (`compare_frame`) and the installed doors end it (`end_frame`) instead.

## A scene frame: `_run_scene_frame`

```mermaid
flowchart TD
    cam["camera.begin_frame()"]
    tick["_update_scene:<br/>advance_game_time, Scene.dt_tick(scene_dt)<br/>(dt capped at MAX_FRAME_SECONDS)"]
    events["_process_events -> GameEngine.process_events:<br/>pump_events() door (the only read of SDL's queue),<br/>then input_snapshot() door,<br/>then dispatch each event"]
    sup["_run_supervisor_slot:<br/>control_events_for_frame() door"]
    services["_update_frame_services<br/>(shake, rumble)"]
    aim["aim the camera,<br/>position world sprites"]
    render["update_screen, then _render_scene:<br/>Scene.update(), Scene.light_sprites(),<br/>Scene.render(screen)"]
    shake["advance a still camera's shake"]
    present["_present_frame:<br/>presents_frames door"]
    switch["make the scene change asked for:<br/>a takeover (next_scene), else a pending<br/>transition, else next_scene"]

    cam --> tick --> events --> sup --> services --> aim --> render --> shake --> present --> switch
```

Points that matter for replay:

- Logic (`dt_tick`) runs **before** the event pump, so `dt_tick` reads the previous frame's
  polled-input snapshot. `GameEngine.process_events` (`src/glitchygames/engine/game_engine.py`)
  sets the snapshot right after the pump, so it agrees with this frame's events and stays fixed
  until the next pump.
- A game that ticks its group calls `Scene.tick_sprites(dt=...)`: each sprite's `dt_tick` in turn,
  skipping one an earlier sprite's tick removed this frame (a ball that breaks a brick leaves the
  brick no tick), as input dispatch and collision do (docs/architecture/event_system.md).
- `scene_dt` is `self.dt` capped at the scene's `MAX_FRAME_SECONDS` when it sets one
  (`_scene_frame_seconds`); `self.dt` keeps the whole frame time for pacing, statistics and
  services.
- Positioning (`position_world_sprites`, `src/glitchygames/world.py`) reads the engine's default
  snap mode once for the whole group, not once per sprite
  (bugs/2026-12-28-world-positioning-read-the-snap-settings-per-sprite.md); the rules are in
  [Camera & World](../../glitchygames/camera/index.md#pixel-snapping).
- A parallax layer may declare a `band`, opt in to `reuse_tiles`, or be `animated`; both options
  are pixel-for-pixel equal to a direct redraw
  ([Camera & World](../../glitchygames/camera/index.md#parallax-layers)).
- The supervisor slot runs after logic and events, before positioning, so what a supervisor
  changes is drawn this frame (`src/glitchygames/supervision.py`).
- A scene switched to during the frame (resuming from the pause screen, or closing a dialog,
  switches between two of the frame's events) ran no logic this frame, so its camera is neither
  aimed nor its still shake advanced; its world sprites are still positioned for the render.
- The frame's last step makes one scene change (`SceneManager._switch_to_requested_scene`). A
  takeover (a pause screen, a dialog) goes first, and a change asked for beside it waits on the
  scene for the resume
  ([Two scene changes in one frame](../event_system.md#two-scene-changes-in-one-frame)). A scene
  handed back in this step with such a change waiting leaves in the same step. All of it follows
  from the events and the logic, so nothing more is recorded.
- Presenting asks the doors (`presents_frames`): a watched replay's inner frames are not
  presented; the viewer's outer tick presents the latest one. A presented copy that has anything
  drawn on it is drawn in this order: the doors' `draw_under_overlays` (`--compare-trace`'s OLD),
  the debug overlay, then the doors' `draw_overlay` (a watched replay's status bar, the AI
  console).
- Lighting is one step of the render phase (`Scene.light_sprites()`, after `Scene.update()`,
  before `Scene.render`; the owner's decision, 2026-11-24): each lit sprite is lit at most once
  per frame, after all logic and movement, from where it is drawn. Until then, during `dt_tick`,
  handlers and `update()`, a sprite's `image` is its unlit frame with its look; lighting changes
  colors only, never alpha, so hitboxes and collision never need it. The step marks what it
  relights dirty for the repaint below. The transition captures run the same three steps.
  Contract: `src/glitchygames/lighting/scene.py`'s docstring.
- An inner game (an Arcade tile, `src/glitchygames/inner_game.py`) runs this same frame step,
  unpaced, inside its own context, one `InnerGame.step()` a frame; its host decides when. A
  tile's `DemoPlayer` (`src/glitchygames/demo_player.py`) steps it as the recorded-frame pacer
  owes frames from the host's frame time, within the host's real-time budget
  ([A demo in a tile](speeds-and-timing.md#a-demo-in-a-tile)), and the host draws the tile's
  render target: the tile never presents.

### What is drawn again: dirty sprites

The scene's sprites draw through `pygame.sprite.LayeredDirty`, which redraws only sprites marked
dirty, and the background under where they were:

- **A sprite that changes every frame** (an animation, an actor, a live demo picture) keeps
  `dirty = 2`.
- **Any other sprite** keeps pygame's default `dirty = 1` and is marked `dirty = 1` again whenever
  its picture or place changes (where it swaps its `image` or moves its `rect`); the group draws
  it and clears the mark. Hiding or showing needs nothing more: pygame's `visible` setter marks it.
  Never clear the mark yourself after changing the picture (the group would never draw it). A
  hidden sprite at `dirty = 1` costs one needless repaint of its area (the group clears a 1
  whether or not the sprite is shown); only one at `dirty = 2` repaints every frame.
- **The engine's own marks** (a frame or look change, a tween step, world positioning, a forced
  redraw) go through `glitchygames.dirty_marks.mark_dirty_for_redraw`, which marks a clean sprite
  `dirty = 1` and never lowers a `dirty = 2` pin
  (bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md).
- **The scene** marks every sprite dirty once, on the frame after it becomes active or after
  `SceneManager._force_scene_redraw` (`Scene.dirty`), then not again; becoming active also
  repaints its whole background and presents the whole surface once.
- **A busy frame is covered by one rect.** The scene's group is a
  `glitchygames.dirty_area_group.DirtyAreaGroup` (a plain `LayeredDirty` a game hands in is turned
  into one, `pin_dirty_rect_drawing`). pygame finds the area to redraw by merging each dirty sprite's
  rect and old rect into a list, which costs more than linearly in the dirty sprites; with more than
  `DIRTY_SPRITE_LIMIT` dirty sprites the group clears and redraws the one clipped box around all of
  them instead. The limit is a count, never a time (BUGS.md #190), and the pixels are the same either
  way: only more of them are redrawn
  (bugs/2026-12-28-dirty-rect-draw-covers-a-busy-frame-at-once.md). A quiet frame (at or under the
  limit) is pygame's own loop with no call per sprite, so a small scene pays nothing for the cover
  (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md).
- **`Scene.rects`** decides only what the present sends (None: the whole screen, for a scene that
  draws outside its sprites; a list: those rects). Every window the engine opens is SCALED, and
  the browser's canvas shows the whole surface on any update, so it never changes the window's
  cost; the cost saved is the drawing.

`glitchygames.testing.full_repaint` compares every frame with a full repaint (its background with
every visible sprite drawn again); `tests/replay/test_frames_equal_a_full_repaint.py` runs it over
every golden and bundled demo, so a sprite changed without a mark fails there.

## The end of the frame: `_finish_frame`

In this order: pace (the timer backend's deadline, else the pygame clock; a target of 0 or a
frame the doors leave unpaced never waits; `_handle_frame_pacing`); take one reading of the raw
counter, which ends this frame and starts the next; set `self.dt` from that start-to-start time
through the `frame_seconds` door (`_set_frame_time`, the one writer of `self.dt`); add it to the
frame clock (`advance_frame_clock`, `src/glitchygames/sources.py`); record the FPS sample and
post the FPS event when its interval of frame-clock time has passed.

So the `dt` that frame N's logic receives is the time frame N - 1 took, start to start.

## The doors read in a frame

| Door | Read in | Module that owns the read |
|---|---|---|
| `hold_frame`, `paced_frame_seconds` | `run_frame_step` | `src/glitchygames/scenes/scene.py` |
| `pump_events` | `GameEngine._pump_events` | `src/glitchygames/engine/game_engine.py` |
| `input_snapshot` | `GameEngine.process_events` | `src/glitchygames/input/state.py` holds it |
| `devices` | `Scene.input_devices`, device listing, opening a controller or a named MIDI port (`events/midi.py`); `LiveSources.pump_events()` also reads the opened MIDI inputs into the frame's batch | `src/glitchygames/input/input_devices.py`, `input/device_listing.py`, `events/controller.py`, `events/midi.py` |
| `saves` | `open_saves`, a game opening its save store | `src/glitchygames/state/sandbox.py` |
| `wall_clock_time`, frame clock | `clock.wall_clock_time()`, `clock.frame_clock_seconds()`, `clock.elapsed_seconds()` | `src/glitchygames/clock.py` |
| random seed | the named streams | `src/glitchygames/randomness.py` |
| `control_events_for_frame` | `_run_supervisor_slot` | `src/glitchygames/supervision.py` |
| `presents_frames` | `_present_frame` | `src/glitchygames/scenes/scene.py` |
| `end_frame` | `_end_frame_at_doors` | the doors |
| `frame_seconds` | `_set_frame_time` | the doors |

Events a game posts go through `post_event` (`src/glitchygames/recording.py`), so a recording can
tell code-posted (`internal`) events from SDL's (`external`). Only the files the doors guard
allows read the raw clock or pygame directly (`tests/test_engine_doors.py`;
[How we test playback](testing.md#the-doors-guard)).

## The same frame, live and replayed

The frame's steps are identical; only what each door returns differs. A replay installs
`ReplaySources` (`src/glitchygames/replay/driver.py`) before the first frame.

```mermaid
flowchart LR
    subgraph live ["Live (LiveSources)"]
        direction TB
        l1["hold_frame: never"]
        l2["paced_frame_seconds: None<br/>(the target FPS)"]
        l3["pump_events: SDL's queue"]
        l4["input_snapshot: pygame's polled state"]
        l5["devices: real pads"]
        l6["saves: files on disk"]
        l7["wall clock: the real one"]
        l8["end_frame: discards unclaimed<br/>device answers"]
        l9["frame_seconds: the measurement"]
    end
    subgraph replayed ["Replayed (ReplaySources)"]
        direction TB
        r1["hold_frame: the viewer's tick<br/>(watched); never (headless)"]
        r2["paced_frame_seconds: 0.0"]
        r3["pump_events: recorded batch N<br/>(external rebuilt, internal matched<br/>to the replayed code's posts)"]
        r4["input_snapshot: rebuilt from<br/>each frame's input_changes"]
        r5["devices: ReplayDeviceRegistry<br/>from the header"]
        r6["saves: MemorySaveManager<br/>seeded from the recording"]
        r7["wall clock: recorded_at<br/>+ frame clock"]
        r8["end_frame: compare scene<br/>and sprites with the recording"]
        r9["frame_seconds: the recorded dt"]
    end
    l1 ~~~ r1
```

Each replayed door is a rule of `src/glitchygames/replay/driver.py`'s docstring: the pump is rule
2, frame time rule 4, input rule 5, devices rule 6, saves rule 7, the end-of-frame comparison
rule 8, the clocks rule 9, pacing rule 13 and watching rule 14. The random streams are seeded
with the recorded seed at startup (rule 1). A recording made with `--record-trace` sits between
the live doors and the engine (`RecordingSources`, `src/glitchygames/recording.py`): it passes
every answer through and writes it down.

In-game playback (demos, instant replay, ghosts) uses the same mechanism inside a live game: a
scope pushes `PlaybackSources` on top of the live doors for its frames
(`src/glitchygames/replay/playback.py`; [In-game playback](../gameplay_replay.md#in-game-playback)).
