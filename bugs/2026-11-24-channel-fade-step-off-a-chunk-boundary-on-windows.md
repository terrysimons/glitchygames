# A Channel-Fade Recording Stepped off a Mixer Chunk Boundary on Windows CI

- **Description**: `tests/audio/test_channel_fades.py::test_the_mixer_changes_a_channels_level_only_between_chunks[steal-delayed]`
  failed on 2026-11-24 in CircleCI's `test-python-3-15-windows` job 5594, #300's first run
  (`fix/midi-reaches-the-midi-manager` at `a4398e67`), after 7.77 s:
  `assert all(step % DEFAULT_BUFFER_SAMPLES == 0 for step in steps)` was false, so at least one
  level step in the steal-delayed recording fell off a 512-frame mixer chunk boundary. The
  assertion before it (`steps.size > 0`) held. #300 touches MIDI event routing only; its next run
  (`f32ba3d3`) passed on Windows.
- **Second sighting** (2026-11-28): the `[bus-fade]` case, CircleCI job 6450 (#337 at `355ccbec3`,
  which touches only `scripts/ai_behaviour/` and two tests), after 18.3 s, in the fixed-order
  Windows machine 2. This time `steps` were all on the grid and the last assertion failed: a
  discontinuity spike off `{0, 511}` within its chunk. Nothing was kept or printed. #337's rerun
  of the failed job is the record of whether it repeats.
