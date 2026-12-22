# The Steal-Immediate Benchmark Met the Start's Mute Window

- **Description**: `tests/benchmarks/test_channel_fade_relations.py::test_fadeout_then_play_at_once_cuts_the_stolen_voice`
  (`nox -s performance-test`, CircleCI macOS "Performance benchmarks") failed intermittently with
  `assert np.float64(0.0) > 0.1` on `stealer[first_changed] > ABSENT_LEVEL`: CircleCI job 8845
  (main, 2026-12-19 21:41, trial 1, chunk 11) and job 8978 (#429, 2026-12-22, trial 2, chunk 87);
  2 of the last 11 macOS runs. Reruns passed.
- **Status**: Fixed (the owner chose to relax the assertion, 2026-12-22); the engine is unchanged.
- **Priority**: Medium (a red macOS job; no audible defect).
- **Root Cause** (from the two saved recordings and a reproduction): since #422 (2f7a353d3,
  2026-12-19) a start is `start_at_gains`: stop, mute (one-argument volume 0), play, gains. A
  mixer chunk mixed between the play and the gains plays the stealer muted ("late and silent, never
  loud", by design). The stop has already cut the stolen tone, so that chunk holds neither tone.
  The failing trials show chunks at full level for the stolen tone, then one chunk of exact silence
  (stolen 0.000, stealer 0.000, peak 0.000; chunk 87 and chunk 11), then the stealer at 0.934, the
  attack's second chunk, as in passing trials (0.209 then 0.934): the attack began inside the
  silent chunk. The analysis split the trials correctly (not the 2026-12-13 bug). The stolen tone
  was still cut, so `play` straight after `fadeout(10)` still cuts the fade and the voice table's
  one-frame delayed play stays.
  - Reproduced by holding the probe thread after `Channel.play` (a `Channel` subclass sleeping
    after play; the six trials each): 0 ms hold, 6 of 6 trials normal (0.007 / 0.209); 6 ms hold,
    4 of 6 trials silent in both tones (the CI signature); 20 ms hold, 6 of 6.
  - Natural rate on a Mac at load average 95 to 124 (another gate running): 1 of 420 trials had the
    stealer absent. That one (peak 0.897 in the action chunk) is another shape; its recording was not
    kept, so its cause is not established.
- **Test gap**: the assertion "the stealer is in the action chunk" was written when a start was play
  then gains (a chunk between them played loud, never silent). #422 added a mute window and its
  tests covered the loud side (`test_chunks_played_before_their_gains_are_named_louder_and_the_recording_kept`,
  the stalled start), not that this benchmark's ordering assumption now had a silent outcome.
- **Fix**: `steal_cut_the_stolen_voice` (tests/audio/channel_fade_analysis.py): the stolen tone is
  absent from the action chunk and every chunk after it, and the stealer arrives in the action chunk
  or the next and sounds for 8 chunks. Unit tests in tests/audio/test_channel_fades.py cover the
  failing recordings' shape and four planted defects (the stealer never arrives, arrives two chunks
  late, the stolen tone fades instead of cutting, the stealer drops out), each shown red.
- **Defect class**: a real-time ordering assertion that holds only while two calls land in one mixer
  chunk. Sweep: `test_a_delayed_steal_starts_the_stealer_after_the_fades_first_chunk` (covered: it
  asks only that the stealer sounds from the action chunk on, and a fraction of trials may have it
  present in the action chunk); the bus-fade, CRT-skip and stalled-start checks assert levels and
  grid positions, not which chunk a start lands in (covered); `tests/audio/test_live.py` imports only two
  path constants from the analysis module (not affected). The voice-table tests in
  tests/audio/ were not read for chunk-ordering assumptions (uncovered).
