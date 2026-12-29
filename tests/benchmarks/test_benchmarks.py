"""Performance benchmarks for core GlitchyGames operations.

Uses pytest-benchmark to measure and track performance of critical
code paths that run every frame or are called frequently.

Run benchmarks:
    pytest tests/benchmarks/ --benchmark-only
    nox -s performance_test
"""

from pathlib import Path

import pygame

from glitchygames.ai_introspection import ReadOptions, plain_value, read_object
from glitchygames.camera import Camera2D
from glitchygames.collision import CollisionManager
from glitchygames.events.mouse import MousePointer, sprites_under_pointer
from glitchygames.game_objects.ball import (
    BallSprite,
    SpeedUpAxes,
    SpeedUpCurve,
    SpeedUpSettings,
    SpeedUpTrigger,
)
from glitchygames.lighting.lights import (
    AmbientLight,
    DirectionalLight,
    SpriteSpaceLights,
    SpriteSpacePointLight,
)
from glitchygames.lighting.materials import MaterialParameters
from glitchygames.lighting.model import DEFAULT_LIGHT_MODEL, LightingParameters
from glitchygames.lighting.normals import DEFAULT_NORMAL_STRATEGY, NormalParameters
from glitchygames.lighting.parameters import LayeredParameters
from glitchygames.lighting.pipeline import (
    LIT_FRAME_CACHE,
    SHAPE_CACHE,
    LightingSettings,
    light_frame,
    light_frame_with_stages,
)
from glitchygames.lighting.shape import DEFAULT_SHAPE_STRATEGY, DistanceBevelParameters
from glitchygames.recording_history import frame_content_hash
from glitchygames.scenes import Scene
from glitchygames.sprite_calls import RemovalNotingGroup, skipping_removed_from_group
from glitchygames.sprites import SpriteFactory
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.sprites.root_sprite import RootSprite
from glitchygames.sprites.sprite import Sprite
from glitchygames.tracing import read_trace_result
from glitchygames.world import CoordinateSpace, position_world_sprites

# The engine's own sprite test data (Bitmappy keeps its sprite library)
SPRITE_FIXTURES_DIRECTORY = Path(__file__).resolve().parents[1] / 'fixtures' / 'sprites'

# Path to the static sprite fixture
STATIC_TOML = str(
    SPRITE_FIXTURES_DIRECTORY / 'static.toml',
)

# Brave Adventurer's golden replay, in its own package's fixtures since it moved
BRAVE_ADVENTURER_GOLDEN = (
    Path(__file__).resolve().parents[2]
    / 'src'
    / 'games'
    / 'brave-adventurer'
    / 'tests'
    / 'fixtures'
    / 'replays'
    / 'golden-classic.jsonl.gz'
)

# Frame time at 60 FPS
DT_60FPS = 1.0 / 60.0


# ---------------------------------------------------------------------------
# Ball physics benchmarks
# ---------------------------------------------------------------------------
class TestBallPhysicsBenchmarks:
    """Benchmark BallSprite physics operations."""

    def _create_ball_at_center(self):
        """Create a ball positioned at center with diagonal velocity.

        Returns:
            object: The result.

        """
        ball = BallSprite()
        ball.world_x = 400.0
        ball.world_y = 300.0
        ball.speed.x = 200.0
        ball.speed.y = 150.0
        return ball

    def test_ball_dt_tick_single_frame(self, benchmark):
        """Benchmark a single dt_tick call (the per-frame physics update)."""
        ball = self._create_ball_at_center()

        benchmark(ball.dt_tick, DT_60FPS)

    def test_ball_dt_tick_60_frames(self, benchmark):
        """Benchmark 60 consecutive dt_tick calls (one second of physics)."""
        ball = self._create_ball_at_center()

        def run_one_second():
            for _ in range(60):
                ball.dt_tick(DT_60FPS)

        benchmark(run_one_second)

    def test_ball_dt_tick_with_linear_speedup(self, benchmark):
        """Benchmark dt_tick with continuous linear speed-up enabled."""
        ball = self._create_ball_at_center()
        ball.speed_up_settings = SpeedUpSettings(
            triggers=SpeedUpTrigger.CONTINUOUS,
            curve=SpeedUpCurve.LINEAR,
            axes=SpeedUpAxes.BOTH,
        )

        benchmark(ball.dt_tick, DT_60FPS)

    def test_ball_dt_tick_with_logarithmic_speedup(self, benchmark):
        """Benchmark dt_tick with continuous logarithmic speed-up enabled."""
        ball = self._create_ball_at_center()
        ball.speed_up_settings = SpeedUpSettings(
            triggers=SpeedUpTrigger.CONTINUOUS,
            curve=SpeedUpCurve.LOGARITHMIC,
            axes=SpeedUpAxes.BOTH,
        )

        benchmark(ball.dt_tick, DT_60FPS)

    def test_ball_bounce_detection(self, benchmark):
        """Benchmark boundary collision detection when ball hits a wall."""
        ball = self._create_ball_at_center()
        # Position ball at top boundary to trigger bounce
        ball.world_y = 0.0
        ball.speed.y = -100.0

        benchmark(ball.dt_tick, DT_60FPS)


