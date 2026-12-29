# Event System Architecture

GlitchyGames makes it easy to port simple pygame projects into more advanced games
with little effort. If you already have a pygame game using `pygame.event.get()` and
if/elif chains, you can bring it into GlitchyGames and immediately benefit from
named event handlers, automatic state tracking, and synthesized higher-level events
— without rewriting your existing event logic.

Porting can be incremental: a scene that defines `process_event(event)` receives
every raw `pygame.event.Event` from the engine, in order, instead of the `on_*_event()`
callbacks (`GameEngine.process_events`), so an existing if/elif loop body moves in
as it is. Adopt the GlitchyGames handlers one event at a time as you need their
benefits. Don't call `pygame.event.get()` yourself: the engine reads SDL's queue once
per frame, and whatever another reader takes never reaches the engine.

!!! note "Replay"
    Code that polls pygame directly cannot be replayed exactly. For sessions that
    replay (`--replay-trace`), read polled input from `current_input()` and take
    events through the engine; see [Gameplay Recording and Replay](gameplay_replay.md).
    Code inside the `glitchygames` package must always do so (`tests/test_engine_doors.py`).

**What GlitchyGames adds on top of raw pygame:**

- **Named handlers** — override `on_key_down_event()` instead of writing
  `if event.type == pygame.KEYDOWN`. No if/elif dispatch chains.
- **Automatic state tracking** — event managers cache button states, axis
  values, hat positions, and mouse focus so you can poll the current state very cheaply at any time.
- **Synthesized events** — GlitchyGames generates events that pygame doesn't
  provide: mouse drag and drop (`on_mouse_drag_event`, `on_left_mouse_drag_event`,
  `on_mouse_drop_event`), keyboard chords (`on_key_chord_down_event`), and
  per-button mouse events (`on_left_mouse_button_down_event` vs raw
  `MOUSEBUTTONDOWN` with a button field).
- **Custom event types** — three engine-level event types (`FPSEVENT`,
  `GAMEEVENT`, `MENUEVENT`) allocated by name (`named_custom_event_type`), plus an
  extensible `GAMEEVENT` bus for posting arbitrary game-specific events with
  per-subtype callbacks. A fourth, `SPRITE_SPAWN_EVENT`, is the engine's alone (see
  [The sprite spawn event](#the-sprite-spawn-event)).
- **An unhandled event safety net** — every `on_*_event()` has a default stub
  that reports the event as unhandled (an `UnhandledEventError` under
  `--no-unhandled-events`, a warning once per type under `--debug-events`, nothing
  otherwise), and the engine counts every unhandled event type and logs the table at
  teardown.

Events flow from SDL through pygame, into specialized event managers that track
state and synthesize higher-level events, through the scene manager, and finally
into scenes and sprites.

## Event Dispatch Overview

The path an event takes from SDL to your scene's handler. Every event family follows the same
path; the engine's `event_handlers` dict picks the family's method in one lookup (the table
below says which method each event type gets). The Engine box is the same for every game; the Your game box
is where your scene's and sprites' code runs.

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TB
    PATH_SDL["SDL event queue"] --> PATH_PUMP
    subgraph ENGINE_PATH["Engine"]
        PATH_PUMP["active_sources().pump_events()<br/>(live: pygame.event.get())"]
        PATH_PUMP --> PATH_PROCESS["GameEngine.process_events()"]
        PATH_PROCESS --> PATH_WRAP["HashableEvent.from_pygame()"]
        PATH_WRAP --> PATH_LOOKUP{"event_handlers[event.type]"}
        PATH_LOOKUP -->|"no entry, or the method returns False"| PATH_UNHANDLED["process_unimplemented_event()<br/>counted in unhandled_events"]
        PATH_LOOKUP --> PATH_FAMILY["the family's GameEngine.process_*_event()<br/>(table below)"]
        PATH_FAMILY --> PATH_MANAGER["the family's event manager"]
        PATH_MANAGER --> PATH_PROXY["its proxy: keeps state, synthesizes events<br/>(one proxy per device for joysticks and controllers)"]
        PATH_PROXY --> PATH_SCENE_MANAGER["SceneManager on_*_event()"]
    end
    subgraph GAME_PATH["Your game"]
        PATH_RAW["scene.process_event(raw event)<br/>(skips everything below)"]
        PATH_SCENE["the active scene's on_*_event()"]
        PATH_SCENE --> PATH_SPRITES["focused or collided sprites' on_*_event()"]
    end
    PATH_PROCESS -->|"the scene defines process_event()"| PATH_RAW
    PATH_SCENE_MANAGER --> PATH_SCENE
```

| Event types | Method | Manager |
|---|---|---|
| `AUDIODEVICEADDED`, `AUDIODEVICEREMOVED` | `process_audio_event()` | `AudioEventManager` |
| `CONTROLLER*` (axis, button, device, touchpad, sensor) | `process_controller_event()` | `ControllerEventManager` (see below) |
| `JOY*` (axis, ball, hat, button, device) and `JOYBATTERYUPDATED` (a no-op; see SDL-only event types) | `process_joystick_event()` | `JoystickEventManager` (see below) |
| `KEYDOWN`, `KEYUP`, `KEYMAPCHANGED` (the scene only) | `process_keyboard_event()` | `KeyboardEventManager` |
| `MOUSEMOTION`, `MOUSEBUTTON*`, `MOUSEWHEEL` | `process_mouse_event()` | `MouseEventManager` |
| `FINGERDOWN`, `FINGERMOTION`, `FINGERUP` (`MULTIGESTURE` is unhandled) | `process_touch_event()` | `TouchEventManager` |
| `DROPBEGIN`, `DROPFILE`, `DROPTEXT`, `DROPCOMPLETE` | `process_drop_event()` | `DropEventManager` |
| `WINDOW*`, `WINDOWDISPLAYCHANGED` included (`WINDOWICCPROFCHANGED` is unhandled) | `process_window_event()` | `WindowEventManager` |
| `FPSEVENT`, `GAMEEVENT`, `MENUEVENT`, `QUIT`, `USEREVENT`, `ACTIVEEVENT`, `VIDEORESIZE`, `VIDEOEXPOSE`, `SYSWMEVENT`, `CLIPBOARDUPDATE`, `LOCALECHANGED` (every other type in `GAME_EVENTS`, such as `RENDER_TARGETS_RESET`, is unhandled) | `process_game_event()` | `GameEventManager` |
| `MIDIIN`, `MIDIOUT` | `process_midi_event()` | `MidiEventManager` |
| `APP_*` | `process_app_event()` | `AppEventManager` |
| `TEXTEDITING`, `TEXTINPUT` | `process_text_event()` | none: passed to the scene manager (the active scene's `on_text_*_event`) |

### Scenes change between events

One event can call several of a scene's handlers: a key's release calls `on_key_up_event`, then
`on_key_chord_up_event`; a mouse button's release calls the button's own handler, then
`on_mouse_button_up_event`, then the drop after a drag. They all run on the scene that was active
when the event began (`SceneManager.deliver_event`, which `GameEngine.process_events` delivers
every event through, raw `process_event()` scenes included):

- **`switch_to_scene` in an event handler waits until that event is over.** The code after the call,
  and the event's other handlers, still see the old scene as `scene_manager.active_scene`. Don't
  write code after it that expects the new scene:

    ```python
    def on_key_up_event(self, event):
        self.scene_manager.switch_to_scene(next_level)
        self.scene_manager.active_scene  # still this scene, not next_level
    ```

  The frame's next event goes to the new scene. Work the new scene needs belongs in its own
  `setup()`.
- **`unpause()` and `stop()` in an event handler wait the same way**, all of them: a paused scene gets
  the input kept for it (below) once the event is over, just before the switch, and `stop()`
  counts from then. An `unpause` override that reads what it was given after
  `super().unpause()` finds it there only when it was called outside an event.
- **Asked for twice in one event, the last switch wins.** The earlier scene is never set up (a debug
  record names both). In a handler `switch_to_scene(None)` is asked for like any switch, so a later
  one replaces it too; otherwise it ends the run as `stop()` does.
- **To end the run, call `scene_manager.quit()`**, as the pause and game-over screens do: the active
  scene is asked first (`Scene.agrees_to_quit`), so a game can offer to save. `stop()` asks nobody.
  A quit asked while SDL's repeat of a held key is delivered posts no QUIT: a key held with key
  repeat on asks once, for its press, so a handler that quits on a key's press need not ask
  `is_key_repeat` (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
  So it is the one way to ask: no engine or member code builds a QUIT event itself
  (`tests/test_quit_post_source_guard.py`; its one exception re-posts the player's window close
  from the CRT power-on sequence).
- **`stop()` ends the run after the frame in progress**, called in `dt_tick`, an event handler,
  `update()`, `render()`, a supervisor, `setup()` or `cleanup()`. (The first scene's `__init__` is
  too early: there is no run to end yet, so the call does nothing.) The scene stays active to
  the frame's end, gets its remaining events and is drawn; then the frame loop stops and every scene
  still set up is cleaned up once. Between frames it ends the run at once. Called by a scene played
  in a demo or an instant replay, it ends that playback, and the live game goes on.
- **During a playback, a live handler ends the run with `stop()`, not `switch_to_scene(None)`.** When
  a played scene's event handler sets off the live game's own control event handler, `stop()` there
  ends the player's run, but `switch_to_scene(None)` ends only the playback.
- **A switch after `unpause()` is made after it.** `game.unpause()`, then `game.game_over()`: the
  game gets its kept input, is resumed, then left. Nothing is drawn in between.
- **For "Give up" on a pause screen, call `game_over()`**, the game's or the pause screen's own, with
  or without `unpause()` first: the game-over screen restarts the game, never the pause screen.
  `Scene.game_over` tells it the game's class (`GameOverScene.ended_game_class`, which a subclass can
  also set in its body); a `GameOverScene` opened any other way restarts the game shown before it,
  looking behind pause screens, dialogs and other game-over screens. A pause menu that is a plain
  `Scene` must call the game's `game_over()`: nothing says which game is behind it. Likewise, a
  `GameOverScene` you open yourself, leave for an ordinary scene (a high-score table) and return to
  restarts that scene: use `game_over()`, or set `ended_game_class`.
- **Every handler of the event still runs after one asks to leave.** If a pause screen's
  `on_left_mouse_button_up_event` calls `unpause()` and its `on_mouse_button_up_event` switches to a
  title scene, the game is resumed, then left for the title.
- **A `stop()` is never replaced.** Whatever scene the same handler or a later one asks for, the run
  ends after the frame.
- **A handler that raises after asking drops the switch**, and nothing is left for the next event.
  If the new scene's `setup()` raises, the error comes out of the engine's event loop, so a
  `try` around `switch_to_scene` in a handler does not catch it.
- **Outside an event it switches at once**: in `dt_tick`, or in code that runs outside the frame.
- **`next_scene` switches at the end of the frame, with one exception.** A takeover (below) that
  hands back to the scene waiting behind it does so as the event that closed it ends, so the
  frame's later events reach that scene: a quick Escape that closes a dialog cannot also quit the
  game (bugs/2026-12-15-escape-pressed-and-let-go-in-one-frame-closes-the-dialog-and-the-game.md).
  Asked for in `dt_tick`, it happens after the frame's first event, or at the frame's end if none
  arrives. Opening a takeover always waits for the frame's end, because the pause screen shows that
  frame's picture.
- **A scene that asked to leave in an event gets none of the frame's later releases.** A
  `next_scene` (to any scene, a dialog opening or going back to another dialog included) asked for during an event still switches at the frame's end, but the scene is active
  until then, so Escape's release in the frame Escape's press left it would reach its default
  `on_key_up_event`, which quits. The releases are dropped (`SceneManager._withholds_release_from_leaving_scene`;
  `HeldPresses` has noted them, so the next scene never gets one as a lone release). Presses and
  motion still arrive, so a pause pressed in the frame the game ends is still shown first
  (bugs/2026-12-29-a-one-frame-escape-quits-after-a-next-scene-switch.md).

A key press and the text it types are two events (`KEYDOWN`, then `TEXTINPUT`), so a press that
closes a takeover and its text can land on different scenes. SPACE chooses in the confirmation
dialog on its press, and its `TEXTINPUT`, next in the same frame, then reaches the scene behind as
a typed space. A scene that takes text should ignore it unless one of its text boxes has the focus.

One call still reaches the old scene after a switch: the mouse manager remembers the sprite under
the pointer, so the next motion calls that old sprite's `on_mouse_unfocus_event`. A to-do in
plans/future-work.md.

### Two scene changes in one frame

A frame can ask for two scene changes: the last life is lost in `dt_tick`, and the player presses
Esc in the same frame. There are two kinds:

- a **takeover** hands back: a pause screen, a dialog, any scene with `PAUSES_PREVIOUS_SCENE = True`;
- a **departure** does not: any other scene, by `next_scene` or by `transition_to`.

The rules hold wherever in the frame each is asked for, and whichever comes first
(`tests/scenes/test_two_scene_changes_in_one_frame.py`):

- **One of each: both are made.** The takeover shows first. Once it hands back, the scene leaves as it
  asked to, without running another frame of logic. So PAUSED shows, and the game over follows the
  resume; Clockwork Keep's elevator waits for it, its motor paused.
- **Two of one kind: the later is made, alone.** A plain `next_scene` replaces an earlier fade, and a
  fade replaces an earlier `next_scene`.
- **`next_scene = None`** (or the scene itself) cancels the takeover and the departure asked for
  through `next_scene` this frame. It never cancels a transition.

Each scene holds what it asked for: the takeover in `takeover_asked_for`, the departure in
`change_after_takeover`. The scene manager makes the takeover if there is one, else the departure. Both
are forgotten when the scene is cleaned up, so nothing asked for in a `cleanup()` is made, and no other
scene meets them.

**Read, `next_scene` is the plain change made next**: the pause screen once both are asked for, whichever
came first, then, while the scene waits behind it, the departure. It is None for a change with a
transition. So `if self.next_scene is not None` still means "a plain change is asked for", but
`self.next_scene is game_over` is False in a frame that also pauses.

While the departure waits:

- What the scene asks for as it is resumed is the later request: another scene replaces the waiting
  one, and another pause shows first.
- `next_scene = None` set on the waiting scene doesn't cancel it, because a dialog clears the
  request for itself that way. Setting another scene replaces it.
- It goes with the scene. Quitting from the pause screen, leaving it for the title, a `stop()` or the
  end of a demo drops it.
- A transition back to a scene that is leaving is skipped: the scene is handed back plainly, then
  leaves.

Two edges. `unpause()` called while a transition *to* the takeover still plays, or from code outside
a frame, gives the scene one more frame of logic before it leaves. And a fade that follows a hand-back
at the frame's end starts from the takeover's last picture, unless the scene has a `player`.

**`switch_to_scene` is not part of this.** It acts at once, or as its event ends, and leaves the scene
then: a takeover asked for earlier in the frame is dropped, and so is anything the same handler asks
for after the call. Use `next_scene` where a pause can fall in the same frame. A to-do in
plans/future-work.md.

A scene may ask to go on as it arrives, in its `setup()`, its first `dt_tick`, or on a release during
the transition in: `next_scene`, `transition_to` and `pause()` work there. `switch_to_scene` in a
`setup()` is ignored, also a to-do there.

### What an arriving scene receives after a transition

A transition (`transition_to` with a fade, a slide, an elevator ride) makes the new scene the active
one as it begins, and the old scene is cleaned up. While it plays, input goes three ways
(`SceneManager._takes_event_during_transition`):

- **Delivered at once, to the new scene:** releases (a key, mouse button or gamepad button held since
  before the ride, or a finger, let go), device changes, quit, window, focus and drop events, and MIDI messages. So nothing stays held
  that was let go during the ride.
- **Held until the ride ends:** stick, trigger and hat motion. The new scene gets the latest value of
  each axis and hat, once, as the ride ends and before its first frame. It is the rule playback scopes
  and takeovers use (`hold_latest_control` in `replay/playback.py`). The held values of a device
  unplugged during the ride arrive just before its removal.
- **Dropped:** presses (keys, buttons, clicks, touches, text), mouse motion and the wheel. A jump
  pressed in an elevator does nothing on arrival. The release of a key, mouse button or gamepad button
  pressed during the ride is dropped too, however long after the ride it comes: a click during a fade
  never ticks a checkbox in the new scene (bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md).

A key or button release goes where its press went. The scene manager keeps one record, for transitions
and takeovers alike, of who was given the press of each key and button that is down: nobody (a transition
dropped it, or it is a wheel notch the scene takes as no click), a takeover or a scene (`HeldPresses` in `scenes/scene.py`). A press of a control already down
is key repeat, and never lowers who has it: a scene counts over a takeover, and a takeover over nobody.

- Held before the ride, let go in it: the new scene gets the release. Pressed again in the ride: that
  press and its release are dropped.
- Pressed in the ride and still down after it: the new scene is told nothing until the button is pressed
  anew. Its `ActionMap` says not held. Polled input (`current_input()`) says down, since it is always the
  device's own state, whatever the scene was told.
- Key repeat (`pygame.key.set_repeat`) presses a held key again and again. During the ride a repeat of a
  key held before is dropped, and the key's release still arrives. After the ride a repeat of a key
  pressed in it reaches the new scene as a key-down, and then so does the release. The scene's
  `ActionMap` takes that key-down as held but names no action for it and sets no `just_pressed`:
  it is a repeat, not a press (below).

So **a stick, trigger or hat still pushed as the ride ends acts in the new scene**, though a button
held the same way does not: a button's press was dropped, while a stick's position is simply where it
is (the owner, 2026-12-15). For example, a player who pulls the trigger during a fade and keeps it
pulled fires on arrival. One who lets it go before the fade ends does not fire at all. The engine
never judges what a value means: a stick rests at 0.0, but a trigger on the joystick layer rests at
-1.0 and is half pressed at 0.0, and only the game's `ActionMap` knows which is which
(bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md).

A ride to or from a pause screen follows both this rule and the next section's. Motion during a ride
*to* a takeover reaches the takeover as the ride ends, which keeps it for the game behind. On a ride
*back*, the game first gets what the takeover kept, as the ride begins, then the ride's motion as it
ends. Each value arrives once.

Two limits:

- A control held since before the ride, with no event during it, is not told to the new scene. If that
  scene has its own `ActionMap`, it reads the control as at rest until it moves. A to-do in
  plans/future-work.md.
- What a ride delivers is not in the new scene's recorded start. A whole run replays exactly, but an
  instant replay or demo that begins at that scene starts without it: if the scene was entered with a
  stick pushed, the playback diverges and ends early, and the live game goes on untouched. (The keys and
  buttons whose press the ride dropped are in the start, so their releases are dropped there too. Any other
  that the recording's polled input says was down counts as a scene's; one pressed on a pause screen left for
  the scene can end the playback early: "A key held since a pause screen" in plans/future-work.md.)

### What a scene handed back after a takeover receives

Events go to the active scene only. A takeover scene (one with `PAUSES_PREVIOUS_SCENE = True`:
the pause screen, the dialog scenes in `ui/dialogs.py`) is the active scene while it is up, so
the scene it paused gets nothing then. What changed meanwhile is kept for it instead, and it gets
it once as it is handed back, before its next frame
(bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md):

- **Kept:** the release of each key, mouse button, joystick button and controller button, unless
  only a takeover was given the press (the scene behind may hold any other); the latest value of
  each stick axis and hat (the playback scope's rule, `hold_latest_control` in
  `replay/playback.py`); each input device added or removed. A key the game holds that repeats on
  the takeover is still the game's, so its release is kept
  (bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
- **Never kept:** presses made while the takeover is up, and their releases, also one let go on a
  later takeover. The resume key is pressed on the pause screen, and the game must never see it
  held. A key or button pressed on the pause screen and still down at the resume is not held in
  the game; a stick or hat is in the device's state. A press made while a transition *to* the
  takeover plays, and its release, are dropped before the takeover sees them, so the game gets
  neither.
- **How it arrives:** in the order it arrived, device changes (`on_input_device_added`/`removed`)
  in their place among the input, through the scene's usual handlers (`on_key_up_event`,
  `on_joy_button_up_event`, ...). A mouse release reaches the button's own handler
  (`on_left_mouse_button_up_event`, ...), then `on_mouse_button_up_event`, as the mouse manager
  gives it, but the base scene does not hit-test it against its sprites, nor hand it to the
  sprites its press went to: the pointer's position belonged to the takeover's screen. No drop
  event is made: a drag the scene began and the
  player ended over the takeover ends as the button's release only. The ruling covers the base
  scene's handlers: a game that overrides a mouse-up handler and hit-tests by itself still does
  so for a kept release. A kept release counts as consumed, as a lone one does
  (`Scene.release_is_lone`): the base scene reports it as unhandled to nobody, so it never raises
  under `--no-unhandled-events`
  (bugs/2026-12-29-a-scene-change-a-kept-release-asks-for-is-lost.md).
- **A scene change a kept release asks for is made after the hand-back.** A release's handler
  that calls `switch_to_scene(other)` (or `switch_to_scene(None)`) while the scene is being handed
  back does not undo the hand-back, nor is the change lost: it is made from the scene once it is
  active again, in every kind of hand-back (`Scene.unpause()` in or out of an event, a dialog
  that switches back itself or sets `next_scene`, a fade back; for a fade, as the ride ends). The
  game is cleaned up once and `other` set up once. The release is delivered last, so its switch
  is the later one and wins over one asked for earlier in the same event. A `stop()` is kept as
  always. A handler that sets `next_scene` was never affected. The Escape rule does not apply: it
  withholds releases from the *active* scene that asked to leave in an event
  (`SceneManager.note_departure_asked`), and the scene being handed back is not active yet.
- **Not delivered:** the keyboard chord handlers. A kept key release reaches
  `on_key_up_event` only, not `on_key_chord_up_event`, which a live release also reaches (with
  the keys held at that moment, which the game behind a takeover no longer knows). A to-do in
  plans/future-work.md.
- **When:** once per hand-back: for `Scene.unpause()`, just before the switch
  (`SceneManager.unpause_scene`; asked in an event handler, once that event is over), or, for a
  dialog that switches back itself or a transition back, in `SceneManager._unpause_scene`. A
  takeover a delivered event asks for (a game that pauses on a release) registers anew and keeps
  its own input. A scene that overrides `unpause` must call `super().unpause()`
  (`tests/test_unpause_overrides_call_super.py`).
- **Who opens a takeover:** however it begins (setting `next_scene`, `switch_to_scene` or
  `transition_to`), one registration path (`Scene.wait_behind_takeover`) marks the scene it
  covers as the one waiting. A takeover that opens another passes the waiting scene on. A debug
  key (F3, F4) pressed during the takeover is a press like any other: its release is not kept.
- **Replays:** what is kept is worked out from the dispatched events, which a replay serves
  the same, so nothing more is recorded and a recording replays the same way.

**A held key's repeats are no presses.** `ActionMap.get_action` and `get_actions` name an action
for a key's press only, never for SDL's repeats of it, and a repeat sets no `just_pressed`, so a
held jump key jumps once, not on every landing (bugs/2026-12-19-a-held-key-repeats-its-action.md).
The map asks the scene manager whether a repeat is being delivered right now
(`is_key_repeat_in_the_current_context`): the note the manager keeps for each event's delivery,
which the quit gate also reads, so the two never disagree, and a key-down asked about later (a
saved event, between frames) is a press. A binding that wants its key's repeats says so,
`bind('next', scancode=pygame.KSCAN_DOWN, key_repeats=True)`: each repeat is then named, and sets
`just_pressed`, as a press does (a menu that moves on while its key is held). No binding asks for
them today. `tests/replay/test_held_keys_act_once_per_press.py` finds every scene of the games and
demos that builds an ActionMap from their code (checked both ways against an `ast` scan of their
source), holds each of its key bindings with repeats, and
fails on an action named, or just pressed, for a repeat its binding did not ask for.

`ActionMap.just_pressed` and `just_released` stay set until the scene's next `begin_frame()`
(in `dt_tick`), so a release delivered at a hand-back meets the edges of the frame before the
pause. An event handler reads an edge only joined by `and` to the event being that action
(`actions.get_action(event) == 'pause' and actions.just_released('pause')`), or reads edges in
`dt_tick` (`tests/test_frame_edge_reads_in_event_handlers.py`).

### The proxy layers

Every manager is a `ResourceManager` that passes calls on to a proxy. The proxy implements the
family's interface (`MouseEvents` for the mouse), keeps the family's state, synthesizes
higher-level events (drag, drop and focus for the mouse; chords for the keyboard) and calls the
same handler on its `game`, which is the `SceneManager`. The `SceneManager` hands an
`on_*_event()` it does not define itself to the active scene (`__getattr__`; see
[Scene Manager Event Forwarding](#scene-manager-event-forwarding)). The mouse, as an example:

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart LR
    subgraph ENGINE_MOUSE["Engine"]
        MOUSE_ENGINE["GameEngine<br/>process_mouse_event()"] --> MOUSE_MANAGER["MouseEventManager<br/>proxies: the MouseEventProxy"]
        MOUSE_MANAGER --> MOUSE_PROXY["MouseEventProxy<br/>button states, drag tracking<br/>drag, drop, focus synthesized<br/>proxies: SceneManager, pygame.mouse"]
        MOUSE_PROXY -->|"game.on_mouse_*_event()"| MOUSE_SCENE_MANAGER["SceneManager<br/>__getattr__"]
    end
    subgraph GAME_MOUSE["Your game"]
        MOUSE_SCENE["active scene<br/>on_mouse_*_event()"]
    end
    MOUSE_SCENE_MANAGER --> MOUSE_SCENE
```

### Joysticks and controllers

These two add a filter and keep one proxy per device. SDL sees a mapped gamepad as one device on
two layers, the raw joystick layer and the controller layer, and sends both layers' events, so
the engine lets each device's input through from one layer only (its `event_layer`: the
controller layer when SDL maps the pad, else the joystick layer), and only for devices
`--input-mode` shows the game (`src/glitchygames/input/input_devices.py`).

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TB
    DEVICE_EVENT["JOY* or CONTROLLER* event"] --> DEVICE_PROCESS
    subgraph ENGINE_DEVICE["Engine"]
        DEVICE_PROCESS["process_joystick_event()<br/>or process_controller_event()"]
        DEVICE_PROCESS --> DEVICE_FILTER{"input_devices.dispatches()<br/>this device shown by the input mode,<br/>and this is its event layer?"}
        DEVICE_FILTER -->|"no: the other layer's copy,<br/>or a hidden device"| DEVICE_DROPPED["dropped (counted as handled)"]
        DEVICE_FILTER -->|"yes"| DEVICE_MANAGER["JoystickEventManager.joysticks<br/>or ControllerEventManager.controllers<br/>[event.instance_id]"]
        DEVICE_MANAGER --> DEVICE_PROXY["that device's proxy<br/>opened through the devices door<br/>proxies: SceneManager, the device"]
        DEVICE_PROXY -->|"game.on_joy_*_event() or<br/>game.on_controller_*_event()"| DEVICE_SCENE_MANAGER["SceneManager"]

        DEVICE_PROCESS -->|"device added or removed:<br/>always passes the filter"| DEVICE_DEVICES["the manager opens or drops<br/>the device's proxy"]
        DEVICE_DEVICES --> DEVICE_SYNCHRONIZE["GameEngine._synchronize_input_devices()<br/>InputDevices follows the managers"]
    end
    subgraph GAME_DEVICE["Your game"]
        DEVICE_SCENE["active scene's handler"]
        DEVICE_NOTIFY["active scene's<br/>on_input_device_added(device=...)<br/>or on_input_device_removed(device=...)"]
    end
    DEVICE_SCENE_MANAGER --> DEVICE_SCENE
    DEVICE_SYNCHRONIZE --> DEVICE_NOTIFY
