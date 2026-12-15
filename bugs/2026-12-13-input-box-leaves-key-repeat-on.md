# The Delete Animation and Delete Frame Dialogs Leave Key Repeat On

- **Description**: In a Delete Animation or Delete Frame dialog (Bitmappy), any key let go while
  the dialog's text box is active turns SDL key repeat on (200 ms delay). Nothing turns it off:
  not the box losing focus, not the dialog's confirm or cancel, not the hand-back to the editor.
  The editor, and anything after it in the process, then gets repeated KEYDOWNs for a held key.
- **Status**: Fixed 2026-12-14 (the owner chose the shared helper). The 26 strict-xfail
  regression tests written at triage are green with their marks removed.
- **Priority**: Low. Bitmappy's editor reads most keys on their press or from polled input, so
  a repeated press is mostly harmless today; a held arrow or shortcut key may act more than
  once after one of these dialogs.
- **Reproduction**: `tests/scenes/builtin_scenes/test_pause_screen.py`,
  `TestEveryHandBackEndsInTheDevicesRealState`, the `delete-animation-dialog` and
  `delete-frame-dialog` key cases: the game holds RIGHT, the dialog opens, RIGHT is let go while
  it is up, the dialog is cancelled. Without the class's `restore_key_repeat` fixture the
  harness's leaked-state guard (`tests/leaked_state_guard.py`) fails the test: key repeat went
  from (0, 0) to (200, 200). The fixture is there so those cases test the hand-back; it is the
  same work-around `tests/ui/test_dialogs.py` already carries (`restore_key_repeat`).
- **Root Cause**: `InputBox.on_key_up_event` (`src/glitchygames/ui/inputs.py`) calls
  `pygame.key.set_repeat(200)` on every key-up while the box is active, and
  `InputBox.deactivate` does not undo it. `DeleteAnimationDialogScene` and
  `DeleteFrameDialogScene` (`src/glitchygames/ui/dialogs.py`) build their box with
  `InputDialog` and hand back through `scene_manager.switch_to_scene(self.previous_scene)`
  without restoring the setting. The text widgets in `ui/text_widgets.py` turn repeat off again
  when they lose focus; this box does not.
- **Test gap**: the dialog tests restore key repeat in an autouse fixture, so the leak was
  hidden instead of checked: no test asserts the setting after a dialog closes.
