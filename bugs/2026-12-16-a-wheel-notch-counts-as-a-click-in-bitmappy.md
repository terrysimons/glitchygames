# A Wheel Notch Counts as a Click in Bitmappy

- **Description**: pygame sends each notch of the mouse wheel twice: as a `MOUSEWHEEL`, and as a
  press and release of button 4 (up) or 5 (down). Bitmappy and its dialogs took the second for a
  click. One notch, with the pointer over the place named:
  - during a stroke, anywhere: the stroke became two undo steps;
  - during a slider drag: the drag ended with the button still held;
  - over the prompt box: the box took the keyboard focus;
  - off a name, a slider value or a prompt being typed: the name or value was committed, or the box
    closed, and the next keys went elsewhere;
  - off the text box of any dialog: the box lost the keys. New, Save and Load gave them back at the
    release; Delete Animation and Delete Frame did not, so the rest of the name went nowhere.
- **Status**: Fixed 2026-12-16
- **Priority**: Medium. Work is not lost, but undo and typing go wrong with no visible cause.
- **Reproduction** (2026-12-16, macOS, dummy drivers, posted events in the running editor): press on
  the canvas, drag, post button 4's press and release, drag on, let go. `undo_steps()` is 2, not 1.
- **Root Cause**: the mouse manager hands every button's press and release to the scene's generic
  handlers (`on_mouse_button_down_event`, `on_mouse_button_up_event`), which act on any button:
  `Scene` takes the keyboard focus away, the editor submits the stroke and frees the sliders, the
  input dialogs activate their box. The wheel's buttons came through with the rest. The manager also
  ended its own drag on a notch's release, so a left drag could lose its drop event.
- **Fix**: `Scene.WHEEL_NOTCHES_ARE_CLICKS`, True by default. The mouse manager asks it in one place,
  before any handler: a scene that says False gets no press, release, drag or drop of buttons 4 and 5,
  and hears of the wheel from `on_mouse_wheel_event` alone. Bitmappy's editor and the engine's dialogs
  say False. The release goes where the press went: a notch that opened a dialog is let go in the game
  behind it, and one withheld is let go nowhere (`HeldPresses`). Every other scene is as before, and so is every recording in the repository: none holds a
  press of button 4 or 5.
- **What scrolls**: nothing in the repository scrolls from buttons 4 and 5. ~~`MultiLineTextBox` has a
  wheel handler that no scene calls (plans/future-work.md).~~ Fixed later the same day: the box under
  the pointer gets the turn in every scene, and its notch's press and release reach no scene
  (bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md).
- **Tests**: `TestANotchOfTheWheelIsNotAClick` in
  `src/apps/bitmappy/tests/test_bitmappy_editor_scene.py` runs each activity (a stroke, a slider drag,
  typing in each kind of box, every dialog) with a notch over five places after every step, and
  compares each frame with the same run without notches. `TestASceneThatTakesNoNotchAsAClick` in
  `tests/events/test_mouse_events.py` holds the mouse manager to it.
  `TestADialogTakesNoWheelNotchAsAClick` in `tests/ui/test_dialogs.py` holds every dialog scene to it.
  `TestANotchIsLetGoWhereItWasPressed` in `tests/scenes/builtin_scenes/test_pause_screen.py`: scene changes
  between a notch's press and its release.
- **Test gap**: no test of the editor posted any button but 1, 2 and 3.
- **Defect class**: code that acts on a press or release without looking at the button. Left open,
  with what each does: the middle, right and side buttons in Bitmappy (since fixed:
  bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md), and scenes that keep the
  default (plans/future-work.md).
- **Reporter**: Found while fixing the editor's crash on the wheel
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/events/mouse.py`, `src/glitchygames/scenes/scene.py`,
  `src/glitchygames/ui/dialogs.py`, `src/apps/bitmappy/src/bitmappy/editor.py`
