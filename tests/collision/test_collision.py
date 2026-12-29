"""Tests for collision detection, layers, and push-out resolution."""

from dataclasses import dataclass, field

import pygame
import pytest

from glitchygames.collision import (
    CollisionLayer,
    CollisionManager,
    check_aabb_overlap,
    compute_push_out,
    get_collision_rect,
    get_collision_rect_with_margin,
)
from glitchygames.collision.bounds import (
    opaque_bounds,
    sprite_opaque_bounds,
    trims_transparent_hitbox,
)
from glitchygames.collision.detection import snapped_world_position
from glitchygames.collision.layers import get_sprite_collision_rect
from glitchygames.pixel_snap import PixelSnapMode, set_active_default_snap_mode
from glitchygames.sprite_calls import RemovalNotingGroup
from glitchygames.sprites import RootSprite
from glitchygames.sprites import root_sprite as root_sprite_module
from glitchygames.sprites.root_sprite import FIXED_IMAGE_CHECK_VARIABLE, FixedImageChangedError


def _default_rect(world_x: float, world_y: float, size: int = 32) -> pygame.Rect:
    """Create a default rect at world position."""
    return pygame.Rect(round(world_x), round(world_y), size, size)


@dataclass
class FakeSprite:
    """Minimal sprite with world position and rect."""

    world_x: float = 0.0
    world_y: float = 0.0
    rect: pygame.Rect = field(default_factory=lambda: pygame.Rect(0, 0, 32, 32))

    def __post_init__(self):  # ruff: ignore[undocumented-magic-method]
        self.rect = _default_rect(self.world_x, self.world_y)


class KillableSprite(pygame.sprite.Sprite):
    """A real pygame sprite with a world position, as a game's bullet or enemy is."""

    def __init__(self, world_x: float, world_y: float) -> None:
        """Place the sprite; join groups with Group.add."""
        super().__init__()
        self.world_x = world_x
        self.world_y = world_y
        self.rect = _default_rect(world_x, world_y)


@dataclass
class HitboxSprite:
    """Sprite with a TOML-style hitbox method."""

    world_x: float = 0.0
    world_y: float = 0.0
    rect: pygame.Rect = field(default_factory=lambda: pygame.Rect(0, 0, 32, 32))
    hitbox_offset_x: int = 4
    hitbox_offset_y: int = 2
    hitbox_width: int = 24
    hitbox_height: int = 28

    def __post_init__(self):  # ruff: ignore[undocumented-magic-method]
        self.rect = _default_rect(self.world_x, self.world_y)

    def get_hitbox_world_rect(
        self,
        world_x: float,
        world_y: float,
    ) -> pygame.Rect:
        """Simulate AnimatedSprite.get_hitbox_world_rect."""
        return pygame.Rect(
            round(world_x) + self.hitbox_offset_x,
            round(world_y) + self.hitbox_offset_y,
            self.hitbox_width,
            self.hitbox_height,
        )


# --- Detection ---


class TestGetSpriteCollisionRect:
    """Public sprite-to-collision-rect lookup shared by layers and the debug overlay."""

    def test_is_public_and_uses_world_position(self, mocker):
        """Sprites with world_x/world_y get their rect at the world position."""
        sprite = mocker.Mock(spec=['world_x', 'world_y', 'rect'])
        sprite.world_x, sprite.world_y = 100.0, 50.0
        sprite.rect = pygame.Rect(0, 0, 10, 20)
        rect = get_sprite_collision_rect(sprite)
        assert (rect.x, rect.y) == (100, 50)

    def test_sprite_without_world_position_uses_its_rect(self, mocker):
        """UI sprites without world_x/world_y fall back to their screen rect."""
        sprite = mocker.Mock(spec=['rect'])
        sprite.rect = pygame.Rect(7, 8, 9, 10)
        assert get_sprite_collision_rect(sprite) == pygame.Rect(7, 8, 9, 10)

    def test_sprite_without_any_rect_gets_empty_rect(self, mocker):
        """Sprites with neither world position nor rect get an empty rect."""
        sprite = mocker.Mock(spec=['rect'])
        sprite.rect = None
        assert get_sprite_collision_rect(sprite) == pygame.Rect(0, 0, 0, 0)


class TestGetCollisionRect:
    """Hitbox-aware collision rect generation."""

    def test_sprite_without_hitbox_uses_full_rect(self):
        """Sprites without get_hitbox_world_rect use their full rect."""
        sprite = FakeSprite(world_x=100.0, world_y=200.0)
        rect = get_collision_rect(sprite, world_x=100.0, world_y=200.0)
        assert rect == pygame.Rect(100, 200, 32, 32)

    def test_sprite_with_hitbox_uses_hitbox(self):
        """Sprites with get_hitbox_world_rect use their TOML hitbox."""
        sprite = HitboxSprite(world_x=100.0, world_y=200.0)
        rect = get_collision_rect(sprite, world_x=100.0, world_y=200.0)
        # Hitbox offset (4, 2) applied to world position
        assert rect == pygame.Rect(104, 202, 24, 28)

    def test_margin_shrinks_rect(self):
        """Margin creates a forgiveness zone around the collision rect."""
        sprite = FakeSprite(world_x=100.0, world_y=200.0)
        rect = get_collision_rect_with_margin(
            sprite,
            world_x=100.0,
            world_y=200.0,
            margin=4,
        )
        # 32x32 shrunk by 4 on each side = 24x24 at (104, 204)
        assert rect.width == 24
        assert rect.height == 24
        assert rect.topleft == (104, 204)

    def test_zero_margin_keeps_the_full_rect(self):
        """A margin of 0 (the default) returns the collision rect unchanged."""
        sprite = FakeSprite(world_x=100.0, world_y=200.0)

        rect = get_collision_rect_with_margin(sprite, world_x=100.0, world_y=200.0)

        assert rect == pygame.Rect(100, 200, 32, 32)

    @pytest.mark.parametrize(
        ('width', 'height', 'margin', 'expected'),
        [
            # Narrower and shorter than twice the margin: empty, at its centre
            (0, 0, 2, pygame.Rect(10, 10, 0, 0)),
            (3, 3, 2, pygame.Rect(11, 11, 0, 0)),
            # Only the height is too small: the width shrinks, the height empties
            (10, 4, 3, pygame.Rect(13, 12, 4, 0)),
        ],
    )
    def test_a_margin_wider_than_the_rect_leaves_it_empty_at_its_centre(
        self, width, height, margin, expected
    ):
        """A side shorter than twice the margin shrinks to zero, never to a negative size.

        pygame-ce normalises a negative size, so ``Rect(10, 10, 0, 0).inflate(-4, -4)`` became
        ``Rect(12, 12, -4, -4)``, which collides with a rect around it: a box meant to be too
        small to hit grew into a hittable one (found by the Zombies Ain't My Neighbors character
        BOM's audit 2).
        """
        sprite = HitboxSprite(
            hitbox_offset_x=10, hitbox_offset_y=10, hitbox_width=width, hitbox_height=height
        )

        rect = get_collision_rect_with_margin(sprite, world_x=0.0, world_y=0.0, margin=margin)

        assert rect == expected
        assert not rect.colliderect(pygame.Rect(0, 0, 40, 40))

    @pytest.mark.parametrize('margin', [0, 1, 2, 3, 5, 8, 17])
    @pytest.mark.parametrize(('width', 'height'), [(0, 0), (1, 7), (6, 6), (16, 3), (24, 28)])
    def test_a_margin_never_grows_or_moves_the_rect(self, width, height, margin):
        """The margin only shrinks: the result never outgrows the hitbox or leaves it."""
        sprite = HitboxSprite(
            hitbox_offset_x=10, hitbox_offset_y=10, hitbox_width=width, hitbox_height=height
        )
        hitbox = get_collision_rect(sprite, world_x=0.0, world_y=0.0)

        rect = get_collision_rect_with_margin(sprite, world_x=0.0, world_y=0.0, margin=margin)

        assert rect.width >= 0
        assert rect.height >= 0
        assert rect.width <= hitbox.width
        assert rect.height <= hitbox.height
        assert hitbox.left <= rect.left <= rect.right <= hitbox.right
        assert hitbox.top <= rect.top <= rect.bottom <= hitbox.bottom


class TestCheckAABBOverlap:
    """AABB overlap detection."""

    def test_overlapping_rects(self):
        """Overlapping rectangles return True."""
        rect_a = pygame.Rect(0, 0, 50, 50)
        rect_b = pygame.Rect(25, 25, 50, 50)
        assert check_aabb_overlap(rect_a, rect_b) is True

    def test_non_overlapping_rects(self):
        """Non-overlapping rectangles return False."""
        rect_a = pygame.Rect(0, 0, 50, 50)
        rect_b = pygame.Rect(100, 100, 50, 50)
        assert check_aabb_overlap(rect_a, rect_b) is False

    def test_touching_rects_not_overlapping(self):
        """Rects that share an edge but don't overlap return False."""
        rect_a = pygame.Rect(0, 0, 50, 50)
        rect_b = pygame.Rect(50, 0, 50, 50)
        assert check_aabb_overlap(rect_a, rect_b) is False