# ---------------------------------------------------------------------------
# Animated sprite benchmarks
# ---------------------------------------------------------------------------
class TestAnimatedSpriteBenchmarks:
    """Benchmark AnimatedSprite operations."""

    def _create_multi_frame_sprite(self, frame_count):
        """Create an AnimatedSprite with the given number of frames.

        Returns:
            object: The result.

        """
        sprite = AnimatedSprite()
        surfaces = []
        for _ in range(frame_count):
            surface = pygame.Surface((8, 8))
            surfaces.append(SpriteFrame(surface, duration=0.1))
        sprite._animations = {'idle': surfaces}
        sprite.frame_manager.current_animation = 'idle'
        sprite._is_playing = True
        sprite._is_looping = True
        return sprite

    def test_animated_sprite_update_10_frames(self, benchmark):
        """Benchmark animation update with 10 frames."""
        sprite = self._create_multi_frame_sprite(10)
        benchmark(sprite.update, DT_60FPS)

    def test_animated_sprite_update_50_frames(self, benchmark):
        """Benchmark animation update with 50 frames."""
        sprite = self._create_multi_frame_sprite(50)
        benchmark(sprite.update, DT_60FPS)

    def test_animated_sprite_update_100_frames(self, benchmark):
        """Benchmark animation update with 100 frames."""
        sprite = self._create_multi_frame_sprite(100)
        benchmark(sprite.update, DT_60FPS)

    def test_animated_sprite_set_frame(self, benchmark):
        """Benchmark direct frame selection."""
        sprite = self._create_multi_frame_sprite(50)

        frame_index = 0

        def cycle_frames():
            nonlocal frame_index
            sprite.set_frame(frame_index % 50)
            frame_index += 1

        benchmark(cycle_frames)

    def test_animated_sprite_load_from_toml(self, benchmark):
        """Benchmark loading a sprite from TOML file."""
        benchmark(AnimatedSprite, filename=STATIC_TOML)

    def test_animated_sprite_play_animation(self, benchmark):
        """Benchmark switching to an animation."""
        sprite = self._create_multi_frame_sprite(10)
        walk_frames = [SpriteFrame(pygame.Surface((8, 8)), duration=0.1) for _ in range(10)]
        sprite.add_animation('walk', walk_frames)

        animation_names = ['idle', 'walk']
        call_count = 0

        def switch_animation():
            nonlocal call_count
            sprite.play(animation_names[call_count % 2])
            call_count += 1

        benchmark(switch_animation)


def test_benchmark_frame_content_hash_of_the_largest_golden_frame(benchmark):
    """Hash one frame (105 sprites, about 7 KB of JSON): about 107 microseconds (2026-10-21)."""
    frames = read_trace_result(path=BRAVE_ADVENTURER_GOLDEN).trace['frames']
    largest = max(frames, key=lambda frame: len(frame.get('sprites', [])))
    digest = benchmark(lambda: frame_content_hash(frame_record=largest))
    assert len(digest) == 16


class _BenchmarkWorldSprite(pygame.sprite.DirtySprite):
    """A world sprite at a fractional position, as the world games' sprites are."""

    COORDINATE_SPACE = CoordinateSpace.WORLD

    def __init__(self, *, world_x: float, world_y: float) -> None:
        """Create the sprite with a small real surface.

        Args:
            world_x: World X of the sprite's top-left.
            world_y: World Y of the sprite's top-left.

        """
        super().__init__()
        self.world_x = world_x
        self.world_y = world_y
        image = pygame.Surface((8, 8))
        self.image = image
        self.rect = image.get_rect()


