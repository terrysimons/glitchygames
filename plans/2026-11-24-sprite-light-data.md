# Light and heat data in sprite files: depth, glow, shininess and heat (sprite format version 2)

- **Date:** 2026-11-24
- **Status:** Draft for the owner's review, top to bottom (revision 8, 2026-11-25: version 2 is
  bumped first by [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b, carrying only
  transparency by alpha and the color keys `color_budget` and `color_palette`; this plan's light
  data joins version 2 afterwards, before anything is released). Built so far:
  Task 0's duplicate-color part (#346, "Sprite palettes: every color unique": the unique-color check, the five sprites fixed,
  the legacy fixtures listed in `tests/legacy_sprite_fixtures.py`); everything else is unbuilt.
- **Branch:** `feature/mascot-demo` (the owner: everything in this round stays on this branch).
- **Master plan:** [Engine lighting](2026-11-23-engine-lighting.md) (5.2 shape from the art, 5.3
  the light model, 5.4 glow, 5.6 caching, 5.8b presentation and gameplay). This plan reverses the
  master plan's "no format change" for light data, by the owner's decision of 2026-11-24 below.
- **Builds on:** [lighting sub-plan 1, the core](2026-11-23-engine-lighting-1-core.md) (built
  through Task 8) and [sub-plan 3, the owls' forest](2026-11-24-engine-lighting-3-owl-forest.md).
- **Evidence:** the surface map, `.ledger/triage-tools/sprite-light-data/surface-map.md` (every
  reader, writer, cache, check and consumer the change touches, with file and line); the owl
  measurement, `.ledger/triage-tools/owl-shading/report.md` (the `dome` decision).
- **The site page:** [Light data in sprite files](../docs/glitchygames/sprites/light-data.md),
  `docs/glitchygames/sprites/light-data.md` (for players and game makers: the format, the named
  levels, heat and the three declarations, the physics in plain words, diagrams (a) and (b) of
  section 5).

Marking: **(owner)** the owner decided it, in their words where given; **(controller)** the
controller's recommendation, for the owner to confirm; **(proposal)** this plan's, open to change;
unmarked text explains or connects.

---

## 1. Intent and the owner's decisions

**(owner)** "We're going to need a whole ass documented plan for this. Write it up. I want to
review it top to bottom. Get it wired up in the docs and put state machines together and explain
the physics and all of that."

Why the format changes now. The lighting core guesses every sprite's surface from its silhouette
and color regions (master plan 5.2), and glow and shine are declared in code (5.4). The forest
showed the limits: the owls needed a different guess (`dome`, the owl measurement), a firefly's
glowing colors are a list of RGB values copied between two packages
(`FIREFLY_GLOW_COLORS`) because glow lives in code rather than with the art, and a shadow drawn under a sprite is shaped as if it were part of the body (section
4.6). The art knows its own shape and materials; this change lets the file say so, and keeps the
guess for every file that does not.

The owner's decisions (2026-11-24):

1. **(owner) Option 3:** an optional per-frame `depth` grid, plus glow and shininess per glyph.
   Not option 1 (a grid per property: depth, glow and shininess each a grid in every frame), and
   not option 2 (a material grid, each cell naming a material defined once); option 2 stays the
   later upgrade path, should per-pixel materials be needed beyond what a glyph can say.
2. **(owner) Named StrEnums that convert to a string or a value:**
   - `Glow` (`none`, `faint`, `dim`, `soft`, `bright`, `blazing`) and `Shininess` (`matte`,
     `satin`, `glossy`, `polished`, `mirror`), each with `.level` (the number the light model
     uses) and `from_level(*, level)` (the nearest named step); renamed per enum by the
     config-format audit (I3): `Glow.emission`, `Shininess.specular_strength` and `.exponent`
     (section 3);
   - `DepthLevel`, whose values are the grid characters `0`-`F`, with members `LEVEL_0`-`LEVEL_15`
     and `NONE = '█'`, the transparency key;
   - `LightingMode` (`lit`, the default, never written; `unlit`).
3. **(owner) A `[lighting]` section keyed by glyph,** defaults never written:
   - `mode = "unlit"` (refused together with any other lighting data);
   - `[lighting.glow]` and `[lighting.shininess]`.
   - **(controller)** One glyph per line (`c = "bright"`), not an inline table: recommended; the
     owner moved on without objecting. **The controller's recommendation, owner to confirm.**
4. **(owner) Placement:** `depth` sits under `pixels` in each frame, the same size, character for
   character. `depth_from = "idle_s:0"` reuses another frame's grid, written by the writer
   automatically whenever grids match. A frame without depth falls back to today's guessed shape.
5. **(owner) The version** goes from 1 to 2. Old files stay readable through the migration chain.
6. **(owner) Presentation only** (lighting master plan 5.8b): this data never feeds gameplay light.
   (Depth, glow and shininess. Heat, decision 8 below, is gameplay data by design.)
7. **(owner) The owls use the `dome` shape** for guessed depth; their re-export writes real
   depth from the generators' geometry.

Decisions made while this plan was written (the owner, 2026-11-24, through the coordinator):

8. **(owner) A `[physics]` section beside `[lighting]`, with `[physics.heat]` keyed by glyph, the
   same shape.** "Yes, I love this." The example is Nixie's eyes glowing and producing a lot of
   heat:

    ```toml
    [lighting.glow]
    E = "bright"

    [physics.heat]
    E = "scorching"
    ```

   - **Heat comes from exactly where that glyph's pixels are in each frame.** A blink, with the eye
     glyph gone, means no heat that frame; a head turn moves the warm spot.
   - **It is gameplay data, not presentation.** It feeds the physics plan's heat sources
     (`plans/2026-11-24-physics-particles-and-fields.md`, materials and the cell grid). The
     presentation rule (lighting master plan 5.8b) forbids gameplay reading *rendered* pixels;
     glyph positions in the sprite file are exact file data, the same on every machine and
     unaffected by any graphics knob, so gameplay may read them.
   - **The trade-off:** the art drives the physics, so redrawing a heat glyph changes the physics
     and shows in golden replays.
9. **(owner) A `Heat` StrEnum** like `Glow`, with `.level` (an integer on the physics grid's
   temperature scale; named `.centikelvin`, section 3) and `from_level` (`from_centikelvin`): `ABSOLUTE_ZERO = 'absolute-zero'` (the owner: Kelvin's body
   is "beyond cold ... I'd call it absolute-zero"), `FRIGID = 'frigid'`, `COLD = 'cold'`,
   `COOL = 'cool'`, `AMBIENT = 'ambient'` (the default, never written), `WARM = 'warm'`,
   `HOT = 'hot'`, `SCORCHING = 'scorching'`, and (owner, 2026-11-26) `ROOM = 'room'`, on the 16
   centered levels of decision 52 (the table in section 3). Multi-word steps are hyphenated. Nothing physical
   reaches absolute zero: in the game it is the bottom of the scale, the strongest cold source.
   - **(owner)** `ambient`, not `neutral`: "Instead of 'Neutral' what about 'Ambient'?" It means
     **the air's temperature**: a glyph at `ambient` is as warm as the air around it, so it exchanges
     no heat, and it follows the scene's air as that changes.
   - "Ambient" is also a lighting word (`AmbientLight`, a sprite's own ambient light). The two are
     separate: physics heat in `[physics.heat]` against background light in the lighting code, in
     separate sections, and this plan always says which.
10. **(owner) Three independent declarations for one part,** never inferred from each other:

    | Declaration | Where | Kind (master plan 5.8b) | What it does | A firefly | Nixie's eyes |
    |---|---|---|---|---|---|
    | **Self-glow** | `[lighting.glow]` in the file | art | the pixel shows its own color whatever the light | `blazing` | `bright` |
    | **Cast light** | the per-frame `light` grid (decision 32, 2.9; the rest open, 10b) | presentation, switchable | lights the sprite's neighbors | its lantern's lit pixels in the grid | none, or dim glyphs |
    | **Heat** | `[physics.heat]` in the file | gameplay | the part is a heat source (or sink) on the physics grid | `ambient` (cold light: light, almost no heat) | `scorching` |

    (The Cast light row first said "a light attached at the part, in code"; the owner's decision 32,
    2026-11-25, made it the per-frame `light` grid; this rewrite is the round 6 ruling R6-I1, agreed
    by the owner. Whether code-attached sprite lights remain beside
    the grid is open, 10b question 11.)

    The naming, **(controller)** recommended, pending the owner's final word: "self-glow" (art),
    "cast light" (presentation, switchable), "gameplay light" (physics: the light level per cell),
    and "cold" and "warm" as heat words. A firefly is cold light: light, almost no heat (the
    physics plan's 3.5, Ando et al. 2008).
11. **(owner) The same version bump.** `[physics]` takes every rule `[lighting]` has: keyed by
    glyph, defaults never written, unknown names refused; `mode = "unlit"` does not affect physics
    (an unlit HUD sprite may still be hot). The surface map's writers, checks and round-trip
    conservation cover `[physics]` too.

**The palette model** (the owner, 2026-11-24, after the first audit; it replaced this plan's first
idea, a glyph identity built from color plus lighting, which the audit showed cannot survive an
edit: frames store colors, Bitmappy paints colors, and two glyphs of one color collapse into one
at the next save, audit C1 and C2):

12. **(owner) A palette is a list of entries:** each an index (the glyph), exactly one color, and
    optional properties (glow, shininess, heat; later charge, magnetism). A sprite's legend
    (`[colors]` with its `[lighting.*]` and `[physics.*]` rows) is its palette.
13. **(owner) Within a palette every color is unique.** So an index and its color identify each
    other, frames keep storing colors, and a pixel's entry is recovered exactly from its color,
    even after edits. The owner: "if we use the same index as the color that's less data to save,
    and we can detect if it's out of sync against a particular palette by very simple comparison
    rules."
14. **(owner) Properties are saved per entry, never per pixel.** "Physics must apply to the colors
    in a palette."
15. **(owner) An entry whose color is not in the sprite has no effect, and no error.**
16. **(owner) A color in the sprite that is not in its palette is an error** (out of sync), naming
    the color and where it first appears. Every transparent pixel (magenta, or any color at alpha
    0) is the transparency key's entry (decision 28), so padding, erasing and blank new frames are
    never out of sync.
17. **(owner) The checks:** in sync (the sprite's distinct colors are a subset of the palette's: one
    set comparison per sprite); unique colors (one check per palette); per-pixel properties through
    a per-frame color-to-index lookup, cached by the frame's fingerprint, then one array lookup per
    property.
18. **(owner) Gradation** by near-identical shades (unique colors one shade apart, (200, 40, 40) and
    (200, 40, 41)), not duplicate colors; duplicates are refused in version 2. Indexed frames (each
    pixel storing its entry) are the recorded later path if true duplicates are ever wanted. A
    sprite held to the NES palette cannot nudge off-palette; it picks another palette color.
19. **(owner) Palette swaps (gear), later:** named shared palettes (`ice`, `fire`) carrying colors
    and properties, swapped index to index; before a swap, the new palette must hold every index the
    sprite uses, with unique colors. A later task (Task 10), designed for now so nothing reworks.
20. **(owner) Existing duplicate colors:** the version 1 to 2 upgrade reports them; owned files are
    fixed once by nudging a shade, and the rule applies to version 2 files. "We need tests to catch
    and fix those existing sprites": Task 0, before the version bump, adds the repository check and
    fixes the files it finds (section 8).
21. **(owner) Every actual sprite in the current format; the old style only in fixtures.** "For the
    old style just make a fixtured sprite in the old style to test with, but we should convert all
    actual sprites to the new format." Every actual sprite (shipped, game, demo, app and engine
    assets) is converted to the current format: the header, the `█` key, unique colors. Old-style
    handling (the `.` key, no header, duplicate transparent glyphs) is tested only through dedicated
    legacy fixtures, in `legacy/` fixture folders with one explicit list. The repository check covers
    every sprite file except the listed legacy fixtures; the uniqueness rule has no
    transparency-key exemption.
22. **(owner) Animation timing (audit C3): agreed.** `AnimatedSprite` carries its frame timer's
    remainder instead of dropping it, and one shared function, `frame_showing_at`, walks the frames
    for the animation and for the physics' per-tick records (decisions 33-35 and 4.7 item 4 give the
    reading). Its own task, early (Task 0b), before anything reads
    heat by frame. Every golden replay and golden trace is measured with the fix first; any
    divergence goes to the owner before anything is re-recorded.
23. **(owner) Shininess: yes.** Shininess is a material property in the file (an entry's property);
    whether highlights are drawn is a switchable presentation setting (5.8b), with its own option
    and the identical-recordings test.

Decisions since the first revision (the owner, 2026-11-24, through the coordinator):

24. **(owner) QuickLook keeps working and shows the data:** version 2 preview parity tests; a header
    version check with a "made by a newer GlitchyGames" notice; panels shown only when their data is
    present: stored; lit (a default upper-left light, the file's depth or the dome guess, glow);
    depth as a heat map; heat as a heat map; a Swift port of the formulas with a cross-check test
    against the engine's pixels within a stated tolerance; fixtures shared with the engine (Task 9).
25. **(owner) Gradient maps for showing quantities** (heat, depth, temperature, pressure, charge,
    radiation): color ramps with legends, at the engine's quantized cell resolution, not per pixel
    ("quantized the way we do in the engine just visualized with colors"). QuickLook's heat panel
    shows a sprite's heat aggregated into cells (section 4.8).
26. **(owner) Heat per frame is derived from the palette, never stored.** Each frame's heat sources
    are computed from its colors, cached by fingerprint, and switch only at scheduled frame changes
    (`frame_showing_at`) and palette swaps.
27. **(owner) The physics grid's cell size is configurable down to sub-pixel** (the physics plan,
    3.4): positions in fixed point, 1/256 of a world pixel; `PHYSICS_CELL_SIZE` per scene;
    `--physics-cell-size`; an engine default of 4 world pixels; recorded with the run; platform-tuned
    or pinned. Heat placement from sprite files uses it (4.7).
28. **(owner) The transparency key is explicit** ("that makes sense": explicit over implicit, the
    owner's rule; it replaces the controller's first ruling on audit round 2 N2, an implicit key).
    Every version 2 file declares `[colors."█"]` as exactly (255, 0, 255, 0), with no properties
    allowed; the writer always writes it, whether or not any pixel uses it; Task 0's conversion adds
    it to the files lacking it (about 20); `█` is reserved for the key (the RGB (255, 0, 255) is not:
    decision 49); old files without it still load, the key added at upgrade. Why
    (the owner: "Make sure to document that RGB/RGBA special case for the █ glyph with an
    explanation of why"): section 2.6b.
29. **(owner) Duplicate colors, wherever they appear:**

    | Where | What happens |
    |---|---|
    | A version 2 file | refused at load, naming the glyphs and the color, with the fix in the message |
    | An old file (version 0 or 1) | loads, with a logged warning naming the pair |
    | Saving an old file as version 2 | the second glyph of each pair, in file order, gets the nearest unused shade (one step on one channel), and the save reports what changed; nothing is merged |
    | Bitmappy painting | cannot create a duplicate: an existing color paints that entry, a new color adds an entry |
    | An AI reply's last attempt | read by the one loader, which repairs and reports on every load (clean-up decisions: liberal in what we accept, conservative in what we send; the owner's 2026-10-30 rule), and nudges duplicates apart the same way and reports them |
    | Real repository sprites | the unique-color check fails; they are fixed at the source (Task 0) |
    | Listed legacy fixtures | exempt |
    | Magenta on any glyph other than `█` in an old file | treated as the key and converted to `█` on load |

    **(proposal)** For an old file, the second glyph's nudge is chosen at load and applied to the
    loaded pixels then (so the two stay apart through any edit before the save; in memory pixels
    are colors, and two glyphs of one color would otherwise be one), drawn one shade off, invisible;
    the load's warning names the shade the save will write.
30. **(owner) Heights are called depth:** "maybe we should call that depth. As in a depth map, more
    like 3D depth than height of the sprite." The frame key is `depth`, the reference `depth_from`,
    the enum `DepthLevel` (`LEVEL_0`-`LEVEL_15`, `NONE` for the key); `0` is the sprite's back plane
    and `F` the part nearest the viewer (2.1). The engine's stage map follows (the owner,
    2026-11-24): `HeightField` becomes `DepthMap`, beside `AlbedoMap`, `RegionMap` and `NormalMap`
    (4.1).
31. **(owner) Depth is normalized in the engine; the file sets its precision and its scale**
    (agreed point by point, 2026-11-24):
    - the engine reads `level / (depth_levels - 1)`, so `0` is 0.0 and `F` is 1.0; the pipeline
      (`DepthMap` onward) never knows the file's level count;
    - `depth_levels` is declared in `[lighting]`, and only 16 is allowed for now: the default,
      never written. A later format version may add 256, two hex characters per pixel (future
      work, not a task). The level count is precision, not performance: depth becomes normals once
      per art frame and is cached, so more levels cost no per-frame work; lighting's speed
      settings are `LightSteps` and the pixel count (the physics cell size is the physics' own
      cost, not lighting's);
    - a per-sprite `depth_scale` in `[lighting]`, a multiplier on how pronounced the relief looks:
      1.0 is today's look (the `0`-`F` range spans 15 pixels of relief, today's normals
      `strength`), 0.5 half as pronounced, 2.0 twice (4.1). It replaces today's normals `strength` setting as what the
      file controls, with a default equal to today's 1.0, so no golden changes. It is in the
      layering table and the tests.
32. **(owner) A sprite's cast light is a per-frame grid** (2026-11-25): "It's supposed to be a grid
    that matches the size of the frame." Confirmed so far, and nothing more (the owner: "Let's
    actually address each thing in turn deeply"): the per-frame `light` grid, the frame's size;
    brightness glyphs `0`-`F` (the lighting master plan's 6b change 4), `0` for casts nothing and
    `.` on a transparent pixel (the owner, 2026-11-25; 2.9);
    `light_from` reusing another frame's grid; the grids co-adjacent, in the frame or in a companion
    file; the engine derives light sources from the lit pixels; no light is placed by coordinates in
    a file. Section 2.9; every other part is an open question in section 10b, decided with the owner
    one at a time.
33. **(owner, 2026-11-25) Gameplay reads tick-tagged frames, with frame skipping.** A sprite's
    logic-phase update records, for each scene tick the frame runs, the frame showing at that tick's
    start; heat and hitboxes read those records; nothing is extrapolated, so a skipped or paused
    update changes nothing; a sprite behind catches up by skipping frames, never by slowing ("it
    should frame skip if needed, too") (audit round 6 R6-I2, agreed; 4.7 item 4).
34. **(owner, 2026-11-25) The engine advances gameplay animation in the logic phase:** any sprite
    whose frames carry gameplay data (`[physics.*]` entries, or a frame-dependent hitbox) is
    advanced before the environment step; plain art animation stays in the render phase (audit
    round 7 R7-I4; 4.7 item 4).
35. **(owner, 2026-11-25) Anchors on tick starts:** `play`, `stop`, `set_frame` and
    `set_animation` anchor at the start of the scene tick the call falls in (R6-I3, agreed).
36. **(owner, 2026-11-25) The tick counter and the pacer are two jobs** (the physics plan's 3.7):
    the pacer (`host.py`'s `TickPacer`) decides when frames show and stays as it is; the counter
    only counts (refreshes at a fixed rate, `ticks = refreshes * 60 // refresh_rate`; floor-rounded
    served microseconds at variable refresh), stops on pause, and catches up to 0.25 s (at most 4
    ticks a frame), dropping more; the gear table ("it's more like a gear ratio") follows from it.
    The scene's tick count is the one clock for tick starts (R7-I3).
37. **(owner, 2026-11-25) A light grid's sources are its patches:** "patch looks the best for this
    scene." The default is `per-patch` (each 4-connected lit patch one light, as bright as its
    highest glyph, at its brightness-weighted center); `per-pixel` and `patch-average` stay as
    switchable options (10b question 3, now decided).
38. **(owner, 2026-11-25) Glow and the light grid stay separate:** "Agree." Glow is how bright a
    pixel looks itself; the grid is what it casts (10b question 1, now decided; decision 10 stands).
39. **(owner, 2026-11-25) A cast light's type and radius are per palette entry:** "I want to support
    B natively." `[lighting.light_type]` and `[lighting.light_radius]`, keyed by glyph like glow
    (2.9a; 10b question 4, now decided); types carry no heat.
40. **(owner, 2026-11-25) Scene lighting settings stay in the scene's code:** "Agree." The scene's
    ambient and `brightness_scale` in `LightSet` for now, in a scene or map file when the engine has
    one; `set_ambient` unchanged (10b question 5, now decided).
41. **(owner, 2026-11-25) Both throbs:** "Let's add both and allow switching between them in the
    forest demo." By the file (painted grids, later key frames) and by the engine's pulse effect
    (presentation, decision 43; it replaced a first per-entry pulse-key design); gameplay light reads
    only the file's and the game's levels (2.9b; 10b question 7, now decided).
42. **(owner, 2026-11-25) Gameplay light reads the grid in integers, color later:** "I want the
    colors to be accounted for but I'm ok building it as you suggested with color coming in later."
    Glyph level times one shared integer bell table; presentation ignored; per-cell data ready for
    the emitting entry's RGB, mixed per channel in integers; a type's tint never enters gameplay
    (10b question 6, now decided).
43. **(owner, 2026-11-25) Light changes at run time, per instance:** the file holds the starting
    light; `light.set_level(glyph=..., level=...)` is gameplay (ticks, integers), `light.effect.pulse`
    and other effects presentation (switchable, never read by gameplay); never the palette; previews
    show the file's state. Throb B is now `effect.pulse`, replacing the earlier per-entry file keys
    (2.9b, 2.9c).
44. **(owner, 2026-11-25) Light key frames by animation frame** (designed now, built "eventually"):
    `[animation.frame.lighting]`, `keyframe_blend` (`linear` default, `hold`), `keyframe_rounding`
    (`nearest` default, tie toward the earlier; `up`, `down`, `earlier`, `later`), computed once at
    load (2.9d).
45. **(owner, 2026-11-25) The layer order:** the file's starting light, the file's key frames, game
    logic (`set_level`), visual effects; gameplay sees the first three (2.9c).
46. **(owner, 2026-11-25) Companion files pair by name:** "No need for the companions section. The
    engine should be able to figure it all out." `<stem>.gg.<kind>.toml` beside the sprite,
    discovered by the engine (2.10; 10b question 2, decided). **Both modes are supported (owner,
    2026-11-25):** "checker.gg.toml can contain *ALL* of the data, or you can have sub-files too -
    we need to support both modes, and the step that brings those other sections in needs to
    reconstitute the full block internally, so we're not dealing with different sections." The
    loader merges the companions into one full document before validation (2.10).
47. **(owner, 2026-11-25) The main sprite file is `<stem>.gg.toml`:** every sprite file renamed
    (2.11, Task 0a); old `.toml` names still load.
48. **(owner, 2026-11-25) A palette entry may carry a `name`:** an optional label
    (`[colors."f"] name = "flame"`), shown in Bitmappy's palette, QuickLook and the debug panels,
    used in error messages ("flame (`f`) is missing from the palette"), given to the AI, and the
    way gear swaps later match entries across palettes. Grids and property tables stay keyed by
    the one-character glyph (one way to say each thing). The owner: "Yes", to keeping glyphs the
    keys and names as labels.
49. **(owner, 2026-11-25) Transparency follows alpha everywhere; hitboxes fit the visible pixels
    by default:** only alpha 0 is invisible, the key is exactly (255, 0, 255, 0) on `█`, and
    magenta's RGB is no longer reserved (2.6b); a sprite with no collision data fits to its
    visible pixels. The owner chose to bump the version for it ("Yes, version bump"): version 2
    first carries only this and decision 50's keys, built by
    [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b (the measured hitbox and golden
    changes approved by the owner before anything is re-recorded); this plan's light data joins
    version 2 later, before anything is released. Collision data itself is designed in
    [Collision data in sprite files](2026-11-25-collision-data-design.md).
50. **(owner, 2026-11-25) The color keys are renamed in version 2:** `profile` becomes
    `color_budget` and `color_space` becomes `color_palette`. `color_budget` is how many colors
    one sprite may use: `8-bit` (4), `16-bit` (16), `8-bit+` (64), `16-bit+` (256), `High Color`
    (32,768), `Modern` (no limit; it replaces "True Color", which in graphics names a palette); the
    key `█` takes one entry (already decision 1 of the color profiles plan). `color_palette` is the
    colors a sprite picks from (`32-bit RGBA`, `NES palette`, `9-bit RGB`, ...): "It is the sprite's
    own palette." `[colors]` holds the entries it picked, called "the sprite's colors", never its
    palette. Both keys are always written; a file without them means `Modern` · `32-bit RGBA`. A
    save never changes either key, and nothing suggests or fits a smaller one ("Just the keys").
    Old files' `profile` and `color_space` are read and rewritten at the version 2 conversion
    ([Sprite clean-up](2026-11-25-sprite-cleanup.md) 3b and Task 5b;
    [the color profiles plan](2026-11-17-sprite-color-profiles.md) keeps its old words as history).
51. **(owner, 2026-11-25) A version 1 and version 2 golden pair:** QuickLook's
    `slime-jump-alpha.toml` stays as a listed old-style golden, and Task 1 adds its twin
    `slime-jump-alpha.gg.toml`: written by the version 2 writer from the old file (never by hand),
    passing every version 2 check, and drawing identically to the old file in the engine and in
    QuickLook. The owner: "Keep this and also make a slime-jump-alpha.gg.toml that is the v2 that
    lints to v2 properly."
52. **(owner, 2026-11-25) Every map has 16 levels, so every map is a lookup table:** "I think we
    should do this with all of them so we can have lookup tables." Depth, light, heat and the
    later charge, magnetism, radiation and pressure each hold 16 levels, one character `0`-`F`
    (with `.` on transparent pixels wherever the map is a grid, 2.1), and each map turns a level
    into its value through its own 16-entry table, never per-pixel math (4.4). A **centered** map
    (heat: cold, ambient, hot; charge: negative, neutral, positive) has its neutral at `8`, seven
    steps each way (`1`-`7` below, `9`-`F` above), and `0` means "not a source": the pixel is
    inert and takes on its surroundings (a stone at `0` warms with the room; `8` holds room
    temperature; `F` is scorching). Today's eight heat names become names for eight of the 16
    levels, so `warm` still reads in a file (the tables: heat in section 3, radiation in 2.2c).
    The levels are what files and sources hold; the
    physics grid's simulated cell temperatures stay whole hundredths of a kelvin (4.7), so heat
    flow between cells is not a 16 x 16 table unless cell temperatures were quantized to 16
    levels too, which would make heat spread in coarse steps (not planned; measured first if ever
    wanted). Every map can be written per color or per pixel (decision 55).
53. **(owner, 2026-11-26) A color is an instantaneous source; the engine computes the field:**
    "Make the color just be the instantaneous source", then "Record it." Every per-color property
    (light, heat, radiation, charge, magnetism; pressure only if a game later adds a per-color
    source such as a vent) is a source, never a stored field. The engine computes each field over
    the sprite and its surroundings on the physics plan's cell grid: **instant** fields (light,
    radiation, charge, magnetism) are rebuilt each tick from where the sources are now, by adding
    one precomputed stamp per source level (falloff, sign and what blocks it are the field's
    tables), through one shared field builder; **build-up** fields (heat, pressure) take their
    sources' input each tick and spread by one fixed integer step, through one shared path.
    Physics fields are gameplay (deterministic, the fixed simulation tick, integer math); light
    stays presentation. This plan stores only the sources; the physics plan owns the computation.
    Every map is written per color, per pixel, or both across frames (decision 55); pressure is
    not stored unless a game adds a per-color source.
54. **(owner, 2026-11-26) Benchmarks for every table, to measure the savings:** "I also want
    benchmarks for the LUT vs no LUT and to measure the cost savings so we can consider
    additional options." Each table (4.4's normal and shading tables, the grid-loading table, the
    sparse light list, the field stamps, the build-up step) has a benchmark that runs the same
    input both ways, with the table and by direct computation, in `tests/benchmarks/`
    (`pytest --benchmark-only`), and a test that the two give equal results. The results, per
    machine (the Mac and the three Pis), go in a report beside the other measurements
    (`.ledger/triage-tools/lookup-tables/report.md`): time per call both ways, the saving, and
    the memory each table costs, so the owner can weigh further options (more tables, a finer or
    coarser level count, packing). A table is kept only where it wins.
55. **(owner, 2026-11-26) Every map, per color and per pixel; the engine always holds grids:**
    asked per type, the owner chose depth and light brightness per pixel and glow per color, then
    asked what supporting both would take, and answered "Agreed" to this. For every map (depth,
    light brightness, light type, light radius, glow, shininess, heat, radiation, and later charge
    and magnetism):
    - **Two forms in the file.** A per-color table (`[physics.heat] F = "scorching"`) and an
      optional per-frame grid (`heat = """..."""`, `0`-`F`, `.` on transparent pixels), with
      `<map>_from` reusing another frame's grid, as `depth_from` does. A non-numeric map (light
      type) numbers its named kinds `1`-`F` in a fixed list, `0` being none, at most 15 kinds.
    - **A frame's grid replaces the table for that map in that frame; they never mix.** A `0` in a
      grid is 0, never "use the table". No layering math, no precedence question.
    - **The loader expands both into one internal grid per frame per map** (`uint8`, one byte per
      pixel; a table expands by a lookup on the glyph), so lighting and physics read only grids:
      one code path, as the merged companions are (2.10). Grids may be built on first read.
    - **A save writes each frame's map in the form it was loaded in** (as companions keep their
      file, 2.10); Bitmappy keeps the table until per-pixel painting turns that frame's map into a
      grid.
    - **One way per frame in shipped files:** a grid equal to what the table gives is a written
      default, refused by the shipped-file checks.
    - **Tests:** for each map, the same values as a table and as a grid load to identical internal
      grids and draw or simulate identically; each form saves back byte for byte; a grid on a
      frame overrides only that frame; the written-default check fires on a redundant grid; the
      expansion is benchmarked (decision 54).
57. **(owner, 2026-11-26) A table entry is a name or a level character:** "Accept both." Only
    nine of heat's and radiation's 16 levels have names, so a per-color table accepts either
    spelling (`E = "warm"` or `E = "9"`), and an unnamed level only as its character. A save
    keeps each entry's spelling as loaded; a new entry is written by name where the level has
    one, else by character. The loader resolves both to the level, so everything after the load
    sees levels only. Tests: a name and its character load to the same level; each spelling saves
    back as loaded; an unknown name or a character outside `0`-`F` is refused, naming the entry.
56. **(owner, 2026-11-26) Internal representations are pydantic models:** "Internal
    representations of these should use pydantic classes so we can validate them and serialize
    them etc." Every internal form this plan defines is a pydantic `BaseModel`, frozen where
    immutable, `extra='forbid'`: the palette and its entries, each map's 16-entry level table, a
    frame's expanded grids (one model per frame holding each map's `uint8` grid, validated for
    shape against the frame and for range 0-15 or the transparent sentinel), the merged companion
    document, and the field stamps. Validation runs once, at construction (load, or an edit that
    builds a new model); serialization goes through the models (`model_dump` feeding the one
    writer), so the file, the internal form and the tests share one definition. Arrays are held as
    validated fields (`arbitrary_types_allowed`, a validator checking dtype, shape and range, and
    a serializer back to grid text). **Hot paths:** no model is built per tick or per pixel; the
    lighting and physics steps read the arrays inside already-built models. Construction cost is
    measured with the decision 54 benchmarks (the owner's rule for pydantic in per-frame paths).
    Tests: each model refuses a wrong shape, an out-of-range level and an unknown field, naming
    it; a model's dump and reload equal the original; a sprite's file text, loaded to models and
    written back, is byte for byte the same.

What this plan decides beyond those, each marked **(proposal)** where it appears and gathered in
section 10 as questions: the depth scale (one level is one pixel), the glow formula (a blend that
keeps today's `set_emissive` as `blazing`), the shininess table, written defaults repaired at load (and refused only by the
shipped-file checks), the layering rule (switches first, then "the most specific statement wins;
at the same specificity, code beats the file"), `depth_from` existing only in the file (in memory every frame
holds its own grid), the heat scale's temperatures, and the version-aware palette rules (a file
is judged by the version it declares: audit round 2, N1).

**Found, not this plan's (audit round 2, B1):** today's engine changes a translucent magenta pixel
on save: measured 2026-11-24 (the controller's probe, static and animated sprites), it is visible at
load and erased on save. A sprite with any translucent color is stored with per-pixel alpha and no
color key, so a (255, 0, 255, 128) entry draws half pink, (128, 0, 128) over black; the save maps every magenta pixel
to the opaque key (`normalize_pixel_for_color_map`, `pixel_utils.py:274-277`), so after a save it is
transparent. It is to be fixed and recorded separately in `bugs/`, with a regression test seen
failing first. Version 2 removes the ambiguity (decision 49, 2.6b): only alpha 0 hides, the key
matches on all four values, (255, 0, 255, 0), and the writer resolves every pixel by its exact
RGBA, so a translucent magenta entry is an ordinary color that loads, draws and saves as itself.
The fix and its record land with [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b.

---

## 2. The format

Every example is Byte (`src/demos/mascot-demo/src/mascot_demo/sprites/byte.toml`), frame 0 of
`idle_s`: a 32x32 frame of 2x2 art pixels, the figure in rows 10-27 and columns 6-23, its shadow
(`z`, black at alpha 80) in rows 28-29. Glyph `3` is the top of the head (sRGB 196, 156, 112), `b`
the beak (246, 152, 52), `c` the chest light (79, 227, 255).

### 2.1 A frame with pixels and depth

**Both forms (decision 55):** depth is shown here as a per-frame grid; a per-color table (`[lighting.depth]`, one level per glyph, for flat-colored shapes) is the other form; a frame's grid replaces the table for that frame, and the engine holds grids either way.

`depth` follows `pixels` in the frame, a block of the same rows and columns: one character per
pixel, `0`-`9` and `A`-`F` (levels 0 to 15) on every pixel that is not transparent, and `.`
exactly on the transparent ones, so the grid reads as the sprite's silhouette and is typed with
ordinary keys. **(owner, 2026-11-25)** `█` appears only in `pixels`, as the transparency key; it
never appears in a depth or light grid. A grid's `.` is not a palette glyph (grids never look up
`[colors]`), so a sprite whose `pixels` use `.` as a color cannot collide with it. The loader maps
each `.` to the transparent sentinel of the normal table (4.4). The levels below are
the `dome` guess rounded to whole levels (computed, section 4.6), except the shadow, written `0`:
a shadow lies on the ground. Every row has exactly the pixel row's visible cells.

**Depth, and which way it runs** (the owner, 2026-11-24: "maybe we should call that depth. As in a
depth map, more like 3D depth than height of the sprite"; the keys were `heights` and
`heights_from` before). `0` is the back of the sprite, its flat plane; `F` is the part closest to
the viewer: Byte's belly, at `9` in the grid below, stands out the most. This is the opposite of a
3D z-buffer, where a bigger number is farther away; it is chosen so that painting "this sticks out
more" is painting a bigger number. Depth is not the physics plan's terrain elevation (its 3.4b):
depth is a sprite's surface relief for lighting (presentation data, per pixel); elevation is the
scene's terrain for physics (gameplay, per cell).

```toml title="byte.toml, animation idle_s, frame 0 (version 2)"
[[animation.frame]]
namespace = "idle_s"
frame_index = 0
pixels = """
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
██████████oooooooooo████████████
██████████oooooooooo████████████
████████oo3333333333oo██████████
████████oo3333333333oo██████████
██████ooEEEE555555EEEEoo████████
██████ooEEEE555555EEEEoo████████
██████ooEEPP55bb55PPEEoo████████
██████ooEEPP55bb55PPEEoo████████
██████oo22444444444411oo████████
██████oo22444444444411oo████████
██████oo224444cc444411oo████████
██████oo224444cc444411oo████████
████████oo2244334411oo██████████
████████oo2244334411oo██████████
██████████ooffooffoo████████████
██████████ooffooffoo████████████
████████████oo██oo██████████████
████████████oo██oo██████████████
██████████zzzzzzzzzz████████████
██████████zzzzzzzzzz████████████
████████████████████████████████
████████████████████████████████
"""
depth = """
................................
................................
................................
................................
................................
................................
................................
................................
................................
................................
..........0012332100............
..........1344554431............
........02455666655420..........
........24566777766542..........
......004567777777765400........
......035677888888776530........
......045678888888876540........
......246778899998877642........
......356788999999887653........
......356788999999887653........
......356788999999887653........
......356788999999887653........
........67788999988776..........
........56788888888765..........
..........7788888877............
..........6777777776............
............67..76..............
............56..65..............
..........0000000000............
..........0000000000............
................................
................................
"""
```

!!! note "This grid is the dome, rounded, with the shadow written 0"

    Computed from the engine's `dome` on this frame, each height rounded to a whole level, the
    shadow's cells written `0` (rows 10-13 are the ones the worked example, section 4.6, prints).
    It shows the guess's limit too: the dome counts the shadow as body (4.6's finding), so its
    peak sits at row 19.5 and the feet (rows 26-27) stand at 5-7, mid-body height. A grid from
    the owl's generator geometry (Task 6) puts the feet low; that is what writing depth buys.