class TestComputePushOut:
    """Push-out displacement calculation."""

    def test_push_out_moving_right(self):
        """Moving right into a static object pushes left."""
        mover = pygame.Rect(40, 0, 20, 20)
        static = pygame.Rect(50, 0, 20, 20)
        displacement_x, displacement_y = compute_push_out(
            mover,
            static,
            velocity_x=100.0,
        )
        assert displacement_x < 0  # Pushed left
        assert displacement_y == 0.0

    def test_push_out_moving_left(self):
        """Moving left into a static object pushes right."""
        mover = pygame.Rect(40, 0, 20, 20)
        static = pygame.Rect(30, 0, 20, 20)
        displacement_x, displacement_y = compute_push_out(
            mover,
            static,
            velocity_x=-100.0,
        )
        assert displacement_x > 0  # Pushed right
        assert displacement_y == 0.0

    def test_no_push_out_when_no_overlap(self):
        """No displacement when rects don't overlap."""
        mover = pygame.Rect(0, 0, 20, 20)
        static = pygame.Rect(100, 100, 20, 20)
        displacement_x, displacement_y = compute_push_out(mover, static)
        assert displacement_x == 0.0
        assert displacement_y == 0.0

    def test_landing_on_top_pushes_up_by_the_overlap(self):
        """A mover sunk 3 px into the top of a wide static is pushed up 3 px."""
        mover = pygame.Rect(10, 0, 20, 20)
        static = pygame.Rect(0, 17, 100, 20)

        assert compute_push_out(mover, static, velocity_x=50.0) == (0.0, -3.0)

    def test_hitting_from_below_pushes_down_by_the_overlap(self):
        """A mover 4 px into the bottom of a wide static is pushed down 4 px."""
        mover = pygame.Rect(10, 33, 20, 20)
        static = pygame.Rect(0, 17, 100, 20)

        assert compute_push_out(mover, static) == (0.0, 4.0)


# --- Layers ---


class TestCollisionLayer:
    """CollisionLayer sprite management."""

    def test_add_and_count(self):
        """Adding sprites increases layer size."""
        manager = CollisionManager()
        layer = manager.add_layer('test')
        sprite = FakeSprite()
        layer.add(sprite)
        assert len(layer) == 1

    def test_remove(self):
        """Removing a sprite decreases layer size."""
        manager = CollisionManager()
        layer = manager.add_layer('test')
        sprite = FakeSprite()
        layer.add(sprite)
        layer.remove(sprite)
        assert len(layer) == 0

    def test_no_duplicates(self):
        """Adding the same sprite twice doesn't duplicate."""
        manager = CollisionManager()
        layer = manager.add_layer('test')
        sprite = FakeSprite()
        layer.add(sprite)
        layer.add(sprite)
        assert len(layer) == 1

    def test_clear_empties_the_layer(self):
        """clear() removes every sprite from the layer."""
        manager = CollisionManager()
        layer = manager.add_layer('test')
        layer.add(FakeSprite())
        layer.add(FakeSprite())
        layer.clear()
        assert len(layer) == 0


class TestCollisionManager:
    """CollisionManager layer registration and collision checking."""

    def test_add_layer(self):
        """Can add and retrieve layers by name."""
        manager = CollisionManager()
        manager.add_layer('player')
        assert 'player' in manager.layer_names

    def test_duplicate_layer_raises(self):
        """Adding a layer with an existing name raises ValueError."""
        manager = CollisionManager()
        manager.add_layer('player')
        with pytest.raises(ValueError, match='already exists'):
            manager.add_layer('player')

    def test_get_unknown_layer_raises(self):
        """Getting an unknown layer raises KeyError."""
        manager = CollisionManager()
        with pytest.raises(KeyError, match='No collision layer'):
            manager.get_layer('nonexistent')

    def test_check_overlap_calls_callback(self):
        """Overlapping sprites trigger the callback."""
        manager = CollisionManager()
        player_layer = manager.add_layer('player')
        enemy_layer = manager.add_layer('enemies')

        player = FakeSprite(world_x=100.0, world_y=100.0)
        enemy = FakeSprite(world_x=110.0, world_y=110.0)
        player_layer.add(player)
        enemy_layer.add(enemy)

        collisions_found: list[tuple] = []
        manager.check_overlap(
            'player',
            'enemies',
            callback=lambda sprite_a, sprite_b: collisions_found.append(
                (sprite_a, sprite_b),
            ),
        )
        assert len(collisions_found) == 1
        assert collisions_found[0] == (player, enemy)

    def test_check_overlap_no_collision(self):
        """Non-overlapping sprites don't trigger callback."""
        manager = CollisionManager()
        player_layer = manager.add_layer('player')
        enemy_layer = manager.add_layer('enemies')

        player = FakeSprite(world_x=0.0, world_y=0.0)
        enemy = FakeSprite(world_x=500.0, world_y=500.0)
        player_layer.add(player)
        enemy_layer.add(enemy)

        collisions_found: list[tuple] = []
        manager.check_overlap(
            'player',
            'enemies',
            callback=lambda sprite_a, sprite_b: collisions_found.append(
                (sprite_a, sprite_b),
            ),
        )
        assert len(collisions_found) == 0

    def test_check_overlap_same_layer(self):
        """Checking a layer against itself finds unique pairs."""
        manager = CollisionManager()
        ball_layer = manager.add_layer('balls')

        ball_a = FakeSprite(world_x=100.0, world_y=100.0)
        ball_b = FakeSprite(world_x=110.0, world_y=110.0)
        ball_layer.add(ball_a)
        ball_layer.add(ball_b)

        collisions_found: list[tuple] = []
        manager.check_overlap(
            'balls',
            'balls',
            callback=lambda sprite_a, sprite_b: collisions_found.append(
                (sprite_a, sprite_b),
            ),
        )
        # Should find exactly one pair (a, b), not (a, a) or (b, a)
        assert len(collisions_found) == 1

    def test_check_single(self):
        """check_single tests one sprite against a layer."""
        manager = CollisionManager()
        enemy_layer = manager.add_layer('enemies')

        player = FakeSprite(world_x=100.0, world_y=100.0)
        enemy_near = FakeSprite(world_x=110.0, world_y=110.0)
        enemy_far = FakeSprite(world_x=500.0, world_y=500.0)
        enemy_layer.add(enemy_near)
        enemy_layer.add(enemy_far)

        hits: list[tuple] = []
        manager.check_single(
            player,
            'enemies',
            callback=lambda sprite_a, sprite_b: hits.append(
                (sprite_a, sprite_b),
            ),
        )
        assert len(hits) == 1
        assert hits[0] == (player, enemy_near)

    def test_check_single_never_reports_a_sprite_against_itself(self):
        """A sprite that is also in the layer it is checked against skips itself."""
        manager = CollisionManager()
        player_layer = manager.add_layer('players')

        player = FakeSprite(world_x=100.0, world_y=100.0)
        partner = FakeSprite(world_x=110.0, world_y=110.0)
        player_layer.add(player)
        player_layer.add(partner)

        hits: list[tuple] = []
        manager.check_single(
            player,
            'players',
            callback=lambda sprite_a, sprite_b: hits.append((sprite_a, sprite_b)),
        )
        assert hits == [(player, partner)]

    def test_hitbox_sprite_uses_hitbox_for_collision(self):
        """Sprites with TOML hitboxes use them for collision detection."""
        manager = CollisionManager()
        player_layer = manager.add_layer('player')
        enemy_layer = manager.add_layer('enemies')

        # Player with hitbox offset (4,2) and size 24x28
        player = HitboxSprite(world_x=100.0, world_y=100.0)
        # Enemy placed to overlap full rect but NOT hitbox
        # Full rect: (100, 100, 32, 32). Hitbox: (104, 102, 24, 28)
        # Enemy at (97, 97, 5, 5) overlaps full rect (100-97=3 < 5)
        # but doesn't overlap hitbox (104-97=7 > 5)
        enemy = FakeSprite(world_x=97.0, world_y=97.0)
        enemy.rect = pygame.Rect(97, 97, 5, 5)

        player_layer.add(player)
        enemy_layer.add(enemy)

        hits: list[tuple] = []
        manager.check_overlap(
            'player',
            'enemies',
            callback=lambda sprite_a, sprite_b: hits.append(
                (sprite_a, sprite_b),
            ),
        )
        # Should NOT collide because hitbox doesn't reach (97, 97)
        assert len(hits) == 0


# --- Visible-pixel hitboxes ---


BALL_IMAGE_SIZE = 20
BALL_RADIUS = 5


