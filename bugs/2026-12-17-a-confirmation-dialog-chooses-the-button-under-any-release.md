# A Confirmation Dialog Chooses the Button Under Any Release

- **Description**: in a `ConfirmationDialogScene` (Bitmappy's quit prompt, for one), press the mouse
  in the scene behind the dialog, or on one button, and let go over another button: the button under
  the release is chosen. A press on Cancel dragged onto "Quit without saving" quits without saving.
- **Status**: Fixed 2026-12-17
- **Priority**: Medium. The choice can discard work the player never meant to give up.
- **Reproduction** (2026-12-17, dummy driver, input posted with `recording.post_input_event` and one
  frame run per event): a dialog with Save..., Quit without saving and Cancel over a plain game. Press
  at the top-left of the screen, let go at the center of the second button: "Quit without saving" was
  chosen. Press on the first button, let go on the second: the second was chosen. A release alone over
  a button (its press was before the dialog came up): chosen.
- **Root Cause**: the dialog scene's own `on_left_mouse_button_up_event` hit-tested the release's
  position against the buttons and chose the one under it, never asking where the press was. The
  pointer capture of #409 (`Scene.hand_press_to_sprites`, `release_is_lone`) did not reach it, as the
  override replaced the scene's handler that hands a release to the sprites that got its press.
- **Fix**: the dialog's panel (a sprite) notes the button its left press landed on, and, handed the
  release by the scene's shared pointer capture, clicks a button only when the release landed on that
  same button. The scene's override is gone, so the inherited handler hands the release to the panel
  that got the press and a lone release goes nowhere.
- **Tests**: `TestConfirmationDialogButtonsTakeOnlyTheirOwnClick` in `tests/ui/test_dialogs.py`
  (posted input, real frames), with a randomized press/release invariant. Six of its ten tests failed
  before the fix (a press elsewhere, a press on another button, a lone release, a right press then a
  left release, the invariant). `test_clicking_a_button_chooses_it` now presses before it releases.
- **Test gap**: the click test called the dialog's release handler directly with a lone release, which
  is the very input the bug accepts, so the test encoded the defect.
- **Defect class**: a built-in scene or widget that acts on a release by hit-testing its position
  rather than on the release of a press it got. Sweep of the scene-level mouse-up handlers: the other
  dialogs' buttons are `ButtonSprite`s (#409's capture); `BuiltInScene` ignores any release;
  Drawing Fire and the Zombies game ignore it; Bitmappy's right release (to-do, plans/future-work.md)
  and the text input demo and `InputDialog`'s focus hit-test on release (activate or deactivate a box,
  not a choice) remain uncovered.
- **Reporter**: Found while building pointer capture (#409)
- **Date Reported**: 2026-12-16
