# Mascot Demo

The Mascot Demo shows the 33 candidate mascots of Lucid Circuit (the engine's AI platform), owls
listed in Tab's order in `OWL_FILES` (`src/mascot_demo/game.py`), from Nixie and Grimwire to Púca
and Ogham, each a TOML animated sprite (`8-bit+` profile, the
NES's whole 64-color master palette, partial alpha allowed) with 34 animations: `idle_`, `walk_` and `fly_` in each of the
eight directions (`s`, `se`, `e`, `ne`, `n`, `nw`, `w`, `sw`) and ten emotes. One owl is on screen
at a time, drawn at a whole-number scale that follows the window (6x in the default window on a
1728 by 1117 screen, 1728 by 972, 3x with `--resolution 800x480`; one scale step per 160 pixels of window height), and only that owl is loaded: Tab drops it and loads the next (about a tenth of a second
each), so start-up time and memory stay the same however many owls the demo offers. It is a member of the demos layer (distribution `mascot-demo`, import package
`mascot_demo`, under `src/demos/mascot-demo/`), with its tests beside it. Demos get no browser
build.

The demo declares its own default window, the largest 16:9 window that fits the screen
(`Game.DEFAULT_RESOLUTION = FitScreen(aspect=(16, 9))`, `glitchygames.screen_fit`; the engine's
other games keep 800 by 480): 1728 by 972 on a 1728 by 1117 screen and on SDL's dummy driver
(`--headless`, the tests). `--resolution WIDTHxHEIGHT` overrides it. A fixed 1920 by 1080, larger
than that screen, ran off its edge (pygame scales its window only by whole factors, so it opened
at 1x, cut off; 2026-11-24). The text (the owl's name and the help lines) is drawn by a font
whose size follows the owl's scale, 4 points per step (24 at 6x, 12 at 3x; `--font-size`
still scales it, and the result is never under 10 points), never rendered at one size and scaled; the gap between the figure
and its name is 2 pixels per step. Every distance and speed is given in native pixels (the
forest's, at 1x) and multiplied by the owl's scale: the owl walks 140/6 and flies 260/6 native
pixels a second (140 and 260 screen pixels at 6x), and the help text sits 1 native pixel from the
corner with 1 between its lines, so the owl crosses the same share of the window in the same time
at every window size.

| Key | Does |
| --- | --- |
| Arrow keys or WASD | move in eight directions (two keys at once make a diagonal); plays `walk_<direction>`, and `idle_<direction>` facing the last direction when you stop |
| Numeric keypad | the same eight directions, one key each, laid out as a compass: 7 `nw`, 8 `n`, 9 `ne`, 4 `w`, 6 `e`, 1 `sw`, 2 `s`, 3 `se` (scancodes, so Num Lock does not matter) |
| Space, while moving | plays `fly_<direction>` instead, and moves faster |
| Space, alone | hovers in place, playing `fly_<direction>` facing the last direction |
| `1`-`9`, `0` | play an emote: happy, laugh, love, surprised, confused, sad, angry, sleepy, thinking, idea |
| Tab | switch to the next owl (in `OWL_FILES` order; after the last, the first again), keeping position, facing and state |
| Shift+Tab | switch to the previous owl |
| F | light the floor light or leave it unlit (graphics only) |
| L | switch the forest's lighting mode: Off, A, B, then Off again (graphics only) |
| C | switch how the lamps' lit pixels combine into lights: per-pixel, per-patch, patch-average, then per-pixel again (graphics only) |
| G | let the fireflies fly, or make them stand where they are (gameplay: recorded); the label above the lamps' names it |
| Esc (or Q) | quit: the engine's own key, not this demo's |

An emote plays facing the viewer and **plays through once**, then the owl returns to
`idle_<direction>` facing where it was. Why once and not until the next key: an emote is a
reaction, so it ends by itself and leaves the owl in a pose that reads as "standing there" rather
than frozen on its last frame; with no key to remember, a short loop costs nothing. Moving
or Space cancels an emote (and an emote key pressed while a direction key or Space is held does
nothing, so a held key never flickers an emote for one frame). Tab during an emote plays that emote again, from its
start, on the next owl.

Each owl's frames are one size of its own, big enough for everything it draws in every frame
(from Byte's 32 by 32 to Wyrd's 50 by 48 pixels), with its figure, a 32-pixel square, at the
center; both sides are even. So the demo places an owl by its frame's center: every figure lands
in the same place, its feet on one ground line, and nothing jumps when Tab switches owls. The
scale and the name's place follow the figure, the same for every owl. The window's edges stop
the owl where the largest frame of all 33 (and the tallest name) would touch them, read from the
start of each sprite file, so the limits never change with the owl: whichever owl Tab brings is
whole on screen, and nothing moves on Tab. The art code's `OwlFrame` (`mascot-demo-art`) sets
each owl's size.

The sprite files, `src/mascot_demo/sprites/<owl>.toml` (one per owl), are package data
copied unchanged from the mascot art folder; they are read through the package's own path and
checked by the engine's sprite-file checks (`glitchygames.testing.sprite_files`). The forest's
pieces, `src/mascot_demo/sprites/forest/<piece>.toml` (the night backdrop, far and near trunks,
moss, roots, stones, stump, fern, leaf cluster and firefly), are generated by `uv run python -m
mascot_demo_art.forest.build` and checked the same way
(plans/2026-11-24-engine-lighting-3-owl-forest-implementation.md).

The owl stands in that forest (`src/mascot_demo/forest.py`): 320 by 180 native pixels, placed by
hand in `FOREST_LAYOUT` (each piece's base, the bottom center of its frame), drawn at the owl's
scale and centered in the window, so 1920 by 1080 shows all of it and a smaller window its
middle. A window between two scale steps shows more than the forest (1366 by 768 is 4x, 341.5
by 192 native pixels): the backdrop then grows by mirror images of its own edges, so no edge of
the window is left bare and nothing repeats. Every piece is a world sprite; the camera stays at
the world's origin, so world and screen positions are the same numbers. Back to front: the
backdrop, the far trunks, the floor (moss, roots, stones), then one layer the demo sorts each
frame by the y of each sprite's base (the owl's feet, a trunk's foot): the owl is drawn in front
of the near trunk when its feet are below the trunk's foot and behind it when above. The text is
drawn over everything. The demo keeps its own copy of each piece's name, layer and lighting
(`FOREST_PIECES`, as it never imports the art member), and the art member's tests check the copy
against the art.

Fireflies live in the clearing (`mascot_demo/firefly.py`): `--fireflies N` (default 6, at least
1) sets how many. They stand still by default, as before flight, until flight's jitter is fixed:
`--firefly-flight` (or the G key while playing; `--no-firefly-flight` is the default) lets them
fly, and G again stops each where it is. A label above the lamps' names the state ("G: fireflies
still" or "G: fireflies flying"). One standing firefly is exactly the pre-flight scene: at the
center of native pixel (136, 78), with the floor light the same circle (every sprite's rect,
visibility and draw order the same, frame for frame, plus the new label). The clearing (native x
56 to 232, y 48 to 120, between the far trunks' line and the lamps, left of the near trunk) is cut
into a grid of home areas, one per firefly (6: two rows of three). Each firefly's home is its
area's center (firefly 0's is (136, 78) when its area holds it, always with one firefly); flying,
it drifts toward targets drawn inside its area
(`mascot_demo/flight.py`: a `WanderBehavior`, the demo's own `PhysicsBehavior`, and the engine's
`BoundsConstraint` on the area). Its targets come from a random stream of its own,
`mascot_demo.firefly.<index>.wander`, seeded from the run's seed, so a run and its replay fly the
same paths and no firefly's draws shift another's. It cruises at 18 native pixels a second
(slower than the owl's walk), turns at 30 native pixels a second squared, slows within 16 of a
target and takes the next within 3 of it, or after 6 seconds; every length is native pixels
times the owl's scale, so it crosses the same share of the forest at every window size. The
flight is gameplay (the fireflies' sprites are recorded); the count and the flight are recorded
options, and G is a recorded key.

Each firefly is a light: a point light 48 native pixels above the ground (it renders at 45.25,
the height's quantized step) in a warm yellow-green over a low night ambient (2/32), throbbing
between intensity 0.75 and 1.6875 over 1.6 seconds in 8 levels, each firefly at a phase of its
own (its index times the golden ratio's fraction of a cycle). Its body and the dimmer green halo
around its lantern glow (declared emissive), so it stays bright whatever the light.

Flight is costly: a moving light gives the lit sprites light keys they have not had before, so
their relights miss the lit-frame cache. A miss on the floor light (the backdrop lit, the size of
the window) took about 17 ms, and with one flying firefly at 1920 by 1080 in lighting mode B
17.5% of frames ran over the 16.7 ms budget, each followed by a short catch-up frame, so
everything that moves by the frame's time (the owl too) moved in uneven steps. The floor light is
now lit from light pools (`--forest-light-pools`, below): each light's pool is cached by what the
light is, never where, so a flying firefly never misses, and a relight of the floor costs about
3 ms. Measured the same way (2026-11-25): 2.6% of frames over budget, by about 2.5 ms, against
21% with the pools off; standing, none. What is left is the other lit sprites missing their
lit-frame cache at each throb level while a firefly flies. Six flying fireflies are still costly.
The firefly flight report and the light pool cache report in the lighting work's records have the
measurements. The owls are stored with their shading baked in, so they
look shaded twice until their unshaded re-export. The demo also keeps its own copy of the glow
colors, which the art member's tests check.

How much of the forest the lights reach is the lighting mode (`mascot_demo/lighting_modes.py`),
named by a label in the window's bottom right corner:

| Mode | The backdrop | The forest pieces | The owl and fireflies |
| --- | --- | --- | --- |
| Off | painted | night-tinted | drawn as stored (no lights at all) |
| A | painted, never lit | the near pieces lit; the far trunks night-tinted | lit |
| B | painted, never lit | every piece lit, no tint | lit |

`--forest-lighting {off,a,b}` (default `b`, the whole forest lit, with the floor light on)
chooses the starting mode and the L key cycles Off, A, B. A uses the engine's opt-in policy
(`LitPolicy.OPT_IN`: the owl, the fireflies and the pieces marked `lit_in_mode_a` are lit), B the
all-animated one (`LitPolicy.ALL_ANIMATED`). The pieces are
stored flat and bright, for lighting, so a piece the mode leaves unlit carries one dark blue night
tint (`NIGHT_TINT`, the engine's per-sprite `tint`); the backdrop, the floor light, the owl and
the fireflies never take it. Graphics only: a mode changes pixels, never a sprite's rect,
visibility or draw order, so recordings never depend on it (a replay shows the mode the
recording's option says). Tab keeps the mode, and the new owl is lit on its first frame.

The ground under the fireflies shows their pools of light through the floor light
(`mascot_demo/floor_light.py`): the backdrop within 100 native pixels (110 for more than one
firefly, whose lights add at its edge) of where they can be (the clearing while they fly, the
points where they stand), cut at load, and again when G starts or stops them, from the same backdrop text the scene draws, drawn over the backdrop below
everything standing on it, and lit over an ambient of its own (the engine's per-sprite ambient,
`glitchygames.lighting.ambient`: the art as painted, the fireflies' light added), so its edge
matches the unlit backdrop beside it wherever a firefly flies. With the clearing as it is, that
is all of the backdrop but 48 pixels in its bottom right corner. One fixed cut for every firefly, not a circle
following each: re-cutting would load a new sprite every frame, and a circle per firefly would
light about 31,000 native pixels each, where the one cut lights its pixels once for all of
them. `--forest-floor-light {on,off}` (default `on`) chooses
whether it is lit at start and the F key switches it while playing. Off means not lit, not
absent: the patch stays in the scene, unlit, showing exactly the backdrop beneath it, so the
scene's sprites and recorded frames never depend on the option (a replay shows the floor light
as it was recorded, on or off). Graphics only: turning it off changes how the floor looks and the
cost, never the game.

`--forest-light-pools {floor,off}` (default `floor`) lights the floor light from light pools
(`glitchygames.lighting.pools`): each light's pool (the light's falloff and direction around it,
within its reach) is worked out once per light, by what the light is (its quantized height,
color, brightness and throb level), and drawn at the pixel corner nearest where the light is, so
the floor's pool follows a firefly to within half a native pixel instead of stepping by up to 6
(36 screen pixels) at each light-key change, and moving costs no cache miss. Each pool ends where
its light on the floor falls to 1/32, fading over the outer third (165 native pixels out for a
firefly at its brightest), so a moving pool shows no ring. `off` relights the floor by its light
key like every other sprite, as before. Graphics only: it changes how the floor looks and the
cost, never the game.

The floor light's settings combine with the mode: modes A and B light the floor light when it is on, Off (no lights)
never does, and switching modes never changes the floor light's own setting.

Three lamps stand on the floor below the owl's starting place (`mascot_demo/lamps.py`), to show
how a sprite's cast light becomes light. A sprite's cast light is a grid the size of its frame,
beside its pixels: each pixel a brightness glyph, `0` to `F`, or `█` for "casts nothing", and a
glyph is level / 15 times a brightness scale (2.0 here), so `D` is 1.733. `0` is a light that is
off: it adds nothing, but it is part of a patch's shape, while `█` is not a light at all and
separates patches. The engine's sprite files do not carry the grid yet, so the lamps' art and
grids are in the demo's code:

| Lamp | Art | Its light grid |
| --- | --- | --- |
| Candle | 3 by 5 | one lit pixel, its flame, at `D` |
| Lamp | 5 by 7 | a 3 by 3 bulb, every pixel at `D` |
| Ember | 5 by 5 | a `D` core in a ring of four `4`s |

`--light-combine {per-pixel,per-patch,patch-average}` (default `per-patch`) chooses how each
grid's lit pixels become point lights (`mascot_demo/light_combine.py`), the C key cycles the three
while playing, and a label above the lighting mode's names the choice:

| Choice | Lights | The candle, the lamp, the ember |
| --- | --- | --- |
| `per-pixel` | every lit pixel is its own light at its glyph's brightness, so they add | 1, 9 and 5 lights: the lamp casts 9 times the candle |
| `per-patch` | each 4-connected patch is one light, as bright as its highest glyph, at its brightness-weighted center | 1 light each: the lamp as bright as the candle, the ember at `D` |
| `patch-average` | each patch is one light, its mean glyph times its pixel count, at the weighted center | 1 light each: the lamp as bright as all nine pixels together, the ember at its five pixels' sum |

Each light is 8 native pixels above the floor with a minimum distance of 4, warm (255, 196, 120),
falling off with the inverse square like the fireflies', and follows its lamp. The lamps stand
inside the floor light, near enough to the clearing that even the brightest of their lights fades
out before its edge. The lamps' lights join the fireflies' in modes A and B (Off has
no lights). Graphics only: the choice changes how the lamps light the forest and the cost
(`per-pixel` makes 16 lights where the others make 4, and its lighting step took about twice as
long, measured 2026-11-25), never a sprite's rect, visibility or draw order, so recordings never
depend on it.

`sheets/<owl>-sheet.png` (one per owl) are the owls' character sheets:
every frame of all 34 animations, one row per animation, rendered from the same sprite files.
They are reference art for reviewing the owls, not something the demo loads, and they sit outside
`src/mascot_demo` so the wheel does not ship them.

From the repository root, `uv sync --all-extras --all-groups --all-packages` installs it, `uv run
mascot-demo` (or `uv run python -m mascot_demo`) runs it, and `uv run pytest --no-cov
src/demos/mascot-demo/tests` (`--no-cov`: only the whole run meets the coverage gate) runs its
tests (the engine's `uv run pytest` runs them too).

## Art code

The code that draws the owls, and the tools for drawing them (the build, character sheets,
triage and the demo's owl lists), is a member of its own,
[`mascot-demo-art`](../mascot-demo-art/README.md) (`src/demos/mascot-demo-art/`), so this demo's
wheel ships the sprite files and no art code. `uv run python -m mascot_demo_art.build OWL`
rebuilds an owl's `src/mascot_demo/sprites/<owl>.toml` here, and `--sheet` its
`sheets/<owl>-sheet.png`; its README lists every command.