- **Defect class**: process-wide settings a scene or widget changes (key repeat, text input, the
  mouse cursor's visibility or grab) not put back when it loses focus or hands back.
  Swept 2026-12-14 (table below).
- **Widened scope (triage 2026-12-14)**: `MultiLineTextBox` (`ui/text_widgets.py`) is the same
  defect class the other way round. It turns key repeat OFF (`set_repeat()`) and stops text input
  on every deactivate path, without asking what the game had, and `on_left_mouse_button_down_event`
  does so on ANY click outside the box, even a box that never had the focus (so a game's own
  repeat is wiped by the first click anywhere). Paths: click outside (mouse down, line ~1405),
  `on_mouse_up_event` outside (`deactivate`, ~1654), Escape (~1473), Ctrl+Enter submit (~1419),
  `deactivate()` (~1655). `activate()` and a click inside also set (200,200) / (500,50) and start
  text input without recording the earlier values. `InputBox` never calls `start_text_input`, so
  its text-input state is untouched; only its repeat leaks.
- **Reproduced** (real run, dummy driver, 2026-12-14; `key.get_repeat()` and the recorded
  `start_text_input`/`stop_text_input` calls):

  | Case | Game before | After |
  | --- | --- | --- |
  | Delete Animation dialog: setup, key up, Cancel | repeat (0, 0) | (200, 200) |
  | same | repeat (350, 350) | (200, 200) |
  | Delete Frame dialog: setup, key up, Cancel | (0, 0) / (350, 350) | (200, 200) / (200, 200) |
  | MultiLineTextBox, click outside, box never active | (350, 350) | (0, 0), `stop_text_input` called |
  | MultiLineTextBox, mouse up outside, never active | (350, 350) | (0, 0), `stop_text_input` called |
  | MultiLineTextBox focus by click, then any of: click outside, mouse up outside, Escape, `deactivate()` | (350, 350), text input on | (0, 0), text input off |
  | MultiLineTextBox `activate()` | (350, 350), text input on | (200, 200) |
  | MultiLineTextBox click inside | (350, 350) | (500, 50) |

  Also seen: after the cancel, the harness's leaked-state guard would fail the test without the
  files' `restore_key_repeat` fixtures. The Arcade matters: SDL's key repeat and text input are
  one setting per process, but `ui/` code does not check `is_inner_context()` (unlike
  `events/base.py` `set_event_types_allowed`), so a tile running Bitmappy's dialogs or the
  text-input demo changes the outer game's setting. Not reproduced here; flagged for the owner.
- **Sweep of the defect class** (`src/`, no tests; engine and members):

  | Where | What it sets | Restored? |
  | --- | --- | --- |
  | `ui/inputs.py:257` `InputBox.on_key_up_event` | `set_repeat(200)` each key up while active | No. Nothing |
  | `ui/text_widgets.py:1363-1365` `MultiLineTextBox` click inside | `start_text_input`, `set_repeat(500, 50)` | No |
  | `ui/text_widgets.py:1405-1407` click outside (even if never active) | `stop_text_input`, `set_repeat()` | Hard-coded off, never the earlier value |
  | `ui/text_widgets.py:1419-1420` Ctrl+Enter submit | `stop_text_input`, `set_repeat()` | Hard-coded off |
  | `ui/text_widgets.py:1473-1474` Escape | same | Hard-coded off |
  | `ui/text_widgets.py:1648-1649` `activate()` | `start_text_input`, `set_repeat(200)` | No |
  | `ui/text_widgets.py:1655-1656` `deactivate()` | `stop_text_input`, `set_repeat()` | Hard-coded off |
  | `demos/text-input-demo/.../__init__.py:69` | `set_repeat(350)` in `setup()` | Not restored; the game's own, so by design, but the widgets above wipe it |
  | `apps/bitmappy/.../animated_canvas.py:1157,1181` | `mouse.set_visible(False)` on entering the canvas, `True` on leaving | Hard-coded True, only on a motion event outside; a scene change while hovered (a dialog opening from a key) is not reproduced, plausibly leaves the cursor hidden |
  | `engine/game_engine.py:2361` | `mouse.set_cursor(...)` once at startup | Engine-owned, never changed again: not a defect |
  | `engine/game_engine.py:2384-2389`, `scenes/scene.py:3303` | window icon, caption | Per active scene, the intended state (inner contexts skip both): not temporary |
  | `events/base.py:324-326` `set_event_types_allowed` | `event.set_allowed/set_blocked` | Engine-owned setup; skipped in inner contexts |
  | `replay/input_blocking.py:147-165` `EventTypeBlock` | `set_blocked` for a replay | Yes: restores each type's earlier state. The model to copy |
  | `display_mode.py:67`, `services/renderer_service.py:147` | `display.set_mode` | Display setup, not scene state |
  | `set_grab`, `set_text_input_rect`, `mouse.set_pos`, `set_mods` | not called anywhere in `src/` | n/a |
  | `replay/controls.py:34` comment | says PaddleSlap calls `set_repeat(1)` | No such call in `src/games/paddleslap` now: stale comment |

  Covered by tests after this triage: key repeat and text input for `InputBox`,
  `MultiLineTextBox` and the two delete dialogs. Uncovered: the mouse cursor's visibility in
  `animated_canvas.py`, and the Arcade (inner context) case.
- **Regression tests** (strict xfail, reason = this record; support in
  `tests/ui/key_repeat_support.py`): `tests/ui/test_dialogs.py`
  `TestDeleteDialogsHandBackTheGamesInputSettings` (both dialogs: Cancel, confirm, Escape),
  `tests/ui/test_ui_input.py` `TestInputBoxHandsBackTheGamesInputSettings`,
  `tests/ui/test_multiline_textbox.py` `TestMultiLineTextBoxHandsBackTheGamesInputSettings`
  (five deactivate paths, activate then deactivate, a click outside a box that never had the
  focus). Each takes a quiet game (repeat off, text input off) and a busy game (repeat (350, 100),
  text input on). Cases that pass today are plain tests (quiet game with MultiLineTextBox, gaining
  focus alone, deactivating a never-focused InputBox). The `restore_key_repeat` autouse fixtures
  in `tests/ui/test_dialogs.py`, `test_multiline_textbox.py`, `test_ui_text_cursor_wrapping.py`,
  `test_ui_multiline_cursor_boundaries.py`, `test_widgets.py`, the pause-screen classes
  (`test_pause_screen.py:1551,1685`), `test_ui_input.py`'s `key_repeat_off`, and member fixtures
  in bitmappy's `test_bitmappy_quit_prompt.py` and text-input-demo's tests hide the leak; kept
  for now, remove them with the fix.
- **Fix (2026-12-14)**: `src/glitchygames/ui/input_settings.py`, modeled on `EventTypeBlock`:
  `gain_input_focus` records the game's key repeat and text input when the first widget takes the
  focus, `release_input_focus` restores them when the last releases (several holders, either
  order; a release without a gain changes nothing; gaining twice records once; a collected holder
  is dropped and the game's settings restored). Text input is tracked (`set_text_input`,
  `text_input_is_on`) because pygame 2.5.8 has no getter and pygame-ce exposes no
  `SDL_IsTextInputActive`; the ledger is an engine-context slot, and every call is a no-op in an
  inner context (an Arcade tile), which closed the text-input demo's tile leak (its strict xfail
  in `tests/test_every_recording_replays_inside_an_inner_game.py` is gone; the demo sets its
  repeat through `set_key_repeat`). `InputBox` gains at `activate()` (repeat no longer set on each
  key up) and releases at `deactivate()`/`on_focus_lost()`; every `MultiLineTextBox` path (click
  inside or outside, mouse up, Escape, Ctrl+Enter, `activate`, `deactivate`, `on_focus_lost`) goes
  through the helper, with no hard-coded "off". The delete dialogs release the box on cancel,
  confirm and `cleanup()`; `InputConfirmationDialogScene` on `dismiss()` and `cleanup()`, and its
  mouse-up (the click on Cancel ends in the dialog after the hand-back, which re-focused the box:
  found by removing the hiding fixtures) only focuses the box while the dialog is the active
  scene. The leaked-state guard now also watches text input. Sweep sibling fixed: the Bitmappy
  canvas hid the mouse cursor on entering and showed it only on a motion event outside, so a
  dialog opened over it left the cursor hidden (red test in
  `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py`): the canvas remembers whether the
  cursor was shown, `Scene.on_takeover_begins()` (called as a scene starts waiting behind a
  takeover) lets the editor end the hover. The hiding fixtures: `restore_key_repeat` is gone
  from the pause-screen classes and the quit-prompt tests; the text-widget test files keep an
  autouse `release_input_focus_left_held` for tests that end with a box focused (a scene ending
  without cleanup), and the text-input demo's `key_repeat_restored` stays because the demo sets
  its own repeat. Remaining, in `plans/future-work.md`: the cursor's visibility in an inner
  context.
