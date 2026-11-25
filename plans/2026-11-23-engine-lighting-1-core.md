# Engine lighting, sub-plan 1: the lighting core — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** an engine lighting step that takes an unshaded `AnimatedSprite` frame and its scene's
lights and returns a lit frame, built as typed, cached, parameter-driven stages that a later AI
layer can inspect and steer.

**Architecture:** a new package `src/glitchygames/lighting/`. Pure numpy stages (regions, shape,
normals, materials, light model) sit between two pygame edges (reading a frame's pixels, writing
the lit surface). Each stage is a named strategy with a frozen pydantic parameter model; values
resolve through layers (engine, game, later AI) that record their source. A scene's
`SceneLighting` holds its lights, policy and mode; once per frame, just before the repaint, its
lighting step sets each lit sprite's image to its lit frame (from a process cache) with its look
(Task 8).

**Tech stack:** Python 3.15 (parsing and type-checking as 3.14), numpy, pygame-ce surfaces at the
edges, pydantic v2, pytest with pytest-mock.

**Spec:** [plans/2026-11-23-engine-lighting.md](2026-11-23-engine-lighting.md), sections 5.1 to 5.7
and 5.9. The held-to-profile output (5.5) is sub-plan 2; the owl demo (5.8) is sub-plan 3.

## Global constraints

- Branch `feature/mascot-demo`; no format changes to sprite files (owner). **(owner, 2026-11-24:
  reversed for light data)** the owner chose an optional per-frame `heights` grid and glow and
  shininess per glyph, sprite format version 2:
  [plans/2026-11-24-sprite-light-data.md](2026-11-24-sprite-light-data.md).
- No scipy or any new dependency: numpy (already an engine dependency) and pygame only; every stage
  must run in Pyodide (Python 3.14).
- New data classes are pydantic `BaseModel`, `frozen=True`, `extra='forbid'` (CLAUDE.md).
- No `assert` outside tests: `glitchygames.checks.required` or an explicit raise.
- American spelling; full, unabbreviated names; keyword arguments in calls.
- Deterministic: float64 throughout, a fixed order of summing lights, one rounding to 8-bit at the
  end; the same inputs give the same bytes on every platform (Task 9 pins it).
- Every process cache is listed in the process-state audit (`tests/test_process_state_guard.py`)
  and emptied by the test harness around every test, as `ENGINE_SPRITE_CACHE` is.
- 100% line and branch coverage of every new module; ruff, then basedpyright and ty repo-wide,
  then tests.
- A sprite that is not lit (no lights in its scene, excluded, or outside the policy) draws
  byte-identical to today.

## Review focus

1. **A fully transparent frame** (every pixel the magenta key): lighting returns it unchanged, with
   no division by zero in the distance transform or normals. Test in Task 3 and Task 7.