def _ball_like_image() -> pygame.Surface:
    """A 20x20 colorkey image with a radius-5 circle in the middle, like BallSprite's."""
    image = pygame.Surface((BALL_IMAGE_SIZE, BALL_IMAGE_SIZE))
    image.set_colorkey(0)
    pygame.draw.circle(
        image,
        (255, 255, 255),
        (BALL_IMAGE_SIZE // 2, BALL_IMAGE_SIZE // 2),
        BALL_RADIUS,
        0,
    )
    return image


class ImageWorldSprite:
    """A world-space sprite with a real image and no TOML hitbox."""

    # Trimmed to its visible pixels unless the class or one instance opts out
    TRIM_TRANSPARENT_HITBOX: bool = True

    def __init__(self, *, image, world_x=0.0, world_y=0.0):
        """Initialize the test double."""
        self.image = image
        self.world_x = world_x
        self.world_y = world_y
        self.rect = image.get_rect()


class UntrimmedImageWorldSprite(ImageWorldSprite):
    """A world-space sprite whose class opts out of visible-pixel trimming."""

    TRIM_TRANSPARENT_HITBOX = False


class SnappingImageWorldSprite(ImageWorldSprite):
    """A world-space sprite with its own pixel snap mode, like BallSprite."""

    def __init__(self, *, pixel_snap_mode, **kwargs):
        """Initialize the test double."""
        super().__init__(**kwargs)
        self.pixel_snap_mode = pixel_snap_mode


class ImageScreenSprite:
    """A screen-space sprite (rect only, no world position) with a real image."""

    # Trimmed to its visible pixels unless the class or one instance opts out
    TRIM_TRANSPARENT_HITBOX: bool = True

    def __init__(self, *, image, x, y):
        """Initialize the test double."""
        self.image = image
        self.rect = image.get_rect(topleft=(x, y))


@dataclass
class ImageHitboxSprite(HitboxSprite):
    """A sprite with a TOML-style hitbox and a real image its hitbox takes precedence over."""

    image: pygame.Surface = field(default_factory=_ball_like_image)


class TestOpaqueBounds:
    """opaque_bounds: the visible-pixel rect of an image, cached per surface."""

    def test_colorkey_circle_is_trimmed_to_its_visible_pixels(self):
        """The ball's radius-5 circle on a 20x20 colorkey image is a 10x10 box at (5, 5)."""
        assert opaque_bounds(_ball_like_image()) == pygame.Rect(5, 5, 10, 10)

    def test_per_pixel_alpha_is_honoured(self):
        """Fully transparent SRCALPHA pixels are trimmed."""
        image = pygame.Surface((8, 8), pygame.SRCALPHA)
        image.fill((10, 20, 30, 255), pygame.Rect(2, 3, 4, 1))
        assert opaque_bounds(image) == pygame.Rect(2, 3, 4, 1)

    def test_opaque_image_keeps_its_full_rect(self):
        """An image without colorkey or alpha is visible everywhere."""
        assert opaque_bounds(pygame.Surface((12, 7))) == pygame.Rect(0, 0, 12, 7)

    def test_fully_transparent_image_keeps_its_full_rect(self):
        """An invisible trigger image keeps its whole area instead of an empty rect."""
        image = pygame.Surface((16, 9), pygame.SRCALPHA)
        assert opaque_bounds(image) == pygame.Rect(0, 0, 16, 9)

    def test_returns_a_copy_callers_may_mutate(self):
        """Mutating a returned rect does not change later results."""
        image = _ball_like_image()
        first = opaque_bounds(image)
        first.move_ip(100, 100)
        assert opaque_bounds(image) == pygame.Rect(5, 5, 10, 10)

    def test_in_place_redraw_is_measured_again(self):
        """Bounds are measured on every call, so redrawing into the same surface is seen."""
        image = _ball_like_image()
        assert opaque_bounds(image) == pygame.Rect(5, 5, 10, 10)

        image.fill((0, 0, 0))
        image.fill((255, 255, 255), pygame.Rect(1, 2, 3, 4))
        assert opaque_bounds(image) == pygame.Rect(1, 2, 3, 4)

    def test_query_before_first_draw_then_draw(self):
        """A blank image (queried before the game draws it) is full-size, then trims once drawn.

        Brave Adventurer and Clockwork Keep create a blank SRCALPHA image and draw into it in
        update(), after dt_tick has already run collision checks.
        """
        image = pygame.Surface((16, 9), pygame.SRCALPHA)
        assert opaque_bounds(image) == pygame.Rect(0, 0, 16, 9)

        image.fill((255, 0, 0, 255), pygame.Rect(4, 2, 6, 5))
        assert opaque_bounds(image) == pygame.Rect(4, 2, 6, 5)

    def test_pose_change_in_place_follows(self):
        """A cobra-like pose change redrawn into the same surface moves the trimmed rect."""
        image = pygame.Surface((20, 20), pygame.SRCALPHA)
        image.fill((0, 255, 0, 255), pygame.Rect(2, 10, 6, 10))  # coiled
        assert opaque_bounds(image) == pygame.Rect(2, 10, 6, 10)

        image.fill((0, 0, 0, 0))
        image.fill((0, 255, 0, 255), pygame.Rect(2, 2, 16, 18))  # striking
        assert opaque_bounds(image) == pygame.Rect(2, 2, 16, 18)

    def test_trims_transparent_hitbox_defaults_to_true(self):
        """Sprites without the attribute trim; the attribute opts out."""
        assert trims_transparent_hitbox(ImageWorldSprite(image=_ball_like_image())) is True
        untrimmed = UntrimmedImageWorldSprite(image=_ball_like_image())
        assert trims_transparent_hitbox(untrimmed) is False


class TestVisiblePixelCollisionRect:
    """Collision rects default to the visible pixels of the sprite's image."""

    def test_a_sprite_redrawn_in_place_collides_where_it_is_drawn_now(self):
        """Clockwork's Tinker redraws its pose into one surface every tick; the rect follows.

        Only frames the engine never changes are measured once (SpriteFrame.opaque_bounds): a
        cache keyed by the surface would keep the first pose's rect here.
        """
        sprite = ImageWorldSprite(image=pygame.Surface((20, 20), pygame.SRCALPHA))
        sprite.image.fill((0, 255, 0, 255), pygame.Rect(2, 10, 6, 10))
        assert get_collision_rect(sprite, 0, 0) == pygame.Rect(2, 10, 6, 10)

        sprite.image.fill((0, 0, 0, 0))
        sprite.image.fill((0, 255, 0, 255), pygame.Rect(2, 2, 16, 18))

        assert get_collision_rect(sprite, 0, 0) == pygame.Rect(2, 2, 16, 18)
        assert get_sprite_collision_rect(sprite) == pygame.Rect(2, 2, 16, 18)

    def test_world_sprite_rect_is_trimmed_to_visible_pixels(self):
        """A ball-like world sprite at (100, 50) collides as the 10x10 circle box."""
        sprite = ImageWorldSprite(image=_ball_like_image(), world_x=100.0, world_y=50.0)
        rect = get_collision_rect(sprite, world_x=100.0, world_y=50.0)
        assert rect == pygame.Rect(105, 55, 10, 10)

    def test_class_attribute_opts_out_of_trimming(self):
        """TRIM_TRANSPARENT_HITBOX = False on the class keeps the full image size."""
        sprite = UntrimmedImageWorldSprite(image=_ball_like_image(), world_x=100.0, world_y=50.0)
        rect = get_collision_rect(sprite, world_x=100.0, world_y=50.0)
        assert rect == pygame.Rect(100, 50, 20, 20)

    def test_instance_attribute_opts_out_of_trimming(self):
        """TRIM_TRANSPARENT_HITBOX = False on one instance keeps the full image size."""
        sprite = ImageWorldSprite(image=_ball_like_image(), world_x=100.0, world_y=50.0)
        sprite.TRIM_TRANSPARENT_HITBOX = False
        assert get_sprite_collision_rect(sprite) == pygame.Rect(100, 50, 20, 20)

    def test_toml_hitbox_wins_over_trimming(self):
        """A sprite with get_hitbox_world_rect keeps its explicit hitbox."""
        sprite = ImageHitboxSprite(world_x=100.0, world_y=200.0)
        assert get_collision_rect(sprite, world_x=100.0, world_y=200.0) == pygame.Rect(
            104, 202, 24, 28
        )

    def test_screen_sprite_rect_is_trimmed_to_visible_pixels(self):
        """A sprite without a world position trims from its screen rect's top-left."""
        sprite = ImageScreenSprite(image=_ball_like_image(), x=30, y=40)
        assert get_sprite_collision_rect(sprite) == pygame.Rect(35, 45, 10, 10)

    def test_screen_sprite_opt_out_returns_its_rect(self):
        """A screen sprite that opts out collides as its full rect."""
        sprite = ImageScreenSprite(image=_ball_like_image(), x=30, y=40)
        sprite.TRIM_TRANSPARENT_HITBOX = False
        assert get_sprite_collision_rect(sprite) == pygame.Rect(30, 40, 20, 20)

    def test_check_overlap_ignores_transparent_corners(self):
        """Two ball-like sprites whose full boxes overlap but visible boxes do not miss."""
        manager = CollisionManager()
        manager.add_layer('balls')
        first = ImageWorldSprite(image=_ball_like_image(), world_x=100.0, world_y=100.0)
        # Full boxes overlap (100-120 vs 112-132); visible boxes (105-115 vs 117-127) do not.
        second = ImageWorldSprite(image=_ball_like_image(), world_x=112.0, world_y=100.0)
        manager.get_layer('balls').add(first)
        manager.get_layer('balls').add(second)

        hits: list[tuple] = []
        manager.check_overlap('balls', 'balls', callback=lambda a, b: hits.append((a, b)))
        assert hits == []


class CountingSurface(pygame.Surface):
    """A surface that counts how often its visible pixels are measured (get_bounding_rect)."""

    measure_count = 0

    def get_bounding_rect(self, min_alpha: int = 1) -> pygame.Rect:
        """Count the measure, then answer as pygame does."""
        self.measure_count += 1
        return super().get_bounding_rect(min_alpha)


def _counting_image(*, visible: pygame.Rect) -> CountingSurface:
    """A transparent counting image with one visible block."""
    image = CountingSurface((20, 20), pygame.SRCALPHA)
    image.fill((0, 255, 0, 255), visible)
    return image


class FixedImageWorldSprite(RootSprite):
    """A world sprite that declares its image fixed: drawn once, never changed."""

    IMAGE_IS_FIXED = True

    def __init__(self, *, image: CountingSurface):
        """Initialize the test double."""
        super().__init__()
        self.counted_image = image  # the same surface, typed as the counting one
        self.image = image
        self.rect = image.get_rect()
        self.world_x = 100.0
        self.world_y = 50.0


class RedrawnWorldSprite(FixedImageWorldSprite):
    """The same sprite without the declaration: the engine must assume its image changes."""

    IMAGE_IS_FIXED = False


class FixedImageScreenSprite(FixedImageWorldSprite):
    """A fixed-image sprite with no world position: collides from its screen rect."""

    def __init__(self, *, image):
        """Initialize the test double."""
        super().__init__(image=image)
        del self.world_x
        del self.world_y
        self.rect = image.get_rect(topleft=(30, 40))


class TestSpritesCanDeclareAFixedImage:
    """A sprite that declares IMAGE_IS_FIXED has what depends on its image measured once."""

    @pytest.fixture(autouse=True)
    def check_fixed_images(self, monkeypatch):
        """The trap is on, as the harness runs every test."""
        monkeypatch.setenv(FIXED_IMAGE_CHECK_VARIABLE, '1')

    def test_a_fixed_image_is_measured_once_however_often_the_hitbox_is_asked_for(self):
        """Ten collision rects of a sprite drawn once measure its picture once, not ten times."""
        sprite = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))

        rects = [get_sprite_collision_rect(sprite) for _ in range(10)]

        assert rects == [pygame.Rect(102, 60, 6, 5)] * 10
        assert sprite.counted_image.measure_count == 1

    def test_a_sprite_that_does_not_declare_it_is_measured_every_time(self):
        """Without the declaration the engine cannot know the picture is unchanged."""
        sprite = RedrawnWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))

        for _ in range(10):
            get_sprite_collision_rect(sprite)

        assert sprite.counted_image.measure_count == 10

    def test_a_sprite_that_does_not_declare_it_is_never_asked_for_fixed_bounds(self, mocker):
        """Declared or not is read from the class, so a sprite that does not say it costs no call.

        Most sprites redraw, and every frame's hitbox asks about each; a method call to be told
        "not fixed" is a fixed cost the small scenes pay for the declaration
        (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md). A count of calls, not time.
        """
        redrawn = RedrawnWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        fixed = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        asked = mocker.spy(RootSprite, 'fixed_image_opaque_bounds')

        for _ in range(10):
            get_sprite_collision_rect(redrawn)
        asked_for_the_redrawn = asked.call_count
        for _ in range(10):
            get_sprite_collision_rect(fixed)

        assert asked_for_the_redrawn == 0
        assert asked.call_count == 10

    def test_a_declaring_stand_in_that_cannot_say_its_bounds_is_measured(self):
        """A sprite that says it is fixed but gives no fixed bounds is measured like any other."""
        image = _counting_image(visible=pygame.Rect(2, 10, 6, 5))

        class NoMethod:
            IMAGE_IS_FIXED = True

        class AnswersNone:
            IMAGE_IS_FIXED = True

            def fixed_image_opaque_bounds(self):
                return None

        assert sprite_opaque_bounds(NoMethod(), image=image) == pygame.Rect(2, 10, 6, 5)
        assert sprite_opaque_bounds(AnswersNone(), image=image) == pygame.Rect(2, 10, 6, 5)

    def test_a_screen_sprite_with_a_fixed_image_is_measured_once(self):
        """The rect-only path (no world position) uses the same declaration."""
        sprite = FixedImageScreenSprite(image=_counting_image(visible=pygame.Rect(5, 5, 4, 4)))

        rects = [get_sprite_collision_rect(sprite) for _ in range(10)]

        assert rects == [pygame.Rect(35, 45, 4, 4)] * 10
        assert sprite.counted_image.measure_count == 1

    def test_the_rect_equals_what_measuring_every_time_gives(self):
        """Declaring the image fixed never changes an answer, only how often it is worked out."""
        image = _counting_image(visible=pygame.Rect(3, 4, 7, 8))
        fixed = FixedImageWorldSprite(image=image)
        measured = RedrawnWorldSprite(image=image)

        assert get_sprite_collision_rect(fixed) == get_sprite_collision_rect(measured)

    def test_replacing_the_image_measures_the_new_one(self):
        """A new surface is allowed: the cache belongs to the surface it measured."""
        sprite = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        assert get_sprite_collision_rect(sprite) == pygame.Rect(102, 60, 6, 5)

        replacement = _counting_image(visible=pygame.Rect(0, 0, 9, 9))
        sprite.image = replacement

        assert get_sprite_collision_rect(sprite) == pygame.Rect(100, 50, 9, 9)
        assert get_sprite_collision_rect(sprite) == pygame.Rect(100, 50, 9, 9)
        assert replacement.measure_count == 1

    def test_drawing_into_a_fixed_image_is_caught_at_the_next_use(self):
        """The declaration is checked, not trusted: a redraw after the first measure fails."""
        sprite = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        get_sprite_collision_rect(sprite)

        sprite.image.fill((255, 0, 0, 255), pygame.Rect(0, 0, 3, 3))

        with pytest.raises(FixedImageChangedError, match='FixedImageWorldSprite'):
            get_sprite_collision_rect(sprite)

    def test_a_draw_made_before_the_first_measure_is_the_fixed_image(self):
        """Only a change after the image was first relied on is a breach."""
        image = _counting_image(visible=pygame.Rect(2, 10, 6, 5))
        sprite = FixedImageWorldSprite(image=image)
        image.fill((255, 0, 0, 255), pygame.Rect(0, 0, 3, 3))

        assert get_sprite_collision_rect(sprite) == pygame.Rect(100, 50, 8, 15)
        assert get_sprite_collision_rect(sprite) == pygame.Rect(100, 50, 8, 15)

    def test_the_trap_is_off_unless_asked_for(self, monkeypatch, mocker):
        """Players pay nothing for the check: off, no pixel is hashed and a redraw is not seen."""
        monkeypatch.delenv(FIXED_IMAGE_CHECK_VARIABLE)
        fingerprint_spy = mocker.spy(root_sprite_module, '_pixel_fingerprint')
        sprite = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        get_sprite_collision_rect(sprite)

        sprite.image.fill((255, 0, 0, 255), pygame.Rect(0, 0, 3, 3))

        assert get_sprite_collision_rect(sprite) == pygame.Rect(102, 60, 6, 5)
        assert fingerprint_spy.call_count == 0

    def test_only_the_value_one_turns_the_trap_on(self, monkeypatch):
        """The variable is read at each use: any other value is off."""
        monkeypatch.setenv(FIXED_IMAGE_CHECK_VARIABLE, '0')
        sprite = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        get_sprite_collision_rect(sprite)
        sprite.image.fill((255, 0, 0, 255), pygame.Rect(0, 0, 3, 3))

        assert get_sprite_collision_rect(sprite) == pygame.Rect(102, 60, 6, 5)

    def test_turning_the_trap_on_later_takes_the_pixels_then_as_the_baseline(self, monkeypatch):
        """Measured with the check off, the first checked use is the baseline; a draw then fails."""
        monkeypatch.delenv(FIXED_IMAGE_CHECK_VARIABLE)
        sprite = FixedImageWorldSprite(image=_counting_image(visible=pygame.Rect(2, 10, 6, 5)))
        get_sprite_collision_rect(sprite)

        monkeypatch.setenv(FIXED_IMAGE_CHECK_VARIABLE, '1')
        get_sprite_collision_rect(sprite)
        sprite.image.fill((255, 0, 0, 255), pygame.Rect(0, 0, 3, 3))

        with pytest.raises(FixedImageChangedError):
            get_sprite_collision_rect(sprite)

    def test_the_default_is_not_fixed(self):
        """A sprite says nothing and its image is assumed to change."""
        assert RootSprite.IMAGE_IS_FIXED is False