def test_benchmark_position_world_sprites_for_one_hundred_sprites(benchmark):
    """Benchmark the per-frame positioning step: brave-adventurer holds about 100 world sprites."""
    camera = Camera2D(320, 240)
    camera.world_x = 123.4
    camera.world_y = 5.6
    sprites = [
        _BenchmarkWorldSprite(world_x=index * 7.3 - 100.1, world_y=(index % 9) * 11.7)
        for index in range(100)
    ]
    benchmark(position_world_sprites, sprites=sprites, camera=camera, screen_size=(320, 240))


class _BenchmarkEngineSprite(RootSprite):
    """An engine sprite with SpriteInterface's empty update_nested_sprites, as most games' are."""


def test_benchmark_scene_update_over_two_hundred_fifty_five_sprites(benchmark):
    """Benchmark Scene.update's passes: Mr. Muncher's scene holds about 255 clean sprites.

    The nested-sprites pass and the animated check are decided once per class, not per sprite per
    frame (bugs/2026-12-28-scene-update-asked-every-sprite-every-frame.md).
    """
    scene = Scene()
    scene.dirty = 0
    for _ in range(255):
        sprite = _BenchmarkEngineSprite()
        sprite.image = pygame.Surface((4, 4))
        sprite.rect = sprite.image.get_rect()
        sprite.dirty = 0
        scene.all_sprites.add(sprite)
    benchmark(scene.update)


def test_benchmark_position_world_sprites_for_one_thousand_sprites(benchmark):
    """Benchmark the positioning step at a crowd's size: the per-sprite cost shows at 1000."""
    camera = Camera2D(320, 240)
    camera.world_x = 123.4
    camera.world_y = 5.6
    sprites = [
        _BenchmarkWorldSprite(world_x=index * 7.3 - 100.1, world_y=(index % 9) * 11.7)
        for index in range(1000)
    ]
    benchmark(position_world_sprites, sprites=sprites, camera=camera, screen_size=(320, 240))


def test_benchmark_scene_render_with_three_hundred_of_one_thousand_sprites_moving(benchmark):
    """Benchmark Scene.render on a busy frame: 300 of 1000 scattered sprites move each frame.

    A frame with more than DIRTY_SPRITE_LIMIT dirty sprites is covered by one rect, not pygame's
    merge of a rect per sprite and old position
    (bugs/2026-12-28-dirty-rect-draw-covers-a-busy-frame-at-once.md).
    """
    scene = Scene()
    scene.dirty = 0
    screen = pygame.Surface((800, 480))
    sprites = []
    for index in range(1000):
        sprite = _BenchmarkEngineSprite()
        sprite.image = pygame.Surface((16, 16))
        sprite.rect = pygame.Rect((index * 37) % 780, (index * 53) % 460, 16, 16)
        sprite.dirty = 1
        sprites.append(sprite)
        scene.all_sprites.add(sprite)
    scene.render(screen)

    def move_and_render() -> None:
        for sprite in sprites[:300]:
            sprite.rect = sprite.rect.move(1 if sprite.rect.x < 700 else -700, 0)
            sprite.dirty = 1
        scene.render(screen)

    benchmark(move_and_render)


class _BenchmarkTickingSprite(Sprite):
    """An engine sprite with ``Sprite.dt_tick``, as the games' sprites have."""


def test_benchmark_scene_tick_sprites_over_two_hundred_fifty_five_sprites(benchmark):
    """Benchmark Scene.tick_sprites: Mr. Muncher's scene holds about 255 sprites.

    The pass decides once per class what its sprites need, not per sprite per frame
    (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md).
    """
    scene = Scene()
    for _ in range(255):
        scene.all_sprites.add(_BenchmarkTickingSprite(x=0, y=0, width=4, height=4))
    benchmark(scene.tick_sprites, dt=0.016)


def _small_scene() -> Scene:
    """A scene of PaddleSlap's size: four sprites, all clean but for what a frame moves."""
    scene = Scene()
    scene.dirty = 0
    for index in range(4):
        sprite = _BenchmarkTickingSprite(x=index * 40, y=10, width=20, height=20)
        sprite.image = pygame.Surface((20, 20))
        sprite.rect = pygame.Rect(index * 40, 10, 20, 20)
        sprite.dirty = 0
        scene.all_sprites.add(sprite)
        sprite.dirty = 0
    return scene


def test_benchmark_small_scene_tick_sprites(benchmark):
    """Benchmark Scene.tick_sprites on four sprites: the fixed cost of the pass shows here.

    Every golden replay is a small scene, and a pass's own set-up is paid by every frame of it
    (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md).
    """
    scene = _small_scene()
    benchmark(scene.tick_sprites, dt=0.016)


