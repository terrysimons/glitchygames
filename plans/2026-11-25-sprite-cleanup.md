# Sprite clean-up before format version 2

- **Date:** 2026-11-25
- **Status:** Tasks 1, 2, 4 and 5 built (#346: "Sprite checks: find every sprite file by content", then clean-up batches 1-7; the
  known failures left are listed in `tests/test_workspace_sprite_files.py`). Task 5b is the
  version 2 bump, planned below (the owner, 2026-11-25); the owner steps through the rest one task
  at a time.
- **Branch:** `feature/mascot-demo`.
- **Master plan:** [Light and heat data in sprite files](2026-11-24-sprite-light-data.md) (its Task 0,
  Task 0a and decisions 21, 28 and 47). This plan is that Task 0's remaining work, sized by the
  audit.
- **Evidence:** the sprite audit, `.ledger/triage-tools/sprite-audit/report.md` (181 actual sprite
  files; `audit.py` and `selftest.py` beside it rerun it; every check proven able to fire).

## 1. Intent

Every actual sprite file is in today's current format and checked before version 2 converts it:
the header, the explicit `█` key, unique colors, a byte-for-byte save. Today 20 sprite files get
no check at all, and no check exists for the header, the key entry or stray magenta, so 119 files
lack `█`, 101 put the key on another glyph and 24 have no header, all unseen. The checks come
first, so every fix after them is seen failing, then passing.

## 2. Decisions

- **(owner, decision 21)** Every actual sprite in the current format; the old style only in listed
  legacy fixtures.
- **(owner, decision 28)** The key is `█`, explicit in every file.
- **(proposal)** Deliberate edge cases are listed, never converted: QuickLook's 58 (ragged rows,
  CRLF, spaces as pixels, blank rows, mixed frame sizes, out-of-order `frame_index`, a missing
  glyph, the `❤️` key, combining marks) join a second explicit list beside the legacy one, each
  with the reason it exists.
- **(owner, 2026-11-25) Transparency follows alpha, everywhere:** "Set the magenta to (255, 0, 255,
  255) so it can be drawn", then, told the engine hides magenta by RGB: "We'll convert everything
  and update the plugin." Only alpha 0 is invisible; the key is exactly (255, 0, 255, 0) on `█`;
  magenta's RGB is no longer reserved, so `colors.toml` frame 4 (`B`, and its copy in
  `tests/fixtures/sprites/`) is a visible magenta, as intended. This reverses the light-data plan's
  reservation of magenta at any alpha (its 2.6b), to be revised there. The engine change comes
  after the key conversion (Task 4), or every `.` background would suddenly draw magenta.
- **(owner, 2026-11-25) Hitboxes fit the visible pixels by default:** "default becomes 'shrink to
  fit' (no option needed, just not explicitly setting one means we take the sprite itself)".
  Explicit hitboxes stay supported. The 54 animated sprites without one change collisions when
  the engine switches (paddleslap's ball and paddles, Clockwork Keep's cogs and platforms, the
  owls, the firefly, Drawing Fire's soldier); their goldens are measured first and every change
  explained.
- **(owner, 2026-11-25) QuickLook:** the plugin is updated with the conversion; full support for
  every format version (1, 2, and later) comes in a later patch.
- **(owner, 2026-11-25)** QuickLook's `Golden/slime-jump-alpha.toml` (two keys, a duplicate color,
  `[alpha]`) is kept as a listed old-style golden: it proves QuickLook still reads old files. A
  version 2 twin, `slime-jump-alpha.gg.toml`, is added when version 2 exists (the light-data plan's
  Task 1), written by the version 2 writer from the old file and passing every version 2 check.
- **(owner, 2026-11-25) Version 2 now, transparency and the color keys only:** "Yes, version
  bump." Version 2 carries the alpha rule above, the explicit key, and the two renamed color keys
  (3b), nothing else; the light-data features (heights, glow, shininess, heat, `[lighting]`
  including `mode = "unlit"`) join version 2 later, before anything is released, as the light-data
  plan's Task 1. Old files (versions 0 and 1) load through a migration in which opaque magenta is
  the key on any glyph, as today.
- **(owner, 2026-11-25) `[sprite] name` is decorative,** never a file name: it need not equal the
  file stem (85 differ, and stay as they are).