class TestSnappedCollisionPosition:
    """Collision rects use the sprite's own pixel snapping, matching where it is drawn."""

    def test_snap_mode_sprite_rounds_half_up(self):
        """NEAREST_HALF_UP draws 10.5 at 11, so the collision rect is at 11 too."""
        sprite = SnappingImageWorldSprite(
            image=_ball_like_image(),
            world_x=10.5,
            world_y=20.5,
            pixel_snap_mode=PixelSnapMode.NEAREST_HALF_UP,
        )
        assert snapped_world_position(sprite, world_x=10.5, world_y=20.5) == (11, 21)
        assert get_sprite_collision_rect(sprite) == pygame.Rect(16, 26, 10, 10)

    def test_floor_snap_mode_sprite(self):
        """FLOOR snapping is honoured as well."""
        sprite = SnappingImageWorldSprite(
            image=_ball_like_image(),
            world_x=10.9,
            world_y=-0.5,
            pixel_snap_mode=PixelSnapMode.FLOOR,
        )
        assert snapped_world_position(sprite, world_x=10.9, world_y=-0.5) == (10, -1)

    def test_sprite_without_snap_mode_uses_the_scene_default(self):
        """Sprites without pixel_snap_mode use the active scene mode (default half-up).

        Exact halves round up (10.5 -> 11), where the old round() fallback went to even.
        """
        sprite = FakeSprite(world_x=10.5, world_y=11.5)
        assert snapped_world_position(sprite, world_x=10.5, world_y=11.5) == (11, 12)
        assert get_collision_rect(sprite, world_x=10.5, world_y=11.5).topleft == (11, 12)

    def test_sprite_without_snap_mode_follows_a_floor_scene(self):
        """With a FLOOR scene active, a sprite without its own mode is floored."""
        set_active_default_snap_mode(PixelSnapMode.FLOOR)
        sprite = FakeSprite(world_x=10.5, world_y=-0.5)
        assert snapped_world_position(sprite, world_x=10.5, world_y=-0.5) == (10, -1)

    def test_sprite_own_mode_beats_the_scene_default(self):
        """A sprite's own pixel_snap_mode wins over the active scene mode."""
        set_active_default_snap_mode(PixelSnapMode.FLOOR)
        sprite = SnappingImageWorldSprite(
            image=_ball_like_image(),
            world_x=10.5,
            world_y=20.5,
            pixel_snap_mode=PixelSnapMode.NEAREST_EVEN,
        )
        assert snapped_world_position(sprite, world_x=10.5, world_y=20.5) == (10, 20)