2. **Partial alpha** (Kelvin's fog, Qubit): lighting changes only RGB; each pixel's alpha is kept
   exactly. Test in Task 6.
3. **A point light at a pixel's own position** (distance zero): the minimum distance clamps the
   falloff; no infinity or NaN reaches the output. Test in Task 6.
4. **A sprite drawn scaled and flipped** (Papyrus at scale, `mirrored`): lighting runs on the
   native frame, normals flip with the sprite, and the lit frame is then scaled as the unlit one is.
   Test in Task 8. **(Changed in Task 8, owner 2026-11-24:** the engine owns flip and fade:
   `AnimatedSprite.mirrored` (formerly `hitbox_flip_x`), `tint` and `alpha` apply when the engine
   builds the image, after lighting, so games no longer flip, flash or fade `image` themselves.)
5. **A 1x1 sprite and a sprite one pixel wide**: shape and normals are defined (flat), no index
   errors. Test in Task 3.

---

## File structure

| File | Responsibility |
|---|---|
| `src/glitchygames/lighting/__init__.py` | The public names: models, `SceneLighting`, `light_frame`, `set_emissive`, `exclude`, `include` |
| `src/glitchygames/lighting/parameters.py` | `ParameterLayer`, `ResolvedValue`, `LayeredParameters`: layered values with their source |
| `src/glitchygames/lighting/strategies.py` | `StrategyRegistry`: named strategies, each with its parameter model |
| `src/glitchygames/lighting/maps.py` | The frozen stage-map base (`StageMap`: read-only arrays, validated dtypes and shapes, a fingerprint, `as_surface()`) and `AlbedoMap`; each later map lives beside the stage that produces it (`RegionMap` in regions.py, `HeightField` in shape.py, and so on) |
| `src/glitchygames/lighting/revalidating_model.py` | `RevalidatingModel`: the shared frozen base whose `model_copy` rebuilds through validation, so no cached value (a fingerprint, a key) survives a copy; used by `StageMap`, `SpriteSpaceLights` and `LightingSettings` (added in Task 7 after the same defect appeared three times) |
| `src/glitchygames/lighting/regions.py` | Albedo from a frame surface; region labeling |
| `src/glitchygames/lighting/distance.py` | The exact Euclidean distance transform, numpy only |
| `src/glitchygames/lighting/shape.py` | Shape strategies: `distance-bevel`, `dome`, `cylinder`, `flat`, `region-steps` |
| `src/glitchygames/lighting/normals.py` | Normal strategies: `central-differences`, `sobel` |
| `src/glitchygames/lighting/materials.py` | Material parameters, emissive colors (`set_emissive`) |
| `src/glitchygames/lighting/lights.py` | `PointLight`, `DirectionalLight`, `AmbientLight`, `LightSet`, sprite-space conversion, quantization |
| `src/glitchygames/lighting/model.py` | Light model strategies: `lambert`, `half-lambert`, `toon`; Blinn-Phong specular; sRGB conversion |
| `src/glitchygames/lighting/pipeline.py` | `light_frame`: the stages in order, the normal-map and lit-frame caches, each counting its hits and misses (`CacheTraffic`, Task 10) |
| `src/glitchygames/lighting/scene.py` | `SceneLighting`, policies (`all-animated`, `opt-in`), `exclude` / `include`; each step's `LightingStepReport` for the debug panel (Task 10) |
| `src/glitchygames/sprites/animated.py` (modify) | `lit_frame_surface()` / `lit_frame_with_look()` (lit), `unlit_frame_surface()` / `unlit_frame_with_look()` (unlit), `apply_lighting()`; `lighting_stages()` and the scaled store's traffic and size for the debug panel (Task 10) |
| `src/glitchygames/scenes/scene.py` (modify) | `Scene.lighting: SceneLighting`; `Scene.light_sprites()`, the lighting step SceneManager runs after `update()`, before the repaint |
| `src/glitchygames/sprites/tint.py` (new, Task 8) | `Tint`, the look's color tint (a hit flash), applied after lighting |
| `src/glitchygames/debug/overlay.py`, `debug/panels.py` (modify) | `DebugPanel.LIGHTING` and its panel (`draw_lighting_panel`); `DebugOverlay.font` |
| `tests/lighting/` (new) | One test file per module, plus `test_lighting_golden.py` and `golden/` |
| `docs/glitchygames/lighting/index.md` (new), `zensical.yml` (modify) | The engine docs page, with the Lighting panel's section (the overlay has no per-panel pages) |

---

### Task 1: Layered parameters and named strategies

**Files:** create `lighting/__init__.py`, `lighting/parameters.py`, `lighting/strategies.py`;
tests `tests/lighting/test_parameters.py`, `tests/lighting/test_strategies.py`.

**Interfaces — produces:**
- `class ParameterLayer(enum.IntEnum)`: `ENGINE = 0`, `GAME = 1`, `AI = 2` (higher wins).
- `class ResolvedValue[T](BaseModel)`: `value: T`, `source: ParameterLayer`.
- `class LayeredParameters[ModelT: BaseModel]`: built from `defaults: ModelT`;
  `with_layer(*, layer: ParameterLayer, values: Mapping[str, object]) -> LayeredParameters[ModelT]`
  (returns a new object; values validated against the model, unknown keys refused);
  `resolve() -> ModelT`; `sources() -> dict[str, ParameterLayer]` (which layer set each field);
  `fingerprint() -> str` (stable over the resolved values, for cache keys).
- `class StrategyRegistry[FunctionT](BaseModel)` (frozen, so the process-state guard treats it as
  immutable: built whole in one call, never registered into): `strategies: tuple[RegisteredStrategy,
  ...]` (a repeated name raises); `with_strategy(*, name, parameters, function) -> StrategyRegistry` returns a new
  registry (a game wanting its own strategies holds its own registry in its own state);
  `get(*, name: str) -> RegisteredStrategy[FunctionT]` (unknown name raises `KeyError` listing the
  known names); `names() -> tuple[str, ...]` in declaration order. Each stage's registry
  (`SHAPE_STRATEGIES`, `NORMAL_STRATEGIES`, `LIGHT_MODELS`) is one
  `StrategyRegistry(strategies=(RegisteredStrategy(...), ...))` call. **(Changed in Task 3:** the
  first version's mutable `register()` failed the process-state guard.)
- `class RegisteredStrategy[FunctionT](BaseModel)`: `name`, `parameters: type[BaseModel]`,
  `function`; `parameters.model_json_schema()` is how a later AI layer reads what it may set.

- [ ] **Step 1: write the failing tests.** `test_a_higher_layer_wins_and_records_its_source`: defaults
  `{flatness: 0.0}`, a GAME layer sets `0.5`, an AI layer sets `0.8`; `resolve().flatness == 0.8`,
  `sources() == {'flatness': ParameterLayer.AI}`; without the AI layer, `0.5` and `GAME`.
  `test_a_layer_refuses_an_unknown_or_invalid_value` (pydantic `ValidationError`).
  `test_the_fingerprint_follows_the_resolved_values` (equal values, equal fingerprints; a change
  changes it; a layer that sets a value equal to the default leaves it equal).
  `test_a_strategy_is_found_by_name_with_its_parameter_schema`,
  `test_an_unknown_strategy_names_the_known_ones`, `test_a_name_registers_once`.
- [ ] **Step 2: run them; they fail** (`uv run pytest --no-cov -q tests/lighting/test_parameters.py
  tests/lighting/test_strategies.py`: ImportError).
- [ ] **Step 3: implement** in the two modules. The fingerprint is a SHA-256 of the resolved
  model's `model_dump_json()` with sorted keys.
- [ ] **Step 4: run them; they pass.**
- [ ] **Step 5: commit** ("Lighting: layered parameters with their source, and named strategies").

### Task 2: Albedo, regions and the stage maps

**Files:** create `lighting/maps.py`, `lighting/regions.py`; test `tests/lighting/test_regions.py`.

**Interfaces — produces:**
- `class AlbedoMap(BaseModel)` (frozen; numpy arrays held as read-only `np.ndarray` with
  `arbitrary_types_allowed`): `color: np.ndarray` (H, W, 3, float64, linear 0-1),
  `alpha: np.ndarray` (H, W, uint8), `opaque: np.ndarray` (H, W, bool: alpha > 0);
  `fingerprint: str`; `as_surface() -> pygame.Surface`.
- `albedo_from_surface(*, surface: pygame.Surface) -> AlbedoMap`: reads RGBA with
  `pygame.surfarray` (the magenta key, if the surface has a colorkey rather than alpha, reads as
  transparent); converts sRGB to linear (`model.srgb_to_linear`, Task 6, imported lazily; until
  Task 6 exists, define the two sRGB functions here and move them in Task 6).
- `class RegionMap(BaseModel)`: `labels: np.ndarray` (H, W, int32; -1 outside the sprite),
  `colors: tuple[tuple[int, int, int], ...]` (each region's sRGB color, indexed by label),
  `areas: tuple[int, ...]`; `fingerprint`; `as_surface()` (false color, deterministic per label).
- `label_regions(*, albedo: AlbedoMap) -> RegionMap`: 4-connected runs of one exact color among
  opaque pixels; labels assigned in row-major order of each region's first pixel (deterministic).
- Every map: arrays set non-writeable (`array.flags.writeable = False`) after construction.

- [ ] **Step 1: tests.** `test_two_touching_colors_are_two_regions`;
  `test_one_color_split_by_another_is_two_regions` (4-connectivity);
  `test_labels_follow_row_major_first_pixels`; `test_the_key_and_alpha_zero_are_outside`;
  `test_albedo_round_trips_through_as_surface` (an opaque frame's `as_surface()` equals the input
  pixels); `test_maps_are_read_only` (writing raises `ValueError`).
- [ ] **Step 2: they fail.**
- [ ] **Step 3: implement.** Region labeling: a union-find over the image (numpy for the equality
  masks, a Python loop over pixels is acceptable for frames up to 256x256; note the measured cost in
  the docstring).
- [ ] **Step 4: they pass.**
- [ ] **Step 5: commit** ("Lighting: albedo and color regions, read-only maps that render as
  pictures").

### Task 3: The distance transform and shape strategies

**Files:** create `lighting/distance.py`, `lighting/shape.py`; tests `tests/lighting/test_distance.py`,
`tests/lighting/test_shape.py`.

**Interfaces — produces:**
- `euclidean_distance_transform(*, inside: np.ndarray) -> np.ndarray`: for each `True` pixel, the
  exact Euclidean distance to the nearest `False` pixel (or to the image border, treated as outside);
  float64. Implement Felzenszwalb and Huttenlocher's separable squared-distance transform (rows,
  then columns), numpy only; cite the paper in the module (Felzenszwalb, Huttenlocher, "Distance
  Transforms of Sampled Functions", 2012).
- `class HeightField(BaseModel)`: `height: np.ndarray` (H, W, float64, 0 outside); `fingerprint`;
  `as_surface()` (grays, normalized to the field's maximum).
- `SHAPE_STRATEGIES: StrategyRegistry[ShapeFunction]`, where
  `ShapeFunction = Callable[[AlbedoMap, RegionMap, BaseModel], HeightField]`, registered:
  - `distance-bevel` (default), `DistanceBevelParameters(bevel_width: float = 3.0, region_edge_weight:
    float = 0.35, smoothing_passes: int = 1, flatness: float = 0.0)`: height = min(distance to the
    silhouette, `bevel_width`) blended with distance to the region edge by `region_edge_weight`,
    smoothed by `smoothing_passes` 3x3 box passes, then `height * (1 - flatness)`.
  - `dome`, `DomeParameters(flatness: float = 0.0)`: a hemisphere over the sprite's bounding ellipse.
  - `cylinder`, `CylinderParameters(axis: Literal['vertical', 'horizontal'] = 'vertical',
    flatness: float = 0.0)`.
  - `flat`, `FlatParameters()`: height 0 everywhere (normals face the viewer).
  - `region-steps`, `RegionStepsParameters(step_height: float = 1.0)`: each region a plate, raised by
    its distance-bevel within the region only.

- [ ] **Step 1: tests.** Distance: `test_a_single_inside_pixel_is_one_from_the_edge`;
  `test_the_center_of_a_square_matches_the_exact_distance` (a 9x9 square: center 5.0);
  `test_distances_match_a_brute_force_reference` (random masks, seeded, against an O(n^2) reference
  in the test); `test_an_empty_mask_is_all_zero` (Review focus 1). Shape: one test per strategy
  pinning its defining property (bevel: interior higher than the rim and capped at `bevel_width`;
  dome: highest at the center; cylinder: constant along its axis; flat: all zero; region-steps: a
  pixel's height depends only on its own region); `test_flatness_one_is_flat`;
  `test_a_one_pixel_sprite_has_a_defined_height` and a one-pixel-wide sprite (Review focus 5).
- [ ] **Step 2: they fail.**
- [ ] **Step 3: implement** the transform and the five strategies.
- [ ] **Step 4: they pass.**
- [ ] **Step 5: commit** ("Lighting: an exact distance transform and five named shapes").

### Task 4: Normals

**Files:** create `lighting/normals.py`; test `tests/lighting/test_normals.py`.

**Interfaces — produces:**
- `class NormalMap(BaseModel)`: `normals: np.ndarray` (H, W, 3, float64, unit length; (0, 0, 1)
  outside and on flat ground); `fingerprint`; `as_surface()` (the usual RGB encoding:
  `(n + 1) / 2 * 255`).
- `NORMAL_STRATEGIES`, registered: `central-differences` (default) and `sobel`, each with
  `NormalParameters(strength: float = 1.0)` scaling the gradient before normalizing.
- `flipped(*, normals: NormalMap) -> NormalMap`: mirrors the image and negates x (a sprite drawn
  flipped).

- [ ] **Step 1: tests.** `test_a_rising_ramp_tilts_its_normals_toward_the_low_side`;
  `test_flat_ground_faces_the_viewer`; `test_normals_are_unit_length`;
  `test_strength_zero_faces_the_viewer`; `test_flipping_mirrors_and_negates_x`;
  `test_sobel_and_central_agree_on_a_plane` (same normal on a tilted plane).
- [ ] **Step 2: they fail.** **Step 3: implement.** **Step 4: they pass.**
- [ ] **Step 5: commit** ("Lighting: normals from the height field, two named methods").

### Task 5: Materials and glow

**Files:** create `lighting/materials.py`; test `tests/lighting/test_materials.py`.

**Interfaces — produces:**
- `class MaterialParameters(BaseModel)`: `specular_strength: float = 0.0`, `shininess: float =
  24.0`, `emissive_colors: tuple[tuple[int, int, int], ...] = ()` (sRGB colors that glow).
- `class MaterialMaps(BaseModel)`: per pixel `specular_strength`, `shininess` (float64 arrays) and
  `emissive` (bool); `fingerprint`; `as_surface()` (emissive in white over specular in grays).
- `material_maps(*, regions: RegionMap, parameters: MaterialParameters) -> MaterialMaps`.
- Glow set by code, per sprite file and class (spec 5.4): `set_emissive(*, sprite_class:
  type[AnimatedSprite], source_name: str, colors: Iterable[tuple[int, int, int]], layer:
  ParameterLayer = ParameterLayer.GAME) -> None`, stored in a process registry keyed by
  `(sprite_class, source_name)`; `material_parameters_for(*, sprite: AnimatedSprite) ->
  LayeredParameters[MaterialParameters]`. The registry is process state: add it to the audit
  (rule: a registry written only by games at setup) and empty it in the harness.

- [ ] **Step 1: tests.** `test_glowing_colors_mark_their_pixels_emissive`;
  `test_a_glow_set_for_one_file_does_not_reach_another`; `test_the_glow_records_the_game_layer`;
  `test_specular_defaults_to_none`.
- [ ] **Step 2: they fail.** **Step 3: implement.** **Step 4: they pass.**
- [ ] **Step 5: commit** ("Lighting: materials, and glow set by the game per sprite file").

### Task 6: Lights and the light model

**Files:** create `lighting/lights.py`, `lighting/model.py` (move the sRGB functions here); tests
`tests/lighting/test_lights.py`, `tests/lighting/test_model.py`.

**Interfaces — produces:**
- `class PointLight(BaseModel)`: `world_x: float`, `world_y: float`, `height: float = 48.0`,
  `color: tuple[int, int, int] = (255, 255, 255)`, `intensity: float = 1.0`,
  `minimum_distance: float = 4.0`.
- `class DirectionalLight(BaseModel)`: `direction: tuple[float, float, float] = (1.0, 1.0, -1.0)`
  (toward which light travels: from the upper left, down-right and into the screen; normalized on
  use), `color`, `intensity: float = 1.0`.
- `class AmbientLight(BaseModel)`: `color`, `intensity: float = 0.15`.
- `class LightSet(BaseModel)`: `points: tuple[PointLight, ...] = ()`, `directionals:
  tuple[DirectionalLight, ...] = ()`, `ambient: AmbientLight = AmbientLight()`;
  `DEFAULT_LIGHT_SET` = one directional light with the default direction plus the default ambient
  (the baked look, spec 5.3).
- `class SpriteSpaceLights(BaseModel)`: the lights relative to one sprite's top-left, in its native
  pixels (point positions divided by the sprite's scale); `key() -> tuple[object, ...]`, quantized
  per spec 5.6: each point light's direction from the sprite's center in 64 angle steps, its
  distance in bands of `2 ** (n / 4)` pixels, color in steps of 8, intensity in steps of 1/32.
- `lights_for_sprite(*, light_set: LightSet, sprite_world_x: float, sprite_world_y: float,
  scale: int) -> SpriteSpaceLights`.
- `LIGHT_MODELS`, registered: `lambert` (default), `half-lambert` (`(n·l * 0.5 + 0.5) ** 2`),
  `toon` (`ToonParameters(steps: int = 3)`), each with `LightingParameters(specular_enabled: bool =
  True)`.
- `light_contributions(*, albedo: AlbedoMap, normals: NormalMap, materials: MaterialMaps, lights:
  SpriteSpaceLights, model: str, parameters: BaseModel) -> LightContributions`, where
  `LightContributions` holds one (H, W, 3) linear irradiance array per light (in a fixed order:
  ambient, directionals, then points) and `total`; `as_surface(index)` renders one light's share.
  Per pixel: `albedo * (ambient + Σ color * intensity * model(n·l) * falloff)` plus
  `color * intensity * specular_strength * max(0, n·h) ** shininess` where specular is enabled;
  point falloff `1 / max(distance, minimum_distance) ** 2`, scaled so a light at its own `height`
  directly over a pixel gives `intensity`; emissive pixels take their albedo unchanged.
- `srgb_to_linear(*, values: np.ndarray) -> np.ndarray`, `linear_to_srgb(*, values: np.ndarray) ->
  np.ndarray` (the standard piecewise sRGB curve).

- [ ] **Step 1: tests.** `test_doubling_a_point_lights_distance_quarters_it` (on a flat-facing pixel,
  beyond `minimum_distance`); `test_two_lights_add`; `test_a_light_at_a_pixel_stays_finite` (Review
  focus 3); `test_a_disc_lit_from_the_upper_left_has_a_lighter_upper_left_rim` (full chain from a
  flat disc, default shape); `test_glowing_pixels_ignore_the_light`;
  `test_alpha_is_never_changed` (Review focus 2); `test_toon_has_only_its_steps`;
  `test_the_key_ignores_moves_smaller_than_a_step` and `test_the_key_changes_with_a_real_move`;
  `test_srgb_round_trips`.
- [ ] **Step 2: they fail.** **Step 3: implement.** **Step 4: they pass.**
- [ ] **Step 5: commit** ("Lighting: point, directional and ambient light, three named models").

### Task 7: The pipeline, the free output and the caches

**Files:** create `lighting/pipeline.py`; modify `tests/harness.py` (empty the caches) and
`tests/test_process_state_guard.py` (audit rows); test `tests/lighting/test_pipeline.py`; a
benchmark in `tests/benchmarks/test_benchmarks.py` (or the existing lighting-free benchmark file's
pattern).

**Interfaces — produces:**
- `class OutputMode(enum.StrEnum)`: `FREE = 'free'` (sub-plan 2 adds `PROFILE` and the scene choice).
- `class LightingSettings(BaseModel)`: the strategy name and `LayeredParameters` fingerprint for
  shape, normals and model, plus `output: OutputMode` — everything besides the frame and the lights
  that changes a lit frame.
- `class LitFrame(BaseModel)`: `surface: pygame.Surface` (read-only by convention, as
  `unlit_frame_surface()`), and the stage maps that made it (`albedo`, `regions`, `height`, `normals`,
  `materials`, `contributions`) for the debug panel and the AI layer.
- `light_frame(*, frame_surface: pygame.Surface, frame_fingerprint: str, lights:
  SpriteSpaceLights, settings: LightingSettings, shape: LayeredParameters, normal_parameters:
  LayeredParameters, materials: LayeredParameters[MaterialParameters], model_parameters:
  LayeredParameters) -> LitFrame`: albedo → regions → shape → normals → materials →
  contributions → output (FREE: `linear_to_srgb(total)`, rounded once, alpha restored).
- `SHAPE_CACHE` (normals and the maps before lighting, keyed by frame fingerprint and the
  shape-side settings) and `LIT_FRAME_CACHE` (keyed by frame fingerprint, `lights.key()` and
  `settings`), both shaped like `compiled_sprites.SharedSpriteCache` (least recently used out past
  `limit_bytes`, default 64 MiB and 128 MiB), read-only values.

- [ ] **Step 1: tests.** `test_the_same_inputs_return_the_cached_lit_frame` (identity; a spy on the
  light model shows one computation); `test_a_moved_light_recomputes_but_reuses_the_shape`;
  `test_a_fully_transparent_frame_comes_back_unchanged` (Review focus 1);
  `test_the_caches_drop_the_least_recently_used_past_their_limit`;
  `test_the_harness_empties_the_lighting_caches` (two tests in order, the second sees empty caches);
  the audit test passes with the new rows.
- [ ] **Step 2: they fail.** **Step 3: implement.**
- [ ] **Step 4: they pass**, plus a benchmark: one 32x32 frame lit by four lights, cold and cached;
  record the numbers in the module docstring (the spec's cost targets come from these).
- [ ] **Step 5: commit** ("Lighting: the stages in order, the free output, shape and lit-frame
  caches").

### Task 8: Scenes, policies and the sprite hook

**Files:** create `lighting/scene.py`, `sprites/tint.py`; modify `sprites/animated.py` (the
lit and unlit surfaces, the look, `apply_lighting`), `scenes/scene.py` (`Scene.lighting`,
`Scene.light_sprites`, SceneManager's render phase); Zombies' `hit_effects.py`, `kid.py`,
`zombie.py`, `tv.py` (their flash and fade become the look); tests
`tests/lighting/test_scene_lighting.py`, `tests/sprites/test_tint.py`, additions in
`tests/sprites/test_animated_sprite.py`, `tests/scenes/test_scene.py`,
`tests/scenes/test_scene_manager.py` and Zombies' zombie tests.

**The owner's decision (2026-11-24): one lighting step, just before the repaint.** The first
version refreshed lighting at the start of `Scene.update()` and also lit a sprite wherever its
image was rebuilt (`dt_tick`'s frame and look changes), so a frame changing both the light and
the sprite lit it twice, and a screen sprite moved in `update()` was lit one frame late. Lighting
changes only a pixel's color, never its alpha, and hitboxes come from visible pixels, so
collision and the pose rule never need the lit image: lighting moved to one step after
`Scene.update()` and before `LayeredDirty.draw`, lighting each sprite at most once per frame.
Effects games built from a sprite's colors (Zombies' white flash and fades) became part of the
look, applied after lighting. Review fix round 1 (owner): `drawn_frame_surface()` and
`drawn_frame_with_look()` were renamed `unlit_frame_surface()` and `unlit_frame_with_look()`,
since they are always unlit now (the old names raise an `AttributeError` naming the new ones);
tinted frames are cached and the look is set in one call (`set_look`).

**Interfaces — consumes:** `light_frame`, `LightSet`, `lights_for_sprite`, the strategy registries.
**Produces:**
- `class LitPolicy(enum.StrEnum)`: `ALL_ANIMATED = 'all-animated'` (default), `OPT_IN = 'opt-in'`.
- `class SceneLighting`: `lights: LightSet` (empty by default: an empty scene lights nothing),
  `policy: LitPolicy`, `settings: LightingSettings`, per-scene `LayeredParameters` for shape,
  normals and model; `exclude(*, sprite)`, `include(*, sprite)`; `is_lit(*, sprite) -> bool`
  (an `AnimatedSprite`, the scene has lights, and the policy says so).
- `Scene.lighting: SceneLighting`, created empty in `Scene.__init__`.
- The surfaces, lit and unlit (documented on the sprites docs page):
  `AnimatedSprite.unlit_frame_surface()` is always the unlit frame (at scale);
  `unlit_frame_with_look()` is it with the look, which is `image` during frame logic;
  `lit_frame_surface()` returns `light_frame(...).surface` for the current frame when bound, lit
  at native size (with mirrored lights when `mirrored`, equivalent to flipped normals; Review
  focus 4), then scaled as the unlit frame is, and the unlit frame when not bound;
  `lit_frame_with_look()` is it with the look, which is `image` after the lighting step.
- The look, applied after lighting in that order: `mirrored`, `tint` (`Tint(color, strength)`,
  a frozen model in `sprites/tint.py`: every visible pixel moved toward one color, alpha kept; a
  hit flash is a full-strength white tint) and `alpha`. A look or frame change rebuilds `image`
  unlit at once (collision reads it in the same `dt_tick`); a bound sprite's rebuild leaves out
  the tint, which keeps alpha, so its visible pixels are the same and the step adds it.
  `set_look(*, mirrored, tint, alpha)` sets all three with one rebuild (the setters call it;
  Zombies' `show_frame` uses it). Tinted frames are cached per (animation, frame, mirrored, lit)
  with the surface they were tinted from, for the last tint drawn only.
- The sprite's world position for lighting: `world_x`/`world_y` (plus `draw_offset`) when
  `is_world_positioned(sprite)`, otherwise its `rect.topleft` (screen space, camera at the
  origin), read at the lighting step.
- `Scene.light_sprites()`: the lighting step, engine-owned. `SceneManager._render_scene` runs
  `Scene.update()`, then it, then `Scene.render`; the transition captures run the same three.
  It calls `SceneLighting.light_sprites(*, sprites)`, which binds or unbinds each sprite per
  `lighting.is_lit` (`set_lighting` only stores the binding) and calls
  `AnimatedSprite.apply_lighting() -> bool`: when the sprite's binding, frame, look and image are
  those it was last lit with, nothing; when only the binding is new but its quantized light key
  is the same, it notes the binding; otherwise `image = lit_frame_with_look()`, computed once, and
  a shown sprite at dirty 0 is marked dirty 1 (dirty 2 stays; a hidden one stays unmarked). An
  unbound sprite whose image is still the lit one gets `unlit_frame_with_look()` back. A lit
  sprite's `image` is the engine's: one a game set itself is replaced at the next step.

- [ ] **Step 1: tests.** `test_a_scene_without_lights_draws_every_sprite_as_today` (byte-identical
  `unlit_frame_surface()` for several shipped sprites); `test_all_animated_lights_every_animated_sprite`;
  `test_an_excluded_sprite_is_not_lit`; `test_opt_in_lights_only_included_sprites`;
  `test_a_moving_light_changes_the_sprites_image`; `test_a_still_light_and_sprite_do_not_relight`
  (spy: no `light_frame` computation on the second frame); `test_a_flipped_scaled_sprite_is_lit_like_its_mirror`
  (Review focus 4); `test_a_world_sprite_is_lit_where_it_is_in_the_world` (camera moved, same light
  result). The lighting step (frames through `SceneManager._render_scene`): a light change with a
  frame or look change in one frame calls `light_frame` once; a screen sprite moved in `update()`
  is lit from its new position that frame; a still scene does no lighting work (no binding, no
  change key, no `light_frame`); hitboxes, visible bounds and masks are the same lit and unlit;
  frames with lights and a moving light equal a full repaint (#269's check); unlit sprites draw
  byte for byte as before; image is unlit during frame logic and lit after the step; a tint
  composes on the lit colors; dirty 2 stays pinned and a hidden sprite unmarked. Zombies: a lit
  zombie's flash is white over its lit shape, and its fade is its lit frame at a falling alpha,
  while the light moves.
- [ ] **Step 2: they fail.** **Step 3: implement.**
- [ ] **Step 4: they pass**, and the existing suites that read `unlit_frame_surface` still pass
  (`tests/sprites`, `tests/scenes`, every game's tests: no game declares lights, so nothing changes).
- [ ] **Step 5: commit** ("Lighting: scenes light their sprites, chosen by a named policy").

### Task 9: The determinism golden

**Files:** create `tests/lighting/test_lighting_golden.py`, `tests/lighting/golden/` (recorded
deliberately, with a provenance line, the project's rule on goldens).

**Interfaces — consumes:** `light_frame`, `DEFAULT_LIGHT_SET`.

- [ ] **Step 1: test.** `test_reference_sprites_light_to_the_recorded_bytes`: three reference frames
  (a flat disc, `tests/fixtures/sprites/girl.toml`'s first frame, a frame with partial alpha), each
  under three light sets (the default sun; two colored point lights; toon with specular), compared
  to recorded bytes (SHA-256 per lit frame stored in a small JSON file, plus the PNGs for a person
  to look at).
- [ ] **Step 2: record** the golden on this machine with a recording flag; commit it with its
  provenance line.
- [ ] **Step 3: run** on every CI platform (the normal suite does); if a platform differs, the
  failure names the frame and light set, and the fix is to move the differing step to integer
  math (spec 5.7), not to loosen the comparison.
- [ ] **Step 4: commit** ("Lighting: a cross-platform golden of reference sprites under reference
  lights").

### Task 10: The debug overlay's Lighting panel, and the docs

**Files:** modify `debug/overlay.py` (`DebugPanel.LIGHTING`, `DebugOverlay.font`),
`debug/panels.py` (`draw_lighting_panel`), `lighting/pipeline.py` (cache traffic),
`lighting/scene.py` (the step's report), `sprites/animated.py` (`lighting_stages()`, the scaled
store's traffic and size); create `docs/glitchygames/lighting/index.md`; modify `zensical.yml`;
tests in `tests/debug/test_lighting_panel.py` (the Audio panel's own-file pattern), plus the
lighting and sprite test files.

**Interfaces — produces:** `draw_lighting_panel(*, surface: pygame.Surface, overlay: DebugOverlay,
info: DebugFrameInfo, scene: InspectedScene, screen_offset: tuple[int, int]) -> None`: for the lit
sprite under the mouse (or the first lit sprite), a strip of the stage pictures (albedo, regions,
height, normals, each light's share, the lit frame) scaled up by a whole number, and the resolved
parameters with their source layer (`ENGINE`, `GAME`, `AI`), in the overlay's font (the engine's
bundled debug font). **(Changed in Task 10:** the panel needs the scene, to find its lit sprites,
and the screen offset, to find the one under the mouse, so it takes them as the world panels do.
Added for Task 6's benchmarks: the step's figures above the strip (its time from
`clock.measured_seconds()` with the mean and maximum of the newest 120 steps, sprites lit,
relights, each cache's hits and misses during the step, entries and memory against its budget,
the policy, the light count and the shown sprite's quantized light key), from
`SceneLighting.last_step_report` (`LightingStepReport`), `LightingCache.traffic()`
(`CacheTraffic`) and `AnimatedSprite.lit_surface_store_traffic` / `lit_surface_store_size`; the
stages from `AnimatedSprite.lighting_stages()`.)

- [ ] **Step 1: tests.** `test_the_lighting_panel_shows_each_stage_of_the_sprite_under_the_mouse`
  (pixels of the strip equal each map's `as_surface()` scaled); `test_the_panel_names_each_parameters_source`;
  `test_the_panel_says_when_nothing_is_lit`; F4 cycles to it in declaration order.
- [ ] **Step 2: they fail.** **Step 3: implement** the panel and write the docs page: what lighting
  is, the stages and their strategies, layers and sources, policies, the caches, how a game
  declares lights and glow (an example), and what is not built yet (the held-to-profile mode, the
  AI layer).
- [ ] **Step 4: they pass**; `uv run nox -s lint-docs-3.15` builds the docs strictly.
- [ ] **Step 5: commit** ("Lighting: a debug panel showing every stage, and the docs").

---

## Done when

- Every task's tests pass; ruff, basedpyright and ty are clean; the lighting modules are at 100%.
- No game declares lights, so every game's tests, golden replays and drawn frames are unchanged.
- The benchmark numbers are recorded, for the owl demo (sub-plan 3) to judge against.
