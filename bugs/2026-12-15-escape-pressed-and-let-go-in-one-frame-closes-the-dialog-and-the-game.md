# Escape Pressed and Let Go in One Frame Closes the Dialog and the Game

- **Description**: A quick Escape in an input dialog (the base input dialog, New, Load, Save)
  closed the dialog and then quit the game, when the press and the release arrived in one frame.
  In Bitmappy the editor closed if nothing was unsaved, and asked about quitting if something was.
  In those dialogs and the confirmation dialog, everything else the player did later in that
  frame was lost: a new press reached the closing dialog, never the scene behind it.
- **Status**: Fixed (2026-12-15, `fix/one-event-stays-with-one-scene`). The owner chose that scenes
  change only between events, and that a closing dialog hands focus back right after the event
  that closed it. The triage report is in the Ledger
  (`.ledger/briefs/item-one-event-one-scene-report.md`).
- **Priority**: Medium. It needs both halves of a key press inside one frame, which a slow frame
  makes likely, and it ends the run.
- **Reproduction**: `tests/scenes/test_one_event_one_scene.py`,
  `test_a_key_pressed_and_let_go_in_one_frame_only_closes_it`, and in the real editor
  `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py`,
  `test_escape_pressed_and_let_go_in_one_frame_only_closes_a_file_dialog`. Before the fix, 9 of
  the 12 takeover cases failed: the four input dialogs quit on Escape, and the other five lost the
  press that followed. All 6 editor cases failed.
- **Root Cause**: the dialog closes on Escape's press by setting `next_scene` to the scene behind
  it, and a `next_scene` switch waited for the end of the frame. Until then the dialog was still
  the active scene with its text box no longer active, so Escape's release fell through to
  `Scene.on_key_up_event`, which quits on Escape.
- **Test gap**: the dialog tests pressed and released a key in separate frames, or called the
  handlers directly. No test put both halves in one batch of events.
- **Defect class**: a scene that has asked to leave still gets the frame's later events.
  - The pause screen and the two delete dialogs switch with `switch_to_scene`, so they were not
    affected; they had the neighboring defect, one event split over two scenes
    (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
  - **Still open**: every `next_scene` switch that is not a hand-back to the waiting scene waits for
    the frame's end. One engine case was measured on 2026-12-15: an input dialog opened over another
    dialog goes back to that dialog on Escape, and a one-frame Escape there still quits. No
    workspace app opens one that way (Bitmappy's Save dialog, opened from its quit prompt, hands
    back to the editor). A to-do in plans/future-work.md.
- **Fix**: `SceneManager.deliver_event` delivers each event. After it, a takeover whose
  `next_scene` is the scene waiting behind it hands back at once, so the frame's later events reach
  that scene. Opening a takeover still waits for the frame's end (the pause screen needs the
  frame's picture), and a transition asked for or running still goes first.
- **Regression tests**: the two above, plus one test for each thing that must not change
  (`TestAClosingTakeoverHandsBackAsItsEventEnds`). With only this rule planted out, the 9 takeover
  cases and the 6 editor cases fail and nothing else does.