- **(owner, 2026-11-26) Liberal in what we accept, conservative in what we send:** "Try without
  repair, then with repair if it fails? Be liberal in what we accept and conservative in what we
  send?" Built as one pass: a load repairs what it can and returns the sprite with the list of
  every repair (an empty list is what a strict load would have passed). Games, Bitmappy and the
  AI path accept the repaired sprite and log each repair; the repository's sprite checks fail any
  shipped file whose load needed one, naming each; every write is clean (the current version, the
  full key, full-width rows, no stray glyphs), so one save fixes a repaired file for good. This
  is how Task 5b step 3's AI path loads.
- **(owner, 2026-11-26)** The Zombies demo (`src/demos/zombie-demo/`, untracked) becomes a tracked
  workspace member, and its generator writes through the engine's writer; on hold ("Leave it for
  now"). Until then it stays untracked and is never staged. Run it with
  `uv run python src/demos/zombie-demo/src/zombie_demo/game.py`.
- **Not in this plan:** frame intervals off the 60 Hz grid (705) and float transition conditions
  (16) go with the physics plan's tick (3.7). Collision data itself (per-pixel grids, solidity
  per palette entry) is [its own design](2026-11-25-collision-data-design.md); this plan only
  switches the default to fit the visible pixels (Task 5b).

## 3. Tasks, in order (one commit each, every commit green)

### Task 1: find every sprite file by content, and check them all

- **Files:** `src/glitchygames/testing/sprite_files.py` (discovery), `tests/test_workspace_sprite_files.py`,
  `tests/legacy_sprite_fixtures.py` (or a sibling list for the QuickLook edge cases).
- **What:** discover sprite files by content (`[sprite]`, `kind = "sprite"`, or animation frames)
  across the whole repository, tracked files, not only members' packages; run the full member
  check set on them, including `tests/fixtures/sprites/`, `scripts/` and QuickLook; the listed
  legacy fixtures and the listed QuickLook edge cases are exempt by exact path.
- **Tests:** discovery finds today's 181 actual files and the listed ones, and no non-sprite TOML;
  an unlisted file in a fixtures folder is checked; the exemption lists hold only existing files.
  Any check that newly fails on a real file is listed as a known failure for the task that fixes
  it, so this commit stays green.

### Task 2: the missing checks, each seen failing first

- **What:** new `check_*` functions in `glitchygames.testing.sprite_files`: a header with the
  current version; a `[colors."█"]` entry (opaque magenta in version 1); no key stand-in (a magenta
  glyph other than `█` used as background: `.`, never drawn, or beside other glyphs in a frame;
  a glyph drawn only as whole frames, like `colors.toml`'s `B`, is a visible color, by the owner's
  decision); no fully transparent non-key color standing in for the key; a
  byte-for-byte writer round trip; hitboxes inside their frame and non-zero; no unused entries
  (an unused `█` is allowed).
- **Tests:** each check's own unit tests (pass, fail, message names file, glyph and line); each
  shown failing on today's files, those files recorded as the known failures Tasks 4-6 remove.

### Task 3: the owner's three calls

- `slime-jump-alpha.toml`; the Zombies demo (`colors.toml` frame 4 is decided: visible). Applied as the owner decides,
  each with its test.

### Task 4: the key in 119 files

- **What:** add `[colors."█"]` where it is missing, and move the key from `.`, `@`, `0`, `B` and
  the rest onto `█` in 101 files, through the engine's reader and writer (never by hand); drop the
  unused `.` key in the 5 files that never draw it. Generated sprites change in their generators
  and are rebuilt (their regeneration tests stay byte-for-byte).
- **Proof:** every converted file draws the same frames (compared over black and white) and keeps
  its hitboxes; the diff of each file is only the key lines and the pixel glyphs; the key checks
  pass with no known failures left.

### Task 5: headers for 24 files

- **What:** add the `[glitchygames]` header (current version) to the 24 header-less files that are
  not listed edge cases; regenerate the QuickLook goldens' expected frames where a golden changes
  (`dump_engine_frames.py`).
- **Proof:** the header check passes with no known failures; the round-trip check passes on
  every converted file.

### Task 5b: version 2: transparency by alpha, the color keys, fitted hitboxes

The owner's decisions above and in 3b, built in five steps, each a green commit. Version 2 in
this task means exactly:

- only alpha 0 is transparent; `[colors."█"]` is declared in every file as exactly
  (255, 0, 255, 0), whether or not a pixel uses it; opaque magenta under any other glyph is an
  ordinary visible color;
