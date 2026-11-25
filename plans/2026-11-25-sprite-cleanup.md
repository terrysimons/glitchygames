# Sprite clean-up before format version 2

- **Date:** 2026-11-25
- **Status:** Tasks 1 and 2 built (discovery and the failing checks, uncommitted tests: 12
  repository tests failing by design, 426 failures, `.ledger/triage-tools/sprite-audit/failing-tests.md`);
  the owner steps through the rest one task at a time.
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
- **(open, the owner)** The Zombies demo (untracked): fix its generator to write through the
  engine's writer, and whether the demo becomes a tracked workspace member.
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

### Task 5b: transparency by alpha, and fitted hitboxes (the owner's decisions)

- **What:** the engine treats only alpha 0 as transparent (no color key on magenta's RGB, no
  `is_color_transparent` by RGB); a sprite without an explicit hitbox gets one fitted to its
  visible pixels; QuickLook's plugin follows. After Task 4, so no background turns magenta.
- **Proof:** every converted sprite draws the same over black and white (backgrounds stay
  invisible); `colors.toml` frame 4 now draws magenta; each changed default hitbox is listed, old
  and new, and every golden that moves is explained before re-recording, with the owner's yes.

### Task 6: the generators keep it fixed

- **What:** every generator that writes sprite files writes through the engine's writer (header,
  `█`); a regeneration test per generator proves a rebuild reproduces the committed files.

### Task 7: ready for the `.gg.toml` rename

- **What:** decide the byte-identical pairs (Bitmappy `slime-jump`/`slime_jump`, 6 QuickLook
  pairs); a test pinning the `.gg.` separator with the 4 prefix pairs as cases (`brick_wall` and
  `brick_wall_grey`, `slime-jump` and `slime-jump-n-jiggle`); whether `[sprite] name` must equal
  the file stem (85 differ). The rename itself is the light-data plan's Task 0a.

## 3b. Renamed keys (the owner, 2026-11-25)

`profile` becomes `color_budget` and `color_space` becomes `master_palette` (the light-data plan's
decision 50). The rename rides with the version 2 conversion, not a separate pass; the check named
`profile_is_declared` today becomes the color budget check then. The 13 files without one get a
budget chosen from the colors they use, as their own small step.

## 4. Tests and invariants

- Every tracked sprite file is either checked by every check or on an explicit list with a reason
  (the conservation invariant for the whole class: no sprite file goes unchecked).
- A conversion never changes a drawn frame or a hitbox (compared before and after, over black and
  white).
- `audit.py`'s counts fall to zero for every fixed issue, and `selftest.py` still proves each
  check can fire.
