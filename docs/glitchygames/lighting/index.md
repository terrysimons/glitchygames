# Lighting

A sprite file stores flat, unshaded art. A scene with lights shades it as it draws: the engine
guesses each sprite's shape from its silhouette and colors, works out which way each pixel faces,
and lights it with the scene's lights, so a torch carried past a tree lights the tree's near side.
A scene without lights draws every sprite exactly as before lighting existed.

Lighting is presentation only. It changes pixels, never a sprite's position, size, visibility,
hitbox or alpha, so collision, recordings and replays are the same lit or unlit. The plan behind it
is `plans/2026-11-23-engine-lighting.md` (the design) and
`plans/2026-11-23-engine-lighting-1-core.md` (this core) in the repository.

## Turning it on

Give the scene a light set. Every `AnimatedSprite` in it is then lit, unless the game excludes it:

```python
from glitchygames.lighting.lights import AmbientLight, LightSet, PointLight
from glitchygames.lighting.materials import set_emissive


class Clearing(Scene):
    def setup(self) -> None:
        # A lantern 48 world pixels above the play plane, over a dim night ambient
        self.lighting.lights = LightSet(
            ambient=AmbientLight(intensity=0.0625),
            points=(PointLight(world_x=320.0, world_y=180.0, height=48.0, color=(255, 220, 160)),),
        )
        # The lantern's own colors glow: they show as stored whatever the light
        set_emissive(
            sprite_class=Lantern,
            source_name='lantern.toml',
            colors=[(255, 230, 120), (250, 200, 80)],
        )
        # A HUD is never lit
        self.lighting.exclude(sprite=self.score_display)
```

Change `self.lighting.lights` whenever the light moves or changes (the Mascot demo builds one light
set per throb level of its firefly and way its lamps' cast light combines, and hands the scene the
same object while neither changes and nothing moves).
Set it to `None` to light nothing: every sprite gets its unlit image back.

There are three kinds of light (`glitchygames.lighting.lights`):

- **`PointLight`**: a world position and a height above the play plane, with a color and an
  intensity. Its light falls with the inverse square of distance, clamped at `minimum_distance`.
- **`DirectionalLight`**: a sun. `direction` is the way its light travels; the default comes from
  the upper left.
- **`AmbientLight`**: the floor every lit pixel gets, so nothing is pure black.