- `[sprite]` always carries `color_budget` and `color_palette` (3b); version 2 refuses the old
  names `profile` and `color_space`;
- a sprite with no hitbox in its file collides as its visible pixels.

**Step 1: measure first (no engine change). Done** (#346, "record every frame's hitbox and drawn pixels"; the owner's yes, 2026-11-26).
- **Built:** `glitchygames.testing.sprite_baseline` (per frame: the hitbox the sprite collides
  with, whether the file declares it, the surface kind, digests of the drawn frame over black and
  white; frozen pydantic models written as TOML through tomlkit; `differences()` lists every
  change), and `scripts/audit_hitboxes.py --baseline` / `--compare` over every tracked sprite
  file, reporting the keyed and per-pixel-alpha frame counts.
- **The baseline** stays out of git (the owner: "Yes", 2026-11-26), at
  `.ledger/triage-tools/sprite-hitbox-baseline/baseline-e2fda3f47.toml` (1.6 MB; 183 files, 8,379
  frames; the file name keeps the commit it was taken at), regenerable by running `--baseline` at
  #346's "Plans: the light-data plan's AI path follows the repair-and-report load"
  (`refs/pull/346/head` keeps it).
- **The trial** (`trial-alpha-only.patch` beside it: the key at alpha 0 in the color map, and
  `is_color_transparent` by alpha only), measured and reverted:
  - every golden replay and bundled demo passes (19 recordings); none is re-recorded;
  - the surface kinds are unchanged (1,115 keyed, 7,264 per-pixel alpha), and the engine
    benchmarks move within one run's spread; the one outlier (Bitmappy's demo restart, +9.1%)
    reran three times each way, alternating: 25.57 ms before, 25.50 ms after, so noise;
  - 7,490 frames in 43 files change their default hitbox, none a declared one: the 34 mascot
    sprites, paddleslap's `ball.toml`, Clockwork Keep's `tinker.toml`, Drawing Fire's
    `soldier.toml`, QuickLook's `slime-jump`, `slime-jump-alpha`, `soldier` and `ragged-animated`
    (both copies), and `tests/fixtures/sprites/foo2.toml`; the affected games' tests all pass
    (the owner: "Ok", 2026-11-26);
  - 27 engine unit tests fail, each pinning the old rule (opaque magenta is the key; the key
    saved without alpha); step 2 rewrites them to the new rule;
  - **a bug the trial found:** a glyph missing from `[colors]` is filled with opaque magenta, so
    under the alpha rule it draws visible (QuickLook's `ragged-animated` frame 1, the only drawn
    change); step 2 fills it with `TRANSPARENCY_KEY_COLOR`.

**Step 2: the engine reads by alpha (`CURRENT_SPRITE_FORMAT_VERSION` stays 1). Done** (#346, "Sprites: only alpha 0 hides",
with option A; "the sprite library holds 70 files" fixed Bitmappy's library counts after the `slime_jump.toml` deletion).
Measured: 7,492 default-hitbox changes in 45 files (the approved 43, plus QuickLook's
`rows-edge-cases` in both copies, whose missing glyph now fits what was drawn), no drawn-pixel,
surface-kind, declared-hitbox or load changes; all 19 recordings pass; option A builds frames 2.6x
to 6.2x faster with identical pixels over every repository sprite. Rulings made while building it,
for the owner:
- the version 2 reading rules, the v1 to v2 migration and the color-key renames move to step 5's
  flip (nothing declares version 2 before it);
- static TOML sprites first kept colliding as their whole frame; measured separately (12 frames
  change: Bitmappy's `berry_bush`, `berry_tree`, `big_heart`, `book`; the forest's `fern`,
  `leaf_cluster`, `moss`, `stump`; Clockwork Keep's `background_gear` and `clock_face`; two legacy
  fixtures; all 19 recordings pass) and, with the owner's yes (2026-11-26), static frames are now
  built by the animated frames' surface builder, so they fit their visible pixels too (7,504
  default-hitbox changes in all);
- Bitmappy cannot yet paint a visible opaque magenta (a version 1 save writes it as the key) until
  version 2;
- QuickLook follows the alpha rule now (step 4's per-version split is unneeded while every file is
  version 0 or 1);
- a stale-golden check exists after all (`tests/test_quicklook_golden_frames.py`), and caught the
  regenerated goldens.