class TestCallbacksThatMoveSprites:
    """A callback that moves a sprite changes which later pairs it is part of."""

    def test_check_overlap_later_pairs_see_a_moved_sprite_a(self):
        """After a callback moves sprite_a, the next sprite_b is tested at its new place."""
        manager = CollisionManager()
        manager.add_layer('player')
        manager.add_layer('cogs')
        player = FakeSprite(world_x=100.0, world_y=100.0)
        near_cog = FakeSprite(world_x=110.0, world_y=110.0)
        far_cog = FakeSprite(world_x=500.0, world_y=500.0)
        manager.get_layer('player').add(player)
        manager.get_layer('cogs').add(near_cog)
        manager.get_layer('cogs').add(far_cog)
        hits = []

        def knock_player_onto_far_cog(hit_player, cog):
            hits.append(cog)
            hit_player.world_x = 500.0
            hit_player.world_y = 500.0

        manager.check_overlap('player', 'cogs', callback=knock_player_onto_far_cog)

        assert hits == [near_cog, far_cog]

    def test_check_overlap_later_pairs_do_not_see_sprite_a_where_it_was(self):
        """A sprite_a moved away from the next sprite_b no longer collides with it."""
        manager = CollisionManager()
        manager.add_layer('player')
        manager.add_layer('cogs')
        player = FakeSprite(world_x=100.0, world_y=100.0)
        first_cog = FakeSprite(world_x=110.0, world_y=110.0)
        second_cog = FakeSprite(world_x=120.0, world_y=105.0)
        manager.get_layer('player').add(player)
        manager.get_layer('cogs').add(first_cog)
        manager.get_layer('cogs').add(second_cog)
        hits = []

        def knock_player_away(hit_player, cog):
            hits.append(cog)
            hit_player.world_x = 900.0

        manager.check_overlap('player', 'cogs', callback=knock_player_away)

        assert hits == [first_cog]

    def test_check_overlap_same_layer_pairs_see_a_moved_sprite(self):
        """Within one layer, a sprite moved by a callback is tested at its new place."""
        manager = CollisionManager()
        manager.add_layer('balls')
        mover = FakeSprite(world_x=0.0, world_y=0.0)
        first = FakeSprite(world_x=10.0, world_y=10.0)
        second = FakeSprite(world_x=700.0, world_y=700.0)
        for sprite in (mover, first, second):
            manager.get_layer('balls').add(sprite)
        pairs = []

        def jump(sprite_a, sprite_b):
            pairs.append((sprite_a, sprite_b))
            if sprite_b is first:
                sprite_a.world_x = 700.0
                sprite_a.world_y = 700.0

        manager.check_overlap('balls', 'balls', callback=jump)

        assert (mover, second) in pairs

    def test_check_single_later_pairs_see_a_moved_sprite(self):
        """check_single tests the next sprite against the moved sprite's new place."""
        manager = CollisionManager()
        manager.add_layer('cogs')
        player = FakeSprite(world_x=100.0, world_y=100.0)
        near_cog = FakeSprite(world_x=110.0, world_y=110.0)
        far_cog = FakeSprite(world_x=500.0, world_y=500.0)
        manager.get_layer('cogs').add(near_cog)
        manager.get_layer('cogs').add(far_cog)
        hits = []

        def knock_player_onto_far_cog(hit_player, cog):
            hits.append(cog)
            hit_player.world_x = 500.0
            hit_player.world_y = 500.0

        manager.check_single(player, 'cogs', callback=knock_player_onto_far_cog)

        assert hits == [near_cog, far_cog]


class TestCallbacksThatMoveSpritesWithHitboxes:
    """The moved sprite's hitbox, frame and presence are read again after a callback."""

    @staticmethod
    def _manager_with(player, cogs):
        manager = CollisionManager()
        manager.add_layer('player')
        manager.add_layer('cogs')
        manager.get_layer('player').add(player)
        for cog in cogs:
            manager.get_layer('cogs').add(cog)
        return manager

    def test_hitbox_sprite_moved_by_a_callback_meets_the_next_cog_at_its_new_hitbox(self):
        """A moved sprite with a TOML-style hitbox is tested at its new hitbox."""
        player = HitboxSprite(world_x=100.0, world_y=100.0)
        near_cog = FakeSprite(world_x=110.0, world_y=110.0)
        far_cog = FakeSprite(world_x=500.0, world_y=500.0)
        manager = self._manager_with(player, [near_cog, far_cog])
        hits = []

        def move(hit_player, cog):
            hits.append(cog)
            hit_player.world_x = 510.0
            hit_player.world_y = 510.0

        manager.check_overlap('player', 'cogs', callback=move)

        assert hits == [near_cog, far_cog]

    def test_a_callback_that_changes_the_hitbox_changes_the_next_pair(self):
        """Shrinking the moving sprite's hitbox in place drops the overlap with the next cog."""
        player = HitboxSprite(world_x=100.0, world_y=100.0)
        near_cog = FakeSprite(world_x=110.0, world_y=110.0)
        # The player's hitbox is (104, 102, 24, 28): this cog overlaps only its right part.
        edge_cog = FakeSprite(world_x=125.0, world_y=105.0)
        manager = self._manager_with(player, [near_cog, edge_cog])
        hits = []

        def shrink(hit_player, cog):
            hits.append(cog)
            hit_player.hitbox_width = 4

        manager.check_overlap('player', 'cogs', callback=shrink)

        assert hits == [near_cog]

    def test_a_callback_that_grows_the_hitbox_changes_the_next_pair(self):
        """A larger hitbox after the first callback reaches a cog the first one missed."""
        player = HitboxSprite(world_x=100.0, world_y=100.0, hitbox_width=8)
        near_cog = FakeSprite(world_x=105.0, world_y=105.0)
        reach_cog = FakeSprite(world_x=125.0, world_y=105.0)
        manager = self._manager_with(player, [near_cog, reach_cog])
        hits = []

        def grow(hit_player, cog):
            hits.append(cog)
            hit_player.hitbox_width = 40

        manager.check_overlap('player', 'cogs', callback=grow)

        assert hits == [near_cog, reach_cog]

    def test_a_callback_that_removes_and_moves_the_sprite_away_skips_later_pairs(self):
        """A sprite removed from its layer and moved off meets nothing later; nothing raises."""
        player = HitboxSprite(world_x=100.0, world_y=100.0)
        first_cog = FakeSprite(world_x=110.0, world_y=110.0)
        second_cog = FakeSprite(world_x=120.0, world_y=105.0)
        manager = self._manager_with(player, [first_cog, second_cog])
        hits = []

        def remove_and_move(hit_player, cog):
            hits.append(cog)
            manager.get_layer('player').remove(hit_player)
            hit_player.world_x = -1000.0

        manager.check_overlap('player', 'cogs', callback=remove_and_move)

        assert hits == [first_cog]
        assert manager.get_layer('player').sprites == []

    def test_a_callback_that_empties_the_sprites_rect_skips_later_pairs(self):
        """A screen-rect sprite whose rect a callback clears (hidden) meets nothing later."""

        @dataclass
        class ScreenSprite:
            rect: pygame.Rect | None = field(default_factory=lambda: pygame.Rect(100, 100, 32, 32))

        player = ScreenSprite()
        first_cog = ScreenSprite(rect=pygame.Rect(110, 110, 32, 32))
        second_cog = ScreenSprite(rect=pygame.Rect(120, 105, 32, 32))
        manager = self._manager_with(player, [first_cog, second_cog])
        hits = []

        def hide(hit_player, cog):
            hits.append(cog)
            hit_player.rect = None

        manager.check_overlap('player', 'cogs', callback=hide)

        assert hits == [first_cog]

    def test_check_single_with_a_hitbox_sprite_moved_by_the_callback(self):
        """check_single reads the moved hitbox sprite's new place for the next cog."""
        player = HitboxSprite(world_x=100.0, world_y=100.0)
        near_cog = FakeSprite(world_x=110.0, world_y=110.0)
        far_cog = FakeSprite(world_x=500.0, world_y=500.0)
        manager = CollisionManager()
        manager.add_layer('cogs')
        manager.get_layer('cogs').add(near_cog)
        manager.get_layer('cogs').add(far_cog)
        hits = []

        def move(hit_player, cog):
            hits.append(cog)
            hit_player.world_x = 510.0
            hit_player.world_y = 510.0

        manager.check_single(player, 'cogs', callback=move)

        assert hits == [near_cog, far_cog]