```

A mapped pad's device events arrive twice (the joystick layer's, then the controller layer's);
`InputDevices` adds it once, with both layers, and removes it once neither manager holds it.

### Event performance tiers

Not all events pay the same cost. Events fall into three tiers depending on
whether they're blocked, unhandled, or handled (SDL's filter is outside both boxes):

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TD
    EVT["SDL event fires"] --> BLOCKED{"Blocked by\npygame.event.set_blocked?"}
    BLOCKED -->|"Yes"| ZERO["Filtered by SDL\nNever enters pipeline\nCost: zero"]
    BLOCKED -->|"No"| WRAP
    subgraph ENGINE_TIERS["Engine"]
        WRAP["Wrap as HashableEvent\nO#40;1#41; event_handlers lookup"]
        WRAP --> STUB{"Scene overrides\nthe handler?"}
        STUB -->|"No — hits stub"| UH["unhandled_event#40;#41;<br/>raises UnhandledEventError when options#91;'no_unhandled_events'#93; is set<br/>#40;the --no-unhandled-events argument#41;,<br/>else logs a warning once per event type when options#91;'debug_events'#93; is on<br/>#40;the --debug-events flag, off by default#41;"]
    end
    subgraph GAME_TIERS["Your game"]
        HANDLER["Your on_*_event#40;#41; runs\nCost: dispatch + your code"]
    end
    STUB -->|"Yes — real handler"| HANDLER
```

| Tier | When | Cost per occurrence | Example |
|---|---|---|---|
| **Blocked** | `pygame.event.set_blocked(type)` | Zero — SDL filters it before the engine's pump | Disabling `MOUSEMOTION` in a menu-only scene |
| **Unhandled** | The scene keeps the default stub | Dispatch path + `unhandled_event()`: an options lookup, and a warning only for the type's first occurrence | `JOYAXISMOTION` when no joystick handler exists |
| **Handled** | Scene overrides `on_*_event()` | Full dispatch path + your handler executes | `on_key_down_event()` processing a key press |

The `event_handlers` dict lookup is O(1) for all events that reach the pipeline,
but every unblocked event still travels the dispatch path (wrap in
`HashableEvent`, dict lookup, proxy forwarding). To eliminate that cost entirely,
block the event at the pygame level with `pygame.event.set_blocked()`.

## Custom Event Types