A sprite may declare **glow** (`set_emissive`: colors that are their own light) and its **own
ambient** (`glitchygames.lighting.ambient.set_ambient`: the floor its art is lit over, in place of
the scene's, for art stored already as it should look at night). Both are declared in code per
sprite class and source file, and both are presentation only.

!!! note "Lit and unlit surfaces"

    During frame logic a sprite's `image` is unlit; the lighting step lights it just before the
    repaint. Which surface method gives which is in
    [Lit and unlit](../sprites/index.md#lit-and-unlit-which-surface-when).

## Policies: which sprites are lit

`scene.lighting.policy` is a `LitPolicy`:

- **`all-animated`** (the default): every `AnimatedSprite` in the scene, except those excluded
  with `scene.lighting.exclude(sprite=...)`.
- **`opt-in`**: only the sprites included with `scene.lighting.include(sprite=...)`.

A sprite that is not an `AnimatedSprite` is never lit.

## The lighting step

Once per frame, after all of the frame's logic and movement and just before the repaint, the
engine runs `Scene.light_sprites()`. For each lit sprite it hands over the scene's lights and where
the sprite is, and relights the sprite only when its frame, its look (`mirrored`, `tint`, `alpha`)
or its quantized light key changed. A still scene does no lighting work after its first frame. The
step is described in full in `glitchygames.lighting.scene`'s docstring.

## The stages

Each frame is lit at its native size by a chain of stages, then scaled up as the unlit frame is:

| Stage | What it makes | Strategies (default first) |
|---|---|---|
| Albedo | each pixel's color in linear light, and its alpha | |
| Regions | each run of one color, labeled | |
| Shape | a height for every pixel | `distance-bevel`, `dome`, `cylinder`, `flat`, `region-steps` |
| Normals | which way each pixel faces | `central-differences`, `sobel` |
| Materials | specular strength, shininess and glow per pixel | |
| Light model | each light's share of each pixel's color | `lambert`, `half-lambert`, `toon` (Blinn-Phong highlight on top) |
| Output | the lit frame, rounded once to 8 bits | the free output |

Every stage is pure numpy, float64 throughout, with one fixed order of summing lights, so the same
inputs give the same bytes on every platform.

## Parameters, layers and sources

Each strategy's settings are a frozen pydantic model (`DistanceBevelParameters`,
`NormalParameters`, `MaterialParameters`, `LightingParameters`). Values are set in layers
(`ParameterLayer`): **ENGINE** (the defaults), **GAME** (what the game sets) and **AI** (a later
layer, not built yet). A higher layer wins, and every resolved value records the layer that set
it, so the debug panel can say where each value came from:

```python
from glitchygames.lighting.parameters import ParameterLayer

scene.lighting.shape_parameters = scene.lighting.shape_parameters.with_layer(
    layer=ParameterLayer.GAME, values={'bevel_width': 2.0}
)
```

## Quantized lights and the caches

Lights are quantized into bands (angle, distance, color and intensity steps, `LightSteps`), and a
sprite is lit from its lights' band values. A light moving within its bands changes nothing;
crossing a band edge steps the lighting. The bands make lit frames reusable:

| Cache | Holds | Budget |
|---|---|---|
| `SHAPE_CACHE` | each frame's maps before lighting (albedo, regions, height, normals) | 64 MiB |
| `LIT_FRAME_CACHE` | lit frames at native size, by quantized light key and settings | 128 MiB |
| `LIGHT_POOL_CACHE` | light pools: a point light's geometry around it, by what the light is (never where) | 32 MiB |
| each sprite's scaled store | its lit frames as drawn (at its scale), for its current light key | none |

Both process caches drop the least recently used entries past their budget. A light that moved to
a new band misses the lit frame but hits the shape side, so it costs a fraction of a first light.
Measured costs are in `glitchygames.lighting.pipeline`'s docstring.

A light that moves never comes back to its key, so a large sprite under a moving light misses
the lit-frame cache at every relight. Such a sprite can be lit from light pools instead
(`scene.lighting.light_with_pools(sprite=..., settings=LightPoolSettings(...))`,
`glitchygames.lighting.pools`): each point light's pool is cached by its quantized height, color,
intensity and minimum distance, placed at the pixel corner nearest the light, and dotted with the
sprite's own normals, so it lights the frame as the pipeline would for a light standing there.
Pools draw Lambert light without highlights, and each ends where its light on a surface facing
the viewer falls to a cutoff, fading smoothly. The Mascot demo's floor light uses them.

## The debug overlay's Lighting panel

Press F3 to open the debug overlay and F4 until the mode line reads `DEBUG: Lighting`. The panel
shows:

- **The scene and the last lighting step**: the light count (the ambient, suns and point lights),
  the policy and the sprites lit; the step's time, with the mean and maximum over the newest 120
  steps; the relights (sprites whose image the step rebuilt); and, for each cache, the step's hits
  and misses, its entries and its memory against its budget.
- **The sprite shown**: the lit sprite under the mouse (the topmost drawn; a hidden or culled
  sprite is never picked), or the first lit sprite when the mouse is on none, outlined in yellow;
  its class, animation and frame, and its current quantized light key (without the frame size and steps, which rarely change).
- **Its stages**, side by side, scaled up by a whole number: albedo, regions, height, normals, each
  light's share (the ambient, then the suns, then the point lights) and the lit frame. Pixels
  outside the sprite are left empty in every picture, so the key color around it never reads as
  lit art.
- **Its parameters**: each stage's strategy and every value it is lit with, with the layer that set
  it (`ENGINE`, `GAME` or `AI`).

The step's time comes from the diagnostic clock (`clock.measured_seconds()`): it is debug output,
never drawn into the scene or recorded (a test runs a lit scene twice, the clock wildly different
and the panel drawn in one run only, and every frame and image is the same). The cache counts are
process-wide, like the caches themselves. Like every overlay panel, it is drawn on the presented
frame only, never in screenshots or recordings.

## Not built yet

- **The held-to-profile output**: each lit frame reduced to its sprite's color budget (8-bit+: up
  to 64 colors per sprite, the NES master palette's count), so lit sprites keep a pixel-art look,
  and each scene choosing its output mode. Today's only output is the free output
  (`OutputMode.FREE`: full 32-bit color). It is sub-plan 2 of the lighting plan, and waits for the
  sprite color profile converter.
- **The AI layer**: an assistant setting parameters on the `AI` layer, reading each strategy's
  parameter schema (`RegisteredStrategy.parameters.model_json_schema()`). The layer exists; nothing
  sets it yet.
- **Light data in sprite files** (heights, glow and shininess per palette color): planned, see
  [Light data in sprite files](../sprites/light-data.md).

::: glitchygames.lighting.scene
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.lighting.lights
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.lighting.materials
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.lighting.ambient
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.lighting.parameters
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.lighting.pipeline
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.lighting.pools
    options:
      heading_level: 2
      show_submodules: false