class TestRemovedSpritesAreSkippedForTheRestOfThePass:
    """A sprite a callback removes from its layer (or kills) meets nothing else in that pass."""

    @staticmethod
    def _bullet_and_enemies():
        manager = CollisionManager()
        manager.add_layer('bullets')
        manager.add_layer('enemies')
        bullet = FakeSprite(world_x=100.0, world_y=100.0)
        first_enemy = FakeSprite(world_x=110.0, world_y=110.0)
        second_enemy = FakeSprite(world_x=120.0, world_y=105.0)
        manager.get_layer('bullets').add(bullet)
        manager.get_layer('enemies').add(first_enemy)
        manager.get_layer('enemies').add(second_enemy)
        return manager, bullet, first_enemy, second_enemy

    def test_a_bullet_that_destroys_an_enemy_does_not_hit_the_next_one(self):
        """The bullet (sprite_a) removes itself: its inner loop ends."""
        manager, _bullet, first_enemy, _second_enemy = self._bullet_and_enemies()
        hits = []

        def destroy(hit_bullet, enemy):
            hits.append(enemy)
            manager.get_layer('bullets').remove(hit_bullet)

        manager.check_overlap('bullets', 'enemies', callback=destroy)

        assert hits == [first_enemy]

    def test_a_removed_enemy_is_not_hit_again_by_a_later_bullet(self):
        """sprite_b removed by an earlier bullet's callback is skipped for the next bullet."""
        manager, _bullet, first_enemy, second_enemy = self._bullet_and_enemies()
        later_bullet = FakeSprite(world_x=105.0, world_y=105.0)
        manager.get_layer('bullets').add(later_bullet)
        hits = []

        def destroy_enemy(hit_bullet, enemy):
            hits.append((hit_bullet, enemy))
            manager.get_layer('enemies').remove(enemy)

        manager.check_overlap('bullets', 'enemies', callback=destroy_enemy)

        enemies_hit = [enemy for _bullet_hit, enemy in hits]
        assert enemies_hit.count(first_enemy) == 1
        assert enemies_hit.count(second_enemy) == 1

    def test_a_killed_sprite_is_skipped_like_a_removed_one(self):
        """A pygame sprite that was alive at the start and is killed by a callback is skipped."""
        manager = CollisionManager()
        manager.add_layer('bullets')
        manager.add_layer('enemies')
        group = pygame.sprite.Group()
        bullet = KillableSprite(world_x=100.0, world_y=100.0)
        first_enemy = KillableSprite(world_x=110.0, world_y=110.0)
        second_enemy = KillableSprite(world_x=120.0, world_y=105.0)
        group.add(bullet, first_enemy, second_enemy)
        manager.get_layer('bullets').add(bullet)
        manager.get_layer('enemies').add(first_enemy)
        manager.get_layer('enemies').add(second_enemy)
        hits = []

        def destroy(hit_bullet, enemy):
            hits.append(enemy)
            hit_bullet.kill()

        manager.check_overlap('bullets', 'enemies', callback=destroy)

        assert hits == [first_enemy]

    def test_a_sprite_never_in_a_group_is_not_treated_as_killed(self):
        """alive() is False for a sprite in no group; only a change from alive counts."""
        manager = CollisionManager()
        manager.add_layer('bullets')
        manager.add_layer('enemies')
        bullet = KillableSprite(world_x=100.0, world_y=100.0)
        first_enemy = KillableSprite(world_x=110.0, world_y=110.0)
        second_enemy = KillableSprite(world_x=120.0, world_y=105.0)
        manager.get_layer('bullets').add(bullet)
        manager.get_layer('enemies').add(first_enemy)
        manager.get_layer('enemies').add(second_enemy)
        hits = []

        manager.check_overlap('bullets', 'enemies', callback=lambda _a, enemy: hits.append(enemy))

        assert hits == [first_enemy, second_enemy]

    def test_same_layer_removed_sprite_is_skipped_on_both_sides(self):
        """Within one layer, a removed sprite is neither sprite_a nor sprite_b afterwards."""
        manager = CollisionManager()
        manager.add_layer('balls')
        first = FakeSprite(world_x=100.0, world_y=100.0)
        second = FakeSprite(world_x=105.0, world_y=105.0)
        third = FakeSprite(world_x=110.0, world_y=110.0)
        for sprite in (first, second, third):
            manager.get_layer('balls').add(sprite)
        pairs = []

        def pop(sprite_a, sprite_b):
            pairs.append((sprite_a, sprite_b))
            manager.get_layer('balls').remove(sprite_b)

        manager.check_overlap('balls', 'balls', callback=pop)

        assert pairs == [(first, second), (first, third)]

    def test_same_layer_removed_sprite_a_ends_its_loop(self):
        """A sprite_a that removes itself in the same layer meets no more sprite_b."""
        manager = CollisionManager()
        manager.add_layer('balls')
        first = FakeSprite(world_x=100.0, world_y=100.0)
        second = FakeSprite(world_x=105.0, world_y=105.0)
        third = FakeSprite(world_x=110.0, world_y=110.0)
        for sprite in (first, second, third):
            manager.get_layer('balls').add(sprite)
        pairs = []

        def pop(sprite_a, sprite_b):
            pairs.append((sprite_a, sprite_b))
            manager.get_layer('balls').remove(sprite_a)

        manager.check_overlap('balls', 'balls', callback=pop)

        assert pairs == [(first, second), (second, third)]

    def test_a_sprite_removed_then_added_back_is_tested_again(self):
        """Only a sprite that is out of its layer is skipped."""
        manager, bullet, first_enemy, second_enemy = self._bullet_and_enemies()
        hits = []

        def bounce(_bullet, enemy):
            hits.append(enemy)
            manager.get_layer('bullets').remove(bullet)
            manager.get_layer('bullets').add(bullet)

        manager.check_overlap('bullets', 'enemies', callback=bounce)

        assert hits == [first_enemy, second_enemy]

    def test_check_single_skips_a_removed_other(self):
        """check_single skips a layer sprite a callback removed (no one else's removal needed)."""
        manager = CollisionManager()
        manager.add_layer('enemies')
        bullet = FakeSprite(world_x=100.0, world_y=100.0)
        first_enemy = FakeSprite(world_x=110.0, world_y=110.0)
        second_enemy = FakeSprite(world_x=120.0, world_y=105.0)
        manager.get_layer('enemies').add(first_enemy)
        manager.get_layer('enemies').add(second_enemy)
        hits = []

        def destroy_other(_bullet, enemy):
            hits.append(enemy)
            manager.get_layer('enemies').remove(second_enemy)

        manager.check_single(bullet, 'enemies', callback=destroy_other)

        assert hits == [first_enemy]

    def test_check_single_ends_when_the_sprite_itself_is_killed(self):
        """A checked sprite that was alive and is killed by a callback meets no more sprites."""
        manager = CollisionManager()
        manager.add_layer('enemies')
        group = pygame.sprite.Group()
        bullet = KillableSprite(world_x=100.0, world_y=100.0)
        first_enemy = FakeSprite(world_x=110.0, world_y=110.0)
        second_enemy = FakeSprite(world_x=120.0, world_y=105.0)
        group.add(bullet)
        manager.get_layer('enemies').add(first_enemy)
        manager.get_layer('enemies').add(second_enemy)
        hits = []

        def destroy(hit_bullet, enemy):
            hits.append(enemy)
            hit_bullet.kill()

        manager.check_single(bullet, 'enemies', callback=destroy)

        assert hits == [first_enemy]


