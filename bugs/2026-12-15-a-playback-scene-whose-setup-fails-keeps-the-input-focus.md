# A Playback Scene Whose Setup Fails Keeps the Input Focus

- **Description**: In a playback scope (a demo, an instant replay), the played scene's `setup()`
  takes the input focus and then raises. The scope ends and the live game goes on, as it should,
  but with the played scene's key repeat and text input: a held key repeats in a game that turned
  repeat off.
- **Status**: Open. Not fixed on the branch that found it
  (`fix/fixture-reports-refocused-widgets`); the to-do is in plans/future-work.md.
- **Priority**: Low. It takes a recorded scene that focuses a widget in `setup()` (the engine's
  input dialogs do) and then fails there. No shipped scene is known to.
- **Reproduction**: `tests/replay/test_playback_scope.py`, `TestAPlayedSceneWhoseSetupFails`, a
  strict xfail. A counting scene is recorded and played back as a demo; its `setup()` calls
  `gain_input_focus(delay=200)` and raises. After that frame the session is over and the live scene
  is active, but `held_input_focus_names()` is `["FocusTakingCountingScene
  'FocusTakingCountingScene'"]` where `[]` is expected.
- **Root Cause**: `SceneManager._activate_new_scene` (`src/glitchygames/scenes/scene.py`) runs
  `setup()` before it assigns `active_scene`. When `setup()` raises, the manager holds the new
  scene nowhere. `_exit_playback` cleans up through `_cleanup_playback_scenes`, which looks at
  `active_scene` (still the live scene, so rightly skipped) and `_paused_scene` (None). The
  half-built scene's `cleanup()` never runs, and nothing else releases its widgets.
- **The test gap**: `test_error_while_entering_restores_the_live_game` patches `setup()` to raise at
  once, before it takes anything, and checks the doors and the random streams, not the input
  settings.
- **Defect class**: a scene whose `setup()` raised is never cleaned up, so whatever it took outside
  itself stays taken. Read in the code, not run, except for the first row:

  | Path | After the error | Effect |
  | --- | --- | --- |
  | Playback scope (`_enter_playback`) | the live game goes on | **Bug**, reproduced |
  | `switch_to_scene`, `next_scene` | the error leaves the frame loop and the run ends | Harmless unless a caller catches it |
  | Transition (`_start_transition`) | the same | The same |

- **Why the test fixture does not report it**: `widgets_let_go_of_the_focus` fails a widget whose
  scene was cleaned up. This scene never was, so the fixture cleans it up and the test passes.
- **Fix options** (for the owner):
  - The manager cleans up a scene whose `setup()` raised, then lets the error go on. That covers all
    three paths, but `cleanup()` then runs on a half-built scene and may raise itself.
  - `_exit_playback` gives the live game back the input settings saved as the scope began. That is
    narrower: it covers only the focus, and only in a scope.
- **Reporter**: Claude (the review of the focus fixture)
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/scenes/scene.py` (`_activate_new_scene`, `_exit_playback`,
  `_cleanup_playback_scenes`)