- **Third sighting** (2026-12-18): `[bus-fade]` again, CircleCI job 8588 (#415's run, workflow
  `66948d90`, Windows machine 0, fixed order, 8.2 s; #415 touches no audio), the first failure
  with the evidence capture: `off the 512-frame chunk grid: 448 (frame 134229: chunk 262 + 85,
  frame 134230: chunk 262 + 86, ...) of 465 steps, 0 spikes. The recording is 278528 frames, 544
  whole chunks`. The recording was kept (`test-results/channel-fade-failed/channel-fade-bus-fade.raw`
  in the job's artifacts); it is analysed below.
- **Status**: Fixed for the cause found in job 8588 (branch
  `fix/bus-fade-off-the-chunk-grid-on-windows`; the owner chose the root-cause fix, 2026-12-18).
  Three sightings (jobs 5594, 6450, 8588). Job 6450's off-grid spike is not explained by this
  cause and stays open: a further sighting of a spike, with steps on the grid, is a new bug record.
- **Priority**: Medium (it fails a split Windows job and costs a run).
- **What the test checks**: the module docstring says the recordings (made in a child process on
  SDL's disk audio driver, which sleeps a buffer's length per chunk) assert "only what holds
  however the machine is loaded"; where a level changes is one of those. The failure says that
  premise did not hold once on a Windows runner.
- **Root Cause** (job 8588, proven from its kept recording and reproduced exactly): the probe
  starts each tone with two calls, `Channel.play` and then `Channel.set_volume(left, right)`
  (`channel_fade_probe.start`, the same order as the engine's `VoiceTable._start`). The
  two-argument gains do not survive a play, so every chunk the mixer thread mixes between the two
  calls plays at gain 1.0 on both sides, sqrt(2) (+3 dB) above the centered gains. In job 8588 the
  probe's main thread was held between the calls across three mixer chunks (at least about 23 ms):
  trial 4's chunks 261 to 263 have levels 0.296, 1.323 and 1.414 of the centered full level, where
  every other trial has 0.209, 0.934, 0.998; the gains land at chunk 264, on the grid. The "448
  off-grid steps" are not level steps: they are the louder tone's own sample-to-sample slope,
  which exceeds `own_largest_step` (computed at the centered gain: 0.0222; the loud chunks reach
  1027/32768 = 0.0313) on 448 frames of chunks 262 (198) and 263 (250), in runs around each zero crossing. The recording itself is
  healthy: whole chunks (544, remainder 0), six trials split where the probe starts them, no
  off-grid spike, every level after the fade one of the frame gains. So the disk driver lost or
  repeated nothing, and the mixer changed no level inside a chunk.
  - Reproduced on macOS by holding the probe's main thread between the two calls of trial 4 only
    (`.ledger/triage-tools/bus-fade/hold_between_play_and_gains.py`): 0 and 6 ms pass; 16 ms gives
    one loud chunk and `198 (frame ...: chunk 247 + 85, ...) of 216 steps`; 30 ms gives two loud
    chunks plus the louder attack chunk, levels 0.296, 1.323, 1.414, and exactly CI's message
    shape: `448 (... chunk 247 + 85, chunk 247 + 86, ...) of 465 steps, 0 spikes`, whole chunks.
    The offset 85 is where the tone's slope first exceeds the threshold in the attack's second
    chunk, the same on every run.
  - What survives a play, measured (pygame-ce 2.5.8, SDL_mixer 2.8.2, disk driver;
    `what_survives_a_play.py`): a one-argument `set_volume(0.5)` survives (peak 8191); the
    two-argument `set_volume(0.5, 0.5)` is dropped by a play after the sound ended, after a
    fadeout, and while it still plays (16383 each, gain 1.0). The docstrings that say "pygame
    resets volume on play" (`voices.py` `_start`, `channel_fade_probe.start`) are imprecise: only
    the two-argument (panned) form is dropped.
  - Not reproduced naturally: 20 unmodified bus-fade recordings (120 starts) under 32 busy loops
    on a 16-core Mac showed no loud chunk. Why the Windows runner's probe thread is held 23 ms or
    more between two Python calls is not measured (a saturated runner descheduling it for one or
    two scheduler quanta is the likely reading, unverified).
  - Job 5594 (steal-delayed, the `steps` assertion) fits the same cause (the 2026-11-24 triage
    held 16 ms on the stealer's start and failed steal-delayed the same way) but its recording was
    not kept: inferred, not proven. Job 6450 (steps on the grid, one spike off it) does not fit:
    a loud chunk makes off-grid steps and no off-grid spike (0 in job 8588 and in the 30 ms
    reproduction), so 6450 stays unexplained.
- **Test gap**: the failure does not print the offending step positions or their offsets within a
  chunk, so one off-grid step and a whole shifted recording look the same. The recording is made
  under pytest's temporary folder (`channel_fade_analysis.recording_directory`), so CI does not
  keep it, and job 5594's artifacts hold no `channel-fade-<case>.md` trial report either.
  (Closed 2026-11-28 by the evidence capture below; job 8588 kept its recording.) The gap that let
  the cause exist (2026-12-18): no check covers a chunk louder than its voice's gains. The level
  test (`test_a_bus_fade_reaches_the_channel_as_per_chunk_gain_steps`) reads only the chunks after
  the action, and passes on job 8588's recording; the grid check measures steps against a
  threshold made at the centered gain, so a louder tone trips it as hundreds of "steps" and the
  message reads as a mixer fault. Nothing in the probe or in `tests/audio/test_voices.py` holds the
  thread between play and gains, so the order was never tested against a late caller, and
  `test_voices.py` (lines 119, 321, 692 and 1023 at the 2026-11-24 triage) pins the play-then-gains
  order.
- **Baseline**: two trial reports from a passing macOS run (2026-11-20, the overnight audit's
  benchmark run) are kept beside this record, in
  `bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows/`:
  `macos-2026-11-20-channel-fade-steal-delayed.md` and `...-steal-immediate.md`. They were written
  by `tests/benchmarks/test_channel_fade_relations.py` (run only under `--benchmark-only`) from the
  same recorded cases: each trial's action chunk, the stolen and stealer levels, and whether the
  stealer sounds from then on. A failing Windows recording's trials can be set against them.
- **Healthy baseline** (macOS, 2026-11-28, all four cases): every recording is whole 512-frame
  chunks (235,520 to 256,512 frames, remainder 0), every step at offset 0 and every spike at 0 or
  511.
- **Evidence capture (done, 2026-11-28)**: `check_on_the_chunk_grid`
  (tests/audio/channel_fade_analysis.py) replaces the two bare `all(...)` asserts. A failure names
  every off-grid step and spike as `frame F: chunk C + offset`, gives the recording's length in
  chunks (and any leftover frames), and copies the recording to
  `test-results/channel-fade-failed/channel-fade-<case>.raw`, which CI stores. Planted on a real
  bus-fade recording with 3 frames cut inside chunk 100, it reports every later position at
  offset 509 and "500 chunks and 509 frames (not whole...)": a lost partial chunk shows as one
  offset shared by everything after it. `test_every_recording_is_whole_mixer_chunks` checks the
  premise every chunk-counting check here rests on, so a shifted recording fails as a recording.
- **Solution** (the owner chose the root-cause fix, 2026-12-18; the triage's options were this,
  making only the probe race-free, or a test-side tolerance): one start for the engine and the
  probe, `glitchygames.audio.voices.start_at_gains(channel, sound, loops=..., gains=...)`:
  `Channel.stop()`, the one-argument `set_volume(SILENT_UNTIL_THE_GAINS)` (0.0), `Channel.play`,
  then the two-argument gains. `VoiceTable._start` (with `_gains`, shared with `_apply_gains`) and
  `channel_fade_probe.start` call it.
  - Why each step (measured, pygame-ce 2.5.8 and SDL_mixer 2.8.2, sources read at those tags):
    pygame-ce's two-argument `set_volume` is `Mix_SetPanning` plus `Mix_Volume(128)`, and
    SDL_mixer removes a channel's effects when a play replaces or follows its sound; the
    one-argument volume survives a `Channel.play` (0.0 before, 0.0 after), while `Sound.play`
    sets it to full (0.0 before, 1.0 after: `pgSound_Play` calls `Mix_Volume(channel, 128)`), so
    `replay/silence.py`'s note holds for `Sound.play`. The two-argument gains after the mute play
    at exactly their gain (8159 for 0.5).
  - Why the stop: a fade-out still running on the device undoes the mute, at every chunk it mixes
    and again when it ends. SDL_mixer's `mix_channels` writes a fading channel's volume each chunk
    (`fade_volume` scaled by the time left) and puts the pre-fade level back at the end
    (`Mix_Volume(i, fade_volume_reset)`), and the sound a play starts inherits that volume.
    Measured (`fade_finishing_before_the_play.py`, gains 0.5 = 8159): mute, then a 100 ms hold
    (the 50 ms fade ends), play and a 30 ms hold gave three chunks at 16383 (gain 1.0); the review
    (2026-12-19) measured a 20 ms hold, with the fade still running, at four chunks of 13055, and
    the old sound's own fade tail at 13695 (the mute had cleared its pan). With the stop first,
    none above 8159 at 0, 20 or 80 ms. A committed test pins it on real audio:
    `test_a_start_stalled_on_a_channel_still_fading_is_never_louder_than_its_gains`
    (`channel_fade_probe.record_stalled_start`: a start on a channel 0 ms into a 500 ms fadeout, held
    30 ms after the mute and after the play). Without the stop it failed three runs out of three
    (4 or 5 chunks at 1.315 to 1.392 of the gains); with it, three passes. A play replaces a
    playing sound at once anyway, so the stop cuts nothing the play would have kept, and pygame's
    end callback runs for the old sound either way.
  - Effect: a start the mixer thread runs into the middle of is late by those chunks and silent in
    them, never loud. With every probe case held 30 ms after each play
    (`hold_after_every_play.py`), all four recordings pass the grid, whole-chunks, trial and
    loudness checks (before the fix the same stall gave job 8588's message exactly).
  - Docs: the impl spec's 7.2 (which said pygame resets volume on play),
    `docs/architecture/sound.md` ("Voices, channels and buses") and the probe's and `_start`'s
    docstrings now give the order and why.
- **Invariant** (the class's conservation check): no chunk is louder than its tone's gains.
  `check_no_chunk_louder_than_its_gains` (tests/audio/channel_fade_analysis.py) fails a recording
  with any chunk's peak above a centered tone's full level (plus `LEVEL_TOLERANCE`), naming each
  and keeping the recording; it runs on all four real recordings. On job 8588's recording it fails
  with `2 chunks louder than their tone's gains ...: chunk 262 at 1.414, chunk 263 at 1.414`. At
  the voice table, every start is checked at the play itself: the channel idle and at volume 0
  before it and at 0 after it (`StartWatchingChannel`), for an idle channel, one the device still
  plays, one the device still fades and a delayed steal.
- **Sweep** (2026-11-28): all four cases share the test and now the check. The level and plateau
  tests read levels per chunk from the file's start (`chunk_levels`, `trial_chunks`), so a shifted
  recording blurs them too: the whole-chunks test covers that premise for all of them. Outside
  these tests, `find_discontinuities` is used only by its own tests.
- **Sweep** (2026-12-18), the defect class "a channel's gains set after its play, so chunks mixed
  between play at the gains the play left": `channel_fade_probe.start` (every case: bus-fade and
  crt-skip once per trial, both steal cases twice; uncovered, the cause here);
  `VoiceTable._start` in `src/glitchygames/audio/voices.py` (product, uncovered: the play, then
  `_apply_gains`; now `start_at_gains`); `audio/live.py` `_play_chunk` sets full gains before its
  play, and its chunks carry their own gains, so nothing it plays can pass full: not in the class,
  not routed through the helper (its mute would put a silent gap into a live stream whenever the
  mixer ran between the calls, and its chunk-holding order is the module docstring's contract);
  `live.py`'s stranded-chunk play is muted by the chunk's own volume and stopped at once;
  `live_pan_probe`'s `NEXT_USER` play wants full gains. No other `play` near a `set_volume` in
  src/, tests/ or scripts/ (searched both orders, three lines either side).
- **Kept evidence** (outside the repository, gitignored): job 8588's recording, step output,
  junit and artifact list, and the hold reproductions, in the main checkout's
  `.ledger/triage-tools/bus-fade/job8588/`; the triage tools beside it.
- **Tests**: `test_a_recording_on_the_chunk_grid_passes_and_keeps_nothing`,
  `test_an_off_grid_step_is_named_with_its_chunk_and_offset_and_the_recording_kept`,
  `test_a_recording_of_part_chunks_is_named_as_one` (made-up recordings, no audio), and
  `test_every_recording_is_whole_mixer_chunks`. The fix (2026-12-18):
  `test_a_starting_voice_is_silent_on_its_channel_until_its_gains_are_set` (tests/audio/test_voices.py,
  four starts; failed first on all four: `(False, 1.0, 1.0)` for the idle channel, `(True, 1.0,
  1.0)` for the others, against `(False, 0.0, 0.0)`),
  `test_no_chunk_of_a_recording_is_louder_than_its_tones_gains` (all four cases),
  `test_a_recording_at_its_tones_gains_passes_the_loudness_check_and_keeps_nothing` and
  `test_chunks_played_before_their_gains_are_named_louder_and_the_recording_kept` (made-up), and
  `test_a_start_stalled_on_a_channel_still_fading_is_never_louder_than_its_gains` (real audio, the
  stop's own test, 2026-12-19).
- **Reporter**: The coordinator (Ledger), from CircleCI job 5594.
- **Date Reported**: 2026-11-24
- **Files**: `src/glitchygames/audio/voices.py` (`start_at_gains`, `VoiceTable._start`),
  `tests/audio/test_voices.py`, `tests/audio/voice_support.py`, `tests/audio/test_channel_fades.py`,
  `tests/audio/channel_fade_analysis.py`, `tests/audio/channel_fade_probe.py`,
  `src/glitchygames/audio/diagnostics.py`
  (`DEFAULT_BUFFER_SAMPLES`, `find_discontinuities`).