class TestCallbacksThatRemoveSprites:
    """Callbacks may remove sprites from the layers being checked without skipping pairs."""

    def test_check_overlap_collects_two_overlapped_pickups_in_one_pass(self):
        """Removing the first pickup inside the callback must not skip the second."""
        manager = CollisionManager()
        manager.add_layer('player')
        manager.add_layer('cogs')
        player = FakeSprite(world_x=100.0, world_y=100.0)
        first_cog = FakeSprite(world_x=110.0, world_y=110.0)
        second_cog = FakeSprite(world_x=120.0, world_y=105.0)
        manager.get_layer('player').add(player)
        manager.get_layer('cogs').add(first_cog)
        manager.get_layer('cogs').add(second_cog)
        collected = []

        def collect(_player, cog):
            collected.append(cog)
            manager.get_layer('cogs').remove(cog)

        manager.check_overlap('player', 'cogs', callback=collect)

        assert collected == [first_cog, second_cog]
        assert manager.get_layer('cogs').sprites == []

    def test_check_single_collects_two_overlapped_pickups_in_one_pass(self):
        """check_single iterates a snapshot too."""
        manager = CollisionManager()
        manager.add_layer('cogs')
        player = FakeSprite(world_x=100.0, world_y=100.0)
        first_cog = FakeSprite(world_x=110.0, world_y=110.0)
        second_cog = FakeSprite(world_x=120.0, world_y=105.0)
        manager.get_layer('cogs').add(first_cog)
        manager.get_layer('cogs').add(second_cog)
        collected = []

        def collect(_player, cog):
            collected.append(cog)
            manager.get_layer('cogs').remove(cog)

        manager.check_single(player, 'cogs', callback=collect)

        assert collected == [first_cog, second_cog]


class _CountingLayer(CollisionLayer):
    """A layer that counts how often its sprites are read (each read is a walk of the layer)."""

    def __init__(self, name: str) -> None:
        """Start with no reads counted."""
        super().__init__(name)
        self.walks = 0

    @property
    def sprites(self) -> list:
        """The sprites, counting the read."""
        self.walks += 1
        return self._sprites


class TestAPassDoesNotRescanTheLayersAfterEveryCallback:
    """A pass walks a layer again only after a callback changed it, not after every callback.

    Bundle 9 rebuilt the removed-sprite state from a full walk of both layers after every callback,
    so a pass cost callbacks x layer size (10 bullets all overlapping 300 enemies: 1.4 to 108 ms).
    Counted in walks, not time: the normal suite holds no wall-clock claims.
    """

    @staticmethod
    def _recorder(hits):
        return lambda *pair: hits.append(pair)

    def _run_overlap(self, manager):
        hits = []
        manager.check_overlap('bullets', 'enemies', callback=self._recorder(hits))
        return hits

    @staticmethod
    def _counted_layers(*, bullet_count: int, enemy_count: int):
        manager = CollisionManager()
        bullets = _CountingLayer('bullets')
        enemies = _CountingLayer('enemies')
        manager._layers['bullets'] = bullets
        manager._layers['enemies'] = enemies
        for _ in range(bullet_count):
            bullets.add(KillableSprite(world_x=100.0, world_y=100.0))
        for _ in range(enemy_count):
            enemies.add(KillableSprite(world_x=100.0, world_y=100.0))
        bullets.walks = 0
        enemies.walks = 0
        return manager, bullets, enemies

    def test_callbacks_that_change_nothing_do_not_walk_the_layers_again(self):
        """Walks stay the same whether 4 or 200 callbacks run: only the snapshots walk."""
        walks = []
        for enemy_count in (2, 50):
            manager, bullets, enemies = self._counted_layers(
                bullet_count=4, enemy_count=enemy_count
            )
            hits = self._run_overlap(manager)

            assert len(hits) == 4 * enemy_count
            walks.append((bullets.walks, enemies.walks))
        assert walks[0] == walks[1]

    def test_check_single_walks_the_layer_once_however_many_callbacks_run(self):
        """One sprite hitting 5 or 100 sprites walks the layer the same number of times."""
        walks = []
        for enemy_count in (5, 100):
            manager, _bullets, enemies = self._counted_layers(
                bullet_count=0, enemy_count=enemy_count
            )
            hits = []

            manager.check_single(
                KillableSprite(world_x=100.0, world_y=100.0),
                'enemies',
                callback=self._recorder(hits),
            )

            assert len(hits) == enemy_count
            walks.append(enemies.walks)
        assert walks[0] == walks[1]

    def test_walks_grow_with_the_callbacks_that_changed_a_layer_only(self):
        """Every callback removes an enemy: each change may be walked for, but no more."""
        manager, _bullets, enemies = self._counted_layers(bullet_count=1, enemy_count=20)
        enemy_layer = manager.get_layer('enemies')
        destroyed = []

        def destroy(_bullet, enemy):
            destroyed.append(enemy)
            enemy_layer.remove(enemy)

        manager.check_overlap('bullets', 'enemies', callback=destroy)

        assert len(destroyed) == 20
        # remove() rebinds nothing: the counted list stays in place and is walked per change
        assert enemies.walks <= 1 + len(destroyed) * 2

    def test_a_layer_counts_only_changes_to_its_membership(self):
        """add, remove and clear bump the version when they change the layer, never otherwise."""
        layer = CollisionManager().add_layer('things')
        sprite = KillableSprite(world_x=0.0, world_y=0.0)
        versions = [layer.version]

        layer.add(sprite)
        versions.append(layer.version)
        layer.add(sprite)  # already there
        versions.append(layer.version)
        layer.remove(KillableSprite(world_x=1.0, world_y=1.0))  # never there
        versions.append(layer.version)
        layer.clear()
        versions.append(layer.version)
        layer.clear()  # already empty
        versions.append(layer.version)

        assert versions == [0, 1, 1, 1, 2, 2]

    def test_a_callback_that_clears_a_layer_ends_the_pass_for_its_sprites(self):
        """clear() removes every snapshot sprite: none is tested after it."""
        manager, _bullets, enemies = self._counted_layers(bullet_count=1, enemy_count=5)
        hits = []

        def clear_enemies(_bullet, enemy):
            hits.append(enemy)
            manager.get_layer('enemies').clear()

        manager.check_overlap('bullets', 'enemies', callback=clear_enemies)

        assert len(hits) == 1
        assert enemies.sprites == []

    def test_each_sprite_rect_is_read_once_between_callbacks_and_fresh_after_one(self, mocker):
        """No callback: one read per sprite in a same-layer pass; a callback's move is seen."""
        from glitchygames.collision import layers

        spy = mocker.spy(layers, 'get_sprite_collision_rect')
        manager = CollisionManager()
        crowd = manager.add_layer('crowd')
        sprites = [KillableSprite(world_x=float(index * 100), world_y=0.0) for index in range(30)]
        for sprite in sprites:
            crowd.add(sprite)

        manager.check_overlap('crowd', 'crowd', callback=lambda *_pair: None)

        assert spy.call_count == len(sprites)

        # A callback moves the first sprite onto the third: the later pair sees it there.
        hits = []

        def move_first_onto_third(first, second):
            hits.append((first, second))
            first.world_x = sprites[2].world_x
            first.rect = _default_rect(first.world_x, 0.0)

        sprites[1].world_x = sprites[0].world_x
        sprites[1].rect = _default_rect(sprites[1].world_x, 0.0)
        manager.check_overlap('crowd', 'crowd', callback=move_first_onto_third)

        assert hits[0] == (sprites[0], sprites[1])
        assert (sprites[0], sprites[2]) in hits


class _AliveCountingSprite(pygame.sprite.DirtySprite):
    """A sprite the engine's group (a LayeredDirty) accepts, counting alive() questions."""

    def __init__(self, world_x: float, world_y: float) -> None:
        """Place the sprite with no questions counted."""
        super().__init__()
        self.world_x = world_x
        self.world_y = world_y
        self.image = pygame.Surface((32, 32))
        self.rect = _default_rect(world_x, world_y)
        self.alive_questions = 0

    def alive(self) -> bool:
        """Count the question, then answer as pygame does."""
        self.alive_questions += 1
        return super().alive()


# A pass hears removals from the engine's group; any other pygame group is asked instead.
_ENGINE_GROUP = RemovalNotingGroup
_PLAIN_GROUP = pygame.sprite.Group
_BOTH_GROUPS = pytest.mark.parametrize(
    'group_class', [_ENGINE_GROUP, _PLAIN_GROUP], ids=['engine_group', 'plain_group']
)