GlitchyGames defines three custom event types beyond the standard pygame events,
allocated from `pygame.event.custom_type()` when `glitchygames.events` is imported, so a
game's or library's own `custom_type()` never gets one of their ids (BUGS.md #197).
`custom_type()` hands out `USEREVENT + 1`, `+ 2`, `+ 3`, ... in order, and the engine's
module is imported before any game code runs, so they are usually `USEREVENT + 1`, `+ 2` and
`+ 3`. Something that calls `custom_type()` before glitchygames is imported shifts them, so
each is registered by name (`NAMED_CUSTOM_EVENT_TYPES`): a recording's header names the ids
it was made with (`custom_event_types`), and a replay moves the recorded events to its own
process's ids (BUGS.md #211.1).

These constants are defined in `src/glitchygames/events/base.py` (exported by `glitchygames.events`):
`FPSEVENT` (the FPS counter's updates, usually `USEREVENT + 1`), `GAMEEVENT` (game-specific
events, told apart by subtype, usually `+ 2`) and `MENUEVENT` (menu item selections, usually `+ 3`).

```py title="src/glitchygames/events/base.py"
FPSEVENT = named_custom_event_type('FPSEVENT')
GAMEEVENT = named_custom_event_type('GAMEEVENT')
MENUEVENT = named_custom_event_type('MENUEVENT')
```

A game that needs its own event type should allocate it the same way, at import:
`LEVEL_UP = named_custom_event_type('MY_GAME_LEVEL_UP')`. A name is registered once (a second
registration raises `CustomEventNameTakenError`). A type allocated straight from
`pygame.event.custom_type()` has no name, so a recording cannot say which id it had and a
replay in a shifted process cannot move it. It can also collide: `pygame.quit()` restarts
pygame's allocation at `USEREVENT + 1`, so the first raw `custom_type()` after a quit returns
FPSEVENT's id. `named_custom_event_type` skips every id a name already holds.

### The sprite spawn event

`SPRITE_SPAWN_EVENT` (registered under the name `glitchygames.sprite_spawn`, in
`src/glitchygames/events/sprite_spawn.py`) carries a sprite's file text and a world point. The AI console's `/sprite DESCRIPTION` posts one
with `recording.post_input_event` once a generated sprite is ready, so a recording keeps it,
text and all, and a replay adds the same sprite at the same frame and place with no AI and no
saved file. `GameEngine.process_events` handles it itself, before anything else sees the event:
it builds a world-space `SpawnedSprite` (`sprites/spawned.py`) centered on the point and adds it
to the active scene's game (`debug_subject`: under the pause screen, the paused game). It never
reaches a game's handlers, so every game gets `/sprite` with no code of its own. Text that
cannot build a sprite is logged as one warning and adds nothing.

`GAMEEVENT` is intentionally generic — game code posts events with arbitrary
payloads via `GameEngine.post_game_event()`, and can register per-subtype
callbacks via `GameEngine.register_game_event()` (a scene reaches both through
`self.scene_manager`: `register_game_event()` and `game_engine`). This gives games an extensible
event bus without consuming additional pygame event IDs.

```mermaid
flowchart LR
    subgraph CustomEvents["Custom Event Types (named_custom_event_type)"]
        FPS["FPSEVENT\npygame.USEREVENT + 1\nFPS counter updates"]
        GAME_E["GAMEEVENT\npygame.USEREVENT + 2\nGame-specific events"]
        MENU["MENUEVENT\npygame.USEREVENT + 3\nMenu item selections"]
    end

    subgraph Producers["Producers"]
        subgraph ENGINE_PRODUCERS["Engine"]
            SM_FPS["SceneManager\nposts every half of fps_log_interval_ms"]
            MENU_ITEM["MenuItem sprites\npost on click"]
        end
        subgraph GAME_PRODUCERS["Your game"]
            GAME_CODE["Game code\nposts via post_game_event()"]
        end
    end

    subgraph Consumers["Consumers (e.g. Your game.)"]
        FPS_H["on_fps_event()"]
        GAME_H["registered subtype callbacks\n(SceneManager.on_game_event())"]
        MENU_H["on_menu_item_event()"]
    end

    SM_FPS --> FPS --> FPS_H
    GAME_CODE --> GAME_E --> GAME_H
    MENU_ITEM --> MENU --> MENU_H
```

### Extending GAMEEVENT in your game

`GAMEEVENT` is designed as an extensible event bus. Instead of consuming
additional pygame event IDs for each game-specific event, you define integer
subtypes and register callbacks for them. All subtypes share the single
`GAMEEVENT` ID.

Here's how a game might define custom events for a scoring system and a
power-up system:

```py
# Define your game's event subtypes as constants
SCORE_CHANGED = 1
POWER_UP_COLLECTED = 2
LEVEL_COMPLETE = 3

class MyGame(Scene):
    def setup(self):
        # Register callbacks for each subtype
        self.scene_manager.register_game_event(SCORE_CHANGED, self.on_score_changed)
        self.scene_manager.register_game_event(POWER_UP_COLLECTED, self.on_power_up)
        self.scene_manager.register_game_event(LEVEL_COMPLETE, self.on_level_complete)

    def on_score_changed(self, event: HashableEvent):
        new_score = event.score
        self.hud.update_score(new_score)

    def on_power_up(self, event: HashableEvent):
        power_type = event.power_type
        duration = event.duration
        self.player.apply_power_up(power_type, duration)

    def on_level_complete(self, event: HashableEvent):
        # The SceneManager switches to it after this frame
        self.next_scene = LevelTransitionScene(event.next_level)
```

Any code in the game can fire these events:

```py
# From a collision handler, enemy class, pickup sprite, etc.
# (SceneManager() returns this engine context's manager, so SceneManager().game_engine works anywhere)
self.scene_manager.game_engine.post_game_event(
    event_subtype=SCORE_CHANGED,
    event_data={'score': self.score},
)

self.scene_manager.game_engine.post_game_event(
    event_subtype=POWER_UP_COLLECTED,
    event_data={'power_type': 'speed_boost', 'duration': 5.0},
)
```

Under the hood, `post_game_event` creates a `pygame.event.Event` with type
`GAMEEVENT` and a `subtype` field, then posts it with
`glitchygames.recording.post_event` (so recordings mark it internal).
`SceneManager.on_game_event()` looks up `game_engine.registered_events[event.subtype]`
and calls the matching callback. If no callback is registered for that subtype,
it logs an error telling you to call `register_game_event()`.

This pattern gives you an unlimited number of game-specific event types
while consuming only one pygame event ID.

## Native window messages (SYSWMEVENT)

`SYSWMEVENT` carries the window system's raw messages: on x11 every X event the window gets
(focus, exposure, property and configure notifications), on Windows each window message
(`hwnd`, `msg`, `wparam`, `lparam`). SDL leaves the type disabled, and so does the engine:
`GameEngine` allows every event type through `allow_every_event_type()`
(`src/glitchygames/events/base.py`), which keeps `SYSWMEVENT` blocked. A plain
`pygame.event.set_allowed(None)` would turn it on, and on a real X server the queue, every
`--record-trace` recording and every instant-replay journal would fill with messages no game reads.

A game that wants them opts in on its scene class (the one given to `GameEngine`), like
`TARGET_FPS`:

```py
class MyGame(Scene):
    NATIVE_WINDOW_MESSAGES = True  # anything but a bool is refused with TypeError

    def on_sys_wm_event(self, event: HashableEvent) -> None:
        # A plain HashableEvent (SYSWMEVENT has no class in EVENT_CLASSES) holding
        # pygame's platform fields: event.event (the raw XEvent bytes) on x11
        ...
```

The route is `GameEngine.process_game_event` → `GameEventManager.on_sys_wm_event` →
`SceneManager` → the active scene's `on_sys_wm_event`. A game that opts in records them like any
other event (an x11 message's bytes are stored as `{"__bytes__": "<hex>"}`), and a replay serves
the recorded ones; a replay's input blocking (`src/glitchygames/replay/input_blocking.py`) restores
the type to blocked when it ends. pygame-ce 2.5.8 reports `SYSWMEVENT` as allowed until
something blocks it through pygame, although SDL ignores it, which is why the engine blocks it
explicitly: a snapshot-and-restore of the blocked types would otherwise turn it on.

## Event Manager Class Hierarchy

Every event manager follows the same structural pattern: a `ResourceManager` shared
instance that owns one or more inner proxy objects. The proxy implements the event interface
and forwards calls to the game object.

```mermaid
classDiagram
    direction LR
    class ResourceManager {
        +SHARED_INSTANCES_SLOT per context
        +proxies list
        +SHARES_INSTANCE bool
        +__new__() returns the shared instance
        +release_shared_instances()
        +__getattr__() proxies to children
    }

    class EventInterface {
        <<abstract>>
        +on_*_event() abstract methods
    }

    class EventStubs {
        +on_*_event() cached unhandled_event()
    }

    class AudioEventManager {
        +AudioEventProxy proxy
        +on_audio_device_added_event()
        +on_audio_device_removed_event()
    }

    class ControllerEventManager {
        +controllers dict
        +on_controller_axis_motion_event()
        +on_controller_button_down_event()
        +on_controller_button_up_event()
        +on_controller_device_added_event()
        +on_controller_device_remapped_event()
        +on_controller_device_removed_event()
        +on_controller_touchpad_down_event()
        +on_controller_touchpad_motion_event()
        +on_controller_touchpad_up_event()
    }

    class KeyboardEventManager {
        +keys dict
        +on_key_down_event()
        +on_key_up_event()
        +on_key_chord_down_event()
        +on_key_chord_up_event()
        +on_keymap_changed_event()
    }

    class MouseEventManager {
        +mouse_state dict
        +mouse_dragging bool
        +current_focus Sprite
        +on_mouse_motion_event()
        +on_mouse_button_down_event()
        +on_mouse_button_up_event()
        +on_mouse_drag_event()
        +on_mouse_drop_event()
        +on_mouse_wheel_event()
        +on_mouse_focus_event()
        +on_mouse_unfocus_event()
    }

    class JoystickEventManager {
        +joysticks dict
        +on_joy_axis_motion_event()
        +on_joy_button_down_event()
        +on_joy_button_up_event()
        +on_joy_hat_motion_event()
        +on_joy_ball_motion_event()
        +on_joy_device_added_event()
        +on_joy_device_removed_event()
    }

    class WindowEventManager {
        +on_window_close_event()
        +on_window_focus_gained_event()
        +on_window_focus_lost_event()
        +on_window_resized_event()
        +on_window_moved_event()
        +on_window_minimized_event()
        +on_window_maximized_event()
        +on_window_restored_event()
        +on_window_shown_event()
        +on_window_hidden_event()
        +on_window_exposed_event()
        +on_window_enter_event()
        +on_window_leave_event()
        +on_window_size_changed_event()
        +on_window_take_focus_event()
        +on_window_hit_test_event()
        +on_window_display_changed_event()
    }

    class GameEventManager {
        +on_fps_event()
        +on_game_event()
        +on_menu_item_event()
        +on_quit_event()
        +on_active_event()
        +on_user_event()
        +on_sys_wm_event()
        +on_video_resize_event()
        +on_video_expose_event()
        +on_clipboard_update_event()
        +on_locale_changed_event()
        +on_render_device_reset_event()
        +on_render_targets_reset_event()
    }

    class DropEventManager {
        +on_drop_begin_event()
        +on_drop_file_event()
        +on_drop_text_event()
        +on_drop_complete_event()
    }

    class TouchEventManager {
        +fingers dict
        +on_touch_down_event()
        +on_touch_motion_event()
        +on_touch_up_event()
        +on_multi_touch_down_event()
        +on_multi_touch_motion_event()
        +on_multi_touch_up_event()
    }

    class MidiEventManager {
        +on_midi_in_event()
        +on_midi_out_event()
    }

    class AppEventManager {
        +on_app_terminating_event()
        +on_app_low_memory_event()
        +on_app_did_enter_background_event()
        +on_app_did_enter_foreground_event()
        +on_app_will_enter_background_event()
        +on_app_will_enter_foreground_event()
    }

    EventInterface <|.. EventStubs
    ResourceManager <|-- AudioEventManager
    ResourceManager <|-- ControllerEventManager
    ResourceManager <|-- KeyboardEventManager
    ResourceManager <|-- MouseEventManager
    ResourceManager <|-- JoystickEventManager
    ResourceManager <|-- WindowEventManager
    ResourceManager <|-- GameEventManager
    ResourceManager <|-- DropEventManager
    ResourceManager <|-- TouchEventManager
    ResourceManager <|-- MidiEventManager
    ResourceManager <|-- AppEventManager
```

## ResourceManager Proxy Pattern

Each event manager is a shared-instance `ResourceManager` that delegates to inner proxy
objects. The proxy chain provides two capabilities:

1. **Event dispatch**: When `GameEngine` calls `on_*_event()` on an event manager
   (e.g., `MouseEventManager`), the event manager forwards to its inner proxy,
   which updates internal state (tracking pressed keys, button states, drag
   sequences, etc.) and then forwards the event to `self.game` — the active scene.

2. **Attribute fallthrough**: An attribute the manager doesn't have is looked up
   on its proxies by `ResourceManager.__getattr__` (`src/glitchygames/events/base.py`), each
   in turn until one has it: `mouse_manager.get_pos()` falls through the inner proxy and
   the scene to `pygame.mouse` (BUGS.md #198: the lookup used to stop at the first proxy).

!!! warning "Poll input from the snapshot"
    The pygame modules in the proxy lists below read the device live. Polled input
    should come from `glitchygames.input.state.current_input()`: it is the frame's
    snapshot, which a replay serves exactly.

**Why this matters**: Scenes and sprites never need a direct reference to the
event plumbing. They talk to the event manager, a shared instance accessible
from anywhere (`MouseEventManager()` is the engine's), and the manager handles state tracking (what buttons are held,
what sprite has mouse focus, what keys form a chord).

### Architecture

Each manager follows the same two-layer structure:

```
MouseEventManager (shared-instance ResourceManager)
├── proxies: [MouseEventProxy]
│
└── MouseEventProxy (inner class, also a ResourceManager; SHARES_INSTANCE = False)
    ├── proxies: [self.game, pygame.mouse]
    ├── state: mouse_state, dragging, focus tracking
    └── on_*_event(): update state, synthesize events, forward to self.game
```

The inner proxy holds the real state and logic. The outer manager is just a
shared-instance wrapper that ensures only one proxy chain exists per subsystem.

### Proxy resolution order

When an attribute is accessed on a manager, `ResourceManager.__getattr__` walks the
proxy list in order. The first proxy that has the attribute wins:

```mermaid
sequenceDiagram
    box rgb(255,243,224) Your game
    participant CODE as Your game code
    end
    box rgb(232,238,255) Engine
    participant ENGINE as GameEngine
    participant MGR as MouseEventManager
    participant PROXY as MouseEventProxy
    participant GAME as SceneManager (self.game)
    end
    participant PG as pygame.mouse

    Note over ENGINE,PG: Event dispatch path
    ENGINE->>MGR: on_mouse_motion_event(event)
    MGR->>PROXY: on_mouse_motion_event(event)
    Note over PROXY: Track drag state<br/>Check sprite collisions<br/>Synthesize focus/drag events
    PROXY->>GAME: on_mouse_motion_event(event)
    PROXY-->>GAME: on_left_mouse_drag_event(event, trigger)
    Note over GAME: forwards to the active scene's handler<br/>(its stub when the scene has none)

    Note over CODE,PG: Attribute proxy path
    CODE->>MGR: get_pos()
    Note over MGR: __getattr__: not on self<br/>try proxies[0]...
    MGR->>PROXY: get_pos()
    Note over PROXY: __getattr__: not on self<br/>try proxies[0]=game... AttributeError<br/>try proxies[1]=pygame.mouse
    PROXY->>PG: get_pos()
```

### Proxy lists by manager

Each inner proxy's list (the outer manager's list holds the inner proxy, or for
the joystick and controller managers, the game):

| Manager | Proxy list | pygame API exposed |
|---|---|---|
| `MouseEventManager` | `[self.game, pygame.mouse]` | `get_pos()`, `set_visible()`, etc. |
| `KeyboardEventManager` | `[self.game, pygame.key]` | `get_pressed()`, `get_mods()`, etc. |
| `AudioEventManager` | `[self.game, pygame.mixer]` | `get_busy()`, `set_num_channels()`, etc. |
| `JoystickEventManager` | `[self.game, self.joystick]` per `JoystickEventProxy` | Per-joystick: `get_axis()`, `get_button()`, etc. |
| `ControllerEventManager` | `[self.game, self.controller]` per `ControllerEventProxy` | Per-controller: `get_axis()`, `get_button()`, etc. |
| `WindowEventManager` | `[self.game]` | No pygame subsystem (events only) |
| `TouchEventManager` | `[self.game, pygame._sdl2.touch]` (`[self.game]` when it is unavailable) | `get_num_devices()`, etc. |
| `DropEventManager` | `[self.game]` | No pygame subsystem (events only) |
| `GameEventManager` | `[self.game]` | No pygame subsystem (events only) |
| `AppEventManager` | `[self.game]` | No pygame subsystem (events only) |
| `MidiEventManager` | `[self.game]`; each named MIDI port (`--midi-input`, `--midi-output`) has a proxy in `ports`, whose `proxies` are `[self.game, port]` | an output port's own methods (`write_short()`, `note_on()`, ...) and the proxy's `get_device_info()`, answered from the port's descriptor |

Managers without a pygame subsystem in their proxy list (like `DropEventManager`)
only forward events — `__getattr__` falls through to the game object.

### Shared instances

`ResourceManager.__new__` keeps the shared instances in the current engine context
(`SHARED_INSTANCES_SLOT`, `src/glitchygames/events/base.py`), keyed by concrete class type: one
per class per engine context. Constructing `MouseEventManager(game)` a second time returns
the original instance as it is: `ResourceManager.__init_subclass__` wraps each class's
`__init__` so a shared instance is initialized once (BUGS.md #198: Python runs `__init__`
on whatever `__new__` returns, so a second construction rebuilt the manager for
`game=None`).

A class with `SHARES_INSTANCE = False` gets a new instance at every construction: the
proxies (a manager owns its own; the controller manager one per controller) and
`EventManager` (`GameEngine`, made for each run, and `SceneManager`, whose own `__new__`
keeps one per engine context). Each engine run calls
`ResourceManager.release_shared_instances()` (the current context's) before it makes its
managers, so a second engine in one process (a recording, then its replay) builds its own,
opening devices through its own doors.

## HashableEvent Wrapper

Raw pygame events are converted to `HashableEvent` (`HashableEvent.from_pygame`) to
enable hashing, immutability and serialization. This is the universal event type
throughout the system: every event of a type with a class of its own is an instance
of that class (below).

!!! warning "pygame.event.Event is not hashable"
    Raw `pygame.event.Event` objects cannot be hashed or used as dictionary keys.
    `HashableEvent` is a `UserDict` subclass holding the event's type and a copy of
    its fields (the pygame event itself is not kept), and it provides `__hash__()`.

### The problem with raw pygame event handling

In raw pygame, handling events looks like this:

```py
for event in pygame.event.get():
    if event.type == pygame.KEYDOWN:
        # handle key press
        ...
    elif event.type == pygame.MOUSEMOTION:
        # handle mouse move
        ...
    elif event.type == pygame.JOYAXISMOTION:
        # handle joystick
        ...
    # ... and so on for every event type
```

This has several problems:

1. **Silent event dropping**: Any event type you don't have an `elif` for is
   silently ignored. You get no feedback that your game is missing a handler —
   bugs hide behind silence.

2. **No separation of concerns**: The entire event dispatch is one giant
   if/elif chain in one place. Every subsystem's event handling is tangled
   together.

3. **No state tracking**: Raw pygame events are fire-and-forget. If you want
   to know "is button 3 currently held?", you have to track that yourself
   with your own variables.

4. **No higher-level events**: Pygame gives you `MOUSEBUTTONDOWN` and
   `MOUSEMOTION` separately. If you want drag, drop, or focus events, you
   build the state machine yourself.

GlitchyGames solves all of these: events are dispatched through named
`on_*_event()` methods (no if/elif chains), event managers track state
(buttons, axes, focus), and synthesized events (drag, drop, chord) are
generated automatically.

!!! tip "Raw events and polling"
    A scene that defines `process_event(event)` gets every raw `pygame.event.Event`
    instead of the `on_*_event()` handlers. For smooth movement, poll the frame's
    input snapshot (`current_input().key_pressed(...)`, see
    [Gameplay Recording and Replay](gameplay_replay.md)) while still receiving
    `on_key_down_event()` for discrete key actions; polling pygame directly
    (`pygame.key.get_pressed()`) works live but cannot be replayed. Never call
    `pygame.event.get()` yourself: the engine is the queue's only reader.

But this architecture creates a new problem:
**what happens to events that nobody handles?**

### The unhandled event problem

GlitchyGames gives every `on_*_event()` a default stub (the `*EventStubs` classes
in `src/glitchygames/events/input_event_interfaces.py` and
`system_event_interfaces.py`; `Scene` inherits `AllEventStubs`). If your scene
doesn't override `on_joy_axis_motion_event`, the stub catches the event instead
of silently dropping it and calls `unhandled_event()` (`src/glitchygames/events/base.py`).
This is powerful for debugging — you can see exactly which events your game
isn't handling.

`Scene` itself handles the events that arrive whatever the game does, so a game that ignores
them never fails, even under `--no-unhandled-events`: the audio devices, the display, clipboard,
locale and keymap events, the raw device hot-plugs (`JOYDEVICEADDED`, `JOYDEVICEREMOVED`,
`CONTROLLERDEVICEADDED`, `CONTROLLERDEVICEREMOVED`, `CONTROLLERDEVICEREMAPPED`), `ACTIVEEVENT`
(pygame posts it with every focus change, at startup too) and the key chords (the keyboard
manager sends every key press and release a second time as a chord), each with a debug log
(bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md). Mouse, MIDI, stick and
hat events stay strict: a game that ignores those may have a real gap, so it says so with a
no-op handler (Drawing Fire reads the mouse and the pad's axes from the input snapshot, and
ignores their events that way, and Bitmappy's editor ignores the wheel). Every sprite has a silent
handler for the whole mouse (`RootSprite`), so a widget never raises. `Scene` passes the presses
on to the sprites under them. A release, every drag and the drop go where the press went, as a
desktop toolkit's pointer capture does (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md,
bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md):

- **The sprites under a press get its release, wherever the pointer is then, once.** A slider let
  go of beside itself stops dragging, a text box's scrollbar stops following the pointer, and a
  button is drawn up again. Each of the button's own handler (`on_left_mouse_button_up_event`, ...)
  and `on_mouse_button_up_event` goes to the sprites its press handler was given, so a widget a
  click opens does not get that click's release.
- **A sprite under the release that did not get the press gets nothing from it.** A click is a
  press and its release over the same sprite: a sprite with a click callback and a checkbox ask
  `RootSprite.is_release_over_sprite`, and only end the press when it is let go of elsewhere.
- **A sprite removed before the release gets none; a hidden one still does**, so it can end what
  the press began. A release whose press reached the scene but went to no sprite goes to the
  stub, which reports it.
- **A menu chooses the item let go of over.** A `MenuItem` is chosen by a press and its release
  over it; pressed on one item (or on the bar) and let go of over another, the `MenuBar` hands
  that one the release, so it is chosen, as a desktop menu does. No item stays held, and each
  choice is made once in whatever order the bar and its items were made.
- **A scene that hands out presses itself** calls `Scene.hand_press_to_sprites` and
  `hand_release_to_pressed_sprites`, as Bitmappy's editor does for the left button. The scene
  manager notes each press the active scene gets (`Scene.record_mouse_press`, as
  `record_key_press` does for keys) and forgets it after the release. A release with no sprites
  noted for its handler goes, in this order: where the other half of the same release went (the
  button's own handler, then the generic one); to the sprites under it, when its press reached
  the scene but an override handed it out without `hand_press_to_sprites`; and, when its press
  never reached the scene (pressed before it began, on a scene left since, or on a takeover gone
  since), nowhere, quietly: to no sprite, and not to the stub, so it raises nothing under
  `--no-unhandled-events`, as a key release whose press never reached the scene
  (`Scene.release_is_lone`).
  A release kept while a takeover was up goes to no sprite (below), and its capture ends unused.
- **A scene left for good forgets its presses** (`Scene.forget_mouse_presses`, at its cleanup):
  the release goes to the next scene, and no widget stays held by the scene that is gone. One
  waiting behind a takeover keeps them: a button held through a pause screen is still its.
- **The sprites under a press get every drag of its button, and the drop, wherever the pointer
  is.** `Scene.sprites_holding_the_press` hands each drag (`on_mouse_drag_event` and the button's
  own, `on_left_mouse_drag_event`, ...) to the sprites that button's press was given, and
  `Scene.sprites_given_the_release` hands the drop that ends the drag to the sprites its release
  went to. Every button and the generic handlers follow this one rule: before, the left drag went
  to the topmost sprite under the pointer and the others to every sprite under it. A slider
  dragged past its end holds 0 or 255, and a text box's scrollbar thumb dragged out of the box
  goes on following the pointer: both follow the generic drag of their left press (Bitmappy's
  editor hands every generic drag to every sprite, but its left drag only to those under the
  pointer). A drop goes where its release went, so after a release whose press never reached the
  scene, or one kept while a takeover was up, it goes nowhere. A drag with no press noted for its
  handler goes to the sprites under the pointer, and so does a drop whose release the scene never
  handed out (an override that hands out releases without `hand_release_to_pressed_sprites`).
  Whether such a drag should go nowhere too, as its release does, waits on the owner.
- **Not captured: motion.** The mouse manager hands a motion to the topmost sprite under the
  pointer, and focus follows it: the sprite left gets `on_mouse_unfocus_event`, which is where a
  widget's hover ends (a `MultiLineTextBox` and its scrollbar's thumb), as it hears no motion
  once the pointer is off it.

A game with widgets still declares the motion and the wheel itself.

Every `on_*_event` an engine sprite or widget defines is reached by this dispatch from a player's
input, or is listed with its reason (an interface stub, a handler only an owner calls, a callback,
or dead and awaiting a decision): `tests/test_sprite_input_handlers_are_reachable.py` drives a
probe sprite on a running scene and fails on any other, and on a listed one that is reached now.
It checks handler names, not classes, and only the engine package (`src/glitchygames`): a handler
whose name some sprite's dispatch reaches counts as reached for every class (a `MenuBar` key
handler, though a menu bar is never focused), and Bitmappy's and the games' sprites are not
scanned (plans/future-work.md, "The unreached-handler guard checks names").

A game learns of devices from `on_input_device_added` and
`on_input_device_removed` (`Scene.input_devices`); one that overrides a raw handler still
receives the event.

**Built-in scenes.** The engine's own scenes (`PauseScene`, `GameOverScene` and the dialog
scenes in `ui/dialogs.py`) are scenes a game cannot add handlers to, so the stubs' safety net
would only make them fail on events they have no use for (the pad's sticks, the mouse wheel, a
dropped file). Each stands on `BuiltInScene` (`src/glitchygames/scenes/builtin_scene.py`), a
`Scene` that declares a silent handler for every event type no built-in scene uses, each with
its reason as its docstring; a scene that uses one overrides it (an input dialog's mouse
release). A guard (`tests/scenes/test_builtin_scene.py`) holds each of them to a stub `Scene`
falls through to, so a real handler `Scene` gains later is never hidden. A game's own scenes
keep the stubs, but a game's own subclass of a built-in scene inherits the silent handlers, so
the flag no longer reports those events in it: PaddleSlap's `PaddleSlapGameOverScene`, Clockwork
Keep's `ClockworkKeepVictoryScene` and Mr. Muncher's `MrMuncherGameOverScene` (subclasses of
`GameOverScene`). The invariant
`tests/scenes/builtin_scenes/test_builtin_scenes_handle_every_event.py` finds every engine
`Scene` subclass, opens it over a running game with the flag on, and sends one real event of
every type in the engine's `event_handlers` through the frame loop: no allowlist
(bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).

But stubs run on *every* occurrence of their event. A joystick thumbstick
drifting slightly generates `JOYAXISMOTION` events continuously, even when
nothing is listening, so `unhandled_event()` must be cheap and quiet after the
first one.

### Example: one frame at 60 FPS

Imagine a player is moving the mouse while a joystick is connected. In a single
frame (~16ms), pygame might deliver these events:

| Event | Source | Has a handler? |
|---|---|---|
| `MOUSEMOTION` | Mouse moved 3px | Yes — scene implements `on_mouse_motion_event` |
| `JOYAXISMOTION` | Joystick thumbstick drift | No — scene doesn't handle joystick |
| `JOYAXISMOTION` | Same thumbstick, new value | No — still unhandled |
| `JOYAXISMOTION` | Same thumbstick, new value | No — still unhandled |

The handled `MOUSEMOTION` flows through the proxy chain and reaches the scene's
real handler.

But the three `JOYAXISMOTION` events hit the **stub**, which calls
`unhandled_event()`.

### One warning per type, then silence

`unhandled_event()` reads the game's options and:

- with `no_unhandled_events` (`--no-unhandled-events`, off by default for players; the test
  harness turns it on for every game a test starts) raises `UnhandledEventError`;
- with `debug_events` (`--debug-events`), logs `Unhandled Event: <name> <event>` at WARNING the first
  time it sees each event type (the set of seen types belongs to the engine context, so a
  second game in the process logs its own), and nothing after;
- otherwise does nothing.

```
Frame 1:  WARNING: Unhandled Event: JoyAxisMotion ...   ← first occurrence, logged
Frame 1:  (type already seen, nothing logged)
Frame 1:  (type already seen, nothing logged)
Frame 2:  (nothing logged)
...
(1 log call total, then 0 per frame)
```

Separately, `GameEngine.process_unimplemented_event` handles events that no
`process_*_event` method dispatched (types with no `event_handlers` entry, or a
handler that returned False): it counts each type in `GameEngine.unhandled_events`
(count, first-seen time, attribute names) and the engine logs that table at
teardown.

### Why HashableEvent

Raw `pygame.event.Event` objects are not hashable, so they cannot be dictionary
keys, set members or `functools.cache` arguments, and they are mutable.
`HashableEvent` is hashable by its content and immutable, and its fields (`pos`,
`button`, `key`, etc.) read as attributes. Events are also serializable:
`to_json()` / `from_json()` (below), pickling, structured logging. Raw
`pygame.event.Event` objects support none of these.

The synthesized events — drag, drop, chord, focus — carry their extra context as
extra handler arguments, never by changing the event: the mouse drag handler
receives both the current `MOUSEMOTION` event *and* the `MOUSEBUTTONDOWN` trigger
that started the drag, and the keyboard chord handlers receive the held keys'
`KEYDOWN` events as `keys: tuple[KeyEvent, ...]`.

### Typed event classes

`HashableEvent(type, **fields)` builds the class its type maps to in
`EVENT_CLASSES` (`src/glitchygames/events/base.py`, exported by `glitchygames.events`),
so a `MOUSEMOTION` is a `MouseMotionEvent` however it was built (the engine's
dispatch, `HashableEvent.from_pygame(pygame_event)`, tests, games). The classes only
declare the fields pygame-ce gives their types, for the type checker; they store,
hash, compare, pickle and serialize exactly as `HashableEvent`. Equality is by type
and fields, never by Python class. Custom and field-less types (`QUIT`, `MENUEVENT`,
`USEREVENT`, the `APP_*` events) stay `HashableEvent`, whose undeclared fields read
as `Any`.

| Class | Types | Fields |
| --- | --- | --- |
| `KeyEvent` | `KEYDOWN`, `KEYUP` | `key`, `mod`, `scancode`, `unicode`, `window` |
| `MouseMotionEvent` | `MOUSEMOTION` | `pos`, `rel`, `buttons`, `touch`, `window` |
| `MouseButtonEvent` | `MOUSEBUTTONDOWN`, `MOUSEBUTTONUP` | `pos`, `button`, `touch`, `window` |
| `MouseWheelEvent` | `MOUSEWHEEL` | `x`, `y`, `flipped`, `precise_x`, `precise_y`, `touch`, `window` |
| `TextInputEvent`, `TextEditingEvent` | `TEXTINPUT`, `TEXTEDITING` | `text` (`start`, `length`), `window` |
| `JoyAxisEvent`, `JoyBallEvent`, `JoyHatEvent`, `JoyButtonEvent` | `JOY*MOTION`, `JOYBUTTON*` | `instance_id` and `axis`/`value`, `ball`/`rel`, `hat`/`value`, `button` |
| `JoyDeviceAddedEvent`, `JoyDeviceRemovedEvent` | `JOYDEVICEADDED`, `JOYDEVICEREMOVED` | `device_index`, `guid` / `instance_id` |
| `ControllerAxisEvent`, `ControllerButtonEvent` | `CONTROLLERAXISMOTION`, `CONTROLLERBUTTON*` | `instance_id`, `axis`/`value`, `button` |
| `ControllerDeviceAddedEvent`, `ControllerDeviceEvent` | `CONTROLLERDEVICEADDED`, `CONTROLLERDEVICEREMOVED`/`REMAPPED` | `device_index`, `guid` / `instance_id` |
| `ControllerTouchpadEvent` | `CONTROLLERTOUCHPAD*` | `instance_id`, `touch_id`, `finger_id`, `x`, `y`, `pressure` |
| `TouchFingerEvent`, `MultiGestureEvent` | `FINGER*`, `MULTIGESTURE` | `touch_id`, `finger_id`, `x`, `y`, `dx`, `dy`, `pressure` / `rotated`, `pinched`, `num_fingers` |
| `WindowEvent`, `WindowGeometryEvent`, `WindowDisplayChangedEvent` | `WINDOW*` | `window` (`x`, `y` for moved/resized/size changed; `display_index`) |
| `DropEvent`, `DropFileEvent`, `DropTextEvent` | `DROP*` | `window` (`file`, `text`) |
| `AudioDeviceEvent`, `MidiEvent` | `AUDIODEVICE*`, `MIDIIN`/`MIDIOUT` | `which`, `iscapture` / `status`, `data1`-`data3`, `timestamp`, `vice_id` |
| `ActiveEvent`, `VideoResizeEvent` | `ACTIVEEVENT`, `VIDEORESIZE` | `gain`, `state` / `size`, `w`, `h` |
| `FpsEvent`, `GameEvent` | `FPSEVENT`, `GAMEEVENT` | `fps` / `subtype` (plus the game's own fields) |

Handlers name their class (`def on_mouse_motion_event(self, event: MouseMotionEvent)`),
so `event.pos` is a `tuple[int, int]` to the type checker. A game's own subclass of a
type's class (or of `HashableEvent` for a custom type) is kept; a class called with
another family's type raises `ValueError`.

### Immutability and the cached hash

An event never changes after construction. Item and attribute assignment, deletion,
`update`, `clear`, `pop`, `popitem`, `setdefault` and `|=` raise `TypeError`;
`event.with_fields(**changes)` (or `event | changes`) returns a changed copy of the
same class (its type cannot change). `event.dict` is a read-only view. The hash is
computed on the first `hash(event)` and kept in a slot outside the fields, so it never
shows in iteration, `len()`, `dict(event)`, the pickled state or `to_json()`; a pickled
or `with_fields` copy computes its own. Field values should be immutable too: a list
inside a game event is hashed by its contents once.

### JSON

`event.to_json()` returns `{"type": <number>, "attributes": {...}}`, the attributes
encoded as a recording encodes an event's (`glitchygames.recording.json_safe_value`:
tuples as lists; lists, dicts, bytes and non-finite floats tagged), except that a
window is written as `None`, as a replay serves it. `HashableEvent.from_json(record)`
reverses it, and also reads a recording's event records (a recorded window reference
becomes `None`). Recordings themselves still store the raw pygame events
(`recording.event_to_record`); their format is unchanged.

