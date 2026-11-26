# Particles, fields and materials: physics building blocks for emergent effects — master plan

- **Date:** 2026-11-24
- **Status:** Approved in outline by the owner, 2026-11-24 (section 7). Nothing built.
- **Branch:** `feature/mascot-demo` (the owner: everything in this round stays on this branch).
- **Modeled on:** the sound engine's approach: its feature and implementation specs
  (`docs/specs/2026-11-02-sound-engine-feature-spec.md`, `...-implementation-spec.md`): primitives
  composed into instruments, one call to get a sound. And the instrument catalog
  (`plans/2026-11-07-instrument-catalog-expansion-design.md`): every entry sourced, built in
  batches by family, each tested by a measured property.
- **Related:**
  - the lighting master plan (`plans/2026-11-23-engine-lighting.md`), whose step runs in the
    same place in the frame;
  - the owls' forest (`plans/2026-11-24-engine-lighting-3-owl-forest.md`), the first scene to use
    these blocks;
  - `plans/future-work.md`, "Engine lighting follow-ups": Kelvin's fog and the water puddle, the
    first two effects;
  - "Refresh-aware rendering and fixed simulation" (`plans/2026-11-17-refresh-aware-rendering-and-fixed-simulation.md`),
    which the fixed step here depends on.

Marking: **(owner)** the owner decided it, in their words where useful; **(proposal)** mine, open
to change; **[Fact]** read from the repository; unmarked text explains or connects.

## 1. Intent

**(owner)** "Make a full plan of particles and fields physics work, similar to how we did for the
audio instruments, approach in the same way. We want fundamental building blocks that we can
compose into the final emergent effect; this is where the Tears of the Kingdom influences start
to take shape."

**(owner)** "If there's a better alternative to physics, we should consider it, but the fundamental
sort of composability idea should be considered. I want emergent behaviors, basically." So the
goal is emergence from composable parts; physical simulation is one way to get it, weighed
against the others in section 2.1.

The first example, **(owner)** 2026-11-24: Kelvin's fog should not be drawn into his sprite. "The
fog gets added as a physics emergent property due to how absolutely frigid Kelvin [is] compared
to the air around him."

