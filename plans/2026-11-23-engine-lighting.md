# Engine lighting: unshaded sprites, lit by the engine with real light — master plan

- **Date:** 2026-11-23
- **Status:** Draft for the owner's review. Nothing built.
- **Branch:** `feature/mascot-demo` (the owner: everything in this round stays on this branch).
- **Related:** the sprite color profiles plans
  ([master](2026-11-17-sprite-color-profiles.md), [the converter](2026-11-20-sprite-color-profiles-2-converter.md),
  owner decisions 2026-11-23 #3 and #4) and the glyph list (`plans/future-work.md`, "Sprite color
  profiles and a glyph generator"). The Mascot demo: `src/demos/mascot-demo/`.

Marking: **(owner)** the owner decided it, in their words where useful; **(proposal)** mine, open
to change; unmarked text explains or connects.

## 1. Intent

The 2026-11-23 sprite rework baked shading into the art: each sprite file holds its colors already
lit from the upper left. The owner reversed where that belongs:

- **(owner)** "The sprite should store the un-shaded version and be shaded by the engine."
- **(owner)** "Use real physics to simulate a light source. In fact, support multiple light
  sources." "That should all happen internally in the engine."
- **(owner)** "To support dynamic lighting, we need to be able to calculate and cache this on the
  fly, almost similar to our load path, but taking a sprite as an input, and then returning an
  'upgraded' sprite."
- **(owner)** No 3D data in the files: "Let's give it a shot without the 3d data." The engine
  works out each pixel's shape from the art.
- **(owner)** No format changes: "I want to do it without any format changes."
  **(owner, 2026-11-24: reversed for light data)** the owner chose an optional per-frame `heights`
  grid and glow and shininess per glyph, sprite format version 2:
  [plans/2026-11-24-sprite-light-data.md](2026-11-24-sprite-light-data.md).
- **(owner)** The lit result in all three ways, held to the sprite's profile, free gradients, or a
  per-scene choice: "I like all 3 options."
- **(owner)** Built into the owl demo: "let's plan on building all of this into our owl demo app.
  Let's plan this properly."

Why it is better: the stored art stays flat (a material's own colors), so it is simple to edit,
uses few colors, and converts cleanly between profiles; the look comes from one shared, tested
engine path; and the same sprite looks right in a dim room, under a torch, or beside a glowing TV,
because the light is the scene's, not the file's.

## 2. Goals, non-goals, anti-goals

**Goals**

1. An engine lighting step: an unshaded sprite and a scene's lights in, a lit ("upgraded") sprite
   out, computed on demand and cached, sharing the load path's shape and its cache discipline.
2. Real light: point lights with inverse-square falloff, directional lights (a sun), ambient light;
   diffuse (Lambert) and an optional specular highlight (Blinn-Phong); any number of lights, summed.
3. Surface shape derived from the art alone (no format change).
4. Glowing parts that lighting does not darken, and that may cast their own light.
5. Three output modes: held to the sprite's profile, free 32-bit gradients, chosen per scene.
6. The owl demo shows it: owls stored unshaded, lit by movable, colored lights, with the modes
   switchable live.

**Non-goals (this plan)**

- Moving the rest of this round's reworked sprites (Zombies, Bitmappy, Paddleslap, Clockwork Keep,
  Drawing Fire, the engine assets) to unshaded storage. (Brave Adventurer's, its Papyrus sprites,
  left the list on 2026-12-19, when the owner returned them to their original art; the Classic
  edition draws in code and has no sprite files.) **(owner)** That waits until the demo
  proves lighting: a later sub-plan.
- Shadows cast by one sprite onto another; GPU shaders (pygame has none usable in the browser or on
  the Pi); normal maps or height data in files.
- The QuickLook preview's lit view: on the backlog (`plans/future-work.md`, Sprite QuickLook); it
  reuses this plan's default-sun case.

**Anti-goals (a failure even if it works)**

- Golden replays or recordings that stop matching because lighting differs between machines.
- A frame that stalls: lighting recomputed every frame for sprites and lights that did not move.
- Sprites that look worse lit than baked (muddy, flat, noisy) without a way to tune them.
- A format change, or a second sprite format.

## 3. Constraints (from the project)

- **Determinism:** golden replays and the replay plugin compare recorded runs. Lit pixels must be
  the same on every platform (macOS, Linux, Windows, the Pi, the browser's Pyodide).
- **The browser:** Pyodide (Python 3.14, numpy available); no threads in the game (master plan,
  decision 6).
- **The Pi:** frame budget; the refresh plan's pacing.
- **The engine context** (plans/2026-10-25-engine-context.md): caches are read-only, keyed by what
  they compute, and listed in the process-state audit (`tests/test_process_state_guard.py`).
- **Game code may not reach for the process's display** (`tests/test_workspace_config.py`).
- numpy is already an engine dependency (audio uses it).

## 4. Approaches

1. **(chosen, proposal)** **Per-sprite lighting on the CPU with numpy, cached.** Each sprite's
   current frame is lit as a whole array (albedo, a derived normal map, the lights in the sprite's
   space) and the lit frame is cached by (frame, quantized light state, mode). It is the owner's
   "sprite in, upgraded sprite out" shape, fits the load path and its cache, and costs nothing for
   sprites and lights that did not move.
2. **Screen-space (deferred) lighting.** Draw every sprite's albedo and normals to two screen-sized
   buffers, then light the screen once. Scales with many lights and allows screen-space effects, but
   is a large render-pipeline change, and without shaders a full-screen numpy pass per frame
   (800 x 480 = 384,000 pixels per light) is too slow on the Pi and in the browser.
3. **Precomputed light directions.** Bake each sprite under a fixed set of light directions at load
   and blend at draw time. Fast, but not real point lights (no falloff, no position), so it fails
   the owner's "real physics".

Approach 1 keeps the render pipeline as it is, matches the owner's description, and caches well.

## 5. Design

### 5.1 The step: `light_sprite`

**(proposal)** A new engine package, `glitchygames/lighting/`, pure numpy plus pygame surfaces at
its edge:

- `light_sprite(*, sprite, lights, mode) -> LitFrame` (names to settle in the sub-plan): the current
  frame of an `AnimatedSprite` (its stored, unshaded pixels) and a `LightSet` in, the lit surface
  out, from the cache when the inputs repeat.
- **Where it hooks in:** inside `AnimatedSprite`, in one lighting step per frame (the owner's
  decision, 2026-11-24, replacing the first proposal that lit `drawn_frame_surface()` wherever
  image was rebuilt). During frame logic a sprite's `image` is its unlit frame with its look
  (`unlit_frame_with_look()`); the engine's step (`Scene.light_sprites()`, after `Scene.update()`,
  before the repaint) sets a lit sprite's `image` to `lit_frame_with_look()`, once per change.
  Effects built from a sprite's colors (a hit flash, a fade) are part of the look (`tint`,
  `alpha`), applied after lighting. `image`, `rect`, dirty tracking and the hitbox stay one
  surface (lighting changes colors, never alpha), and a sprite that is not lit draws exactly as
  before (byte-identical). Detail: sub-plan 1, Task 8.