```mermaid
flowchart LR
    subgraph PygameEvent["pygame.event.Event"]
        TYPE["type: int"]
        DICT["dict: standard pygame fields"]
    end

    subgraph HE["HashableEvent #40;UserDict#41;"]
        H_TYPE["type: int"]
        H_DICT["a copy of the fields"]
        H_HASH["__hash__#40;#41; — by content, cached"]
        H_ATTR["immutable; typed per-type class"]
    end

    PygameEvent -->|"HashableEvent.from_pygame#40;#41;"| HE
```

## Mouse Event Synthesis

The `MouseEventManager`'s proxy (`src/glitchygames/events/mouse.py`) synthesizes
button-specific and drag/drop events from primitive pygame mouse events.
Button-specific variants are generated for the left, middle and right buttons
(and scroll down/up for the old wheel buttons 4 and 5 on button down).

pygame sends each notch of the wheel twice: as a `MOUSEWHEEL` (`on_mouse_wheel_event`), and as a press
and release of button 4 (up) or 5 (down). By default a scene gets both, so a notch is also a click to
every handler that takes any button (but over a sprite that takes the wheel: see below). A scene with `WHEEL_NOTCHES_ARE_CLICKS = False` gets the
`MOUSEWHEEL` alone: the mouse manager drops the press and release before any handler
(`on_mouse_scroll_up_event` and `on_mouse_scroll_down_event` included), so a notch ends no drag and
takes no focus. Bitmappy's editor and the engine's dialogs (`glitchygames.ui.dialogs`) say so
(bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md).
So a game that opens an engine dialog gets no notch as a click while it is up, and a game's own subclass
of a dialog gets none either, nor a call of its `on_mouse_scroll_*_event`, unless it sets
`WHEEL_NOTCHES_ARE_CLICKS = True`. The release still goes where the press went: a notch that opened the
dialog is let go in the game behind it, at the hand-back, and one pressed in a scene that takes none is
let go nowhere.

**A turn of the wheel belongs to what scrolls under the pointer.** A sprite that scrolls sets
`TAKES_MOUSE_WHEEL = True` (`RootSprite`'s is False; `MultiLineTextBox`'s is True). The mouse manager
gives a `MOUSEWHEEL` to the `on_mouse_wheel_event` of the topmost shown such sprite at the frame's mouse
position (`sprite_taking_the_wheel`), whether or not it has the keyboard focus, and then not to the
scene. Nor does the scene get the same notch's press and release of button 4 or 5, whatever its
`WHEEL_NOTCHES_ARE_CLICKS`: no `on_mouse_button_down_event`, `on_mouse_scroll_up_event` or
`on_mouse_scroll_down_event`, so scrolling one box moves no focus from another being edited. The scene
gets every other turn. So a scene writes nothing for its text boxes to scroll, must not pass the wheel on to
them itself, and its own use of the wheel (a zoom) stops over a box, at the ends of the box's text too.
Sprites that do not scroll are looked through, so a game's own pointer sprite, or a panel drawn over a
box, does not stop the box from scrolling. A panel or popup that must stop it sets `TAKES_MOUSE_WHEEL = True`
and ignores the turn: its `on_mouse_wheel_event` does nothing. A sprite of any kind that sets it with
no `on_mouse_wheel_event` (pygame's own) takes the turn the same way: the mouse manager asks before
calling (`src/glitchygames/sprite_calls.py`), and the scene gets nothing. A notch's owner is decided once, at its
press (`SceneManager._wheel_press_is_nobodys`), by the frame's polled pointer
(`current_input().mouse_position`; a `MOUSEWHEEL` has no position), not the press's own `pos`.
`HeldPresses` notes the answer, and the release goes the same way wherever and in whatever frame it
lands: a scene gets both halves of a notch or neither, and is never left holding button 4 or 5.

```mermaid
sequenceDiagram
    participant PG as pygame
    participant MM as MouseEventProxy
    participant SCENE as Scene

    Note over MM: mouse_state holds the latest event<br/>per button (and per MOUSEMOTION)

    PG->>MM: MOUSEBUTTONDOWN (button=1)
    MM->>MM: mouse_state[1] = event
    MM->>SCENE: on_mouse_button_down_event()
    MM->>SCENE: on_left_mouse_button_down_event()

    PG->>MM: MOUSEMOTION (while button 1 held)
    MM->>SCENE: on_mouse_motion_event()
    MM->>MM: mouse_state[1] is a MOUSEBUTTONDOWN:<br/>drag, mouse_dragging = True
    MM->>SCENE: on_mouse_drag_event(event, trigger)
    MM->>SCENE: on_left_mouse_drag_event(event, trigger)
    Note over SCENE: trigger = the<br/>MOUSEBUTTONDOWN event

    PG->>MM: MOUSEBUTTONUP (button=1)
    MM->>MM: mouse_state[1] = event
    MM->>SCENE: on_left_mouse_button_up_event()
    MM->>SCENE: on_mouse_button_up_event()
    MM->>MM: Was dragging? Yes: mouse_dragging = False
    MM->>SCENE: on_mouse_drop_event(event, trigger=event)
    MM->>SCENE: on_left_mouse_drop_event(event, trigger=event)
    Note over SCENE: the drop's trigger is the<br/>MOUSEBUTTONUP itself
```

The proxy also passes `MOUSEMOTION` to the topmost sprite under the cursor
(`collided_sprites()`), and `Scene` passes mouse events on to the sprites at the
event's position. Focus follows that topmost sprite: when the sprite under the cursor
changes, the one left gets `on_mouse_unfocus_event(event)` and the one entered
`on_mouse_focus_event(event, current_focus)`, before it gets the motion (the proxy's
`current_focus` and `previous_focus` hold them).

A sprite with no mouse handlers at all, such as a replay's ghost, is not there for the mouse:
`sprites_under_pointer()` (`src/glitchygames/events/mouse.py`), the one hit test of the proxy, of
`Scene.sprites_at_position()` and of the menus, leaves it out, and what is below gets the event and
the focus.

`sprites_under_pointer()` does not loop over the group per event. `src/glitchygames/hit_test_rects.py`
keeps one list of the group's rect objects and asks pygame's C-level `Rect.collidelistall` which
the pointer touches, so a frame of 60 motion events over 1,000 sprites costs about a tenth of what
`pygame.sprite.spritecollide` did (bugs/2026-12-28-the-mouse-hit-test-looped-over-every-sprite-per-event.md).
The answer is the same sprites in the same drawing order. The list is read again when the group's
sprites change (added, removed, moved to another layer: compared on every call) or when any sprite
assigns a new rect object (`RootSprite` and `AnimatedSprite` report it from their `rect` setters;
the count is per engine context). A rect moved in place, as the engine moves a world sprite, needs
no rebuild. A subclass that overrides the `rect` property must call `note_rect_replaced()`; a group
holding a pygame sprite that is not a `RootSprite` falls back to `spritecollide`.

**Every engine path asks a sprite for a method before calling it.** A scene's group may hold any
sprite pygame's groups take: the engine's own (each a `RootSprite`, with every handler and hook), a
replay's ghost, and pygame's own sprites, which have none of them. So the scene's frame
(`update_nested_sprites` on each sprite), the presses, releases, drags and drops, the wheel, the
focus (`on_focus_lost`), key capture and the debug overlay (`debug_draw`) all call through one
helper, `call_sprite_handler()` (or `sprite_method()`, for a caller that must know first), in
`src/glitchygames/sprite_calls.py`: a sprite without the method is passed over, and one with only
some handlers gets only the calls it has (the owner, 2026-12-19:
bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md). The menus ask by
type instead: they look only at the `MenuItem`s under the pointer. `tests/test_sprite_calls_ask_first.py`
fails an engine module that calls one of those methods on a sprite without asking.

## Keyboard Chord Detection

The `KeyboardEventManager` tracks all currently pressed keys and emits
chord events, enabling multi-key shortcut detection.

```mermaid
sequenceDiagram
    participant PG as pygame
    participant KM as KeyboardEventManager
    participant SCENE as Scene

    Note over KM: keys dict holds each key's<br/>latest event, by key code

    PG->>KM: KEYDOWN (key=LCTRL)
    KM->>KM: keys[LCTRL] = event
    KM->>SCENE: on_key_down_event(event)
    KM->>SCENE: on_key_chord_down_event(event, (LCTRL down,))

    PG->>KM: KEYDOWN (key=Z)
    KM->>KM: keys[Z] = event
    KM->>SCENE: on_key_down_event(event)
    KM->>SCENE: on_key_chord_down_event(event, (LCTRL down, Z down))
    Note over SCENE: Scene detects Ctrl+Z chord

    PG->>KM: KEYUP (key=Z)
    KM->>KM: keys[Z] = event (no longer down)
    KM->>SCENE: on_key_up_event(event)
    KM->>SCENE: on_key_chord_up_event(event, (LCTRL down,))

    PG->>KM: KEYUP (key=LCTRL)
    KM->>KM: keys[LCTRL] = event (no longer down)
    KM->>SCENE: on_key_up_event(event)
    KM->>SCENE: on_key_chord_up_event(event, ())
```

## A sprite removed during a dispatch gets no more of that event

A press, drag, drop or control event is handed to a list of sprites (or handlers) made when the
event began, one after another. A handler may remove a later one from the scene (a click that
closes a dialog removes the dialog's buttons). The rule, the same as for collision callbacks
(the owner, 2026-12-28, "removed means skipped"):

- A sprite that was in the scene's group when the event began and is not when its turn comes is
  skipped: it gets none of the rest of that event.
- One removed and added back before its turn is in the group when reached, so it is handed the
  event.
- One added during the event is not in the list, so it waits for the next event.
- A sprite that was not in the group at the start (handed the event by a game's own override) is
  handed it, as before.

`glitchygames.sprite_calls.skipping_removed` is the one walk; `Scene.sprites_not_removed` applies
it to the scene's sprites (`hand_press_to_sprites`, every drag and drop handler, the focus loss in
`_unfocus_sprites`, Bitmappy's own sprite loops); `ui/menus.py`'s loops over the sprites under the
pointer use `skipping_removed_from_group`, and `SceneManager.record_control_event` uses `skipping_removed` for the control event handlers. A release
already asked each sprite as it was reached (`hand_release_to_pressed_sprites`).

The per-frame tick is the same rule (the owner, 2026-12-28): `Scene.tick_sprites(dt=...)` is the one
walk of a scene's group calling `dt_tick` (a snapshot of the group, each sprite checked against the group's `spritedict` as it is reached). A sprite an earlier
sprite's tick removed (a ball that breaks a brick) gets no tick that frame; one removed and added
back is ticked; one added by a tick waits for the next frame. PaddleSlap, Brave Adventurer and
Clockwork Keep call it.

`Scene.update`'s first pass, `update_nested_sprites` on each sprite, is the same rule (the owner,
2026-12-28): a sprite an earlier sprite's hook removed from the group gets no call that frame (it
was called anyway before). It is `SpriteHandlerPlans.call_on_each_present` too
(bugs/2026-12-28-scene-update-asked-every-sprite-every-frame.md).