The original step text follows, for steps 3-5's reference.

- **Files:** `src/glitchygames/sprites/sprite_toml.py` (version 2 known; `_version_one_to_two`
  registered in `SPRITE_FORMAT_MIGRATIONS`), `sprite_file_schema.py` (the version 2 rules),
  `pixel_utils.py`, `animated.py`, `color/constants.py`, `bitmappy_sprite.py`; Bitmappy's literals
  (44 in 14 files: `animated_canvas.py`, `canvas_interfaces.py`, `film_strip_coordinator.py`,
  `editor.py`, `file_io.py` and the rest); the goldens step 1 listed.
- **Interfaces:** one constant, `TRANSPARENCY_KEY_COLOR = (255, 0, 255, 0)`, beside
  `TRANSPARENCY_KEY_GLYPH`; every Python literal `(255, 0, 255)` or `(255, 0, 255, 255)` that means
  "transparent" uses it (a literal that means a visible magenta stays): about 40 in the engine and
  44 in Bitmappy. `MAGENTA_TRANSPARENCY_KEY` is removed once nothing uses it.
- **(owner, 2026-11-25) One reader for every sprite text:** "We probably just need to scrub
  everything and unify this." Files, AI replies, PNG imports and Bitmappy's canvas all go through
  the one loader, and the version a text declares decides its rules: a text with no header is
  version 0, where an opaque magenta `.` is the key; a text declaring version 2 follows version 2,
  where it is a visible color. The AI path has no rule of its own. The owner's 2026-10-30 rule that
  the last AI attempt "is loaded repaired rather than thrown away" (`ai_manager.py:585`) is kept
  ("Ok."): every load repairs and reports (the accept-and-send decision above). The repairs
  already live in the loader (`normalize_pixel_rows`, `palette_key_problems`: rows of different
  widths, blank lines between rows, glyphs not in the palette, palette keys that are not one code
  point); today the AI layer only turns their kinds into prompt text. The loader returns the sprite
  with its list of repairs; the AI path logs them and, while retries remain, quotes them back to the
  model; the repository checks fail a shipped file with any.
- **The migration** `_version_one_to_two(document) -> document`: every palette entry that is opaque
  magenta (no alpha, or alpha 255) becomes the key: its pixels are rewritten `█` and its entry
  dropped; `[colors."█"]` is set to (255, 0, 255, 0), added if missing; `profile` and
  `color_space` are renamed `color_budget` and `color_palette`; missing ones read as `"Modern"` and
  `"32-bit RGBA"`. A translucent magenta entry (alpha 1-254) stays a color: it already draws, and
  version 2 no longer reserves magenta. A non-key entry at alpha 0 (such as `.` = (0, 0, 0, 0))
  stays its own entry: per-pixel alpha, "perfectly allowed" (the owner, 2026-11-25).
- **The version 2 rules** (refused at load, the message naming the file, the glyph and the fix):
  `█` other than exactly (255, 0, 255, 0); a missing `[colors."█"]`; `profile` or `color_space`
  present;
  `color_budget` other than `8-bit`, `16-bit`, `8-bit+`, `16-bit+`, `High Color`, `Modern`;
  `color_palette` other than the built names (`32-bit RGBA`, `24-bit RGB`, `15-bit RGB`,
  `12-bit RGB`, `9-bit RGB`, `6-bit RGB`, `NES palette`, `1-bit mono`, `2-bit mono`, `4-bit mono`;
  each later palette adds its name to the one list). Whether colors fit the budget or the palette is
  not checked in this task.
