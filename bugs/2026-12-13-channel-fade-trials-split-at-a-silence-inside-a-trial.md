# Channel-Fade Trials Split at a Silence Inside a Trial

- **Description**: `tests/benchmarks/test_channel_fade_relations.py::test_a_delayed_steal_starts_the_stealer_after_the_fades_first_chunk`
  failed on 2026-12-13 in CircleCI job 7461 (#372's `test-python-3-15-macos`, the
  `nox-performance-test` step; #372 touches no audio). The printed trial table had action chunks
  9, 87, 225, 236, 315, 381, and `stealer[first_changed : chunks.stop]` of the table's row 3 was
  one chunk long (stealer level 0.013, below `ABSENT_LEVEL` 0.1). Row 4 was the stealer alone:
  stolen level 0.007, stealer 0.209, exactly the stealer's attack chunk as steal-immediate shows
  it. Numbering: below, "trial N" is the Nth trial the probe played and "row N" the table's;
  rows 3 and 4 are trial 4 and its stealer, and row 2 is trials 2 and 3 merged.
- **Status**: Fixed (branch `fix/channel-fade-trials-split-by-the-probes-schedule`).
- **Priority**: Medium (a false failure of the macOS job; it stops the build step after it).
- **Root Cause** (consistent with the evidence; no recording was kept, so not proven):
  `tests/audio/channel_fade_analysis.py::trial_chunks` took the `TRIAL_COUNT - 1` longest
  silences of at least `TRIAL_SEPARATING_SAMPLES` (100 ms) as the trial separators. Length does
  not tell a separator from a silence inside a trial: in a delayed steal the halt is followed by
  silence until the stealer plays, which a late wake-up of the probe after its one-frame sleep
  stretches, while a starved disk driver shortens a silence between trials (it mixes fewer chunks
  while the game sleeps; `record`'s docstring). In job 7461 the separator after trial 2 was lost
  and the silence inside trial 4 (row 3 to row 4: 225 to 236, about 10 silent chunks, 116 ms)
  taken instead: trials 2 and 3 read as row 2 (87 to 225 is 138 chunks; a trial is 77 to 82
  locally), trial 4 ended at its fade's plateau (row 3) and its stealer became row 4. Two causes
  give this same table: the separator after trial 2 above 100 ms but shorter than trial 4's
  in-trial silence (it lost the ranking), or under 100 ms (not a candidate at all, so the
  in-trial silence filled the fifth place). The old splitter failed both ways; the new one
  splits the first correctly and turns the second into a short recording that `record` records
  again (the old one saw six trials and did not).
- **Triage evidence** (no recording was kept): a made-up recording built from the probe's own
  tones (`made_up_steal_recording` in tests/audio/test_channel_fades.py; six delayed steals,
  trial 4's halt followed by 10 silent chunks, the silence after trial 2 recorded as 9) gives the
  CI table's shape and failure under the old splitter: action chunks 9, 85, 230, 241, 316, 394;
  "trial 3" levels 0.600 / 0.014 and range ending at its action chunk; "trial 4" levels
  0.007 / 0.209 (CI: 0.593 / 0.013 and 0.007 / 0.209). The 10 and 9 chunks were chosen to fit
  the table; a separator of 7 chunks (81 ms, the other cause) gives the identical table under the
  old splitter (the review's check, 2026-12-13).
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
- **Invariant**: a recording splits into exactly `TRIAL_COUNT` trials, each one's first two
  chunks peaking at the case's first tone by an FFT of the test's own (not the splitter's
  `onset_tone`), in order, disjoint and holding every sounding chunk
  (`check_trials_start_where_the_probe_starts_them`; on all four real recordings by
  `test_every_recording_splits_into_its_trials_where_the_probe_starts_them`). Planted, each
  shown to fail it: a merged recording (five trials,
  `test_the_trial_check_fails_a_recording_whose_trials_merged`) and `onset_tone` patched to
  always answer the first tone (six trials, one starting with the stealer,
  `test_the_trial_check_fails_a_splitter_that_ignores_which_tone_follows`). In single-tone cases
  (bus-fade, crt-skip) the onset check is vacuous: every silence of 100 ms or more separates, and
  a stall that long inside a trial adds one, which the count checks catch.
- **Sweep**: `trial_chunks` is the only place in tests/audio, tests/benchmarks, scripts and
  src/glitchygames/audio that splits by silences. `tests/audio/measuring.py::onset_frames`
  splits offline renders (deterministic, no real-time scheduling): not affected.
  `scripts/audio_glitch_probe.py` only reports gaps. Not covered: a separator shorter than
  `TRIAL_SEPARATING_SAMPLES` still merges two trials (unchanged: `record` records again).
- **Evidence capture**: the performance job stored nothing it wrote: `nox-test` stores
  `test-results/` before `nox-performance-test` runs, which had no `store_artifacts`, so job
  7461's `channel-fade-*.md` reports were lost, and the recording lived in pytest's temporary
  folder. Now the steal benchmarks assert inside `recording_kept_on_failure`, which copies a
  failing case's recording to `test-results/channel-fade-failed/channel-fade-<case>.raw` through
  `keep_failed_recording`, the helper `check_on_the_chunk_grid` also uses, and notes the copy on
  the failure. `.circleci/continue_config.yml`'s `nox-performance-test` gathers only the
  channel-fade and logging-cost reports and that folder into `test-results/performance-test/`
  and stores it as `test-results-performance-test` (`when: always`; pinned by
  `test_the_performance_step_stores_only_the_benchmarks_reports_and_kept_recordings`). Not yet
  seen running in CircleCI.
- **Tests**: `test_a_silence_inside_a_trial_longer_than_one_between_trials_does_not_split_it`
  (fails on the old splitter: trial 2 read as `range(75, 202)`), the invariant's three tests
  above, `test_a_benchmark_failure_keeps_its_recording_and_names_it`,
  `test_a_benchmark_that_passes_keeps_nothing`,
  `test_a_tone_starting_at_the_recordings_end_reads_past_it_as_silence`, and
  `test_a_stalled_trial_stays_one_trial` rebuilt on the probe's tones.
