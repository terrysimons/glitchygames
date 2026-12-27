# The Steal-Immediate Benchmark Met the Start's Mute Window

- **Description**: `tests/benchmarks/test_channel_fade_relations.py::test_fadeout_then_play_at_once_cuts_the_stolen_voice`
  (`nox -s performance-test`, CircleCI macOS "Performance benchmarks") failed intermittently with
  `assert np.float64(0.0) > 0.1` on `stealer[first_changed] > ABSENT_LEVEL`: CircleCI job 8845
  (main, 2026-12-19 21:41, trial 1, chunk 11) and job 8978 (#429, 2026-12-22, trial 2, chunk 87);
  2 of the last 11 macOS runs. Reruns passed.
- **Status**: Fixed (the owner chose to relax the assertion, 2026-12-22); the engine is unchanged.
- **Priority**: Medium (a red macOS job; no audible defect).
- **Root Cause** (from the two saved recordings and a reproduction): since #422 (2f7a353d3,
  2026-12-19) the probe starts the stealer with `start_at_gains`: stop, mute (one-argument volume
  0), play, gains. A mixer chunk mixed anywhere between the stop and the gains (not only between
  the play and the gains) plays the stealer muted ("late and silent, never loud", by design). The
  stop has already cut the stolen tone, so that chunk holds neither tone. The failing trials show
  chunks at full level for the stolen tone, then one chunk of exact silence (stolen 0.000, stealer
  0.000, peak 0.000; chunk 87 and chunk 11), then the stealer at 0.934, the attack's second chunk,
  as in passing trials (0.209 then 0.934): in both trials the play came before the silent chunk, so
  the attack began under the mute. The analysis split the trials correctly (not the 2026-12-13
  bug).
  - What the recordings show, and what they do not: the probe's steal-immediate case is now
    `fadeout(10)`, then `start_at_gains` (whose stop cuts the fade by itself), so the recordings
    show that stop-then-play cuts the stolen voice. They no longer test what a bare `play` right
    after `fadeout(10)` does; that rests on the 2026-11-02 measurements (before #422) and on
    `start_at_gains`' docstring. Whether the voice table's one-frame delayed play is still needed
    is not decided here (the owner's call).
  - Reproduced by holding the probe thread after `Channel.play` (a `Channel` subclass sleeping
    after play; the six trials each): 0 ms hold, 6 of 6 trials normal (0.007 / 0.209); 6 ms hold,
    4 of 6 trials silent in both tones (the CI signature); 20 ms hold, 6 of 6.
  - Natural rate on a Mac at load average 95 to 124 (another gate running): 1 of 420 trials had the
    stealer absent. That one (peak 0.897 in the action chunk) is another shape; its recording was not
    kept, so its cause is not established.
- **Test gap**: the assertion "the stealer is in the action chunk" was written when a start was play
  then gains (a chunk between them played loud, never silent); and the probe's change to `start_at_gains` also stopped it testing a bare play after the fade-out. #422 added a mute window and its
  tests covered the loud side (`test_chunks_played_before_their_gains_are_named_louder_and_the_recording_kept`,
  the stalled start), not that this benchmark's ordering assumption now had a silent outcome.
- **Fix**: `steal_cut_the_stolen_voice` (tests/audio/channel_fade_analysis.py): the stolen tone is
  absent from the action chunk and every chunk after it, and the stealer arrives in the action chunk
  or the next and sounds for 8 chunks. Unit tests in tests/audio/test_channel_fades.py cover the
  failing recordings' shape (also through `trial_chunks`, `chunk_levels` and `action_chunk` on
  samples) and the limits of the check, each shown red when planted: the stealer never arrives,
  arrives two chunks late, drops out early or one chunk short of the sustain (8 chunks, and 7 or 9
  fail), or arrives in the trial's last chunk; the stolen tone fades instead of cutting, is still
  sounding in the action chunk, or returns two chunks after it or in the trial's last chunk; and
  levels of exactly 0.1 (a stealer at 0.1 has not arrived, a stolen tone at 0.1 is absent).
- **Follow-up (review finding I1, the owner, 2026-12-27)**: one chunk of latitude in every trial
  would let a steal that is *always* a chunk late (a delay that came back) pass. The benchmark now
  also requires `MINIMUM_ON_TIME_STEAL_TRIALS` (`TRIAL_COUNT // 2 + 1`, 4 of 6) trials with the
  stealer in the action chunk itself (`check_steal_immediate_trials`); a late trial stays allowed
  but is logged at ERROR level (case, trial, action chunk, arrival chunk) and shown in the
  per-trial report, so CI output counts how often the mute window happens. Tests: all six late,
  and one below the floor, fail; exactly the floor passes with one ERROR record per late trial.
- **Defect class**: a real-time ordering assertion that holds only while two calls land in one mixer
  chunk. Sweep: `test_a_delayed_steal_starts_the_stealer_after_the_fades_first_chunk` (covered: it
  asks only that the stealer sounds from the action chunk on, and a fraction of trials may have it
  present in the action chunk); the bus-fade, CRT-skip and stalled-start checks assert levels and
  grid positions, not which chunk a start lands in (covered); `tests/audio/test_live.py` imports only two
  path constants from the analysis module (not affected). The voice-table tests in
  tests/audio/ were not read for chunk-ordering assumptions (uncovered).
