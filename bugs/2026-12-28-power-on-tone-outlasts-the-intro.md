# The Power-On's Tone Kept Sounding Under the Font Prompt

- **Description**: The CRT power-on's tail (the test pattern's 1 kHz bars tone, or channel 3's hiss)
  loops and persists. `GameEngine._hand_back_power_on` only queued its fade
  (`AudioEngine.fade_out_at_next_update`), performed by the next `AudioEngine.update`, which is
  game frame 0's.
- **What was seen**: In the browser, Brave Adventurer's font prompt ("D: Download / P: Play
  without") played a steady high tone for as long as it waited. On the desktop the same tone
  sounded through the font session and the game build.
- **Status**: Fixed (the owner's decision, 2026-12-28: let the sound finish on the intro screen).
- **Root Cause**: `start_async` and `_run_game` run the font prompt or session and the game build
  between the power-on and frame 0, and none of them runs an audio update, so the queued fade
  never ran and a looping voice sounded for as long as they took. Confirmed on the base with a
  real audio engine: after `play_power_on` returned, `diagnostics().voices_playing` was 2 (tail
  and static's last voice) with no update to end them.
- **Fix**: `CrtPowerOnSound.finish()` fades the tail over 500 ms and the power-on's own frames
  (`_PowerOnFrames.play_out_frame`, one per tick in the browser) run until `is_sounding()` is
  False, before `play_power_on` returns. `carry_tail_into_the_game` and
  `AudioEngine.fade_out_at_next_update` (used by nothing else; added with the sound engine, #147,
  for the bridge) are removed. A QUIT during the play-out is the outcome.
- **Test gap**: tests drove the cues and asserted the fade at frame 0's update, never what is
  sounding when the power-on hands back to a step that runs no update.
  `test_no_voice_the_power_on_started_sounds_when_it_hands_back` (both tails, both players),
  `test_a_skipped_power_on_leaves_no_voice_sounding_either` and
  `test_closing_the_window_during_the_play_out_leaves_no_voice_sounding` failed on the base.
- **Defect class**: a looped or persisted system voice that relies on a later update to stop.
  Invariant: no looped or persisted `SYSTEM_OWNER` voice survives the power-on's hand-back.
- **Sweep**: see the report; only the CRT power-on starts system-owner voices before the game.