class TestAPassHearsOfRemovalsInsteadOfAskingPerPair:
    """After a callback the pass asks no sprite whether it is alive until a sprite has left a group.

    Bundle 9's "removed means skipped" asked sprite_b.alive() for every remaining pair after the
    first callback (10 bullets on 300 enemies with hits cost 1.3x the pass before it). A sprite in
    the engine's group (RemovalNotingGroup) says when it leaves, so a pass asks only about sprites
    that left; a sprite in a plain pygame group has no such hook and is asked, as before. Results
    are the same either way, each case below runs on both paths.
    """

    @staticmethod
    def _field(*, group_class, bullet_count, enemy_count, sprite_class=_AliveCountingSprite):
        manager = CollisionManager()
        bullets = manager.add_layer('bullets')
        enemies = manager.add_layer('enemies')
        group = group_class()
        bullet_sprites = [sprite_class(world_x=100.0, world_y=100.0) for _ in range(bullet_count)]
        enemy_sprites = [sprite_class(world_x=100.0, world_y=100.0) for _ in range(enemy_count)]
        group.add(*bullet_sprites, *enemy_sprites)
        for sprite in bullet_sprites:
            bullets.add(sprite)
        for sprite in enemy_sprites:
            enemies.add(sprite)
        return manager, group, bullet_sprites, enemy_sprites

    @staticmethod
    def _questions(*sprite_lists):
        return sum(sprite.alive_questions for sprites in sprite_lists for sprite in sprites)

    def test_a_pass_where_nothing_dies_asks_no_sprite_if_it_is_alive(self):
        """The count that failed on the Bundle 9 code: one question per pair after a callback."""
        manager, _group, bullets, enemies = self._field(
            group_class=_ENGINE_GROUP, bullet_count=3, enemy_count=20
        )
        hits = []

        manager.check_overlap('bullets', 'enemies', callback=lambda *pair: hits.append(pair))

        assert len(hits) == 60
        assert self._questions(bullets, enemies) == 0

    def test_check_single_where_nothing_dies_asks_no_sprite_if_it_is_alive(self):
        """check_single hears too: the checked sprite and the layer sprites are not asked."""
        manager, _group, _bullets, enemies = self._field(
            group_class=_ENGINE_GROUP, bullet_count=0, enemy_count=20
        )
        checked = _AliveCountingSprite(world_x=100.0, world_y=100.0)
        enemies[0].groups()[0].add(checked)
        hits = []

        manager.check_single(checked, 'enemies', callback=lambda *pair: hits.append(pair))

        assert len(hits) == 20
        assert self._questions(enemies, [checked]) == 0

    def test_sprites_in_a_plain_group_are_still_asked(self):
        """The fallback: no hook to hear from, so each remaining pair asks, as it did."""
        manager, _group, bullets, enemies = self._field(
            group_class=_PLAIN_GROUP, bullet_count=3, enemy_count=20
        )

        manager.check_overlap('bullets', 'enemies', callback=lambda *_pair: None)

        assert self._questions(bullets, enemies) > 0

    @_BOTH_GROUPS
    def test_a_killed_enemy_is_skipped_by_the_rest_of_the_pass(self, group_class):
        """kill() from the group the sprite is in: no later bullet hits it."""
        manager, _group, bullets, enemies = self._field(
            group_class=group_class, bullet_count=3, enemy_count=4
        )
        hits = []

        def destroy(bullet, enemy):
            hits.append((bullet, enemy))
            enemy.kill()

        manager.check_overlap('bullets', 'enemies', callback=destroy)

        # The first bullet kills each enemy in turn; later bullets find none alive.
        assert [enemy for _bullet, enemy in hits] == enemies
        assert {bullet for bullet, _enemy in hits} == {bullets[0]}

    @_BOTH_GROUPS
    def test_a_killed_bullet_ends_its_own_inner_loop(self, group_class):
        """sprite_a killed by its callback meets no more sprite_b."""
        manager, _group, bullets, enemies = self._field(
            group_class=group_class, bullet_count=2, enemy_count=3
        )
        hits = []

        def spend(bullet, enemy):
            hits.append((bullet, enemy))
            bullet.kill()

        manager.check_overlap('bullets', 'enemies', callback=spend)

        assert hits == [(bullets[0], enemies[0]), (bullets[1], enemies[0])]

    @_BOTH_GROUPS
    def test_a_sprite_killed_from_a_group_that_is_not_a_collision_layer(self, group_class):
        """A sprite in a second (UI or bookkeeping) group is dead once kill() leaves every group."""
        manager, _group, _bullets, enemies = self._field(
            group_class=group_class, bullet_count=1, enemy_count=3
        )
        other = group_class()
        other.add(*enemies)
        hits = []

        def destroy_from_the_other_group(_bullet, enemy):
            hits.append(enemy)
            for sprite in enemies:
                if sprite is enemy:
                    sprite.kill()

        manager.check_overlap('bullets', 'enemies', callback=destroy_from_the_other_group)

        assert hits == enemies

    @_BOTH_GROUPS
    def test_a_sprite_that_left_one_group_but_is_in_another_is_not_skipped(self, group_class):
        """alive() is True while any group holds the sprite: leaving one group is not dying."""
        manager, group, _bullets, enemies = self._field(
            group_class=group_class, bullet_count=2, enemy_count=3
        )
        other = group_class()
        other.add(*enemies)
        hits = []

        def leave_the_first_group(bullet, enemy):
            hits.append((bullet, enemy))
            group.remove(enemy)

        manager.check_overlap('bullets', 'enemies', callback=leave_the_first_group)

        assert len(hits) == 6

    @_BOTH_GROUPS
    def test_a_sprite_killed_and_put_back_in_a_group_is_tested_again(self, group_class):
        """Alive again by the time it is tested: the answer is what alive() says then."""
        manager, group, bullets, enemies = self._field(
            group_class=group_class, bullet_count=2, enemy_count=2
        )
        hits = []

        def kill_and_revive(bullet, enemy):
            hits.append((bullet, enemy))
            enemy.kill()
            group.add(enemy)

        manager.check_overlap('bullets', 'enemies', callback=kill_and_revive)

        assert len(hits) == len(bullets) * len(enemies)

    @_BOTH_GROUPS
    def test_a_sprite_removed_from_its_layer_is_skipped(self, group_class):
        """Removed from the layer but still in its group: skipped."""
        manager, _group, _bullets, enemies = self._field(
            group_class=group_class, bullet_count=2, enemy_count=3
        )
        hits = []

        def remove_from_layer(_bullet, enemy):
            hits.append(enemy)
            manager.get_layer('enemies').remove(enemy)

        manager.check_overlap('bullets', 'enemies', callback=remove_from_layer)

        assert hits == enemies

    @_BOTH_GROUPS
    def test_a_cleared_layer_ends_the_pass_for_its_sprites(self, group_class):
        """clear() takes every snapshot sprite out of the layer."""
        manager, _group, _bullets, _enemies = self._field(
            group_class=group_class, bullet_count=2, enemy_count=3
        )
        hits = []

        def clear_the_layer(*pair):
            hits.append(pair)
            manager.get_layer('enemies').clear()

        manager.check_overlap('bullets', 'enemies', callback=clear_the_layer)

        assert len(hits) == 1

    @_BOTH_GROUPS
    def test_a_sprite_in_no_group_is_never_skipped_as_killed(self, group_class):
        """alive() is False for it from the start: not killed by anything, so tested."""
        manager, _group, _bullets, enemies = self._field(
            group_class=group_class, bullet_count=1, enemy_count=3
        )
        for enemy in enemies:
            enemy.kill()
        hits = []

        manager.check_overlap('bullets', 'enemies', callback=lambda *pair: hits.append(pair))

        assert len(hits) == 3

    @_BOTH_GROUPS
    def test_a_sprite_in_an_engine_group_and_a_plain_group_is_still_seen_dying(self, group_class):
        """Mixed membership: the plain group cannot tell, so the sprite is asked; same result."""
        manager, _group, _bullets, enemies = self._field(
            group_class=group_class, bullet_count=2, enemy_count=3
        )
        plain = pygame.sprite.Group()
        plain.add(*enemies)
        hits = []

        def destroy(_bullet, enemy):
            hits.append(enemy)
            enemy.kill()

        manager.check_overlap('bullets', 'enemies', callback=destroy)

        assert hits == enemies

    def test_a_sprite_killed_in_a_plain_group_after_joining_it_mid_pass_is_still_seen(self):
        """Joined a plain group in a callback, then killed there: kill() leaves the engine group."""
        manager, _group, _bullets, enemies = self._field(
            group_class=_ENGINE_GROUP, bullet_count=1, enemy_count=3
        )
        plain = pygame.sprite.Group()
        hits = []

        def join_then_die(_bullet, enemy):
            hits.append(enemy)
            plain.add(enemy)
            enemy.kill()

        manager.check_overlap('bullets', 'enemies', callback=join_then_die)

        assert hits == enemies

    def test_the_pass_closes_its_walks_when_it_ends_even_when_a_callback_raises(self):
        """No pass leaves a walk open on the engine group (each removal pays for it)."""
        manager, group, _bullets, _enemies = self._field(
            group_class=_ENGINE_GROUP, bullet_count=1, enemy_count=2
        )
        open_walks = []

        def note_open_walks(*_pair):
            open_walks.append(len(group._walk_logs))

        def explode(*_pair):
            message = 'callback failed'
            raise RuntimeError(message)

        manager.check_overlap('bullets', 'enemies', callback=note_open_walks)
        assert group._walk_logs == []
        with pytest.raises(RuntimeError):
            manager.check_overlap('bullets', 'enemies', callback=explode)

        assert open_walks == [1, 1]
        assert group._walk_logs == []

    def test_a_pass_started_inside_a_callback_hears_on_its_own(self):
        """Nested passes each open and close their own walk; the outer pass still sees kills."""
        manager, group, bullets, enemies = self._field(
            group_class=_ENGINE_GROUP, bullet_count=2, enemy_count=3
        )
        hits = []
        inner = []

        def destroy(bullet, enemy):
            hits.append(enemy)
            if bullet is bullets[0]:
                manager.check_single(bullet, 'enemies', callback=lambda *pair: inner.append(pair))
            enemy.kill()

        manager.check_overlap('bullets', 'enemies', callback=destroy)

        assert hits == enemies
        assert inner
        assert group._walk_logs == []
