# Feature flags for a game engine: kinds, effects, recordings

- **Date:** 2026-12-19
- **Status:** Approved by the owner, 2026-12-19, with the six recommendations in section 9. Branch
  `feat/feature-flag-kinds` builds Task 1, Task 4 (guards 1, 5 and 6) and from Task 5 the two
  `'emscripten'` defects and the docs of what it adds. Branch `feat/gameplay-flags-in-replays`
  (stacked on it) builds Task 2, with guard 4 and Task 5's gameplay_replay.md lines. Task 3, and
  Task 5's CLAUDE.md line, are not built.
- **Builds on:** [2026-11-24-feature-flags-and-lucid-circuit-switch.md](2026-11-24-feature-flags-and-lucid-circuit-switch.md)
  (the model that exists, `src/glitchygames/feature_flags.py`; its status line still says "not merged
  yet", but it is on main). That plan stays as written; this one extends it.
- **Source:** PhraseForge's feature-flag master plan (approved there 2026-12-19; read-only here,
  `phraseforge/.ledger/plans/feature-flags/feature-flags-plan.md`), whose declaration model came from ours.
  This plan takes what fits a game engine, revises what a game changes, and drops what needs a server.
- **Related:** [future-work.md](future-work.md), "Presentation options a replay viewer can choose";
  the lighting master plan's 5.8b ([2026-11-23-engine-lighting.md](2026-11-23-engine-lighting.md)), the
  owner's presentation versus gameplay rule (2026-11-24).

## 1. What exists today

Two flags, both declared in `FEATURE_FLAGS`, both on by default, both a permanent off switch for
something that reaches outside the game:

| Flag | Read by | Availability | Its own gate |
|---|---|---|---|
| `lucid-circuit` | `ai_link.py` (`flag_state` at link creation), Bitmappy's AI manager | off in the browser | `ai_link.reason_lucid_circuit_is_off`: never headless, never in a replay |
| `font-downloads` | `fonts/downloads.py` | everywhere | `downloads.reason_font_downloads_are_off`: never headless, never in a replay, `GLITCHYGAMES_FONT_DOWNLOADS=never` |

The model: one validated declaration table (frozen pydantic `FeatureFlag`), refused at import on a bad
name, a duplicate, an unknown parent or a cycle; `flag_state(name=...)` answers per engine context at
each call, never at import, with a reason for every off (unavailable, then parent off, then typed, then
default); one `--NAME` / `--no-NAME` option per flag; every flag's option is in `REPLAY_LOCAL_OPTIONS`,
so a recording holds the value but never sets it; `recorded=True` is refused "until a flag needs it";
`tests/test_feature_flag_source_guard.py` bans `*_ENABLED` / `ENABLE_*` / `FEATURE_*` constants and
import-time reads.

What it lacks: no kind (nothing says a flag is temporary), no expiry, and no rule for a flag that
changes what the game does, which is what a replay must reproduce.

Found while reading (report only; fix in Task 5 unless the owner says otherwise):

- `feature_flags.lucid_circuit_availability` tests `sys.platform == 'emscripten'` instead of
  `browser_platform.in_browser()` (the fonts rule: never a copy of `'emscripten'`). Sibling:
  `replay/controls.py:81`, `RESTARTS_AVAILABLE = sys.platform != 'emscripten'`, which is also read at
  import. Test gap: nothing scans for the literal outside `browser_platform.py`.
- `docs/architecture/argument_system.md` says `--help` holds "1 Feature Flags" option; there are two
  flags (four options counting `--no-`). Test gap: the counts in that page are not checked.

## 2. What we take from PhraseForge, and what we leave