- **Which sprites are lit: (owner)** every `AnimatedSprite` in a scene that declares lights is lit,
  and a sprite can opt out (UI, HUD, backgrounds); the opt-out is code-side (`lighting.exclude`,
  name to settle). **(owner)** A per-sprite opt-in stored in the sprite file waits for the next
  time the format changes for other reasons (a backlog to-do, with a reminder to the owner then).

### 5.2 Surface shape from the art (no format change)

**(owner, 2026-11-24: reversed for light data)** the owner chose an optional per-frame `heights`
grid and glow and shininess per glyph, sprite format version 2:
[plans/2026-11-24-sprite-light-data.md](2026-11-24-sprite-light-data.md). A frame without heights
keeps the guess below.

**(owner)** No 3D data; **(proposal)** derived once per compiled frame, cached with the compile
(it depends only on the stored pixels):

1. **Regions:** each run of one color is a material region; the transparent key is outside.
2. **Height:** each pixel's height is its distance (Euclidean distance transform) to the sprite's
   silhouette edge and, more weakly, to its region's edge, smoothed; a pixel deep inside rises, an
   edge pixel sits low. This is the bevel Zombies' shading pass computes (`art/shading.py`), made
   general.
3. **Normals:** the gradient of the height field (central differences), normalized, with z up.
   A sprite drawn flipped flips its normals' x with it.
