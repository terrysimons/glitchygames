# Driver Comparison

The test suite draws in software on SDL's `dummy` video driver, which has no window. The
platform's own driver (macOS `cocoa`, Windows `windows`, Linux `wayland` or `x11`) draws through
the same code, and the engine presents opaque frames, so every test should show the same pixels
on both. When they differ, the engine depends on the driver: on macOS a display with per-pixel
alpha once showed black frames (BUGS.md #142) and a black box around the player during
Clockwork Keep's elevator ride (BUGS.md #189), neither visible on `dummy`.

## Every local run compares

Outside CI, `uv run pytest` (and `nox -s test`) runs the suite twice at once:

1. on `dummy`, in the pytest process and its xdist workers, with coverage and the 99% gate as
   always;
2. on the native driver, as a child pytest run with the same arguments, running only the tests
   marked `draws_frames` (the others have no frame to compare; see below). The usual workers are
   split between the two runs (the native run gets two thirds: it is slower per test), so the
   machine is no busier than for one run.

The native run's windows are hidden (`tests/hidden_test_windows.py`): a shown window under the
pointer, or holding the keyboard, receives the machine's mouse and keys as events, which reached
tests (BUGS.md #225). A hidden window draws and presents the same pixels and receives no input.
`GLITCHYGAMES_SHOW_TEST_WINDOWS=1` shows them again, to watch a run; the same holds for any run on
a real driver (`SDL_VIDEODRIVER=cocoa uv run pytest ...`, `nox -s compare-drivers`).

Both runs record a fingerprint (size and SHA-256 of the RGB bytes, as the window shows them) of
every frame each test presents (`src/glitchygames/testing/frame_fingerprints.py`). When both have
finished, the frames are compared (`src/glitchygames/testing/frame_comparison.py`; its command line
is `scripts/compare_driver_frames.py`). Any difference, or a
failure in the native run, fails the run; the differing tests are re-run on both drivers to save
the frames around each first difference (five before and five after) as PNG files with a
difference image of each (the baseline dimmed to grey, differing pixels magenta) under
`test-results/driver-comparison/pytest/`. The window is also one side-by-side animation, native |
dummy | difference in each frame, so the two drivers stay in step:
`window-side-by-side-game-speed.apng` (each gap the dummy run's served frame time to the next
present, at least 17 ms: in a test whose clock never moves, every gap) and
`window-side-by-side-250ms.apng`, both holding the
last frame for a second before they loop. Above the frames, a title bar names the test (and the
seed of a shuffled run), and each panel's caption states what that run recorded: driver, refresh
rate ("n/a" on dummy), configured FPS ("uncapped" for 0, "n/a" without an engine) and resolution.
Each panel is stamped with its present and served game time, and the first differing frame has a
red border; the saved PNGs stay as recorded. A re-run stops its test once those frames are saved, as
a skip (a test cannot skip ahead to its difference, but need not play on past it); only a window
that reaches the test's final frame runs the test to its end, saving the final frames too. The
terminal summary names every file and the native run's log.

The comparison is off, and the summary says why, in CI (`CI=true`), with `--dummy-only` (fast
iteration), when `SDL_VIDEODRIVER` or `SDL_AUDIODRIVER` is set (that driver runs alone), and on a
Linux machine without a display.

!!! warning "Stopping a child run leaves nothing running"
    The native run and the image re-runs are stopped (an interrupted run, a timeout, the end of the
    session) as Ctrl-C stops a pytest run: SIGINT to the run's process group first, which every
    xdist worker turns into an orderly `KeyboardInterrupt`, so each test's cleanup runs; SIGTERM,
    then SIGKILL, follow a run that does not end. SIGTERM first, as before, killed the workers at
    once, and a child a test had started in a session of its own was left running (BUGS.md #275).
    Each child run also has a temporary directory of its own (`--basetemp`, under the system's
    temporary directory); when it ends, any process naming it, left by a worker that died outright,
    is killed and listed in the summary (`left running by the cocoa run (now killed): ...`).

## Tests whose frames vary

A test whose frames are not expected to match between runs or drivers is marked
`@pytest.mark.frames_vary(reason=...)`: it is listed with its reason and not compared. Today
these are a session recorded through the real frame loop (each frame moves by its measured frame
time), watched replays of a live session (the overlay shows the live window's mouse focus, which
`dummy` always reports and a background window does not have) and a test that switches the
display back to the run's driver part way through.

## Seeded tests play the same game in every run

A seeded test runs a fresh seed every run, then every seed that once failed it (the owner's rule).
It takes them from one helper, `src/glitchygames/testing/regressed_seeds.py` (its docstring is
the contract), never from `random.SystemRandom`, `secrets` or `os.urandom` itself: each run of a
comparison is a process of its own, so a seed a test draws itself is another one in each run, and
the runs play different games. That failed comparisons with every test passing (417 frames
against 402, `bugs/2026-12-16-driver-comparison-compared-two-different-games.md`).

A comparison draws one key and gives it to all its runs, and each fresh seed is derived from the
key and the test's node id: the same seed in every run of that comparison (the native run, xdist's
workers in any order, the re-runs that save images, the Linux container), and new games in the
next comparison, which draws a new key. A plain run draws from the system. The key travels as:

- `GLITCHYGAMES_FRESH_SEED_KEY`: a local run's comparison sets it in its environment, which its
  workers and child runs inherit. Only that: a local run's comparison takes the key from
  `--fresh-seed-key`, else draws a new one, never from the variable (one exported in a shell
  would fix every comparison's games);
- `--fresh-seed-key KEY`: `nox -s compare-drivers` passes it to every run (an environment
  variable would not reach the container). It wins over the variable.

Both summaries (the local run's and `nox -s compare-drivers`') name the key, and for each test
that differed the command that plays its game again, `pytest --no-cov --fresh-seed-key=KEY
'NODE ID'`: a fresh case that differs passed, so no failure named its seed. Run locally, the
command is a comparison again, and every run of it (both drivers, the image re-runs) and its
summary keep that key, so it shows the differences of the game it compared. `--no-cov` makes its
exit status the test's (one test never reaches the coverage floor). A failing seeded test names its
seed and where to save it, in the console and in its JUnit failure (CI's test results), by an
exception, an assertion or `pytest.fail`.

A saved seed is used as it is: a key changes only the fresh case. A drawing test's module that
draws a seed itself fails `test_no_drawing_test_draws_its_own_seed`
(`tests/test_unseeded_randomness_guard.py`).

## The `draws_frames` marker

A test **draws** when, from the start of its setup to the end of its body, it presents a frame
(`pygame.display.flip` or `update`), or it leaves the display showing a picture other than the
canvas at the display's size (every test starts on the canvas: `tests/display_canvas.py`). Those
are the two things a comparison compares, so only those tests have frames that can differ. Each
carries `@pytest.mark.draws_frames`; in a parametrized test whose cases differ, each drawing case
carries it through `pytest.param(..., marks=pytest.mark.draws_frames)`. A test whose frames vary
and that draws carries both markers. The comparison's runs pass the frame fingerprints plugin's
`--draws-frames-only`, which runs only the marked tests (after any `-m` of yours): about 850 of
the suite's 30,900. In a local run the dummy side records only those tests too
(`--frame-fingerprints-drawing-only`), so the summary lists no test as recorded on one driver
only for drawing nothing; a run of files with no drawing tests says "no drawing tests selected:
nothing to compare" and passes.

The marker cannot go stale: every run (CI too, every driver) checks each test whose body passed,
and fails it when the marker disagrees with what it did:

- `... draws without the draws_frames marker (presented 3 frame(s)): add @pytest.mark.draws_frames`
  (or "left a picture other than the blank screen");
- `... is marked draws_frames but draws nothing (no present, and it leaves the blank screen):
  remove the marker`.

Each run also lists its disagreements in `test-results/frame-markers.txt`. To mark many tests at
once, run the suite with `--frame-markers-report-only` (it lists without failing), then `uv run
python -m scripts.mark_drawing_tests`, which adds the markers the list asks for (and names
markers to remove by hand), and `ruff format` the changed files. A pytest that a test starts
(pytester, a tool's run) is not checked. The check costs about 0.75 ms per test that presents
nothing (a read and a SHA-256 of the display; it keeps only the blank screen's digest per size).
The contract is `src/glitchygames/testing/frame_fingerprints.py`'s docstring; the
decisions are in `plans/2026-11-22-compare-drivers-only-drawing-tests.md`.

### Live frames run on a fixed frame time

Live play gives scene logic each frame's measured time (`LiveSources.frame_seconds`), so a frame
drawn after a slow frame on a busy machine differs from the same frame on an idle one: Zombies'
stage-2 playback test moved its TV static about one run in four under load
(`bugs/2026-12-13-live-test-frames-run-on-measured-frame-time.md`). So the test harness serves
every test's live frames the fixed `FRAME_SECONDS` (1/60 s), from its setup to its teardown, in
every live loop it runs in process (`start()`, `run_frame_step`, `GameHost.run_async`,
`step_finishing`): `tests/live_frame_time.py`. A replay's frames still take the recording's dt.

A test about real frame timing opts out with `@pytest.mark.measured_frame_time(reason=...)`. Its
frames then vary with the machine's load, so one that draws must also carry
`frames_vary(reason=...)`, or the harness fails it at setup:

- `... is marked measured_frame_time and draws_frames: its live frames take their measured time,
  so its frames vary with the machine's load; mark it frames_vary(reason=...) too, or drop
  measured_frame_time so the harness serves it FRAME_SECONDS`.

A game a test runs in a child process measures its own frames; its frames are not recorded here.

## On demand: `nox -s compare-drivers`

The session compares every driver configuration available on this machine with every other, an
N-way matrix (`scripts/driver_configurations.py` lists them and finds which run here):

| Configuration | What runs | Needs |
| --- | --- | --- |
| `dummy` | SDL's windowless driver, run twice (a test whose frames differ between those runs is nondeterministic: it should be marked) | nothing; always the baseline |
| `cocoa` (`windows`, `wayland`, `x11`) | the platform's own driver | its platform (Linux: `WAYLAND_DISPLAY` or `DISPLAY`) |
| `x11-macos` | x11 on this Mac, drawing on XQuartz, through SDL built with x11 | macOS, XQuartz, a C compiler and make |
| `x11-linux` | x11 in the Linux container of `nox -s test-linux-x11`, forwarded to XQuartz over TCP | macOS, XQuartz (TCP enabled), Docker |

Every run runs only the tests marked `draws_frames` (above). The runs go one after another with
four workers each (the container's too), so the machine stays usable; `-- --workers N` sets another count, and `-- --workers auto` uses every core. The pre-push
hook passes `--workers auto`: a push is waited for, and on a 16-core Mac its three runs took 10
minutes instead of 19, with every configuration agreeing and nothing more varying between the dummy
runs (measured 2026-11-13). It also passes `--skip-when-frames-cannot-change`: a push that changes
only plans, docs, the replay ledger's rows, CI configuration or Markdown at the repository's root
cannot change a frame a test presents, so the comparison is skipped and says why (an allowlist:
any other path, a new directory included, is compared; outside a push it always runs).
`nox -s compare-drivers -- --drivers dummy,cocoa,x11-macos` chooses configurations
(`dummy` is always added: it is the baseline; one that cannot run here is refused with the
reason), and other arguments select tests (`-- tests/scenes`). The tests that differ anywhere are
re-run on every configuration saving the frames around their first difference (stopping once
they are saved, as above), and every differing pair gets both PNG files and a difference image under
`test-results/driver-comparison/nox/differences/<first>-vs-<second>/`.

The report, `test-results/driver-comparison/nox/matrix.md` (and `matrix.json`), holds each
run's time, a summary row per pair (tests compared, how many differ, by kind: pixels, size,
present count, display, outcome), the patterns of agreement ("cocoa differs from all others",
"x11-macos and x11-linux differ from dummy and cocoa"), a table per test file and, folded per
file, a row per test with a cell per pair: `agree`, `n/a` (not recorded by both) or the first
differing frame's index and kind with the differing pixel count linked to the difference image.
The session prints the pair summary and the patterns at the end. It reports; it never fails on
a difference.

It fails when a run recorded no test, naming the run: arguments that make pytest run nothing and
exit 0 (`-- --help`, `-- --collect-only`) reach every run, and a report of empty runs would say
every configuration agrees. It fails too when a pytest run cannot run at all. A comparison that
fails or is interrupted never replaces the last complete one: while a comparison runs, the last
complete one waits in `test-results/driver-comparison/nox-previous/`, and it goes back to
`test-results/driver-comparison/nox/` when the comparison fails; the failed comparison's runs
are kept in `test-results/driver-comparison/nox-failed/`.

### When the machine's audio is broken

macOS CoreAudio has broken under the native run (2026-11-20): once `pygame.mixer.init` hung (SDL's audio thread crashed and pygame-ce's parachute handler spun forever on it; #252, `bugs/2026-11-20-a-crash-on-the-audio-thread-hung-the-process.md`), once
every mixer start failed with `CoreAudio error (AudioQueueStart): -66681` (a 7202 s run instead of
341 s, and 235 tests blamed for "different frames" that really had no audio). Two guards in
`scripts/native_audio_health.py` keep that from looking like a change's fault:

- Before any run, the session opens and closes one mixer (44100 Hz, signed 16-bit, stereo,
  512 buffer) in a child process with a 30 s limit, for each configuration whose audio driver is
  the machine's own (not `dummy`: Wayland, X11 and x11-macos need no probe; not the Linux
  container). An error or a hang stops the session at once and says it is this machine's audio:
  run it again, or `sudo killall coreaudiod`.
  On macOS the probe first saves the machine's audio state, because a coreaudiod restart destroys
  it (2026-12-12: -66681 until a restart, cause unknown;
  `bugs/2026-12-12-native-audio-probe-failed-and-evidence-was-lost.md`). The folder
  `audio-failure-evidence/<UTC timestamp>/`, beside `plan.json` in the comparison's output, is named in the
  message and holds coreaudiod's whole log for the last 15 minutes, the audio devices
  (`system_profiler`), the installed HAL plug-ins with bundle id and version, the process
  list, the macOS version and the probe's error. Read it before restarting anything. A collector
  that fails or times out is recorded in `summary.json` and never changes the probe's result.
  Not collectable without sudo: coreaudiod's client list. Linux and Windows collect nothing.
- Tests found differing whose native-run failure says `CoreAudio error` or `mixer not
  initialized` are reported as "audio failed in N test(s)", never as frame differences. A test
  that fails for no-audio in another way (an assertion about a missing sound, with no message)
  is not recognised.

### x11 on macOS: SDL built with x11

pygame-ce's macOS wheel bundles an SDL without x11. SDL's dynamic API loads another SDL at run
time instead: with `SDL_DYNAMIC_API=/path/libSDL2-2.0.0.dylib` the wheel's SDL fills its jump
table from that library, and every SDL call (pygame's, SDL_image's, SDL_mixer's, SDL_ttf's) runs
it. `nox -s build-sdl-x11` (run by `compare-drivers` when needed) builds the very version the
wheel reports (`pygame.get_sdl_version()`) from its GitHub release tarball, its SHA-256 pinned
per version in `scripts/build_sdl_x11.py`, with SDL's autotools build (SDL 2's CMake build never
enables x11 on Apple platforms) and x11 against XQuartz's `/opt/X11`. Cocoa, Metal, Vulkan, MFi,
OpenGL and OpenGL ES are left out: the wheel's SDL is loaded too, and two copies of SDL's
Objective-C classes in one process make the runtime warn and risk crashes; OpenGL crashed workers
on XQuartz (see the caveats below). The build lives in
`~/Library/Caches/glitchygames/sdl-x11/<version>/` (never a system path) and is reused while its
`build.json` matches; the session then checks that a child pygame opens and fills a window on
XQuartz through it. The runs use `SDL_VIDEODRIVER=x11`, dummy audio and XQuartz's `DISPLAY`.

### x11 caveats

Both x11 configurations draw on XQuartz, a real X server with a window manager, so some tests
see what a real desktop does and the dummy driver never shows (measured 2026-10-23, SDL 2.32.10,
XQuartz 2.8):

Slow windows
:   Creating a window on XQuartz takes about 0.75 s, so `x11-macos` ran the
    suite in 872 s (dummy 46 s, cocoa 110 s) and `x11-linux`, over TCP, in 552 s.

Smallest window
:   XQuartz's window manager widens a window narrower than 72 pixels (a
    64x48 window becomes 72x48), so pygame warns "Requested window was forcibly resized by the
    OS" (an error in this suite). Tests open windows at least 96 pixels wide.

Late resizes
:   Resizing an existing window is asynchronous on x11. SDL waits 100 ms for
    the window manager, then keeps the old size (pygame warns as above) and the new size arrives
    on a later pump. On a loaded machine every resize came late (over TCP from the container, 8
    processes resizing at once: 0.8-3.4 s), so a window changed from 800x600 to 800x480 reported
    the old size. The engine and the tests set the display mode through
    `glitchygames.display_mode.set_display_mode`, which pumps until the size changes and warns
    only if the window ends at another size than the requested one.

Real window events
:   The X server sends focus, exposure and move events for the real
    window; a recording made on x11 holds them, and tests that assume only the dummy driver's
    window events see them. Its raw messages (pygame's `SYSWMEVENT`) stay blocked unless a game
    opts in (`NATIVE_WINDOW_MESSAGES`); before 2026-10-23 the engine's allow-all enabled them,
    filling queues, recordings and instant-replay journals.

No OpenGL (`x11-macos`)
:   With OpenGL, SDL on macOS marks every window OpenGL, loading
    XQuartz's libGL and Apple's Xplugin into the process, and draws window surfaces through an
    OpenGL texture. Under load that ended pytest workers without a traceback (`GLXBadContext` in
    `X_GLXMakeCurrent` through Xlib's default error handler; a crash in SkyLight on Xplugin's event
    thread). The build leaves OpenGL out (`--disable-video-opengl`), so window surfaces are drawn
    in software, as in the container, which has no libGL.

Root in the container (`x11-linux`)
:   The container runs as root, who can read a file
    without read permission, so `tests/templates/test_template_errors.py`'s permission test is
    skipped there (an outcome difference, not a failure). It runs with an init process (`docker
    run --init`) that reaps orphaned processes, as on a real system.

Pixels
:   No passing test drew different pixels on x11 than on dummy or cocoa; every x11
    difference was a window size or a test's outcome (the two x11 configurations' pixels differed
    only in the final frames of tests that had already failed on the widened window).

## Linux in Docker: `nox -s test-linux-x11`

The suite runs on Linux in a container (`scripts/linux_x11/Dockerfile`) with real X11 windows on
the Mac's XQuartz (TCP enabled: `defaults write org.xquartz.X11 nolisten_tcp -bool false`, then
restart XQuartz) and its sound on the Mac's PulseAudio (`brew install pulseaudio`; the project's
`.envrc` installs it). The session starts XQuartz and, when it is not running, the PulseAudio
server with TCP on port 4713, accepting connections without a cookie only from loopback and
Docker's private ranges (`127.0.0.1;192.168.0.0/16;172.16.0.0/12`); both are left running
afterwards (`pulseaudio --kill` stops PulseAudio). The container plays through it with
`SDL_AUDIODRIVER=pulseaudio` and `PULSE_SERVER=tcp:host.docker.internal:4713`. Without
PulseAudio, or when it will not start, one line says so and the container uses dummy audio.
`compare-drivers`' `x11-linux` runs use dummy audio (frames do not depend on sound); `--sound`
plays theirs through PulseAudio too.

## Linux as CI runs it: `nox -s test-linux-ci`

`nox -s test-linux-x11` runs the suite on Linux for its drivers; `nox -s test-linux-ci` runs it
the way CircleCI's Linux job does, to reproduce that job's failures here. It reads the job
(`test-python-3-15-linux`) from `.circleci/continue_config.yml`: its image (`cimg/python` at
`PYTHON_VERSION`), its resource class's memory and CPUs (`small`: 2 GB, no swap, and one
CPU, given to `docker run` as `--memory`, `--memory-swap` and `--cpus`) and its environment
(`PYTEST_WORKERS=0`: one serial process; `GLITCHYGAMES_TEST_RSS_LIMIT_MB=1500`:
`tests/memory_guard.py` stops the run past it, naming the test), with `CI=true` and
`CIRCLECI=true`. The container gets what git would commit from this checkout: tracked files and
untracked ones that are not ignored, uncommitted changes included, never an ignored file (the
host's caches, Hypothesis's database) and no submodule's contents (CircleCI's checkout has none).
Its `.git` is cloned from the repository's git directory, mounted read-only at its own path, so
the session runs from a worktree too; HEAD is this checkout's, on its branch, and the remote
branches are this checkout's, as fresh as its last fetch. It installs the job's system packages
(read from the job's one `sudo apt-get install -y` line), uv and Python at the job's versions, then
nox as a uv tool, and runs `nox -s test` as the job does. The packages come from Ubuntu's mirror:
the job's own apt cache, which lets CircleCI's job install them during a mirror outage, lives in
CircleCI and is not used here. Its
`test-results/` (junit.xml) come back to `test-results/linux-ci/`. The memory guard's summary line names the peak it saw (the
container's memory less its page cache, what the kernel's 2 GB kill counts), and the last line
the container's raw peak (the page cache included, so near 2 GB even on a healthy run). It takes
as long as the job (a serial run) or longer: the image is amd64, as CircleCI's machines are (the
same wheels: taplo has no arm64 Linux wheel, and building it ran out of the 2 GB), emulated on
Apple silicon. Made on macOS; on a Linux host the results are made writable for any user.