| PhraseForge | Here | Why |
|---|---|---|
| Kinds `release` (temporary, required expiry, a test fails after it) and `ops` (kill switch, may be permanent) | **Adopted**, named `release` and `kill-switch` (full words) | Both exist in a game: a new path held back while it is finished, and a permanent off switch (both of today's flags are kill switches) |
| Kind `audience` (who sees it: preview groups) | **Dropped** | A game has no accounts. The only "audience" is the person at the keyboard, who types the option |
| Live store, owner's command, history, rollback | **Dropped** | A run has no server to read and nothing to change between frames of one run. Values come from the command line, as now; history is Git (declarations) and the recording (values) |
| Percentage rollouts by account hash | **Dropped** | No accounts, no requests, no population to roll out to; a game ships to players by release, not by percentage |
| OFREP endpoint, browser fetch of evaluated values | **Dropped** | No API. A browser game evaluates its flags in its own Pyodide process |
| Pinning per boundary (request, conversation, worksheet) | **Revised**: per engine context, per run (section 5) | The unit of work of a game is a run, and the Arcade runs several in one process |
| Value types: boolean or a declared set of strings | **Deferred** | Every flag so far is on/off. The multi-valued knobs (`--forest-lighting`) are settings, not flags (section 4). Added when a flag needs it |
| `owner`, `created`, `expires`, `removal` fields | **Adopted**, without `owner` (one owner) | `created` and `expires` for `release`; `removal` (what removing it takes) for both kinds |
| Section 3, "where flags do not fit" | **Adopted, rewritten for a game** (section 3) | |
| Risks: flag debt, combinations, creep into controls | **Adopted** as guards (section 7) | |
| `delivery` (oghma, browser, image) | **Replaced** by `effect` (section 4) | What matters in a game is not where a value comes from but what it changes, because that decides how a replay treats it |
| OpenFeature Python SDK with our own provider | **Not adopted**: an OpenFeature-shaped module of our own (section 6) | It fails two of the four conditions |

## 3. Where flags do not fit, and what to use instead

| Thing | Why not a flag | Use instead |
|---|---|---|
| Test harness settings (`GLITCHYGAMES_FONT_DOWNLOADS=never`, the AI service pointed at nowhere, `GLITCHYGAMES_SOUND_CACHE_ROOT=''`) | They must hold in every test, not be one choice away from off | The harness's environment and its isolation guards, as today |
| Replay determinism (the engine doors, seeded random streams, the clocks) | A switch here makes recordings unreplayable; there is nothing to turn off | Never switchable; the guards (`test_engine_doors.py`, `test_unseeded_randomness_guard.py`) |
| Licence rules (font licences, fetch-only restricted faces, the dependency allowlist) | A licence is not a choice, and a default could fail open | The catalog's licence fields, `scripts/check_licenses.py` |
| Stored formats (sprite TOML version, sound file version, recording format, save files) | A flag cannot make old data readable | A format version with an upgrade at load, as the sprite and sound files do |
| Player settings and presentation knobs (resolution, font size, shake and rumble intensity, `--forest-floor-light`, `--forest-lighting`) | Permanent, the player's, often several-valued | Game and engine options, marked presentation (section 4) so a replay viewer may choose them |
| Gameplay choices a player makes (`--fireflies N`, `--firefly-flight`, a difficulty) | Permanent, part of the game | Game options, recorded and served back, as today |
| Tuning numbers (`--target-fps`, `--sound-channels`) | Numbers, not on/off | Options |
| Diagnostics (`--debug-overlay`, `--log-level`, `--profile`) | How a run is watched, not what it does | Options in `REPLAY_LOCAL_OPTIONS`, as today |
| Platform limits (the browser cannot start processes) | Not a choice | A flag's `availability`, and the feature's own gate |
| Content (sprites, the font catalog, golden replays) | Content is versioned and checked | Files in the repository, re-recorded only as a reviewed step |

So a feature flag is only: a new path held back while it is finished (`release`), or a permanent
switch to refuse a feature that reaches outside the run (`kill-switch`).

## 4. The model: kind and effect

Each declaration gains two required fields. `kind` says how long the flag lives; `effect` says what
it changes, which decides how recordings and replays treat it (the owner's rule, 2026-11-24: every
effect is presentation, switchable and pixels only, or gameplay, deterministic and never a graphics
switch).

| Effect | Changes | In a recording | In a replay | Example |
|---|---|---|---|---|
| `external` | Reaches outside the run: a process, the network. Whatever it brings in enters through a recorded door (the `/sprite` spawn event, a font pinned in the header) | Held (for diagnosis) | The replay's own (replay-local); the feature's gate keeps it off anyway | `lucid-circuit`, `font-downloads` |
| `presentation` | Pixels and sound only: never a rect, a visibility, an id, a value the game reads | Held (for diagnosis) | The viewer's: replay-local | a held-back new lighting path |
| `gameplay` | What the game does | Held | **Served back**: the recorded value wins over the command line | a held-back new collision or spawning rule |

Fields of `FeatureFlag` after this plan (all frozen, `extra='forbid'`):

- kept: `name`, `summary`, `default`, `parent`, `availability`;
- `kind`: `release` or `kill-switch`;
- `effect`: `external`, `presentation` or `gameplay`;
- `created`, `expires` (dates; required for `release`, refused for `kill-switch`), `removal` (text:
  what deleting it takes, for both kinds);
- `value_when_unrecorded` (required for `gameplay`, refused otherwise): the value a recording that
  predates the flag replays with (decision 3);
- `recorded` is removed: `effect='gameplay'` replaces it.

New declaration refusals, at import, as the existing ones:

- a `gameplay` flag with an `availability` other than `available_everywhere` (a gameplay value that
  depends on the machine replays differently elsewhere);
- a `gameplay` flag whose parent is not `gameplay` (its value would follow a replay-local one);
- a `release` flag without `expires`, or with `expires` before `created`; a `kill-switch` with `expires`;
- `value_when_unrecorded` on a flag that is not `gameplay`, or missing on one that is.

Presentation knobs that are settings (multi-valued, permanent, the player's) are not flags (section 3),
but they obey the same replay rule as a `presentation` flag. One marker serves both: options are
declared presentation through an engine helper (`add_presentation_argument`, the future-work item's
proposal, so the engine never names a member's option), and `REPLAY_LOCAL_OPTIONS` gains every
presentation option and every non-gameplay flag. Decision 4.

## 5. When a value is fixed

The unit of work is a **run in one engine context**, as the module's rule 5 already says. Revised
detail:

- `external` and `presentation` flags: fixed when the engine is made (`take_flag_options`, as now).
- `gameplay` flags: fixed when the engine is made, then **replaced once** by the recording's values
  when a replay starts (`start_replay` after `apply_recorded_options`, and `_restart_replay`), before
  any scene is built. Nothing changes them afterwards. A recording's absent value is
  `value_when_unrecorded`.
- An inner game (the Arcade's tiles) is a run of its own, in its own context: a live one takes the
  outer game's command line then its host's (rule 5, unchanged); a tile playing a recording takes the
  recording's gameplay values. So two tiles in one process may hold different values of one flag, and
  the isolation check in `tests/test_engine_context.py` proves it.
- A presentation setting the player switches while playing (the Mascot demo's F key) is game state
  changed by an input event, not a flag change. How a replay treats those recorded inputs when the
  viewer chose a value is decision 5.
- The browser has no command line: every flag takes its default there. A page setting that sets
  options is a later item, not this plan.

Reading: `flag_state` stays "read where used, never at import". Measured (2026-12-19, this Mac,
Python 3.15.1, 100,000 calls): 2.3 microseconds for `font-downloads`, 5.2 for `lucid-circuit`
(its availability check), against about 0.03 for a dictionary lookup. A read per frame is nothing; a
read per sprite per frame is not, so per-frame code reads the value its scene captured in `setup()`.
A gameplay value cannot change mid-run, so capturing it is exact. Not measured on a Raspberry Pi.

## 6. OpenFeature: not adopted

The coordinator's four conditions, checked against `openfeature-sdk` 0.11.0 (the wheel read
2026-12-19; facts marked as verified or not):

| Condition | Finding | Verified how |
|---|---|---|
| Licence | Apache-2.0 (`License-Expression`), no dependencies (`requires_dist` empty), so no transitive licences. No AGPL | PyPI JSON and the wheel's METADATA |
| (a) Pyodide | A pure-Python `py3-none-any` wheel, so it installs. But the SDK starts threads: `ProviderRegistry` starts a `threading.Thread` to initialize a provider that has `initialize` (unless told to wait) and to shut down a replaced one, and event handlers run on a module-level `ThreadPoolExecutor`. A page has no threads, and the owner's rule (2026-12-06) allows threads for desktop-only work, never in the browser. Usable only by never giving the provider `initialize` or `shutdown` and never adding a handler | Source read. **Not run under Pyodide** |
| (b) Python 3.14 and 3.15 | Classifiers list both; evaluation with its in-memory provider ran on 3.14.9 and 3.15.1 | Ran it (`uv run --isolated --with openfeature-sdk==0.11.0`) |
| (c) Per-frame cost | 14.7 microseconds per `get_boolean_value` on 3.14.9, 21.2 on 3.15.1 (in-memory provider, 100,000 calls): four to nine times ours. A per-frame read is affordable, a per-sprite one is not; the snapshot rule of section 5 holds either way | Measured on this Mac; not on a Pi |
| (d) Process state | At import it creates a module-level `ThreadPoolExecutor` and registers an `atexit` handler. The provider registry, global hooks and the global evaluation context are module-level, one per process. Several games in one process would share one provider, which would have to look up `current_context()` itself: OpenFeature would then hold nothing per game and add only an API shape. `tests/test_process_state_guard.py` scans the engine and the members, not dependencies, so it would not see any of this | Source read |

What it would buy: a standard API and a provider swap to flagd or Flipt. A game needs neither (no
server, no remote values; section 2). What it would cost: a 0.x dependency with process-wide state
and threads, in the browser bundle and every binary, for an evaluation context (targeting key, user)
that has nothing to hold.

So: our own module, **OpenFeature-shaped** where that is free. `FlagState` becomes the evaluation
details (flag name, value, reason, and the reason's text, with reasons named as OpenFeature's are:
`DEFAULT`, `STATIC` for a typed value, `DISABLED` for unavailable or parent off, plus our
`RECORDED` for a replayed gameplay value), so if a remote need ever appears, a provider over this
module is small and no call site changes. Decision 1.

## 7. Guards (the risks, as tests)

1. **Flag debt.** A test fails on the day after any `release` flag's `expires` (reading the date
   through `clock.wall_clock_time()`, as every date is read). The source guard gains: every literal
   name passed to `flag_state` is declared, and every declared flag is read somewhere in engine or
   member source outside tests. A removed name is refused (existing).
2. **Combinations nobody tested.** Each flag's two values are tested at the code that branches,
   setting the value through `take_flag_options` (never by patching); plus one run with every
   default (the goldens) and none of every combination.
3. **A gameplay flag mislabeled presentation** (the conservation invariant for the effect class):
   every golden replay and bundled demo replays with no divergence with each `presentation` flag
   and presentation option at each value (the future-work item's check, run by `glitchygames
   verify` or a shared helper). A label that lies fails here.
4. **A gameplay flag not served back** (the invariant for the other class): for each `gameplay`
   flag, a run recorded with each value replays with that value, whatever the replay's command line
   says, and a recording without it replays with `value_when_unrecorded`. Written once as a
   property over every declared gameplay flag, so a new flag is covered by declaring it.
5. **A flag creeping into controls that must hold** (section 3): the source guard fails on a
   `flag_state` read in `sources.py`, `live_sources.py`, `recording.py`, `randomness.py`, `clock.py`
   or `replay/`, outside the flags' own replay handling.
6. **The browser literal** (found in section 1): a scan that fails on `'emscripten'` outside
   `browser_platform.py`.

## 8. Tasks (behaviors to test; no code here)

1. **Kinds and effects in declarations** (`src/glitchygames/feature_flags.py`, `tests/test_feature_flags.py`).
   Both of today's flags declared `kill-switch`, `external`. Behaviors: each new refusal of section 4
   at import; `recorded` is an unknown field; `flag_state_lines` shows kind and effect; the start log's
   options block lists them.
2. **Gameplay flags in replays** (`replay/driver.py`, `engine/game_engine.py`, `feature_flags.py`,
   `tests/replay/`). `REPLAY_LOCAL_OPTIONS` takes every non-gameplay flag (derived from the
   declarations, as now). `FlagState` becomes the OpenFeature-shaped evaluation details of
   decision 1 (section 6): flag name, value, reason and the reason's text, with reasons `DEFAULT`,
   `STATIC` (typed), `DISABLED` (unavailable or parent off) and `RECORDED` (a replayed gameplay
   value), so `flag_state_lines` and every caller read them; this task needs `RECORDED`, so it
   lands here. Delete `test_no_gameplay_flag_is_declared_before_replays_serve_them_back`.
   Behaviors: a replay's context answers the recorded value with reason `RECORDED`, also after an
   instant-replay restart; a typed opposite value is overridden and logged once at WARNING; an
   unrecorded flag takes `value_when_unrecorded`; a recording holding a value of a removed gameplay
   flag that differs from the kept behavior is refused (`ReplayRefusedError`,
   `ExitCode.UNUSABLE_INPUT`) naming the flag (decision 3), using a table of retired gameplay
   flags and their kept value; an Arcade tile holds its recording's value while the outer game holds
   its own (isolation check); a playback scope in a live run (a bundled demo,
   `start_playback_from_recording`) serves its recording's values for the scope's length and puts
   the live run's back when the scope ends, also by an error (a demo recorded with the other value
   plays as recorded; a nested request is refused and the values hold; a demo that cannot be served
   is skipped with one WARNING, never raised); an instant replay keeps the run's own. Guard 4.
3. **Presentation marker** (the future-work item, folded in if decision 4 says so): `add_presentation_argument`,
   the Mascot demo's `--forest-floor-light`, `--forest-lighting`, `--forest-light-pools` and
   `--light-combine` marked; the engine's own candidates (`--crt-power-on`, `--font-antialias`,
   `--screen-shake-intensity`, `--rumble-intensity`) each classified with evidence first (does it
   move a rect or a value the game reads?). Behaviors: a viewer's typed value wins in a replay and an
   inner game; guard 3. Then move the item out of future-work.md.
4. **Expiry and source guards** (`tests/test_feature_flag_source_guard.py`, a new expiry test in
   `tests/test_feature_flags.py`): guards 1, 5 and 6, each with a planted offender proving it fails.
5. **Docs and found defects.** `docs/architecture/argument_system.md` (the flag count, kinds and
   effects), the module docstring's rules, a CLAUDE.md line within its limit (or a path-scoped rule
   in `.claude/rules/`), `docs/architecture/gameplay_replay.md` (gameplay flags are served back);
   the two `'emscripten'` copies replaced by `browser_platform.in_browser()`, read at call time.

Order by impact: Task 1 (everything else reads its fields), then 2 (the only one that can break a
replay), then 4, 3 and 5. No gameplay or presentation flag exists today, so Tasks 2 and 3 prove
their rules with declarations made in tests (the `flags=` parameter) until a real one arrives.

## 9. Decisions (the owner, 2026-12-19: every recommendation accepted)

1. **OpenFeature or our own module.** Problem: the Arcade runs several games in one process, each
   with its own `lucid-circuit` answer; OpenFeature keeps one provider per process and starts
   threads the browser cannot. Option A, adopt it with a provider that reads `current_context()`:
   every game's answer still comes from our slot, and OpenFeature adds a 0.x dependency, a module
   thread pool and 15 to 21 microseconds a read. Option B, our module shaped like it (section 6): the
   same answers, no dependency. **Decided: B.** OpenFeature's value is swapping in a remote
   provider, which a game never needs.
2. **Gameplay flags: recorded and served back, or forbidden.** Problem: the Mascot demo's
   `--firefly-flight` is a gameplay option today, and a run recorded with `--no-firefly-flight`
   replays with still fireflies because replays apply recorded options. Were it a flag under today's
   rule 4 (flags are local to the run), the same replay on a machine at the default would fly them
   and diverge as soon as a firefly moves. Option A, a `gameplay` flag is recorded and served back, fixed per
   run (section 4): a held-back gameplay change can be played, recorded and replayed before it ships.
   Option B, forbid gameplay flags: held-back gameplay changes live on branches only. **Decided: A.**
   The machinery exists (`apply_recorded_options`), and the owner's "never switchable" is about
   graphics switches; a gameplay flag is never one, it is fixed for the run and replayed exactly.
3. **Recordings across a gameplay flag's life.** Problem: a `brave-adventurer` golden recorded today
   holds no value for a flag declared next month; when the flag's default later turns on, replaying
   that golden at the default would take the new path and diverge. **Decided:** a required
   `value_when_unrecorded` (the behavior before the flag existed), not the current default; and when
   the flag is removed, a recording that holds the deleted path's value is refused with the flag
   named, rather than replayed into a divergence nobody can explain.
   Rejected: re-record every affected golden at each change, which the rules allow only as a reviewed step.
4. **Presentation knobs: flags or settings.** Problem: watching the Mascot demo's bundled demo on the
   Pi 4, the player types `--forest-floor-light off` to save the floor light's cost, and the replay
   ignores it, because it applies the recorded `on`. Option A, make every presentation knob a flag:
   flags become multi-valued and permanent, and the kinds stop meaning anything. Option B, keep them
   options, marked presentation by one engine helper, with the same replay-local rule as a
   `presentation` flag, and fold the future-work item into this plan as Task 3. **Decided: B.**
5. **Recorded toggles of a presentation knob the viewer chose.** Problem: in that demo the recorded
   player pressed F at frame 900, turning the floor light off; the Pi viewer typed
   `--forest-floor-light off`. Relative: F turns it on at frame 900, and the cost returns. Pinned: a
   value the viewer typed holds for the whole replay and the recorded F changes nothing visible.
   **Decided: pinned when typed, relative when not.** The per-machine cost is why the option exists;
   pressing F during a replay is still the viewer's own input. Either way no golden changes (pixels
   only).
6. **An expired release flag fails the suite on main.** Problem: a flag expiring 2027-01-15 turns
   every unrelated pull request red on 2027-01-16 until someone removes it or extends `expires`.
   **Decided: accept it** (it is the forcing function), and have the Ledger's slot report list flags
   expiring within 14 days so the removal is queued before the date (a coordinator to-do, not code
   of this plan). The date compared is the UTC date (`clock.wall_clock_time()`), the same on every
   machine and in CI. Rejected: check expiry only
   in a nox session, which is easy to stop running.

Proposed, not open: the kind names `release` and `kill-switch` (full words, not PhraseForge's `ops`);
boolean values only until a flag needs a choice; the browser takes defaults; one engine context, one
run, one set of values.

## 10. Record

- 2026-12-19: plan written from PhraseForge's plan and the coordinator's brief; OpenFeature 0.11.0
  checked (licence, Python versions and evaluation cost run; Pyodide behavior read from source, not run).
- 2026-12-19: the owner accepted all six recommendations in section 9 as written.
- 2026-12-19: Task 1, Task 4 and Task 5's defects built on `feat/feature-flag-kinds`; decision 1's
  `FlagState` reshaping was assigned to no task, so it is written into Task 2 (review finding I2).
- 2026-12-19: Task 2 built on `feat/gameplay-flags-in-replays`. The recording format is unchanged:
  every flag's option was already in a recording's options. `FlagState` is `flag_name`, `value`,
  `reason`, `reason_text` (and `off_reason`, the text only when off, for the gates); the retired
  table is `RETIRED_GAMEPLAY_FLAGS`, read with the declarations as one `FlagCatalog`.
- 2026-12-19: the owner approved review finding I2: a playback scope (bundled demos,
  `start_playback_from_recording`) serves its recording's gameplay flag values for the scope's
  length, and the live run's are back when it ends, by an error too. Ruling on a demo that cannot be
  served (a removed flag's other value, a value that is not a bool): it starts nothing and logs one
  WARNING, as every unplayable recording does in `replay/playback.py` (rule 1), so a title screen's
  demo never ends the game. An instant replay keeps the run's own values (its journal is the same
  run). Written into Task 2 above.
