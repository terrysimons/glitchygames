# Channel-Fade Trials Split at a Silence Inside a Trial

- **Description**: `tests/benchmarks/test_channel_fade_relations.py::test_a_delayed_steal_starts_the_stealer_after_the_fades_first_chunk`
  failed on 2026-12-13 in CircleCI job 7461 (#372's `test-python-3-15-macos`, the
  `nox-performance-test` step; #372 touches no audio). The printed trial table had action chunks
  9, 87, 225, 236, 315, 381, and `stealer[first_changed : chunks.stop]` of "trial 3" was one chunk
  long (stealer level 0.013, below `ABSENT_LEVEL` 0.1). "Trial 4" was the stealer alone: stolen
  level 0.007, stealer 0.209, exactly the stealer's attack chunk as steal-immediate shows it.
- **Status**: Fixed (branch `fix/channel-fade-trials-split-by-the-probes-schedule`).
- **Priority**: Medium (a false failure of the macOS job; it stops the build step after it).
- **Root Cause**: `tests/audio/channel_fade_analysis.py::trial_chunks` took the
  `TRIAL_COUNT - 1` longest silences of at least `TRIAL_SEPARATING_SAMPLES` (100 ms) as the trial
  separators. Length does not tell a separator from a silence inside a trial: in a delayed steal
  the halt is followed by silence until the stealer plays, and a late wake-up of the probe after
  its one-frame sleep stretches it (job 7461: about 10 chunks, 116 ms), while a starved disk
  driver shortens a silence between trials (it mixes fewer chunks while the game sleeps;
  `record`'s docstring). In job 7461 the in-trial silence of trial 4 outlasted the separator
  after trial 2, so that separator was dropped and the in-trial one taken: trials 2 and 3 read as
  one (87 to 225 is 138 chunks; a trial is 77 to 82 locally), "trial 3" ended at its fade's
  plateau and its stealer became "trial 4".
- **Triage evidence** (no recording was kept): a made-up recording built from the probe's own
  tones (`made_up_steal_recording` in tests/audio/test_channel_fades.py; six delayed steals,
  trial 4's halt followed by 10 silent chunks, the silence after trial 2 recorded as 9) gives the
  CI table's shape and failure under the old splitter: action chunks 9, 85, 230, 241, 316, 394;
  "trial 3" levels 0.600 / 0.014 and range ending at its action chunk; "trial 4" levels
  0.007 / 0.209 (CI: 0.593 / 0.013 and 0.007 / 0.209). Which separator was short in CI (below
  100 ms, or above it but shorter than the in-trial silence) cannot be told without the
  recording; both give this split.
- **Test gap**: `trial_chunks`' only test of an in-trial silence (`test_a_stalled_trial_stays_one_trial`)
  had every separator (300 ms) longer than the stall, so the ranking's premise, that separators
  always outlast in-trial silences, was never tested against a shortened separator, though
  `record`'s docstring already named the disk driver shortening them. Its recordings were DC
  levels, not the probe's tones, so nothing could tell a trial's start from a stealer's.
- **Solution**: split by the probe's schedule, read from the recording itself. The probe starts
  every trial, and only a trial, by playing the case's first tone (`tones_for(case)[0]`) on a
  silent channel; inside a trial a silence is followed by the stealer or by nothing. So a silence
  of at least `TRIAL_SEPARATING_SAMPLES` separates trials when the case's first tone starts after
  it (`onset_tone`: the strongest of the case's tones in the chunk's length from the onset, the
  same Hann-window DFT as `chunk_levels`, now shared as `tone_amplitudes`), whatever its length.
  `trial_chunks` and `trial_report_rows` take the case. Rejected: the probe's trial period
  (wall-clock spacing is what a stalled disk driver distorts: CI spacings 66 to 80 chunks against
  77 to 82 locally), and a marker the probe writes (it would change the recording every step,
  grid and level check measures).
- **Invariant**: every recorded trial starts with the case's first tone, trials are in order,
  disjoint and hold every sounding chunk
  (`test_every_recorded_trial_starts_with_the_cases_first_tone`, on all four real recordings).
  Planted: the old splitter on the job-7461 shape gives start tones 440, 440, 440, 660, 440, 440.
- **Sweep**: `trial_chunks` is the only place in tests/audio, tests/benchmarks, scripts and
  src/glitchygames/audio that splits by silences. `tests/audio/measuring.py::onset_frames`
  splits offline renders (deterministic, no real-time scheduling): not affected.
  `scripts/audio_glitch_probe.py` only reports gaps. Not covered: a separator shorter than
  `TRIAL_SEPARATING_SAMPLES` still merges two trials (unchanged: `record` records again).
- **Evidence capture**: the performance job stored nothing it wrote: `nox-test` stores
  `test-results/` before `nox-performance-test` runs, which had no `store_artifacts`, so job
  7461's `channel-fade-*.md` reports were lost. `.circleci/continue_config.yml`'s
  `nox-performance-test` now stores `test-results/` as `test-results-performance-test`
  (`when: always`). Still not kept: a failing benchmark's recording (it lives in pytest's
  temporary folder); a follow-up could copy it to `test-results/channel-fade-failed/` as
  `check_on_the_chunk_grid` does.
- **Tests**: `test_a_silence_inside_a_trial_longer_than_one_between_trials_does_not_split_it`
  (fails on the old splitter: trial 2 read as `range(75, 202)`),
  `test_every_recorded_trial_starts_with_the_cases_first_tone[*]`,
  `test_a_tone_starting_at_the_recordings_end_reads_past_it_as_silence`, and
  `test_a_stalled_trial_stays_one_trial` rebuilt on the probe's tones.
