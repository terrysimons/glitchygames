# Channel-Fade Recordings Lost Trials on a Loaded Machine

- **Description**: `tests/audio/test_channel_fades.py` failed 11 tests in the 2026-12-28 gate
  (shuffled seed 3120708285, load average about 80, all in this file, all passing alone):
  `3 recordings of steal-immediate each lost a trial (trial counts 1, 3, 5, of 6)`, steal-delayed
  `(3, 3, 3, of 6)`, and `test_a_start_stalled_on_a_channel_still_fading_is_never_louder_than_its_gains`
  (`0.92 > 0.97`). Earlier gates failed steal-delayed the same way.
- **Cause (measured)**: SDL's disk audio driver writes a chunk and then sleeps a chunk's length of
  wall time. The probe (`tests/audio/channel_fade_probe.py`) slept on the wall clock between its
  actions, so a starved driver thread wrote fewer chunks than the probe's waits meant: the 200 ms
  silences between trials shrank or vanished (trials merged), and the stalled start's
  150 ms play window held fewer chunks than the tone's 20 ms attack needs, so its closing fade began
  before the tone reached full level (levels 0.21, 0.90, 0.92, falling). Reproduced without CPU load
  by slowing the driver: `SDL_DISKAUDIODELAY=30` made steal-immediate record 178 chunks and 1 trial
  of 6 (the gate's counts 1, 3, 5); 12 ms recorded all 6. CPU burners (48 `yes`, 3 runs) did not
  reproduce it on this machine: macOS favors a sleeping thread.
- **Fix**: the probe's waits are `DeviceClock.wait` (`tests/audio/device_clock.py`, shared with `live_pan_probe`), which plays silence of the wanted length on a
  channel of its own and returns when the mixer has mixed it, so a wait is the chunks it asks for
  however slowly they are written. The stalled start's holds use it too. The retry of
  `channel_fade_analysis.record` (3 attempts, a blind retry) is gone: a short recording now
  fails at once naming its trial count. Thresholds and what each test claims are unchanged.
- **Test gap**: the tests were never run against a driver slower than real time; the retry hid the
  mechanism instead of removing it. Now `test_a_disk_driver_far_slower_than_real_time_still_records_every_trial`
  records crt-skip and steal-delayed at `SDL_DISKAUDIODELAY=30` (failed on the old probe).
- **Defect class**: a test that measures a real-time device by its own wall-clock waits.
  Sweep of tests/audio: see below.
- **Why the re-record existed** (`git log -S RECORDING_ATTEMPTS`: b9d0769a2, #190, 2026-11-13): CircleCI's
  Windows job lost a trial twice (2026-11-11 the CRT skip, 5 of 6; 2026-11-13 job 3303's bus fade,
  trials 4 and 5 merged). A stalled driver swallowed a 200 ms silence, and the author took a retry
  because the probe could not see the stall. That reason is the wall-clock wait itself, which the
  DeviceClock removes; a retry also failed three times in a row on 2026-12-28.
- **Sweep result**: `live_restart_probe.py` has no waits of its own (it waits on the channel's state)
  and `live_pan_probe.py` waits on conditions (chunks rendered, channel drained) except its 100 ms
  pause hold, now a DeviceClock wait. No slow-driver delay (30, 120, 400 ms) fails either old probe,
  so neither gets a slow-driver test: they passed before and after.
- **Status**: Fixed
- **Priority**: High (it failed the gate three times)