def test_benchmark_small_scene_update(benchmark):
    """Benchmark Scene.update on four clean sprites (the nested-sprites pass finds no handler)."""
    scene = _small_scene()
    benchmark(scene.update)


def test_benchmark_small_scene_render_with_two_sprites_moving(benchmark):
    """Benchmark Scene.render on a quiet frame: two of four sprites move, far under the limit."""
    scene = _small_scene()
    screen = pygame.Surface((320, 240))
    scene.render(screen)
    moving = scene.all_sprites.sprites()[:2]

    def move_and_render() -> None:
        for sprite in moving:
            sprite.rect = sprite.rect.move(1, 0)
            sprite.dirty = 1
        scene.render(screen)

    benchmark(move_and_render)


def test_benchmark_dispatch_walk_over_two_hundred_fifty_five_sprites(benchmark):
    """Benchmark the event dispatch walk (``skipping_removed_from_group``) on the engine's group.

    Nothing leaves during the walk, so the group, which notes removals, is asked nothing per
    sprite (bugs/2026-12-28-removal-hook-marks-who-left-during-a-walk.md).
    """
    scene = Scene()
    for _ in range(255):
        scene.all_sprites.add(_BenchmarkTickingSprite(x=0, y=0, width=4, height=4))
    sprites = scene.all_sprites.sprites()

    def walk() -> None:
        for _ in skipping_removed_from_group(sprites, group=scene.all_sprites):
            pass

    benchmark(walk)


# ---------------------------------------------------------------------------
# Lighting benchmarks (the numbers are recorded in glitchygames.lighting.pipeline's docstring)
# ---------------------------------------------------------------------------
LIGHTING_FRAME_SIZE = 32