4. **The distance transform (proposal):** written in numpy (no scipy, which is not a dependency and
   must not be needed in Pyodide), exact and deterministic, starting from Zombies' `art/shading.py`
   bevel as the reference.
5. **Tuning without format changes:** a per-sprite (or per-region) shape setting in code, for
   example a flatness factor for flat objects (a blade, a brick, a sign), which the side agent
   warned a pillow-like guess will get wrong. **(owner)** "give it a shot": the demo judges it.

### 5.3 Lights and the light model

**(proposal)** Frozen pydantic models:

- Lights live in **world coordinates** (`world.py`, `camera.py`), so a camera-following scene lights
  sprites where they are in the world, not on the screen (proposal).
- `PointLight(position, height, color, intensity)`: a world position plus a height above the play
  plane (so a light can sit "in front of" the sprite); irradiance falls with the inverse square of
  distance (with a small minimum distance so it never divides by zero).
- `DirectionalLight(direction, color, intensity)`: a sun; the default when a lit scene declares
  none is the upper left, matching the baked look.
- `AmbientLight(color, intensity)`: a floor so nothing is pure black.
- `LightSet`: the scene's lights, hashable, quantized for the cache key (position to whole pixels,
  intensity and color to steps), so a light moving smoothly reuses lit frames when it moves less
  than a step.

Per pixel: `albedo * (ambient + sum over lights of light_color * intensity * max(0, n · l) *
falloff)`, plus an optional Blinn-Phong specular term `light_color * ks * max(0, n · h)^shininess`
(per-sprite setting in code); computed in linear light (sRGB decoded, then encoded), then clamped.

### 5.3b Bell-curve falloff by default, light types as named profiles (the owner, 2026-11-25)