- **Fix options considered** (for the owner): the box turns repeat on when it gets the focus and off when
  it loses it (as `text_widgets.py` does), and the dialogs deactivate their box on hand-back;
  or the dialog scenes save the setting when they open and restore it at the hand-back.
- **Reporter**: Claude (hand-back invariant, the pause-held-input fix)
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/ui/inputs.py` (`InputBox.on_key_up_event`, `deactivate`),
  `src/glitchygames/ui/dialogs.py` (`DeleteAnimationDialogScene`, `DeleteFrameDialogScene`),
  `tests/ui/test_dialogs.py` and `tests/scenes/builtin_scenes/test_pause_screen.py`
  (`restore_key_repeat`)

## Fix round 1 (2026-12-14, after the review)

- **Text input starts ON** (the review's critical): `SDL_IsTextInputActive` is 1 after `set_mode`
  on the dummy and cocoa drivers (ctypes probe, `tests/sdl_text_input_probe.py`). The helper
  recorded off, so a text box turned text input off in every game that never touched it. The
  tracked state now starts on, the engine calls `set_text_input(active=True)` as it sets up the
  display, `InputBox` gains with text input on (it types from `KEYDOWN.unicode`), and the test
  doubles are SDL's: a quiet game has text input on, the busy game turned it off. Whether
  `KEYDOWN.unicode` is empty with text input off could not be reproduced: SDL's keyboard injectors
  (`SDL_SendKeyboardKey`, `SDL_SendKeyboardText`) are not exported by the bundled library and the
  dummy driver has no IME; it stays a reasoned claim, and the measured fact is the state itself.
- Overlapping holders keep their own settings (the last to gain is what SDL has); a game setting
  its own while a widget holds changes what it gets back; the cursor is not hidden again by a
  motion in the frame a dialog is asked for (red test), and hidden again after the hand-back.
- Accepted: a widget collected without releasing gives the game its settings back at the next
  call in `input_settings.py`, not at once (a `weakref.finalize` would call pygame from the
  garbage collector, in any context).
- Guards: `tests/test_key_repeat_source_guard.py` (no direct `pygame.key` setter in `src/`), the
  leaked-state guard reads SDL's text input itself and fails a test that ends with a widget still
  holding the focus, naming it; the per-file autouse release fixtures are gone (tests that end
  focused ask for `widgets_let_go_of_the_focus`).

## Fix round 4 (2026-12-14, after the pre-push gate)

- `InputDialog` took the focus in its constructor, though a scene is built before it is shown
  (`next_scene = Dialog(...)` runs mid-frame) and an `__init__` that fails would leave it held.
  The box now takes the focus when the owning scene sets up (`InputConfirmationDialogScene.setup()`;
  the delete dialogs already did), tests first (`TestTheFocusComesWhenTheSceneSetsUpNotWhenItIsBuilt`).
- `glitchygames.ui.input_settings.ledger` is listed in the engine-slot harness exemptions with its
  reason (reset after the leaked-state guard's checks), and `test_the_text_input_script_types_and_submits`
  releases its own box.

## Follow-up: a focus taken back after the hand-over (2026-12-15)

- **Gap** (review of PR #385): `widgets_let_go_of_the_focus` ran a held widget's scene cleanup at
  the test's end even when the scene manager had cleaned that scene up during the test. A widget
  that took the focus back in between was released there and the test passed, though a game never
  runs that second cleanup.
- **Change**: the scene manager records on each scene how many holds of the focus had begun when
  it cleaned the scene up (`Scene.input_focus_holds_at_cleanup`, None again at the next setup or
  pause), so the fixture tells a widget that took the focus late from one the cleanup
  forgot, and fails either, naming it and its scene. Tests: `tests/ui/test_input_settings.py`,
  `TestAWidgetOfASceneThatIsGone`.

## Windows probe (2026-12-14, CircleCI job 7767)

`loaded_sdl_library()` had no Windows route and returned None; the Windows wheel ships
`pygame/SDL2.dll` beside the extension modules (checked in the cp315 win_amd64 wheel's file list).
Only `test_the_loaded_library_is_found...` failed because it asks for the loaded route directly: the
probe itself (`sdl_text_input_is_active`) falls back to searching the wheel's folders, which finds
`pygame/SDL2.dll`, so the guard was never blind there. The loaded route on Windows now asks kernel32
(`GetModuleHandleW('SDL2.dll')`, `GetModuleFileNameW`), tested against a stub built from those
calls' contract on every platform.