### 2.2 Glow and shininess: the `[lighting]` section

**Both forms (decision 55):** glow and shininess are shown here as per-color tables; a per-frame grid (`glow`, `shininess`) is the other form; a frame's grid replaces the table for that frame, and the engine holds grids either way.

After `[colors]`, keyed by glyph, one glyph per line **(controller)**. A glyph not listed takes
no glow and the sprite's resolved material for shine (`matte` unless the game set a specular layer:
4.3); a default is never written.

```toml title="byte.toml, after [colors]"
[lighting.glow]
c = "bright"

[lighting.shininess]
b = "glossy"
c = "polished"
P = "glossy"
```

Byte's chest light glows; the beak, the chest light's glass and the eyes' pupils (`P`) shine.
`mode` is not written: `lit` is the default.

### 2.2a Depth's scale and precision: `depth_scale` and `depth_levels` (decision 31)

Two `[lighting]` keys, each with a default that is never written:

```toml title="a flatter sprite: a shield"
[lighting]
depth_scale = 0.5
```

- `depth_scale` (a number above 0, default 1.0): a multiplier on how pronounced the relief looks.
  The engine reads each cell as normalized depth, `level / (depth_levels - 1)` (`0` is 0.0, `F` is
  1.0). 1.0 is today's look: the `0`-`F` range spans 15 pixels of relief, one level per pixel,
  today's normals `strength`; 0.5 is half as pronounced, 2.0 twice (4.1).
- `depth_levels` (default 16, the only value version 2 allows): the grid's precision. A later
  format may allow 256, written as two hex characters per pixel (future work, not a task).

Byte's belly, five pixels across, `2` to `A`:

```text
depth row:   2   4   6   8   A
normalized:  0.133  0.267  0.400  0.533  0.667
at depth_scale 1.0, pixels:  2  4  6  8  10     slope at the middle pixel (8 - 4) / 2 = 2.0, tilt 63.4°
at depth_scale 0.5, pixels:  1  2  3  4  5      slope 1.0, tilt 45°
at depth_scale 0.25:                            slope 0.5, tilt 26.6°
```

### 2.2b Heat: the `[physics]` section

**Both forms (decision 55):** heat is shown here as a per-color table; a per-frame grid (`heat`, `heat_from`) is the other form; a frame's grid replaces the table for that frame, and the engine holds grids either way.

After `[lighting]`, the same shape: keyed by glyph, one glyph per line, the default (`ambient`, the
air's temperature) never written. **(owner, 2026-11-26)** Heat is centered (decision 52): 16 levels,
`8` (`room`) holding room temperature, `0` (`ambient`) not a source; a file writes a level's name,
from the table in section 3. Byte's chest light is a lamp that runs warm; Kelvin's body is the
strongest cold source the scale has; Nixie's eyes glow and burn (the owner's example; Nixie's
eye glyph is written `E` here, and her file names its real glyph when Task 6 writes it).

```toml title="byte.toml, after [lighting]"
[physics.heat]
c = "warm"
```

```toml title="nixie.toml (the owner's example)"
[lighting.glow]
E = "bright"

[physics.heat]
E = "scorching"
```

```toml title="kelvin.toml (his body glyph, written K here)"
[physics.heat]
K = "absolute-zero"
```

Heat is **gameplay data**: each frame, the pixels of a heat glyph are a heat source (or, below the
air's temperature, a sink) on the physics grid, exactly where they are drawn in that frame (section
4.7). `mode = "unlit"` does not touch it: a HUD sprite that is never lit may still be hot.

Every row of `[lighting.*]` and `[physics.*]` is a property of one palette entry (decision 14):
the glyph names the entry, and the entry's one color says where it is in every frame. Glyphs that
TOML cannot write bare (`.`, `#`, `"`, `█`) are quoted, as `[colors]` quotes them:
`"." = "warm"`.

### 2.2c Radiation: `[physics.radiation]` (owner, 2026-11-26)

**Both forms (decision 55):** radiation is shown here as a per-color table; a per-frame grid (`radiation`, `radiation_from`) is the other form; a frame's grid replaces the table for that frame, and the engine holds grids either way.

The owner: "Ok great. Yes, let's plan", to radiation as the first map on the plain `0`-`F` scale
(decision 52: `0` is not a source, `F` the strongest), beside heat, the first centered one. It has
heat's shape exactly: keyed by glyph, one glyph per line, a property of one palette entry, never on
a transparent glyph, the default (`none`, level `0`) never written, gameplay data that `mode =
"unlit"` does not touch.

```toml title="a stone with glowing ore (its ore glyph written o here)"
[physics.radiation]
o = "intense"
```

The 16 levels (each √2 stronger than the one below, so strength doubles every two levels; reach is
where the field falls to the lowest level, on the default 4-pixel cell; **proposal** first values
for the physics plan to tune, in one table, `RADIATION_LEVEL_STRENGTH`, as heat's are):

| Level | Name | Strength | Reach | Example |
|---|---|---|---|---|
| `0` | `none` (the default) | 0 | none | not a source |
| `1` | `trace` | 1 | 1 cell | a watch dial |
| `2` | | 1.4 | 1 cell | |
| `3` | `faint` | 2 | 1-2 cells | a smoke detector |
| `4` | | 2.8 | 2 cells | |
| `5` | `low` | 4 | 2 cells | old ceramic glaze |
| `6` | | 5.7 | 2-3 cells | |
| `7` | `moderate` | 8 | 3 cells | uranium ore |
| `8` | | 11 | 3 cells | |
| `9` | `high` | 16 | 4 cells | a medical source |
| `A` | | 23 | 5 cells | |
| `B` | `intense` | 32 | 6 cells | glowing ore |
| `C` | | 45 | 7 cells | |
| `D` | `severe` | 64 | 8 cells | a reactor leak |
| `E` | | 91 | 10 cells | |
| `F` | `lethal` | 128 | 11 cells | a reactor core |

The type is a `Radiation` StrEnum like `Heat` (named levels, `.level`, `NONE = 'none'` the default),
in `material_data.py`. Strengths are held as integers in the physics plan's fixed point (the table's
decimals are for reading). Each tick the radiation glyph's pixels are sources at exactly the
positions heat uses (4.7 items 1 and 2: the tick's recorded frame, the shared fixed-point rounding,
the area-weighted writes), and the field they make is the physics plan's (its 3.4d: an instant
field, rebuilt each tick from stamps, blocked by solid cells; decision 53). A game reads a cell's
value and decides what it does; the engine never does.

### 2.3 `depth_from`: one grid for many frames

Five of Byte's six `idle_s` frames (0, 1, 3, 4 and 5) share frame 0's silhouette, so their dome
grids match; frame 2's silhouette differs. The writer writes each grid once, on the first frame
that has it, and every later frame with an identical grid says where to find it:
`"<animation>:<frame>"`, the animation's `namespace` and the frame's position in it.

**"First" and "position" mean load order** (audit I4): the order of
`sprite_toml.frame_tables_in_load_order` (`sprite_toml.py:236-257`), which sorts an animation's
frame tables by `frame_index`, counting every frame table, empty ones included (the loader later
skips an empty frame, so a position in memory can differ; the reference never uses that). The
writer writes `frame_index` as that same position, so in every file the engine writes, file order,
`frame_index` and load order agree; only a hand-written file with shuffled `frame_index` values can
make them differ, and the reference still means load order there. One function resolves references
and the writer uses the same one.

```toml title="byte.toml, animation idle_s, frame 1"
[[animation.frame]]
namespace = "idle_s"
frame_index = 1
pixels = """
...
"""
depth_from = "idle_s:0"
```

`depth_from` is written by the writer, never kept as a link in memory **(proposal)**: loading
resolves it to the named frame's grid (one shared, read-only grid object), and every save works the
references out again by comparing grids. So renaming, reordering or deleting frames or animations
can never leave a reference pointing at the wrong frame (the surface map's risk 1, the renumbering
of `frame_index` by position, is closed by construction), and a person may write `depth_from` by
hand: it loads, and the next save writes whatever reference the grids imply.

**Fixed points** (audit I3): a file may say the same thing two ways (two frames carrying the same
full `depth`, or a reference to a later frame's grid). Both load, to the same resolved grids, and
the writer writes the one canonical form (each grid on its first frame in load order, every later
match as a reference). So the conservation check compares **resolved grids**, not the written
`depth`/`depth_from` keys: the written form is a compression, as the alpha = 255 default already
is in `check_save_keeps_the_parsed_document` (`sprite_files.py:474-479`). Chains (a reference to a
frame that is itself a reference) stay refused, because resolving them adds nothing a writer would
ever produce.

### 2.4 An unlit sprite

A sprite whose art must never be lit (a HUD icon, a painted backdrop) says so once:

```toml title="a HUD heart"
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "Heart"
pixels = """
█HH█HH█
HHHHHHH
█HHHHH█
██HHH██
███H███
"""

[colors]
[colors."H"]
red = 232
green = 48
blue = 40

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0

[lighting]
mode = "unlit"
```

`mode = "unlit"` is refused beside any other light data (`[lighting.glow]`, `[lighting.shininess]`,
any `depth` or `depth_from`): an unlit sprite takes no light, so the data would be dead. The
game's code may still light it (section 5a: the code's `include` is a later layer than the file).

### 2.5 A static (one-frame) sprite

A static sprite's `depth` sits under its `pixels` in `[sprite]`, by the same rules.
`depth_from` is refused there: a one-frame file has nothing to refer to.

```toml title="a stone"
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "Stone"
pixels = """
██gggg██
█gGGGGg█
gGGGGGGg
█gggggg█
"""
depth = """
..0110..
.124421.
01344310
.011110.
"""

[colors]
[colors."g"]
red = 96
green = 100
blue = 108

[colors."G"]
red = 132
green = 136
blue = 146

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0

[lighting.shininess]
G = "satin"
```

### 2.6 A file with no light or heat data

A version 2 file with no light data is a version 1 file converted by the version 2 bump
([Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b): the header says `version = 2`, the key
entry has `alpha = 0`, and `[sprite]` carries `color_budget` and `color_palette` (decision 50).
Nothing else changes. It draws as the same file did at version 1 but for two things the owner
chose (decision 49): an opaque magenta under a glyph other than `█` now draws (`colors.toml`'s
`B`), and a sprite with no hitbox in its file collides as its visible pixels. Every actual sprite
in the repository is in the current format (decision 21): Task 0 converted every one (the header,
the `█` key, unique colors), and clean-up Task 5b rewrites every one at version 2 in the bump's own
commit, generated files through their generators. Old-style files remain readable through the
migration chain, tested only by the listed legacy fixtures. Generated files must be rewritten with
the bump, because the engine's writer always writes the current version (`write_sprite_toml`
writes `sprite_header_text()` from the constant, `sprite_toml.py:485`, and ignores the document's
own header, so the generators' `'version': 1` changes nothing) and their byte-for-byte regeneration
tests would otherwise fail from the bump on (audit I1). This plan's light data then joins version 2
without another bump: a file with none of it is unchanged.

```toml
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "Byte"
color_budget = "8-bit+"
color_palette = "32-bit RGBA"
```

### 2.6b The transparency key: why (255, 0, 255, 0), and why only alpha hides

The owner: "Make sure to document that RGB/RGBA special case for the █ glyph with an explanation
of why." The rule (decisions 28 and 49):

- **Only alpha 0 is invisible.** Any glyph whose color has alpha 0 draws nothing; every other
  color draws, opaque magenta included.
- The transparency key is exactly (255, 0, 255, 0): red, green, blue **and** alpha are its
  identity. Version 2 declares it explicitly in every file, whether or not a pixel uses it, and
  `█` must be exactly this, and nothing else may be `█`:

    ```toml
    [colors."█"]
    red = 255
    green = 0
    blue = 255
    alpha = 0
    ```

- **Magenta's RGB is not reserved.** (the owner, 2026-11-25: "Set the magenta to (255, 0, 255,
  255) so it can be drawn", then "We'll convert everything and update the plugin.") An opaque or
  translucent magenta under another glyph is an ordinary color, such as `colors.toml`'s frame 4
  (`B`). A non-key entry at alpha 0 (`.` = (0, 0, 0, 0)) stays allowed: per-pixel alpha (2.7).
- **A sprite with no hitbox in its file collides as its visible pixels** (the owner: "default
  becomes 'shrink to fit'"). The key is stored as (255, 0, 255, 0) inside the engine, so a frame's
  `opaque_bounds`, and with it the default hitbox, leaves key pixels out.

Why:

- **The file states the truth.** Alpha 0 means transparent. Old files wrote the key as opaque
  magenta (no alpha means 255), and a special rule turned it invisible: implicit, and misleading to
  anyone reading the file.
- **One rule, no exceptions.** Old files had two ways to be invisible (alpha 0, or opaque magenta
  by RGB), so a sprite could not draw a solid magenta, and the color key hid it on some frames and
  not others. With alpha alone, what a file says is what is drawn.
- **Saving was ambiguous.** The writer turned any (255, 0, 255) pixel into the key, so a
  half-transparent magenta pixel, drawn pink at load, was erased by a save (bug B1, section 1).
  Version 2's writer resolves every pixel by its exact RGBA: only an exact key match is written
  `█`, so every color survives a save.
- **Hitboxes from the art.** A frame's default hitbox was its whole frame (the key stayed opaque in
  the frame image), so untagged sprites collided as rectangles. Fitting the visible pixels is what
  a game maker expects; an explicit hitbox still wins.