Not built; a design item, scheduled after the forest benchmarks (the owl-forest implementation
plan's Task 6) so the relight saving is measured against today's numbers.

**The problem, with the firefly.** Point lights fall off by the inverse square today
(`lighting/model.py:27`: `max(height, minimum_distance) ** 2 / max(distance, minimum_distance) ** 2`).
That gives a hot spot beside the light and a tail that never reaches zero: an owl 10 px away is
lit strongly, at 40 px it gets 1/16 of that, at 200 px still a trace. Every sprite in the scene is
in range of every point light, so every sprite's light key changes when the firefly moves, and
`minimum_distance` must be tuned against `intensity` to get a pleasant pool.

**The decision.** A point light's default falloff is a bell curve (a Gaussian) with one setting,
`radius`: brightness 1.0 at the light, 0.61 at one radius, 0.14 at two, about 0.01 at three, where
it is treated as off. In the owner's words: "a uniform bell curve unless we want to apply
transforms that make it look like different types of light". It reads as a soft, even pool with a
clear edge (right for pixel art), it is one plain setting ("this light reaches about 48 px"), and a
sprite beyond three radii is out of the light, so its key does not change and it is not relit.
Inverse square stays available as a profile for scenes that want it.

**Light types are transforms on the bell curve:** a named profile sets several things at once.

| Type | Color | Shape | Flicker |
|---|---|---|---|
| Incandescent | warm, about 2700 K | round, soft | none (slight warm-up) |
| Fluorescent | cool, about 4000-6500 K | wide and flat, stretched along the tube | fast hum; a stutter when failing |
| Candle or fire | orange | round, small | irregular flicker |
| Firefly (bioluminescent) | green-yellow | small | slow throb |
| LED | neutral | round, crisp | none |
| Screen glow (the Zombies TVs, `plans/future-work.md`) | the picture's colors | wide, facing out | follows the picture; dark when burnt out |

A light type is **presentation only** (5.8b): color, shape and flicker, switchable, never read by
gameplay, the identical-recordings test applies. **A type carries no heat** (the config-format
audit, 2026-11-25, I1): the light-data plan's decision 10 keeps glow, cast light and heat as three
independent declarations, never inferred from each other, so a light type never implies a heat.
An object that is both a light and a heat source (a candle, a tube TV) declares its heat
separately, on the physics side (`[physics.heat]` on its sprite, or the physics plan's source),
and that heat is gameplay: integer, on the simulation tick (physics plan 3.7). The "cool" in a
fluorescent's color is a color temperature, a presentation conversion (kelvin to sRGB), never a
value on the physics plan's heat scale: a fluorescent tube does not chill a room.

**Where the lights come from in files** (the owner, 2026-11-25): a sprite's per-frame `light`
grid, never a coordinate-placed light (6b change 4; the sprite light-data plan, 2.9). How the
engine turns a grid into the sources this falloff shapes is decided there (each 4-connected lit
patch one light by default, `per-pixel` and `patch-average` switchable; its decision 37), and so is
where a light's radius and type are named: per palette entry, `[lighting.light_type]` and
`[lighting.light_radius]` (the owner, 2026-11-25: "I want to support B natively"; its 2.9a and
decision 39). A type carries no heat.

**Quantization.** The falloff and the profile join the light's quantized key (`LightSteps`): the
radius bands like distance does, and flicker phase is a quantized level like the firefly's throb
(`THROB_LEVELS`), so a flickering light reuses lit frames. Brightness is a glyph level, `0`-`F`
(tracked change 4 in 6b); flicker steps between glyph levels.

**Presentation curve, gameplay table** (the config-format audit, 2026-11-25, I2; for gameplay
light, decided as the light-data plan's 10b question 6 and decision 42, the owner, 2026-11-25: one
shared integer bell table, brightness first, color later from the emitting palette entry). The bell curve
above is presentation: computed in floats with `exp`, which may differ in the last bit between
machines, and that only moves pixels. Gameplay light (the `plans/future-work.md` to-do "light as a
true physics source") reads the same brightness glyph but never this curve: it uses an integer
falloff table per cell (the glyph level times a precomputed integer bell, no `exp` at run time),
on the simulation tick, so it is identical on every machine.

**Tests (behaviors):** brightness at 0, 1, 2 and 3 radii matches the curve; a sprite beyond three
radii keeps its light key when the light moves; each profile's flicker is a function of the
quantized phase only (deterministic, no measured time); a profile's presentation parts switched
off leaves recordings identical; the inverse-square profile reproduces today's pixels exactly (so
existing scenes can opt to keep their look).

**Costs.** The forest changes look (a rounder pool, a softer edge): the lighting goldens and the
forest are re-judged by the owner, goldens measured first. Lights' authoring units follow 6b's
rule: `radius` in pixels, type by name.

### 5.4 Glow (emissive parts), without a format change

**(owner, 2026-11-24: reversed for light data)** the owner chose an optional per-frame `depth` grid
(first called `heights`; renamed depth, the light-data plan's decision 30) and glow and shininess per
palette entry, sprite format version 2:
[plans/2026-11-24-sprite-light-data.md](2026-11-24-sprite-light-data.md). `set_emissive` stays, as
the game's layer above the file's glow.

**(owner, at first)** No format change. **(proposal, then)** The game marks a sprite's glowing colors
through the engine, per sprite file and class (glow belongs to the art, so every owl loaded from one
file glows alike and shares its lit frames), for example `lighting.set_emissive(sprite_class_or_file,
colors=(...))`: those pixels keep their stored color (lighting never darkens them). Kelvin's breath is
not emissive; an owl's eyes, Nixie's filaments, Cinder's embers, Glamour's sheen highlights may be.
Now the file can carry glow itself (`[lighting.glow]`), so the QuickLook preview can show it (the
light-data plan's Task 9); `set_emissive` remains the code's way, above the file.

**A sprite's cast light comes from its per-frame `light` grid** (the owner, 2026-11-25; the
light-data plan's decision 32 and 2.9). This section first said a sprite may carry a `PointLight`
in code that moves with it, lighting its neighbors; whether such code-attached lights remain beside
the grid is open (that plan's 10b, question 11). Glow and the grid stay separate (the owner,
2026-11-25: "Agree"; that plan's decision 38).

### 5.5 The three output modes

**(owner)** All three:

- **Held to the profile:** the lit frame is reduced to its sprite's budget (8-bit+: up to 64 colors
  per sprite, the NES master palette's count) by the converter's merge step (closest pairs in
  OKLab, deterministic), so lit sprites keep a pixel-art look. **(proposal)** The palette is chosen
  per animation and light state (not per frame), so colors do not flicker as the animation plays.
  Depends on the converter (`2026-11-20-sprite-color-profiles-2-converter.md`, approved for this
  branch, not built): its color math and merge step are built first (sub-plan 2's first task).
- **Free gradients:** full 32-bit color.
- **Per scene:** a scene chooses; the default is held to the profile.

### 5.6 Caching and cost

- Normal maps: per compiled frame, in or beside the compile cache (`ENGINE_SPRITE_CACHE`), read-only.
- Lit frames: a new process cache (shaped like `SharedSpriteCache`, least recently used out past a
  byte limit), keyed by (compiled frame fingerprint, scale, flip, mode, the file's glow settings, and
  each light relative to the sprite **quantized coarsely** (proposal: direction in 64 angle steps,
  distance in logarithmic bands, color and intensity in steps), so a walking owl under a still torch
  reuses lit frames instead of relighting each pixel step); listed in the process-state audit.
- A sprite and its lights that did not move hit the cache; measured cost targets per frame on the
  Pi and in the browser come from the sub-plan's measurements, with the demo as the benchmark.

### 5.7 Determinism

**(proposal)** The risk is smaller than it looks: every game's golden replays kept matching through
the 2026-11-23 art rework (pixels changed, nothing failed), so replays compare state and rects, not
drawn pixels. Lighting computes in float64 numpy and rounds once to 8-bit channels at the end,
with no platform-specific math (no `pow` on denormals, a fixed order of summing lights). A golden
test lights reference sprites under fixed light sets and compares bytes on every CI platform; if
platforms differ, the step moves to fixed-point integer math. Recordings stay comparable because
lighting is a pure function of recorded state (sprite frames and light positions).

### 5.8 The owl demo

- **(owner)** The owls are re-exported unshaded from their generators. The generators are in the
  repository, `src/demos/mascot-demo-art/src/mascot_demo_art/owls/<owl>/` (moved from
  `~/Documents/lucid-circuit-mascots/characters/`, see sub-plan 3 below). Measured 2026-11-24
  (`.ledger/triage-tools/owl-shading/report.md`): all 33 owls shade the same way, a fixed upper-left
  light picking a step on a glyph ramp (18 through the shared `drawing/geometry.py: shade`), so the
  re-export is a switch at the ramp pick: 6 owls ready, 22 a small change, 5 real work (Henry, Joule,
  Retort, Qubit, Argent). The earlier note that the round-1 owls differ from the rest does not match
  the code. **(owner, 2026-11-24)** The owls use the `dome` shape (the default bevel left flattened owls
  flat; the dome gives them roundness from the light's own direction). Staging: one shared switch
  at the ramp pick plus a flat-color build option, pilot Kelvin, Byte and Ogham, the rest most-
  shaded first, the five real-work owls last with the owner's design calls; **(owner)** the current baked owl
  files are kept as a backup. **(proposal)** In `src/demos/mascot-demo/originals/` (committed,
  outside the package, so the wheel does not ship them, like `sheets/`).
- **(owner)** The demo is where every mode is tried: "build me a scene and have light sources and
  allow me to walk around and experience each mode with a key to switch modes and play with
  different settings and labels explaining which mode(s) are active." So:
  - **A lit scene to walk around in** (proposal: a room larger than the window, the camera
    following the owl, with props from this round's sprite library placed in it), lit by several
    light sources: a still lamp or two, a light the player can carry or drop, and a colored light;
    the owl walks (and flies) through them, so each mode is seen moving.
  - **A key switches modes:** lighting off (the stored, unshaded art), lit with free gradients, lit
    and held to the sprite's profile; and the per-scene choice shown as the scene's setting.
  - **Settings to play with** (proposal, each on a key, shown live): the number and color of
    lights, a light's intensity and height, ambient level, the specular highlight on or off, the
    shape setting (rounded to flat), and the owl (Tab, as today).
  - **Labels on screen** naming the active mode and every setting's value, in the engine's bundled
    font, so it is always clear what is being seen.

### 5.8b Presentation and gameplay light are kept apart (the owner, 2026-11-24)

**(owner)** "So that we have an extra performance knob - maybe the per-light ambient wouldn't
actually increase the light value used for physics calculations, and thus be a truly aesthetic
option that could be switched on or off for graphics fidelity vs performance tradeoffs? We'll need to
carefully consider these things from now on."

The rule from now on: every lighting feature is classified, in its design, as one of two kinds.
- **Presentation:** changes only pixels (the per-sprite ambient and the forest's floor patch,
  specular highlights, lit particles, later shadows or bloom). It never feeds a value
  the game reads, so it can be switched off for performance or fidelity on any machine without
  changing play, recordings or replays. Each gets an explicit option (both branches tested), and a
  test that rects, visibility and the recording's comparison are identical with it on and off.
- **Gameplay:** the light the game reacts to (the physics plan's integer light level per cell,
  `plans/2026-11-24-physics-particles-and-fields.md`, step 7). Computed deterministically from light
  sources only, the same on every machine, never from rendered pixels or presentation features,
  and never switchable by a graphics option.

**Art, not presentation** (the owner, 2026-11-24, "Let's make it art"): a feature painted into a
sprite file that costs no lighting work, such as the firefly's halo (glowing pixels skip the light
math), is part of the sprite's art. It needs no option, since switching it off would save nothing.

A presentation option group (for example a `--lighting-quality` preset over the individual flags,
for the Pi and the browser) is a later convenience once there are several flags to group.

### 5.9 Stages, parameters and steering them later (AI-ready, not AI yet)

**(owner)** "Do a basic implementation with the forward thinking of eventually wanting to wire it up
to the AI engine to have it tweak things in the pre-shader layer to give better results. Don't
define the feature yet, but think about how that would layer and architect towards it." "All of
these inputs and outputs and images of them etc should be able to be presented to our AI layer
with eventual new APIs that give us an ability to steer its behavior." "Generally I like supporting
multiple options for things that have reasonable use cases."

So the basic implementation is built as **explicit stages driven by parameters**, so a later AI
layer (Lucid Circuit) can read every stage and steer it by changing parameters, never by changing
code. **(proposal)** for each point:

1. **Typed stages, each a pure function** of frozen pydantic inputs to a frozen output, cached by
   its inputs' fingerprint:

   | Stage | In | Out |
   |---|---|---|
   | Albedo | the stored, unshaded frame | color and alpha arrays |
   | Regions | albedo | a region per pixel, and each region's color, area and bounds |
   | Shape | albedo, regions, `ShapeParameters` | a height field |
   | Normals | height field, `NormalParameters` | a normal map |
   | Materials | regions, `MaterialParameters` | per pixel: specular strength, shininess, glow |
   | Lighting | normals, materials, albedo, the `LightSet` in sprite space, `LightingParameters` | each light's contribution, and their sum |
   | Output | the sum, `OutputParameters` (mode) | the lit frame (free, or held to the profile with its palette) |

   The "pre-shader layer" the owner names is everything before Lighting: regions, shape, normals
   and materials, the stages an AI would tune for better results.
2. **Steering is parameters, in layers.** Each stage's behavior is a parameter model, set per
   sprite file and, where it makes sense, per region. Values are resolved from layers in order:
   engine defaults, then the game's code, then (later) AI suggestions. Every resolved value records
   which layer set it, so a person (or the AI) can see why a sprite looks as it does, and an AI
   change can be shown, kept or reverted on its own.
3. **Several strategies per stage, chosen by name** (the owner likes options with real use cases):
   - Shape: `distance-bevel` (the default, the Zombies-style bevel), `dome`, `cylinder` (for posts,
     swords held upright), `flat` (signs, bricks, paper), `region-steps` (each color region its own
     raised plate).
   - Normals: central differences (default) or a Sobel filter (smoother).
   - Lighting: Lambert (default, real light), half-Lambert (softer falloff into shadow), toon steps
     (banded, retro).
   - Output: free gradients, held to the profile, the scene's choice (the three the owner chose).
   A strategy is a registered, named function with its own parameter model, so a game picks one by
   name, and an AI can too.
4. **Everything is inspectable as data and as images.** Each stage's output can render as a picture
   (`as_surface()`): albedo, regions in false color, height in grays, normals as RGB, each light's
   contribution, the sum, the final frame. The debug overlay gets a Lighting panel showing them for
   the sprite under the cursor. For the AI, the parameters are plain JSON (pydantic models, with a
   JSON schema), and the images are read only when asked, following the AI introspection rules
   (`ai_introspection.py`: artwork pixels are never read by default; pictures render on request).
5. **The steering API is not defined now.** What is built now so it can be later: parameters are
   serializable, validated and versioned, so a future tool can propose a change as JSON, the model
   validates it, and the layer records it.
6. **Which sprites are lit is a policy, also chosen by name** (the owner: different games want
   different hooks; "I'll take your recommendations"). Built now: `all-animated` (the owner's
   default: every animated sprite in a lit scene, with a code-side exclude) and `opt-in` (only
   sprites a game includes), because both are cheap and real games need each. Later, when a game
   or the AI layer needs it: by sprite group, and the per-sprite key in the file (held for the next
   format change). The AI layer can use the same policy interface when it is defined.

The order stays the owner's: get the basic stages working fully first, with this shape, and define
the AI layer afterwards; nothing here waits for it.

## 6. Sub-plans, in order

1. **Lighting core:** `glitchygames/lighting/` (shape from art, lights, the light model, the cache),
   with the free-gradients mode; the integration point in the scene's drawing; determinism golden.
2. **Profile-held mode:** after (or with) the converter's color math and merge; the per-scene
   choice.
3. **Owl demo:** re-export the 33 owls unshaded, back up the baked originals, glow settings, the
   demo's lights and controls. **(owner)** The generator scripts may live in the game's folder:
   each owl's generator moves from `~/Documents/lucid-circuit-mascots/characters/` into
   `src/demos/mascot-demo-art/src/mascot_demo_art/owls/<owl>/`, the art code's own workspace
   member `mascot-demo-art` (the build, roster and tools sit flat beside `owls/`: the owner's
   layout, 2026-11-24; a member of its own, not a package the demo's wheel leaves out, so the 100%
   coverage gate covers it: the owner, 2026-11-24), cleaned to the repository's lint and type
   checks, with a test that each regenerates its committed sprite file exactly (as Zombies' rig
   test does).
4. **Tuning:** shape settings for flat and sharp sprites, judged in the demo.
4b. **Light data in sprite files** (the owner, 2026-11-24): depth, glow and shininess in the
   format, version 2: [plans/2026-11-24-sprite-light-data.md](2026-11-24-sprite-light-data.md).
5. **Later (owner: after the demo proves it):** move this round's reworked sprites to unshaded
   storage (Zombies first: its rig already has the flat art), bringing each game's generator scripts
   from `~/Documents/sprite-rework/<game>/` into the workspace the same way (a `<member>-art`
   member of its own, cleaned, with a regeneration test); the QuickLook lit view.

### 6b. Engine quantities: tracked changes (the owner, 2026-11-24)

The quantity inventory (`.ledger/triage-tools/quantity-inventory/inventory.md`) ranked five
changes under one rule: files and APIs speak in authoring units (named levels, whole steps,
familiar units), converted once at load to a working form (floats 0.0-1.0 for presentation,
scaled integers on whole simulation ticks for gameplay). Tracked here in rank order; each is built
in the plan named, with the goldens and traces measured first.

1. **Integer animation timing:** frame durations in whole microseconds, a multi-frame advance
   loop, no dropped leftover. Home: the sprite light-data plan's Task 0b. Frames stay in integer
   microseconds (not rounded to ticks); gameplay reads the frame a sprite's logic-phase update
   records for each scene tick (the frame showing at that tick's start), and the engine advances in
   the logic phase the animation of any sprite whose frames carry gameplay data (physics plan 3.7;
   the light-data plan's 4.7 item 4). (Wording corrected 2026-11-25 to match the owner's C1 decision; "then whole
   ticks" read as rounding durations to ticks, which C1 rejected.)
2. **No transcendental math in recorded positions:** camera smoothing, easing that moves sprites,
   and the WORLD shake if gameplay. Home: physics plan 3.7 (the simulation tick) and
   `plans/future-work.md`, "World shake: presentation or gameplay".
3. **Fixed-point positions and physics at 1/256 pixel,** games' speeds as whole numbers per tick.
   Home: the physics plan (sub-plan 1's design), with its own detailed plan; the largest change,
   every golden explained rather than re-recorded.
4. **Light brightness as a glyph, like depth** (the owner, 2026-11-25: "the brightness should be a
   glyph that maps to a quantized value that gets converted to a float internally just like the
   other clicks"). A light's `brightness` is written `0`-`F` (`0` off, `F` brightest); the engine
   maps it once, at load, to level / 15 × `brightness_scale` (the headroom above plain white,
   proposal 2.0; the scale and the ambient live in the scene's code, `LightSet`, for now, and in a
   scene or map file when the engine has one: the light-data plan's 10b question 5, decided). `brightness_levels = 16` is declared and the only value allowed for
   now, as `depth_levels` is. The glyph scale is the brightness grid, so
   `LightSteps.intensity_steps_per_unit` goes and no value can sit between levels or be rounded
   silently; a throbbing light steps between glyph levels. This replaces hand-written values
   (`1.6875 = 54/32`) and the off-grid `AmbientLight` default (0.15, rendered as 5/32): today's
   values move to the nearest glyph (firefly 1.6875 → `D` 1.733 or `C` 1.600; night ambient
   0.15625 → `1` 0.133), so the forest is re-judged by the owner, goldens measured first. Steps of
   2/15 are coarser than today's 1/32 (fewer relights, fewer throb levels); finer levels follow
   depth's path if needed. Home: this plan, a follow-up to sub-plan 1; with 5.3b's `radius` and
   light types.

   **Where the brightness glyphs live (the owner, 2026-11-25): "It's supposed to be a grid that
   matches the size of the frame."** A sprite's cast light is a per-frame `light` grid, the frame's
   size, beside `pixels` and `depth`: each pixel a brightness glyph `0`-`F` (this change's scale) or
   `█` for casts nothing; `light_from` reuses another frame's grid; the grids sit in the frame or in
   a companion file holding the same grids frame for frame, paired by name (`ember.gg.lighting.toml`
   beside `ember.toml`; the light-data plan's 2.10 and decision 46). **No light is placed by coordinates in a
   file**: the engine derives light sources from the lit pixels, so a light moves and animates with
   its sprite. An earlier draft of this change showed coordinate-placed `[[lighting.points]]`; it is
   withdrawn. The format and every open part (how a grid becomes sources, falloff and type per
   sprite, the scene's ambient and `brightness_scale`, caching, authoring, versioning) are the
   sprite light-data plan's, section 2.9 and its open questions:
   [plans/2026-11-24-sprite-light-data.md](2026-11-24-sprite-light-data.md).

   ```toml
   light = """
   █████
   ██4██
   █4D4█
   ██4██
   █████
   """
   ```
5. **Named shininess and glow converted once at load, and one relief control** (`depth_scale`
   replacing the normals `strength` as what a file sets). Home: the sprite light-data plan.

## 7. Tests (behaviors)

- A flat-colored disc lit from the upper left is lighter on its upper-left rim than its lower right
  (shape from art works); a sprite with no lights in the scene draws byte-identical to today.
- Today (sub-plan 1): doubling a point light's distance quarters its contribution (inverse
  square); two lights add. Once 5.3b lands, this holds for the inverse-square profile only, and
  the default bell curve has its own test (5.3b's tests).
- A glowing color is unchanged under any light; a sprite's own light brightens a neighbor.
- Held-to-profile output never exceeds the sprite's profile budget; free output may.
- The same sprite, frame and light set give the same lit bytes twice and on every CI platform
  (golden); a cache hit returns the same object without recomputing.
- The lit-frame cache is listed in the process-state audit and emptied by the test harness.
- The owl demo: every owl file is unshaded (no baked light), the backups equal the pre-rework files
  byte for byte, the controls do what the demo's README says.

## 8. Open questions

1. ~~The demo's lighting controls~~: set by the owner (5.8); the exact keys are the sub-plan's.
2. Where emissive colors are named for the owls (5.4): in the demo's code per owl, from each owl's
   generator notes.
3. Measured cost targets (5.6), from the sub-plan's measurements.
4. ~~Whether lighting is on by default~~: decided (owner, 2026-11-23): on for every animated sprite
   in a lit scene, with a code-side opt-out; opt-in in the file waits for a format change.
