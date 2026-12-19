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
- **Status**: Open; cause found for job 8588 (below), fix not chosen. Three sightings (jobs 5594,
  6450, 8588). Job 6450's off-grid spike is not explained by this cause.
- **Priority**: Medium (it fails a split Windows job and costs a run).
- **What the test checks**: the module docstring says the recordings (made in a child process on
  SDL's disk audio driver, which sleeps a buffer's length per chunk) assert "only what holds
  however the machine is loaded"; where a level changes is one of those. The failure says that
  premise did not hold once on a Windows runner.
- **Root Cause** (job 8588, proven from its kept recording and reproduced exactly): the probe
  starts each tone with two calls, `Channel.play` and then `Channel.set_volume(left, right)`
  (`channel_fade_probe.start`, the same order as the engine's `VoiceTable._start`). The
  two-argument gains do not survive a play, so every chunk the mixer thread mixes between the two
  calls plays at gain 1.0 on both sides, sqrt(2) (+3 dB) above the centred gains. In job 8588 the
  probe's main thread was held between the calls across three mixer chunks (at least about 23 ms):
  trial 4's chunks 261 to 263 have levels 0.296, 1.323 and 1.414 of the centred full level, where
  every other trial has 0.209, 0.934, 0.998; the gains land at chunk 264, on the grid. The "448
  off-grid steps" are not level steps: they are the louder tone's own sample-to-sample slope,
  which exceeds `own_largest_step` (computed at the centred gain: 0.0222; the loud chunks reach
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
  threshold made at the centred gain, so a louder tone trips it as hundreds of "steps" and the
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
- **Solution**: Not chosen (the owner's). The recording was whole chunks, so the 2026-11-28
  reading (a disk driver losing part of a chunk) is ruled out for job 8588. Options, from the
  2026-12-18 triage (`.ledger/briefs/item-bus-fade-off-grid-triage-report.md` in the main
  checkout):
  - Recommended: one start-at-gains helper for the engine and the probe that can never be loud:
    a one-argument `set_volume(0.0)` before `play` (it survives the play, measured), then the
    two-argument gains (they replace it: measured, the tone then plays at exactly the two-argument
    gain). A stall between the calls then delays the start by silent chunks instead of playing
    them at full gain; measured with a 30 ms hold (`silent_until_gains.py`): the first sounding
    chunk comes two chunks later than with no hold and is already at 8159 (gain 0.5); none louder. `VoiceTable._start` and `channel_fade_probe.start` both use it; the docstrings' "pygame
    resets volume on play" is corrected; the invariant "no chunk louder than its voice's gains"
    becomes a check on every recording (each trial's chunks at most the centred full level) and a
    `test_voices.py` regression with the thread held between the calls, proven to fail first.
  - Smaller: only the probe made race-free. Removes the flake but leaves the engine's start
    audible: the 2026-11-24 triage measured +23 dB on a held engine start.
  - Not recommended: a test-side tolerance (ignore a trial's first chunks, or measure steps
    against the observed level). It hides the engine bug and the next real off-grid step.
- **Sweep** (2026-11-28): all four cases share the test and now the check. The level and plateau
  tests read levels per chunk from the file's start (`chunk_levels`, `trial_chunks`), so a shifted
  recording blurs them too: the whole-chunks test covers that premise for all of them. Outside
  these tests, `find_discontinuities` is used only by its own tests.
- **Sweep** (2026-12-18), the defect class "a channel's gains set after its play, so chunks mixed
  between play at the gains the play left": `channel_fade_probe.start` (every case: bus-fade and
  crt-skip once per trial, both steal cases twice; uncovered, the cause here);
  `VoiceTable._start` in `src/glitchygames/audio/voices.py` (product, uncovered: the play, then
  `_apply_gains`); `audio/live.py` `_play_chunk` sets full gains before its play, and a play leaves
  full gains, so it is right by construction (covered); `live_pan_probe`'s `NEXT_USER` play wants
  full gains (covered). Not checked: `replay/silence.py`'s claim that `Sound.play()` gives a channel
  full volume again (the one-argument volume survived `Channel.play` here; `Sound.play` was not
  measured).
- **Kept evidence** (outside the repository, gitignored): job 8588's recording, step output,
  junit and artifact list, and the hold reproductions, in the main checkout's
  `.ledger/triage-tools/bus-fade/job8588/`; the triage tools beside it.
- **Tests**: `test_a_recording_on_the_chunk_grid_passes_and_keeps_nothing`,
  `test_an_off_grid_step_is_named_with_its_chunk_and_offset_and_the_recording_kept`,
  `test_a_recording_of_part_chunks_is_named_as_one` (made-up recordings, no audio), and
  `test_every_recording_is_whole_mixer_chunks`.
- **Reporter**: The coordinator (Ledger), from CircleCI job 5594.
- **Date Reported**: 2026-11-24
- **Files**: `tests/audio/test_channel_fades.py`, `tests/audio/channel_fade_analysis.py`,
  `tests/audio/channel_fade_probe.py`, `src/glitchygames/audio/diagnostics.py`
  (`DEFAULT_BUFFER_SAMPLES`, `find_discontinuities`).