What it changes, measured before anything is re-recorded
([Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b, step 1): the default hitboxes of the
sprites with no hitbox in their files (the survey: 54 animated and 29 static, among them
paddleslap's ball and paddles, Clockwork Keep's cogs and platforms, the owls, the firefly and
Drawing Fire's soldier) and any golden replay those hitboxes move. The owner reads the list and
says yes before the goldens are re-recorded. Old files (versions 0 and 1) load through the
migration, in which opaque magenta on any glyph is still the key, so they draw as they always did.

### 2.7 The rules, and what is refused

Every refusal names the file and the path, in the format the loaders use today
(`<source>: <path>: <problem>`), and fails the load: a sprite with bad light data never loads half
lit.

**Where the rules run** (audit I2). Every loader calls `validate_sprite_file` (`animated.py:2087`,
`bitmappy_sprite.py:274` and `:762`), and today `_document_problems` runs only on write and split
(`sprite_toml.py:472`, `:542`). So `validate_sprite_file` calls one pygame-free function,
`material_data.palette_problems(document=..., source_name=...)` (section 3), after the schema; the
writer's `_document_problems` calls the same function, so every loader, the writer, the AI generator
and the future AI service package refuse alike and with the messages below. The schema types the new
values as plain `str` (and tables of `str`), so pydantic checks only that they are strings and
tables; the names, grids, references and the palette rules are `palette_problems`' own, and its
messages are the ones in these tables, not pydantic's.

**Version-aware** (audit round 2, N1; the controller's ruling). `parse_sprite_toml` upgrades before
it returns (`sprite_toml.py:274-295`) and rewrites the header, so the validator would see every file
as version 2. So the declared version travels with the document: `upgrade_sprite_document` returns
it beside the upgraded document (an `UpgradedSprite(document=..., declared_version=...)`, out of
band, never a key in the document), and `palette_problems(*, document, source_name,
declared_version)` applies the palette rules by it: a declared version 2 file refuses duplicates
and glyphs missing from `[colors]`; a declared version 0 or 1 file keeps its old behavior (below).
The checks that a version 1 file carries no version 2 key and no top-level `[lighting]` or
`[physics]` of its own run in the upgrade itself, on the document as declared (2.7's last
`[lighting]` rows).

**Repaired at load, never refused** (the audit's reading of question 3, adopted as the proposal):
a written default (`mode = "lit"`, `c = "none"`, `"matte"`, `"ambient"`) and an empty table
(`[lighting.glow]` with no rows, an empty `[lighting]` or `[physics]`) load, with a recorded repair
logged once per compile, as ragged pixel rows are (`normalize_pixel_rows`' `repairs`). Writers never
write them, the conservation check normalizes them away (as it already does `alpha = 255`), and the
shipped-file check `check_light_data_has_no_written_defaults` refuses them in committed files.

**The palette (decisions 12-17):**

| Rule | Refused with |
|---|---|
| (declared version 2) `[colors."█"]` is declared, as exactly (255, 0, 255, 0) (decision 28, 2.6b) | `colors: no [colors."█"]; a version 2 palette declares the transparency key: [colors."█"] red = 255, green = 0, blue = 255, alpha = 0` (and `colors.'█' is (255, 0, 255, 255); the transparency key is exactly (255, 0, 255, 0)`) |
| (declared version 2) Every color in `[colors]` is unique, RGBA normalized as below (decision 29) | `colors: 'x' and 'y' are both (67, 178, 104, 137); every color in a palette is unique: change 'y' one shade, to (67, 178, 105, 137), the nearest unused` |
| (declared version 2) Every glyph in every frame's `pixels` is in `[colors]` (in sync) | `animation[0].frame[2].pixels: glyph 'q' (row 5, column 7) is not in [colors]; the sprite and its palette are out of sync` |
| (in memory, before lighting, physics or a save) every color a frame holds is a palette color, transparent colors mapping to the key's entry | `Byte: color (12, 34, 56) at animation 'idle_s' frame 2, row 5, column 7 is not in the palette; the sprite and its palette are out of sync` |

In version 2 the out-of-sync pixel is an error. Version 0 and 1 files load as they always did
(decision 5), following decision 29's table: a glyph missing from `[colors]` becomes transparent,
reported; the upgrade maps **every key the old style wrote** to the declared key (255, 0, 255, 0)
(audit round 3, R3-I1; the controller's ruling): an existing opaque `█` (the form every version 1
file has, Task 0's conversion included) and any glyph whose color is opaque magenta (the old
`.`, `@`, `0` and so on; a `.` of another color, such as (0, 0, 0, 0), is not the key and stays
its own entry, R4-m1), magenta at alpha 255 or with no alpha, each converted to `█`; a palette without `[colors."█"]` gets it added
(decision 28); an old file's **translucent magenta** entry (alpha 1-254) stays its own color,
drawn as today (half pink) and saved forward as itself, since version 2 does not reserve magenta
(decision 49); and duplicate colors load
with a logged warning naming the pair (`slime-jump.toml: version 1 palette has duplicate colors:
'u' and 'v' are (34, 121, 84, 137); 'v' will be saved as (34, 121, 85, 137)`). Nothing is merged:
the second glyph of each pair, in file order, takes the nearest unused shade (one step on one
channel), chosen at load and applied to the loaded pixels so the two stay apart through any edit
(**proposal**, decision 29's note), and written by the next save, which reports the change. (The
repository's own five duplicates were fixed by hand in #346 ("Sprite palettes: every color unique"), nudging the glyph with
fewer pixels; that was a one-off review choice. Every automatic path, a forward save and the AI
repair, nudges the second glyph in file order, decision 29; Bitmappy cannot create a duplicate.)
So a legacy sprite always has a valid `Palette` (5f). That legacy path is tested only through the listed legacy fixtures (decision 21):
every actual sprite in the repository is in the current format. An entry whose color appears in no
frame is fine: it has no effect and raises nothing (decision 15).

**Normalized colors** (audit round 2, N3 and M3). Colors are compared as RGBA, a color written
without alpha (or with `alpha = 255`) being alpha 255, so an opaque frame's RGB pixels and an RGBA
entry compare alike. **Every pixel resolves by its exact RGBA to its own entry** (the controller's
ruling on audit round 4, R4-I4), and the key is matched exactly too: a **stored pixel** of
(255, 0, 255, 0), the form the loader gives the declared key, is the key's entry, and an opaque
magenta pixel is the color of its own entry (decision 49). A
non-key entry at alpha 0 (for example `.` = (0, 0, 0, 0)) is allowed in version 2 and
kept: its pixels resolve to it, are written back as `.`, and stay (0, 0, 0, 0) in stored pixels
and frame images, so a save never turns them into the key. An alpha-0 pixel whose RGBA matches no
entry (a path that wrote one without an entry) is out of sync, as any stray color. Both kinds are
transparent for `transparent_glyphs` and `is_color_transparent` (drawn invisible, `.` in a depth
or light grid, no properties allowed).

**The key versus per-pixel alpha** (the owner, 2026-11-25: "This is per-pixel alpha for more
complex sprites, and it's perfectly allowed"). Palette entries of any alpha, 0 to 255, are a
supported part of version 2, fully transparent non-key colors included, for sprites that need
per-pixel alpha; they are not an oddity to simplify later. The two stay distinct:

| | The transparency key `█` | A transparent palette color (for example `.` = (0, 0, 0, 0)) |
|---|---|---|
| What it is | the reserved key, its own meaning | ordinary per-pixel alpha |
| In the file | exactly (255, 0, 255, 0), always declared | any color at alpha 0 (any alpha 0-255 for translucent colors) |
| Inside the engine | (255, 0, 255, 0) in the color map, frame images and stored pixels, hidden because its alpha is 0 (decision 49) | its exact RGBA |
| Default hitbox | outside the bounds: alpha 0 is not visible, so an untagged sprite collides as its visible pixels (decision 49) | outside the bounds, the same way |
| On save | only an exact key match is written `█` | written as its own glyph, exactly (the exact-RGBA save) |
| Properties | none, ever | none at alpha 0 (an invisible pixel can neither glow nor heat); any at alpha 1-255 |

A constructed fixture's round trip (Task 1) proves the second column survives editing and saving.
(Bitmappy's `flame.toml`, the first example found, had `.` = (0, 0, 0, 0) as a stand-in for the key;
the owner, 2026-11-25, had it converted to `█` through the engine's writer, with shown frames and
hitboxes identical, and a sweep found no other real file with a non-key alpha-0 entry.) A stored pixel of
magenta at any alpha above 0 is its own entry, a color, as it is drawn, and a save writes it back as
itself (B1, fixed by the exact-RGBA save).

**Depth (`[sprite] depth` or a frame's `depth`):**

| Rule | Refused with |
|---|---|
| A string, tidied as `pixels` is (trailing whitespace, outer blank lines and shared indentation removed: `normalize_pixel_rows`' tidying), never repaired | `animation[0].frame[2].depth must be a string, not int` |
| Only beside `pixels` | `animation[0].frame[2]: depth without pixels` |
| As many rows as `pixels` | `animation[0].frame[2].depth: 31 rows; pixels has 32` |
| Each row as many cells as the pixel row | `animation[0].frame[2].depth: row 5 has 31 cells; pixels row 5 has 32` |
| Each cell `0`-`9`, `A`-`F` or `.` | `animation[0].frame[2].depth: row 5, column 7 is 'g'; a depth is 0-9 or A-F, or . on a transparent pixel` |
| Capitals only | `animation[0].frame[2].depth: row 5, column 7 is 'a'; depth levels are written in capitals: 'A'` |
| `.` exactly on transparent pixels, as `material_data.transparent_glyphs` decides them (section 3: `█`, any glyph at alpha 0, an old file's opaque magenta glyph, a space, padding; never translucent magenta) | `animation[0].frame[2].depth: row 5, column 7 is . but the pixel is not transparent; give it a depth 0-F` |
| A level only on pixels that are not transparent (partial alpha counts: a shadow at alpha 80 takes a level) | `animation[0].frame[2].depth: row 5, column 7 is '3' but the pixel is transparent; write . there` |
| (`light`, the same rules, 2.9) `0`-`F` on visible pixels, `.` exactly on transparent ones; `0` casts nothing | `animation[0].frame[2].light: row 2, column 3 is '4' but the pixel is transparent; write . there` |
| Not with `depth_from` | `animation[0].frame[2]: depth and depth_from together; keep one` |
| A frame whose `pixels` needed a row repair (ragged rows, blank lines between rows) may not carry depth: the repair would move cells under the grid. A palette key repair (`palette_key_problems`: a key that is not one code point, dropped) moves no cell and does not count (audit M14) | `animation[0].frame[2].depth: the pixels needed a repair (row 4 is short); repair the pixels first` |

**`depth_from` (frames only):**

| Rule | Refused with |
|---|---|
| A string `"<animation>:<frame>"`, the frame a whole number from 0 | `animation[0].frame[2].depth_from must be "<animation>:<frame>" (idle_s:0), not 'idle_s'` |
| The animation exists | `animation[0].frame[2].depth_from: 'idle_x:0' names no animation 'idle_x'` |
| Its name is unique in the file | `animation[0].frame[2].depth_from: 'idle_s' is the name of 2 animations; depth_from needs a unique name` |
| The frame exists | `animation[0].frame[2].depth_from: 'idle_s:9': animation 'idle_s' has 6 frames (0-5)` |
| Not this frame | `animation[0].frame[2].depth_from: 'idle_s:2' names this frame` |
| The frame exists, counted in load order (2.3), empty frame tables included | (as above) |
| The named frame has its own `depth` (no chains: the writer always names the grid's first frame) | `animation[0].frame[2].depth_from: 'idle_s:1' uses depth_from itself; name the frame with the grid, 'idle_s:0'` |
| The same size | `animation[0].frame[2].depth_from: 'idle_s:0' is 32x32; this frame is 30x32` |
| The same transparent pixels (the grid's `.` must fall on this frame's transparent pixels) | `animation[0].frame[2].depth_from: 'idle_s:0' has . at row 3, column 9, where this frame's pixel is not transparent` |
| Never in `[sprite]` | `sprite.depth_from: a static sprite has one frame; write depth` |

**`[lighting]`:**

| Rule | Refused with |
|---|---|
| A table with only `mode`, `glow`, `shininess`, `depth_levels`, `depth_scale` (and `light_type`, `light_radius`, 2.9a, in whichever version question 10 places the cast light) | `unknown key lighting.colour` |
| `depth_levels`, when written, is 16 (writing 16 is a default: repaired at load) | `lighting.depth_levels: version 2 allows only 16 depth levels, not 256` |
| `depth_scale`, when written, is a finite number above 0 (writing 1.0 is a default: repaired at load) | `lighting.depth_scale must be a number above 0, not -1` |
| `mode`, when written, is `"unlit"` | `lighting.mode must be "unlit", not 'dark'` |
| `unlit` alone | `lighting.mode: "unlit" with lighting.glow; an unlit sprite takes no light data` (likewise with `lighting.shininess`, `lighting.depth_scale`, `lighting.depth_levels`, and with `animation[0].frame[2].depth` or `depth_from`) |
| `glow` and `shininess` are tables of glyph = name | `lighting.glow must be a table of glyph = "level", not str` |
| Each name is a member's value | `lighting.glow.c: 'shiny' is not a glow; one of none, faint, dim, soft, bright, blazing` (shininess: `one of matte, satin, glossy, polished, mirror`) |
| Each glyph is in `[colors]` | `lighting.glow.q: no color 'q' in [colors]` |
| Never a transparent glyph (the key, or any color at alpha 0: an invisible pixel can neither glow nor shine) | `lighting.glow.█: the transparency key takes no light data` (`lighting.glow.z: 'z' is transparent (alpha 0); a transparent color takes no light data`) |
| A version 1 document carrying a game's own top-level `[lighting]` or `[physics]` table (allowed before version 2: sprite_file_schema rule 3) | the upgrade refuses it, naming the table: `byte.toml: version 1 has a top-level [lighting] table of its own; version 2 reads [lighting] as light data: rename the table` (audit M1; none is shipped) |
| A file that says `version = 1` but uses a version 2 key | `byte.toml: animation[0].frame[2].depth is a version 2 key in a version 1 file; write version = 2` (checked before the upgrade, audit M1) |

**`[physics]`** takes every rule `[lighting]` has (owner, decision 11):

| Rule | Refused with |
|---|---|
| A table with only `heat` and `radiation` (more keys arrive with the physics plan's materials) | `unknown key physics.wetness` |
| `heat` is a table of glyph = name | `physics.heat must be a table of glyph = "level", not str` |
| Each entry is a member's name or a level character `0`-`F` (decision 57) | `physics.heat.E: 'boiling' is not a heat; one of absolute-zero, frigid, cold, cool, room, warm, hot, scorching` (and `physics.radiation.o: 'glowing' is not a radiation level; one of trace, faint, low, moderate, high, intense, severe, lethal`) |
| Each glyph is in `[colors]` | `physics.heat.q: no color 'q' in [colors]` |
| Never a transparent glyph (the key, or any color at alpha 0: no invisible heat or radiation sources, audit round 2 M3) | `physics.heat.█: the transparency key takes no physics data` (likewise for an alpha-0 glyph, and for `radiation`) |
| The default never written (`ambient`, `none`) | `physics.heat.c: 'ambient' is the default; leave it out` (a shipped-file check, as for every written default) |
| Allowed beside `mode = "unlit"` | (never refused: lighting and physics are independent) |

A property row on the transparency key's glyph is refused at load (above); in memory, an entry
recolored to the key in Bitmappy loses its properties at that moment, with a note in the editor's
status line, so a save never meets the case (audit I5).

### 2.8 Every table a sprite file can hold, by version (the config-format audit)

The config-format audit (`.ledger/triage-tools/config-format-audit/audit.md`, its 2a-2d and I5,
I7) listed every table sprite files hold today. What version 2 does with each:

| Table | Owner | Version 2 |
|---|---|---|
| `[glitchygames]`, `[sprite]`, `[[animation]]`, `[[animation.frame]]`, `[colors]` | the engine | as today, plus this plan's keys |
| `[sprite.hitbox]`, `[animation.frame.hitbox]` | the engine | **preserved unchanged** (TOML hitboxes win over the default, CLAUDE.md) |
| `[[transition]]` | the engine (the animation state machine) | **preserved unchanged**; its float conditions (`timer > 0.3`, `velocity_y > 10.0`) move onto ticks and sub-pixel units as the physics plan's 3.7 follow-up, not this plan's |
| `[lighting]`, `[physics]` | the engine, new | this plan |
| `[swatches.<set>.<part>]` | a game (Drawing Fire's swatch sets; two real files, `livery.helmet` and `livery.uniform` in `soldier.toml` and its QuickLook copy) | **preserved exactly as written today**; Task 10 cites it as its predecessor |
| `[alpha]` (`blending = true`) | none: a dead legacy table whose writer, `_write_toml_alpha` (`animated.py:3350-3361`), has no caller | the version 1 to 2 upgrade **drops it and reports it** (per-color alpha already says everything); a legacy fixture and its test; the dead writer removed with the version 2 work |
| Any other top-level table | a game's own | **preserved** at load and written back as is by `write_sprite_toml` and `AnimatedSprite.to_text` (as in version 1); **dropped** by `split_sprite_text`, deliberately (a one-frame split carries the sprite, not the game's data), with a test; the static `BitmappySprite` writer keeps it (6.2, Task 2's test) |

**Reserved top-level names** (I5, the controller's ruling): version 2 reserves `lighting`,
`physics`, `palettes`, `swatches` and `ramps` for the engine. `[lighting]` and `[physics]` are read
now; `palettes` (Task 10) and `ramps` (the color profiles' later key) are reserved and refused in a version 2 file until the version that defines
them; `[swatches]` stays the game-owned table it is today, kept verbatim, until the engine's palette
swaps take it over (Task 10). The version 1 to 2 upgrade refuses a game's own table under a
reserved name other than `swatches`, naming it (as it already does for `[lighting]` and
`[physics]`). `lights` was reserved first, for coordinate-placed scene lights in sprite files; the
owner's grid model (decision 32: no light placed by coordinates in a file) removes that reason, so
it is removed (audit round 5, R5-m5). Where the ambient and `brightness_scale` live is open (10b
question 5).

**Unknown top-level tables, by version:** version 0 and 1 keep them at load and write them back;
version 2 does the same for every unreserved name, and refuses a reserved one it does not yet read
(`palettes: a reserved table this engine does not read yet; update glitchygames`). Unknown keys
inside an engine section are refused in every version, as today.

**New `[physics.*]` tables are format bumps** (I7; the controller asked for a choice). Each later
physics table (charge, magnetism, radiation, with its own StrEnum, a signed scale where needed, and
a default never written) arrives with a format version bump, batched into one bump when several land
together. Why a bump rather than "reserved keys refused until their version": the two refuse the
same files in the same words ("update glitchygames"), but a bump is the rule the format already
states (`sprite_toml.py:25-27`: bump when an older reader cannot read a file), it makes the header
say what a file needs, and it keeps one mechanism, the version check, rather than a second,
per-key one. So version 2's `[physics]` holds `heat` and `radiation` (owner, 2026-11-26: radiation
is planned now, 2.2c, and joins version 2 with the rest of the light data before anything is
released, so it needs no bump of its own), and refuses any other key.

### 2.9 Cast light: the per-frame `light` grid (decision 32; only what is confirmed)

**Both forms (decision 55):** light brightness is shown here as a per-frame grid; a per-color table (`[lighting.light]`, one level per glyph) is the other form; a frame's grid replaces the table for that frame, and the engine holds grids either way.

A sprite's cast light, the light it throws on its neighbors, is a grid in each frame, the same size
as the frame, beside `pixels` and `depth`, one character per pixel: a brightness glyph `0`-`F` (the
lighting master plan's 6b change 4: level / 15 × the scale it names) on every visible pixel, `0`
for one that casts nothing, and `.` exactly on the transparent pixels, as in the depth grid
(**owner, 2026-11-25**; the rules are depth's, 2.7: a level on a transparent pixel, or `.` on a
visible one, is refused, naming the row and column). A firefly's lantern, brightest at its center:

```toml title="a firefly, one frame"
[[animation.frame]]
namespace = "flicker"
frame_index = 0
pixels = """
█████
██y██
█yYy█
██y██
█████
"""
light = """
.....
..4..
.4D4.
..4..
.....
"""
```

- **`light_from = "<animation>:<frame>"`** reuses another frame's grid, as `depth_from` does (2.3).
- **Co-adjacent:** the grids sit in the frame, or (the owner's option) in a companion file holding
  the same grids frame for frame: `ember.gg.lighting.toml` beside `ember.gg.toml`, paired by name
  (decisions 46 and 47, 2.10, 2.11).
- **Sources come from the lit pixels:** the engine derives the light sources from the grid, so a
  light moves with its sprite and animates with it (a throbbing frame with its own grid is one way;
  whether a light's type also throbs between glyph levels is open, 10b questions 4 and 7; R7-m8).
- **No coordinate-placed lights in files:** nothing in a file places a point light by position. An
  earlier draft of the lighting master plan (6b change 4) showed `[[lighting.points]]`; it is
  withdrawn there.

### 2.9a A cast light's type and radius, per palette entry (decision 39)

**Both forms (decision 55):** light type and radius are shown here as per-color tables; per-frame grids (`light_type`, numbered kinds `1`-`F`, and `light_radius`) are the other form; a frame's grid replaces the table for that frame, and the engine holds grids either way.

The owner (2026-11-25, 10b question 4: "I want to support B natively"): a cast light's falloff
`radius` and its light `type` are properties of palette entries, written as glow is, keyed by glyph:

```toml
[lighting.light_type]
y = "incandescent"

[lighting.light_radius]
y = 48
```

- **`light_type`:** one of the lighting master plan's 5.3b types, by name (`incandescent`,
  `fluorescent`, `candle`, `firefly`, `led`, `screen-glow`), a presentation profile (color, shape,
  flicker) only: **a type carries no heat** and never implies one (decision 10).
- **`light_radius`:** a whole number of the sprite's native pixels above 0, the bell curve's radius
  (5.3b: brightness 0.61 at one radius, about off at three).
- **Patches split by type and radius** (**the controller's proposal**): a light is made only of
  4-connected lit pixels whose palette entries share the same type and radius, so a filament next
  to a tube becomes two lights. This applies under all three combine modes (decision 37's
  `per-patch` default, `per-pixel` and `patch-average`).
- **Defaults** (**proposal**): an entry with lit pixels and no `light_type` casts a plain bell curve
  (no color, shape or flicker transform; its color is the entry's own color); with no
  `light_radius`, a radius of 48 native pixels (the firefly's tuned reach in the forest, the only
  measured precedent). Defaults are never written (2.7's rule: written ones are repaired at load).
- **No sprite-wide default key** (**proposal**): a sprite whose lit entries share one type or radius
  writes one line per lit entry, usually one or two lines, so a sprite-wide key would save little
  and add a layer, a layering row and a write rule; it can be added later if files show repetition.
- **Rules** (in 2.7's style): each glyph is in `[colors]` and not transparent; a `light_type` is a
  known name (`lighting.light_type.y: 'neon' is not a light type; one of incandescent, fluorescent,
  candle, firefly, led, screen-glow`); a `light_radius` a whole number above 0
  (`lighting.light_radius.y must be a whole number of pixels above 0, not -4`); an entry with a type
  or radius but no lit pixels in any frame has no effect and raises nothing (decision 15).
- **Tests** (written with the grid's task, which waits on 10b question 10): two types in one
  patch give two lights; a missing radius uses the default; a missing type gives the plain bell
  curve; types never imply heat (a `candle` entry with no `[physics.heat]` row is no heat source);
  each rule refused with its text.

### 2.9b Throbbing: by frames, or by a pulse (decisions 41 and 43)

The owner (2026-11-25, 10b question 7): "Let's add both and allow switching between them in the
forest demo." Both are native, and the forest's switch between them stands (a controller task):

- **(A) Throb by the file:** painted grids (each frame its own `light` grid, or `light_from`), or,
  later, light key frames (2.9d). What the file says is the light; gameplay reads it.
- **(B) Throb by the engine's pulse:** one grid, plus the engine's presentation effect
  `light.effect.pulse(...)` (2.9c), not file keys (decision 43 replaced the earlier per-entry pulse
  keys). Its phase is quantized like today's `THROB_LEVELS`, so lit frames are reused; it is
  switchable and never read by gameplay.
- **Tests** (with the grid's task): (A) a two-frame grid animation casts each frame's levels at its
  ticks; (B) `effect.pulse` steps through its quantized levels and reuses lit frames across cycles;
  switching (B) off leaves recordings identical; gameplay light reads the file's levels under both.

### 2.9c Light changes at run time, and the layers (decisions 43 and 45)

The owner (2026-11-25), building on decision 41 ("support both"):

- **The file holds the starting light.** Game code changes it per sprite **instance**, over the
  file's values, never the palette (two lamps loaded from one file stay independent):
  - `light.set_level(glyph=..., level=...)` is **gameplay**: on ticks, in integers, recorded like any
    gameplay change, read by gameplay light;
  - `light.effect.pulse(...)` and other effects are **presentation** only: never read by gameplay,
    switchable.
- QuickLook and Bitmappy preview only the file's state.
- A sprite with instance changes may relight more often (its light key changes with each level
  change); the debug overlay's Lighting panel measures it.
- **The layer order, lowest first:** (1) the file's starting light (the grid, and type and radius
  per entry); (2) the file's key frames (2.9d); (3) game logic, `set_level`, overriding the track;
  (4) visual effects (presentation). **Gameplay sees layers 1-3.**
- **Build order:** layers 1, 3 and 4 first; key frames (layer 2) are designed now and built later
  (the owner: "eventually"), recorded as future work (`plans/future-work.md`).
- **Tests:** the layer precedence (a `set_level` overrides the file and a key frame; an effect
  changes pixels only); instance isolation (breaking one lamp, `set_level(glyph=..., level=0)`,
  never darkens its siblings loaded from the same file); `set_level` is recorded and replays; an
  effect switched off leaves recordings identical.

### 2.9d Light key frames, keyed by animation frame (decision 44; designed now, built later)

The owner (2026-11-25) rejected a millisecond period for the file ("Seems counter to how we've done
other things"), so key frames use the animation's frames, no new time unit:

```toml
[[animation.frame]]
namespace = "flicker"
frame_index = 0
pixels = """..."""
[animation.frame.lighting]
y = "D"

[[animation.frame]]
namespace = "flicker"
frame_index = 2
pixels = """..."""
[animation.frame.lighting]
y = "4"

[lighting]
keyframe_blend = "linear"      # the default; or "hold"
keyframe_rounding = "nearest"  # the default
```

- `[animation.frame.lighting]` holds glyph = level for that frame; frames without one are computed
  between key frames, once at load, to whole glyph levels, so it stays deterministic and
  cache-friendly.
- `keyframe_blend`: `linear` (the default) or `hold` (the earlier key frame's level until the next).
- `keyframe_rounding`: `up` (toward brighter), `down` (toward dimmer), `nearest` (the default; an
  exact tie goes toward the earlier key frame), `earlier` or `later` (toward that key frame's level).
- The owner's example: frame 0 `D` (13), frame 2 `4`, so frame 1 is 8.5:

  | Rounding | Frame 1 |
  |---|---|
  | `nearest` (tie toward the earlier key, 13) | 9 |
  | `up` | 9 |
  | `earlier` (toward 13) | 9 |
  | `down` | 8 |
  | `later` (toward 4) | 8 |

- **Tests** (with the build): the rounding table above; `hold` keeps the earlier level; a frame
  between key frames computes once at load; key frames below `set_level` in the layer order.

Everything else about cast light is open (section 10b): it is not designed in this plan until the
owner decides it.

### 2.10 Companion files, paired by name (decision 46)

The owner (2026-11-25): "No need for the companions section. The engine should be able to figure it
all out. gg.lighting.toml and gg.physics.toml etc... so like ember.gg.physics.toml." It replaces the
controller's earlier proposals (a `[companions]` table, a `lighting_file` reference).

- **The rule:** a companion file pairs with its sprite **by name**, `<stem>.gg.<kind>.toml` beside
  the sprite file (`ember.gg.lighting.toml`, `ember.gg.physics.toml` beside `ember.toml`). The
  engine discovers them when it loads the sprite; no table lists them.
- **Two modes, one document (owner, 2026-11-25):** "checker.gg.toml can contain *ALL* of the data,
  or you can have sub-files too - we need to support both modes, and the step that brings those
  other sections in needs to reconstitute the full block internally, so we're not dealing with
  different sections."
  - **Single file:** everything in `<stem>.gg.toml`.
  - **Split:** `<stem>.gg.toml` plus its `<stem>.gg.<kind>.toml` companions.
  - The loader's first step merges the companions into one full document, each section placed
    where a single file holds it (per-frame tables joined to their frames by `namespace` +
    `frame_index`), before the upgrade and validation. Every later step (the schema, the palette
    rules of 2.7, lighting, physics, the writers' input) sees exactly the document a single-file
    sprite gives: one code path, never per-file sections.
  - A section still lives in exactly one place; both is an error (below).
  - **(owner, 2026-11-25: "Agreed")** A save writes each section back where it was loaded from: split stays split,
    single stays single. A new sprite is single-file.
- **The kinds**, one per breakout:

  | Kind | Holds |
  |---|---|
  | `lighting` | per-frame `light` grids and `light_from`, `[lighting.light_type]`, `[lighting.light_radius]`, glow, shininess, `mode`, `depth_scale`, key frames (2.9d); and **depth** (**proposal**: per-frame `depth` grids and `depth_from` live in the lighting companion rather than a `depth` kind of their own, because depth only serves lighting and is presentation, so one presentation file holds everything the lighting reads) |
  | `physics` | `[physics.*]` (heat, later charge, magnetism, radiation): gameplay data |
  | `hitbox` | `[sprite.hitbox]` and the per-frame `[animation.frame.hitbox]` tables |
  | `states` | `[[transition]]`, the animation state machine |
  | `swatches` | a game's `[swatches]` sets (Drawing Fire) |
  | `palette` | shared palettes, later (Task 10's named palettes, swapped by several sprites) |

- **The layout, in progress** (the owner is shaping it, 2026-11-25; recorded as the current design,
  not final; the owner's rule: "all need a glitchygames section header"):

  ```text
  ember.gg.toml             [glitchygames] kind = "sprite", version = 2: [sprite], [colors."█"], [colors."x"], [[animation]] > [[animation.frame]] (frame_index, pixels)
  ember.gg.lighting.toml    kind = "sprite-lighting", version = 1, sprite = "ember": [lighting] (mode, depth_scale, keyframe_blend, keyframe_rounding), [lighting.glow], [lighting.shininess], [lighting.light_type], [lighting.light_radius], [[animation]] > [[animation.frame]] (frame_index, depth, depth_from, light, light_from) > [animation.frame.lighting]
  ember.gg.physics.toml     kind = "sprite-physics", version = 1, sprite = "ember": [physics.heat] (later charge, magnetism, radiation)
  ember.gg.hitbox.toml      kind = "sprite-hitbox", version = 1, sprite = "ember": [sprite.hitbox], per-frame hitboxes
  ember.gg.states.toml      kind = "sprite-states", version = 1, sprite = "ember": [[transition]]
  ember.gg.swatches.toml    kind = "sprite-swatches", version = 1, sprite = "ember": [swatches.<name>.<part>]
  fire.gg.palette.toml      kind = "palette", version = 1 (shared; later)
  ```

  Its rules, as they stand: every file has a `[glitchygames]` header, and each kind has its own
  version; colors and animation timing stay in the main file, and companions refer to glyphs and
  frames, never define them; companion frames match the main file's by `namespace` +
  `frame_index`, and an unknown frame is an error; a section is in exactly one place; depth in the
  lighting companion is a proposal awaiting the owner.
- **(owner, 2026-11-25) Headers:** "Ok agreed." Every companion's `[glitchygames]` header has its
  own kind (`sprite-lighting`, `sprite-physics`, `sprite-hitbox`, `sprite-states`,
  `sprite-swatches`, later `palette`), its own version starting at 1 (a member of its own string
  enumeration, #321), so a change to one kind never bumps another, and names its sprite
  (`sprite = "ember"`), so a companion beside the wrong sprite, or of another kind, is refused
  clearly (`ember.gg.physics.toml: names sprite 'cinder'; a companion must name the sprite it sits
  beside`):

  ```toml
  [glitchygames]
  kind = "sprite-physics"
  version = 1
  sprite = "ember"
  ```
- **Controller proposals** (each **proposal**, for the owner):
  - **One place per section:** a section lives in exactly one place, the main file or its
    companion; both is an error (`ember.toml and ember.gg.lighting.toml both hold [lighting.glow];
    keep one`).
  - **Per-frame data keyed like the main file's frames:** a companion's per-frame tables are
    `[[animation]]` / `[[animation.frame]]` matched to the sprite's by `namespace` + `frame_index`
    (the layout above; the writer writes `frame_index` as the load-order position, 2.3, so the two
    agree in every file the engine writes), and a companion frame naming a frame the sprite lacks
    is refused.
  - **No orphans:** a repository check fails on a companion with no sprite beside it, or one whose
    `sprite` names another stem.
  - **Bitmappy's save-as and rename** move the companions with the sprite (a save-as copies them
    under the new stem; a rename renames them).
- **The main file is `<stem>.gg.toml`** (the owner, 2026-11-25; decision 47): `ember.gg.toml`, with
  `ember.gg.lighting.toml`, `ember.gg.physics.toml` and so on beside it (2.11, Task 0a).
- **Tests** (with the companion task): the same sprite as one file and split into companions loads
  to equal documents and draws identically; saving each round-trips byte for byte in its own mode;
  a sprite loads with its lighting and physics companions found by name; a companion naming another sprite, or of a wrong kind, is refused; a section in
  both places is refused; a companion frame with no matching sprite frame is refused; the orphan
  check fails on a stray companion and passes after it is removed; Bitmappy's save-as and rename
  carry the companions; every writer round-trips a companion's data (section 9 invariant 1).

### 2.11 Sprite file names: `<stem>.gg.toml` (decision 47)

The owner (2026-11-25): the main sprite file is `<stem>.gg.toml` (`ember.gg.toml`), its companions
`ember.gg.lighting.toml` and so on (2.10). Every sprite file is renamed (Task 0a). What it touches,
counted with greps on 2026-11-25:

- **Files:** 183 tracked sprite files (TOML with `[colors]` and sprite content): Bitmappy's library
  71, demos 43, games 41, QuickLook 17, tests 7, scripts 2, engine assets 2.
- **References:** about 486 references to a sprite file's basename in tracked non-TOML files
  (Python, Markdown, Swift; summed over the sprites), and about 1,320 `.toml` string literals across
  196 Python files (not all sprites: sound files, `pyproject.toml` and others are TOML too, so each
  is checked, not replaced blindly). No golden recording names a `.toml` file (0 of 26), so the
  recordings need no change; they are still measured before and after, as every golden is.
- **What changes, each a proposal for the details:**
  - load paths in games and demos (`SpriteFactory.load_sprite(filename=...)`, the forest's and the
    owls' directories);
  - `ACTUAL_SPRITE_FILES` (`tests/test_workspace_sprite_files.py:53`) and every repository check;
  - tests and their fixtures (the legacy fixtures keep their old names on purpose);
  - the docs and READMEs;
  - Bitmappy's open and save dialogs, file filters and suffix handling (`file_io.py:146`'s
    `.endswith('.toml')`, `:393`'s `with_suffix('.toml')`, which would turn `ember.gg` into
    `ember.toml`), and the AI path's temporary files (`ai_manager.py:117`);
  - **names from paths:** `Path('ember.gg.toml').stem` is `ember.gg`, not `ember`, so every place
    that derives a sprite's name or a companion's stem from its path uses one helper,
    `sprite_stem(path)` (strips `.gg.toml` or, for an old file, `.toml`) (**proposal**);
  - the QuickLook extension: today both extensions declare `public.toml`
    (`App/PreviewExtension/Info.plist:31`, `App/ThumbnailExtension/Info.plist:29`, `project.yml:63`),
    and macOS gives every `.toml` that one type, so `ember.gg.toml` still previews; a dedicated type
    (`com.glitchygames.sprite`, exported for `.gg.toml`) would let it stop guessing at other TOML
    files, but macOS matches types by the last extension only, so it cannot tell `.gg.toml` from
    `.toml` without reading the file: keep `public.toml` and the content check it has today
    (**proposal**), and add companions (`.gg.lighting.toml`) to what it previews.
- **Old names still load:** `ember.toml` loads as before (one listed legacy fixture covers it);
  the loader looks for `<stem>.gg.toml` first when given a stem.
- **The invariant:** a repository check fails on any actual sprite file still named `*.toml` without
  `.gg.` (legacy fixtures exempt).

---

## 3. The types

A new module, `src/glitchygames/sprites/material_data.py`, importing only the standard library, as
`sprite_toml.py` does (its docstring: "imports only the standard library ... so it can be lifted
into a pygame-free package unchanged"). `sprite_toml` and `sprite_file_schema` import it; the
lighting package and the loaders import it.

```python title="src/glitchygames/sprites/material_data.py (interfaces)"
class Glow(enum.StrEnum):
    NONE = 'none'          # .emission 0.0
    FAINT = 'faint'        # .emission 0.2
    DIM = 'dim'            # .emission 0.4
    SOFT = 'soft'          # .emission 0.6
    BRIGHT = 'bright'      # .emission 0.8
    BLAZING = 'blazing'    # .emission 1.0: today's set_emissive (the stored color, whatever the light)

    @property
    def emission(self) -> float: ...                    # the glow fraction g the model blends with, 0-1
    @classmethod
    def from_emission(cls, *, emission: float) -> Glow: ...   # the nearest step; ties to the dimmer


class Shininess(enum.StrEnum):
    MATTE = 'matte'        # (specular_strength 0, exponent 1): no highlight; today's default
    SATIN = 'satin'        # (0.125, 8)
    GLOSSY = 'glossy'      # (0.25, 24): today's default exponent
    POLISHED = 'polished'  # (0.5, 64)
    MIRROR = 'mirror'      # (1.0, 256)

    @property
    def specular_strength(self) -> float: ...           # Blinn-Phong ks, what the model uses
    @property
    def exponent(self) -> float: ...                    # Blinn-Phong exponent, what the model uses
    @classmethod
    def from_exponent(cls, *, exponent: float) -> Shininess: ...  # nearest by log2(exponent)


class DepthLevel(enum.StrEnum):
    LEVEL_0 = '0'
    ...                    # LEVEL_1 '1' ... LEVEL_9 '9', LEVEL_10 'A' ... LEVEL_15 'F'
    LEVEL_15 = 'F'
    NONE = TRANSPARENT_CELL         # '.', the cell of a transparent pixel (never '█', 2.1)

    @property
    def level(self) -> int | None: ...                  # the file's index 0-15; None for NONE
    @classmethod
    def from_level(cls, *, level: float) -> DepthLevel: ...  # rounded half to even, clipped 0-15
    # the working form is normalized_depth(level=..., depth_levels=...), below


class LightingMode(enum.StrEnum):
    LIT = 'lit'            # the default, never written
    UNLIT = 'unlit'


class Heat(enum.StrEnum):
    # The named levels of the 16 (decision 52); unnamed levels are reached by .level
    AMBIENT = 'ambient'              # level 0: not a source, follows the air (default, never written)
    ABSOLUTE_ZERO = 'absolute-zero'  # level 1: .centikelvin 0       (0 K)
    FRIGID = 'frigid'                # level 3: .centikelvin 20_000  (about 200 K)
    COLD = 'cold'                    # level 5: .centikelvin 26_300  (about 263 K)
    COOL = 'cool'                    # level 7: .centikelvin 28_300  (about 283 K)
    ROOM = 'room'                    # level 8: .centikelvin 29_300  (about 293 K), holds room temperature
    WARM = 'warm'                    # level 9: .centikelvin 31_000  (about 310 K)
    HOT = 'hot'                      # level B: .centikelvin 37_300  (about 373 K)
    SCORCHING = 'scorching'          # level D: .centikelvin 60_000  (about 600 K)

    @property
    def level(self) -> int: ...                         # 0-15, the lookup table's index
    @property
    def centikelvin(self) -> int | None: ...            # hundredths of a kelvin; None for AMBIENT
    @property
    def kelvin(self) -> float | None: ...               # centikelvin / 100, for reading
    @classmethod
    def from_centikelvin(cls, *, centikelvin: int) -> Heat: ...   # nearest named level (never AMBIENT)


HEAT_LEVEL_CENTIKELVIN: Final[tuple[int | None, ...]]  # 16 entries, level -> temperature (the table below)


DEFAULT_DEPTH_LEVELS: Final = 16          # the only value version 2 allows (decision 31)
DEPTH_REACH_PIXELS: Final = 15.0          # normalized depth 1.0 at depth_scale 1.0 (section 4.1)


def normalized_depth(*, level: int, depth_levels: int) -> float: ...   # level / (depth_levels - 1)
```

**The heat scale (owner, decision 9 and the owner's follow-up of 2026-11-24).** `Heat.centikelvin` is a
temperature in **hundredths of a kelvin**, the physics grid's own unit (the physics plan stores
every cell's temperature as an integer in hundredths of a kelvin: absolute zero is 0 and nothing is
negative). The owner: "Having a scale to absolute zero, however, allows us to update our physics
models to be more accurate if we ever crack it." **(owner, 2026-11-26)** Heat is the centered map
of decision 52: 16 levels, `8` holding room temperature, `0` not a source. The levels map to
physical values in this one table (`HEAT_LEVEL_CENTIKELVIN`), the only place they are defined;
today's eight names keep their temperatures and land on the levels shown, and `room` is new:

| Level | Name | Temperature | `.centikelvin` | Reads as |
|---|---|---|---|---|
| `0` | `ambient` (the default) | the scene's air temperature, not a fixed number | None | not a source: as warm as the air around it, exchanges no heat, follows the air (stone, wood) |
| `1` | `absolute-zero` | 0 K | 0 | the bottom of the scale, the strongest cold source (nothing physical reaches it; Kelvin's body) |
| `2` | | about 77 K (-196 °C) | 7700 | liquid nitrogen |
| `3` | `frigid` | about 200 K (-73 °C) | 20000 | dry ice, a deep-space hull |
| `4` | | about 233 K (-40 °C) | 23300 | a polar night |
| `5` | `cold` | about 263 K (-10 °C) | 26300 | ice, a winter night |
| `6` | | about 273 K (0 °C) | 27300 | melting snow |
| `7` | `cool` | about 283 K (10 °C) | 28300 | a cellar, cool stone |
| `8` | `room` (new) | about 293 K (20 °C) | 29300 | holds room temperature: a thermostat |
| `9` | `warm` | about 310 K (37 °C) | 31000 | a warm-blooded body, a lamp that runs warm |
| `A` | | about 330 K (57 °C) | 33000 | a hot drink |
| `B` | `hot` | about 373 K (100 °C) | 37300 | boiling water, a stove top |
| `C` | | about 450 K (177 °C) | 45000 | an oven |
| `D` | `scorching` | about 600 K (327 °C) | 60000 | embers, an element glowing dull red, Nixie's eyes |
| `E` | | about 1,000 K (727 °C) | 100000 | a forge, glowing red |
| `F` | | about 1,800 K (1,527 °C) | 180000 | molten iron, lava |

**Two kinds of room temperature.** `ambient` (`0`) follows whatever the air is and exchanges
nothing; `room` (`8`) is a source that pulls its cells toward 20 °C, so a heater at `room` warms a
cold room and cools a hot one.

**A table entry is a name or a level character** (the owner, 2026-11-26: "Accept both", decision
57): `E = "scorching"` or `E = "D"` are the same level, and an unnamed level is written only by
its character (`E = "A"`). Files hold levels (by name or character), never temperatures, so the
physics can grow more accurate later by changing this table, with no file change and no version
bump. `from_centikelvin` returns the nearest
fixed step (by temperature; ties to the colder) and never `ambient`, which is not a temperature but
"whatever the air is". The numbers are **(proposal)** first values for the physics plan's sub-plans
to tune.

**Each enum's number says what it is** (the config-format audit's I3, the controller's ruling;
decision 2's ".level, the number the light model uses" kept in spirit and renamed per enum):
`Glow.emission` (the fraction the model blends), `Shininess.specular_strength` and
`Shininess.exponent` (the two numbers the Blinn-Phong term uses; there is no separate "place on the
scale"), `Heat.centikelvin` (the grid's unit), and `DepthLevel.level` (the file's index 0-15, whose
working form is `normalized_depth`). Each has its `from_...` for the nearest named step.

Conversions, both ways, for each enum: `Glow('bright')` and `str(Glow.BRIGHT) == 'bright'` (a
StrEnum is its value); `Glow.BRIGHT.emission == 0.8`; `Glow.from_emission(emission=0.75) is
Glow.BRIGHT`. A `from_...` refuses a value outside the scale (`ValueError: a glow emission is 0-1,
not 1.5`) rather than clipping, except `DepthLevel.from_level`, whose job is turning a computed
height into a cell (it clips: a generator's geometry may rise past 15).

**The palette** (decisions 12-17). The same module defines the palette as data, pygame-free:

```python title="src/glitchygames/sprites/material_data.py (the palette)"
class PaletteEntry(BaseModel):          # frozen, extra='forbid'
    index: str                          # the glyph
    color: tuple[int, int, int, int]    # RGBA, exactly one
    glow: Glow = Glow.NONE              # properties, each optional (default: unset)
    shininess: Shininess | None = None  # None: the sprite's resolved material (layering, 4.3)
    heat: Heat = Heat.AMBIENT
    # later: charge, magnetism (the physics plan's materials)


class Palette(BaseModel):               # frozen, extra='forbid'
    entries: tuple[PaletteEntry, ...]   # in [colors] order; always holds the key entry

    declared_version: int               # the file's declared version (2.7); 2 for a palette built in code

    # Built once: the validator requires the key entry ('█', exactly (255, 0, 255, 0), no
    # properties: decision 28) and unique colors; magenta is an ordinary color under any other
    # glyph (decision 49). A Palette that exists is valid
    def key_entry(self) -> PaletteEntry: ...
    def entry_for_color(self, *, color: tuple[int, int, int, int]) -> PaletteEntry | None: ...
    #   exact RGBA match only (R4-I4): (255, 0, 255, 0) returns the key entry; opaque magenta
    #   returns its own entry; a non-key alpha-0 entry ('.' = 0, 0, 0, 0) returns itself
    def entry_for_index(self, *, index: str) -> PaletteEntry | None: ...
    def colors(self) -> frozenset[tuple[int, int, int, int]]: ...   # the key included
    def lighting_fingerprint(self) -> str: ...   # colors, glow, shininess (the lit-frame keys)
    #   the sprite's lighting key part adds depth_scale and mode (5c; R3-I3)
    def physics_fingerprint(self) -> str: ...    # colors, heat (the heat caches)
```

Two fingerprints, not one (audit round 2, M2): editing an entry's heat (gameplay) must not re-key
and relight its sprite, and editing glow must not re-key heat; the split also keeps the "lighting
never reads heat" scan honest.

- **Unique colors** (one check per palette): the validator compares normalized RGBA tuples (2.7:
  a color without alpha is alpha 255), the key entry included, so no other entry may be the key's
  color; a legacy file's other magenta glyphs are converted to `█`, a missing key entry added, and
  its duplicates nudged apart (decision 29) before the palette is built (2.7), so a legacy sprite
  still has a valid `Palette`.
- **In sync** (one set comparison per sprite): `sprite colors <= palette.colors()`; the first
  missing color is then found by a scan, only on failure, to name where it first appears.
- **Per-pixel properties** (decision 17): per frame, a color-to-index array (each pixel's entry
  number, from `entry_for_color` over the frame's distinct colors, then `numpy` indexing), cached
  by the frame's content fingerprint and the palette's lighting or physics fingerprint; each
  property is then one array lookup (`glow_levels[entry_numbers]`). The lookup lives in the
  lighting and physics packages (numpy); `material_data` stays standard library.
- **Which colors** (audit round 2, N3; the controller's ruling): the lookup reads the frame's
  **stored pixels** (`SpriteFrame.pixels`), never the drawn surface (which rewrites every
  transparent pixel to the key and is cached). Stored pixels come in two shapes today, RGB 3-tuples
  for an opaque frame and RGBA 4-tuples for a frame with any alpha (`animated.py` around
  2433-2440); the lookup normalizes them one way, to RGBA with alpha 255 for a 3-tuple, and compares
  with entries normalized the same way (2.7). Albedo for lighting is read from the same stored
  pixels' frame (the native frame surface is built from them), so glow and albedo can never come
  from two different images.
- **The content fingerprint** (N3): `SpriteFrame` keeps a digest of its stored pixels, computed
  once per write, never per read. Every pixel-writing path goes through one setter,
  `SpriteFrame.write_pixels(*, changes)` (or `set_pixel_data` for a whole list), which copies a
  compile-shared frame's pixels before its first write (as the frame's copy-on-first-read does
  today), updates them and refreshes the digest; Bitmappy's in-place writers are routed through it
  (5d). The drawn surface is cached on the sprite, in `AnimatedSprite._surface_cache` under
  `'<animation>_<frame>'` (`animated.py:747-752`), not on the frame, so that cache's key gains the
  frame's content fingerprint (audit round 3, R3-m10): an edited frame misses and is drawn again. The digest is a SHA-256 of the pixel bytes; measured cost to state in the
  task (the plan's estimate: one 32x32 frame's 4,096 bytes hash in a few microseconds, and only on a
  write, so a still sprite or a playing one pays nothing per frame).
- **A frame with no stored pixels** (a frame built in code from a surface, `animated.py` around
  1218-1225): no palette lookup; it is lit with the code's glow (`set_emissive`) and the sprite's
  resolved material only, and gives no heat.
- No glyph rows are kept for lighting or physics: a pixel's entry is recovered from its color, so
  edits (paint, fill, paste, `set_pixel_data`, Bitmappy's in-place writes) can never leave a stale
  record behind (audit C1, C2, M5). `SpriteFrame.loaded_pixel_rows` stays what it is today, a
  save's way to keep a file's rows when the pixels did not change.

The pygame-free rules beside it (each a pure function, used by `validate_sprite_file`, the writer's
check, Bitmappy and the shipped-file checks, so there is one code path):

- `palette_problems(*, document: Mapping[str, object], source_name: str, declared_version: int) -> list[str]`:
  every rule of section 2.7 (palette, depth, references, `[lighting]`, `[physics]`), by the
  declared version, with its messages, and the repairs to record; the one entry point (audit I2,
  round 2 N1).
- `transparent_glyphs(*, colors: Mapping[str, Mapping[str, int]]) -> frozenset[str]`: the one rule
  for "transparent" (audit I10, round 2, 2.6b): the glyph `█`, a glyph of any color at alpha 0,
  and, in an old file, a glyph whose color is opaque magenta (the legacy key, converted to `█` by
  the migration), plus the space and the padding glyph. In a version 2 file magenta at any alpha
  above 0 is a color (decision 49). The rule agrees with `entry_for_color` (alpha 0 is transparent;
  every other color draws) and with `is_color_transparent` (alpha 0 only, after clean-up Task 5b).
  It matches the engine's drawn surface, which is what lighting reads; the invariant test compares it with
  `albedo_from_surface(drawn surface).opaque` over every shipped file **and over planted fixtures**
  (translucent magenta, an alpha-0 non-magenta color, opaque magenta), since no shipped file has
  the hard cases.
- `depth_grid_problems(*, depth: str, pixel_rows: Sequence[str], transparent: frozenset[str], path: str) -> list[str]`.
- `parse_depth_reference(*, text: str, path: str) -> DepthReference` and
  `resolve_depth_references(*, animations: ..., path_of: ...) -> list[...]`: positions counted by
  `frame_tables_in_load_order` (2.3).
- `property_table_problems(*, table: Mapping[str, object], kind: type[StrEnum], path: str, colors: ..., transparent: frozenset[str]) -> tuple[list[str], list[str]]`:
  "a table of glyph = named level" for any of the enums; problems and repairs.
- `heat_pixels(*, entry_numbers: ..., heat_by_entry: ...) -> tuple[HeatPixel, ...]` (in the physics
  package, numpy): each pixel whose entry has a heat other than `ambient`, as (column, row,
  `Heat`), in row order, computed lazily from the frame's colors and cached by its fingerprint.
- `adjusted_depth(*, rows: Sequence[str], is_transparent: Sequence[Sequence[bool]]) -> tuple[str, ...]`:
  the one rule for a grid whose pixels changed (5d): a cell whose pixel became transparent gets
  `.`; a cell whose pixel became visible gets the mean of its visible 4-neighbors' levels, rounded
  half to even (as `DepthLevel.from_level`, audit M4), `0` when it has none. It reads only the grid
  and the current transparency, so it is applied **lazily**, when lighting or a save reads a grid
  whose `.` cells no longer match the frame's transparency (one comparison, cached by the pixel
  fingerprint), and therefore holds after any edit, whichever code path made it.
- `depth_references(*, grids_in_load_order: ...) -> list[str | None]`: for the writer, each
  frame's `depth_from` (the first frame in load order with an identical grid) or None.

**`TRANSPARENCY_KEY_GLYPH` moves** from `animated.py:216` (a pygame module) to
`src/glitchygames/sprites/constants.py`, which imports only `typing`, beside `CORE_SPRITE_GLYPHS`
and the new `TRANSPARENT_CELL = '.'` (a depth or light grid's cell on a transparent pixel, 2.1);
`animated.py` imports it from there, so every existing `from glitchygames.sprites.animated import
TRANSPARENCY_KEY_GLYPH` (`owl_sprite.py`, `floor_light.py:92`, the mascot tests,
`tests/sprites/test_sprite_glyphs.py`) keeps working, and `material_data.py` and `sprite_toml.py`
take it without pygame. (Importing any `glitchygames.sprites` module runs the package's
`__init__`, which imports pygame; "pygame-free" means the module itself imports none, so it lifts
unchanged into the planned `glitchygames-sprite-format` package, as `sprite_file_schema`'s
docstring says. So the test that proves it, with pygame blocked, loads the module files directly
by path in a child interpreter, never through the package (audit M15).)

**The schema types the new values as strings** (audit I2). Typed as the enums (with
`Field(strict=False)`, which works under `strict=True`), pydantic would refuse a bad name first, in
its own words ("Input should be 'none' or 'bright'"), and the plan's messages would never show. So
the schema checks shapes (a string, a table of strings) and `palette_problems` checks the names.

```python title="src/glitchygames/sprites/sprite_file_schema.py (additions)"
class Lighting(_Section):
    mode: str | None = None                 # names checked by palette_problems
    glow: dict[str, str] | None = None
    shininess: dict[str, str] | None = None
    depth_levels: int | None = None         # only 16; checked by palette_problems
    depth_scale: float | None = None        # above 0; checked by palette_problems

class Physics(_Section):
    heat: dict[str, str] | None = None

class Frame(_Section):          # existing, plus
    depth: str | None = None
    depth_from: str | None = None

class Sprite(_Section):         # existing, plus
    depth: str | None = None

class SpriteFile(BaseModel):    # existing, plus
    lighting: Lighting | None = None
    physics: Physics | None = None
```

At run time the loaded sprite keeps:

- per sprite, its `Palette` (frozen; the entries with every property), carried by the compile
  (`SHARED_SPRITE_FIELDS`), and its `LightingMode`. Lighting reads only the entries' glow and
  shininess, the physics only their heat (two read paths over one palette: presentation and
  gameplay share data, never a model of derived state, master plan 5.8b);
- per frame, its `depth: tuple[str, ...] | None` (the resolved grid, one object shared by every
  frame that had `depth_from` to it, copy on write), reconciled lazily with the frame's
  transparency by `adjusted_depth`;
- derived, never stored in a file: each frame's entry-number array and heat pixels, cached by the
  frame's content fingerprint and the palette's lighting or physics fingerprint.

---

## 4. The physics

For a reader who knows sprites but not lighting. Sections 4.1-4.6 are light (presentation and
art); 4.7 is heat (gameplay). Every lighting formula here is the code's, cited by file and line; the worked numbers in 4.6 come from running the script printed there against the real
engine, and the engine's own `light_contributions` gives the same pixel.

### 4.1 From a depth grid to surface normals

A sprite is flat, but the light model pretends each pixel is a tiny tilted mirror-less tile. Which
way a tile faces is its **normal**: a unit-length arrow sticking out of the surface. A pixel facing
the light is bright, one facing away is dark. The depth grid (a depth map) is how the file says
which way each pixel faces, without storing arrows: it stores how far each pixel stands out toward
the viewer, and the engine works out the tilt from how the depth changes between neighbors.

1. **Levels to depth.** Each cell is read as normalized depth, `level / (depth_levels - 1)`: `0` is
   0.0, the sprite's back plane, and `F` is 1.0, the part nearest the viewer (decision 31); `█` is
   0, outside the sprite. The full 1.0 stands `DEPTH_REACH_PIXELS` (15) pixels out toward the viewer,
   so at the default one level is one pixel; the file's level count never reaches the pipeline.
   The file's depth feeds the shape stage's map, `DepthMap`, the same one the guessed shapes
   produce, in pixel units and zero outside the sprite (`src/glitchygames/lighting/shape.py:3-5`,
   the class at `shape.py:50`). **Naming** (the owner, 2026-11-24): the engine's `HeightField` is
   renamed `DepthMap`, matching `AlbedoMap`, `RegionMap` and `NormalMap`; the code rename is a
   separate commit by the controller, not a task of this plan, so today's code still says
   `HeightField` (and its docstring "heights ... above the sprite's plane", the same number as
   depth toward the viewer).
2. **The slope (the derivative across neighbors).** For each pixel, the slope left to right is half
   the difference between its right and left neighbors, and the same top to bottom:
   `dh/dx = (h[x+1] - h[x-1]) / 2`, `dh/dy = (h[y+1] - h[y-1]) / 2`
   (`central-differences`, `src/glitchygames/lighting/normals.py:150-152`; neighbors past the
   frame's border are copies of the border pixel, `normals.py:13`). It is the "central difference",
   the slope of the line through the two neighbors. (`sobel`, `normals.py:158-178`, averages three
   rows of it for smoother normals.)
3. **The normal.** `n = normalize(-strength * dh/dx, -strength * dh/dy, 1)`
   (`normals.py:127-139`), with x to the right, y down the image and z toward the viewer: a surface
   rising toward the viewer on the right leans the normal left, toward the low side; a flat surface
   faces the viewer, (0, 0, 1). `strength` (`NormalParameters`, default 1.0, `normals.py:103-108`)
   is the one knob for how steep the slopes read, and the file's `depth_scale` sets it for its
   sprite (decision 31; the layering table, 4.3): `depth_scale` is a multiplier, 1.0 today's look,
   0.5 half as pronounced, 2.0 twice; `depth_scale` 0.5 is `strength` 0.5.
4. **The rim.** Depth outside the sprite is zero, so a pixel at the silhouette's edge leans
   outward: "that is what makes the rim catch light" (`normals.py:201-203`). Pixels outside the
   sprite face the viewer whatever their neighbors (`normals.py:226`).

**Why 1.0 reads as 15 pixels (proposal).** At 16 levels that makes one level one pixel, the unit
the guessed shapes already use, so a grid written from a guessed shape (Bitmappy's "freeze",
section 5d; the owls' fallback) lights the same as the guess, only rounded, and `depth_scale` (the
file's `strength`) stays the single steepness knob for both. Only
slopes matter: a pixel's depth never moves it toward or away from a light (pixel centers sit in
the play plane, z = 0, `src/glitchygames/lighting/model.py:28-29`), so the scale is a statement
about tilt, not position. What it allows:

| Neighbors' difference (h[x+1] - h[x-1]) | Slope | Tilt from facing the viewer |
|---|---|---|
| 0 | 0 | 0° |
| 1 (one level over two pixels) | 0.5 | 26.6° |
| 2 | 1.0 | 45° |
| 4 | 2.0 | 63.4° |
| 15 (`F` beside `0`) | 7.5 | 82.4° |

A surface rising one level every two pixels has a smooth slope of 0.5; anything gentler comes out
in bands (a rise of one level every four pixels alternates 0.5 and 0, a staircase). That is the
price of 16 levels, and the pixel-art look accepts it; `depth_scale = 0.5` halves every tilt for
flatter objects. Byte's belly, `2 4 6 8 A` across five pixels, has a slope of 2.0 at its middle
pixel (63.4°) at the default, 1.0 (45°) at `depth_scale` 0.5, 0.5 (26.6°) at 0.25 (2.2a).

**Precision, not performance.** More levels would make gentler slopes possible without bands, and
would cost nothing per frame: depth becomes normals once per art frame and is cached
(`SHAPE_CACHE`, 5c). What costs per frame in lighting is set elsewhere: the light quantization
(`LightSteps`) and the pixel count (the physics cell size is the physics' cost, not lighting's).
So a later 256-level format is a precision choice only.

Sixteen levels hold a dome over a sprite up to about 31 pixels across exactly (the dome's
peak is its smaller half-extent, `shape.py:342`); larger figures (the owls reach 50x48) are written
scaled to fit by their generators. Question 1 in section 10.

### 4.2 Lights

Lights are frozen models in world coordinates (`src/glitchygames/lighting/lights.py:82-160`),
expressed relative to each sprite in its native pixels by `lights_for_sprite` (`lights.py:458`:
every length divided by the sprite's scale, so a sprite drawn at 6x is lit as its native frame).

- **Point light** (`PointLight`, `lights.py:82-92`): a position, a `height` above the play plane
  (default 48), an sRGB `color`, an `intensity` and a `minimum_distance` (default 4). A firefly, a
  torch.
- **Directional light** (`DirectionalLight`, `lights.py:95-132`): a sun, the same direction at
  every pixel; the default `(1, 1, -1)` comes from the upper left. The vector toward it is the
  direction negated (`model.py:381`).
- **Ambient light** (`AmbientLight`, `lights.py:135`): light from everywhere, "a floor so nothing is
  pure black" (`lights.py:13`). A sprite may declare its own ambient in place of the scene's
  (`src/glitchygames/lighting/ambient.py`; presentation only).

### 4.3 The light model, term by term

Everything is computed in **linear light** and summed in a fixed order: ambient, the directionals,
then the points, each as declared, float64 throughout (`model.py:17-21`):

```text
total = albedo * (ambient + sum over lights of color * intensity * diffuse(n . l) * falloff)
      + highlights
```

1. **sRGB to linear.** Colors in files are sRGB, a curve made for screens: 128 is not half as
   bright as 255 (it is about 22%). Adding light only makes physical sense on linear values, so
   every albedo and light color is decoded first with the standard sRGB curve
   (`src/glitchygames/lighting/color.py:15-30`: `c / 12.92` up to 0.04045, else
   `((c + 0.055) / 1.055) ** 2.4`), and the light's color is multiplied by its intensity
   (`model.py:293-300`).
2. **Ambient.** `albedo * ambient_color * ambient_intensity` (`model.py:487`): the same everywhere,
   no direction. White at 1.0 gives the albedo back exactly (`ambient.py:13-14`).
3. **Direction to a point light.** From each pixel's center `(column + 0.5, row + 0.5, 0)` to the
   light at `(x, y, height)`: the offset, its length (the distance) and the unit vector l toward the
   light (`model.py:401-418`).
4. **Falloff (inverse square, with `minimum_distance`; today's).** The lighting master plan's 5.3b
   plans a bell-curve default (`radius`), keeping inverse square as a profile byte-identical to
   today's, which is what the worked numbers of 4.6 use (R4-m4). A point light spreads its light over a
   sphere, whose area grows with the square of the distance, so the light arriving falls with
   `1 / distance²`. The code normalizes it so a light at its own height straight above a flat
   pixel delivers exactly its `intensity`:
   `falloff = max(height, minimum_distance)² / max(distance, minimum_distance)²`
   (`model.py:411-416`). The `max` with `minimum_distance` keeps a light sitting on a pixel from
   dividing by zero (`model.py:24-28`). A directional light's falloff is 1 (`model.py:386`).
5. **Lambert diffuse, n · l.** A surface facing the light square-on catches the most light; tilted
   by an angle θ, the same beam spreads over a larger area, by cos θ, which is the dot product of
   the unit normal and the unit vector to the light. Facing away (negative) catches none:
   `max(0, n · l)` (`lambert`, `model.py:238-246`). The alternatives are `half-lambert`, softer
   into shadow (`model.py:249-257`), and `toon`, banded (`model.py:260-279`).
6. **Blinn-Phong specular, and `Shininess`.** A shiny surface also reflects a highlight toward the
   viewer. The half vector h lies halfway between "toward the light" and "toward the viewer"
   (0, 0, 1) (`model.py:361`); the closer the normal points along h, the brighter the highlight:
   `color * intensity * falloff * specular_strength * max(0, n · h) ** exponent`, only where
   n · l > 0 (`model.py:358-367`). The exponent sets the highlight's size (large: small and sharp)
   and `specular_strength` its brightness. Today one strength (default 0.0: no highlight) and one
   exponent (default 24) apply to a whole sprite (`src/glitchygames/lighting/materials.py:81-82`,
   filled per pixel with `np.full` at `materials.py:193`). With this change each pixel takes its
   palette entry's `Shininess` when the entry has one (the table's numbers a **proposal**):

   | Shininess | (index) | `specular_strength` | `exponent` | Looks like |
   |---|---|---|---|---|
   | `matte` | 0.0 | 0.0 | (unused) | cloth, feathers, stone: today's default |
   | `satin` | 0.25 | 0.125 | 8 | a soft broad sheen: waxed wood, skin |
   | `glossy` | 0.5 | 0.25 | 24 | paint, plastic, a beak (today's default exponent) |
   | `polished` | 0.75 | 0.5 | 64 | lacquer, glass, a lens |
   | `mirror` | 1.0 | 1.0 | 256 | chrome (a highlight a pixel or two wide) |

   **Shininess is data; drawing highlights is presentation** (audit I7; **the owner, 2026-11-24:
   yes**, decision 23). In the file, shininess is a material property of a palette entry, like heat:
   what the surface is. Whether highlights are drawn at all is the switchable presentation setting
   the master plan's 5.8b names ("specular highlights"): `LightingParameters.specular_enabled`
   (`model.py:214`), exposed as its own option (proposal: `--lighting-highlights {on,off}`, default
   on, documented in `docs/architecture/argument_system.md` with the engine's options), with both
   branches tested and a test that recordings are identical with it on and off in state and events
   (section 9 invariant 4; the recording's header holds the option, so headers differ).

   **A viewer's choice in a replay.** A replay applies every recorded option except
   `REPLAY_LOCAL_OPTIONS` (`replay/driver.py:385`), so a recorded `--lighting-highlights off` would
   be forced on the viewer. The engine to-do "Presentation options a replay viewer can choose"
   (`plans/future-work.md`) is the general answer; it is blocked for a game's own options because
   the engine may not name a member's option. This option is the engine's own, so it joins
   `REPLAY_LOCAL_OPTIONS` now (**proposal**): safe because it is presentation, and the identical
   recordings test (invariant 4) is what proves it never changes state; if that test ever failed,
   the option would have to leave the set. So unlike the forest's floor light (a member's option,
   still listed under that to-do), highlights are the viewer's choice in a replay from the start. An entry without a shininess row takes the sprite's
   resolved `MaterialParameters` (engine default `matte`-equivalent strength 0, or whatever the
   game set), so a game's own specular layer is never silently overridden by an unlisted glyph.

   **The layering rule: switches first, then values** (audit M3, round 2 N8; the controller's
   ruling). A single "most specific wins" rule gave wrong answers (an `exclude` losing to a file's
   glow; highlights off losing to an entry's shininess), so it has two tiers:

   1. **Switches, in this order, each able to stop the rest:** is the sprite lit at all (the scene
      has lights; then `exclude`, `include` or `follow_policy`; then the file's `mode`; then the
      scene's policy: 5a); then the presentation switches (highlights on or off).
   2. **Values, for a lit sprite:** *the most specific statement wins; at the same specificity,
      code beats the file.* Per pixel beats per entry beats per sprite.

   The full table (every level the plan has, and what wins):

   | Situation | Answer | Why |
   |---|---|---|
   | The scene has no lights; anything else | unlit | switch 1 stops first |
   | `exclude`, with file glow, shininess or depth | unlit | switch 1 (the sprite switch) |
   | `include`, the file says `unlit` | lit, guessed shape, code glow only (the file carries no light data, 2.7) | switch 1: code beats the file at the sprite level |
   | `follow_policy`, the file says `unlit` | unlit | switch 1 falls to the file |
   | neither, file silent, policy `all-animated` / `opt-in` | lit / unlit | switch 1 falls to the policy |
   | Highlights off, an entry says `mirror` | no highlight drawn | switch 2 stops before values |
   | Highlights on, an entry says `glossy`, the game's sprite-wide specular says strength 0.4 | the entry's `glossy` | per entry beats per sprite |
   | Highlights on, an entry without shininess, the game's specular 0.4 | 0.4 | the only statement |
   | `set_emissive` names an RGB, the file's glow for that entry is `faint` | `blazing` for that entry | equal specificity (per entry); code beats the file |
   | `set_emissive` names an RGB that two entries share with different alpha | both entries `blazing` | `set_emissive` speaks in RGB (`materials.py:76-83`); it matches every entry with that RGB |
   | The file's depth grid, the game's shape strategy | the grid (where the frame has one) | per pixel beats per sprite; a game wanting the guess clears the grid in the file (intended: code has no per-pixel statement) |
   | The file's `depth_scale`, the scene's `NormalParameters.strength` | the file's `depth_scale` for that sprite | per sprite beats per scene (no golden changes: both default to 1.0) |
   | The file's `depth_scale`, no scene strength set | the file's `depth_scale` | the only non-default statement |
   | A guessed shape (no grid) with a file `depth_scale` | the guess's normals scaled by `depth_scale` | the scale is per sprite, whatever made the depth |
   | `set_ambient` for the sprite | the sprite's ambient | the only statement (no file twin) |
   | `[physics.heat]` with any lighting switch | unchanged | heat is gameplay and reads no lighting switch (4.7) |
   | Two entries in one lit patch with different `light_type` or `light_radius` (decision 39) | two lights | patches split by type and radius (**proposal**, 2.9a) |
   | A lit entry with no `light_type` / no `light_radius` | a plain bell curve / radius 48 native pixels | the defaults (**proposal**, 2.9a); no sprite-wide key |
   | An entry with `light_type = "candle"` and no `[physics.heat]` row | casts candle light, no heat | types carry no heat (decision 10) |
   | A light with `effect.pulse`, gameplay light reading it | the file's (or `set_level`'s) level, never the pulse | effects are presentation (master plan 5.8b; decisions 43, 45) |
   | A light with its effect switched off | the level without the effect, steady | switches first (4.3's rule) |
   | A file level, a key frame and a `set_level` on one glyph | the `set_level` | layer order: file, key frames, game logic, effects (decision 45) |
   | Two instances of one lamp file, `set_level` on one | only that instance changes | per instance, never the palette (decision 43) |
   | A sprite with `[physics.heat]` and a `light` grid (decision 32) | the file's heat, unchanged | cast light carries no heat (light types carry none either, the lighting plan); decision 10's declarations stay independent; the grid's other combination rows wait for 10b's answers (questions 1, 4, 5 and 11) |

   A test walks the table row by row (`test_the_layering_table`), one stand-in sprite per row.

7. **Emissive `Glow`.** A glowing pixel gives off light of its own, whatever lights the scene has.
   Today glow is all or nothing: a color declared emissive takes "its albedo unchanged: every
   light's contribution there is zero" (`model.py:38-39`, `model.py:358-370` and `:505`). The named
   levels make it a fraction g of the pixel's own color **(proposal)**:
   `total = g * albedo + (1 - g) * reflected`, where `reflected` is everything above. At `none`
   (g = 0) the pixel is lit as any other; at `blazing` (g = 1) it is exactly today's emissive pixel,
   its stored color under any light; between, it never falls below `g * albedo` in the dark, and a
   bright light still brightens it. This is a blend, not a physical sum (a real glowing surface also
   reflects, `emission + reflected`); it is chosen so `blazing` reproduces today's `set_emissive`
   byte for byte (g = 1 gives emission = albedo and zero shares, today's `np.where(glowing, ...)`)
   and so glow never adds light on top of a full reflection. Below `blazing` a glowing pixel *can*
   be lit past its own color: the blend is `albedo * (g + (1 - g) * k)` for a reflected factor k,
   above the albedo whenever k > 1, as under the firefly at 1.6875 (audit M2); only `blazing`
   guarantees the stored color. Question 2 in section 10. Glow does not light neighbors: a sprite's
   cast light comes from its per-frame `light` grid (decision 32, 2.9; the rest open, 10b); a file's glow is how the pixel
   looks, not a light source.
8. **Back to sRGB, and clipping.** The total is clipped to 0-1 (a pixel cannot be brighter than
   white; a channel past 1 is cut, which can shift a hue toward yellow or white under a strong
   colored light), encoded with the inverse curve (`color.py:33-49`), scaled to 0-255 and rounded
   once, half to even (`src/glitchygames/lighting/pipeline.py:444-445`). Alpha is never touched
   (`pipeline.py:30-36`).

### 4.4 Quantization, and why it keeps the cache exact

Three things are rounded on purpose, each so the cache can never return a frame that differs from
a fresh computation:

- **Lights** (`lights.py:22-58`). Before lighting, each light is snapped to its band's
  representative: direction from the sprite's center in 64 angle steps, distance and height in 4
  bands per doubling (`2 ** (n / 4)`), color channels in steps of 8, intensity in steps of 1/32
  (today's; replaced by the brightness glyph `0`-`F`, the lighting master plan's 6b item 4, which
  retires `intensity_steps_per_unit` and moves the 0.15 ambient default to the nearest glyph; this
  plan's worked numbers use today's explicit values, R5-m2).
  The cache key is the band numbers (`SpriteSpaceLights.key()`, `lights.py:438`), and the model
  always lights from the representatives (`quantized()`, `lights.py:447`; `model.py:31-33`), so
  every light set with one key lights byte for byte alike. A cache hit is then exactly what a
  fresh computation would return, whatever happened before: determinism for replays. A light moving
  within its bands changes nothing; crossing a band edge steps the lighting.
- **Depth.** A grid holds integers, so the `DepthMap` built from it is exact (no float noise
  between machines or loads), its fingerprint is a hash of the grid's text, and two frames with
  identical grids share one shape-cache entry. The guessed shapes are float computations from the
  pixels; a written grid is data.
- **Glow and shininess.** Five or six named steps, each a fixed table value, so a frame's material
  maps take a handful of exact floats; the palette's lighting fingerprint, with the frame's content
  fingerprint, is the material part of the lit-frame key (section 5c).

**(owner, 2026-11-25: "Yes, I want this") Tables instead of per-pixel math, measured first.**
Because depth is a whole number 0-15, a central difference (right neighbor minus left, 4.1) is a
whole number from -15 to 15: 31 values per axis. So:

- **The normal table:** every normal a frame can have, computed once per `depth_scale`, in a
  32 x 32 table indexed by the two differences (32, a power of two, so the index is
  `difference & 31` and one row and column go unused). A pixel's normal is one lookup, never a
  square root and a division. (`sobel`, 4.1, weights three rows, so its differences run -60 to 60:
  a 128 x 128 table, built only if `sobel` is used.)
- **(owner, 2026-11-25: "Yes") The spare slot marks transparent pixels.** No real difference is
  -16, so index 16 (`-16 & 31`) never names a normal. At load, every transparent pixel (a `.` in
  the grid, where `pixels` has `█`) takes index 16 on both axes, and the table's spare row and
  column hold "unlit": lighting a frame is one indexing step over every pixel, with no
  transparency mask applied afterwards. Visible pixels beside a transparent one still read its
  depth as 0 (the rim, 4.1), so the silhouette never needs the spare slot. Of the 1,024 entries,
  961 are normals and 63 mean "transparent". A test: a frame's transparent pixels come out of the
  table unlit, and every visible pixel's normal equals the direct computation.
- **The shading table:** lights are already snapped to their bands (above) and shininess to its
  named steps, so the diffuse and specular terms for one light band are a table indexed by normal;
  a frame is lit by numpy indexing over the whole frame.
- **Loading:** each grid character maps to a byte through one 256-entry table (one vectorized
  step); grids are `uint8` arrays.
- **Sparse lights:** a light grid keeps only its non-zero cells, as a list of emitters with a
  16-entry brightness table.
- **Measured first (decision 54):** a benchmark for each table, run both ways on the same input,
  and one for a whole lit-frame cache miss (Byte under the firefly), on the Mac and the Pis; the
  report gives time both ways, the saving and each table's memory. A table is kept only if it
  wins, and every lit frame stays byte for byte equal to the direct computation (a test over every
  shipped sprite).

### 4.5 What lighting never does

It never writes `rect` or `visible`, never changes alpha, and never feeds a value the game reads
(the lighting scene's docstring, `src/glitchygames/lighting/scene.py:52-58`; the master plan's 5.8b).
Depth, glow and shininess are **presentation**: they change pixels only. The gameplay light level
(the physics plan's step 7) is computed from light sources declared in code and never reads them
**(owner, decision 6)**.

Heat (`[physics.heat]`, 4.7) is the one exception, by design: it is gameplay data, read from the
file's glyphs, never from rendered pixels.

Of the master plan's kinds (5.8b), light data is **art**: "a feature painted into a sprite file
that costs no lighting work ... is part of the sprite's art. It needs no option, since switching it
off would save nothing" (the owner, 2026-11-24, "Let's make it art"). That holds exactly for
`blazing` glow (it skips the light math) and for depth (a grid replaces the guess); partial glow
(`faint` to `bright`) and shininess run the light math, so their cost is the lighting's own, and
the highlights' share of it is switchable (`specular_enabled`, above; audit I7). So no graphics
option switches the file's data off as such; the presentation knobs stay the code's (a sprite's
ambient, the floor light, highlights on or off). Section 9's invariant
4 still proves it never reaches state.

### 4.6 Worked numbers: one Byte pixel on the dome, under the firefly at its brightest

The scene as the demo sets it up at the start: Byte's 32x32 frame centered on its starting place
(160, 86) in the 320x180 forest, so its top-left is (144, 70); the firefly at its home (136, 78)
(`src/demos/mascot-demo/src/mascot_demo/firefly.py:65`); the light at its brightest, the forest
design's section 6a values: height 48, intensity 1.6875 (band 54 of 32), sRGB (200, 255, 120),
ambient white at 0.0625, minimum distance 4 (`firefly.py:81-95`). Everything is in native pixels
(the 6x scale divides out, 4.2). The pixel: row 12, column 11, glyph `3`, the top of Byte's head,
sRGB (196, 156, 112). The guessed shape is the `dome` (the owner's decision 7).

**Step 1: the dome.** The dome is a hemisphere over the bounding ellipse of the sprite's visible
pixels, peak equal to the smaller half-extent (`shape.py:317-343`). Byte's visible rows are 10-29
(center 19.5, half-extent 10.0) and columns 6-23 (center 14.5, half-extent 9.0), so the peak is
9.0. At (12, 11): `9 * sqrt(1 - ((12 - 19.5) / 10)² - ((11 - 14.5) / 9)²) = 4.8153`. Its neighbors:
left (12, 10) 3.8971, right (12, 12) 5.4025, above (11, 11) 3.1980, below (13, 11) 5.8760.

!!! warning "A finding: the dome counts Byte's shadow as body"

    The shadow (`z`, black at alpha 80, rows 28-29) is visible, so it is inside the bounding
    ellipse: the dome's center is row 19.5, not the figure's 18.5, and the shadow is shaped as a
    rounded rim. Every guessed shape counts partial alpha as sprite (`AlbedoMap.opaque` is
    alpha above 0, `src/glitchygames/lighting/maps.py:196`). A depth grid fixes it per file (the
    shadow written `0`); the guess is unchanged by this plan.

**Step 2: the normal.** `dh/dx = (5.4025 - 3.8971) / 2 = 0.7527`, `dh/dy = (5.8760 - 3.1980) / 2 =
1.3390`; `n = normalize(-0.7527, -1.3390, 1) = (-0.4107, -0.7305, 0.5456)`: the top of the head
faces up and to the left, as it should.

**Step 3: the light, relative to the frame, quantized.** As given, the firefly is at (-8, 8) from
the frame's top-left, 25.30 pixels from the frame's center (16, 16) at -161.57°. Its representative
(64 angle steps, 4 distance bands per doubling) is at (-9.7500, 8.1888); its height 48 falls in
band 22, representative `2 ** (22 / 4) = 45.2548`; the color and intensity are already on their
bands. The light is drawn 1.75 pixels left of where it is: the price of the cache's exactness.

**Step 4: toward the light.** From the pixel's center (11.5, 12.5): offset (-21.2500, -4.3112,
45.2548), distance 50.1812, `l = (-0.4235, -0.0859, 0.9018)`. Falloff
`45.2548² / 50.1812² = 0.8133`.

**Step 5: Lambert.** `n · l = 0.7287`.

**Step 6: linear light.** Albedo (196, 156, 112) decodes to (0.5520, 0.3325, 0.1620). The light
(200, 255, 120) at 1.6875 is (0.9747, 1.6875, 0.3169); the ambient (0.0625, 0.0625, 0.0625).
Ambient share `albedo * ambient = (0.0345, 0.0208, 0.0101)`. Diffuse share
`albedo * light * 0.7287 * 0.8133 = (0.3189, 0.3325, 0.0304)`. Total (0.3534, 0.3533, 0.0406).

**Step 7: back to sRGB.** Nothing is past 1, so nothing clips; encoded and rounded:
**(160, 160, 57)**, from the stored (196, 156, 112): the firefly's yellow-green, dimmed by distance
and tilt. The engine's `light_contributions` with default materials gives (160, 160, 57).

**Step 8: shininess (proposed).** `h = normalize(l + (0, 0, 1)) = (-0.2171, -0.0441, 0.9751)`,
`n · h = 0.6534`. `satin`: `0.6534 ** 8 = 0.0332`, highlight (0.0033, 0.0057, 0.0011), pixel
(161, 162, 58). `glossy` (`** 24`) and sharper: 0.0000, no change. A highlight shows only where the
normal nearly points along h: on this frame that is row 18, column 12 (glyph `4`, the chest), where
`n · h = 0.9976` and `0.9976 ** 24 = 0.9449`.

**Step 9: glow (proposed),** `g * albedo + (1 - g) * reflected` on this pixel: `none` (160, 160,
57); `faint` (168, 159, 72); `dim` (176, 159, 84); `soft` (183, 158, 95); `bright` (190, 157, 104);
`blazing` (196, 156, 112), the stored color.

**Step 10: from a written grid.** The dome rounded to whole levels gives the neighbors left `4`,
right `5`, above `3`, below `6`: `dh/dx = 0.5`, `dh/dy = 1.5`, `n = (-0.2673, -0.8018, 0.5345)`,
`n · l = 0.6641`, pixel **(154, 154, 55)** instead of (160, 160, 57). Rounding to 16 levels moves
this pixel by 6 steps of 255: the banding section 4.1 describes. The rounded grid's first rows, as
written in section 2.1:

```text
████0012332100████     row 10, columns 6-23
████1344554431████     row 11
██02455666655420██     row 12
██24566777766542██     row 13
```

??? example "The script that prints these numbers (run 2026-11-24 against this branch)"

    Run from the repository root:
    `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python byte_pixel_worked_example.py`.
    Worth staging as `.ledger/triage-tools/sprite-light-data/byte_pixel_worked_example.py` when
    the plan is approved (this plan's author was limited to the plan and docs files).

    ```python title="byte_pixel_worked_example.py"
    """Byte's forehead pixel on the dome, lit by the firefly at its brightest, step by step.

    Prints each step by hand and checks the result against the engine's own light model.
    """

    import math
    import tomllib
    from pathlib import Path

    import numpy as np
    import pygame

    from glitchygames.lighting.color import linear_to_srgb, srgb_to_linear
    from glitchygames.lighting.lights import AmbientLight, LightSet, PointLight, lights_for_sprite
    from glitchygames.lighting.maps import albedo_from_surface
    from glitchygames.lighting.materials import MaterialParameters, material_maps
    from glitchygames.lighting.model import LightingInputs, LightingParameters, light_contributions
    from glitchygames.lighting.normals import NormalParameters, compute_normals
    from glitchygames.lighting.regions import label_regions
    from glitchygames.lighting.shape import DomeParameters, compute_shape

    SPRITE = Path('src/demos/mascot-demo/src/mascot_demo/sprites/byte.toml')
    ROW, COLUMN = 12, 11  # a '3' pixel: the top of Byte's head
    # The demo's geometry: Byte's 32x32 frame centered on its starting place (160, 86) in the
    # 320x180 forest, the firefly at its home (136, 78); native pixels, scale 1
    SPRITE_TOP_LEFT = (160 - 16, 86 - 16)
    FIREFLY = (136.0, 78.0)

    document = tomllib.loads(SPRITE.read_text(encoding='utf-8'))
    rows = document['animation'][0]['frame'][0]['pixels'].strip('\n').split('\n')
    colors = document['colors']
    pygame.init()
    surface = pygame.Surface((len(rows[0]), len(rows)), pygame.SRCALPHA, 32)
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            c = colors[glyph]
            rgb = (c['red'], c['green'], c['blue'])
            alpha = 0 if rgb == (255, 0, 255) else c.get('alpha', 255)
            surface.set_at((x, y), (*rgb, alpha))

    albedo = albedo_from_surface(surface=surface)
    regions = label_regions(albedo=albedo)
    height = compute_shape(name='dome', albedo=albedo, regions=regions, parameters=DomeParameters())
    normals = compute_normals(
        name='central-differences', height=height, parameters=NormalParameters(),
        opaque=albedo.opaque,
    )

    # 1. The dome, by hand
    opaque_rows = np.nonzero(albedo.opaque.any(axis=1))[0]
    opaque_columns = np.nonzero(albedo.opaque.any(axis=0))[0]
    row_center = (opaque_rows[0] + opaque_rows[-1]) / 2
    row_half = (opaque_rows[-1] - opaque_rows[0] + 1) / 2
    column_center = (opaque_columns[0] + opaque_columns[-1]) / 2
    column_half = (opaque_columns[-1] - opaque_columns[0] + 1) / 2
    peak = min(row_half, column_half)

    def dome_height(r, c):
        s = ((r - row_center) / row_half) ** 2 + ((c - column_center) / column_half) ** 2
        return peak * math.sqrt(max(0.0, 1 - s)) if albedo.opaque[r, c] else 0.0

    for r, c in ((ROW, COLUMN - 1), (ROW, COLUMN), (ROW, COLUMN + 1), (ROW - 1, COLUMN),
                 (ROW + 1, COLUMN)):
        print(f'h({r}, {c}) = {dome_height(r, c):.4f}   engine {height.height[r, c]:.4f}')

    # 2. The normal
    gx = (dome_height(ROW, COLUMN + 1) - dome_height(ROW, COLUMN - 1)) / 2
    gy = (dome_height(ROW + 1, COLUMN) - dome_height(ROW - 1, COLUMN)) / 2
    n = np.array([-gx, -gy, 1.0])
    n = n / np.linalg.norm(n)
    print(f'n = {np.round(n, 4)}   engine {np.round(normals.normals[ROW, COLUMN], 4)}')

    # 3. The light relative to the frame, then its representative
    light_set = LightSet(
        points=(PointLight(world_x=FIREFLY[0], world_y=FIREFLY[1], height=48,
                           color=(200, 255, 120), intensity=1.6875, minimum_distance=4),),
        ambient=AmbientLight(intensity=2 / 32),
    )
    lights = lights_for_sprite(light_set=light_set, sprite_world_x=SPRITE_TOP_LEFT[0],
                               sprite_world_y=SPRITE_TOP_LEFT[1], scale=1, sprite_size=(32, 32))
    quantized = lights.quantized()
    q = quantized.points[0]
    print(f'representative light: x {q.x:.4f}, y {q.y:.4f}, height {q.height:.4f}')

    # 4-5. Toward the light, falloff, Lambert
    offset = np.array([q.x - (COLUMN + 0.5), q.y - (ROW + 0.5), q.height])
    distance = float(np.linalg.norm(offset))
    toward = offset / distance
    falloff = max(q.height, q.minimum_distance) ** 2 / max(distance, q.minimum_distance) ** 2
    cosine = max(0.0, float(n @ toward))
    print(f'l = {np.round(toward, 4)}, falloff {falloff:.4f}, n . l {cosine:.4f}')

    # 6-7. Linear light, the total, back to sRGB
    albedo_linear = albedo.color[ROW, COLUMN]
    light_linear = srgb_to_linear(values=np.array(q.color) / 255) * q.intensity
    ambient_linear = (srgb_to_linear(values=np.array(quantized.ambient.color) / 255)
                      * quantized.ambient.intensity)
    total = albedo_linear * ambient_linear + albedo_linear * light_linear * cosine * falloff
    srgb = np.rint(linear_to_srgb(values=np.clip(total, 0, 1)) * 255).astype(int)
    engine = light_contributions(
        inputs=LightingInputs(
            albedo=albedo, normals=normals,
            materials=material_maps(regions=regions, parameters=MaterialParameters()),
            lights=lights),
        model='lambert', parameters=LightingParameters(),
    )
    engine_srgb = np.rint(
        linear_to_srgb(values=np.clip(engine.total[ROW, COLUMN], 0, 1)) * 255).astype(int)
    print(f'lit {tuple(srgb)}   engine {tuple(engine_srgb)}')

    # 8. Proposed shininess
    half = toward + np.array([0.0, 0.0, 1.0])
    half = half / np.linalg.norm(half)
    facing = max(0.0, float(n @ half))
    for name, strength, exponent in (('satin', 0.125, 8), ('glossy', 0.25, 24)):
        highlight = light_linear * strength * facing ** exponent * falloff
        shiny = np.rint(linear_to_srgb(values=np.clip(total + highlight, 0, 1)) * 255)
        print(f'{name}: n . h {facing:.4f}, pixel {tuple(shiny.astype(int))}')

    # 9. Proposed glow: g * albedo + (1 - g) * reflected
    for name, level in (('none', 0.0), ('faint', 0.2), ('dim', 0.4), ('soft', 0.6),
                        ('bright', 0.8), ('blazing', 1.0)):
        glowing = level * albedo_linear + (1 - level) * total
        print(name, tuple(np.rint(linear_to_srgb(values=np.clip(glowing, 0, 1)) * 255)
                          .astype(int)))

    # 10. From a written grid: the dome rounded to whole levels
    grid = np.where(albedo.opaque, np.clip(np.rint(height.height), 0, 15), 0)
    gx = (grid[ROW, COLUMN + 1] - grid[ROW, COLUMN - 1]) / 2
    gy = (grid[ROW + 1, COLUMN] - grid[ROW - 1, COLUMN]) / 2
    n_grid = np.array([-gx, -gy, 1.0])
    n_grid = n_grid / np.linalg.norm(n_grid)
    total_grid = (albedo_linear * ambient_linear
                  + albedo_linear * light_linear * max(0.0, float(n_grid @ toward)) * falloff)
    print('from the grid',
          tuple(np.rint(linear_to_srgb(values=np.clip(total_grid, 0, 1)) * 255).astype(int)))
    ```

### 4.7 Heat on the physics grid (gameplay)

Heat is not built by this plan's lighting tasks: the physics grid it feeds is the physics plan's
(`plans/2026-11-24-physics-particles-and-fields.md`: one integer cell grid whose cell size is
configurable down to sub-pixel, `PHYSICS_CELL_SIZE` per scene in world pixels like the option
(converted once, internally, to 1/256 units; R5-m1), `--physics-cell-size`, an engine default of 4 world pixels, recorded with the run, platform-tuned
or pinned (its 3.4; the owner's decision 27); temperature an integer per cell in hundredths of a
kelvin, operators in flux form,
"sources and sinks (Kelvin draws heat; a fire gives heat and smoke)"). This plan puts the data in
the file, keeps it through every load and save, and defines how it becomes sources:

The **physics world** is the set of sprites the scene's environment tracks (the physics plan's 3.7:
the sprites registered with `scene.environment`), not every sprite in the scene (audit M11).

1. **Which pixels.** Each tick, for each sprite in the physics world, the pixels of the frame
   recorded for that tick (item 4: the frame showing at the tick's start, recorded by the sprite's
   logic-phase update) whose palette entry has a heat other than `ambient`
   (`heat_pixels`, section 3): derived from the frame's stored colors through the palette, never
   stored (decision 26), identical on every machine and current after any edit (cached by the
   frame's content fingerprint and the palette's physics fingerprint, so the set of sources changes
   only at a scheduled frame change, `frame_showing_at`, at a palette swap, or at an edit). A blink
   that removes the eye color removes its heat that frame; a head turn moves it (owner, decision 8). A mirrored sprite's pixels are mirrored about the current frame's width,
   as its hitbox is.
2. **Where** (audit I8, round 2 N9; the controller's ruling). Positions are the physics plan's
   fixed point, units of 1/256 of a world pixel, converted from the sprite's float world position by
   the physics plan's one shared, tested rounding rule (`lighting/scene.py:309-325`'s
   `sprite_world_top_left` returns unsnapped floats, so the conversion is explicit): the frame's
   top-left is the world sprite's `world_x`/`world_y` plus its `draw_offset` (so a `frame_anchor`
   sprite whose frames differ in size is placed per frame), or a screen-space sprite's
   `rect.topleft` (the screen being its world, as the demo's owl is today), each converted to
   1/256 units. Pixel (column, row) covers the fixed-point square from (left + column * scale * 256,
   top + row * scale * 256), `scale * 256` units on a side. Its overlap with each cell of the scene's
   cell size is an integer area in units squared, and the source writes into each cell by that
   area, as integer weights summing exactly to the pixel's total (the remainder given to cells in a
   fixed order: the physics plan's area-weighted writes), so conservation is exact at any cell size.
   With the default 4-pixel cells a 1x pixel is 1/16 of one cell; a pixel of scale s touches up to
   (ceil(s / 4) + 1)² cells at a non-aligned offset, so a 6x pixel touches up to 9 (a 6-pixel span at
   offset 3 covers 1 + 4 + 1 columns); with sub-pixel cells a 1x pixel spans several cells.
3. **What.** A source pulls its cells toward `Heat.centikelvin` (hundredths of a kelvin): the physics
   plan's source operator moves each covered cell's temperature toward the source's by an integer
   flux proportional to the difference and the covered share, so a `scorching` eye heats its cells
   strongly and a `cool` stone barely, and a `frigid` or `absolute-zero` part draws heat out (a
   sink). The steps are fixed temperatures, so the same glyph is a source in cold air and a sink in
   hotter air: in air above 310 K a `warm` glyph cools its cells (audit M8). Sources and sinks
   exchange heat with the world, so the grid's conservation test counts them as boundary fluxes:
   the grid's total heat changes by exactly the sources' integer fluxes (audit M7). The exchange
   rate per material (the physics plan's heat capacity and conductivity) is the physics plan's; the
   file gives only the temperature. The source operator's independence from the frame rate is the
   physics plan's too, with its friction fix (`(1 - c) ** (dt * 60)`, its 3.x) as the precedent; this
   plan does not absorb it.
4. **Determinism, and the frame rate** (audit C3; the owner agreed decisions 22 and 33-36; refined
   by audit rounds 2-7). Every input but one is integer file or gameplay data (the colors, the
   palette, the world position converted to 1/256 units by the physics plan's rule, the scale),
   untouched by any graphics option. The one that is not: *which frame is showing*. Today
   `AnimatedSprite.update(dt)` adds the given `dt` to `_frame_timer` and resets it to 0.0 on an
   advance, dropping the remainder; it runs in the render phase by default (`Scene.update` animates
   every playing `AnimatedSprite`, `scenes/scene.py:3641-3650`), or in the logic phase when a game
   calls it from `dt_tick` (the pose rule: Zombies' `kid.py:456`, Brave Adventurer's
   `player.py:216`), and Bitmappy drives it with its own `dt`. So a blinking hot sprite's frames
   drift with the frame rate. **The fix (Task 0b, and Task 0d for hitboxes):**
   - **One clock for tick starts: the scene's tick count** (R7-I3, the controller's ruling). The
     physics plan's tick counter (3.7: refreshes at a fixed rate, floor-rounded served time at
     variable refresh, pause-aware, one per scene) is the only clock for tick starts. A sprite's own
     integer-microsecond count (the cumulative `dt`s it is given, read through the one `clock.py`
     rule, floor, never summing rounded `dt`s) **only times its frames**: how far into its
     animation it is. Said once here, used everywhere below.
   - **Durations in integers, once.** Every frame interval is converted once, at load, to integer
     microseconds, the quantity inventory's row 4; the walk compares integers only.
   - **Records at the scene's ticks** (the owner's decision 33). When a sprite's logic-phase update
     runs, the scene tells it which ticks this frame runs (the counter's new ticks, tick 0
     included, R7-m2); for each, the update records the frame showing at that tick's start on its
     animation's timing (`frame_showing_at` at the elapsed microseconds that tick's start
     corresponds to, never past the update's own end). Heat sources, and hitboxes once Task 0d is
     built, for tick n are those of the record for tick n.
     - **No extrapolation; a skipped update changes nothing:** a game that skips a stunned enemy's
       `update` records nothing for those ticks, so its heat (and hitbox) stay with its shown
       frame, and it resumes in place. Today's explicit freeze is `AnimatedSprite.pause()` (sets
       `is_playing` false; `update` returns early) or `stop()`: nothing is recorded.
     - **No record yet:** a sprite never updated in the logic phase (a one-frame sprite, or an
       animated one before its first logic update) gives its current frame (frame 0 for a static
       sprite), so a lava tile is hot from the start (R7-I4).
     - **Frame skipping when behind** (the owner: "it should frame skip if needed, too"): an update
       covering several ticks records each tick's frame (possibly different) and draws only the
       latest; frames in between are never drawn. The multi-frame advance loop does this, and the
       sequence per tick is the same at any frame rate. With the catch-up limit (physics 3.7: up to
       15 ticks owed, at most 4 a frame), the update records for exactly the ticks the frame runs.
   - **Who records: the engine advances gameplay animation in the logic phase** (the owner's
     decision 34; R7-I4). Animation advances in the render phase by default, which records nothing,
     so Nixie's blink would give no heat. So the engine advances, in the logic phase, the animation
     of any sprite whose frames carry gameplay data (a palette entry with `[physics.*]` data, or a
     frame-dependent hitbox: per-frame `[animation.frame.hitbox]` tables or frames of different
     visible bounds); it calls the sprite's logic entry point (proposal:
     `AnimatedSprite.advance_logic(*, dt, ticks)`, which records) before the environment step, and
     `Scene.update` then skips its render-phase advance for those sprites. Plain art animation stays
     in the render phase, as today, and records nothing (presentation only). A game that already
     calls `update` from `dt_tick` keeps working: that call becomes the logic advance.
   - **An origin on a scene tick start** (the owner's decision 35; R6-I3). `play`, `stop`,
     `set_frame` and `set_animation` (`AnimatedSprite.play`, `.stop`, `.set_frame`,
     `.set_animation`) anchor the animation at the start of the scene tick the call falls in, so
     the result depends only on that tick. A call after the update in the same frame (Zombies' kid
     calls `set_frame(0)` after its update while aiming, `kid.py:456-458`) rewrites the record of
     the current tick (Task 0d). Exact for calls in the same tick at different rates; calls made by
     frame-granular logic can fall in different ticks: a condition true from 34,000 µs is first
     seen at 41,667 µs at 120 frames a second (tick 2), 50,000 µs at 60 (tick 3) and 66,667 µs at 30
     (tick 4) (R7-m1, the corrected example), until game logic runs on ticks (physics 3.7's
     game-loop follow-up). An interval edit mid-animation (Bitmappy) re-anchors at the start of the
     current frame. Bitmappy and scene-less sprites have no scene ticks: they keep the private
     clock for drawing and record nothing.
   - **One shared function**, `frame_showing_at(*, animation, anchor, elapsed_microseconds) -> int`:
     it walks from the anchor's frame as far as the elapsed time reaches (a loop, not one advance
     per call), modulo the cycle for a looping animation, clamped at the last frame for a one-shot;
     every frame passed fires its per-frame side effects once.
   - **Measure first.** Before landing, every golden replay and golden trace is run with the fix;
     any divergence goes to the owner before anything is re-recorded.

   The tests: per-frame tick sequences at exact 30, 60, 120 and 144 Hz, and jittered served times at
   variable refresh, give each tick the same recorded frame and `heat_pixels` (R7-C1's replacement
   for "60·N ticks"); a frame running two ticks has two records; a skipped update records nothing
   and resumes in place; a paused sprite records nothing; a render-phase art sprite records nothing;
   a sprite with `[physics.heat]` is advanced in the logic phase without the game asking, and
   Nixie's blink removes the eyes' heat at the right tick; a static hot sprite is hot before any
   update; frame skipping: a 100 ms served `dt` over 25 ms frames records the right frame at each of
   the 6 ticks and draws only the last, identical to the same time in small steps; a mid-tick spawn
   at 60 and 120 frames a second gives the same records; the corrected known-limit example is a test
   marked as the known limit. **What invariant 9 guarantees:** for a sprite advanced in the logic
   phase, each tick's gameplay frame is a function of the scene's tick, the anchor tick and the
   frame intervals, the same at every frame rate whenever the anchors fall in the same tick.
   **"The same on every machine" holds for replays and for games that pin the cell size** (physics
   3.4; R3-m8).
5. **The trade-off (owner, decision 8).** The art drives the physics: redrawing a heat glyph, or
   retiming an animation that holds one, changes the heat and so the game, and golden replays that
   reach that sprite diverge. Such an art change is a gameplay change: it is reviewed as one, and
   its golden difference explained (section 7, risk 11).

### 4.8 Showing quantities: gradient maps at the engine's resolution

The owner (decision 25): quantities are shown through color ramps with legends, "quantized the way
we do in the engine just visualized with colors": never a smooth per-pixel field the engine does
not compute.

- **One ramp table**, data shared by the engine and QuickLook (a committed JSON of ramp stops, read
  by a pygame-free engine module and by the Swift port, with a test that both draw the same color
  for every stop): a diverging ramp for temperature and heat (blue below the air, white at
  `ambient`, red to yellow above, with the named `Heat` steps marked on the legend), a sequential
  ramp for depth (the 16 levels, `0` dark to `F` light), and named ramps reserved for pressure,
  charge and radiation (the physics plan's later quantities). Every map draws its legend: the ramp,
  the unit (kelvin, levels) and the named steps.
- **At the engine's resolution.** Depth is per pixel in 16 levels, which is exactly what the
  normals read, so the depth map is per pixel at 16 levels. Heat is per **cell**: a frame's heat
  pixels are aggregated into the physics grid's cells by the same fixed-point, area-weighted rule
  as 4.7 item 2 (one shared function), at the scene's cell size, or the engine default (4 world
  pixels) where there is no scene (QuickLook), with the frame placed at the origin at scale 1; each
  cell shows the area-weighted source temperature it receives. Temperature fields (the physics
  plan's grid) are per cell by construction.
- **Where they appear:** the debug overlay's panels (the lighting core's Task 10 Lighting panel,
  the physics plan's grid panels) and QuickLook's depth and heat panels (Task 9). They are
  presentation (drawn in the overlay or the preview, never in a recorded frame).

---

## 5. State machines

### 5a. A sprite's lighting state

Whether a sprite is lit is decided at each frame's lighting step (`SceneLighting.light_sprites`,
`scene.py:428`) from, in order: whether it is an `AnimatedSprite`; whether the scene has lights at
all (`lights` is None until a game sets a light set, `scene.py:3-8`); the game's explicit `include`
or `exclude`; the file's `mode` (new); and the scene's policy (`LitPolicy`, `scene.py:123`).

**(proposal)** The file's `mode = "unlit"` is a layer between the engine's policy and the game's
code, as the lighting core resolves every parameter (engine defaults, then the game's code, then
later the AI, each recording its source: master plan 5.9 item 2): the art says what it wants, and a
game that explicitly asks otherwise wins. So `exclude` always unlights; `include` always lights (a
change: today `include` matters only under `opt-in`); with neither, `all-animated` lights the
sprite unless its file says `unlit`, and `opt-in` never lights it. Question 4 in section 10.

Today `include` and `exclude` only move a sprite between two sets, so once either is called nothing
returns it to "neither" and the file's `mode` could never apply again (audit M11). A third call,
`scene.lighting.follow_policy(sprite=...)`, takes it out of both sets.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> IsAnimated
    state IsAnimated <<choice>>
    IsAnimated --> NeverLit: not an AnimatedSprite
    IsAnimated --> HasFrame: AnimatedSprite
    state HasFrame <<choice>>
    HasFrame --> Skipped: get_current_frame() is None
    HasFrame --> SceneLights: has a current frame
    Skipped: left as it is this step (light_sprites skips it)
    state SceneLights <<choice>>
    SceneLights --> Unlit: scene.lighting.lights is None
    SceneLights --> GameSaid: the scene has a light set
    state GameSaid <<choice>>
    GameSaid --> Unlit: exclude(sprite)
    GameSaid --> Lit: include(sprite)
    GameSaid --> FileMode: neither
    state FileMode <<choice>>
    FileMode --> Unlit: file says mode = unlit
    FileMode --> Policy: file lit (the default)
    state Policy <<choice>>
    Policy --> Lit: policy all-animated
    Policy --> Unlit: policy opt-in
    state Lit {
        direction LR
        [*] --> Ambient
        state Ambient <<choice>>
        Ambient --> OwnAmbient: the sprite declared set_ambient
        Ambient --> SceneAmbient: none declared
        OwnAmbient --> Shown
        SceneAmbient --> Shown
        Shown: image = lit_frame_with_look()
    }
    Unlit: image = unlit_frame_with_look()
    NeverLit: drawn exactly as before lighting existed
    Lit --> Unlit: excluded, lights removed, or left the scene
    Unlit --> Lit: included, lights added, or policy changed
    Lit --> GameSaid: follow_policy(sprite) returns it to neither
```

- **Lit**: the step hands the sprite a binding (`SpriteLighting`: the scene's lights, its world
  place and scale, its ambient, its settings with its glow) and shows `lit_frame_with_look()`,
  computed once per change of frame, look or quantized light key.
- **The ambient**: a sprite that declared its own (`set_ambient`) is lit over it in place of the
  scene's (presentation only, `ambient.py:1-6`); it changes how a lit sprite looks, never whether
  it is lit.
- **Unlit and NeverLit** draw byte-identical to a scene without lighting. A sprite leaving the lit
  state gets its unlit image back at the next step (`scene.py:463-467`).
- **The file's light data** (depth, glow, shininess) matters only in **Lit**: an unlit sprite's
  data is loaded and kept (so it saves back) but never read.

### 5b. A frame's depth

Where a frame's `DepthMap` (fed by the file's depth) comes from when it is lit. Loading decides the first three states
once; lighting reads the result.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> Loading
    state Loading <<choice>>
    Loading --> OwnGrid: frame has depth
    Loading --> Reference: frame has depth_from
    Loading --> NoGrid: neither
    Loading --> Refused: depth and depth_from, or a bad grid
    state Reference <<choice>>
    Reference --> Resolved: names a frame with its own grid, same size and silhouette
    Reference --> Refused: unknown animation or frame, itself, a chain, other size or silhouette
    Resolved: shares that frame's grid object (read-only)
    OwnGrid --> FromFile
    Resolved --> FromFile
    FromFile: DepthMap = level / (depth_levels - 1) x 15 pixels
    NoGrid --> Guessed
    Guessed: DepthMap = compute_shape(strategy)<br/>the scene's strategy, dome for the owls
    FromFile --> Normals
    Guessed --> Normals
    Normals: compute_normals (central differences)
    state Mirrored <<choice>>
    Normals --> Mirrored: drawn
    Mirrored --> LitAsStored: mirrored is False
    Mirrored --> LitMirrored: mirrored is True
    LitMirrored: lights mirrored about the frame's center line<br/>same shape-cache entry
    Refused: the load fails, naming file and path
```

- **OwnGrid** and **Resolved** give the same `DepthMap` from the grid: normalized depth times
  `DEPTH_REACH_PIXELS`, zero under `.` (section 4.1); `depth_scale` then acts in the normals.
- **Guessed** is today's path, unchanged: `compute_shape` with the scene's shape strategy and
  parameters (`pipeline.py:411-430`, default `distance-bevel`; the forest's owls `dome`).
- **Refused** fails the whole load (section 2.7): a sprite never loads with some frames silently
  guessed because their reference was wrong.
- **Mirrored** (`AnimatedSprite.mirrored`): the frame is lit with its lights mirrored, which equals
  lighting the mirrored frame with `normals.flipped` (`scene.py:68-74`, `normals.py:230-239`). File
  depth change nothing here: the mirror is applied to lights, not to the grid, so a mirrored
  sprite shares the unmirrored frame's shape-cache entry.
- A sprite whose file says `unlit` never reaches this machine: its frames have no grids (refused,
  2.7), and it is not lit unless the game includes it, in which case its frames are **Guessed**.

### 5c. The lit-frame and shape caches

Two process caches (`pipeline.py:7-19`), shaped like the sprite compile cache: read-only values,
keyed by everything that changes them, least recently used dropped past a byte limit
(`SHAPE_CACHE` 64 MiB, `LIT_FRAME_CACHE` 128 MiB), and in front of them each sprite's own scaled
copy for its current light key (`AnimatedSprite._lit_surface_cache`). An entry is never changed or
"invalidated" in place: when what it was computed from changes, the key changes, the old entry is
simply never asked for again and ages out. That is why the key must hold everything.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Cold
    Cold: no entry for this key
    Cold --> Bound: the lighting step binds the sprite<br/>keys worked out (frame, settings, lights)
    Bound --> Hit: LIT_FRAME_CACHE has the lit key
    Bound --> ShapeHit: lit key missing, SHAPE_CACHE has the shape key
    Bound --> ShapeMiss: both missing
    ShapeMiss --> ShapeHit: shape stages computed and kept
    ShapeHit --> Kept: materials, contributions and output computed, lit frame kept
    Kept --> Hit
    Hit --> Shown: scaled once into the sprite's own store, image set
    Shown --> Shown: same frame, look and light key (no work)
    Shown --> Relit: new light key (a light crossed a band)
    Relit --> Bound
    Shown --> Rekeyed: depth, stored pixels or glow and shininess edited
    Rekeyed --> Bound: new fingerprints, new keys
    Kept --> Evicted: least recently used past the byte limit
    Evicted --> Cold
```

What each key holds after this change (new parts in **bold**):

| Key | Parts |
|---|---|
| Shape key (`SHAPE_CACHE`) | the frame's content fingerprint (its stored pixels' digest, section 3); the surface format; **the shape source: `('file-depth', grid digest)` or `('guessed', strategy name, parameters fingerprint)`**; the normal strategy and **the fingerprint of its effective parameters, after the file's `depth_scale` (audit round 3, R3-I3)** |
| Lit key (`LIT_FRAME_CACHE`) | `lights.key()` (the quantized lights); the light model and its parameters' fingerprint; the sprite's material parameters' fingerprint (code glow, `materials.py:352`); **the palette's lighting fingerprint (every entry's color, glow and shininess, and the sprite's per-sprite lighting values: `depth_scale` and `mode`; not heat)**; the output mode; the shape key (whose content fingerprint, with the palette, fixes each pixel's entry) |
| The sprite's own store (`_lit_surface_cache`) | the draw key (`scene.py:258-275`: flip, light key, settings parts) **plus the frame's content fingerprint, its grid digest and the palette's lighting fingerprint**; holds the scaled lit frames for one light key |

- **Cold to Bound**: `_lighting_keys` (`pipeline.py:484-520`) works the keys out once per call.
- **Hit**: about 40 microseconds for a 32x32 frame; **ShapeHit to Kept** (a moved light) about
  0.37 ms; **ShapeMiss** (cold) about 3.5 ms (`pipeline.py:46-59`, measured on an M4 Max).
- **Rekeyed** is the state the surface map's risk 3 is about. Today a compile-shared frame's
  fingerprint comes from the file's text, which will cover depth; a frame of a sprite's own
  (Bitmappy's, edited) is fingerprinted by hashing its cached drawn surface
  (`src/glitchygames/sprites/animated.py:951-958`), which is not rebuilt after an in-place write,
  so an edit would light from old pixels and an old shape. The fix: the frame's content fingerprint
  (its stored pixels' digest, refreshed by `write_pixels`, section 3) replaces the surface hash, the
  grid's digest is in the shape key, and the palette's lighting fingerprint in the lit key; a test
  edits only a frame's depth, then only one pixel in place, and sees the lit pixels change.
- **The relight after an edit** (audit I6). New keys alone do not redraw a sprite already showing:
  `AnimatedSprite.apply_lighting` (`animated.py` around 1133-1166) returns early while
  `frame_and_look` (animation, frame, mirrored, tint, alpha) and the binding are unchanged, and an
  edit to the current frame's data changes neither. So `frame_and_look` gains the current frame's
  content fingerprint, its grid digest, the palette's lighting fingerprint and the sprite's
  `depth_scale` (every per-sprite value that changes normals or materials, R3-I3); a test edits the
  showing frame's depth, then one palette entry's glow, then `depth_scale`, and sees the image
  change at the next lighting step each time; another gives two sprites identical pixels and
  different `depth_scale` and finds different normals (no shared shape-cache entry).
- **Evicted**: a sprite's next draw recomputes from **Cold**; nothing else notices.

### 5d. Editing a frame's depth in Bitmappy

Bitmappy keeps every frame's grid in memory as the frame's own (copy on write: frames that loaded
one grid share it until one is edited), and writes `depth_from` only at save, from grid equality
(section 2.3). So no edit can break a reference: references do not exist between saves.

**Edits that bypass the API** (audit C2, round 2 N3 and M5). Bitmappy writes a frame's pixels in
place in several places, outside `set_pixel_data`: `animated_canvas.py:964` (the drag, which rebuilds the frame's picture once a frame),
`:1035`, `:1193`; `canvas_interfaces.py:224`, `:421`, `:580`; `controllers/canvas_operations.py:347`,
`:429`. All eight go through the one setter, `SpriteFrame.write_pixels` (section 3), which refreshes
the frame's content fingerprint and marks its drawn surface stale, so every cache keyed by the
fingerprint (the lookup, heat pixels, the lit frame, `frame_and_look`) sees the edit. Beyond that:

- **Nothing per pixel is stored for the palette's properties:** a pixel's entry comes from its
  color through the palette (section 3), so a paint or flood fill changes the pixel's properties
  exactly as it changes its color, with no record to update.
- **Bitmappy has no palette today** (round 2, N4: it paints a free RGBA color from the color well's
  sliders, `slider_manager.py:821-825`, `animated_canvas.py:1035`). So Task 5 builds one: the
  sprite's `Palette` shown as swatches; painting an existing color paints that entry, and painting a
  color the palette lacks **adds a new entry with default properties** (no light or physics data),
  so Bitmappy can never create a duplicate (decision 29); the sliders edit the
  active entry's color (refused onto another entry's color, the nudge offered) or add an entry. A
  new color within a small distance of an entry that has properties (one shade off Nixie's
  `scorching` eye) adds its entry with a warning in the status line: the paint stroke would
  otherwise silently drop gameplay heat. A path that adds a color without an entry is caught by the
  in-sync check before lighting, physics or a save, naming the color and where it is.
- **Bitmappy's AI export** (round 2, N4: `collect_unique_colors_from_pixels` keeps three
  components, so alpha is dropped; past 64 colors `quantize_colors_if_needed` merges nearest
  colors under one glyph, `ai_manager.py` around 1066-1112, `toml_processing.py` around 750-800):
  the export keeps alpha and never merges entries: past 64 colors it refuses, naming the count and
  the limit, instead of quantizing, so nothing an AI round trip brings back can have lost an entry
  or its properties.
- **The grid is reconciled lazily** (`adjusted_depth`, section 3): whenever lighting or a save
  reads a grid, its `.` cells are compared with the frame's current transparency (cached by the
  content fingerprint) and fixed by the one rule. A paint, fill, paste or resize by any path cannot
  leave a `.` under a visible pixel at save.
- **The class invariant:** a source scan fails on a write to a **sprite frame's** stored pixels
  (`frame.pixels[...] =`, `frame.pixels =`) outside `SpriteFrame` itself. The audit's wider grep
  (`\.pixels(\[[^]]*\])?\s*=[^=]`, about 30 sites) also finds the canvas's own buffer
  (`canvas.pixels`, `editor.py:351`, `animated_canvas.py:190`, ...), the loader's construction
  (`animated.py:1980, 2253, 2271-2273, 2438-2440`) and `bitmappy_sprite.py:502`; the scan guards
  the frame object only, listing the loader's construction sites, and each canvas write that is
  later copied into a frame goes through `write_pixels` at the copy (round 2, M5).

**The lit preview** (audit I6): Bitmappy draws no lighting today (no `glitchygames.lighting` import
under `src/apps/bitmappy/src`). Task 5 builds a preview pane that lights the current frame under
a default sun (and the depth view), which the "guessed shape" state and the freeze command need.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> NoGrid: a new or loaded frame without depth
    [*] --> OwnGrid: loaded with depth or depth_from
    NoGrid: lit from the guessed shape (preview)
    OwnGrid: the frame's own grid (shared until edited)
    NoGrid --> OwnGrid: freeze the guessed shape (rounded to 0-F, clipping reported)
    OwnGrid --> NoGrid: clear depth
    OwnGrid --> OwnGrid: paint a depth level (depth view)
    OwnGrid --> OwnGrid: paint a color, pixel stays visible (level kept)
    OwnGrid --> OwnGrid: paint a color on a transparent pixel (rounded mean of visible neighbors, else 0)
    OwnGrid --> OwnGrid: erase a pixel (cell becomes .)
    OwnGrid --> OwnGrid: resize canvas (grid resized with the pixels, new cells .)
    OwnGrid --> OwnGrid: paste with depth (pasted cells' levels)
    OwnGrid --> OwnGrid: paste without depth (the paint rule per pasted pixel)
    NoGrid --> NoGrid: any pixel edit (the guess follows the pixels)
    OwnGrid --> Deleted: delete frame
    NoGrid --> Deleted: delete frame
    Deleted --> OwnGrid: undo (grid restored)
    Deleted --> NoGrid: undo
    Deleted: frame and grid gone, other frames untouched
    OwnGrid --> Saved: save
    NoGrid --> Saved: save
    Saved: the writer compares grids in load order<br/>first of each grid writes depth<br/>every match writes depth_from
    Saved --> OwnGrid
    Saved --> NoGrid
```

- **Freeze** reports what rounding loses (audit M12): `distance-bevel` (bevel width 3) freezes to
  levels 0-3 only and bands; a `dome` on a figure wider than about 31 pixels clips at `F`. The
  editor names the clipped cell count and suggests the dome with a flatness, or the generator.
- **Palette edits**: recoloring an entry changes every pixel of that color (they are one entry);
  recoloring it onto another entry's color is refused in the editor (colors stay unique) with the
  nudge offered; recoloring it to the transparency key drops its properties, with a note; deleting
  an entry the frames still use is refused (out of sync), deleting an unused one is free.
- **Undo and redo** restore pixels and depth together: every history entry that records pixel
  changes records the grid's change in the same entry (`history/operations.py:40 PixelChange`
  gains the cell's level before and after), so an undo never leaves a grid out of step with its
  pixels.
- **Add frame**: a blank frame starts in **NoGrid**; "duplicate frame" copies the grid (shared
  until edited).
- **Rename animation** (`animated.py:1490`) changes nothing in memory; the next save writes the new
  name in every `depth_from` that names it. **Reordering frames** likewise.
- **When `depth_from` is rewritten**: at every save, for every frame. **When it is broken**:
  never by Bitmappy; only a hand-edited file can name a missing frame, and that file is refused at
  load (5b), naming the frame.
- The paint rule for a newly visible pixel (`adjusted_depth`, section 3) is the one the engine
  applies lazily to every grid, so a game that edits pixels in code keeps a valid grid by the same
  rule.
- **(proposal)** Editing one frame's depth does not change frames that shared its grid (each
  frame is what it shows). A command "apply these depth to every frame with the same silhouette"
  covers the common wish to edit an animation's shape once. Question 6 in section 10.

### 5e. A frame's heat sources

What one sprite gives the physics grid on one step. Nothing here reads lighting state.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> InWorld
    state InWorld <<choice>>
    InWorld --> NoHeat: not tracked by scene.environment
    InWorld --> FileHeat: tracked by scene.environment
    state FileHeat <<choice>>
    FileHeat --> NoHeat: no palette entry has heat
    FileHeat --> ShowingFrame: some entries have heat
    ShowingFrame: the frame recorded for this tick (or the current frame if none yet)<br/>its colors looked up in the palette
    state InSync <<choice>>
    ShowingFrame --> InSync
    InSync --> OutOfSync: a color not in the palette
    OutOfSync: error naming the color and where it is
    state ColorsPresent <<choice>>
    InSync --> ColorsPresent: every color in the palette
    ColorsPresent --> NoHeat: no heat entry's color in this frame (a blink)
    ColorsPresent --> Sources: heat pixels found
    Sources: one source per pixel, at its world place<br/>mirrored with the sprite
    Sources --> Cells: share by area into the grid's cells
    Cells: each covered cell pulled toward the glyph's temperature<br/>warm and hotter heat it, cool and colder draw heat out
    NoHeat: the sprite exchanges no heat this step
    Cells --> [*]
    NoHeat --> [*]
```

- **Lighting's mode and policy play no part:** an unlit or excluded sprite is as hot as its file
  says.
- **A frame change, a move, a mirror or an edit** changes the sources on the next substep; nothing
  is cached across substeps beyond each frame's `heat_pixels`, keyed by the frame's pixel
  fingerprint and the palette's physics fingerprint, so an edited frame recomputes them (audit C2).
- **Which frame** is the record the sprite's logic-phase update wrote for this tick (4.7 item 4,
  decisions 33-34), or its current frame when it has none yet (a static sprite, or before its first
  logic update), so the same ticks give the same sources at any frame rate; a skipped or paused
  update writes none and changes nothing.
- **Hidden sprites** (`hidden = True`): **(proposal)** they keep their heat while in the physics
  world (a hidden stove is still hot); question 10 in section 10.

### 5f. A palette at load, by declared version (audit round 3, R3-I1)

What the loader does with a file's `[colors]`, depending on the version the file declares; every
key ends as (255, 0, 255, 0), hidden by its alpha (decision 49).

```mermaid
stateDiagram-v2
    direction TB
    [*] --> Declared
    state Declared <<choice>>
    Declared --> Version2: declares version 2
    Declared --> Old: declares version 0 or 1 (or no header)
    state Version2 <<choice>>
    Version2 --> Refused: no key entry, a key not exactly 255 0 255 0, or a duplicate
    Version2 --> KeyMapped: valid
    state Old {
        direction TB
        [*] --> OldKeys
        OldKeys: an opaque █, or any glyph of opaque magenta (the old dot, @, 0)
        OldKeys --> ToKey: converted to █, declared 255 0 255 0
        [*] --> MissingKey
        MissingKey: no key entry
        MissingKey --> ToKey: added
        [*] --> Translucent
        Translucent: a magenta entry at alpha 1 to 254
        Translucent --> KeptColor: stays its own color, drawn half pink, saved as itself
        [*] --> Duplicates
        Duplicates: two glyphs of one color
        Duplicates --> Nudged: second glyph nudged one shade at load, warning
    }
    Old --> KeyMapped
    KeyMapped: the key held as 255 0 255 0<br/>in frame images and stored pixels
    KeyMapped --> Loaded
    Loaded: a valid Palette, default hitboxes fit the visible pixels
    Loaded --> SavedForward: saved, always as version 2
    SavedForward: key written 255 0 255 0<br/>every other color by its exact RGBA<br/>nudged duplicates written, reported
    Refused: the load fails, naming the glyphs and the fix
```

- **Version2** files are judged by version 2's rules (2.7); a valid one's key is held as
  (255, 0, 255, 0), so key pixels are invisible and outside the default hitbox (2.6b, decision 49).
- **Old** files load as they always did: every old key form (opaque magenta on any glyph) becomes
  the declared key; a translucent magenta entry stays a color in every version; duplicates are
  nudged apart at load with a warning (decision 29).
- **SavedForward**: a save always writes version 2, so the key's alpha, the color keys (decision 50)
  and the nudged duplicates appear in the file then, the duplicates reported.

---

## 6. Every change, grouped as the surface map groups them

Each entry of `.ledger/triage-tools/sprite-light-data/surface-map.md`, by name: **change**, **check
only** (read and confirm, with a test where one is named), or **out of scope** with the reason.
Line numbers are the map's (2026-11-24).

### 6.1 Parsing and validation

| Map entry | Verdict | What |
|---|---|---|
| `sprite_toml.py:28 CURRENT_SPRITE_FORMAT_VERSION = 1` | change | `2`, set by [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b (transparency and the color keys); this plan widens what version 2 holds without another bump. Written as a member of a string enumeration (#321, "every format's version number is a member of a string enumeration", the owner, 2026-11-25): proposal `SpriteFormatVersion(StrEnum)` with members named for what changed, `NO_HEADER = '0'`, `HEADER = '1'`, `PALETTES_AND_LIGHT_DATA = '2'`, an `int` property for the file's number (files keep the integers, nothing committed is rewritten by the change), `CURRENT_SPRITE_FORMAT_VERSION = SpriteFormatVersion.PALETTES_AND_LIGHT_DATA`, and the migrations keyed by members; the comment at :23-27 gains "version 2: palettes with unique colors, an explicit `[colors."█"]` key, transparency by alpha only, `color_budget` and `color_palette`; light data (`depth`, `depth_from`, `[lighting]`) and heat (`[physics]`); the planned `enhance` key and `[ramps]` table become version 3, or join 2 if they land first" (round 2 M10) |
| `sprite_toml.py:297-313 _version_zero_to_one`, `SPRITE_FORMAT_MIGRATIONS` | change | `upgrade_sprite_document` returns the declared version beside the document (round 2 N1); register `_version_one_to_two`: drops a legacy `[alpha]` table, reported; refuses a game's own table under a reserved name (2.8); the key, the renamed color keys and transparency by alpha come from clean-up Task 5b's `_version_one_to_two` (an opaque `█` or any opaque magenta glyph becomes `█` = (255, 0, 255, 0), a missing `[colors."█"]` is added, `profile` and `color_space` become `color_budget` and `color_palette`; translucent magenta and non-key alpha-0 entries stay themselves); this plan adds to it, reports duplicate colors (decision 29), and refuses a game's own top-level `[lighting]` or `[physics]` table, naming it (2.7; audit M1); before the chain, a file at version 1 using a version 2 key is refused |
| `sprite_toml.py:316-357 upgrade_sprite_document`, `:274 parse_sprite_toml`, `:360 sprite_header_text`; `src/glitchygames/file_header.py` | check only | they follow the constant; a version 3 header is refused with "update glitchygames" (test) |
| `sprite_toml.py:45-60 SPRITE_KEYS`, `FRAME_KEYS`, `COLOR_KEYS` | change | `SPRITE_KEYS` + `depth`; `FRAME_KEYS` + `depth`, `depth_from`; `COLOR_KEYS` unchanged (the owner chose `[lighting]`, not color fields); `DOCUMENT_KEYS` + `lighting`; new `LIGHTING_KEYS = {mode, glow, shininess, depth_levels, depth_scale}` (R3-m2), plus `light_type` and `light_radius` with the cast light (2.9a; the version is 10b question 10) |
| `sprite_toml.py:64-86` value-kind tables | change | `depth` a `'string'` in the sprite and frame tables, `depth_from` in the frame table; `[lighting]` checked by its own `_check_lighting`, as `_check_hitbox` (:780) checks hitboxes |
| `sprite_toml.py:630-731 _document_problems`, `_check_animations` | change | call `material_data.palette_problems`, the same function `validate_sprite_file` calls (2.7), so the writer refuses what the loader refuses, in the same words |
| `sprite_file_schema.py:60 Header.version` | check only | follows the constant (`le=CURRENT_SPRITE_FORMAT_VERSION`) |
| `sprite_file_schema.py:72 Color` | check only | unchanged |
| `sprite_file_schema.py:81 Frame`, `:108 Sprite`, `SpriteFile` | change | `depth`, `depth_from`, `lighting`, `physics` typed as strings and tables of strings (section 3); every model stays `extra='forbid'`; `validate_sprite_file` then calls `palette_problems` |
| `animated.py:2196`, `:2210 _convert_static_sprite` | change | a static `[sprite] depth` lands on its one frame |
| `pixel_utils.py` (`normalize_pixel_rows`, `palette_key_problems`) | change | depth reuse the tidying only; no repair: a bad grid is refused (`depth_grid_problems`); in version 2 a glyph missing from `[colors]` is out of sync (refused), not repaired; versions 0-1 keep the repair; `palette_key_problems` unchanged |
| (new) `transparent_glyphs` | change | the one "transparent" rule (section 3), used by depth, the legacy key normalization and the property tables (audit I10) |

### 6.2 Writing

| Map entry | Verdict | What |
|---|---|---|
| `sprite_toml.py:602 _sprite_section` | change | writes `depth` after `pixels` as a block |
| `sprite_toml.py:816` frame writer tuple, `:827 _frame_value` | change | tuple `('namespace', 'frame_index', 'frame_interval', 'pixels', 'depth', 'depth_from')`; `_frame_value` writes `depth` as a block too |
| `sprite_toml.py:863` color writer tuple | check only | unchanged; a new `_lighting_section` writes `[lighting]` after `[colors]`, `mode` first, then `[lighting.glow]`, `[lighting.shininess]`, glyphs in `[colors]` order |
| `sprite_toml.py:504/571 split_sprite_text` / `_frame_text` | change | each split frame carries its own grid (a `depth_from` resolved inline: a one-frame file has no reference), the property rows of the entries it keeps, and `mode`; a property table left with no rows is dropped, never written empty (audit I5) |
| `animated.py:2646 to_text`, `:2672 _static_document`, `:2995 _build_toml_data_structure`, `:3119 _create_toml_frame_data` | change | write each frame's grid, or `depth_from` from `material_data.depth_references` (worked out at write, so the renumbering of `frame_index` by position cannot retarget it) |
| `animated.py:3254 _color_definition`, `:2969 _saved_color_definitions`; `_build_reverse_color_map` | change | the sprite's `Palette` is what is written: each entry's color in `[colors]`, its properties in `[lighting.*]` and `[physics.*]`; because colors are unique (decision 13) a pixel written by its color takes exactly its own entry's glyph, so the "first in file order" rule never has two candidates; every pixel is resolved by its exact RGBA, only an exact key match written `█`, a non-key alpha-0 entry written as itself (R4-I4); `[colors."█"]` is always written, used or not (decision 28; today the key glyph is added only when a pixel is magenta, `animated.py` around 2805-2817); an old file's duplicate is written with its nudged shade and the save reports it (decision 29) |
| `bitmappy_sprite.py _write_static_toml`, `_sprite_to_save` | check only | done 2026-11-25 (bugs/2026-11-25-bitmappy-sprite-load-leaves-pixels-empty.md): `BitmappySprite` keeps the `AnimatedSprite` it loaded and saves it through `AnimatedSprite.save`, so it writes version 2 when `AnimatedSprite` does (its `Palette`, its frames' grids); the alpha `deflate` dropped is kept, with its regression test; `check_both_sprite_classes_save_the_same_text` holds the two classes to one text |
| `scripts/audit_hitboxes.py` (`_find_frame_hitbox_insertion_lines`) | change | inserts `[animation.frame.hitbox]` after a frame's closing pixel quotes; with `depth = """` after them, the hitbox would land before the grid and the grid be read as a hitbox key. It inserts after the frame's last block (`depth` when present) (audit I5) |
| `sprite_text.py:148 sprite_text_from_frames` | change | takes each frame's grid and the sprite's `Palette`, writes them |
| Bitmappy `animated_canvas.py:1277 _save_to_file`, `:1732 _save_as_static_sprite` (via `copy_sprite_metadata_from`, `animated.py:1662`) | change | carry the palette and the grids; `copy_sprite_metadata_from` copies the `Palette` (every property, heat included) and the `LightingMode` (audit M6) |
| Bitmappy `toml_processing.py sprite_text_from_pixels` (the PNG import's and the AI frame writer's one path, 2026-11-26); `ai_manager.py:713 _construct_toml_with_preserved_formatting` (colors :755-767), `:1124` | change | each either routes through the shared writer or carries `depth`, `depth_from`, `[lighting]` and `[physics]`; each gets a round-trip conservation test |
| Bitmappy's AI reply reading (`ai_manager.py` `_read_ai_reply`) | none | reads with the engine's one reader (`sprite_toml.parse_sprite_toml_with_repairs`), so it carries every key the loader does; Bitmappy's own regex parser was removed 2026-11-27 (audit I5) |
| Art: `owl_sprite.py:397`, `forest/build.py:132` (`'version': 1`) | change | drop the ignored `'version': 1` (the writer writes the constant); regenerated at the bump in Task 1; `owl_sprite.py:434 color_table`, `:467 checked_sprite_text` carry depth and properties (Task 6) |
| Zombies `art/build.py:78 canonical_text` | change | regenerated at the bump in Task 1 (the header line and the key entry only); Zombies' depth waits for its unshaded move (master plan sub-plan 5) |
| `forest.py:66-68,313,335` (the mirrored backdrop) | change | mirroring a frame's text mirrors its grid too (each row reversed); normals follow from the mirrored depth |
| `floor_light.py:63 floor_light_text` | change | the cut takes the grid's cells with the pixels |
| `game.py:283-292 owl_summary` | check only | reads up to the first frame's closing `"""`; `depth` follows `pixels` and `[lighting]` follows `[colors]`, so the name it reads is unaffected (test with a version 2 owl) |
| The converter, `plans/2026-11-20-sprite-color-profiles-2-converter.md` decisions 9, 12, 15 | out of scope | not built; constraints for it (round 2 M9): its merge step merges two palette entries into one only when their properties are equal; a reduced color space (9-bit, 15-bit, the NES palette) can map two shades one apart, such as (200, 40, 40) and (200, 40, 41), to one representable color by construction, so for entries with unequal properties it moves one to the nearest free representable color, or refuses naming the pair when none is free; the result keeps colors unique. (Nothing in the runtime engine merges shades: frame surfaces are always 32-bit and profiles are carried untouched; "8-bit+" is a 64-color budget, not the NES palette, so Task 0's nudges keep the owls in profile) |

### 6.3 Loading into sprites

| Map entry | Verdict | What |
|---|---|---|
| `animated.py:2063 _load_text_uncached`, `:2288 build_color_map`, `:2384 _create_toml_frame` | change | read and resolve depth (5b), build the sprite's `Palette` (validated by declared version), and each frame's grid. The key itself is already held as (255, 0, 255, 0) by [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b (decision 49: key pixels invisible and outside the default hitbox; a 4x3 frame with a 2x1 figure and no hitbox in its file collides as `Rect(1, 1, 2, 1)`); this plan adds only the light data |
| `frame.py:157-192 SpriteFrame.__init__` | change | a `depth` slot (the resolved grid, read-only, copy on write; None for a frame without one) |
| `frame.py:196 sharing` | change | shares the grid object, never copies it |
| `frame.py:416 set_pixel_data` | check only | colors only, as today; the grid is reconciled lazily (5d), and a new color is caught by the in-sync check |
| `compiled_sprites.py:52 SHARED_SPRITE_FIELDS`, `:97 CompiledSprite` | change | + the sprite's `Palette` and `LightingMode`; `CompiledSprite` (`extra='forbid'`) gains the fields |
| `animated.py:1962 _compile_of_this_load`, `:2006 _apply_compiled_sprite` | change | capture and apply it |
| `tests/sprites/test_animated_sprite.py` (TestSharedFrames) | change | the conservation test covers the new fields, as it covers every shared field |
| `factory.py:30,72` | check only | the content check: a version 2 file with light data is still one sprite |
| `catalog.py:98` | check only | the version bump is enough (tags and names only) |
| `bitmappy_sprite.py:285 _parse_static_toml_data` | change | reads a static `depth` and the properties into the `Palette` it keeps (I5) |

### 6.4 Lighting

| Map entry | Verdict | What |
|---|---|---|
| `pipeline.py:411 _shape_stages`; `shape.py:426 compute_shape`, `SHAPE_STRATEGIES:411` | change | a frame with a grid builds its `DepthMap` from it (5b); without one, the strategy as today |
| `shape.py:50 HeightField` (renamed `DepthMap` by the controller's separate commit) | check only | already pixel units; the grid maps by normalized depth times `DEPTH_REACH_PIXELS` |
| `pipeline.py:484-520 _lighting_keys`; `animated.py:951-953` | change | the shape source and the palette's lighting fingerprint in the keys (5c) |
| `animated.py` `apply_lighting` (`frame_and_look`) | change | gains the frame's content fingerprint, grid digest and the palette's lighting fingerprint, so an edit relights (5c; audit I6) |
| `materials.py:73 MaterialParameters`, `:171 material_maps` | change | per-pixel `specular_strength`, exponent and glow fraction from each pixel's palette entry (color to entry number, then one array lookup per property, section 3); an entry without shininess takes the resolved `MaterialParameters` (I7); `MaterialMaps.emissive` (bool) becomes a glow fraction (float, 0-1); `set_emissive` colors are `blazing` and win over the file (the layering rule, 4.3) |
| `pipeline.py:144 lit_key_part` | change | joined by the palette's lighting fingerprint (5c) |
| `materials.py:300 set_emissive` (the map's "pipeline.py:300") | change | unchanged API; merged with the file's glow as above |
| `materials.py:7` docstring ("no sprite format change"), `ambient.py:19` | change | say the file may carry glow (version 2) and the code's declaration is the layer above it; ambient stays code-only |
| `model.py` (`_light_share`, `light_contributions`) | change | the glow blend (4.3 item 7) in place of the boolean clear; `blazing` gives today's bytes; the file's shininess obeys `specular_enabled` (both branches tested) |
| `scene.py:123 LitPolicy`, `:391 exclude`, `:426 is_lit` | change | the file's `mode`, the explicit `include`, and `follow_policy` (5a; audit M11) |
| `normals.py:103 NormalParameters.strength` | change | the file's `depth_scale` sets it per sprite, at the file layer (decision 31; the layering table) |
| `normals.py:230 flipped` | check only | correct for file depth as for guessed (5b) |
| `FIREFLY_GLOW_COLORS` (`test_mascot_demo_art_forest.py:945`, `firefly.py:76-80`) | change | the firefly's file says `blazing` for its three glyphs; the demo's copy, its `set_emissive` and the copy check go (Task 6) |

### 6.5 Checks and tests

| Map entry | Verdict | What |
|---|---|---|
| `testing/sprite_files.py:469 check_save_keeps_the_parsed_document` | check only | already fails on any dropped value; fed new fixtures carrying every field |
| `testing/sprite_files.py:185 check_values_match_the_schema` | check only | runs the extended schema over every shipped file |
| `testing/sprite_files.py:207 check_rows_have_equal_lengths` | change | twins over every shipped file: `check_depth_matches_its_pixels`; `check_palette_colors_are_unique` (Task 0); `check_sprite_and_palette_are_in_sync`; `check_light_data_has_no_written_defaults`; `check_transparent_glyphs_match_the_drawn_surface` (I10) |
| round trips `:310`, `:342`, `:425` | change | each gains a light-data fixture |
| `tests/test_workspace_sprite_files.py`, `tests/workspace_sprite_files.py`, `tests/test_repository_sprite_files.py`, `tests/sprites/test_engine_sprite_files.py`, `tests/sprites/test_sprite_file_schema.py` | change | the new check joins their lists; the schema tests gain the new models' cases |
| Version-1 assertions: `tests/sprites/test_sprite_toml.py:683,689`; `test_sprite_text.py:1023`; `test_sprite_bitmappy.py:520`; `test_sprite_catalog.py:80`; `tests/ai/test_sprite_generator.py:1197,1207`; `tests/services/test_sprite_generation_service.py:120`; `src/apps/bitmappy/tests/test_bitmappy.py:405`, `test_bitmappy_toml_processing.py:547`; `src/games/clockwork-keep/tests/test_clockwork_keep_package_data.py:31`; `src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_package_data.py:20`; and the ones the audit found (I9): `src/apps/bitmappy/tests/test_bitmappy_additional.py:1481`; `test_bitmappy_ai_manager.py:1162,1498,1756`; `test_bitmappy_robust_toml_parser.py:520,525,535`; `src/demos/mascot-demo-art/tests/test_mascot_demo_art_forest.py:375`; `src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_art.py:556`; `tests/sprites/test_sprite_file_schema.py:250` | change (clean-up Task 5b, with the bump) | each asserts "the current version": compare with `CURRENT_SPRITE_FORMAT_VERSION`, never the literal `2`, so the next bump touches none of them; a test that is about version 1 itself keeps its version 1 input and asserts the upgrade |
| Byte-for-byte regenerations: `src/demos/mascot-demo-art/tests/test_mascot_demo_art.py:102`; `test_mascot_demo_art_forest.py:143,908`; Zombies `test_..._art.py:226,487,505`, `test_..._monster_art.py:381` | change | regenerated by clean-up Task 5b with the bump (the header line, the key entry and the color keys only), so no test is red between tasks (audit I1); regenerated again in Task 6 when the owl and forest generators write grids and properties; the owl duplicates are nudged in Task 0 |
| The 157 shipped files at `version = 1`, 12 without a header | change | every actual sprite converted (Task 0) and rewritten at version 2 by clean-up Task 5b through the engine's writer, generated ones through their generators; old-style reading kept, tested by the listed legacy fixtures only (decision 21) |

### 6.6 Other consumers

| Map entry | Verdict | What |
|---|---|---|
| AI: `src/glitchygames/ai/sprite_generator.py:40,64,124` (the prompt says `version = 1`) | change | the prompt names `CURRENT_SPRITE_FORMAT_VERSION` and shows the version 2 key (`█` with `alpha = 0`; today's line says "no alpha field", `:131-136`); it does not ask the model for light data (a later AI feature). **(owner, 2026-11-25) One path:** a reply is read by the one loader, its declared version deciding its rules (no header is version 0, where an opaque magenta `.` is the key; a reply declaring version 2 follows version 2, where it is a visible color); retries quote the loader's own refusal and repair messages; the last attempt is used as loaded, repaired, since every load repairs and reports (clean-up Task 5b steps 2 and 3); duplicates and stray glyphs join that option in Task 1b (round 2 N5, round 4 R4-I2) |
| `ai_worker.py` `PIXEL_ROWS_CORRECTIONS` (~608-628) | remove | the AI's own repair layer goes (clean-up Task 5b step 3); its corrections are the loader's refusal messages |
| `sprite_generator.py:248/:281` (examples RGB(A) only), `:483` | check only | the examples stay without light data; they come from Bitmappy's library (`training_library.py`), so after Task 0 they show `█` and a header (round 2 N6) |
| `ai_console.py:362`, `events/sprite_spawn.py:78`, `sprites/spawned.py:62` | check only | pass the text through |
| `ai_introspection.py:339` | out of scope, reported | it reads `value.image`, which copies a shared frame; should read `read_only_image` (a separate bug, the map's aside; recorded in `bugs/` by whoever fixes it) |
| `services/sprite_generation_service.py:351`, `api/client.py:265` | check only | version assertions (6.5) |
| QuickLook: `src/quicklook/Sources/SpriteCore/SpriteDocument.swift:4-7` | check only now; Task 9 | it ignores unknown keys, so `depth` and `[lighting]` are skipped and version 2 files preview as today; it never checks the header, so it never refuses a newer version (#346, "Sprite files carry a format version"). Task 9 makes it read the header and the grid for its lit view (`plans/future-work.md:145`) |
| Browser: `scripts/build_browser_bundle.py:84` (Pyodide 3.14, numpy only) | check only | the new module is standard library; no dependency added |
| Docs: `docs/glitchygames/sprites/index.md:144-180`; `ANIMATION_README.md:32-180` (:128 "stay version 0" stale; :129 contradicts the strict schema); `docs/architecture/bitmappy.md:465-510`; `LOADER_README.md`; `src/glitchygames/ai/README.md`; `docs/specs/2026-10-29-sprite-quicklook-design.md` | change | Task 8; the new site page exists already (this change) |
| Spritesheets (`plans/2026-11-06-spritesheet-formats-design.md`) | out of scope | none built; the design gains a line: a sheet keeps a grid per frame |
| Bitmappy frame holders: `history/commands.py:622,1000`; `frame_operations.py:113/174`; `film_strip_events.py:600,761`; `film_strip_coordinator.py:83,332,692,901`; `pixel_ops.py:133`; `film_strip_sprite.py:693`; `editor.py:371`; `history/operations.py:40 PixelChange` | change | each carries the grid with the pixels (5d); the in-place pixel writers (`animated_canvas.py:964,1035,1193`, `canvas_interfaces.py:224,421,580`, `controllers/canvas_operations.py:347,429`) are covered by the lazy reconciliation and listed in the source scan (audit C2) |
| `onion_skinning.py` | check only | state only; draws pixels, not depth |
| `animated.py:1490 rename_animation` | check only | no references in memory (2.3); a test renames and saves |
| Readers the map missed (audit M13): `tools/ascii_renderer.py:132`, `ai/sprite_generator.py:461` (a line scanner), `scripts/show_ai_query.py`, `scripts/ai_query_inspector.py` (prompts) | check only | none parses the new keys; each is run on a version 2 file with every key in a test, which must not fail |
| `glyphs.py`, `glyph_ranges.py`, `scripts/build_sprite_glyphs.py` | check only | `█` is outside `SPRITE_GLYPHS`; the grid characters (`0`-`F` and `.`) are core glyphs but live in their own grids, never looked up in `[colors]` |
| `TRANSPARENCY_KEY_GLYPH` (`animated.py:216`) | change | moves to `constants.py` (section 3) |

### 6.7 Held items

| Map entry | Verdict | What |
|---|---|---|
| `plans/future-work.md:1967-1974`, the per-sprite lighting opt-in in the file | change | taken up: `mode = "unlit"` (the owner's reminder is this plan); the item is marked |
| Color profiles: the converter's lighting, its future `enhance`/`[ramps]` key | out of scope | constraint recorded (6.2); `[ramps]` sequences after version 2 |
| The lighting plans' "no format change" lines (`plans/2026-11-23-engine-lighting.md:27,122,161`; `plans/2026-11-24-engine-lighting-3-owl-forest.md:83`) | change | annotated with the owner's reversal of 2026-11-24, history kept (this change) |

### 6.8b `[physics]` across the map (owner, decision 11)

`[physics]` follows `[lighting]` through every entry above that touches `[lighting]`:

| Map group | What `[physics]` adds |
|---|---|
| 6.1 Parsing | `DOCUMENT_KEYS` + `physics`; `PHYSICS_KEYS = {heat}`; `_check_physics` beside `_check_lighting`; the schema's `Physics` model |
| 6.2 Writing | `_physics_section` after `_lighting_section`; `split_sprite_text` keeps the kept entries' heat (dropping an emptied table); heat is a property of the palette entry, so it is written from the `Palette` like glow; every hand-written writer carries it or routes through the shared writer |
| 6.3 Loading | heat in the `Palette` (carried by the compile); each frame's `heat_pixels` derived lazily from its colors |
| 6.4 Lighting | none: lighting never reads `[physics]` |
| 6.5 Checks | the conservation test and `check_save_keeps_the_parsed_document` fixtures carry `[physics.heat]` |
| 6.6 Consumers | Bitmappy's palette shows and edits a glyph's heat beside its glow and shininess (Task 5); the AI prompt does not ask for it yet; QuickLook shows it as a heat panel aggregated into cells (decision 24, Task 9; R3-m3) |
| The physics plan | its materials are "declared in code per sprite class or file, like glow (no sprite format change)" (its 3.5): this reverses that for heat, by the owner's decision 8; code-declared materials stay, as the layer above the file, as `set_emissive` is above the file's glow |

### 6.8 Version history

| Map entry | Verdict | What |
|---|---|---|
| #346, "Sprite files carry a format version" (format version and migration registry) | check only | this change follows its pattern: a converter per step, every writer writes the current version, no committed file rewritten by hand |

---

## 7. Risks, mitigations, and the test that proves each

| # | Risk (the map's) | Mitigation | Proving test |
|---|---|---|---|
| 1 | Round-trip loss: `_color_definition`, `build_color_map` and the tuple-only `_color_map` drop lighting; `SpriteFrame` has no depth; `_create_toml_frame_data`'s renumbering retargets `depth_from` | properties ride the `Palette` (per entry), grids ride the frame (6.2, 6.3); `depth_from` is derived at write, never stored (2.3) | `test_every_light_data_field_survives_every_writer` (parametrized over every writer, section 9 invariant 1); `test_editing_one_pixel_keeps_every_other_pixels_entry_and_properties` (the audit's C1 property test: edit, save, load, compare); `test_reordering_frames_rewrites_depth_from_to_the_moved_grid` |
| 2 | Fixed-key writers refuse new keys; hand-written writers drop them (`bitmappy_sprite.py:450,664`, `ai_manager.py:713`, `alpha.py:106`, `toml_processing.py:946`, `sprite_generator.py:248,281`, `split_sprite_text`) | every writer routes through `write_sprite_toml` or is listed in the conservation test's writer list; a test fails when a module writes `[colors]` without being listed | the same parametrized test; `test_every_module_that_writes_sprite_text_is_in_the_conservation_list` (a source scan for `[colors` writers) |
| 3 | Caches: own-frame keys hash RGBA only (stale depth); strategy names don't say "file depth"; the lit key needs per-sprite materials; `CompiledSprite`/`SHARED_SPRITE_FIELDS` must carry the fields | the shape source and the palette's lighting fingerprint in the keys, and in `frame_and_look` (5c); the compile carries the `Palette` | `test_editing_only_depth_changes_the_lit_frame`; `test_editing_one_entrys_glow_relights_the_showing_frame`; TestSharedFrames' conservation over the new fields |
| 4 | Glow matched by color, not glyph | colors are unique within a palette (decision 13), so color and glyph are the same key: a pixel's entry comes from its color, and two glyphs of one color cannot exist in version 2 | `test_a_palette_with_duplicate_colors_is_refused_naming_both_glyphs`; `test_a_pixels_entry_is_recovered_from_its_color_after_a_flood_fill` |
| 5 | Bitmappy edits pixels without depth (resize, paste, undo-delete, add frame, rename) | every frame holder carries the grid (6.6); the grid reconciled lazily by one rule (`adjusted_depth`) whatever path edited the pixels; history entries hold both; a source scan lists every in-place pixel writer | Bitmappy tests per operation in 5d, each ending in `check_depth_matches_its_pixels` and a save-and-load round trip; `test_no_unlisted_code_writes_frame_pixels_in_place` |
| 6 | Version-bump fallout: about 13 tests, hardcoded builds, the regenerations, the AI prompt, QuickLook never refusing | assertions compare with the constant (the 13 the map lists and the 10 the audit added, I9); every generated file regenerated in the bump's own commit (I1); QuickLook's best-effort preview in Task 9 | the existing tests, changed once; `test_no_test_asserts_a_literal_sprite_format_version`: an AST scan of `assert` statements only, flagging a comparison of an integer literal with a name or subscript containing `version`, scoped to sprite-format versions: it skips the sound-file and file-header tests (`tests/audio/`, `tests/test_file_header.py`), which own a version 1 of their own, through an explicit, commented allowlist (round 2 M7); an input string such as `tests/audio/test_assets.py:591`'s v1 header is never an assert; Task 9's Swift test |
| 7 | Pygame-free modules must validate `█` without importing `animated.py` | `TRANSPARENCY_KEY_GLYPH` in `constants.py`; the rules in `material_data.py` (standard library only) | `test_material_data_and_sprite_toml_import_no_pygame` (a child interpreter loads the module files by path, not through the package, with pygame blocked, as the lift requires; audit M15) |
| 8 | Static layout: where `depth` goes, and a reference meaningless in one frame | `[sprite] depth` under `[sprite] pixels`; `depth_from` refused in `[sprite]` (2.5, 2.7) | `test_a_static_sprite_keeps_its_depth_through_a_save`; `test_a_static_depth_from_is_refused` |

Risks the map does not list (9-12 found writing this plan, 11-12 with the heat decisions, 13-14 from the first audit):

| # | Risk | Mitigation | Proving test |
|---|---|---|---|
| 9 | Byte-identical lighting of version 1 files, and of code glow, after the model's glow and shininess change | `matte` is today's default material (strength 0) and `blazing` is today's emissive; no data means today's path | `test_a_file_without_light_data_lights_byte_identical_at_versions_1_and_2`; the forest's existing lit-pixel tests unchanged after the firefly's file takes `blazing` |
| 10 | The schema's messages coming before the plan's (pydantic refusing a bad name first) | the schema types the new values as strings; `palette_problems` owns the names and the messages, called by `validate_sprite_file` (2.7; audit I2) | `test_every_refusal_reads_as_the_plan_writes_it` (parametrized over 2.7's tables, loading each through `SpriteFactory.load_sprite`) |
| 11 | The art drives the physics: redrawing a heat glyph or retiming its animation changes the game, and golden replays reaching that sprite diverge (owner, decision 8) | heat changes are reviewed as gameplay changes; the regeneration tests show the file change and the golden replays show the play change, each explained, never re-recorded to make a change pass | `test_a_heat_glyph_moved_one_pixel_moves_its_source_one_pixel`; the goldens themselves |
| 12 | Heat leaking into presentation, or lighting into gameplay (the two kinds sharing one model) | one `Palette` holds the data; lighting reads only glow and shininess, the physics only heat, and the physics never reads lit surfaces | `test_heat_sources_are_identical_with_lighting_on_off_and_unlit`; a source scan that `src/glitchygames/lighting/` never reads `.heat` or names `Heat` |
| 13 | Heat drifting with the frame rate: the animation drops its timer's remainder and runs after the environment step (audit C3) | decision 22: the integer timer that keeps its remainder and one shared "frame showing at game time t" (Task 0b), measured on every golden replay and trace before landing, any divergence to the owner | `test_the_frame_showing_matches_at_30_60_and_120_frames_a_second` (fails today) |
| 14 | Actual sprites in the old style (duplicate colors, the `.` key, no header) breaking the version 2 rules, or the legacy path losing its tests | Task 0 converts every actual sprite at the source and moves deliberate old-style fixtures to listed `legacy/` folders; the check stays | `check_sprite_files_are_in_the_current_format` over every sprite file but the listed legacy fixtures, shown failing first; `test_every_legacy_fixture_is_listed_and_every_listed_one_exists` |

---

## 8. Tasks, in order

Each task is one or more commits on `feature/mascot-demo`, ruff then basedpyright and ty then the
targeted tests, 100% coverage of what it touches; tests are written first and seen to fail. The
order keeps the suite green between tasks (audit I1): Tasks 0, 0b and 0c land on their own, before
anything of the format; the version 2 bump itself (transparency by alpha and the color keys,
decisions 49 and 50) is [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b, which records
the hitbox baseline (0c) first; Task 1 then reads the light data in version 2 files and teaches
every writer to write it (two green steps, R4-I5), with no second bump; Tasks 1-3 are pushed together, since between them the loader reads light data that a save cannot yet write
(no shipped file carries any until Task 6, so nothing can be lost on the branch).

### Task 0: every actual sprite in the current format, checked and fixed (before the bump)

The owner: "We need tests to catch and fix those existing sprites", and "for the old style just
make a fixtured sprite in the old style to test with, but we should convert all actual sprites to
the new format" (decisions 20, 21). Independent of the version 2 format: the version 2 rules later
only formalize it.

**Done** (#346, "Sprite palettes: every color unique", 2026-11-24): `check_palette_colors_are_unique` (RGBA, the key counted
like any color, naming the file, the glyphs and the color) runs over every real sprite file; the
five files it found were fixed (argent, relay and tempest in their generators and rebuilt, both
slime-jump files saved through the engine's writer; each nudge one step of blue on the glyph with
fewer pixels); and the legacy fixtures are listed in `tests/legacy_sprite_fixtures.py`
(repository-only paths: a version 0 and a version 1 file with duplicate colors, and one with the old
`.` key beside the block), each tested to load with the colors its file says. **What remains is
below.**

- **The remaining check, first, seen failing**, in `src/glitchygames/testing/sprite_files.py`, run
  by `tests/test_workspace_sprite_files.py` over every sprite file except the fixtures listed in
  `tests/legacy_sprite_fixtures.py`: `check_sprite_files_are_in_the_current_format`: the
  `[glitchygames]` header, `[colors."█"]` declared as the key, and the key written `█` (no other
  glyph for magenta).
- **What they find** (a survey of `git ls-files '*.toml'`, 2026-11-24; the surface map counted 12
  headerless files, this survey of every TOML file with `[colors]` and sprite content counts 23;
  the audit's survey agrees: 101 files with a non-`█` transparent glyph, 70 of them `.`):

  | Finding | Files | Verdict (Task 0 reads each file's tests to confirm) |
  |---|---|---|
  | Duplicate colors (done, #346) | slime-jump (both files), argent, relay, tempest | fixed |
  | Old-style input by design (the controller's ruling, round 2 N6) | the QuickLook row-rule fixtures in `src/quicklook/Tests/SpriteCoreTests/Golden/` and `src/quicklook/tools/fixtures/`: `crlf-animated`, `crlf-static` (CRLF line ends), `ragged-animated`, `ragged-static` (ragged rows, no magenta entry), `rows-edge-cases`, `rows-static-pyramid` (row rules, comments), and `slime-jump-alpha` (two key glyphs) | added to the list in `tests/legacy_sprite_fixtures.py` (with its predicates), **not converted**: converting would remove what they test |
  | No header | `scripts/animated.toml`, `scripts/animation.toml` (the animation demo scripts' sprites, with comments) | convert by text (below), comments kept |
  | No header | `tests/fixtures/sprites/colors.toml`, `foo2.toml`, `girl.toml`, `static.toml` (engine test fixtures) | convert, unless a test is about the old style; then move to `tests/fixtures/sprites/legacy/` and list it |
  | No header | QuickLook's other goldens: `player`, `slime-jump`, `small_heart`, `soldier` | convert by text, comments kept, their golden images regenerated by QuickLook's own tool (only if a pixel changed; none should) |
  | No `[colors."█"]` at all | about 20 files (the audit's survey; the ragged QuickLook fixtures among them, which stay legacy) | convert: add the key entry (decision 28) |
  | A magenta glyph other than `█` | 101 files: most of Bitmappy's library (`.`, `@`, `0`, `9`, letters), Clockwork Keep's and Zombies' sprites, `src/glitchygames/assets/eraser.toml` and `raspberry.toml`, the test fixtures above | convert to `█` |

- **How hand-made files are converted: by text, not by load-and-save** (round 2 N6; the controller
  asked for a choice). A load and save would rewrite line ends, pad ragged rows, drop comments,
  and, worse, write `.` straight back: the writer keeps a palette's remembered magenta glyph and a
  frame's loaded rows glyph for glyph (the block glyph, `_kept_rows_by_frame`), so
  load-and-save cannot convert the key until the load-time normalization exists, which belongs to
  the version 2 work. A text conversion changes exactly the intended bytes and is reviewed as a
  diff: the command (proposal: `uv run python -m scripts.convert_sprites_to_current_format
  PATH...`, parsing with the engine's `parse_sprite_toml` to find the blocks) adds the header line,
  replaces the magenta glyph with `█` inside the pixel blocks and in its `[colors]` key, adds
  `[colors."█"]` where the palette has no key entry; a translucent magenta entry is left as it is
  (version 2 does not reserve magenta, decision 49). Before the bump the key is written as version 1
  writes it, (255, 0, 255) with no alpha; the bump ([Sprite clean-up](2026-11-25-sprite-cleanup.md)
  Task 5b) rewrites it as (255, 0, 255, 0), and its measured hitbox changes are approved by the
  owner first (2.6b); the conversion **proves itself**: it loads the file before and
  after through `SpriteFactory.load_sprite` and requires every frame's stored pixels equal,
  refusing to write otherwise. No file uses `█` for a
  non-magenta color (the survey), so the replacement cannot collide.
- **Generated sprites at their generators:** the Zombies art build and the owl and forest builds
  writing `█`, the key entry and the header, regenerated with the byte-for-byte tests passing.
- **The legacy fixtures:** the existing list, `tests/legacy_sprite_fixtures.py`, gains the QuickLook
  row-rule fixtures and the cases still missing (no header, CRLF, ragged rows, a version 0 file with
  a glyph missing from `[colors]`, an opaque `█` without alpha, a translucent magenta entry), each
  path with a predicate for the old-style case it exhibits; a test fails if a listed file is missing
  or no longer exhibits its case. The engine's legacy behavior is tested only through them.
- **What changes visibly** (round 2 M11, so a reviewer knows what to expect): no pixel, hitbox or
  sprite id changes in Task 0 (the conversion proves equal stored pixels; the key stays
  (255, 0, 255) until the bump; replay frame digests are of rendered frames, `replay/audit.py`).
  The bump (clean-up Task 5b) then changes the default hitboxes of untagged sprites and draws
  `colors.toml`'s `B`, each measured and approved first (2.6b). What does change in Task 0: text
  digests (the compile cache's keys) and the AI's examples, since Bitmappy's library feeds the AI
  training examples (`training_library.py`; `utils.py:11`): the prompt's examples now show `█` and a
  header.
- **Tests:** the check fails on the files above before the conversion and passes after; the
  conversion command refuses a file whose stored pixels would change; the legacy list test, with
  its predicates.
- **Acceptance:** both checks (the done one and this one) pass over every sprite file but the listed
  legacy fixtures, and stay as the invariant.

### Task 0a: the `.gg.toml` rename (with Task 0's conversion; decision 47)

- **Order:** with Task 0, before the version bump: the rename and the format conversion land in
  one reviewed series, the rename first, as its own commit (a rename the diff tool follows), so the
  conversion's diffs read cleanly afterward.
- **Files:** the 183 sprite files (`git mv`, generators writing the new names), every reference
  listed in 2.11, `sprite_stem` and its users, Bitmappy's dialogs, filters and suffix handling, the
  AI path, the QuickLook extension's companion support, the docs.
- **Measure first:** every golden replay and trace before and after (none names a file, so none
  should change).
- **Tests:** every actual sprite is named `*.gg.toml` (the new repository check, seen failing
  first); an old `ember.toml` legacy fixture loads; `sprite_stem` strips both forms; Bitmappy's
  save-as of `ember.gg.toml` writes `ember2.gg.toml`, not `ember2.gg.gg.toml` or `ember2.toml`, and
  carries companions; the generators' regeneration tests pass under the new names.
- **Acceptance:** the suite and every check pass with no actual sprite left under an old name.

### Task 0b: integer animation timing and per-tick records (audit C3; before anything reads heat by frame)

The owner agreed (decisions 22, 33-35); refined by audit rounds 2-7. Independent of the format;
early, so the physics never meets the dropping timer.

- **Files:** `src/glitchygames/clock.py` (the one served-time rule, floor, shared with the physics
  plan's tick counter, decision 36); `src/glitchygames/sprites/animated.py`: each sprite's
  integer-microsecond count (cumulative `dt`s, floor) that times its frames; every frame interval
  converted once at load to integer microseconds; `AnimationAnchor` set by `play`, `stop`,
  `set_frame` and `set_animation` at the start of the scene tick the call falls in, and re-anchored by
  an interval edit; `frame_showing_at(*, animation, anchor, elapsed_microseconds) -> int`, the walk
  (looping modulo the cycle, one-shots clamped), which `update` calls, so a spike passes every frame in
  order; the logic entry point (proposal `advance_logic(*, dt, ticks)`) that writes the per-tick
  records for the scene ticks it is given; `src/glitchygames/scenes/scene.py`: the engine's logic-phase
  advance of every sprite whose frames carry gameplay data (decision 34), before the environment step,
  and the render-phase advance skipping them; its tests. The physics plan's environment step, when
  built, reads the records (4.7 item 4).
- **Measure first:** every golden replay and golden trace (`glitchygames verify`,
  `tests/world/test_golden_traces.py`) run with the fix before it lands; any divergence goes to the
  owner, with which goldens and which frames, before anything is re-recorded.
- **Tests:** the timing: a 0.2 s frame served as 0.15 + 0.15 is past its boundary at 0.30 with 0.10
  into the next frame; a 1.0 s `dt` spike over 0.2 s frames passes five frames in order, each frame's
  side effects firing once; frame intervals are integers after load; `frame_showing_at` agrees with
  `update` over a long random sequence of `dt` values (a property test, a fresh seed plus every saved
  failing seed); loops and one-shot animations end where they did. The records: per-frame tick
  sequences at exact 30, 60, 120 and 144 Hz, and jittered served times at variable refresh, give
  each tick the same record (R7-C1); a frame running two ticks writes two; frame skipping: a 100 ms
  served `dt` over 25 ms frames records the right frame at each of the 6 ticks and draws only the
  last, identical to the same time in small steps; a skipped update writes nothing and resumes in
  place; `pause()` writes nothing; a render-phase art sprite writes nothing; a sprite with
  `[physics.heat]` is advanced in the logic phase without the game asking; a mid-tick spawn at 60
  and 120 frames a second gives the same records; `play`, `stop`, `set_frame` and `set_animation`
  anchor on the call's tick start; the corrected known-limit example (34,000 µs, ticks 2, 3 and 4 at
  120, 60 and 30) is a test marked as the known limit; a scene-less sprite (Bitmappy's preview)
  animates and writes nothing; an interval edit keeps the frame showing.
- **Acceptance:** every golden replay and trace matches, or each difference is explained and the
  owner has decided it.

### Task 0d: hitboxes from the per-tick records (R7-I5)

"Gameplay (heat, hitboxes)" reads the records (decision 33), so collision must too.

- **Files:** `src/glitchygames/sprites/animated.py` and `collision/` (the default hitbox and TOML
  hitboxes read the frame of the latest record for a sprite advanced in the logic phase, and the
  drawn frame is that same frame, so the pose rule holds: drawn pose and hitbox agree);
  `set_frame`, `play`, `set_animation` and `stop` called after the update in the same frame rewrite
  the current tick's record (Zombies' kid, `kid.py:456-458`).
- **Measure first:** every golden replay and trace before landing; divergences to the owner.
- **Tests:** the drawn frame equals the latest record; a `set_frame(0)` after the update rewrites
  the current tick's record and the hitbox follows; at 30, 60 and 120 frames a second a
  logic-phase sprite's hitbox per tick is identical; a render-phase art sprite's hitbox is
  unchanged from today.
- **Acceptance:** the goldens match, or each difference is explained and decided by the owner.

### Task 0c: today's hitbox baseline (built by Sprite clean-up Task 5b, step 1; audit round 4, R4-I3)

A conservation test must compare a new loader with **today's** engine, never two runs of the new
loader (which would agree on any shared mistake). The baseline is recorded by
[Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b, step 1, before the bump changes anything:
`scripts/record_sprite_hitbox_baseline.py` (proposal) and its committed output,
`tests/fixtures/sprite_hitbox_baseline.json`, holding for every real sprite file and frame the
default hitbox, whether the file declares one, and the frame image's digest over black and over
white. The bump's hitbox changes are the approved list beside it (decision 49). This plan's Task 1
compares against both: light data changes no frame image and no hitbox. The manifest is
regenerated only deliberately (a sprite whose art changes regenerates its rows, in the same
reviewed commit).

### Task 1: the types, parsing and the writers for light data in version 2 (two steps, each green)

**What is already there** (after [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b):
`CURRENT_SPRITE_FORMAT_VERSION = 2`; every writer (the engine's, Bitmappy's PNG import and AI
writers, routed through the shared writer) writes the version 2 header, `[colors."█"]` with
`alpha = 0` and both color keys, and resolves every pixel by its exact RGBA; transparency is by
alpha only; every actual sprite is a version 2 file with no light data. Version 2 is not released
yet, so this task widens what a version 2 file may hold, with no second bump.

**The order, and why** (audit round 4, R4-I5; the controller's ruling). A light-data rule must never
meet a writer that cannot write the data, or a save would drop what the load read. So:

1. **Step 1a, reading light data:** the types, the `Palette` with properties, `palette_problems`
   by declared version (decisions 29 and 2.7), the depth grids and references, `[lighting]` and
   `[physics]`. A file carrying light data is accepted only in tests until step 1b.
2. **Step 1b, writing light data:** the engine writer writes `depth`, `depth_from`, `[lighting]`
   and `[physics]` from the `Palette` and the frames; Bitmappy's writers already go through it
   (clean-up Task 5b); the AI path learns the new tables. Every writer's output with light data
   loads back unchanged.

- **Files:** `src/glitchygames/sprites/material_data.py` (new: the enums, `Palette`,
  `palette_problems`, `transparent_glyphs`, the grid and reference rules), `constants.py` (the moved
  glyph), `animated.py` (import; reading depth and properties, and the writer's light data, step
  1b), `sprite_toml.py` (the light-data keys in version 2 and the reserved tables, 2.8),
  `sprite_file_schema.py` (string-typed fields; `validate_sprite_file` calls `palette_problems`);
  `sprite_generator.py`'s prompt, `validate_ai_response` and the last-attempt fallback (the AI path,
  below); tests `tests/sprites/test_sprite_material_data.py` (new: a distinct subject),
  `test_sprite_toml.py`, `test_sprite_file_schema.py`. The key, transparency by alpha, the color
  keys, the version assertions of 6.5 and the rewrite of every actual sprite file are clean-up
  Task 5b's, already done.
- **Conservation against the baseline** (Task 0c): every real sprite file loads with the frame
  images and default hitboxes the baseline and its approved list record; light data changes
  neither.
- **The other tables** (2.8): a legacy fixture with `[alpha]` loads, the upgrade drops the table
  and reports it, and a forward save writes no `[alpha]`; a file with `[swatches]`, hitbox tables
  and `[[transition]]` saves back with them unchanged; a version 1 file with a game's own `[ramps]`
  is refused at the upgrade, naming it; a version 2 file with `[palettes]` is refused ("a reserved
  table this engine does not read yet"); `[physics]` with a key other than `heat` or `radiation` is refused.
- **Exact-RGBA saving** (R4-I4; the controller's ruling): a constructed fixture with per-pixel
  alpha, including a non-key alpha-0 entry (`.` = (0, 0, 0, 0)) and translucent colors: edit one
  pixel of a frame, save, reload: every other pixel, the frame image, the stored pixels and the
  default hitbox are identical, and `.` is still `.`; the same edit-one-pixel round trip over every
  real sprite file; only an exact key match is written `█`.
- **Tests (behaviors):** each enum converts to its string and back and to its level and back
  (each `from_...` picks the nearest, refuses out of range; `Heat.from_centikelvin` never returns
  `ambient`, and `Heat.ABSOLUTE_ZERO.centikelvin == 0`; `Heat.ROOM.level == 8`, `Heat.AMBIENT.level
  == 0`, `Radiation.INTENSE.level == 11`, and both 16-entry level tables have exactly 16 entries; `Shininess.from_exponent(exponent=30)` is
  `glossy`); a `Palette` with duplicate colors cannot be built, and no
  entry may take the key's color, (255, 0, 255, 0); the rules follow the **declared** version (round 2 N1): a
  declared version 2 file with duplicates or a stray glyph is refused, while a version 1 legacy
  fixture with duplicates and a version 0 one with a stray glyph both load through
  `SpriteFactory.load_sprite` (the second glyph nudged one shade with a warning, and the stray glyph
  repaired to transparent, each reported), and saving them writes the nudged shade (reported,
  nothing merged) or the key (the stray glyph); erasing a pixel, padding a ragged row and a blank
  new frame are all in sync; colors normalize (an RGB frame and an `alpha = 255` entry compare
  equal; a property row on an alpha-0 glyph is refused); a version 1 document's game's own
  `[lighting]` table is refused at the upgrade; a version 3 header is refused
  with "update glitchygames"; every refusal of 2.7 reads as written, loaded through
  `SpriteFactory.load_sprite` (one parametrized test per table, plus every good file of section 2
  accepted); written defaults and empty tables load with a recorded repair; `depth_from` resolves by
  load order, tested with shuffled `frame_index` values and an empty frame table (audit I4); a
  reference to a later frame's grid and two identical full grids both load to the same resolved
  grids; `transparent_glyphs` matches the drawn surface's opacity over every shipped file and the
  planted fixtures (I10); the module files import no pygame (loaded by path); no assert names a
  literal sprite format version (the scan scoped to sprite headers, M7); after step 1b, each
  writer's output with light data (engine save, PNG import, the AI writers) loads back unchanged.
- **The AI path** (round 2 N5, round 4 R4-I2), in step 1b. Clean-up Task 5b already routes every
  AI reply through the one loader and writer (the owner, 2026-11-25); every load repairs and
  reports (liberal in what we accept, conservative in what we send; the owner's 2026-10-30 rule
  for the last attempt included), and the AI's own repair layer goes. This step adds two repairs
  to the loader, so they serve every caller, never
  the AI alone: duplicates nudged apart one shade (the second glyph in file order), and each stray
  glyph added as an entry with a placeholder color (a free shade of mid-gray, unique in the
  palette, named in the repair report). The loader's refusal messages for both ("two glyphs share
  a color", "glyph q has no color") are what a retry quotes, so a retry is asked first; the prompt
  learns the light-data tables. Tests: a last attempt with duplicates and
  one with a stray glyph, each repaired and loaded in Bitmappy and through the console's `/sprite`
  spawn as a valid version 2 sprite, the repairs reported.
- **Acceptance:** after each step the whole suite is green; every example file in section 2 loads;
  every row of 2.7 is refused with its text; the conservation test against the baseline is green.

### Task 2: writing, with round-trip conservation

- **Files:** `sprite_toml.py` (sections, `split_sprite_text` dropping emptied tables),
  `animated.py` (`to_text` writing the `Palette`), `sprite_text.py`, `bitmappy_sprite.py` (keeps
  and writes back what it loaded), `scripts/audit_hitboxes.py` (inserts after the last block),
  `testing/sprite_files.py` (the twins, the conservation check comparing resolved grids and
  normalizing defaults, new fixtures); tests in their existing files.
- **Tests:** every property and grid survives every writer (section 9 invariant 1); edit one pixel
  of a frame, save, load: every other pixel keeps its entry and properties (audit C1); grids that
  match are written once with `depth_from` on the rest, in load order; a split frame carries its
  resolved grid and its entries' properties, and an emptied property table is dropped; written
  defaults never appear; a palette with duplicate colors is refused at save with the nudge named;
  `BitmappySprite` keeps alpha (done 2026-11-25: it saves through `AnimatedSprite.save`, its old
  writer removed; the regression tests in `test_sprite_bitmappy.py`); the hitbox
  audit's insertion leaves a frame with depth loadable.
- **Acceptance:** load-save-load is a fixed point (resolved grids, normalized defaults) for every
  section 2 example through every writer.

### Task 3: loading and sharing

- **Files:** `frame.py` (the grid slot), `compiled_sprites.py` (`Palette`, `LightingMode`),
  `animated.py` (load, compile, static conversion, the lazy reconciliation, `frame_and_look`);
  `tests/sprites/test_animated_sprite.py`, the frame's existing test file.
- **Tests:** a loaded frame holds its grid; frames with `depth_from` share one grid object;
  sixteen sprites of one file share one `Palette` (TestSharedFrames' conservation); after
  `set_pixel_data` or an in-place pixel write the grid read by lighting and saves is reconciled
  (newly visible cells by the neighbor rule, half to even; newly transparent `.`); a static sprite's
  depth lands on its frame.
- **Acceptance:** the shared-frames conservation test passes with the new fields listed.

### Task 4: lighting consumes file depth and palette properties, with cache keys

- **Files:** `src/glitchygames/lighting/pipeline.py` (shape source, keys), `materials.py`
  (per-pixel maps through the color-to-entry lookup; glow as a fraction; unlisted entries take the
  resolved parameters; merge with `set_emissive`), `model.py` (the glow blend; shininess under
  `specular_enabled`), `scene.py` (the file's `mode`, `include` as an explicit yes,
  `follow_policy`), `animated.py` (`frame_and_look` with the fingerprints and `depth_scale`; the
  surface cache keyed by content fingerprint), the docstrings of `materials.py` and `ambient.py`;
  **the `--lighting-highlights` option** (R3-m9): its registration with the engine's options,
  `replay/driver.py`'s `REPLAY_LOCAL_OPTIONS`, and its entry in
  `docs/architecture/argument_system.md` (the new-options rule); `tests/lighting/` in the existing
  files.
- **Tests:** a frame with a grid lights from it (a grid tilted left lights brighter from the left
  than its guessed shape would); editing only the showing frame's depth, one entry's glow, or the
  sprite's `depth_scale`, relights it at the next step (I6, R3-I3); two sprites with identical pixels
  and different `depth_scale` get different normals (no shared shape-cache entry); `blazing` gives today's emissive bytes and `none`/`matte`
  today's plain bytes; a `glossy` entry shows a highlight where n · h is near 1 and a `matte`
  neighbor does not, and none with `specular_enabled` off; an entry without shininess keeps a
  game's own specular layer (I7); each glow step lies between `none` and `blazing` and never below
  `g * albedo` in the dark; an `unlit` file is not lit under `all-animated`, is lit when included,
  and follows its file again after `follow_policy`; `test_the_layering_table` walks every row of
  4.3's table (round 2 N8), the `depth_scale` rows included; a grid lights identically at 16 levels
  whatever level count a test pretends (the pipeline sees only normalized depth); Byte's belly row
  (`2 4 6 8 A`) gives tilts of 63.4°, 45° and 26.6° at `depth_scale` 1.0, 0.5 and 0.25, and a file
  without `depth_scale` lights byte-identical to today (`strength` 1.0); an in-place pixel write through `write_pixels` relights and an edit to
  an entry's heat does not (two fingerprints, M2); a frame with no stored pixels lights with code
  glow only; **presentation only**: a stand-in game's recording is identical in state and events
  with `[lighting]` and the grids present and removed, and with `--lighting-highlights` on and off;
  a replay with `--lighting-highlights off` on a recording made with it on plays back unchanged
  (the option is in `REPLAY_LOCAL_OPTIONS`) (section 9 invariant 4).
- **Acceptance:** the worked example (section 4.6) run on a file carrying the rounded grid gives
  (154, 154, 55) through `light_frame`, and the version 1 file gives (160, 160, 57).

### Task 5: Bitmappy

- **Files:** the frame holders of 6.6, `history/operations.py`, the save paths of 6.2; **the
  palette model in Bitmappy** (it has none today, round 2 N4): the sprite's `Palette` as swatches,
  painting by entry, the sliders editing the active entry or adding one, the near-a-property-entry
  warning, each entry's glow, shininess and heat shown and edited; the eight in-place pixel writers
  routed through `SpriteFrame.write_pixels`; the AI export keeping alpha and refusing past 64
  colors; a lit preview pane (lighting the
  current frame under a default sun: Bitmappy has none today, audit I6); a depth view (showing
  and painting levels 0-F) and two commands, "freeze the guessed shape" (reporting clipping, M12)
  and "clear depth"; the in-place pixel writers listed for the source scan;
  `docs/architecture/bitmappy.md`; tests in `src/apps/bitmappy/tests/`.
- **Tests:** each transition of 5d: paint keeps or derives a level, erase writes `█`, flood fill,
  resize, paste with and without depth, add, duplicate, delete and its undo, undo and redo of
  each, rename then save, reorder then save; painting an existing color paints its entry and a new
  color adds one (no duplicate can arise); a color one shade off an entry with heat adds its entry
  with the warning; recoloring an entry onto another's color is refused, to the key drops its
  properties; the AI export keeps alpha and refuses a 65-color frame; after each, the grid matches
  its pixels, the sprite and palette are in sync, the frame's content fingerprint changed exactly
  when its pixels did, and a save-and-load round trip keeps it.
- **Acceptance:** a Bitmappy session that edits Byte's frames and palette and saves writes a file
  that loads with the same grids and properties.

### Task 6: the art generators write depth and properties (the owls, then the forest)

- **Files:** `src/demos/mascot-demo-art/src/mascot_demo_art/owl_sprite.py` and each owl's
  generator (the geometry its shading already uses: each owl picks a shade from a Lambert term of
  its own surface, `.ledger/triage-tools/owl-shading/report.md` section 2, so the surface is there
  to write as depth, scaled to fit 0-F; note that a scaled-to-fit grid will not light like the
  dome guess); the `dome` as the guessed shape for any owl without geometry (the owner's decision
  7); `forest/build.py` and its pieces (trunks as cylinders, stones as domes, the firefly's entries
  `blazing`); the demo (`firefly.py`, `game.py`: the glow copy and `set_emissive` go); the
  regeneration and forest tests.
- **Order:** with the owls' unshaded re-export (sub-plan 3's next part, staged as the owl report's
  section 4): the pilots Kelvin, Byte and Ogham first, then the rest in that order; then the forest.
- **Tests:** every generator regenerates its committed file exactly (now with grids and
  properties); every grid matches its pixels; the firefly's lit pixels are unchanged by moving its
  glow from code to its file; the demo's recording is identical with `[lighting]` and the grids
  present and removed.
- **Acceptance:** the demo runs with every owl lit from its own grid, and the forest's tests pass
  unchanged except where the art itself changed, each such change reviewed.

### Task 6b: heat sources on the physics grid (after the physics plan's cell grid)

- **When:** with the physics plan's sub-plan 2 (the cell grid) and its sources operator, after
  Task 0b (per-tick records, decision 33). Tasks 1-3 have already
  parsed, kept and round-tripped `[physics.heat]`, so the data waits in the files.
- **Files:** the physics package's `heat_pixels` and source operator (the physics plan's files),
  reading each sprite's per-tick record (4.7 item 4); the art (Kelvin `absolute-zero`, Nixie's eyes
  `scorching`, Cinder's embers, the Zombies TVs later); the physics plan's tests.
- **Tests:** a heat entry's pixels become sources exactly where they are drawn, frame by frame (a
  blink frame has none; a mirrored sprite's are mirrored about the frame's width; a `frame_anchor`
  sprite whose frames differ in size places each frame's sources by its `draw_offset`, I8);
  positions convert to the physics plan's fixed point (1/256 of a world pixel) by its shared rule;
  the area-weighted integer split sums exactly to each pixel's total at the default 4-pixel cells, at
  1-pixel and at half-pixel cells (`PHYSICS_CELL_SIZE`, `--physics-cell-size`); a 6x sprite at
  offset 3 has a pixel touching 9 cells (N9); the heat sources change only at a scheduled frame
  change, an edit or a palette swap (decision 26); a `scorching` source heats its cells and a
  `frigid` one cools them, the grid's total changing by exactly the sources' fluxes (boundary
  fluxes, M7); heat sources are identical with lighting on, off and with the sprite unlit; the
  per-frame tick sequences at 30, 60, 120 and 144 Hz give the same `heat_pixels` per tick; Nixie's
  blink, with no game code asking, removes the eyes' heat at the right tick (decision 34); a static
  hot sprite is a source from its first tick; a replay of a scene with a blinking hot sprite matches
  its recording.
- **Acceptance:** Kelvin's fog, the physics plan's first example, forms from his file's
  `absolute-zero` with no heat declared in code.

### Task 6c: radiation sources on the physics grid (owner, 2026-11-26; with the physics plan's sub-plan 2)

- **When:** with the physics plan's sub-plan 2 (the cell grid), where radiation is the first
  instant field; Tasks 1-3 have already parsed, kept and round-tripped `[physics.radiation]`
  (2.2c). It may land before Task 6b, since the instant field needs no materials.
- **Files:** `material_data.py` (`Radiation`, `RADIATION_LEVEL_STRENGTH`); the physics package's
  `radiation_pixels`, beside `heat_pixels` and sharing its per-tick frame and area-weighted write
  code (one path for both, never a copy); the forest's glowing-ore stone (its generator writes
  `[physics.radiation]`).
- **Tests (behaviors):** a radiation entry's pixels become sources exactly where they are drawn,
  frame by frame, by the same rules and the same cases as Task 6b's heat (blink, mirror,
  `frame_anchor`, cell sizes); `heat_pixels` and `radiation_pixels` agree on positions for one
  sprite carrying both; the sources change only at a scheduled frame change, an edit or a palette
  swap; radiation sources are identical with lighting on, off and unlit; a `lethal` stone's
  sources are 128 times a `trace` stone's; a replay of the ore scene matches its recording.
- **Acceptance:** the ore stone's field shows in the gradient-map debug view (Task 8b) from its
  file alone, with no radiation declared in code.

### Task 7: the remaining consumers

- **Files:** the Bitmappy AI paths' light and heat data (their version 2 key and header came in
  Task 1b; here they carry `depth`, `[lighting]` and `[physics]`); the services' version checks; the
  readers the audit added (M13), run on a version 2 file; the spritesheet design's line.
- **Tests:** each writer's conservation case; the services' version tests against the constant;
  each reader runs on a file with every new key.
- **Acceptance:** `test_every_module_that_writes_sprite_text_is_in_the_conservation_list` passes
  with no exception list.

### Task 8: docs

- **Files:** `docs/glitchygames/sprites/light-data.md` (drop "planned, not built yet"; check every
  example against the built code), `docs/glitchygames/sprites/index.md` (the versions section: 2),
  `ANIMATION_README.md` (the format reference, fixing :128-129), `docs/architecture/bitmappy.md`,
  `LOADER_README.md`, `src/glitchygames/ai/README.md`, `docs/specs/2026-10-29-sprite-quicklook-design.md`
  (a note), `CLAUDE.md`'s sprite-file line (version 2, palettes with unique colors, light and heat
  data), `plans/future-work.md`.
- **Tests:** `nox -s lint-docs` (the strict build), `nox -s test-markdown`,
  `uv run python -m scripts.docs_claims` clean for the changed pages.
- **Acceptance:** the site page describes the built format with no "planned" marker, and every
  claim checker passes.

### Task 8b: gradient maps (the shared ramp table)

- **Files:** a committed ramp table (JSON of ramp stops: temperature and heat diverging around the
  air, depth over 16 levels, reserved ramps for pressure, charge and radiation), a pygame-free
  engine module reading it and drawing legends, the debug overlay's use of it (the Lighting panel's
  depth view; the physics plan's grid panels when built); its tests. Section 4.8.
- **Tests:** every quantity maps to its ramp and legend; heat is aggregated per cell by the same
  fixed-point, area-weighted function as the physics (4.7 item 2), at the scene's cell size or the
  engine default; depth shows 16 levels per pixel; the maps are drawn only in the overlay, never in
  a recorded frame.
- **Acceptance:** the debug overlay shows Byte's depth and Nixie's heat as legends and cells that
  match the engine's quantization.

### Task 9: QuickLook (last): keep working, and show the data (decision 24)

- **Files:** `src/quicklook/Sources/SpriteCore/` (the document, the header check, the panels, a
  Swift port of the light model and the heat aggregation), its tests, and fixtures shared with the
  engine (one fixture folder both test suites read, with the engine's expected pixels exported as
  data).
- **What it shows:** the header's version is checked: a file newer than QuickLook reads gets a
  best-effort preview with a "made by a newer GlitchyGames" notice (never a blank preview: audit
  M10). Panels appear only when their data is present: the stored frame (always); lit (a default
  upper-left light, the file's depth or the `dome` guess, glow and shininess, the engine's
  formulas); depth as a gradient map; heat as a gradient map aggregated into cells (Task 8b's
  table, read from the same JSON).
- **Tests:** version 2 preview parity (every shared fixture's stored panel equals today's preview);
  the newer-version notice; each panel present exactly when its data is; the cross-check: the Swift
  lit panel against the engine's lit pixels for every shared fixture within a stated tolerance
  (**proposal**: each channel within 1 step of 255, the difference rounding and float order can
  make; any larger difference fails), and the heat cells equal; the ramp colors equal the engine's
  for every stop.
- **Acceptance:** the Swift tests pass on the Mac; the preview of Byte's stored frame is unchanged,
  and its lit panel matches the engine within the tolerance.

### Task 10 (later): palette swaps

Recorded now so nothing reworks (decision 19); built when a game wants gear. **Its predecessor is
Drawing Fire's `[swatches]`** (2.8; config-format audit I5): swatch sets recolor named parts (a
helmet, a uniform) at run time, keeping each shade's brightness ratio to its base color, while
Task 10 swaps whole named palettes, index to index, properties included. Task 10 plans Drawing
Fire's move onto the shared swap, after which `[swatches]` becomes the engine's reserved table
(2.8). Named shared palettes
(`ice`, `fire`), each a `Palette` with colors and properties, kept in their own files; a sprite
swaps index to index: every pixel of entry `c` takes the new palette's entry `c`, color and
properties together. Before a swap the new palette must hold every index the sprite uses, with
unique colors (two checks, refused with the missing index or the duplicate named). Because frames
store colors, a swap is a per-sprite color remap (old entry color to new entry color, by index)
applied when the frame is drawn and when properties are looked up, cached by the pair of palette
fingerprints; the compile's frames stay shared. What Tasks 0-4 build that this needs: entries
addressed by index, colors unique per palette, properties per entry, the palette fingerprints in
every cache key.

---

## 9. Tests and invariants

1. **Round-trip conservation of every new field through every writer.** For each writer (the list
   of 6.2, held complete by a source scan) and each section 2 example: load, write, load again;
   the parsed document is equal (`check_save_keeps_the_parsed_document`, comparing resolved grids
   and with written defaults normalized, 2.3 and 2.7), every frame's resolved grid is equal, and
   every palette entry's properties are equal. And the edit property (audit C1): edit one pixel of a
   frame (by `set_pixel_data` and by each in-place path), save, load: every other pixel keeps its
   entry and properties. The property: **no writer and no edit loses light or heat data**. The
   conservation invariant over the whole class: the scan that fails when a module writes sprite
   text without being in the list.
2. **Old files byte-identical in behavior, but for the approved changes.** Frame images, stored
   pixels and default hitboxes are compared with **today's engine's** baseline, recorded before the
   bump (Task 0c, built by [Sprite clean-up](2026-11-25-sprite-cleanup.md) Task 5b step 1; audit
   round 4, R4-I3), never with a second run of the new loader. Every actual sprite, at its version
   1 form (read from a pinned commit, the last before the bump, by `git show`, since after it the
   version 1 forms exist only in history; round 2 M8; where history is not available, a dozen
   representative version 1 files kept as listed legacy fixtures stand in) and its version 2
   rewrite: the same frames over black and white, **each frame's default hitbox equal to the
   baseline or on the owner's approved list** (decision 49: untagged sprites fit their visible
   pixels), `colors.toml`'s frame 4 the one approved drawing change, the same unlit images, and,
   lit under the forest's light at every throb level, byte-identical lit frames. The property:
   **no light data means today's lighting, and only approved collision changes**.
3. **The cache key covers depth, palette properties and per-sprite lighting values.** For a frame:
   changing only its grid, only one entry's glow, only one entry's shininess, or only the sprite's
   `depth_scale` (R3-I3) changes its lit frame, its key and its
   `frame_and_look` (so the showing sprite relights); restoring it restores all three. The property:
   **equal keys, equal pixels; different data, different keys**. The invariant over the class: a
   test that builds each lighting input field by field and checks the key changes with each (a new
   input that is not in the key fails it).
4. **Presentation only.** A scripted session of the Mascot demo (and a stand-in game) recorded
   with `[lighting]` and the grids present and with them stripped from every file, and with
   highlights on and off (decision 23): the recordings compare equal (ids, rects, visibility,
   events), only the drawn pixels differ. The property: **light data never reaches state**. Both
   branches of each presentation setting are tested.
5. **A grid always matches its pixels** when read, after every load, Bitmappy operation,
   `set_pixel_data` and in-place pixel write (the lazy reconciliation;
   `check_depth_matches_its_pixels` over every shipped file and at the end of every Bitmappy test
   of 5d; the source scan of in-place pixel writers).
6. **Heat is gameplay, and only file data.** The heat sources of every tick are identical with
   lighting on, off, excluded or unlit, and with every presentation option at each value; they
   change when, and only when, the palette's heat entries, the frame recorded for the tick, the
   sprite's world position, scale or mirror change. Invariant 4 therefore covers `[lighting]` and depth, and
   explicitly not `[physics]`: removing `[physics.heat]` is a gameplay change and a recording made
   with it is expected to differ.
7. **`[physics]` survives every writer,** as invariant 1 (the same parametrized test, the same
   writer list).
8. **Every palette is valid and every sprite in sync:** unique colors in every palette, every
   frame's colors within its palette, every actual sprite in the current format; over every sprite
   file but the listed legacy fixtures (Task 0's checks), and in memory before lighting, physics and
   every save.
9. **Each tick's gameplay frame depends only on the scene's tick, the anchor tick and the frame
   intervals** (Task 0b; R4-I1 to R7-I3; decisions 33-36): for a sprite advanced in the logic phase,
   the frame recorded for each scene tick is the frame showing at that tick's start; anchors sit on
   scene tick starts; the scene's tick count is the one clock (physics 3.7's counter). It is
   therefore the same at every frame rate whenever the anchors fall in the same tick, and a skipped
   or paused update changes nothing. Not guaranteed today: an anchor set by frame-granular game logic can fall one tick apart
   between rates (the known-limit test), until game logic runs on ticks (physics plan 3.7).
10. **One answer per combination** (round 2 N8): `test_the_layering_table` walks every row of 4.3's
    table; a new switch or value level must add its rows (the table is data the test reads).
11. **Caches follow content, not reads** (round 2 N3): a frame's content fingerprint changes exactly
    when its stored pixels change, by any path (`write_pixels`, `set_pixel_data`), and never on a
    read; a property test edits random pixels by each path and checks the fingerprint, the lookup
    and the lit frame against a fresh computation.
12. **The engine and QuickLook agree** (decision 24): the Swift lit panel matches the engine's pixels
    within the stated tolerance, and the heat cells and ramp colors exactly, on the shared fixtures.

---

## 10. Open questions for the owner

Each with a recommendation, the ones that change pixels or play first. Decided since the first
draft, and so no longer here: the palette model (decisions 12-20), the old style only in fixtures
(21), the animation timing (22), shininess as data with highlights switchable (23), the rewriting
of every actual sprite (21), QuickLook's panels (24), gradient maps (25), heat derived per frame
(26), the configurable cell size (27), the explicit key (28) and duplicates (29).

1. **The depth reach.** Normalized depth 1.0 reads as 15 pixels at `depth_scale` 1.0 (one level
   per pixel), so slopes run from 26.6° (one level over two pixels) to 82.4°, and a dome fits up to a
   sprite about 31 pixels across; the owls (to 50x48) are written scaled to fit, so their grids will
   not light like the dome guess unless their `depth_scale` makes up for it. **Recommendation:**
   15 pixels, with `depth_scale` (decision 31) as the per-sprite knob, and freeze reporting
   clipping; revisit if the owls look flattened.
2. **The glow formula.** A blend, `g * albedo + (1 - g) * reflected`, so `blazing` is today's
   `set_emissive` exactly; the physical alternative adds, `g * albedo + reflected`, brighter under
   light and clipping toward white sooner. (Below `blazing` the blend can still exceed the stored
   color under a strong light: audit M2.) **Recommendation:** the blend, for the byte-identical
   firefly; the additive form can be a later light model option.
3. **Written defaults and empty tables.** **Recommendation (reversed after the audit):** load them
   with a recorded repair, never write them, and refuse them only in the shipped-file checks; the
   engine already repairs and records ragged rows, and the conservation check already normalizes
   `alpha = 255`, so refusing a harmless `"none"` at load would only fail hand- and AI-written files.
4. **The file's `unlit` against the game's code.** **Recommendation:** the file is a layer below the
   code (the layering rule, 4.3): `exclude` and `include` win over it, `include` becomes an explicit
   yes under both policies, and `follow_policy` returns a sprite to the file's say.
5. **One glyph per line in `[lighting.*]` and `[physics.*]`** (the controller's recommendation,
   decision 3). **Recommendation:** confirm it.
6. **Editing a shared grid in Bitmappy.** Editing one frame's depth leaves frames that shared the
   grid as they were, with a command to apply a grid to every frame of the same silhouette.
   **Recommendation:** that; a live link between frames would make one paint stroke change frames
   not on screen.
7. **The shininess and glow tables** (4.3): first guesses. **Recommendation:** keep them in
   `material_data.py` as the one table, judged in the demo with the pilot owls.
8. **The heat table's temperatures** (section 3: 0, 200, 263, 283, the air, 310, 373, 600 K).
   **Recommendation:** start with these, tuned in the physics plan's Kelvin fog; files hold only
   names, so tuning never touches a file.
9. **The naming of the three declarations** (decision 10: "self-glow", "cast light", "gameplay
   light"; "cold" and "warm" as heat words): the controller's recommendation, pending the owner's
   final word. **Recommendation:** adopt them in code and docs as written.
10. **Do hidden sprites keep their heat?** **Recommendation:** yes, while in the physics world:
    being hidden is how a sprite is drawn, not whether it is hot (5e).
11. **Heat varying within one color** (the first draft's question 12, which relied on two glyphs of
    one color: impossible now, decision 13). **Recommendation:** use near-identical shades, one
    shade apart, each its own entry with its own heat (decision 18); indexed frames stay the
    recorded later path if a part ever needs true duplicates.
12. **QuickLook and a newer version** (Task 9). **Recommendation:** a best-effort preview with a
    "newer sprite format" note rather than a blank Finder preview.
13. **The highlights option's name and replay behavior** (decision 23). **Recommendation:**
    `--lighting-highlights {on,off}`, default on, in `REPLAY_LOCAL_OPTIONS` so a viewer chooses it in
    a replay (4.3), so a later `--lighting-quality` preset can group it.
14. **Nudging an old file's duplicate at load** (decision 29's note). **Recommendation:** at load,
    so two glyphs stay apart through edits; the alternative, at save only, loses the distinction for
    any frame edited before the save (pixels are colors).
15. **QuickLook's cross-check tolerance** (Task 9). **Recommendation:** each channel within 1 step
    of 255.
16. **The AI path's stray glyph** (Task 1): added as an entry with a placeholder mid-gray shade,
    named in the repair report. **Recommendation:** that, so the sprite stays visible and in sync;
    the alternative, transparent (today's repair), hides what the model drew.

---

### 10b. Open questions on cast light (decision 32), to be decided with the owner one at a time

The owner (2026-11-25): "Let's actually address each thing in turn deeply." None of these is
designed yet; each is decided on its own, in this order unless the owner picks another. The
controller's first defaults are listed as questions too, marked so.

1. **Glow versus the grid. Decided** (the owner, 2026-11-25: "Agree"): they stay **separate**, and
   decision 10 stands. `[lighting.glow]` per palette entry is how bright a pixel looks itself; the
   `light` grid is what a pixel casts. A firefly's body can glow without lighting anything, and a
   lamp's bulb can light the room without glowing.
2. **The companion file's form. Decided** (the owner, 2026-11-25: "No need for the companions
   section. The engine should be able to figure it all out. gg.lighting.toml and gg.physics.toml
   etc... so like ember.gg.physics.toml"): companions pair with their sprite by name,
   `<stem>.gg.<kind>.toml`, discovered by the engine, listed nowhere (2.10; decision 46); the main
   file is `<stem>.gg.toml` (decision 47, 2.11).
3. **How a grid becomes sources. Decided** (the owner, 2026-11-25, after trying the forest's three
   light-combine modes, #346 ("three ways their lit pixels combine"), `--light-combine`, key C: "patch looks the best for this
   scene"). The default is `per-patch`: each 4-connected lit patch is one light, as bright as its
   highest glyph, at its brightness-weighted center. `per-pixel` and `patch-average` stay as
   switchable options (the owner kept them in the forest demo). Measured there: per-pixel made 16
   lights against per-patch's 4, about 2.2 to 2.6 times the lighting step's time. Still open within
   it: how the sources join the quantized light key (question 8).
4. **Falloff and type. Decided** (the owner, 2026-11-25: "I want to support B natively"): a cast
   light's falloff `radius` and its light `type` are set **per palette entry**, the same shape as
   glow (`[lighting.light_type]`, `[lighting.light_radius]`; 2.9a). Its overlap with question 7 on
   throbbing (R6-m5) is settled there: both throbs are supported (2.9b), and a type's flicker is the
   type's own presentation on top.
5. **Scene settings and ambient. Decided** (the owner, 2026-11-25: "Agree"). The scene's ambient
   and `brightness_scale` live in the scene's code (`LightSet`) for now. A scene or map file (for
   example a `[lighting.ambient]` table in the tilemap plan's map file kind) comes when the engine
   gets map or scene files, so a level's lighting ships with its map (future work, recorded in
   `plans/future-work.md`). Today's per-sprite `set_ambient` stays as it is: presentation, in code.
6. **Gameplay light from the grid. Decided** (the owner, 2026-11-25: "I want the colors to be
   accounted for but I'm ok building it as you suggested with color coming in later"). Gameplay
   light reads the `light` grid at each tick as integers: each glyph level times one shared integer
   bell table (the same table drawing reads as floats, so the two cannot drift; the lighting plan's
   5.3b "presentation curve, gameplay table"). It ignores presentation: the pulse (2.9b), a type's
   color and flicker, and the cast-light switch; a change the game's logic makes is gameplay. Built
   brightness-only first, with the per-cell data shaped so color is added later without rework: the
   color is the emitting palette entry's RGB (exact file data, so deterministic), mixed per channel
   in integers. A light type's tint never enters gameplay color.
7. **Animation. Decided** (the owner, 2026-11-25: "Let's add both and allow switching between them
   in the forest demo"). Both throbs are supported natively (2.9b): (A) throb by frames, each frame's
   own `light` grid or `light_from` (later key frames, 2.9d), what is painted is the light; (B) throb
   by the engine's presentation effect `light.effect.pulse(...)` over one grid (decision 43). The forest demo's switch between them is a controller task.
   Still open within it: mirrored sprites and frames of different sizes (they follow the frame as
   the grid's task builds it).
8. **Caching.** How derived sources and lit frames are keyed and reused as a sprite moves and its
   grid changes.
9. **Authoring.** Bitmappy (painting a light grid, a preview) and QuickLook (a light panel).
10. **Versioning.** Whether `light` and `light_from` join version 2 or a later version, the reserved
    names, the layering truth table, and the tests (grid size equals frame size, `light_from`
    resolves, a moving sprite's light moves with it, identical recordings with cast light off).
11. **Code-attached lights alongside the grid?** Today the forest's firefly light is built in the
    scene, in code (a `PointLight` placed at the firefly's body); the lighting plan's 5.4 planned
    lights attached to sprites in code. Do code-attached sprite lights remain beside the grid, and if
    so how the two combine (R6-I1; not decided).
12. **`0` versus `█` in a grid.** Answered **(owner, 2026-11-25)**: `█` never appears in a grid.
    A light grid's `0` casts nothing and `.` marks a transparent pixel, as in the depth grid (2.1,
    2.9); one glyph per meaning (R6-m4).

## 11. The audits: what was done with each finding

### 11a. Audit round 1 (2026-11-24)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-1.txt` (3 Critical, 10 Important,
15 Minor). Every finding is addressed in the body; this table says where.

| # | Finding | Done |
|---|---|---|
| C1 | Two glyphs of one color lose their distinct properties after an edit | fixed by the owner's palette model (decisions 12-18): colors unique per palette, properties per entry, a pixel's entry recovered from its color; the edit property test (section 9 invariant 1); risk 1 and 4 |
| C2 | Glyph rows and heat pixels go stale; in-place pixel writes bypass the hooks | fixed: no glyph rows kept (section 3); heat pixels and property lookups derived from colors, cached by fingerprint; grids reconciled lazily; a source scan of in-place writers (5d); the eight writers listed (6.6) |
| C3 | Heat depends on the frame rate; wrong citation | fixed by decision 22 (owner agreed): Task 0b's integer timer and `frame_showing_at`, goldens measured first; the citation corrected (4.7 item 4) |
| I1 | The bump turns the regeneration tests red mid-stack | fixed: every actual sprite rewritten in the bump's commit (2.6, Task 1); Tasks 1-3 pushed together; order note in section 8 |
| I2 | Where the rules run; pydantic's messages first | fixed: `palette_problems` called by `validate_sprite_file` and the writer; string-typed schema fields (2.7, section 3) |
| I3 | Accepted forms that are not fixed points | fixed: the conservation check compares resolved grids; chains refused (2.3) |
| I4 | "Frame N" ambiguous | fixed: load order, `frame_tables_in_load_order`, empty frames counted; the shuffled-index test (2.3, Task 1) |
| I5 | Missed writers and readers | fixed: `BitmappySprite` keeps and writes back what it loaded; `scripts/audit_hitboxes.py`; `split_sprite_text` drops emptied tables; recolor-to-key and entry deletion rules (2.7, 5d); `_parse_toml_with_regex` listed (6.2) |
| I6 | Editing data does not relight; Bitmappy has no lit preview | fixed: `frame_and_look` gains the fingerprints (5c); the lit preview in Task 5 |
| I7 | Shininess overriding the game's specular; 5.8b calls highlights presentation | fixed by decision 23: unlisted entries take the resolved parameters; highlights obey `specular_enabled`, its own option, both branches and the recordings test (4.3, section 9) |
| I8 | Heat placement underspecified; wrong arithmetic | fixed: `sprite_world_top_left` for both spaces, the mirror axis, the integer area split (1/16 of a cell at 1x) (4.7 item 2); the `frame_anchor` test (Task 6b) |
| I9 | Missed version assertions; the scan's design | fixed: the ten added (6.5); the scan reads `assert` statements only (risk 6) |
| I10 | "Transparent" as one shared rule | fixed: `transparent_glyphs` and the drawn-surface invariant test (section 3, 6.1) |
| M1 | A game's own `[lighting]`/`[physics]` in a v1 file; v2 keys in a v1 file | fixed: both refused, naming the table or key (2.7, 6.1) |
| M2 | "Never lit past its own color" false below `blazing` | fixed: the reason restated (4.3 item 7, question 2) |
| M3 | Inconsistent layering | fixed: one rule, "the most specific statement wins; at the same specificity, code beats the file" (4.3) |
| M4 | The rounding of `adjusted_depth` | fixed: half to even (section 3) |
| M5 | `glyph_rows` duplicates `loaded_pixel_rows`; physics reading a "Light" model | fixed: no glyph rows; one `Palette`, two read paths (section 3) |
| M6 | `copy_sprite_metadata_from` and physics data | fixed: copies the whole `Palette` (6.2) |
| M7 | Sources break "fluxes that conserve" | fixed: sources counted as boundary fluxes (4.7 item 3, Task 6b) |
| M8 | A `warm` glyph is a sink in hotter air | fixed: said in 4.7 and on the page |
| M9 | Glyph keys that need quoting | fixed: 2.2b and the page |
| M10 | QuickLook refusing shows nothing | fixed as a proposal: best-effort preview with a note (Task 9, question 12) |
| M11 | No way back to "neither"; the no-frame state; "physics world" undefined | fixed: `follow_policy`, the `Skipped` state (5a); the physics world defined (4.7) |
| M12 | Freeze bands and clips | fixed: freeze reports clipping (5d, Task 5) |
| M13 | Readers missing from the map | fixed: listed check-only, each run on a version 2 file (6.6, Task 7) |
| M14 | Do palette key repairs forbid depth? | fixed: no; only row repairs do (2.7) |
| M15 | The pygame-blocked test must load files by path | fixed: said in section 3 and risk 7 |
| Q1-Q4, Q12 | The audit's notes on the open questions | Q3 reversed (repair at load); Q12 replaced by question 11 (shades); Q2's reason fixed; Q1 and Q4 kept with the audit's additions |

### 11b. Audit round 2 (2026-11-24)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-2.txt`: round 1's 28 judged 21
FIXED and 7 PARTLY; 20 new findings (0 Critical, 9 Important, 11 Minor) and one engine bug. The
controller's rulings and the owner's decisions 24-29 are applied in the body; this table says where.

**Round 1's PARTLY items:**

| # | Round 2 said | Done |
|---|---|---|
| C2 | the fingerprint of an own frame was unspecified and stale | the content fingerprint, refreshed by `write_pixels` on every write, never per read (section 3, 5c, 5d); invariant 11 |
| C3 | the timing design was not yet rate-independent | N7 below (4.7 item 4, Task 0b) |
| I2, M1 | validation saw every file as version 2 | N1 below: the declared version travels with the document (2.7) |
| I8 | wrong citation, wrong cell count | N9 below (4.7 item 2) |
| I10 | the "transparent" rule did not match the drawn surface; no hard-case fixtures | the rule corrected (the key exactly (255, 0, 255, 0), magenta reserved at any alpha, alpha 0 transparent: 2.6b), planted fixtures in the invariant test (section 3) |
| M3 | the layering rule gave wrong answers | N8 below (4.3) |

**New findings:**

| # | Finding | Done |
|---|---|---|
| N1 | Version-blind validation; a legacy file with duplicates could not form a Palette | the declared version travels out of band to `palette_problems` (2.7, section 3); old files load per decision 29 (warning, the second glyph nudged, nothing merged); tests in Task 1 |
| N2 | Ordinary magenta pixels "out of sync" | by the owner's decision 28 (explicit key, replacing the controller's implicit-key ruling): every version 2 palette declares `[colors."█"]`, the writer always writes it, Task 0 adds it to about 20 files, old files get it at upgrade; transparent pixels map to it (decision 16, 2.7, section 3) |
| N3 | Which colors the lookup reads; stale fingerprints | the stored pixels, normalized to RGBA; one setter refreshing the content fingerprint; RGB and RGBA comparison stated; frames with no stored pixels (section 3); invariant 11 |
| N4 | Bitmappy has no palette; AI export drops alpha and merges | Task 5 builds the palette model (painting by entry, new colors add entries, the near-property warning); the false "one palette" sentence removed; the export keeps alpha and refuses past 64 colors (5d) |
| N5 | The AI path's repaired outputs would fail to load | the last-attempt fallback repairs into a valid version 2 palette (duplicates nudged, stray glyphs added as placeholder entries), retry corrections first (Task 1; 6.6) |
| N6 | Task 0's load-and-save destroys fixtures and cannot convert `.` | the CRLF, ragged-row and row-rule fixtures become listed legacy fixtures; hand-made files converted by a reviewed text edit that proves equal pixels; the AI examples' change noted (Task 0) |
| N7 | Timing drift, one advance per call, no anchor, which clock | the cumulative served clock read as integer microseconds, a loop over passed frames, a per-sprite anchor reset by `play`, `stop`, `set_frame`, `set_animation`, re-anchored by interval edits; measure-goldens-first kept (4.7 item 4, Task 0b) |
| N8 | The layering rule's wrong answers | switches first, then values; the full table and its test (4.3, Task 4, invariant 10) |
| N9 | Heat placement: citation and cell count | the physics plan's fixed point (1/256 pixel), area-weighted integer writes, the configurable cell size (decision 27), up to 9 cells for a 6x pixel (4.7 item 2, Task 6b) |
| M1 | Stale "per-frame digest of glyphs" text | replaced by the palette's lighting fingerprint (4.4) |
| M2 | One fingerprint mixing heat and lighting | two: lighting (colors, glow, shininess) and physics (colors, heat) (section 3, 5c) |
| M3 | Normalization; translucent magenta; invisible heat sources | alpha 255 by default; magenta reserved for the key at any alpha (2.6b); properties refused on every transparent glyph (2.7) |
| M4 | The page's in-sync rule without the key | the page says the key is declared and transparent pixels are its entry |
| M5 | The source scan's list was short and mixed objects | the scan guards a sprite frame's stored pixels; canvas buffers and the loader's construction named (5d) |
| M6 | `--lighting-highlights` and replays; where documented | in `REPLAY_LOCAL_OPTIONS`, guarded by the identical-recordings test; documented in `docs/architecture/argument_system.md` (4.3) |
| M7 | The version-literal scan's false positives | scoped to sprite-format versions with a commented allowlist for sound and file-header tests (risk 6) |
| M8 | Invariant 2's version 1 forms vanish after Task 1 | read from a pinned commit, or representative legacy fixtures (section 9) |
| M9 | The converter constraint could not always hold | the rule for reduced color spaces and unequal properties (6.2) |
| M10 | The version comment's content | lists unique colors, the explicit key and `[physics]` (6.1) |
| M11 | Task 0's visible effects | stated: no pixel, hitbox or sprite id changes; text digests and the AI's examples do (Task 0) |
| B1 | Translucent magenta saved as the key (today's engine) | recorded in section 1 as found, to be fixed and recorded separately in `bugs/`, not this plan's task; version 2 closes the ambiguity (the key matched on four values, magenta reserved: 2.6b) |

### 11c. Audit round 3 (2026-11-25)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-3.txt`: round 2's N1, N7 and M11
and round 1's C3, I2 and I10 still PARTLY; new findings 1 Critical, 3 Important, 12 Minor. The
controller's rulings are applied in the body; this table says where.

**Earlier items still PARTLY:**

| # | Round 3 said | Done |
|---|---|---|
| N1, I2 | an existing opaque `█` was never moved to the declared key; legacy translucent magenta could not form a Palette | R3-I1 below |
| N7, C3 | the clock was bound to `Scene.game_time`, which `AnimatedSprite` cannot reach | R3-I2 below |
| M11 | "no pixel or hitbox changes" was false of Task 1 | R3-C1 below; Task 0's statement now says what Task 1's key mapping keeps |
| I10 | two "transparent" rules again (translucent magenta) | one rule: opaque magenta and alpha 0 are the key, translucent magenta a color, in `entry_for_color`, `transparent_glyphs` and the normalized colors (2.7, section 3) |

**New findings:**

| # | Finding | Done |
|---|---|---|
| R3-C1 | The key at alpha 0 would shrink 45 sprites' default hitboxes and move goldens | the file declares meaning, not storage: the loader maps the declared key to today's internal opaque magenta (2.6b, 6.3's `build_color_map` row, Task 1's key mapping with the `Rect(0, 0, 4, 3)` unit test and the all-files conservation test); invariant 2 compares frame images and default hitboxes; alpha-based frame images recorded as a later, separately measured gameplay change |
| R3-I1 | Old files could not form a Palette | the upgrade maps an opaque `█`, `.` and any magenta at alpha 255 or none to the key; translucent magenta stays a color at load (the Palette version-aware) and is nudged only at a forward save, reported (2.7, section 3, 5f, Task 1's tests) |
| R3-I2 | Task 0b's clock | each sprite counts its own integer microseconds from the `dt` its `update` is given (no scene); durations converted once at load; the multi-frame loop, the origin reset and measure-goldens-first kept; the phase corrected (4.7 item 4, Task 0b) |
| R3-I3 | `depth_scale` in no cache key nor `frame_and_look` | the shape key holds the effective normal parameters after `depth_scale`; the lighting key part holds `depth_scale` and `mode`; `frame_and_look` holds `depth_scale`; the two-sprites test (5c, Task 4, invariant 3) |
| R3-m1 | Reason (a) per sprite and through the color key | per frame, through `is_color_transparent`, both branches; (c)'s conditional reworded (2.6b, page) |
| R3-m2 | `LIGHTING_KEYS` lacked the depth keys | added (6.1) |
| R3-m3 | "QuickLook ignores [physics]" | QuickLook shows a heat panel (6.8b) |
| R3-m4 | 6.5 still said "through the engine's writer" | by Task 0's text conversion (6.5) |
| R3-m5 | The status and Task 0 stale against #346's "Sprite palettes: every color unique" | the status names what is built; Task 0 rewritten as what remains, the legacy list in `tests/legacy_sprite_fixtures.py`; which nudge rule each path uses (2.7) |
| R3-m6 | Rename leftovers | fixed ("a depth 0-F", "is zero", "waits", "shows"; the page's depth tab says "at the default `depth_scale`") |
| R3-m7 | The physics cell size listed as a lighting speed setting | lighting's speed settings are `LightSteps` and the pixel count; the cell size is the physics' cost (decision 31, 4.1, page) |
| R3-m8 | "the snapped position"; "the same on every machine" | the world position converted to 1/256 units; the claim limited to replays and pinned cell sizes (4.7 item 4, page) |
| R3-m9 | Task 4's files omitted the option's places | registration, `REPLAY_LOCAL_OPTIONS`, `argument_system.md` (Task 4) |
| R3-m10 | `write_pixels` "marks the drawn surface stale" | the sprite's `_surface_cache` key gains the content fingerprint; a shared frame copies before its first write (section 3) |
| R3-m11 | The page: "two rules" above three; "two frame keys and one section" | reworded (page) |
| R3-m12 | Invariant 2 left out hitboxes and frame images | named (section 9) |
| Part 4 | Friction, light intensity steps, the 0.15 ambient | referenced in one line each, not absorbed (4.7 item 3, 4.4); the frame interval's integer conversion absorbed into Task 0b |

### 11d. Audit round 4 (2026-11-25)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-4.txt`: R3-C1, N7 and C3 still
PARTLY; new findings 0 Critical, 5 Important, 7 Minor. The controller's rulings are applied in the
body; this table says where.

| # | Finding | Done |
|---|---|---|
| R3-C1 | The mapping's target written as the 4-tuple; the conservation test unable to fail | the color map holds plain RGB (255, 0, 255) as alpha-less files give today, never (255, 0, 255, 255), with the round 4 probe cited (6.3, Task 1); the test compares with today's baseline (R4-I3) |
| N7, C3 | The sprite count and the physics tick did not join | R4-I1 below |
| R4-I1 | Heat at a sub-tick offset: half a tick apart at 60 and 120, and moving a frozen sprite's heat | heat sources read at the **start** of each tick; one `clock.py` rule converts served time for the animation and the physics tick (physics plan 3.7, lighting plan 6b item 1); the rate test now passes by construction (4.7 item 4, Task 0b, invariant 9) |
| R4-I2 | The AI path could not produce the version 2 key | the prompt shows `█` with `alpha = 0`; retry corrections and the repairing fallback map `.`, an alpha-less `█` and any opaque magenta glyph to the key; tests include an old-style reply under a version 2 header; in Task 1b, the step that makes version 2 writable (6.6, Task 1) |
| R4-I3 | The hitbox conservation test compared the new loader with itself | Task 0c records today's baseline (hitbox, frame image format and digest, stored pixels) as a committed fixture before Task 1; the test compares with it and is shown failing with the mapping removed (Task 0c, Task 1, invariant 2) |
| R4-I4 | A non-key alpha-0 entry would be rewritten as the key on an edited save | saving resolves every pixel by exact RGBA; only an exact key match becomes `█`; a non-key alpha-0 entry is allowed and kept; a constructed fixture's edit test (flame, the first example, was a stand-in for the key and was converted, the owner, 2026-11-25) and the all-files edit round trip; per-pixel alpha, including fully transparent colors, is a supported part of version 2 (the owner, 2026-11-25), kept distinct from the key (the table in 2.7; section 3, 6.2, Task 1) |
| R4-I5 | Version 2 strict before the writers could write it | Task 1 in three green steps: read version 2 (the constant still 1), teach every writer (engine, PNG import, AI) to write it, then flip the version and rewrite every file (Task 1's order paragraph; section 8's intro) |
| R4-m1 | "the old `.`" unqualified | "a glyph of opaque magenta (the old `.`, `@`, ...)"; a `.` of another color is not the key (2.7, 5f) |
| R4-m2 | 6.1's converter row incomplete | names the opaque `█` rewrite, translucent magenta kept, alpha-0 entries kept (6.1) |
| R4-m3 | "compile digests unchanged" was false | "stored pixels, frame images and default hitboxes"; the text digest changes, harmlessly (6.3) |
| R4-m4 | Inverse square presented as the falloff | marked today's; 5.3b's bell-curve default noted; the worked numbers use the inverse-square profile, kept byte-identical (4.3, page) |
| R4-m5 | A light type's heat beside the file's heat | settled by the lighting plan: light types carry no heat; nothing here infers heat from a light type, and decision 10's three independent declarations stand (the layering table's heat row) |
| R4-m6 | The internal form named as a 4-tuple | the RGB 3-tuple in the color map; stored as (255, 0, 255, 255) by today's frame code (6.3) |
| R4-m7 | The static path misnamed; no static unit test | `AnimatedSprite._convert_static_sprite`; `BitmappySprite`'s loader needs no change; a static case in the unit test (6.3, Task 1) |

**From the cross-plan config-format audit** (`.ledger/triage-tools/config-format-audit/audit.md`),
its findings for this plan, applied in revision 4:

| # | Finding | Done |
|---|---|---|
| I3 | `.level` meant four things across the enums | each number named for what it is: `Glow.emission`, `Shininess.specular_strength` and `.exponent` (the values the model uses), `Heat.centikelvin`, `DepthLevel.level` (the file's index; `normalized_depth` the working form) (section 3, decisions 2 and 9 annotated) |
| I5 | No reserved names; `[swatches]` unaccounted for | version 2 reserves `lighting`, `physics`, `palettes`, `swatches`, `ramps` (`lights` removed in round 5, R5-m5); unknown tables per version; `[swatches]` preserved verbatim and cited by Task 10 as its predecessor (2.8, Task 10) |
| 2a | `[alpha]`, hitbox tables, `[[transition]]` | `[alpha]` dropped at the upgrade with a report, fixture and test; hitbox tables and transitions preserved; transitions' floats left to the physics plan's 3.7 follow-up (2.8, Task 1) |
| I7 | New `[physics.*]` tables and the version | each is a format version bump (batched when several land), justified in 2.8 |
| Heat and light types | — | light types carry no heat (the lighting plan); nothing here infers heat from a light; decision 10 stands (the layering table) |
| Flame | `flame.toml`'s `.` was a stand-in for the key | converted to `█` by the controller (the owner, 2026-11-25); the per-pixel alpha rule kept, tested on a constructed fixture (2.7, Task 1) |

### 11e. Audit round 5 (2026-11-25)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-5.txt`: R4-I1 (and through it N7,
C3) still PARTLY; new findings 0 Critical, 2 Important, 5 Minor. The controller's rulings are
applied; this table says where.

| # | Finding | Done |
|---|---|---|
| R4-I1, N7, C3 | Heat read at tick start still depended on the update's phase | R5-I1 below |
| R5-I1 | "The count at the tick's start" read the count when the step ran: different frames at 30, 60 and 120 | the read is a function of the tick's start time on the sprite's own clock: each sprite keeps the served time of its last update and its count; the count is moved to the tick's start if the sprite runs, unchanged if the game froze it (an explicit pause); tests at 30, 60 and 120 for render-phase and `dt_tick` sprites, a frame running two ticks, a frozen sprite; invariant 9 holds by construction, said how (4.7 item 4, Task 0b, invariant 9) |
| R5-I2 | "Whole ticks" against the C1 decision | lighting plan 6b item 1 and physics 3.7's list item and owner-reviewed table rows reworded ("integer microseconds, read at each tick's start"), marked as a wording correction to match C1, not a new decision; this plan's 4.7 bullet renamed "Heat is read at tick starts" |
| R5-m1 | `PHYSICS_CELL_SIZE` in 1/256 units | in world pixels like the option, converted once internally (4.7) |
| R5-m2 | 4.4 left the 1/32 steps undecided | today's; replaced by the brightness glyph (lighting 6b item 4) (4.4) |
| R5-m3 | Which header step 1b's writers write | an explicit target version, defaulting to the constant: production writes version 1 until step 1c, tests ask for version 2 (Task 1) |
| R5-m4 | Which ticks a frame runs | every tick whose start is at or before the served time at the step, not yet run (physics plan 3.7) |
| R5-m5 | `lights` lost its reason | removed: the owner's grid model places no light by coordinates in a file, and scene settings belong to scenes (2.8, page) |
| The 2.9 pointer | lighting 6b item 4 points to section 2.9 | 2.9 exists: the per-frame `light` grid, only what is confirmed (decision 32); its open parts are 10b's questions |

### 11f. Audit round 6 (2026-11-25)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-6.txt`: 0 Critical, 4 Important,
6 Minor. The owner agreed all four Important rulings (2026-11-25) and added frame skipping to
R6-I2; this table says where each is applied.

| # | Finding | Done |
|---|---|---|
| R6-I1 | Two answers for where cast light comes from (code, and the grid) | the per-frame `light` grid everywhere: decision 10's table (with a dated note), 4.3 item 7, the layering row (other grid rows wait for 10b), the docs page's table, the lighting plan's 5.4; code-attached lights alongside the grid is new open question 11 |
| R6-I2 | The tick-start read ran a skipped-update sprite forward | no extrapolation: each `update` records tick-tagged frames for the boundaries it crosses; a skipped update records nothing; gameplay values come only from `dt_tick`-animated sprites, render-phase animation is presentation; `pause()`/`is_playing` named; frame skipping when behind (the owner: "it should frame skip if needed, too"), done by the multi-frame loop; tests for a skipped update, a render-phase sprite, and a 100 ms `dt` over 25 ms frames (4.7 item 4, Task 0b) |
| R6-I3 | Anchors at frame-granular times broke invariant 9 | `play`, `stop`, `set_frame` and `set_animation` anchor at the start of the tick the call falls in; exact today for calls in the same tick, rate-independent once logic runs on ticks; the one-shot restart test with the audit's worked example as the known limit; invariant 9 says plainly what it guarantees (4.7 item 4, Task 0b, section 9) |
| R6-I4 | Pre-answers to 10b's questions outside 10b | removed and pointed to 10b: 2.8's `lights` reason; 2.9's companion name "example only"; lighting 5.3b ("where" radius and type are named; its gameplay table a candidate answer to question 6) and 6b ("where the scale lives is open"; the companion's pairing open); question 5 names today's `set_ambient`; question 7 drops "whole ticks" |
| R6-m1 | 2.9 before 2.8 | moved after 2.8 (heading, length and table counts checked equal before and after) |
| R6-m2 | Stale `animated.py` line numbers | cited by function name (`AnimatedSprite.play`, `.stop`, `.set_frame`, `.set_animation`) |
| R6-m3 | Tick 0's boundary; "one tick ahead" against "never ahead" | physics 3.7: tick n covers [start of n, start of n + 1), runs once complete, tick 0 included, the count equals the ticks run, the simulation never ahead; the particle interpolation's alpha stated (one tick of lag) |
| R6-m4 | `0` versus `█` in a light grid | open question 12 |
| R6-m5 | Two throb mechanisms | named as the overlap of questions 4 and 7 |
| R6-m6 | The page's open list incomplete | lists all twelve open parts |
| Owner, 2026-11-25 | The tick as a gear ratio; one accumulator for any rate | physics 3.7: the gear-ratio table (30, 60, 120, 240, 144 Hz), game time always 60 ticks a second, missed ticks caught up in the next frame (cross-referenced to 4.7's frame skipping), today a fixed 1:1 gear; one shared integer accumulator in `clock.py` for every rate, `host.py`'s pacing accumulator generalized onto it (proposal), with its tests |

### 11g. Audit round 7 (2026-11-25)

The audit is `.ledger/triage-tools/sprite-light-data/audit-round-7.txt`: 1 Critical, 5 Important,
8 Minor. The owner's decisions of 2026-11-25 (decisions 33-37) and the controller's rulings are
applied across this plan, its page, physics 3.7 and lighting 6b; this table says where. Main was
merged first (main merged into #346: #319 feature flags, #321 format versions in string enumerations).

| # | Finding | Done |
|---|---|---|
| R7-C1 | The gear table against mixed rounding; jitter deciding 0 or 2 ticks | the counter counts refreshes at a fixed rate (`ticks = refreshes * 60 // refresh_rate`), so the table holds exactly and jitter cannot alternate 0 and 2; at variable refresh one rounding rule, floor, for served time and tick starts; the "60·N" test replaced by per-frame tick sequences at 30, 60, 120 and 144 Hz and jittered variable-refresh times (physics 3.7, decision 36, 4.7 item 4) |
| R7-I1 | A `host.py` integer accumulator that does not exist | removed: the pacer (`TickPacer`) stays exactly as it is, whole-ratio lock and all (`host.py:370-378`, `433-444`), and the counter reads its refresh count (physics 3.7) |
| R7-I2 | The tick's time base | the scene's refreshes (served microseconds at variable refresh), pause-aware; a catch-up limit of 0.25 s (15 ticks, at most 4 a frame), more dropped; named constants; recordings store the ticks run; the per-game `MAX_FRAME_SECONDS` caps retired, Zombies' and Clockwork Keep's goldens measured first (physics 3.7, decision 36) |
| R7-I3 | Two clocks | the scene's tick count is the one clock for tick starts; a sprite's microsecond count only times its frames; said once in 4.7 item 4 and used everywhere; Bitmappy and scene-less sprites record nothing |
| R7-I4 | The record rule not carried through; render-phase animation gives no heat | carried into 4.7 item 1, 5e, Task 6b, invariants 6 and 9, the page, physics 3.7 and lighting 6b; the engine advances in the logic phase any sprite whose frames carry gameplay data (decision 34); no record yet gives the current frame; Nixie's blink test |
| R7-I5 | "Hitboxes included" had no task | Task 0d: hitboxes from the latest record, the drawn frame equal to it, a later `set_frame` rewriting the tick's record, with tests and goldens measured first |
| R7-m1 | The known-limit example was wrong | corrected: 34,000 µs, ticks 2, 3 and 4 at 120, 60 and 30 frames a second |
| R7-m2 | Record edges unstated | the scene names the ticks each frame runs, tick 0 included; the update records exactly those |
| R7-m3 | Particle alpha extrapolated | alpha from the latest state's time, 0 <= alpha < 1 (physics 3.7) |
| R7-m4 | The gear table's display column; interpolation; the 144 Hz phase | the rows above 60 Hz need a refresh-aware target (named); sprites step at 60 Hz until drawn interpolated; the 144 Hz pattern given from refresh 1 (physics 3.7) |
| R7-m5 | Stale wording | decision 22, Task 6b and 5e reworded; status says revision 7 |
| R7-m6 | Lighting 5.4's broken sentence, `heights`, QuickLook claim | rewritten (lighting 5.4) |
| R7-m7 | Timing decisions not numbered | decisions 33-36 |
| R7-m8 | 2.9's throb assertion | "one way, open (questions 4 and 7)" |
| #321 | Format versions in string enumerations | the version written as a member of `SpriteFormatVersion(StrEnum)`, members named for what changed, files keep their integers (6.1) |
| Owner, 2026-11-25 | The main file's name | decided: `<stem>.gg.toml`; the rename planned as Task 0a with counts (183 files, about 486 basename references, no recordings), `sprite_stem`, Bitmappy, the AI path and QuickLook (keep `public.toml`, a proposal), old names still loading, and a repository check (2.11, decision 47) |
| Owner, 2026-11-25 | 10b question 2, companion files | decided: paired by name, `<stem>.gg.<kind>.toml`, discovered, no table; kinds for lighting (depth inside it, a proposal), physics, hitbox, states, swatches, later palette; headers, one place per section, frame keys, orphan check and Bitmappy's save-as as proposals; tests; the main file's name open (2.10, decision 46) |
| Owner, 2026-11-25 | Run-time light changes, key frames, layers | decisions 43-45: per-instance `set_level` (gameplay) and effects (presentation); key frames by animation frame with blend and rounding, designed now, built later (future work); the layer order; throb B is `effect.pulse`, replacing the per-entry pulse keys; tests (2.9b-2.9d) |
| Owner, 2026-11-25 | 10b question 6, gameplay light from the grid | decided: integer reads of the grid through one shared bell table, presentation ignored, brightness first with color (the emitting entry's RGB, per channel in integers) added later without rework (10b, decision 42) |
| Owner, 2026-11-25 | 10b question 5, scene settings and ambient | decided: `LightSet` in the scene's code for now, a scene or map file later (future work), `set_ambient` unchanged (10b, decision 40, `plans/future-work.md`) |
| Owner, 2026-11-25 | 10b question 7, animation | decided: both throbs, by the file and by the engine's `effect.pulse` (decision 43 replaced the first per-entry pulse keys), switchable in the forest demo (a controller task); gameplay reads only the file's and the game's levels; tests (2.9b, decision 41) |
| Owner, 2026-11-25 | 10b question 4, falloff and type | decided: per palette entry, `[lighting.light_type]` and `[lighting.light_radius]`; patches split by type and radius, defaults and no sprite-wide key as proposals; rules, layering rows and tests (2.9a, decision 39) |
| Owner, 2026-11-25 | 10b question 1, glow versus the grid | decided: separate ("Agree"); decision 10 stands (10b, decision 38, the page) |
| Owner, 2026-11-25 | 10b's question on how a grid becomes sources (the coordinator's "question 1"; this plan's question 3) | decided: `per-patch` by default, `per-pixel` and `patch-average` switchable; measured 16 lights against 4, about 2.2-2.6 times the step time (10b question 3, decision 37, the page) |