The presence question for a group is `glitchygames.sprite_calls.membership_check(group)`: a pygame
group's own `spritedict.__contains__` (half the cost of `sprite in group`, which runs `has()` in
Python for every sprite), `in` for any other container. A walk over a group that is not the
engine's uses it (measured in bugs/2026-12-28-a-sprite-removed-in-a-dispatch-still-got-the-event.md).

The engine's own group, `glitchygames.sprite_calls.RemovalNotingGroup` (a `LayeredDirty`, what a
`Scene` makes when it is given none, and what the games' and demos' scenes make), notes who left and
who joined while a walk is open: every pygame removal (`kill()`, `remove()`, `empty()`) goes through
`remove_internal` and every addition through `add_internal`. A walk over it
(`SpriteHandlerPlans.call_on_each_present`, behind `tick_sprites`, and
`skipping_removed_from_group`, behind the dispatch walks) asks no membership question per sprite
until something has left or joined, and then asks as before, so the three rules above hold exactly.
A group a game hands a scene that is not this class is still asked per sprite
(bugs/2026-12-28-removal-hook-marks-who-left-during-a-walk.md).

`tick_sprites` and `Scene.update` (its nested-sprites pass, and its animated-or-not check, read from
the plans' per-class table) ask what a sprite's class needs once per class, not each sprite
each frame: `SpriteHandlerPlans` (`sprite_calls.py`, one per scene). `tick_sprites` is
`SpriteHandlerPlans.call_on_each_present`, the walk and the ask-first rule in one place; a class
that defines `dt_tick` is called with no per-sprite lookup by name
(bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md). The lighting step decides the same
way whether a sprite's class is an `AnimatedSprite`.

## A press takes the keyboard focus

A sprite with `is_active` True has the keyboard focus: the keys go to it. Mouse focus, above, is
another thing. **A press of any mouse button, the wheel's included, takes the focus from every
sprite of the scene that is not under it**, whatever else is under it, so the keys go to what the
player pressed last. (In a scene with `WHEEL_NOTCHES_ARE_CLICKS = False` the wheel presses nothing.)

- `Scene.on_mouse_button_down_event` does it before any sprite gets the press: it sets `is_active`
  to False, then calls the sprite's `on_focus_lost()` if it has one. A sprite under the press
  takes the focus itself, in its own press handler.
- It happens once for a press. The mouse manager calls the generic handler, then the button's own,
  with the same event, so a button whose generic handler gives a text box the focus keeps it. A
  scene that overrides `on_mouse_button_down_event` and does not call `super()` gets it in
  `Scene.on_left_mouse_button_down_event` instead.
- A widget with something to commit declares `on_focus_lost`. `TextSprite` calls the `on_leave` it
  was given, where a slider's value box commits the typed value, so it works in any scene;
  `MultiLineTextBox` and `InputBox` end their editing. It is a callback and not a subclass for the
  recordings' sake: see `TextSprite`. Never rely on a scene's own press handler to ask who was
  editing: by then nobody is.
- A press in the box being edited keeps what was typed.
- A text box that is only part of a sprite gives the sprite the focus while it is open, and the
  sprite takes a press on itself but off the box as a press elsewhere, in its own
  `on_mouse_button_down_event` (Bitmappy's film strip, whose rename box is the name drawn on it:
  `FilmStripSprite`).

**A key's release goes to the sprite that took its press (key capture).** `Scene.on_key_down_event`
hands a press to the first sprite with `is_active` and notes it, and `Scene.on_key_up_event` hands
the release to that sprite (`Scene.hand_key_release_to_pressed_sprite`), as the mouse's pointer
capture does, whether or not it still has the focus
(bugs/2026-12-18-a-bare-input-box-takes-no-click-and-no-key-release.md):

- The key's repeats go to that sprite too, focused or not: SDL's repeat is no new press
  (`SceneManager.is_key_repeat`, from `HeldPresses`), so a held Esc that ended a text box's typing
  never reaches the scene's own key actions (`_handle_scene_key_events`), and the scene never
  records it as its own press, so its release never quits. A new press of the key ends any capture
  left over (one whose release a scene's own `on_key_up_event` took without the base's). A window
  that loses the focus may never get the release of a key held then, so `HeldPresses` forgets the
  keys held at `WINDOWFOCUSLOST`: the key's next press is a new one, which goes to the sprite
  focused then (and, with nothing focused, may quit).
- A sprite that took the press but has no release handler (pygame's own sprite with only
  `on_key_down_event`) is passed over at the release, which then goes to no sprite
  (`src/glitchygames/sprite_calls.py`).
- A press that ends the focus (Esc in a `MultiLineTextBox`) still hands its release to the box,
  and an `InputBox` lets go of the focus on a Tab or Esc release, so either works straight on a
  plain scene with no owner forwarding keys.
- A sprite that has the focus at the release but did not take the press gets nothing from it.
- A sprite removed before the release gets none; a release whose press no focused sprite took
  goes to no sprite. Each release goes once. The capture holds its sprite weakly, so a killed sprite
  is not kept alive by a held key.
- A scene left for good forgets its captures (`Scene.forget_key_captures`, at its cleanup). One
  waiting behind a takeover keeps them, so a release kept while a pause screen was up reaches the
  sprite that took its press (unlike a kept mouse release: a key has no position that belonged to
  the takeover's screen).
- A scene that overrides `on_key_down_event` and hands keys out itself (the dialog scenes, the
  text-input demo) notes no capture, and handles the release in its own `on_key_up_event`.

**A key pressed while a sprite has the focus never quits.** Esc and Q quit on their release, and
only if `Scene.record_key_press` noted the press. It does not while `Scene.has_keyboard_focus()` is
True, nor for a repeat of a key already down, so the Esc that ends the typing is the box's alone
(also when the game's key repeat repeats it after the box let go of the focus), and the next press
quits. The same goes for
a menu item while the mouse button is held on it. A scene that takes keys in something that is no
sprite with `is_active` overrides `has_keyboard_focus`.

**One Esc asks to quit at most once.** A scene that acts on Esc's press (the pause and game-over
screens quit on it; Drawing Fire's Esc is a seat's Back) takes the release as its own: its
`on_key_up_event` calls `Scene.consume_key_release(key=...)` for that key instead of the base
handler. `consume_key_release` forgets the press `record_key_press` noted (the base handler forgets
each release's press through it too), and the base handler's quit never runs for that release
(bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md). Skipping the base
handler also skips its key capture: a scene whose press of that key reached a sprite that captured
it must still hand the release to that sprite (`hand_key_release_to_pressed_sprite`). Every built-in
scene's count is checked in `tests/scenes/builtin_scenes/test_pause_screen.py`, and every game
scene with its own key handler in its member's tests
(`tests/test_every_escape_handling_scene_is_checked.py`).

## A widget restores what it changes

SDL's key repeat and text input are one setting per process, and a game may set its own
(`set_key_repeat(delay=350)`, `set_text_input(active=True)`). A widget that takes the focus needs
its own while it has it, and the game must have exactly what it had when the widget loses it. The
rule for every widget and scene: **what it changes in the process it puts back**, on every path
that ends its use of it (a click outside, Escape, a submit, `deactivate()`, a scene's `cleanup()`
or hand-back, a quit).

`src/glitchygames/ui/input_settings.py` is the one place for it, modeled on `EventTypeBlock`
(`replay/input_blocking.py`):

- `gain_input_focus(holder=self, delay=..., text_input=...)` records the game's key repeat and
  text input when the first widget takes the focus, then applies the widget's. Gaining twice
  records once.
- `release_input_focus(holder=self)` restores what was recorded when the last holder releases
  (a click that moves the focus from one box to another reaches the two in either order); a
  release without a gain changes nothing. A holder that is garbage collected while holding is
  dropped and the game's settings restored at the next call.
- pygame-ce 2.5.8 has no text input getter, so the state is tracked: every start and stop goes
  through `set_text_input`, and the engine calls `set_text_input(active=True)` as it sets up the
  display, because SDL2 starts with text input **on** (measured with `SDL_IsTextInputActive` on
  SDL 2.32.10, the dummy and cocoa drivers). That call follows SDL's own default; a platform with an on-screen keyboard (a phone or tablet
  build) needs a look before it is targeted, because text input on is what raises the keyboard. A game that calls `pygame.key.start_text_input`
  itself is invisible to the tracking; it calls `set_text_input` instead
  (`tests/test_key_repeat_source_guard.py` fails a direct call in `src/`).
- While several widgets hold the focus, SDL has the settings of the one that gained last (the
  earlier one's again when it releases); a game's own `set_key_repeat` or `set_text_input` while
  one holds changes what the game gets back, not what the widget has. A widget collected while
  holding is dropped at the next call (a finalizer would call pygame from the garbage collector).
- An inner context (an Arcade tile) does not own SDL's keyboard settings: every call does
  nothing there, as `set_event_types_allowed` does for SDL's blocked event types.
- A scene that opens a widget with a box releases the focus in `cleanup()` and when it hands
  back (`ui/dialogs.py`). `Scene.on_takeover_begins()` tells a scene, once, as it starts to wait
  behind a takeover, however that began (Bitmappy shows the mouse cursor its canvas hid).

The harness's leaked-state guard (`tests/leaked_state_guard.py`) fails a test that leaves key
repeat or text input changed (text input read from SDL itself where the library can be asked) or
a widget still holding the focus, naming it. A test class that opens such widgets and ends with
them focused asks for the `widgets_let_go_of_the_focus` fixture (`src/glitchygames/testing/input_focus.py`),
which has each deactivate as a scene's cleanup would, and fails a widget still held after its own
scene's `cleanup()` ran. It also fails a widget that took the focus after the scene manager had
cleaned its scene up (recorded in `Scene.input_focus_holds_at_cleanup`; None again once the manager
sets the scene up or pauses it): a game does not clean that scene up again, so the next scene
would keep the widget's settings. The text input probe (`tests/sdl_text_input_probe.py`) finds the
SDL library the process loaded (`/proc/self/maps` on Linux, dyld's images on macOS, the wheel's folders
otherwise) and fails when it cannot; only `GLITCHYGAMES_SDL_PROBE_UNAVAILABLE`, set to a reason, skips. Record: `bugs/2026-12-13-input-box-leaves-key-repeat-on.md`.

## Controller State Machine

The `ControllerEventManager` maintains per-controller state via inner proxy
objects. Each physical controller gets its own proxy identified by `instance_id`.

```mermaid
flowchart TD
    subgraph ControllerEventManager["ControllerEventManager (one per engine context)"]
        CONTROLLERS["controllers dict\ninstance_id -> ControllerEventProxy"]
    end

    subgraph Proxy0["ControllerEventProxy 0"]
        AXES0["_axes: list of 6 ints\nleft_x, left_y, right_x,\nright_y, left_trigger, right_trigger"]
        BUTTONS0["_buttons: list of 15+ bools\nA, B, X, Y, DPAD,\nshoulders, sticks, guide"]
        META0["_name, _id, _instance_id\n_mapping, _attached"]
    end

    subgraph Proxy1["ControllerEventProxy 1"]
        AXES1["_axes: list of 6 ints"]
        BUTTONS1["_buttons: list of 15+ bools"]
        META1["_name, _id, _instance_id"]
    end

    CONTROLLERS -->|"instance_id=0"| Proxy0
    CONTROLLERS -->|"instance_id=1"| Proxy1

    subgraph Dispatch["Event Dispatch"]
        EVENT["CONTROLLERBUTTONDOWN\ninstance_id=0"]
        ROUTE{"Route by\ninstance_id"}
    end

    EVENT --> ROUTE
    ROUTE -->|"0"| Proxy0
    ROUTE -->|"1"| Proxy1
```

## Complete Event Category Map

All pygame event types organized by category, showing the mapping from SDL event
to GlitchyGames handler method. Each diagram shows SDL events on the left and the
`on_*_event()` handlers they produce on the right. Synthesized events (dashed
borders) are derived from primitive SDL events by the event managers.

The `event` parameter in every handler is a `HashableEvent` wrapping the original
SDL event, as its type's class (`KeyEvent`, `MouseMotionEvent`, ...; see Typed event
classes) — the same fields shown in the left box (e.g., `pos`, `button`, `key`)
are accessible as `event.pos`, `event.button`, `event.key`, etc. Synthesized
handlers may receive additional arguments beyond the event (noted in their
signatures).

### AudioEvents → AudioEventStubs

??? note "Its 2 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        A1["AUDIODEVICEADDED"] --> AH1["on_audio_device_added_event"]
        click A1 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_audio_device_added_event(
        event: HashableEvent(AUDIODEVICEADDED {
            'which': ...,
            'iscapture': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        A2["AUDIODEVICEREMOVED"] --> AH2["on_audio_device_removed_event"]
        click A2 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_audio_device_removed_event(
        event: HashableEvent(AUDIODEVICEREMOVED {
            'which': ...,
            'iscapture': ...,
        })
    ):
        ...
    ```

### ControllerEvents → ControllerEventStubs

??? note "Its 10 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        C1["CONTROLLERAXISMOTION"] --> CH1["on_controller_axis_motion_event"]
        click C1 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_axis_motion_event(
        event: HashableEvent(CONTROLLERAXISMOTION {
            'instance_id': ...,
            'axis': ...,
            'value': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C2["CONTROLLERBUTTONDOWN"] --> CH2["on_controller_button_down_event"]
        click C2 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_button_down_event(
        event: HashableEvent(CONTROLLERBUTTONDOWN {
            'instance_id': ...,
            'button': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C3["CONTROLLERBUTTONUP"] --> CH3["on_controller_button_up_event"]
        click C3 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_button_up_event(
        event: HashableEvent(CONTROLLERBUTTONUP {
            'instance_id': ...,
            'button': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C4["CONTROLLERDEVICEADDED"] --> CH4["on_controller_device_added_event"]
        click C4 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_device_added_event(
        event: HashableEvent(CONTROLLERDEVICEADDED {
            'device_index': ...,
            'guid': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C5["CONTROLLERDEVICEREMAPPED"] --> CH5["on_controller_device_remapped_event"]
        click C5 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_device_remapped_event(
        event: HashableEvent(CONTROLLERDEVICEREMAPPED {
            'instance_id': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C6["CONTROLLERDEVICEREMOVED"] --> CH6["on_controller_device_removed_event"]
        click C6 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_device_removed_event(
        event: HashableEvent(CONTROLLERDEVICEREMOVED {
            'instance_id': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C7["CONTROLLERTOUCHPADDOWN"] --> CH7["on_controller_touchpad_down_event"]
        click C7 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_touchpad_down_event(
        event: HashableEvent(CONTROLLERTOUCHPADDOWN {
            'instance_id': ...,
            'touch_id': ...,
            'finger_id': ...,
            'x': ...,
            'y': ...,
            'pressure': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C8["CONTROLLERTOUCHPADMOTION"] --> CH8["on_controller_touchpad_motion_event"]
        click C8 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_touchpad_motion_event(
        event: HashableEvent(CONTROLLERTOUCHPADMOTION {
            'instance_id': ...,
            'touch_id': ...,
            'finger_id': ...,
            'x': ...,
            'y': ...,
            'pressure': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C9["CONTROLLERTOUCHPADUP"] --> CH9["on_controller_touchpad_up_event"]
        click C9 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_touchpad_up_event(
        event: HashableEvent(CONTROLLERTOUCHPADUP {
            'instance_id': ...,
            'touch_id': ...,
            'finger_id': ...,
            'x': ...,
            'y': ...,
            'pressure': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        C10["CONTROLLERSENSORUPDATE"] --> CH10["on_controller_sensor_update_event"]
        click C10 "https://pyga.me/docs/ref/sdl2_controller.html" _blank
    ```

    ```py
    def on_controller_sensor_update_event(
        event: HashableEvent(CONTROLLERSENSORUPDATE {
            'instance_id': ...,
            'sensor': ...,
            'data': ...,
        })
    ):
        ...
    ```

### KeyboardEvents → KeyboardEventStubs

`KEYMAPCHANGED` (the keyboard layout changed) reaches the scene's `on_keymap_changed_event`
only: it presses and releases nothing, so it is not part of `KeyboardEvents`, the protocol every
sprite carries; `KeyboardEventStubs` and `Scene` define it (`Scene`'s default does nothing). Key
codes (`pygame.K_*`) and key names (`pygame.key.name`) follow the layout, scancodes do not: a
scene that shows key names draws them again there.

??? note "Its 4 sprite handlers and the scene's keymap handler: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        K1["KEYDOWN"] --> KH1["on_key_down_event"]
        click K1 "https://pyga.me/docs/ref/key.html" _blank
    ```

    ```py
    def on_key_down_event(
        event: HashableEvent(KEYDOWN {
            'unicode': ...,
            'key': ...,
            'mod': ...,
            'scancode': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        K2["KEYUP"] --> KH2["on_key_up_event"]
        click K2 "https://pyga.me/docs/ref/key.html" _blank
    ```

    ```py
    def on_key_up_event(
        event: HashableEvent(KEYUP {
            'key': ...,
            'mod': ...,
            'scancode': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        K1["KEYDOWN"] -.->|"tracks pressed keys"| KS1("on_key_chord_down_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click K1 "https://pyga.me/docs/ref/key.html" _blank
    ```

    ```py
    # Synthesized — fired after every KEYDOWN with all currently held keys
    def on_key_chord_down_event(
        event: HashableEvent(KEYDOWN {
            'unicode': ..., 'key': ..., 'mod': ..., 'scancode': ...,
        }),
        keys: tuple[KeyEvent, ...],  # the KEYDOWN events of the keys held, in press order
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        K2["KEYUP"] -.->|"tracks pressed keys"| KS2("on_key_chord_up_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click K2 "https://pyga.me/docs/ref/key.html" _blank
    ```

    ```py
    # Synthesized — fired after every KEYUP with all keys still held down
    def on_key_chord_up_event(
        event: HashableEvent(KEYUP {
            'key': ..., 'mod': ..., 'scancode': ...,
        }),
        keys: tuple[KeyEvent, ...],  # the KEYDOWN events of the keys still held
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        K3["KEYMAPCHANGED"] --> KH3["on_keymap_changed_event"]
        click K3 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    # The scene only (Scene's default does nothing)
    def on_keymap_changed_event(event: HashableEvent(KEYMAPCHANGED {})):
        ...
    ```

### MouseEvents → MouseEventStubs

??? note "Its 22 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        M1["MOUSEMOTION"] --> MH1["on_mouse_motion_event"]
        click M1 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    def on_mouse_motion_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ...,
            'rel': ...,
            'buttons': ...,
            'touch': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M2["MOUSEBUTTONDOWN"] --> MH2["on_mouse_button_down_event"]
        click M2 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    def on_mouse_button_down_event(
        event: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ...,
            'button': ...,
            'touch': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M3["MOUSEBUTTONUP"] --> MH3["on_mouse_button_up_event"]
        click M3 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    def on_mouse_button_up_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ...,
            'button': ...,
            'touch': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M4["MOUSEWHEEL"] --> MH4["on_mouse_wheel_event"]
        click M4 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    def on_mouse_wheel_event(
        event: HashableEvent(MOUSEWHEEL {
            'flipped': ...,
            'x': ...,
            'y': ...,
            'touch': ...,
            'window': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M2["MOUSEBUTTONDOWN"] -.->|"button==1"| MS1("on_left_mouse_button_down_event"):::synthesized
        M2 -.->|"button==2"| MS2("on_middle_mouse_button_down_event"):::synthesized
        M2 -.->|"button==3"| MS3("on_right_mouse_button_down_event"):::synthesized
        M2 -.->|"button==4"| MS4("on_mouse_scroll_up_event"):::synthesized
        M2 -.->|"button==5"| MS5("on_mouse_scroll_down_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click M2 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    # Synthesized — button-specific variants of MOUSEBUTTONDOWN
    def on_left_mouse_button_down_event(
        event: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...

    def on_middle_mouse_button_down_event(
        event: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...

    def on_right_mouse_button_down_event(
        event: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...

    def on_mouse_scroll_down_event(
        event: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...

    def on_mouse_scroll_up_event(
        event: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M3["MOUSEBUTTONUP"] -.->|"button==1"| MS6("on_left_mouse_button_up_event"):::synthesized
        M3 -.->|"button==2"| MS7("on_middle_mouse_button_up_event"):::synthesized
        M3 -.->|"button==3"| MS8("on_right_mouse_button_up_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click M3 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    # Synthesized — button-specific variants of MOUSEBUTTONUP
    def on_left_mouse_button_up_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...

    def on_middle_mouse_button_up_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...

    def on_right_mouse_button_up_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M1["MOUSEMOTION"] -.->|"button held + motion"| MS9a("on_mouse_drag_event"):::synthesized
        M1 -.->|"button held + motion"| MS9("on_left_mouse_drag_event"):::synthesized
        M1 -.->|"button held + motion"| MS9b("on_middle_mouse_drag_event"):::synthesized
        M1 -.->|"button held + motion"| MS9c("on_right_mouse_drag_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click M1 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    # Synthesized — drag events (motion while button held)
    def on_mouse_drag_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ..., 'rel': ..., 'buttons': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        }),  # the original button-down; called first, for any button
    ):
        ...

    def on_left_mouse_drag_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ..., 'rel': ..., 'buttons': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        }),  # the original button-down
    ):
        ...

    def on_middle_mouse_drag_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ..., 'rel': ..., 'buttons': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
    ):
        ...

    def on_right_mouse_drag_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ..., 'rel': ..., 'buttons': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONDOWN {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
    ):
        ...
    ```

    A release after a drag arrives as `on_mouse_drop_event(event, trigger)` and then as the
    released button's drop handler below, both arguments the `MOUSEBUTTONUP` (see Mouse Event
    Synthesis).

    ```mermaid
    flowchart LR
        M3["MOUSEBUTTONUP"] -.->|"released after drag"| MS10a("on_mouse_drop_event"):::synthesized
        M3 -.->|"released after drag"| MS10("on_left_mouse_drop_event"):::synthesized
        M3 -.->|"released after drag"| MS10b("on_middle_mouse_drop_event"):::synthesized
        M3 -.->|"released after drag"| MS10c("on_right_mouse_drop_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click M3 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    # Synthesized — drop events (button released after drag)
    def on_mouse_drop_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),  # the release itself; called first, for any button
    ):
        ...

    def on_left_mouse_drop_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),  # the release itself, as for on_mouse_drop_event
    ):
        ...

    def on_middle_mouse_drop_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
    ):
        ...

    def on_right_mouse_drop_event(
        event: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
        trigger: HashableEvent(MOUSEBUTTONUP {
            'pos': ..., 'button': ..., 'touch': ...,
        }),
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        M1["MOUSEMOTION"] -.->|"sprite collision change"| MS11("on_mouse_focus_event"):::synthesized
        M1 -.->|"sprite collision change"| MS12("on_mouse_unfocus_event"):::synthesized
        classDef synthesized stroke-dasharray: 5 5
        click M1 "https://pyga.me/docs/ref/mouse.html" _blank
    ```

    ```py
    # Synthesized — sprite focus tracking
    def on_mouse_focus_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ..., 'rel': ..., 'buttons': ..., 'touch': ...,
        }),
        entering_focus: object,  # the sprite gaining focus
    ):
        ...

    def on_mouse_unfocus_event(
        event: HashableEvent(MOUSEMOTION {
            'pos': ..., 'rel': ..., 'buttons': ..., 'touch': ...,
        }),
        leaving_focus: object,  # the sprite losing focus
    ):
        ...
    ```

### SDL-only event types

pygame-ce 2.5.8 (SDL 2.32) names only the SDL events it wraps. Any other SDL event it passes
through with its SDL number and no fields, and `pygame.event.event_name` answers `Unknown`. The
engine names such a type itself, once, in `src/glitchygames/events/base.py`
(`SDL_ONLY_EVENT_TYPE_NAMES`, with `event_type_name()` for logs, the unhandled-events table and
recordings) and puts it in the group it belongs to.

| Type | SDL number | Group | What the engine does |
|---|---|---|---|
| `JOYBATTERYUPDATED` (`SDL_JOYBATTERYUPDATED`: a joystick's battery changed) | `0x607` (1543) | `JOYSTICK_EVENTS` | Handled, a no-op: `process_joystick_event` returns before the device filter; no scene handler is called. The engine reads no battery level. |

A real DualSense on macOS posts it twice as the pad is set up. It is recorded like any other
device event (under its name), blocked at SDL during a replay (`REAL_INPUT_EVENT_TYPES`), and
held for the live game while a playback scope runs (`PLAYBACK_HELD_EVENT_TYPES`). A newer
pygame-ce that names it makes `test_every_type_the_engine_names_without_pygame_is_one_pygame_does_not_name`
fail: delete the entry then. SDL types pygame-ce does name but the engine leaves unhandled are
listed with their reasons in `tests/engine/test_game_engine.py`
(`DELIBERATELY_IGNORED_EVENT_TYPES`), and
`test_every_event_type_pygame_names_is_handled_or_deliberately_ignored` fails for any other
named type without a route.

### JoystickEvents → JoystickEventStubs

??? note "Its 7 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        J1["JOYAXISMOTION"] --> JH1["on_joy_axis_motion_event"]
        click J1 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_axis_motion_event(
        event: HashableEvent(JOYAXISMOTION {
            'joy': ...,
            'instance_id': ...,
            'axis': ...,
            'value': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        J2["JOYBUTTONDOWN"] --> JH2["on_joy_button_down_event"]
        click J2 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_button_down_event(
        event: HashableEvent(JOYBUTTONDOWN {
            'joy': ...,
            'instance_id': ...,
            'button': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        J3["JOYBUTTONUP"] --> JH3["on_joy_button_up_event"]
        click J3 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_button_up_event(
        event: HashableEvent(JOYBUTTONUP {
            'joy': ...,
            'instance_id': ...,
            'button': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        J4["JOYHATMOTION"] --> JH4["on_joy_hat_motion_event"]
        click J4 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_hat_motion_event(
        event: HashableEvent(JOYHATMOTION {
            'joy': ...,
            'instance_id': ...,
            'hat': ...,
            'value': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        J5["JOYBALLMOTION"] --> JH5["on_joy_ball_motion_event"]
        click J5 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_ball_motion_event(
        event: HashableEvent(JOYBALLMOTION {
            'joy': ...,
            'instance_id': ...,
            'ball': ...,
            'rel': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        J6["JOYDEVICEADDED"] --> JH6["on_joy_device_added_event"]
        click J6 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_device_added_event(
        event: HashableEvent(JOYDEVICEADDED {
            'device_index': ...,
            'guid': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        J7["JOYDEVICEREMOVED"] --> JH7["on_joy_device_removed_event"]
        click J7 "https://pyga.me/docs/ref/joystick.html" _blank
    ```

    ```py
    def on_joy_device_removed_event(
        event: HashableEvent(JOYDEVICEREMOVED {
            'instance_id': ...,
        })
    ):
        ...
    ```

### WindowEvents → WindowEventStubs

All window events carry `{'window': ...}` (the `pygame.Window`, or `None`; a replay serves
`None`). WINDOWRESIZED, WINDOWMOVED, and WINDOWSIZECHANGED also carry `{'x': ..., 'y': ...}`.
WINDOWDISPLAYCHANGED also carries `{'display_index': ...}`, the display SDL says the window is on
now. `GameEngine.process_window_event` routes the types below; WINDOWICCPROFCHANGED reaches no
handler (it is counted as unhandled). `Scene` handles every one of them itself (a debug log), so
a game overrides only those it needs.

When the window moves to another display (WINDOWDISPLAYCHANGED), the engine re-reads the one
thing it takes from the display that a move can change: the desktop size the window is checked
against (`desktop_size_of_the_window(display_index=...)` in `src/glitchygames/screen_fit.py`; the
"larger than the desktop" WARNING, once per window size and desktop; a display this machine
does not report is not checked). Nothing else follows the display:
frame pacing never reads the refresh rate (`--target-fps` or the scene's `TARGET_FPS`), the
engine reads no DPI or scale, and a `FitScreen` size is resolved once, as the run starts, and is
the run's recorded resolution. A replay serves the recorded event, whose index names the
recording machine's display, so the engine follows the window's display from live events only:
one a recording serves (`--replay-trace`, or a demo or instant replay's playback scope) changes
nothing, and a live move during a scope is held and delivered after it. Any later reaction that
changes what is drawn (fitting the window again, following a refresh rate) needs a recorded
display door first, or replays would differ by machine.

??? note "Its 17 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        W1["WINDOWCLOSE"] --> WH1["on_window_close_event"]
        click W1 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_close_event(event: HashableEvent(WINDOWCLOSE {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W2["WINDOWFOCUSGAINED"] --> WH2["on_window_focus_gained_event"]
        click W2 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_focus_gained_event(event: HashableEvent(WINDOWFOCUSGAINED {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W3["WINDOWFOCUSLOST"] --> WH3["on_window_focus_lost_event"]
        click W3 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_focus_lost_event(event: HashableEvent(WINDOWFOCUSLOST {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W4["WINDOWRESIZED"] --> WH4["on_window_resized_event"]
        click W4 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_resized_event(event: HashableEvent(WINDOWRESIZED {'window': ..., 'x': ..., 'y': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W5["WINDOWMOVED"] --> WH5["on_window_moved_event"]
        click W5 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_moved_event(event: HashableEvent(WINDOWMOVED {'window': ..., 'x': ..., 'y': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W6["WINDOWMINIMIZED"] --> WH6["on_window_minimized_event"]
        click W6 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_minimized_event(event: HashableEvent(WINDOWMINIMIZED {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W7["WINDOWMAXIMIZED"] --> WH7["on_window_maximized_event"]
        click W7 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_maximized_event(event: HashableEvent(WINDOWMAXIMIZED {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W8["WINDOWRESTORED"] --> WH8["on_window_restored_event"]
        click W8 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_restored_event(event: HashableEvent(WINDOWRESTORED {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W9["WINDOWSHOWN"] --> WH9["on_window_shown_event"]
        click W9 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_shown_event(event: HashableEvent(WINDOWSHOWN {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W10["WINDOWHIDDEN"] --> WH10["on_window_hidden_event"]
        click W10 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_hidden_event(event: HashableEvent(WINDOWHIDDEN {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W11["WINDOWEXPOSED"] --> WH11["on_window_exposed_event"]
        click W11 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_exposed_event(event: HashableEvent(WINDOWEXPOSED {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W12["WINDOWENTER"] --> WH12["on_window_enter_event"]
        click W12 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_enter_event(event: HashableEvent(WINDOWENTER {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W13["WINDOWLEAVE"] --> WH13["on_window_leave_event"]
        click W13 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_leave_event(event: HashableEvent(WINDOWLEAVE {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W14["WINDOWSIZECHANGED"] --> WH14["on_window_size_changed_event"]
        click W14 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_size_changed_event(event: HashableEvent(WINDOWSIZECHANGED {'window': ..., 'x': ..., 'y': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W15["WINDOWTAKEFOCUS"] --> WH15["on_window_take_focus_event"]
        click W15 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_take_focus_event(event: HashableEvent(WINDOWTAKEFOCUS {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W16["WINDOWHITTEST"] --> WH16["on_window_hit_test_event"]
        click W16 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_hit_test_event(event: HashableEvent(WINDOWHITTEST {'window': ...})):
        ...
    ```

    ```mermaid
    flowchart LR
        W17["WINDOWDISPLAYCHANGED"] --> WH17["on_window_display_changed_event"]
        click W17 "https://pyga.me/docs/ref/window.html" _blank
    ```

    ```py
    def on_window_display_changed_event(
        event: WindowDisplayChangedEvent(WINDOWDISPLAYCHANGED {
            'display_index': ...,
            'window': ...,
        })
    ):
        ...
    ```

### DropEvents → DropEventStubs

??? note "Its 4 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        D1["DROPBEGIN"] --> DH1["on_drop_begin_event"]
        click D1 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_drop_begin_event(
        event: HashableEvent(DROPBEGIN)
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        D2["DROPFILE"] --> DH2["on_drop_file_event"]
        click D2 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_drop_file_event(
        event: HashableEvent(DROPFILE {
            'file': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        D3["DROPTEXT"] --> DH3["on_drop_text_event"]
        click D3 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_drop_text_event(
        event: HashableEvent(DROPTEXT {
            'text': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        D4["DROPCOMPLETE"] --> DH4["on_drop_complete_event"]
        click D4 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_drop_complete_event(
        event: HashableEvent(DROPCOMPLETE)
    ):
        ...
    ```

### TouchEvents → TouchEventStubs

??? note "Its 3 routed handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        T1["FINGERDOWN"] --> TH1["on_touch_down_event"]
        click T1 "https://pyga.me/docs/ref/touch.html" _blank
    ```

    ```py
    def on_touch_down_event(
        event: HashableEvent(FINGERDOWN {
            'touch_id': ...,
            'finger_id': ...,
            'x': ...,
            'y': ...,
            'dx': ...,
            'dy': ...,
            'pressure': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        T2["FINGERMOTION"] --> TH2["on_touch_motion_event"]
        click T2 "https://pyga.me/docs/ref/touch.html" _blank
    ```

    ```py
    def on_touch_motion_event(
        event: HashableEvent(FINGERMOTION {
            'touch_id': ...,
            'finger_id': ...,
            'x': ...,
            'y': ...,
            'dx': ...,
            'dy': ...,
            'pressure': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        T3["FINGERUP"] --> TH3["on_touch_up_event"]
        click T3 "https://pyga.me/docs/ref/touch.html" _blank
    ```

    ```py
    def on_touch_up_event(
        event: HashableEvent(FINGERUP {
            'touch_id': ...,
            'finger_id': ...,
            'x': ...,
            'y': ...,
            'dx': ...,
            'dy': ...,
            'pressure': ...,
        })
    ):
        ...
    ```

    `TouchEventManager` and the stubs define `on_multi_touch_down_event`,
    `on_multi_touch_motion_event` and `on_multi_touch_up_event`, but
    `GameEngine.process_touch_event` does not route `MULTIGESTURE` today: it is counted
    as unhandled.

    ```mermaid
    flowchart LR
        T4["MULTIGESTURE"] -.->|"not routed"| TH4["on_multi_touch_*_event"]
        click T4 "https://pyga.me/docs/ref/touch.html" _blank
    ```

    ```py
    def on_multi_touch_*_event(
        event: HashableEvent(MULTIGESTURE {
            'touch_id': ...,
            'x': ...,
            'y': ...,
            'pinched': ...,
            'rotated': ...,
            'num_fingers': ...,
        })
    ):
        ...
    ```

### GameEvents → GameEventStubs

??? note "Its 10 always-routed handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        G1["FPSEVENT"] --> GH1["on_fps_event"]
        click G1 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    # Custom USEREVENT+1 — posted by the engine with the measured frame rate
    def on_fps_event(
        event: FpsEvent(FPSEVENT {
            'fps': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G2["GAMEEVENT"] --> GH2["on_game_event"]
        click G2 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    # Custom USEREVENT+2 — a subtype plus the game-defined payload
    def on_game_event(
        event: GameEvent(GAMEEVENT {
            'subtype': ...,
            ...
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G3["MENUEVENT"] --> GH3["on_menu_item_event"]
        click G3 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    # Custom USEREVENT+3 — posted by a clicked MenuItem (src/glitchygames/ui/menus.py)
    def on_menu_item_event(
        event: HashableEvent(MENUEVENT {
            'menu': ...,
            'menu_item': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G4["QUIT"] --> GH4["on_quit_event"]
        click G4 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_quit_event(
        event: HashableEvent(QUIT)
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G5["ACTIVEEVENT"] --> GH5["on_active_event"]
        click G5 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_active_event(
        event: HashableEvent(ACTIVEEVENT {
            'gain': ...,
            'state': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G6["VIDEORESIZE"] --> GH6["on_video_resize_event"]
        click G6 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_video_resize_event(
        event: HashableEvent(VIDEORESIZE {
            'size': ...,
            'w': ...,
            'h': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G7["VIDEOEXPOSE"] --> GH7["on_video_expose_event"]
        click G7 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_video_expose_event(
        event: HashableEvent(VIDEOEXPOSE)
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G8["USEREVENT"] --> GH8["on_user_event"]
        click G8 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_user_event(
        event: HashableEvent(USEREVENT {
            'code': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        G9["CLIPBOARDUPDATE"] --> GH9["on_clipboard_update_event"]
        click G9 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    # Any program's copy, the game's own included; read the clipboard when it is needed
    def on_clipboard_update_event(event: HashableEvent(CLIPBOARDUPDATE {})):
        ...
    ```

    ```mermaid
    flowchart LR
        G10["LOCALECHANGED"] --> GH10["on_locale_changed_event"]
        click G10 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    # The system's preferred locales changed
    def on_locale_changed_event(event: HashableEvent(LOCALECHANGED {})):
        ...
    ```

    `SYSWMEVENT` reaches `on_sys_wm_event` only when the game opts in (see Native window
    messages). `Scene` handles `CLIPBOARDUPDATE` and `LOCALECHANGED` itself (a debug log): they
    arrive whatever the game does, so a game that ignores them never fails, even under
    `--no-unhandled-events`. Neither is blocked at SDL during a replay: live ones are dropped by
    the replay's pump, recorded ones are served. During a demo or instant replay (a playback
    scope), live ones are held and delivered to the live game after it, as `KEYMAPCHANGED` and
    the window events are (`PLAYBACK_HELD_EVENT_TYPES`). `GameEventManager` and the stubs also define
    `on_render_device_reset_event` and `on_render_targets_reset_event`, but
    `GameEngine.process_game_event` does not route the `RENDER_*` types (the engine draws on
    surfaces, not an SDL renderer): they are counted as unhandled. `FontEventStubs` defines
    `on_font_changed_event`, which no event type reaches.

### AppEvents → AppEventStubs

All app lifecycle events carry no parameters.

??? note "Its 6 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        A1["APP_TERMINATING"] --> AH1["on_app_terminating_event"]
        click A1 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_app_terminating_event(event: HashableEvent(APP_TERMINATING)):
        ...
    ```

    ```mermaid
    flowchart LR
        A2["APP_LOWMEMORY"] --> AH2["on_app_low_memory_event"]
        click A2 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_app_low_memory_event(event: HashableEvent(APP_LOWMEMORY)):
        ...
    ```

    ```mermaid
    flowchart LR
        A3["APP_WILLENTERBACKGROUND"] --> AH3["on_app_will_enter_background_event"]
        click A3 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_app_will_enter_background_event(event: HashableEvent(APP_WILLENTERBACKGROUND)):
        ...
    ```

    ```mermaid
    flowchart LR
        A4["APP_DIDENTERBACKGROUND"] --> AH4["on_app_did_enter_background_event"]
        click A4 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_app_did_enter_background_event(event: HashableEvent(APP_DIDENTERBACKGROUND)):
        ...
    ```

    ```mermaid
    flowchart LR
        A5["APP_WILLENTERFOREGROUND"] --> AH5["on_app_will_enter_foreground_event"]
        click A5 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_app_will_enter_foreground_event(event: HashableEvent(APP_WILLENTERFOREGROUND)):
        ...
    ```

    ```mermaid
    flowchart LR
        A6["APP_DIDENTERFOREGROUND"] --> AH6["on_app_did_enter_foreground_event"]
        click A6 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_app_did_enter_foreground_event(event: HashableEvent(APP_DIDENTERFOREGROUND)):
        ...
    ```

### Text Events

`GameEngine.process_text_event` passes `TEXTEDITING` and `TEXTINPUT` to the scene manager,
which hands them to the active scene's handlers below (`Scene`'s log them); text widgets read
`KEYDOWN`'s `unicode` instead.

??? note "Its 2 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        TX1["TEXTEDITING"] --> TXH1["on_text_editing_event"]
        click TX1 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_text_editing_event(
        event: HashableEvent(TEXTEDITING {
            'text': ...,
            'start': ...,
            'length': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        TX2["TEXTINPUT"] --> TXH2["on_text_input_event"]
        click TX2 "https://pyga.me/docs/ref/event.html" _blank
    ```

    ```py
    def on_text_input_event(
        event: HashableEvent(TEXTINPUT {
            'text': ...,
        })
    ):
        ...
    ```

### MidiEvents → MidiEventStubs

`GameEngine.process_midi_event` hands `MIDIIN` to `midi_manager.on_midi_in_event` and `MIDIOUT`
to `on_midi_out_event`. The engine builds that `MidiEventManager` with the scene manager as its
game, and it gives each event to the scene manager itself (not through a port's proxy: a joystick's
proxy keeps its device's state from its events, and a port's has none to keep), which passes any `on_*_event` call
to the active scene. `Scene` has the stubs, so a scene without its own handler gets
`unhandled_event`, which raises under `--no-unhandled-events`
(bugs/2026-11-22-midi-events-skip-the-midi-manager.md: before #300 both types went to
`SceneManager.handle_event()`, which ignores them). The `vice_id` field below is pygame's own
spelling: `pygame.midi.midis2events` builds the events with `vice_id=device_id`, so a message's
`vice_id` is the port id it came in on.

#### MIDI ports

MIDI is off until a port is named, and is wired through the devices door like a joystick
(`src/glitchygames/input/devices.py`, whose module docstring is the contract).

**Naming ports.** `--midi-input NAME` and `--midi-output NAME` (repeatable; see
[Midi Options](argument_system.md#midi-options)) name ports by the name PortMidi lists. The first
port with that name whose direction fits is opened; a name that matches nothing, or a port that
fails to open, is logged (naming it) and skipped, and the run goes on. With no port named,
PortMidi is never initialized and a run is recorded exactly as before.

**What a game receives.** Each opened input port is read once per frame, during the event pump,
and its messages join that frame's batch after SDL's events as `MIDIIN` events (`status`,
`data1`-`data3`, `timestamp` in PortMidi's milliseconds, `vice_id` the port id). A scene gets them
in `on_midi_in_event(event)`, in the frame they were read, in arrival order. A burst larger than
one read arrives whole, up to a cap per port per frame (`MIDI_MESSAGES_PER_PORT_PER_FRAME`, 5120);
the rest comes the next frame.

**What a game sends.** The manager holds a proxy per opened port in `ports`, keyed `(kind, port
id)` (`MIDI_INPUT_KIND` or `MIDI_OUTPUT_KIND`, from `glitchygames.input.devices`), with the port's
`descriptor`. Reach it through `current_engine().midi_manager.ports`, and call an output's own
methods through the proxy (`note_on()`, `note_off()`, `write_short()`, `write()`,
`set_instrument()`, `pitch_bend()`, `write_sys_ex()`). An input has nothing for a game to call: its
port is read by the door alone, for the frame's events, and a game holds a handle whose `poll()`
is False, whose `read()` is empty and whose `close()` closes nothing, live as in a replay (a
message a game read would be missing from its recording). `get_device_info()` is the proxy's own and answers from the
descriptor the port was opened with. A write posts no event (`MIDIOUT` has no producer) and is not
recorded. In a replay, a playback scope or an instant replay the port is a stand-in that accepts
every write and drops it.

**A test with stand-in ports.** Tests have no MIDI hardware: install stand-in doors with the
ports PortMidi would list, queue messages, and run the frame (as
`tests/engine/test_engine_event_system.py` does):

```py
from glitchygames.input.devices import MidiPortInfo
from tests.input.stand_in_devices import install_stand_in_devices

keys = MidiPortInfo(interface='CoreMIDI', name='Keys', is_input=True, is_output=False)
devices = install_stand_in_devices(descriptors=[], midi_ports=[keys])  # port id = position
devices.open_midi_input(port_id=0)
devices.queue_midi_input(port_id=0, messages=[([0x90, 60, 100, 0], 1234)])  # (message, timestamp)
# the next frame's pump delivers one MIDIIN event, status 0x90, data1 60, vice_id 0
```

`devices.fail_midi_input(port_id=0)` makes a port fail as PortMidi's does, and opening a port that
is not there, or that goes the other way, raises `pygame.error` as live does. The stand-in input
follows PortMidi's observed behaviour (its buffer holds 4096 messages; a full one refuses input
until a read reports the overflow, once), so a test of a burst sees what hardware does.

**What is recorded.** The run's options (`midi_input`, `midi_output`: in every new recording, empty
when no port was named), every enumeration and open
answer (failures included), a descriptor of each opened port (`midi_ports` in the header,
`midi_ports_opened` on a frame) and the `MIDIIN` events as ordinary pumped events with their
PortMidi timestamps. See [Recording](gameplay_replay.md#recording-record-trace-path). A replay
takes the recording's port names, never its own command line's, answers from the recording and
never touches MIDI hardware; its input ports have nothing to read, and the recorded events are
served by the event door.

**Limitations.**

- Ports are the ones present at start: PortMidi lists them once and pygame posts no MIDI device
  events, so there is no hot-plugging, and on macOS an unplugged port raises nothing, it just
  falls silent.
- A port is opened once per registry (one engine context's live doors), not once per process.
  Two live contexts naming one port is not supported; an inner game is always a replay today.
- A full PortMidi buffer loses input (the messages that did not fit, and up to 63 the overflowing
  read had already taken): the overflow is logged once per burst and the port goes on. A port
  whose read fails any other way is dropped for the rest of the run.
- pygame-ce 2.5.8's `close()` does not close a PortMidi port, so ports end at the engine's
  teardown, which closes them and quits PortMidi.
- MIDI output is not in an output record (none exists yet), and a note still sounding when a
  playback scope starts keeps sounding until the live game lets it go.
- No browser MIDI: pygame's WebAssembly builds have no PortMidi, so the door answers "no
  ports".
- During an in-game playback scope the player's MIDI input is sorted by its message: a note
  played is a press, which ends the scope only where that scope exits on input; releases and each control's latest message are held and handed to the live
  game after the scope; parameter data (controllers 6, 38, 96-101) set during it is lost
  ([In-game playback](gameplay_replay.md#in-game-playback)).

Plans: `plans/2026-11-24-midi-devices.md`; what is deferred is in `plans/future-work.md`.

??? note "Its 2 handlers: each diagram, then the handler's signature"
    ```mermaid
    flowchart LR
        MI1["MIDIIN"] --> MIH1["on_midi_in_event"]
        click MI1 "https://pyga.me/docs/ref/midi.html" _blank
    ```

    ```py
    def on_midi_in_event(
        event: MidiEvent(MIDIIN {
            'status': ...,
            'data1': ...,
            'data2': ...,
            'data3': ...,
            'timestamp': ...,
            'vice_id': ...,
        })
    ):
        ...
    ```

    ```mermaid
    flowchart LR
        MI2["MIDIOUT"] --> MIH2["on_midi_out_event"]
        click MI2 "https://pyga.me/docs/ref/midi.html" _blank
    ```

    ```py
    def on_midi_out_event(
        event: MidiEvent(MIDIOUT {
            'status': ...,
            'data1': ...,
            'data2': ...,
            'data3': ...,
            'timestamp': ...,
            'vice_id': ...,
        })
    ):
        ...
    ```

## Joystick vs Controller: Two Input Subsystems

GlitchyGames supports two distinct SDL input subsystems for gamepads:
**Joystick** (low-level) and **Controller** (high-level). They coexist because
they serve different needs, and some devices only work with one or the other.

### Why two subsystems?

| | Joystick (`pygame.joystick`) | Controller (`pygame._sdl2.controller`) |
|---|---|---|
| **Abstraction level** | Raw hardware — axes, buttons, hats, balls are numbered | Semantic — A/B/X/Y, D-pad, triggers, thumbsticks by name |
| **Device support** | Everything SDL recognizes as a joystick | Only devices with an SDL GameController mapping |
| **Button/axis identity** | Button 0, Axis 2 (meaning varies by device) | `CONTROLLER_BUTTON_A`, `CONTROLLER_AXIS_LEFTX` (consistent) |
| **Mapping** | None — raw hardware indices | SDL's built-in GameController DB maps hardware to semantic names |
| **Hotplug ID** | `device_index` (unstable) + `instance_id` (stable) | the same: added by `device_index`, everything after by `instance_id` |
| **Touchpad support** | No | Yes (CONTROLLERTOUCHPAD* events) |
| **Remapping events** | No | Yes (CONTROLLERDEVICEREMAPPED) |

A mapped gamepad is one SDL device read on both: the joystick layer and the controller layer,
with one instance id, and SDL sends every press on both (`JOYBUTTONDOWN` and
`CONTROLLERBUTTONDOWN`). The engine runs both managers and hands each press to the game once
(below).

### One device, one event layer

`InputDevices` (`src/glitchygames/input/input_devices.py`, whose docstring holds the rules) is the
engine's list of the devices a game sees, by instance id: `GameEngine.input_devices`, or
`self.input_devices` in a scene. Each `InputDevice` has the devices door's `descriptor` (name,
GUID, device index, instance id, counts), a `joystick` layer (always) and a `controller` layer
(a mapped pad only); both read the frame's input snapshot, so polling either always works and
replays exactly. `event_layer` is the layer whose events reach `on_*_event` handlers: the
controller layer when the device has one, else the joystick layer. The engine drops the other
layer's input events (handled, never unhandled), so a mapped pad's press arrives once, as
`on_controller_button_down_event`, and any other device's as `on_joy_button_down_event`.
Device events (added, removed, remapped) always pass; a scene is also told of each device with
`on_input_device_added(device=...)` / `on_input_device_removed(device=...)` once the registry
has it (a mapped pad, which arrives and leaves on both layers, once each way).

`--input-mode` filters what the game sees: `auto` (the default) every device as above,
`joystick` every device on its joystick layer only (SDL blocks controller events, and the engine makes no `ControllerEventManager`), `controller`
mapped pads only (other devices are hidden and their events dropped). `ActionMap` binds the
same families: `auto` binds a `controller_button` to both. The joystick demo
(`src/demos/joystick-demo/src/joystick_demo/__init__.py`) lists every device with its event layer's live
inputs.

```py
for device in self.input_devices:
    layer = device.controller if device.controller is not None else device.joystick
    print(device.name, layer.axes, layer.buttons)
```

!!! warning "Disabling joystick events disables controller events"
    SDL's GameController API is built on top of the joystick subsystem. If you
    call `pygame.event.set_blocked()` on joystick event types (`JOYAXISMOTION`,
    `JOYBUTTONDOWN`, etc.), SDL will also stop delivering the corresponding
    controller events (`CONTROLLERAXISMOTION`, `CONTROLLERBUTTONDOWN`, etc.).
    If you need controllers but not raw joysticks, leave the joystick events
    unblocked: the engine already drops a mapped pad's joystick-layer input events
    (One device, one event layer, above).

### JoystickEventManager architecture

Unlike other event managers, `JoystickEventManager` manages **multiple proxy
objects** — one per connected joystick. The outer manager is still one shared instance per engine context,
but it maintains a `self.joysticks` dict keyed by `instance_id`, and routes each
event to the correct proxy based on the event's joystick identity.

This is necessary because:

1. **Multiple devices**: There can be 1–N joysticks connected simultaneously.
   Other managers (Mouse, Keyboard) handle a single global device.
2. **Per-device state**: Each joystick has its own axis values, button states,
   hat positions, and trackball deltas. These must be tracked independently.
3. **ID instability**: SDL's `device_index` can change when devices are
   added/removed. The manager uses `instance_id` (stable for the lifetime of
   a connection) as the dict key instead.

#### Cached properties

The proxy reads several joystick properties once, at init (some hardware answers
metadata queries slowly):

- `_name` — joystick name string
- `_guid` — hardware GUID
- `_init` — initialization status
- `_power_level` — battery level (if supported)
- `_numaxes`, `_numballs`, `_numbuttons`, `_numhats` — capability counts

The proxy exposes `get_name()`, `get_numaxes()`, etc., matching the
`pygame.joystick.Joystick` API. `get_name()` asks the joystick first and returns
the cached `_name` only when that fails; the others return the cached values.

#### Event routing

```mermaid
flowchart TD
    EVT["SDL Joystick Event\n(JOYAXISMOTION, etc.)"] --> MGR["JoystickEventManager\n(one per engine context)"]
    MGR --> RESOLVE{"Resolve joystick\ninstance_id from event"}
    RESOLVE -->|"event.instance_id\nor fallback event.joy"| LOOKUP["self.joysticks[instance_id]"]
    LOOKUP --> PROXY["JoystickEventProxy #N"]
    PROXY --> STATE["Update cached state\n(_axes, _buttons, _hats, _balls)"]
    STATE --> GAME["Forward to self.game\non_joy_*_event()"]

    ADD["JOYDEVICEADDED"] --> MGR2["JoystickEventManager"]
    MGR2 --> CREATE["Create new JoystickEventProxy unless the instance id is tracked\n(open it, cache properties)"]
    CREATE --> DICT["self.joysticks[instance_id] = proxy"]
    DICT --> NOTIFY["proxy.on_joy_device_added_event()"]

    REM["JOYDEVICEREMOVED"] --> MGR3["JoystickEventManager"]
    MGR3 --> CLEANUP["Notify proxy, then\nself.joysticks.pop(instance_id)"]
```

### ControllerEventManager architecture

`ControllerEventManager` follows the same multi-proxy pattern as Joystick — one
`ControllerEventProxy` per connected controller, keyed by instance id in
`self.controllers` (the id every controller event carries). The key differences:

1. **SDL GameController API**: Uses `pygame._sdl2.controller` instead of
   `pygame.joystick`. This provides semantic button/axis names (A, B, X, Y,
   left trigger, etc.) instead of raw hardware indices.
2. **Fixed axis/button sets**: Controller proxies define `AXIS` and `BUTTONS`
   class variables with the standard SDL GameController constants. The proxy
   still allows dynamic growth for non-standard buttons.
3. **Touchpad events**: Controllers support `CONTROLLERTOUCHPADDOWN`,
   `CONTROLLERTOUCHPADMOTION`, and `CONTROLLERTOUCHPADUP` — events that have
   no joystick equivalent.
4. **Remapping**: `CONTROLLERDEVICEREMAPPED` fires when SDL updates a
   controller's button mapping at runtime. No joystick equivalent.
5. **No caching needed**: The SDL GameController API doesn't suffer from the
   slow flash-read problem that raw joysticks have, so controller names and
   metadata are queried directly.
6. **Hotplug**: `CONTROLLERDEVICEADDED` names a device index; the manager opens
   the controller there and keys it by the instance id it opens with, so a
   replugged controller (a new instance id at the same index) is found by its
   events. `CONTROLLERDEVICEREMAPPED` and `CONTROLLERDEVICEREMOVED` carry the
   instance id. A removed device's proxy is dropped, and `input_devices` follows the managers
   (`GameEngine._synchronizing_input_devices`), even when the scene's raw handler raises.
   A remap changes nothing in `input_devices` (the pad keeps its instance id and both layers),
   so a scene behind a takeover is not told of one at the hand-back, unlike an added or
   removed device.

#### Event routing

```mermaid
flowchart TD
    EVT["SDL Controller Event\n(CONTROLLERBUTTONDOWN, etc.)"] --> MGR["ControllerEventManager\n(one per engine context)"]
    MGR --> LOOKUP["self.controllers[event.instance_id]"]
    LOOKUP --> PROXY["ControllerEventProxy #N"]
    PROXY --> STATE["Update state\n(_axes, _buttons)"]
    STATE --> GAME["Forward to self.game\non_controller_*_event()"]

    ADD["CONTROLLERDEVICEADDED"] --> MGR2["ControllerEventManager"]
    MGR2 --> CHECK{"open a ControllerEventProxy\nat event.device_index\n(init SDL GameController)"}
    CHECK -->|"unplugged again\n(pygame.error)"| SKIP["Log warning, skip"]
    CHECK -->|"instance id already tracked"| KEEP["Keep the tracked proxy\n(a pad connected at startup is reported twice)"]
    CHECK -->|"opened"| DICT["self.controllers[proxy.instance_id] = proxy"]

    REM["CONTROLLERDEVICEREMOVED"] --> MGR3["ControllerEventManager"]
    MGR3 --> CLEANUP["Notify proxy, then\ndel self.controllers[instance_id]"]
```

### Joystick state tracking

Each `JoystickEventProxy` maintains cached arrays for every input on its device.
They start from the frame's input snapshot (`current_input()`, so live play and a
replay start alike; a device hot-plugged this frame starts zeroed), never from the
hardware, and events update them. To poll a device, prefer `InputDevices` (above),
which reads the snapshot.

#### Button state

Buttons are tracked as a `list[bool]`. The list grows dynamically if a device
reports a button index beyond the initially detected count (the axis, hat and trackball
lists grow the same way). An event with a negative index is ignored: the proxy neither stores
it nor forwards it. The snippets below are the state updates, simplified.

```mermaid
stateDiagram-v2
    [*] --> Released : init#58; snapshot.button#40;i#41;
    Released --> Pressed : JOYBUTTONDOWN
    Pressed --> Released : JOYBUTTONUP

    state Released {
        [*] : _buttons[i] = False
    }
    state Pressed {
        [*] : _buttons[i] = True
    }
```

```py
# Proxy state update on JOYBUTTONDOWN
if event.button >= len(self._buttons):
    self._buttons.extend([False] * (event.button + 1 - len(self._buttons)))
self._buttons[event.button] = True

# Proxy state update on JOYBUTTONUP
self._buttons[event.button] = False
```

#### Axis state

Axes are tracked as a `list[float]`. Each axis value ranges from -1.0 to 1.0.

```mermaid
stateDiagram-v2
    [*] --> Idle : init#58; snapshot.axis#40;i#41;
    Idle --> Updated : JOYAXISMOTION
    Updated --> Updated : JOYAXISMOTION

    state Idle {
        [*] : _axes[i] = 0.0
    }
    state Updated {
        [*] : _axes[i] = event.value, range -1.0 to 1.0
    }
```

```py
# Proxy state update on JOYAXISMOTION
self._axes[event.axis] = event.value
```

#### Hat state

Hats (D-pads) are tracked as a `list[tuple[int, int]]`. Each value is an
`(x, y)` pair where x and y are -1, 0, or 1.

```mermaid
stateDiagram-v2
    [*] --> Centered : init#58; snapshot.hat#40;i#41;
    Centered --> Pressed : JOYHATMOTION
    Pressed --> Pressed : JOYHATMOTION
    Pressed --> Centered : JOYHATMOTION value 0,0

    state Centered {
        [*] : _hats[i] = 0, 0
    }
    state Pressed {
        [*] : _hats[i] = tuple x,y where each is -1, 0, or 1
    }
```

```py
# Proxy state update on JOYHATMOTION
self._hats[event.hat] = event.value  # (x, y) tuple
```

#### Trackball state

Trackballs are tracked as a `list[tuple[int, int]]` (starting at `(0, 0)`: they
are not in the snapshot) storing the relative motion of the last event.

```py
# Proxy state update on JOYBALLMOTION
self._balls[event.ball] = event.rel  # (dx, dy) tuple
```

### Controller state tracking

Controllers use the same button and axis state tracking as joysticks, but with
SDL GameController semantics — buttons and axes have fixed semantic identities
rather than raw hardware indices.

#### Controller button state

Identical to joystick buttons, but the indices map to SDL GameController
constants (`CONTROLLER_BUTTON_A`, `CONTROLLER_BUTTON_B`, etc.). The list grows
dynamically for non-standard buttons.

```mermaid
stateDiagram-v2
    [*] --> Released : init#58; snapshot.controller_button#40;i#41;
    Released --> Pressed : CONTROLLERBUTTONDOWN
    Pressed --> Released : CONTROLLERBUTTONUP

    state Released {
        [*] : _buttons[i] = False
    }
    state Pressed {
        [*] : _buttons[i] = True
    }
```

```py
# Standard SDL GameController button constants
BUTTONS = [
    CONTROLLER_BUTTON_A,      CONTROLLER_BUTTON_B,
    CONTROLLER_BUTTON_X,      CONTROLLER_BUTTON_Y,
    CONTROLLER_BUTTON_DPAD_UP, CONTROLLER_BUTTON_DPAD_DOWN,
    CONTROLLER_BUTTON_DPAD_LEFT, CONTROLLER_BUTTON_DPAD_RIGHT,
    CONTROLLER_BUTTON_LEFTSHOULDER, CONTROLLER_BUTTON_RIGHTSHOULDER,
    CONTROLLER_BUTTON_LEFTSTICK, CONTROLLER_BUTTON_RIGHTSTICK,
    CONTROLLER_BUTTON_BACK, CONTROLLER_BUTTON_GUIDE, CONTROLLER_BUTTON_START,
]
```

#### Controller axis state

Six fixed axes with semantic names. Values range from -32768 to 32767 for
sticks, 0 to 32767 for triggers.

```mermaid
stateDiagram-v2
    [*] --> Idle : init#58; snapshot.controller_axis#40;i#41;
    Idle --> Updated : CONTROLLERAXISMOTION
    Updated --> Updated : CONTROLLERAXISMOTION

    state Idle {
        [*] : _axes[i] = 0
    }
    state Updated {
        [*] : _axes[i] = event.value
    }
```

```py
# Standard SDL GameController axis constants
AXIS = [
    CONTROLLER_AXIS_LEFTX,       CONTROLLER_AXIS_LEFTY,
    CONTROLLER_AXIS_RIGHTX,      CONTROLLER_AXIS_RIGHTY,
    CONTROLLER_AXIS_TRIGGERLEFT, CONTROLLER_AXIS_TRIGGERRIGHT,
]
```

## Unhandled Event Safety Net

When an event has no handler, the stub system catches it. The behavior is
configurable: silent, logged, or error-raising (used in tests).

Both settings come from the command line, through the scene's `options` (the engine's own
`engine.options`; `GameEngine.OPTIONS` is the current game's, read-only):
`no_unhandled_events` is the `--no-unhandled-events` argument (Game Options), and `debug_events`
is the `--debug-events` flag (Diagnostics Options, off by default: a run opts in to the warnings).
Both are off by default, so a player's run never stops on an unhandled event. A replay keeps its
own value of both, never the recording's (`REPLAY_LOCAL_OPTIONS`): a recording made without
`--no-unhandled-events` is checked when it is replayed with it, and one made with it is not when it
is replayed without.

The test harness turns `--no-unhandled-events` on for every game a test starts in its own process
and for the child that replays a golden or a bundled demo (`tests/unhandled_events_raise.py`), and
fails a test whose child game ran without it (`tests/child_games_raise.py`). A test about a run
without the flag says so with
`@pytest.mark.unhandled_events_allowed(reason=...)`.

```mermaid
flowchart TD
    EVENT["Event arrives at\non_*_event() stub"] --> UH["unhandled_event()"]
    UH --> CHECK_STRICT{"options#91;'no_unhandled_events'#93;?<br/>#40;the --no-unhandled-events argument#41;"}
    CHECK_STRICT -->|"Yes"| RAISE["Raise UnhandledEventError\n(used in test suite)"]
    CHECK_STRICT -->|"No"| CHECK_DEBUG{"options#91;'debug_events'#93;?<br/>#40;the --debug-events flag, off by default#41;"}
    CHECK_DEBUG -->|"Yes"| LOG_W["Log WARNING\nfirst occurrence of the type only"]
    CHECK_DEBUG -->|"No"| SILENT["Nothing"]
```

Events no `process_*_event` method handled go to
`GameEngine.process_unimplemented_event`, which counts them by type in
`GameEngine.unhandled_events`; `_shutdown` logs the table at teardown
(`unhandled_event_report()`: e.g. `JOYDEVICEADDED (1541) x1, first at 0.3 s,
attributes: device_index, guid`).

## Scene Manager Event Forwarding

The `SceneManager` is the `game` every manager's proxy calls, and it forwards to the
`active_scene`. This provides the indirection layer that enables scene switching
without rewiring event handlers. Most handlers are not defined on the `SceneManager` at all:
its `__getattr__` answers any `on_*_event` name with the active scene's handler, or, when the
scene has none (or there is no active scene), with the game engine's, which logs the call once and
suppresses it (`src/glitchygames/scenes/scene.py`). Four it defines itself:

- `on_key_down_event` takes F3 and F4 for the debug overlay (unless a sprite has keyboard focus),
  and forwards every other key to the active scene. A repeat of F3 or F4 goes where its press
  went: the overlay's does nothing (a held F3 toggles once), a sprite's goes to that sprite.
- `on_fps_event` forwards to the active scene.
- `on_game_event` is not forwarded: it calls the callback registered for the event's subtype
  (see [Extending GAMEEVENT](#extending-gameevent-in-your-game)).
- `on_quit_event` asks the active scene first (`Scene.agrees_to_quit(event)`), then sets
  `quit_requested` unless the scene said no; it does not forward. Every QUIT comes here: the
  window's close button and Cmd+Q on macOS (SDL sends both as QUIT), the QUIT a scene posts when
  Q or Esc is pressed and released with nothing focused, and `scene_manager.quit()`. The default
  `agrees_to_quit` says yes, so a game quits as it always has; a scene with something to lose (an
  editor's unsaved work) says no, asks the player (for example with
  `glitchygames.ui.dialogs.ConfirmationDialogScene`), and quits later by calling
  `scene_manager.quit()` once the answer is yes. The dialog scenes in `ui/dialogs.py` pass the
  question on to the scene they were shown over. Signals (the engine's own handlers) and a
  supervisor or harness that sets `quit_requested` itself never come here, so nothing automated
  can be held up.

```mermaid
flowchart LR
    subgraph ENGINE_FORWARDING["Engine"]
    subgraph Managers["Event Managers"]
        AM["AudioEventManager"]
        CM["ControllerEventManager"]
        KM["KeyboardEventManager"]
        MM["MouseEventManager"]
        JM["JoystickEventManager"]
        WM["WindowEventManager"]
        GM["GameEventManager"]
        DM["DropEventManager"]
        TM["TouchEventManager"]
        APM["AppEventManager"]
    end

    subgraph SM["SceneManager (one per engine context)"]
        FWD["Forwards on_*_event()\ncalls to active_scene"]
        AS["active_scene reference"]
    end
    end

    subgraph GAME_FORWARDING["Your game"]
        SCENE["Active Scene\non_*_event()"]
    end

    AM & CM & KM & MM & JM & WM & GM & DM & TM & APM --> FWD
    FWD --> AS
    AS --> SCENE
```

### Scene transitions in Bitmappy

The `active_scene` pointer determines which scene receives all events. A scene
asks for a switch by setting `self.next_scene`; after the frame (or, for a dialog going back to
the scene it paused, right after the event that closed it: see
[Scenes change between events](#scenes-change-between-events)), the SceneManager
calls `switch_to_scene(next_scene)`, which:

1. Calls `cleanup()` on the current scene
2. Calls `setup()` on the next scene
3. Updates `active_scene` to point to the next scene
4. All subsequent events flow to the new scene

A `next_scene` of `None` means no switch is pending; it never ends the game. A scene that
names itself is treated the same way and stored as `None` (a scene referring to itself is a
reference cycle, which only the cycle collector frees). A scene ends the run with `self.scene_manager.quit()`, which posts a QUIT event.

A scene whose class sets `PAUSES_PREVIOUS_SCENE = True` (the shared pause screen, and every dialog
scene in `ui/dialogs.py`) is shown over the scene before it instead: that scene is paused, not
cleaned up, and coming back to it does not run its `setup()` again. A scene shown over another
that it returns to must pause it: a `setup()` run again on the way back loses the scene's state
(Bitmappy's reopened its `--file` over the drawing:
`bugs/2026-12-07-dialogs-rerun-editor-setup.md`; `tests/ui/test_dialogs.py` checks every dialog
kind).

The following diagram shows what user actions trigger each scene transition
in the Bitmappy pixel art editor. The editor is Bitmappy's; the dialogs are the engine's:

```mermaid
stateDiagram-v2
    state "Bitmappy" as APP_BITMAPPY_SCENES {
        state "BitmapEditorScene" as BitmapEditorScene
    }
    state "Engine: src/glitchygames/ui/dialogs.py" as ENGINE_DIALOG_SCENES {
        state "LoadDialogScene" as LoadDialogScene
        state "SaveDialogScene" as SaveDialogScene
        state "NewCanvasDialogScene" as NewCanvasDialogScene
        state "DeleteFrameDialogScene" as DeleteFrameDialogScene
        state "DeleteAnimationDialogScene" as DeleteAnimationDialogScene
        state "ConfirmationDialogScene (the quit prompt)" as ConfirmationDialogScene
        state "ConfirmationDialogScene (Replace the file?)" as ReplaceQuestion
    }

    [*] --> BitmapEditorScene : GameEngine.start()

    BitmapEditorScene --> LoadDialogScene : User opens File > Load
    BitmapEditorScene --> SaveDialogScene : User opens File > Save
    BitmapEditorScene --> NewCanvasDialogScene : User opens File > New
    BitmapEditorScene --> DeleteFrameDialogScene : User clicks delete frame
    BitmapEditorScene --> DeleteAnimationDialogScene : User clicks delete animation

    LoadDialogScene --> BitmapEditorScene : User confirms or cancels
    SaveDialogScene --> BitmapEditorScene : User confirms or cancels
    SaveDialogScene --> ReplaceQuestion : User confirms a name a file has already
    ReplaceQuestion --> SaveDialogScene : Cancel (focused; Esc, controller B), nothing written
    ReplaceQuestion --> BitmapEditorScene : Replace, the file saved over
    NewCanvasDialogScene --> BitmapEditorScene : User confirms or cancels
    DeleteFrameDialogScene --> BitmapEditorScene : User confirms or cancels
    DeleteAnimationDialogScene --> BitmapEditorScene : User confirms or cancels

    BitmapEditorScene --> [*] : Any quit (window close, Cmd+Q, Q/Escape released, controller Back) with nothing unsaved
    BitmapEditorScene --> ConfirmationDialogScene : Any quit with unsaved changes (the editor is paused)
    ConfirmationDialogScene --> BitmapEditorScene : Cancel (Esc, controller B)
    ConfirmationDialogScene --> SaveDialogScene : Save...
    ConfirmationDialogScene --> [*] : Quit without saving
    SaveDialogScene --> [*] : Saved, from the quit prompt
```

Every transition goes through `SceneManager.switch_to_scene()`. Dialog scenes
(`src/glitchygames/ui/dialogs.py`) store a reference to `previous_scene` so they can
return to the editor when the user confirms or cancels. They ask nothing else of it: a confirmed
value goes to the callback the dialog was given (`on_new_canvas`, `on_load`, `on_save`), so they work
over any scene, and without a callback a confirm only closes the dialog. The SceneManager itself is one per engine context — there is only
one `active_scene` at a time, and only that scene receives events.

## EVENT_HANDLERS Dict Construction

Each engine's own `event_handlers` dict (`engine.event_handlers`; `GameEngine.EVENT_HANDLERS` is
the current game's, read-only) is built once during `GameEngine.__init__()` by
`initialize_event_handlers()`, so two engines in one process (two engine contexts) never share
one. This pre-computation avoids per-event
if/elif chains, giving O(1) dispatch.

### How it's built

At startup, `initialize_event_handlers()` iterates over each event category's
list of pygame event type constants and maps every one to the corresponding
`process_*_event` method:

| Event list | pygame types | Handler |
|---|---|---|
| `AUDIO_EVENTS` | `AUDIODEVICEADDED`, `AUDIODEVICEREMOVED` | `process_audio_event` |
| `CONTROLLER_EVENTS` | `CONTROLLERAXISMOTION`, `CONTROLLERBUTTONDOWN`, ... | `process_controller_event` |
| `KEYBOARD_EVENTS` | `KEYDOWN`, `KEYUP`, `KEYMAPCHANGED` | `process_keyboard_event` |
| `MOUSE_EVENTS` | `MOUSEMOTION`, `MOUSEBUTTONDOWN`, `MOUSEBUTTONUP`, `MOUSEWHEEL` | `process_mouse_event` |
| `JOYSTICK_EVENTS` | `JOYAXISMOTION`, `JOYBUTTONDOWN`, `JOYBUTTONUP`, ... | `process_joystick_event` |
| `WINDOW_EVENTS` | `WINDOWCLOSE`, `WINDOWRESIZED`, `WINDOWMOVED`, `WINDOWDISPLAYCHANGED`, ... | `process_window_event` (`WINDOWICCPROFCHANGED` unhandled) |
| `DROP_EVENTS` | `DROPBEGIN`, `DROPFILE`, `DROPTEXT`, `DROPCOMPLETE` | `process_drop_event` |
| `TOUCH_EVENTS` | `FINGERDOWN`, `FINGERMOTION`, `FINGERUP`, `MULTIGESTURE` | `process_touch_event` (`MULTIGESTURE` unhandled) |
| `GAME_EVENTS` | every other supported type, plus `FPSEVENT`, `GAMEEVENT`, `MENUEVENT` (`QUIT`, `ACTIVEEVENT`, `USEREVENT`, ...) | `process_game_event` |
| `APP_EVENTS` | `APP_TERMINATING`, `APP_LOWMEMORY`, ... | `process_app_event` |
| `MIDI_EVENTS` | `MIDIIN`, `MIDIOUT` | `process_midi_event` |
| `TEXT_EVENTS` | `TEXTEDITING`, `TEXTINPUT` | `process_text_event` (both passed to the scene manager) |

The result is a flat dict mapping every pygame event type integer to its
category's handler method; each `process_*_event` then picks the manager method for
the type and returns whether it handled it.

### How it dispatches at runtime

```mermaid
flowchart LR
    EVENT["Incoming event\nevent.type = 768\n#40;KEYDOWN#41;"] --> LOOKUP["self.event_handlers#91;768#93;"]
    LOOKUP --> HANDLER["process_keyboard_event#40;event#41;"]
```

```py
# What the dict looks like after construction:
self.event_handlers = {
    768: process_keyboard_event,   # KEYDOWN
    769: process_keyboard_event,   # KEYUP
    1024: process_mouse_event,     # MOUSEMOTION
    1025: process_mouse_event,     # MOUSEBUTTONDOWN
    1026: process_mouse_event,     # MOUSEBUTTONUP
    # ... one entry per pygame event type
}

# Runtime dispatch in GameEngine.process_events — O(1) lookup:
event_was_handled = False
if event.type in self.event_handlers:
    event_was_handled = bool(self.event_handlers[event.type](event))
if not event_was_handled:
    self.process_unimplemented_event(event)
```