**The influence.** Nintendo described the chemistry engine of *Breath of the Wild*, which *Tears
of the Kingdom* builds on, at GDC 2017 ("Change and Constant: Breaking Conventions with The
Legend of Zelda: Breath of the Wild", Fujibayashi, Takizawa and Dohta). It runs beside the
physics engine and keeps a few general rules instead of scripted cases. Elements (fire, water,
ice, electricity, wind) change the state of materials; elements change each other; materials do
not change each other. The team prototyped those rules in a 2D top-down game first, which is the
"2D prototyping engine" `glitchygames/physics/__init__.py` names. Emergence comes from general
rules meeting: a game never scripts "Kelvin makes fog", it states that he is cold, that the air
holds water, and that cold air holding water condenses. (The talk's content is cited from memory
here; sub-plan 0 checks it against the published talk before any code cites it.)

### 1.1 What exists today [Fact]

- `src/glitchygames/physics/` (720 lines): `PhysicsBody` (position, velocity, mass, a list of
  behaviors summed as forces, then constraints), the behaviors `GravityBehavior`,
  `AccelerationBehavior` and `FrictionBehavior`, the constraints `BoundsConstraint` and
  `GroundConstraint`, and protocols. Used by Brave Adventurer's and Clockwork Keep's players; the
  debug overlay has a physics panel.
- No particles, no fields, no materials, no rules. Every effect in the games today is drawn into
  sprite frames (Kelvin's fog, Cinder's embers) or by game code.
- The lighting core (`src/glitchygames/lighting/`) runs as an engine step after logic and before
  the repaint, caches by quantized keys, and declares per-sprite properties (glow) in code, with no
  sprite format change. This plan reuses all three patterns.

### 1.2 Vocabulary

| Word | Meaning | The sound engine's counterpart |
|---|---|---|
| **particle** | a tiny short-lived point with a position, velocity, age and look; never a game object of its own | a sample |
| **emitter** | where and how fast particles are born: a point, a line, an area, a sprite's outline | a wave or noise source |
| **curve** | a value over a particle's life (size, color, opacity, drag) | an envelope |
| **field** | a quantity over space on a coarse grid: scalar (temperature, water vapor, smoke) or vector (wind) | a modulation source |
| **operator** | what a field does each step: spread (diffusion), carry (advection), relax to the air's value, rise when hot (buoyancy) | a filter |
| **material** | what a sprite or tile is made of: temperature, how fast it takes or gives heat, whether it burns and at what temperature, how wet it is, whether it conducts | an instrument's body |
| **element** | fire, water, ice, electricity, wind: a state a material or a place can be in | — |
| **rule** | a general law: "where temperature is below the dew point and there is water vapor, it condenses" | — |
| **effect** | a composition of the above, as data: emitters, curves, the fields read and written, the rules, the look | an instrument |
| **phenomenon** | a catalog entry: a named effect with a sourced, measurable signature (rain falls at its terminal speed) | a catalog instrument |

## 2. Goals, non-goals, anti-goals

**Goals**

1. A small set of building blocks (particles, emitters, curves, fields, operators, materials,
   elements, rules) that compose into effects as data, the way waves, envelopes and filters
   compose into instruments.
2. One call to put an effect in a scene, with live parameters, like `audio.sound(...)`.
3. A phenomenon catalog, built family by family as the instrument catalog was: every entry
   sourced, every entry tested by a measured property.
4. Emergence: effects arise where rules meet (cold plus water vapor makes fog; heat plus fuel
   makes fire, which heats the air, which rises and carries smoke), not from scripts per case.
5. Smooth on a Pi 5 within a stated budget, and on the Mac; frame-rate independent; replays draw
   the same.
6. Lit by the lighting core, and able to light: an ember carries a light.

**Non-goals (this plan)**

- Full fluid simulation at pixel resolution, cloth, soft bodies, rigid-body stacking and
  breaking. The catalog's "cannot make yet" table records what would need them.
- GPU shaders (pygame has none usable in the browser or on the Pi; lighting's non-goal too).
- Particles as sprite-format art beyond tiny looks (a puff, a spark): effects are code and data.

**Anti-goals** (failures even if they work)

- An effect painted into a sprite's frames when the blocks can make it (today's Kelvin fog).
- A class per phenomenon: a hundred effect classes that each do their own physics, the
  equivalent of "hundreds of instruments that all sound like the same three timbres".
- A force written twice: once for bodies and once for particles. One definition, evaluated for a
  body or for an array of particles (the owner's rule: one shared code path).
- Behavior that depends on the frame rate (smoke rising faster at 120 Hz).
- An effect that takes the Pi below its frame rate instead of degrading its own detail.
- A gameplay outcome (a bridge burning through) that differs between platforms.

### 2.1 Approaches: where emergence comes from

Four ways to get emergent behavior from composable parts, each tried on the plan's first
example (Kelvin, at -40, in humid night air, with a lantern nearby):

- **A. Physical simulation.** Continuous fields (temperature, vapor, wind) on a grid, advanced by
  physical operators (diffusion, advection, buoyancy), with particles for the look. Kelvin cools
  the air around him; the vapor there passes the dew point; fog forms and drifts on the wind,
  thinning as it warms. Faithful and smooth, and the catalog can be checked against real
  measurements. But floating-point fields differ in their last bits between platforms, so
  gameplay outcomes would not replay across them, and getting a rule like "fire spreads to dry
  grass" out of heat equations takes tuning, not a rule.
- **B. Cellular automata** (the falling-sand family: *The Powder Toy*, *Noita*). The world is a
  grid of cells, each holding a material and its state as small integers; each step, every cell
  changes by rules over its neighbors ("a water cell next to a fire cell becomes steam, the fire
  goes out"; "a cell colder than freezing beside vapor becomes fog"). Rules are data and compose
  freely; a few rules meeting produce behavior no rule states, which is the most direct form of
  emergence. Integer, so it replays exactly on every platform, and cheap with numpy at a coarse
  grid. But it is blocky at coarse cells, and continuous things (a warm glow fading with distance,
  a breeze) are awkward as discrete states.
- **C. Agents with local rules** (boids, Reynolds 1987; ant trails). Each creature or particle
  follows a few rules about its neighbors (stay close, don't crowd, follow the light). Swarms,
  flocks and trails emerge. It suits living things (a firefly swarm, moths around the light,
  birds), not substances (fog, fire, water).
- **D. A hybrid, each layer doing what it does best (recommended).**
  - **Rules on a cell grid (B) are the chemistry layer**, where emergence lives: materials and
    elements as integer states, BotW's three rules as cell rules. Deterministic on every platform,
    so gameplay chemistry (a bridge burning through) can come later without a second design.
  - **A few continuous fields (A)** only for what must be smooth: temperature and wind, which the
    cell rules read as thresholds ("colder than the dew point") and which drift and spread.
  - **Agents (C)** for creatures: the firefly's wandering, a swarm later.
  - **Particles are only the look:** drawn from the cells and fields (fog cells shed wisps; fire
    cells shed embers), never the simulation itself.

  On Kelvin: his material is cold, so the temperature field near him drops; cells there holding
  vapor pass the threshold and become fog cells by rule; fog cells shed drifting wisps. Bring a
  lantern (or a campfire, or a warm-blooded owl) close and its warmth lifts the temperature, so fog
  cells there turn back into vapor: a clear pocket around the lantern that nobody scripted. The
  firefly would not do it: its light is cold light (see 3.5), bright but giving off essentially no
  heat, so the fog stays around it; the same rules give the right answer for both.

**(owner, 2026-11-24)** D: "Yes, that's where the emergence should come from." The rest of this
design is written as D: one integer cell grid holds the cells' states and the smooth quantities
(3.4, 3.5); agents are a behavior kind (3.6); particles are the look (3.2).

## 3. Design

### 3.1 Layers

```
effects catalog ── phenomena: sourced, tested by signature (rain, fog, fire, ...)
      │ composed from
effects ─────────── data: emitters + curves + fields read/written + rules + look
      │ built on
blocks ──────────── one integer cell grid (states + quantities) · operators · materials ·
                    rules · agents · particles · emitters · curves
      │ advanced by
the environment step ── fixed integer substeps from served dt; caps by configured level;
                        after logic, before world-sprite positioning
      │ drawn by
drawing strategies ── particles and fields onto sprites (one per effect first, N planned);
                      lit, and lighting, through the lighting core
```

### 3.2 Particles

- **(proposal)** A particle pool per effect instance: arrays, one per property (positions,
  velocities, age, lifetime, size, color index, and whatever the effect's curves need), with a
  fixed capacity, advanced all at once with numpy. No Python object per particle.
- **How particles reach the screen is a drawing strategy, not a rule of the system** (owner,
  2026-11-24: "I don't think I want that to be a constraint of the system, but we should start
  with 1 and measure, but plan for N"). The simulation never knows how it is drawn; a drawing
  strategy turns an effect's particles into sprites:
  - **one sprite per effect** (built first): the effect is a world sprite with a stable id that
    draws all its particles in one batch. Cheapest; the particles have no ids of their own;
  - **N sprites per effect** (planned for, built when measured or wanted): each particle, or each
    group of particles (a cluster, a region of the effect), is its own sprite with its own id, so
    each can be seen by the debug overlay, the AI's introspection and replay comparison. Sprites
    drawn from a pool, so no sprite is made or freed per particle per frame.

  The strategy is chosen per effect (a field of the effect's data), so the same effect can be
  drawn either way and the two measured side by side on the Mac and the Pi 5 (sub-plan 1's
  benchmark measures one sprite against N at the same particle count). Every-object-is-a-sprite
  holds either way: the effect is a sprite, and with N its particles are too.
- **Stable rects** (my call): a one-sprite effect sits at its emitter's anchor with a fixed maximum
  extent the effect declares; particles move inside it and are clipped at its edge. Its rect then
  changes only when its anchor moves, so the engine stays the only writer of a world sprite's
  rect. With N sprites, each particle sprite's rect follows the integer simulation, which is the
  same on every platform (3.8), so recordings still replay; a scene choosing N for a cosmetic
  effect accepts that its goldens record those particles.
- **Looks:** a particle is drawn from a tiny frame (a 1x1 dot, a 3x3 puff, a 5x5 spark) chosen by
  its age through a curve, in the sprite's profile palette, at the scene's scale.

### 3.3 Emitters and curves

- **Emitter shapes:** point, line, circle, rectangle, a sprite's opaque pixels or outline (Kelvin
  emits from his outline), each attached to a world point or to a sprite (following it).
- **Rates:** continuous (per second), bursts, and driven by a field or a parameter (fog emitted
  in proportion to how far below the dew point the air next to Kelvin is).
- **Triggered by a sprite's animation** (my call): a burst can fire on a named frame of the
  attached sprite's animation (Kelvin's breath puffs on the frames his baked fog used to puff on,
  so his laugh still puffs with each laugh).
- **Initial values** drawn from distributions (a range, a cone of directions) through the
  effect's own named random stream (`random_stream('effect.<name>.<instance>')`).
- **Curves:** piecewise-linear over normalized age, for size, opacity, color index, drag. A new
  curve type: the live sound parameters' curves (`audio/live_controls.py`, `CURVES`) map one
  range to another and their smoothing counts audio samples, so neither fits as is. The
  piecewise type is written to serve both later (a live sound parameter could use it), not
  copied.

### 3.4 Fields

- **(owner, 2026-11-26) Sources come from colors; this plan computes the fields** (the light-data
  plan's decisions 52-54, `plans/2026-11-24-sprite-light-data.md`): a sprite file stores each
  per-color property (heat, radiation, later charge and magnetism) as a source level, 16 levels
  `0`-`F`, never a field. Every field is computed here, over the sprites and their surroundings on
  this grid, by one of two shared paths:
  - **instant** fields (radiation first, then charge and magnetism; light's gameplay level in
    sub-plan 7) are rebuilt each tick from where the sources are now, by adding one precomputed
    stamp per source level (the field's tables hold its falloff, its sign and what blocks it);
  - **build-up** fields (heat first, later pressure) take their sources' input each tick and
    spread by one fixed integer step, the flux-form operators below.
  Each table is benchmarked against direct computation, and kept only where it wins (decision 54).
- **One grid for the cells and the fields** (my call): 4 world pixels per cell at 1x (set per
  scene), covering a region (the scene's world, or later a window around the camera). The forest
  (320x180 native pixels) is 80x45 cells, 3,600 in all; Kelvin's 32-pixel figure covers 8x8 cells,
  so a lantern's clear pocket is several cells across, not one. Not falling-sand fine: at 1-2
  pixels a cell the Pi could not afford the rules every step.
- **The cell size goes down to sub-pixel, as movement does** (the owner, 2026-11-24: "Make the
  quantization work down to sub-pixel operations like we do for movement"). Movement keeps float world
  positions and snaps only when drawing (`glitchygames.pixel_snap`, `PixelSnapMode`); the grid follows
  the same idea in fixed point:
  - **world positions in fixed point** for the physics: sub-pixel units of 1/256 of a world pixel
    (whole numbers, so the same on every machine), converted from a sprite's world position by one
    shared, tested rounding rule;
  - **the cell size is configurable** (the owner: "But allow it to be configured"): a scene declares
    its default (`PHYSICS_CELL_SIZE`, in world pixels like the option, fractions allowed; one unit
    for both, converted once to 1/256-pixel units internally: the config-format audit, 2026-11-25,
    I4), and an explicit option overrides it
    (`--physics-cell-size`, in world pixels, fractions allowed, for example `0.5`), documented with
    the engine's options; any size: 4 pixels (1,024 units), 1 pixel
    (256), or below a pixel (128 is half a pixel). **The engine's default is 4 world pixels per cell** (the
    owner: "Defaulting to our 4-pixels-per-quant"), for every scene that declares nothing;
  - **a source covering cells partly writes into each by its covered area**, as integer weights
    that sum exactly to the source's total (the remainder given to cells by a fixed order), so
    conservation stays exact at any cell size;
  - **drawing a grid** (the debug panels, QuickLook) maps each cell to the screen through the scene's
    pixel snap mode, as sprites are, so sub-pixel cells draw consistently with sub-pixel movement;
  - **cost:** cells grow with the square of the resolution (the forest is 3,600 cells at 4 pixels,
    57,600 at 1 pixel, 230,400 at half a pixel), so the cell size is part of the per-platform detail
    level (a configured setting, never measured load, per 3.7): finer on the Mac, coarser on the
    Pi 5, measured against the 3 ms budget; a gameplay grid must use the same cell size on every
    machine a recording replays on, so the cell size is recorded with the run and a replay uses the
    recorded size (unlike a presentation option, it changes gameplay: a finer grid spreads heat
    differently, so it is never a graphics knob a viewer may switch).

- **Platform-tuned or pinned** (the owner, 2026-11-24: "this will allow different levels of tuning on
  different games and platforms"): a game either lets each platform's detail level choose the cell
  size (the default) or pins it (`PHYSICS_CELL_SIZE_PINNED = True`), so its physics is the same on
  every machine. Platform-tuned physics differs slightly between machines in live play (recordings
  still replay exactly, since each carries its size); a game whose mechanics must match everywhere
  (competitive or speedrun-sensitive) pins it.

- **Every quantity is an integer per cell** (my call, closing the platform gap the check found):
  - temperature in hundredths of a kelvin (int32; absolute zero is 0, so no temperature is ever
    negative), the scale the sprite format's named `Heat` levels map to (the owner, 2026-11-24: a
    scale anchored at absolute zero lets the models grow more accurate later without changing any
    file, since files hold only the names);
  - water vapor, fog, smoke and fuel as amounts 0-65,535 (uint16), so fog is a density, not an
    on/off state: it thickens and thins gradually and is drawn smoothly;
  - wind as small integer cell-to-cell flows per step.
  Elementwise floating-point arithmetic is exact across platforms, but the formulas this plan
  needs (the dew point's exponentials) and summation order and fused multiply-add on the Pi's
  processor are not; integers sidestep all of it. The dew point is a lookup table
  (temperature to saturation vapor amount) generated from the Magnus formula once and committed
  as data, with a test that regenerating it gives the committed values.
- **Operators**, each from one grid to the next, all in **flux form** (an amount leaves one cell
  and arrives in its neighbor), so a closed region's total is exactly conserved:
  - diffusion (heat spreading, smoke and fog thinning), integer flux per face, substepped to stay
    stable;
  - advection (wind carrying vapor, fog, smoke and heat), integer upwind flux. Not Stam's
    semi-Lagrangian scheme ("Stable Fluids", SIGGRAPH 1999): it is stable but interpolates, so it
    neither conserves nor keeps integers;
  - relaxation toward the air's value (a cooled cell warms back up; an exchange with the air,
    counted as a flux to the outside, so totals still balance);
  - buoyancy as a rule, not a pressure solve: a cell warmer than the one above it trades places
    with it in part (an upward flux of heat and what the air carries). No pressure projection,
    so the wind field is prescribed (a scene's breeze plus gusts from a named stream, made
    divergence-free by construction), not simulated;
  - sources and sinks (Kelvin draws heat; a fire gives heat and smoke).
- **Sampling** for drawing and for forces is bilinear, in floating point, after the step (the
  look only).
- **Drawn fields:** a density (fog, smoke) is drawn as one sprite: the grid upscaled smoothly,
  dithered to the profile's palette and opacity steps. Fog reads as fog without a particle per
  wisp, and particles are added only where they help (wisps at the fog's edge).

### 3.4b Air pressure and elevation

**(owner, 2026-11-24)** "I guess we should have a barometric pressure situation, too? I'd say default
is sea-level and we could quantize this on a topological map, or something, too? Just having the
mechanics in the physics engine will open up possibilities."

- **Pressure is a quantity per cell, in whole pascals** (int32), on the same grid. The default is
  sea level, 101,325 Pa, so a scene that says nothing behaves as today.
- **Elevation sets it:** a scene may declare an elevation map, a coarse grid of heights in meters
  (a topographic map), quantized like the cell grid, so a mountain scene's cells sit at lower
  pressure. The barometric formula (pressure falling with altitude, about 12% per kilometer near sea
  level) is applied once through a lookup table generated and committed as data, as the dew point's
  is, so it stays integer and identical on every machine. Weather can add a scene-wide offset (a
  storm's low pressure) as a parameter.
- **Not the sprite format's `heights`:** a sprite's height grid shapes its surface for lighting
  (presentation, per pixel); the elevation map is the scene's terrain for physics (gameplay, per
  cell). Two different things, never mixed.
- **What it opens up**, through the existing rules rather than special cases:
  - condensation and fog: saturation depends on pressure, so the dew-point table takes pressure as
    a second input, and fog forms differently up a mountain;
  - boiling: water boils at about 100 °C at sea level and about 70 °C on a high peak, so a pot boils
    sooner at altitude;
  - fire: thinner air burns weaker (oxygen scales with pressure);
  - wind: air flows from high pressure to low, so a pressure difference between cells can drive the
    wind flux as a conservative flux of its own, an option beside the prescribed breeze (no pressure
    solve needed);
  - creatures and gameplay: altitude sickness, a balloon rising until it matches the air, a sealed
    room that holds its pressure.
- **Named levels for files**, if a sprite ever declares pressure (a sealed tank): a StrEnum like
  `Heat`, anchored at a physical zero (vacuum, 0 Pa) for the same reason the owner gave for absolute
  zero: the models can grow more accurate without changing any file. Not needed for the first
  sub-plans; recorded so the scale is chosen right from the start.
- **Order:** with the cell grid (sub-plan 2), as one more integer quantity; the effects arrive with
  the rules (sub-plan 3).

### 3.4c Electric and magnetic fields, separate, interacting

**(owner, 2026-11-24)** "How about quantized electro-magnetism or quantized electrical and quantized
magnetic fields? I kind of like the idea of them being separate but figuring out how to make them
interact in fun ways."

Two more integer quantities on the same grid, kept separate, coupled only by a few stated laws
(a simplified, game-sized version of how they really couple), so the fun comes from rules meeting:

- **Electric:** charge per cell (whole units; a charged sprite writes it, like heat) and the
  electric potential it makes, found by a fixed number of integer relaxation passes per substep
  (a Poisson-style smoothing, the same count every step, so it is exact and the same on every
  machine). Current is charge moving between neighboring conductive cells, from high potential to
  low, as a conservative flux (charge is neither made nor lost by moving, the same conservation test
  as heat).
- **Magnetic:** in a 2D world seen from above, a magnetic field made by currents flowing in the
  plane points straight out of it, so it is one signed whole number per cell (out of the screen or
  into it), not a vector. Permanent magnets write it directly (a magnetized sprite, like heat);
  currents add to it (a loop of current makes a field inside the loop).
- **The couplings (the fun):**
  - **Current makes magnetism:** a current through a coil of conductive cells makes a field inside it,
    an electromagnet that switches off with the current.
  - **Changing magnetism makes current:** a magnet moving past a conductive loop changes the field
    through it and drives a current around it (induction), a generator, so a spinning magnet
    lights a lamp.
  - **Magnetism steers moving charge:** a charged particle crossing a field curves (sideways to its
    motion, by the field's sign), so sparks spiral, and a beam bends past a magnet.
  - **Magnetism pulls iron:** a magnetic material is pulled toward stronger field (BotW's Magnesis
    from the bottom up), and a body (`PhysicsBody`) gets that force through the shared
    force path.
  - **With the chemistry:** water conducts and metal conducts (BotW's rules); a current through a
    resistive material heats it (joins the heat field: a glowing filament, a fuse that blows); heat
    above a material's Curie point removes its magnetism; lightning is a large discharge along the
    best conductive path.
- **Materials gain:** conductivity (insulator, conductor, superconductor), magnetic kind
  (non-magnetic, iron-like that a magnet pulls, a permanent magnet with a strength and sign), and
  charge. In sprite files, per glyph, like heat: `[physics.charge]` and `[physics.magnetism]` with
  named levels anchored at a physical zero (no charge, no field), so the models can grow more
  accurate without changing a file (the owner's absolute-zero reasoning).
- **The cast already fits:** several owls are named for electrical units and parts (Farad,
  Henry, Ohm, Watt, Joule, Diode, Relay, Fuse, Ferro, Hertz): Ferro's feathers
  magnetic, Farad holding charge, Fuse blowing under current, Henry's coil an electromagnet; each a
  first test scene for a coupling.
- **Determinism and cost:** everything is integer, with a fixed number of relaxation passes; the
  forest's 80x45 grid is 3,600 cells, so a few passes per substep is cheap; measured against the Pi 5
  budget (3 ms) in its sub-plan.
- **Presentation versus gameplay** (lighting 5.8b): the fields are gameplay; sparks, arcs and glows
  drawn from them are presentation (cast light from a spark is switchable; the current is not).
- **Order:** after heat and the rules (sub-plan 3), as their own sub-plan (proposal: "fields: electric
  and magnetic"), electric first (charge, potential, current, heating), then magnetic (permanent
  magnets, pull), then the couplings (electromagnets, induction, steering).

### 3.4d Nuclear effects: decay, radiation, fusion and fission

**(owner, 2026-11-24)** "We also need the strong and weak nuclear forces?" Decided: model their
effects, not the forces (the owner: "Yes"; radiation: "Yes"; fusion and fission: "Yes").

- **Why not the forces:** the strong force acts across about a femtometer (10^-15 m) inside nuclei,
  the weak force shorter still; at the scale of an owl or a lantern neither pushes anything visible.
  What they produce at our scale is effects, which fit the rules-on-a-grid model as BotW's elements
  do.
- **Radioactive decay** (the weak force): a material with a half-life gives off radiation and slowly
  becomes another material (transmutation, a fit for the alchemist owls, Athanor and Retort). Decay is
  random in nature, and derives from the game's seed (the owner, 2026-11-24: "this should derive back
  to the game seed - open to flexibility for clever solutions though"). **(proposal)** Counter-based
  randomness: whether cell (x, y) decays at substep n is a hash of (the game seed, the stream's name,
  x, y, n) compared with the material's decay chance per substep. Same seed, same cell, same moment,
  same answer: independent of the order cells are visited (vectorized with numpy, identical results),
  local (a new stone elsewhere changes nothing here), stateless (a replay can compute any moment
  directly), and still changed by `--random-seed`. The same per-cell randomness can serve other
  rules later (flicker, ignition, gusts). The hash is integer-only and fixed in the code, with a test
  pinning known outputs so it never changes silently.
- **Radiation:** a new integer quantity per cell, falling off with distance and blocked by dense
  materials (a shielding property). It warms what absorbs it (joins the heat field), ionizes air so
  it conducts (joins the electric field, 3.4c: a spark jumps more easily near a radioactive stone),
  and makes some materials glow (self-glow, art; any light that glow casts is presentation).
  **(owner, 2026-11-26) Radiation is planned now, as the first instant field:**
  - **Sources:** `[physics.radiation]` per glyph in sprite files (the light-data plan's 2.2c): 16
    levels on the plain scale, `0` (`none`) not a source, `F` (`lethal`) the strongest, each level
    √2 stronger than the one below (strength 1 at `trace` to 128 at `lethal`, reach 1 to 11 cells at
    the default 4-pixel cell). Strengths are integers in fixed point, in one table.
  - **The field:** rebuilt each tick, never accumulated: the grid is cleared, and each source cell
    adds its level's stamp, a precomputed square of falloff values at most 23 x 23 cells
    (inverse-square from the source, cut where it falls below the lowest level), integer, built once
    per level and cell size.
  - **Shielding by material** (the owner, 2026-11-26: "the obvious thing is to use the material
    type to augment, so like 'lead' would diffuse radiation differently than 'wood'"; option C):
    radiation travels in straight lines and is weakened by every cell it crosses, by that cell's
    material: a per-material shielding table (a lookup: wood a little, stone more, lead almost
    all). Each stamp offset keeps, precomputed once per cell size, the list of cells on the
    straight line back to its source; at run time the dose at an offset is the stamp's value
    reduced by the shielding of the cells on that line. Until materials exist (sub-plan 3), a cell
    is open or solid, from the grid's solid mask (the sprites' collision data,
    [Collision data in sprite files](2026-11-25-collision-data-design.md)), and solid shields
    fully, so the first field behaves as full blocking. Tests: a wall of each material between ore
    and a cell lowers the dose by its table value; the dose behind lead is below the dose behind
    wood; an open line gives the stamp's value exactly; the precomputed lines equal a direct
    trace; the benchmark of lines against tracing (decision 10).
  - **Use:** the engine computes the field and nothing more; a game reads a cell's value and
    decides what it does (for example, draining health near glowing ore). The warming, ionizing and
    glow above join with materials (sub-plan 3) and the electric field (3.4c).
  - **One builder:** the instant-field builder is shared; charge and magnetism reuse it with their
    own tables (a centered scale and a sign, decision 52).
- **Fusion and fission** (the strong force's binding energy): reactions as rules. Enough heat and
  pressure (3.4b) fuse light material; a chain reaction splits heavy material; each releases a great
  deal of heat and radiation.
- **Materials gain:** half-life and what the material decays into; radiation shielding; fissile and
  fusible kinds. In sprite files, per glyph, like heat (`[physics.radiation]` with named levels
  anchored at a physical zero, none), if a sprite needs one.
- **Determinism, presentation:** integer quantities, named streams; radiation and its heat are
  gameplay; a radioactive glow is self-glow (art); its cast light is presentation (switchable).
- **Order (owner, 2026-11-26):** radiation's field comes first, in sub-plan 2, as the first
  instant field; decay, fusion and fission come after electric and magnetic fields (3.4c), from the
  same blocks.

### 3.5 Materials, elements and rules (the chemistry layer)

- **Materials** are declared in code per sprite class or file, like glow (the owner reversed "no
  sprite format change" on 2026-11-24: heat by glyph is in sprite files, `[physics.heat]`,
  `plans/2026-11-24-sprite-light-data.md`; other properties stay code-side until a plan moves them): temperature, heat capacity, conductivity, ignition temperature, fuel, wetness, whether
  it conducts electricity, freezing point. A sprite with a material exchanges heat with the
  temperature field under it.
- **Light and heat are separate properties** (the owner's question, 2026-11-24: "Do fireflies put off
  heat in reality?"). A firefly makes cold light: bioluminescence (luciferase oxidizing luciferin)
  turns the reaction's energy straight into visible light, about 41% of reactions giving a photon
  (Ando et al., *Nature Photonics*, 2008) with almost no heat or infrared, where an incandescent bulb
  turns about 90% into heat. So a material declares its light (if any) and its heat (if any)
  independently: a firefly is bright and cold, a candle bright and warm, a stove dark and hot. A test
  pins it: a cold light source in fog leaves the fog in place; a warm one clears a pocket.
- **Elements** are states a material or a field cell can be in: burning, wet, frozen, charged,
  windy. The three rules from the influence (1) are the design's own:
  1. elements change materials (fire sets wood burning, cold freezes water);
  2. elements change each other (water puts out fire and makes steam, fire melts ice);
  3. materials never change each other directly; only through elements and fields.
- **Rules are data:** a condition on field and material values, and what happens: change state,
  write to a field, start an emitter. Condensation, the rule behind Kelvin's fog: where the
  temperature is below the dew point for the water vapor present (the Magnus formula; sub-plan 0
  cites a source), vapor condenses into fog at a rate set by how far past saturation it is, so fog
  grows and clears gradually instead of popping at a threshold.
- **On the same grid, as integers** (approach D): each cell holds a material and its element
  states as small integers beside its quantities; rules are neighborhood rules, evaluated
  vectorized (numpy, whole-grid masks per rule), double-buffered so a step reads only the last
  one, in a fixed order (the rules' order is part of the data, never dictionary order).
  Everything is integer, so the chemistry is identical on every platform. Material sprites write
  into the cells under them.
- **Cells change state; quantities flow; materials do not move** (my call). Moving materials cell
  to cell (sand falling, water pouring, the falling-sand games' behavior) collides when
  vectorized: two cells move into one and material is lost or doubled. Here only quantities move,
  by flux, which conserves. Moving materials (granular flow, pouring water) is in the "cannot
  make yet" table; it would need checkerboard partitioning with order-independent conflict
  resolution.

### 3.6 Forces and behaviors, shared

- **Today [Fact]:** the `PhysicsBehavior` protocol returns a force, but two of the three existing
  behaviors do not: `AccelerationBehavior` and `FrictionBehavior` set the body's velocity
  directly and return (0, 0), so the result depends on the order behaviors run
  (`physics/behaviors.py`). `FrictionBehavior` multiplies velocity by (1 - coefficient) on every
  call whatever `dt` is, so it slows a body twice as fast at 120 frames a second as at 60: a bug
  (reported to the owner, 2026-11-24).
- **(proposal)** New behaviors are written array-first: each computes forces for many particles
  from arrays (gravity, drag, buoyancy, wind, wander, attraction), and its body form calls the
  array form with one row. One definition per force; a test checks a body and a one-particle
  array get the same force.
- **The existing three are converted in this work, first** (owner, 2026-11-24: the physics
  integration, refactoring and planning go together). Sub-plan 1's first task moves gravity,
  acceleration and friction onto the shared array form, as forces (or as explicit velocity
  steps, run in a stated order, where a force cannot express them), and makes friction depend on
  `dt` (damping per second, not per call). It is the one task that changes existing motion:
  Brave Adventurer's and Clockwork Keep's players move slightly differently wherever the served
  frame time is not exactly 1/60 s, so their goldens differ. Each difference is explained
  (`ExpectedDifference`, as the golden-traces rule asks) or re-recorded as a reviewed step, and the
  task lands as its own commit so its golden changes are reviewed alone. Its bug record:
  `bugs/<date>-friction-slows-bodies-faster-at-higher-frame-rates.md`.
- **Agents** (approach C) are behaviors too: the firefly's wander is one. It is written in the
  demo first (the forest part) and moves into the engine in sub-plan 1, as the forest plan says,
  once particles are its second user.
- **One clock for agents and particles:** they advance at the environment's fixed substep, so
  one wander gives the same path for a firefly body and a particle. The firefly's body is then
  advanced by the environment step, not by `dt_tick` (it collides with nothing, so the pose rule
  is unaffected).

### 3.7 The environment step, and time

- **In the frame** (my call): right after logic (`Scene.dt_tick`) and before world-sprite
  positioning, so the engine positions effect sprites in the same frame they moved (it stays the
  only writer of a world sprite's rect). The lighting step (`Scene.light_sprites`, inside the
  render) comes later, unchanged. **(proposal)** An engine step, `Scene.simulate_environment()`,
  run by the SceneManager; a scene with no effects returns at once.
- **Fixed substeps, counted in integers** (the owner's decisions of 2026-11-25, after the light-data
  audit round 7, replacing the earlier "one shared accumulator with `host.py`"). The tick is an
  EXACT 1/60 s (the config-format audit, C1: a rounded 16,667 µs tick drifts). Game time is always
  60 ticks a second. **Two jobs are kept apart:**
  - **The pacer decides when frames are shown, and stays exactly as it is.** `host.py`'s
    `TickPacer` locks whole ratios (60 FPS frames on 60, 120 and 240 Hz displays run on exactly
    every one, two or four display ticks, with no accumulator, `host.py:370-378`), which is the fix
    for the 120 Hz browser judder: an accumulator's leftover drifts to its threshold and then each
    tick's jitter decides the frame (`bugs/2026-11-20-browser-frames-juddered-at-120-hz.md`). Only
    other ratios (60 FPS on 144 Hz) use its seconds accumulator, which re-anchors after a stall
    (`host.py:433-444`). There is no integer accumulator in `host.py` to share (the light-data audit
    round 7, R7-I1), and nothing here changes the pacer.
  - **The tick counter only counts, and never paces.** It reads the pacer's refresh count:
    - **At a fixed refresh rate,** it counts refreshes, not measured time: `ticks = refreshes * 60
      // refresh_rate`, in integers. That gives the owner's gear table exactly, and no timing jitter
      can produce a frame of 0 ticks then one of 2:

      | Display | Frames per tick | Ticks per frame, from the formula |
      |---|---|---|
      | 30 Hz | 1:2 | 2, 2, 2, ... |
      | 60 Hz | 1:1 | 1, 1, 1, ... (today's 1:1 gear) |
      | 120 Hz | 2:1 | 0, 1, 0, 1, ... (a tick every other refresh) |
      | 240 Hz | 4:1 | 0, 0, 0, 1, ... |
      | 144 Hz | 2.4:1 | from refresh 1: 0, 0, 1, 0, 1, 0, 0, 1, 0, 1, ... (ticks after 3, 2, 3, 2, 2 refreshes, repeating every 12 refreshes, 5 ticks; R7-m4's phase) |

      The table's rows above 60 Hz are reached only when the game's frame rate follows the display
      (a refresh-aware target, `plans/future-work.md`, "Refresh-aware rendering and fixed
      simulation"); today the target is 60.01 FPS on any display, so the counter counts frames at
      that rate (R7-m4). Sprites moving whole steps per tick step at 60 Hz on a faster display until
      something draws them interpolated; only particles are planned to be (below).
    - **A dropped frame** still advances the refresh count, so its tick runs in the next frame (the
      owner's frame skip; animation skips frames the same way, the sprite light-data plan's 4.7 item
      4, "frame skipping when behind").
    - **Variable refresh (no fixed rate):** the counter counts served time in integer microseconds,
      with **one rounding rule, floor**, for both served time (`served = floor(seconds * 1_000_000)`,
      the shared `clock.py` conversion) and tick boundaries (tick n starts at
      `floor(n * 1_000_000 / 60)`): mixed rounding (half to even for served time, ceiling for tick
      starts) made exact frames land 1 µs early and run 1, 0, 2 ticks at 60 Hz (R7-C1).
    - **Pause:** ticks stop (the counter does not count while the scene is paused or switched away).
    - **The catch-up limit** (the owner agreed the controller's suggestion): up to 0.25 s behind
      (`CATCH_UP_LIMIT_TICKS = 15`), the owed ticks are caught up fully, at most
      `MAX_TICKS_PER_FRAME = 4` per frame, the rest carried to the next frames; more than 0.25 s
      behind, the owed ticks are dropped, as the pacer drops owed time today (`host.py:442-444`).
      Both are named engine constants. Recordings store the ticks that ran each frame, so replays
      match exactly. This one engine rule replaces the per-game `MAX_FRAME_SECONDS` caps (0.05 s in
      Zombies, `neighborhood.py:291`, and Clockwork Keep, `clockwork_keep/game.py:219`): those games
      today slow down past a 50 ms frame; under the rule they catch up to 0.25 s. Their goldens are
      measured first, and any divergence goes to the owner before anything is re-recorded. This also
      answers which time the tick counts (R7-I2): the scene's refreshes (or its served time at
      variable refresh), pause-aware, one per scene.
  - **Which ticks a frame runs** (R5-m4, R6-m3): tick n covers [start of n, start of n + 1), tick 0
    starting at 0 µs; the frame runs the ticks the counter newly counted (tick 0 included), at most
    `MAX_TICKS_PER_FRAME`; the simulation is never ahead of the counted time.
  - **Tests:** per-frame tick sequences at exact 30, 60, 120 and 144 Hz equal the table; jittered
    served times at variable refresh (a fresh seed plus saved failing seeds) never alternate 0 and 2
    around a steady 60 Hz; a dropped frame's tick runs next frame; pause stops ticks; a 0.2 s hitch
    catches up 12 ticks over three frames, a 1 s hitch drops what is past 0.25 s; recordings carry
    the ticks run and replay identically. (The earlier test "the tick count after N seconds is exactly
    60·N" passed for every rate even when per-frame patterns were wrong, R7-C1; it is withdrawn.)

  Animation keeps frame durations in integer microseconds (the light-data plan's Task 0b; 574 of the
  owls' 1,301 frame intervals are not whole sixtieths); what gameplay reads at a tick is the frame
  recorded for that tick (the light-data plan's 4.7 item 4: a sprite's logic-phase update records,
  for each scene tick the frame runs, the frame showing at that tick's start), so frames need not be
  whole ticks. This is the first concrete user of the fixed-simulation plan's
  idea; sub-plan 1 builds only what the environment needs and leaves the game loop as it is.
- **One simulation tick for every gameplay quantity over time** (the owner, 2026-11-24: "all of
  these mapped values should probably use the physics tick"). The fixed substep is not only the
  environment's: every value that changes gameplay over time advances on the tick, not by the
  frame's `dt` (animation frames excepted: their durations stay in integer microseconds, and
  gameplay reads the frame a sprite's logic-phase update recorded for each tick). Known users, from the quantity inventory
  (`.ledger/triage-tools/quantity-inventory/inventory.md`) and the friction fix:
  - `PhysicsBody` and its behaviors. Friction becomes one multiply by `(1 - coefficient)` per tick
    again, with no `pow` and no `dt`; the interim fix (`bugs/2026-11-24-friction-ignores-dt.md`:
    `(1 - c) ** (dt * REFERENCE_FRAMES_PER_SECOND)`) goes, and the 30/60/120 Hz invariant test that
    came with it then holds exactly, not within a tolerance. Gravity and acceleration likewise.
  - Cooldowns and counters that count frames today (PaddleSlap's `BALL_COLLISION_COOLDOWN_FRAMES`)
    count ticks.
  - Gameplay animation: frame durations stay in integer microseconds (the sprite light-data plan's
    Task 0b), and gameplay (hitboxes, heat sources) reads the frame recorded for each tick by the
    sprite's logic-phase update (the frame showing at that tick's start on the scene's tick clock);
    the engine advances in the logic phase the animation of any sprite whose frames carry gameplay
    data (the light-data plan's 4.7 item 4), so it changes only on tick boundaries and is the same
    at every frame rate.
  - Sprite state-machine conditions (`[[transition]] when = "timer > 0.3"`,
    `"velocity_y > 10.0"` in brave-adventurer's sprites; the config-format audit I6): gameplay
    floats in sprite files; they move to integer microseconds and per-tick units with the tick.
  - The camera's smoothing (`camera.REFERENCE_FPS`) and easing that moves recorded rects, and the
    WORLD shake if it is gameplay (`plans/future-work.md`, "World shake: presentation or
    gameplay"): per-tick constants, without transcendental math on the recorded path.

  Presentation (the text cursor blink, a light's throb, particles' drawn position) may use frame
  time or interpolate between ticks; it never feeds the tick. This makes the environment's
  substep and the fixed-simulation plan's step (`plans/future-work.md`, "Refresh-aware rendering
  and fixed simulation": steps are the recorded unit) one tick, defined once; reconciling the two
  plans is part of sub-plan 1's design.

  Every time-based piece and its clock (the owner reviewed this table, 2026-11-24):

  | Piece | Today | With the tick |
  |---|---|---|
  | Positions and movement speeds (`Speed`, walking, flying) | frame `dt`, float | px per tick |
  | `PhysicsBody`: gravity, acceleration, constraints | frame `dt`, float | per tick |
  | Friction | frame `dt`, scaled with `pow` (interim fix) | one multiply per tick, no `pow` |
  | Animation frames (decide hitboxes) | float timer summing `dt`, drops the leftover | integer microseconds, recorded per tick by the logic-phase update (a wording correction, 2026-11-25, to match the owner's later C1 decision, not a new decision) |
  | Animation state machines (poses) | frame `dt` | per tick |
  | Camera follow and smoothing | frame `dt`, with `pow` | per tick, no `pow` |
  | Tweens that move sprites (clockwork-keep's elevator) | frame `dt`, `sin`/`pow` | per tick, no transcendental math |
  | Frame-counted cooldowns (PaddleSlap's ball) | frames | ticks |
  | Game speed constants (brave-adventurer, clockwork-keep, mr-muncher, zombies, mascot) | px/s × `dt` | per tick |
  | Environment: heat, fog, wind, fields, agents, simulated particle positions | planned | tick |
  | A sprite's heat sources | planned, switched at frame changes | the frame recorded for each tick by the sprite's logic-phase update, at that tick's start on the scene's tick clock (the light-data plan's 4.7) |
  | The frame-time cap (`MAX_FRAME_SECONDS`) | caps one frame's `dt` (0.05 s in Zombies and Clockwork Keep: they slow past it) | retired: one engine catch-up rule (`CATCH_UP_LIMIT_TICKS`, `MAX_TICKS_PER_FRAME`) |
  | World shake | frame `dt`, `exp`/`cos`, moves recorded rects | undecided: its own plan (tick if gameplay, view only if presentation) |
  | A voice's played time (`is_playing`) | sum of `dt` | undecided: tick if a game branches on it, else the audio clock |
  | Firefly throb, screen shake, rumble, cursor blink | frame time | frame time (presentation) |
  | Particles' drawn positions, lighting relights | each drawn frame | interpolated between ticks / each drawn frame (presentation) |
  | Audio synthesis, glides, smoothing | audio sample clock | audio sample clock |
- **Drawn between substeps:** at 120 frames a second a 1/60 s substep runs every other frame, so
  particles would move at 60 Hz and judder. Particles are drawn interpolated between the last two
  completed ticks' states, at alpha = (served time - the latest state's time, the start of the
  tick after the latest completed one) / one tick, so 0 <= alpha < 1 (R7-m3)
  (one tick of lag, never ahead, matching "which ticks a frame runs" above; R6-m3), which is drawing
  only and changes no simulated state.
- **Budgets by configured level, not by measured load** (my call, from CLAUDE.md's rule that
  measured time never affects what is drawn): a particle cap per effect and per scene, a cell
  cap, and a detail level set per platform (an option, defaulted per platform, as the resolution
  is). An effect over its caps drops its own detail (fewer particles, wisps only near the source),
  the same way on every run. Frame time is watched in the Environment debug panel (particles
  alive, cells, step time), which is drawn after the frame and never recorded.
- **The Pi 5 budget** (owner, 2026-11-24, a starting point; section 7): the environment step at most 3 ms a frame at the
  forest's size, beside lighting's share, with the frame at 60 frames a second.

### 3.8 Determinism and replays

- **The simulation is integer throughout** (3.4, 3.5), driven by served time in integer
  microseconds and named random streams (integer draws), so it is identical on every platform.
  Floating point appears only in drawing (sampling, interpolation, particle looks).
- **Cosmetic effects** (drawn only: fog, smoke, embers, falling leaves): effect sprites keep
  stable rects (3.2), so a cosmetic effect never changes a golden; its tests check drawn pixels.
- **Gameplay effects** (fire that burns a bridge through, ice that makes a path) change what the
  game is. **(proposal)** Their outcomes are posted as internal events, as CLAUDE.md asks of state
  that is drawn rather than kept in sprites; the integer simulation already computes the same on
  every platform, so gameplay chemistry needs only the events (sub-plan 6).

### 3.9 Effects as data, and the one call

- An effect is a pydantic model (frozen, `extra='forbid'`): its emitters, curves, the fields it
  reads and writes, its rules, its look, its budget. The catalog holds named effects:
  `effects.get('breath-fog')`, `effects.names(family=Family.COLD)`, with tags and aliases as the
  instrument catalog has.
- **The one call** (proposal): `scene.environment.effect('breath-fog', source=kelvin)` returns an
  `EffectHandle` (`set`, `stop`, `release`, like `LiveSoundHandle`). Live parameters
  (`handle.set(temperature=-40)`) map to the effect's values through the same curves and
  smoothing the live sounds use.
- **Materials** (`environment.set_material(sprite_class_or_file, Material(...))`) and the air
  (`scene.environment.air = Air(temperature=12, water_vapor=...)`) are what make emergent effects
  start without being asked for: Kelvin declared at -40 in humid air starts fog by rule.
- **Files later:** effect TOML files, versioned like sound files, once the model settles (the
  sound engine did code first, then files).

### 3.10 With lighting

- **Lit particles:** per-particle lighting would cost far too much. Each particle takes the light
  at its position from the scene's lights at the cell grid's resolution, as a tint (a small light
  grid per effect, cached by the quantized light key, as lighting caches).
- **Not lit by the sprite lighting step:** that step lights only `AnimatedSprite`s, and replaces a
  lit sprite's image; an effect sprite whose image changes every frame would miss its cache every
  frame. So effect sprites take the light grid's tint instead, and the lighting step skips them.
- **Kelvin's fog is never left bright in the dark** (my call): sub-plan 1 removes the baked fog,
  so the light-grid tint comes with it in sub-plan 1, not sub-plan 4.
- **Particles that light:** an emissive particle family (embers, sparks, fireflies in a swarm)
  contributes point lights, capped (proposal: the brightest few per effect), since every light
  relights every lit sprite. This needs the lighting plan's lights attached to sprites
  (master plan 5.4).
- **A drawn fog field** darkens and scatters light: lit from the light grid, it glows near the
  firefly (light, which a firefly gives; it does not clear the fog, which takes heat).

### 3.11 World scale

Physical constants (raindrops fall at about 9 m/s, a snowflake at about 1 m/s) need a scale.
**(proposal)** A scene declares `PIXELS_PER_METER` (default from the owl's size: an owl about
0.3 m tall, its 32-pixel figure, about 100 pixels per meter at 1x), and the catalog states its
signatures in meters and seconds, converted at the scene's scale.

## 4. The phenomenon catalog

Built as the instrument catalog was (`plans/2026-11-07-instrument-catalog-expansion-design.md`):

- **Families** (proposal, settled by the first audit): atmosphere (fog, mist, haze, clouds, wind
  gusts), fire and heat (flame, embers, sparks, smoke, steam, heat shimmer), water (rain, drips,
  splashes, spray, bubbles, ripples), cold (snow, frost, breath fog, freezing), life (fireflies,
  pollen, falling leaves, petals, bioluminescence), electricity (sparks, arcs, lightning), earth
  (dust, sand, debris, rockfall), and fantasy (effects with no physical source, tagged, built from
  the same blocks).
- **Per batch, one PR:**
  1. **Audit:** one adversarial agent per family, with web sources, listing candidates and each
     one's measurable signature (a fall speed, a rise rate, a lifetime, the conditions it forms
     in), kept as `plans/data/phenomenon-audit/batch-N.tsv` as the instrument audits were.
  2. **Verify:** each signature checked against a cited source; one no source gives waits.
  3. **Build:** from the existing blocks; a new block only for a genuinely new behavior, with its
     own tests.
  4. **Test:** each entry's signature measured in a headless run, like the instrument catalog's
     pitch check: rain's fall speed within 10% of its source, smoke's centroid rising, fog forming
     only below the dew point, embers cooling and dimming over their sourced lifetime.
- **Aliases and look-alikes,** as the instrument catalog: another name for the same phenomenon is
  an alias; a different phenomenon that looks alike is its own entry sharing the build.
- **What the blocks cannot make yet** is a table in the catalog design, as the instruments have
  ("sympathetic strings"): water surfaces with waves need a height field and a wave operator (the
  puddle's ripples, sub-plan 4); lightning's branching needs a growth rule; materials that move
  cell to cell (sand falling, water pouring) need checkerboard partitioning (3.5); cloth and
  breaking objects need bodies this plan does not build. None ships as an imitation under the real name.

## 5. Sub-plans, in order

0. **Sources and the catalog design:** check the influence (1) against the published GDC talk
   (and correct `physics/__init__.py`'s docstring, which credits "TotK" with the 2D prototype the
   *Breath of the Wild* talk showed); cite the formulas (Magnus, flux-form upwind advection); run
   the first audit to settle the families; write the catalog design, in the instrument catalog's
   form.
1. **Particles** (its first task: the existing behaviors converted and friction fixed, 3.6):
   the pool, emitters (with animation-frame bursts), the piecewise curve, the
   drawing strategies (one sprite per effect built; the N-sprite strategy's interface in place,
   and a benchmark of one against N), the environment step with integer substeps, drawing
   interpolation and caps, the one call and handles, the light-grid tint, the Environment debug
   panel, benchmarks on the Mac and the Pi 5. **First effect:** Kelvin's breath fog as particles
   from his outline, puffing on his animation's breath frames, and the fog removed from his
   generator (his sprite file and its regeneration test change with it). Also the firefly's
   wander moved from the demo into the engine as a shared behavior.
2. **The cell grid and its quantities:** the integer grid, the flux-form operators, the
   prescribed wind, sampling for drawing and forces, drawn density fields, and the shared
   instant-field builder with radiation as its first field (3.4d; sources from the light-data
   plan's Task 6c). **First effects:** wind through the forest (falling leaves, the firefly
   drifting), smoke rising and drifting, and a glowing-ore stone in the forest whose radiation shows
   in the gradient-map debug view.
3. **Materials, elements and rules:** declarations, heat exchange (heat the first build-up
   field from per-color sources, its 16 centered levels in the light-data plan's section 3), the
   rule engine, radiation shielding per material. **First
   effects:** Kelvin's fog as an emergent effect (his material cold, the air humid, condensation
   by rule, replacing sub-plan 1's direct emitter), and fire (ignition, spreading, burning out,
   smoke, embers).
4. **With lighting:** lit particles, particles that light (after the lighting plan's attached
   lights), lit fog fields; the puddle's height field and ripples.
5. **The catalog,** batch by batch by family.
6. **Gameplay effects:** the events that record chemistry's outcomes, when the first game wants
   chemistry that changes play (the simulation is integer already).
7. **Light as a gameplay quantity** (never including presentation-only lighting features such as the per-sprite
   ambient or the floor patch; lighting master plan 5.8b) (the owner, 2026-11-24, `plans/future-work.md`, "Light as a true
   physics source"): an integer light level per cell, written by the same light sources the
   lighting draws, read by rules and agents (creatures drawn to light, stealth, plants, melting).

## 6. Tests (behaviors and invariants)

- **Conservation:** every flux-form operator keeps a quantity's total exactly within a closed
  region (heat, vapor, fog and smoke are neither made nor lost by moving); with the air
  exchange, the region's change equals the counted flux to the outside. A test plants a leak and
  sees it caught.
- A uniform field stays uniform under every operator.
- **Frame-rate independence:** the same served time in 30, 60 and 120 frames a second leaves the
  same particles and cells, bit for bit (integer substep accounting).
- **The dew-point table** regenerates from the Magnus formula to the committed values.
- **Determinism:** the same seed gives the same particles, twice; a different effect's stream is
  untouched.
- **Caps:** particles never exceed the cap; over it, detail drops the same way on every run.
  Step time is a benchmark (`pytest --benchmark-only`), never a normal test.
- **Drawing strategies:** one sprite and N sprites draw the same pixels for the same particles.
- **One force, two forms:** a body and a one-particle array get the same force from every
  behavior.
- **Rules:** nothing ignites below its ignition temperature; water on fire makes steam and puts
  it out; fog forms only below the dew point; materials never change each other without an
  element.
- **Emergence:** Kelvin in humid air makes fog with no fog effect requested; in dry air, none.
- **Radiation (owner, 2026-11-26):** the field is identical on every replay and at 30, 60 and 120
  frames a second; for every level, the stamp equals the direct inverse-square computation cell for
  cell; a solid cell blocks it (a cell behind a wall gets nothing from a source in front); the field
  is rebuilt, never accumulated (a source removed one tick leaves no field the next); a source's
  stamp is the same at every position (a source moved by one cell moves its field by one cell).
- **Lookup tables (decision 54):** each table (stamps, the build-up step) has a benchmark run both
  ways on the same input, with the table and directly, on the Mac and the Pis, and a test that the
  two give equal results; the report gives time both ways, the saving and the table's memory.
- **Every catalog entry's signature,** measured.
- **Cost:** benchmarks per block and per catalog family, on the Mac and the Pi 5.

## 7. Decisions and open questions

**Decided (the owner, 2026-11-24):**

1. **Emergence comes from D,** the hybrid: rules on an integer cell grid, a few smooth
   quantities, agents for creatures, particles as the look.
2. **Drawing is a strategy, not a constraint:** "start with 1 and measure, but plan for N" (3.2).
3. **The order:** after the forest and firefly part of lighting sub-plan 3 lands, sub-plan 1 starts
   with Kelvin's breath fog.

4. **The Pi 5 budget:** "We can start there": the environment step at most 3 ms a frame on the
   Pi 5 at the forest's size, at 60 frames a second, revisited once measured. The browser is a
   later part.
5. **The existing physics behaviors are converted with this work,** friction's frame-rate bug
   fixed in the same task, its golden changes reviewed alone (3.6).
6. **This master plan plus one plan per sub-plan,** as lighting does, and a catalog design like
   the instruments'; no spec pair.
7. **Audits with web research,** one agent per family, as each catalog batch starts.

**Decided (the owner, 2026-11-25 and 2026-11-26),** recorded in the light-data plan:

8. **Every map has 16 levels and a lookup table** (its decision 52): `0`-`F`; a centered map
   (heat, charge) has its neutral at `8` and `0` means "not a source".
9. **A color is an instantaneous source; this plan computes the field** (its decision 53):
   instant fields from stamps, build-up fields by a fixed integer step, one shared path each (3.4).
10. **Benchmarks for every table,** table against direct, with the savings reported (its decision
    54).
11. **Radiation is the first plain (`0`-`F`) map and the first instant field;** heat is the first
    centered map and the first build-up field ("Ok great. Yes, let's plan").

12. **Radiation is shielded by material** (3.4d, option C): straight lines, weakened per cell by
    a per-material table, lead most, wood least; full blocking until materials exist.

13. **The radiation legend: the debug panel plus a hover readout** (the owner, 2026-11-26: "A +
    C"): the color ramp and its levels in the gradient-map view's panel, never over the game, and
    the value at the cell under the mouse beside the cursor ("radiation 7 · moderate"); both drawn
    after the frame, so never in screenshots or replays.

**Open:** none.