def _lighting_disc_frame() -> pygame.Surface:
    """A 32x32 per-pixel-alpha frame: a red disc with a blue core, on transparent pixels.

    Returns:
        pygame.Surface: The frame.

    """
    size = LIGHTING_FRAME_SIZE
    surface = pygame.Surface((size, size), pygame.SRCALPHA, 32)
    surface.fill((0, 0, 0, 0))
    pygame.draw.circle(surface, (200, 40, 40, 255), (size // 2, size // 2), size * 2 // 5)
    pygame.draw.circle(surface, (40, 60, 200, 255), (size // 2, size // 2), size // 6)
    return surface


def _four_lights() -> SpriteSpaceLights:
    """Ambient, a sun and two point lights around the 32x32 frame.

    Returns:
        SpriteSpaceLights: The lights.

    """
    return SpriteSpaceLights(
        ambient=AmbientLight(intensity=0.2),
        directionals=(DirectionalLight(intensity=0.6),),
        points=(
            SpriteSpacePointLight(
                x=4.0,
                y=4.0,
                height=8.0,
                color=(255, 200, 120),
                intensity=1.0,
                minimum_distance=1.0,
            ),
            SpriteSpacePointLight(
                x=28.0,
                y=30.0,
                height=6.0,
                color=(120, 160, 255),
                intensity=0.8,
                minimum_distance=1.0,
            ),
        ),
        sprite_width=LIGHTING_FRAME_SIZE,
        sprite_height=LIGHTING_FRAME_SIZE,
    )


def _default_lighting_settings() -> LightingSettings:
    """The engine's default strategies, free output.

    Returns:
        LightingSettings: The settings.

    """
    return LightingSettings(
        shape_strategy=DEFAULT_SHAPE_STRATEGY,
        shape_parameters=LayeredParameters(defaults=DistanceBevelParameters()),
        normal_strategy=DEFAULT_NORMAL_STRATEGY,
        normal_parameters=LayeredParameters(defaults=NormalParameters()),
        materials=LayeredParameters(defaults=MaterialParameters()),
        light_model=DEFAULT_LIGHT_MODEL,
        model_parameters=LayeredParameters(defaults=LightingParameters()),
    )


def _empty_lighting_caches() -> None:
    """Empty both lighting caches, so the next light computes every stage."""
    SHAPE_CACHE.clear()
    LIT_FRAME_CACHE.clear()


def test_benchmark_light_frame_cold(benchmark):
    """Light a 32x32 frame with four lights from empty caches: every stage runs."""
    frame, lights, settings = _lighting_disc_frame(), _four_lights(), _default_lighting_settings()

    def light_cold():
        return light_frame(
            frame_surface=frame, frame_fingerprint='disc', lights=lights, settings=settings
        )

    lit = benchmark.pedantic(light_cold, setup=_empty_lighting_caches, rounds=200)
    assert lit.surface.get_size() == (LIGHTING_FRAME_SIZE, LIGHTING_FRAME_SIZE)


def test_benchmark_light_frame_cached(benchmark):
    """Light the same frame again under the same key: a lit-frame cache hit.

    Each round builds its own lights and settings, as a caller lighting a frame each draw does,
    so the lights' key and the settings' fingerprints are worked out every round.
    """
    frame = _lighting_disc_frame()
    first = light_frame(
        frame_surface=frame,
        frame_fingerprint='disc',
        lights=_four_lights(),
        settings=_default_lighting_settings(),
    )

    def light_cached():
        return light_frame(
            frame_surface=frame,
            frame_fingerprint='disc',
            lights=_four_lights(),
            settings=_default_lighting_settings(),
        )

    assert benchmark(light_cached) is first


def test_benchmark_light_frame_relit_from_the_cached_shape(benchmark):
    """Light the frame with only the lit-frame cache emptied: a moved light, the shape side kept."""
    frame, lights, settings = _lighting_disc_frame(), _four_lights(), _default_lighting_settings()
    light_frame(frame_surface=frame, frame_fingerprint='disc', lights=lights, settings=settings)

    def light_from_the_cached_shape():
        return light_frame(
            frame_surface=frame, frame_fingerprint='disc', lights=lights, settings=settings
        )

    lit = benchmark.pedantic(light_from_the_cached_shape, setup=LIT_FRAME_CACHE.clear, rounds=500)
    assert len(SHAPE_CACHE) == 1
    assert lit.surface.get_size() == (LIGHTING_FRAME_SIZE, LIGHTING_FRAME_SIZE)


def test_benchmark_light_frame_with_stages_from_warm_caches(benchmark):
    """Ask for every stage map of a frame already lit: the debug panel's one sprite."""
    frame, lights, settings = _lighting_disc_frame(), _four_lights(), _default_lighting_settings()
    lit = light_frame(
        frame_surface=frame, frame_fingerprint='disc', lights=lights, settings=settings
    )

    def light_with_stages():
        return light_frame_with_stages(
            frame_surface=frame, frame_fingerprint='disc', lights=lights, settings=settings
        )

    assert benchmark(light_with_stages).lit is lit


def test_benchmark_the_ai_reading_an_animated_sprite(benchmark):
    """What the AI's tools pay per sprite: a loaded sprite read with properties on.

    The path rule runs on every string read; its roots are found once per import path
    (``ai_introspection.resource_roots``), so a read never walks the file system.
    """
    sprite = SpriteFactory.load_sprite()
    options = ReadOptions(include_properties=True)

    description = benchmark(read_object, value=sprite, depth=3, options=options)

    assert description['source_path'] == 'glitchygames/assets/raspberry.toml'


def test_benchmark_the_path_rule_on_strings_that_are_not_paths(benchmark):
    """A game's text, API routes and paths outside every root: each sent as it is."""
    strings = [f'/api/v{number}/sprites' for number in range(500)] + [
        f'score {number}' for number in range(500)
    ]

    def send_each():
        # One by one: a list is cut to its first MAXIMUM_ITEMS
        return [plain_value(value=text, depth=1, sprite_ids=None) for text in strings]

    assert benchmark(send_each) == strings


# ---------------------------------------------------------------------------
# Mouse hit test (bugs/2026-12-28-the-mouse-hit-test-looped-over-every-sprite-per-event.md)
# ---------------------------------------------------------------------------
MOUSE_HIT_TEST_SPRITE_COUNT = 1000


def _mouse_hit_test_group() -> pygame.sprite.LayeredDirty:
    group = pygame.sprite.LayeredDirty()
    for index in range(MOUSE_HIT_TEST_SPRITE_COUNT):
        Sprite(x=(index * 37) % 2400, y=(index * 53) % 560, width=16, height=16, groups=group)
    return group


def test_benchmark_mouse_hit_test_cached_rect_list_for_one_thousand_sprites(benchmark):
    """One mouse event's hit test through the group's rect list (a fifth of the old loop)."""
    group = _mouse_hit_test_group()
    sprites_under_pointer(group=group, pos=(100, 100))
    benchmark(sprites_under_pointer, group=group, pos=(100, 100))


def test_benchmark_mouse_hit_test_spritecollide_for_one_thousand_sprites(benchmark):
    """The hit test before the rect list, for comparison: pygame's spritecollide loop."""
    group = _mouse_hit_test_group()
    benchmark(
        pygame.sprite.spritecollide,
        sprite=MousePointer(pos=(100, 100)),
        group=group,
        dokill=False,
    )


def test_benchmark_hitbox_bounds_of_sprites_sharing_one_compile(benchmark):
    """What thirty-two sprites loaded from one file pay to read every frame's hitbox bounds.

    The compile's frames are shared and never changed, so the bounds are measured once for all
    of them (``SpriteFrame.opaque_bounds``), not once per sprite.
    """
    sprite_count = 32

    def load_sprites():
        return ([SpriteFactory.load_sprite() for _ in range(sprite_count)],), {}

    def read_every_bounds(sprites):
        for sprite in sprites:
            for frames in sprite.animation_data.values():
                for frame in frames:
                    frame.opaque_bounds()

    benchmark.pedantic(read_every_bounds, setup=load_sprites, rounds=50)


def _collision_sprites(*, positions):
    """Real sprites in a pygame group, as a game's bullets and enemies are, at the positions."""
    group = pygame.sprite.Group()
    sprites = []
    for x, y in positions:
        sprite = pygame.sprite.Sprite()
        image = pygame.Surface((4, 4))
        sprite.image = image
        sprite.rect = image.get_rect(topleft=(x, y))
        sprites.append(sprite)
    group.add(*sprites)
    return group, sprites


def test_benchmark_a_collision_pass_where_every_bullet_hits_every_enemy(benchmark):
    """10 bullets on 300 enemies: 3000 callbacks, so a pass that rescans per callback is slow.

    The audit measured 1.4 ms before Bundle 9's removed-sprite skip, 108 ms with its rescan after
    every callback; the pass now walks the layers again only after a callback changed one.
    """
    manager = CollisionManager()
    bullets = manager.add_layer('bullets')
    enemies = manager.add_layer('enemies')
    _bullet_group, bullet_sprites = _collision_sprites(positions=[(0, 0)] * 10)
    _enemy_group, enemy_sprites = _collision_sprites(positions=[(0, 0)] * 300)
    for sprite in bullet_sprites:
        bullets.add(sprite)
    for sprite in enemy_sprites:
        enemies.add(sprite)
    hits = []

    def count_hit(_bullet, _enemy):
        hits.append(1)

    manager.check_overlap('bullets', 'enemies', count_hit)
    assert len(hits) == 10 * 300

    benchmark(manager.check_overlap, 'bullets', 'enemies', count_hit)


def test_benchmark_a_collision_pass_inside_one_crowded_layer(benchmark):
    """300 sprites in one layer, each overlapping its neighbors: the same-layer pairs."""
    manager = CollisionManager()
    crowd = manager.add_layer('crowd')
    _group, sprites = _collision_sprites(
        positions=[((index % 50) * 3, (index // 50) * 3) for index in range(300)]
    )
    for sprite in sprites:
        crowd.add(sprite)
    hits = []

    def count_hit(_first, _second):
        hits.append(1)

    manager.check_overlap('crowd', 'crowd', count_hit)
    assert hits

    benchmark(manager.check_overlap, 'crowd', 'crowd', count_hit)


def test_benchmark_a_collision_pass_where_every_bullet_hits_every_enemy_in_engine_groups(benchmark):
    """The same 10 x 300 pass with sprites in the engine's group, which says when one dies.

    After the first callback a pass asks no sprite whether it is alive until one has left a group
    (Bundle 10; a plain pygame group, benchmarked above, is still asked for every pair).
    """
    manager = CollisionManager()
    bullets = manager.add_layer('bullets')
    enemies = manager.add_layer('enemies')
    group = RemovalNotingGroup()
    bullet_sprites = []
    enemy_sprites = []
    for sprites, count in ((bullet_sprites, 10), (enemy_sprites, 300)):
        for _ in range(count):
            sprite = pygame.sprite.DirtySprite()
            image = pygame.Surface((4, 4))
            sprite.image = image
            sprite.rect = image.get_rect(topleft=(0, 0))
            sprites.append(sprite)
    group.add(*bullet_sprites, *enemy_sprites)
    for sprite in bullet_sprites:
        bullets.add(sprite)
    for sprite in enemy_sprites:
        enemies.add(sprite)
    hits = []

    def count_hit(_bullet, _enemy):
        hits.append(1)

    manager.check_overlap('bullets', 'enemies', count_hit)
    assert len(hits) == 10 * 300

    benchmark(manager.check_overlap, 'bullets', 'enemies', count_hit)