- **Missing glyphs:** a glyph not in `[colors]` (an old file's stray glyph, or padding) is
  filled with `TRANSPARENCY_KEY_COLOR`, never opaque magenta (found by step 1's trial); a test
  loads QuickLook's `ragged-animated` and finds frame 1 drawn as today.
- **Drawing:** `is_color_transparent(color)` is true for alpha 0 only.
  `build_frame_surface` (`sprites/frame_surface.py`) keeps its two kinds of frame: per-pixel alpha when a pixel is translucent, otherwise the opaque
  surface (`OPAQUE_FRAME_MASKS`, BUGS.md #254) with a color key chosen per frame: magenta when the
  frame draws no opaque magenta, else the first RGB the frame does not draw (**proposal**: keeps
  the faster keyed blit and drawing identical on every driver). Stored key pixels are
  (255, 0, 255, 0), so `frame.opaque_bounds` and the default hitbox fit the visible pixels.
- **Saving:** `normalize_pixel_for_color_map` and the writer resolve every pixel by exact RGBA: only an
  exact key match is written `█`, a non-key alpha-0 entry is written as its own glyph, and an
  opaque magenta pixel keeps its own glyph. This also fixes the
  light-data plan's bug B1 (a save erasing translucent magenta); its record goes in `bugs/` with
  the regression test.
- **Bitmappy:** the blank canvas, padding and out-of-bounds pixel are `TRANSPARENCY_KEY_COLOR`;
  the canvas shows transparent pixels as it shows the key today (display only, **proposal**), so
  the editor looks the same; painting opaque magenta paints a visible color.
- **Tests (behaviors), each seen failing first:**
  - a version 1 file whose key is `.` = opaque magenta loads with that glyph transparent, and saves
    it as `█` = (255, 0, 255, 0);
  - a version 2 file with `[colors."B"]` = (255, 0, 255, 255) draws `B` magenta, on the per-pixel
    and the keyed path (a frame of `B` beside `█`), and saves `B` as `B`;
  - a translucent magenta entry survives load, draw and save (B1's regression test);
  - a non-key `.` = (0, 0, 0, 0) is invisible, outside the default hitbox, and saved as `.`;
  - a 4x3 frame with a 2x1 figure and no hitbox in its file collides as `Rect(1, 1, 2, 1)`; with a
    `[sprite.hitbox]` it keeps the declared one;
  - each version 2 rule above refuses with its message, loaded through `SpriteFactory.load_sprite`;
  - a version 1 file with `profile = "8-bit+"` loads with `color_budget == "8-bit+"`, and one with
    neither key loads as `"Modern"` and `"32-bit RGBA"`;
  - Bitmappy: a new canvas saved and reloaded is all `█`; erasing a pixel writes `█`.
- **Invariants:** every actual sprite file draws the same frames as step 1's baseline over black and
  white, except `colors.toml` frame 4 (and its copy), which still loads its `B` as the key here,
  since it is still a version 1 file until step 5; every default hitbox equals the baseline or is
  on step 1's approved list; the goldens step 1 listed are re-recorded in this commit, each named in
  the commit message, and no other golden moves.

**Step 3: every writer writes version 2 on request. Done** (the owner's yes, 2026-11-26).
- **Built:** `write_sprite_toml(..., version=)`, `AnimatedSprite.to_text`/`save(version=)`,
  `sprite_to_text(version=)`, `BitmappySprite.save` and `SpriteFactory.save_sprite(version=)`,
  all defaulting to `CURRENT_SPRITE_FORMAT_VERSION` (still 1); at version 2 the header says 2,
  `[colors."█"]` is `alpha = 0` always, a visible opaque magenta keeps its own glyph with
  `alpha = 255`, and `color_budget`/`color_palette` are always written. Bitmappy's PNG import and
  its frame writer go through the engine's loader and writer (`sprite_from_text` then
  `sprite_to_text`), so their text is the engine's; the AI response rewrite and the prompt's
  examples go through `write_sprite_toml`. The AI's repair layer is gone (`PIXEL_ROWS_CORRECTIONS`,
  the prompt's "no alpha field" line): `pixel_row_problems` asks the loader
  (`sprite_text.pixel_row_repairs_of_text`), retries quote its messages, and the last attempt is
  still used repaired (the owner's 2026-10-30 rule). `TRANSPARENCY_KEY_GLYPH` is defined once, in
  `sprite_toml`.
- **Measured:** every repository sprite writes the same text at an explicit version 1 as by
  default, and its version 2 text, decoded by version 2's rule, holds exactly its loaded pixels
  (`check_version_two_write_keeps_every_pixel`, 166 files; two planted writer defects failed all
  60 sampled files); `--compare` unchanged from step 2 (7,492 default-hitbox lines, nothing else);
  19 recordings pass; 11,235 targeted tests pass with 0 driver differences.
- **Rulings:**
  - `version_one_to_two` (the version 1 to 2 document conversion) is built now, because the
    writer needs it to write a version 1 document as version 2; step 5 registers it as the read
    migration.
  - Loading a version 2 text back waits for step 5 (until then the loader refuses version 2), so
    version 2 output is tested by its text and by decoding its pixels.
  - A version 1 write refuses `color_budget`/`color_palette` (version 1's loader refuses them).
  - The prompt shows the key with `alpha = 0`, which version 1 already reads as the key.
  - The source scan (`tests/test_one_sprite_writer.py`) means: no module but `sprite_toml` calls
    `sprite_header_text()` (a hand-built sprite text), and no module keeps a `*_CORRECTIONS`
    table. Readers that call the loader's own `normalize_pixel_rows` (the ASCII renderer, the AI
    example sizer) use its rule, not a copy, and are allowed; the scan does not prove that no
    module splits rows by hand.
  - `alpha.py` writes no text, so it had nothing to route.
- **Files:** `animated.py` (`to_text`, `write_sprite_toml`), `sprite_text.py`, Bitmappy's
  `toml_processing.py` (PNG import), `ai_manager.py` and `alpha.py` (routed through the shared
  writer), `ai_worker.py`, `sprite_generator.py` (prompt, `validate_ai_response`).
- **What:** one writer, `AnimatedSprite`'s: each other writer routes through it. It takes the
  target version, defaulting to `CURRENT_SPRITE_FORMAT_VERSION` (still 1); at version 2 it writes
  the header, `[colors."█"]` with `alpha = 0` always, and both color keys always.
- **The AI's own repair layer goes** (the owner, 2026-11-25): `PIXEL_ROWS_CORRECTIONS`
  (`ai_worker.py:610`, which maps the loader's repair kinds to retry text), the last-attempt repair
  code, and the prompt's line "Magenta transparency
  key (no alpha field)" (`sprite_generator.py:136`). The prompt shows the version 2 key; a reply is
  read by the one loader (step 2), retries quote the loader's own refusal and repair messages, and
  the last attempt is used as loaded, repaired.
- **Tests:** each writer's output at version 2 loads as version 2 and draws as its input; a sprite
  with neither color key is written with `"Modern"` and `"32-bit RGBA"`; an AI reply with no header
  and `.` = opaque magenta loads with `.` transparent, and one declaring version 2 with the same
  `.` draws it magenta; a reply with a ragged row loads with the repair in its list, and the same
  file in the repository fails the sprite checks naming the repair; a save of it is clean; a source
  scan finds no
  sprite-text parsing or repair outside the shared loader.

**Step 4: QuickLook reads version 2. Done** (with step 2's alpha rule and step 5): QuickLook hides
alpha 0 only, reads the rewritten version 2 goldens, and all 99 Swift tests pass; the per-version
split below is unneeded while QuickLook's only older files are its listed edge cases and old-style
golden, which draw as before.
- **Files:** `src/quicklook/Sources/SpriteCore/ColorPalette.swift` (`isTransparent`), the parser's
  version handling, `dump_engine_frames.py` and the goldens' expected frames.
- **What:** transparency by the declared version: a version 2 file hides alpha 0 only; an older
  file also hides opaque magenta, as today. Full support for every version comes in the later
  QuickLook patch (decision above).
- **Tests:** a version 2 golden with a visible magenta draws it; `slime-jump-alpha.toml` (version 0,
  listed) draws as today; the engine and QuickLook agree frame for frame on every golden.

**Step 5: the flip. Done** (2026-11-26; the owner's yes). Version 2 is current; `version_one_to_two`
is the loader's version 1 to 2 migration; the schema refuses a missing or non-exact `█`, version 1's
`profile`/`color_space` (naming the new key) and unknown color-key names; the writer writes only the
current version and completes a current document missing the key or a `[sprite]`'s color keys; the
migration never creates a `[sprite]` (a TOML file without one stays without one: the catalog took
such a file for a sprite otherwise). 166 sprite files rewritten through the writer: every change is
the version line, `alpha = 0` on `█`, `profile` → `color_budget` (156), an added `color_palette`,
`color_budget = "Modern"` (10 files without one), and in both `colors.toml` the added key and `B`
at `alpha = 255` (proved by a script over the diff). `--compare`: the 7,504 approved hitbox lines and
`colors.toml` frame 4 now drawing magenta, nothing else; 19 recordings pass; 18,700 targeted tests
pass on both drivers (0 differences); 11 planted defects each caught by the new tests. Rulings:
- the AI prompt keeps asking for the version 1 form, which the loader upgrades (a version 2 reply
  missing the key is refused, not repaired, so moving the prompt waits for that repair);
- BitmappySprite's static fallback loader now keeps alpha (it read the key as opaque magenta, which
  a save would have written as a visible color);
- the training library still reads a palette with the key as alpha (unchanged for every library
  sprite, which all declared `█` before);
- `check_no_key_stand_in` applies to files below version 2 only (version 2 has no stand-ins);
- found, not fixed (for the owner): Bitmappy's PNG import and AI frame writer mark transparent
  pixels with RGB magenta, so an imported opaque magenta becomes transparent (as before the flip);
  and erasing in Bitmappy now means painting at alpha 0, since painting magenta paints a color.
- **What:** `CURRENT_SPRITE_FORMAT_VERSION = 2`; every actual sprite file is rewritten through the
  writer (the header line, `alpha = 0` on `█`, `profile` → `color_budget`, `color_palette` added;
  the 13 files without a budget get `"Modern"`); generated files are regenerated by their
  generators (Task 6's writers); `colors.toml` and its copy are converted by hand, `B` written as a
  visible magenta with `alpha = 255`. Listed legacy fixtures stay at their old versions.
- **Docs, same commit:** CLAUDE.md's sprite bullets (the key is (255, 0, 255, 0) on `█`; hitboxes
  fit the visible pixels, so "give it a `[sprite.hitbox]`" goes), `LOADER_README.md`,
  `ANIMATION_README.md`, the site's sprite pages, and the memory on the key glyph.
- **Tests and acceptance:** every repository check passes with no known failures for the header,
  the key or the color keys; every file's diff is only those lines (checked by a script over the
  diff, not by eye); the drawing and hitbox invariants of step 2 still hold, now with `colors.toml`
  frame 4 drawing magenta; every regeneration test is byte for byte; the full suite and `glitchygames
  verify` pass.

### Task 6: the generators keep it fixed

- **What:** every generator that writes sprite files writes through the engine's writer (header,
  `█`); a regeneration test per generator proves a rebuild reproduces the committed files.

### Task 7: ready for the `.gg.toml` rename

- **What:** the byte-identical pairs: Bitmappy's `slime_jump.toml`, a copy of `slime-jump.toml`, is
  deleted (the owner, 2026-11-26); the 6 QuickLook pairs (`Golden/` and `tools/fixtures/`) were
  audited (recommended: one copy, in `Golden/`, the only one QuickLook reads) and left as they are
  while the owner decides (a stale-golden check already exists: `tests/test_quicklook_golden_frames.py`); a test pinning the `.gg.` separator with the 4 prefix pairs as cases (`brick_wall` and
  `brick_wall_grey`, `slime-jump` and `slime-jump-n-jiggle`). `[sprite] name` is decorative and
  need not equal the file stem (decided above). The rename itself is the light-data plan's Task 0a.

## 3b. Renamed keys (the owner, 2026-11-25)

`profile` becomes `color_budget` and `color_space` becomes `color_palette` (the light-data plan's
decision 50), in version 2 (Task 5b). The owner's words and choices:

- **`color_budget`**, how many colors one sprite may use: `8-bit` (4), `16-bit` (16), `8-bit+`
  (64), `16-bit+` (256), `High Color` (32,768), `Modern` (no limit; it replaces "True Color",
  which in graphics names a palette). `█` takes one entry ("2. Yes"; already decision 1 of the
  color profiles plan).
- **`color_palette`**, the colors a sprite picks from: "It is the sprite's own palette." The
  sprite's `[colors]` are the entries it picked from that palette; the plans call `[colors]` "the
  sprite's colors", never its palette.
- **Both keys are always written** ("2. Agreed"); a file without them means `Modern` ·
  `32-bit RGBA`, and the conversion writes exactly that into the 13 files without a budget.
- **Just the keys:** a save never changes either key, and nothing suggests or fits a smaller one
  ("1. Yes 2. No 3. No 4. No Just the keys"). Checking colors against the budget and the palette is
  later work.
- The check named `profile_is_declared` today becomes the check that both keys are declared.

## 4. Tests and invariants

- Every tracked sprite file is either checked by every check or on an explicit list with a reason
  (the conservation invariant for the whole class: no sprite file goes unchecked).
- A conversion never changes a drawn frame or a hitbox (compared before and after, over black and
  white).
- `audit.py`'s counts fall to zero for every fixed issue, and `selftest.py` still proves each
  check can fire.
