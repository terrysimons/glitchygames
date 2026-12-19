"""Brave Adventurer: Papyrus Edition: what only its TOML sprites do."""

import json
import re
import tomllib
from pathlib import Path

import pygame
import pytest

import brave_adventurer_core as brave_adventurer_core_package
import brave_adventurer_papyrus as papyrus_package
from brave_adventurer_core.constants import (
    GROUND_Y,
    STONE_WALL_WIDTH,
)
from brave_adventurer_core.terrain import GroundSegment, StoneWall
from brave_adventurer_papyrus.constants import (
    FALLING_VELOCITY_THRESHOLD as PAPYRUS_FALLING_VELOCITY_THRESHOLD,
)
from brave_adventurer_papyrus.constants import (
    PAPYRUS_COBRA_HEIGHT,
    PAPYRUS_PLAYER_HEIGHT,
    PAPYRUS_SCARAB_HEIGHT,
    PAPYRUS_SCORPION_HEIGHT,
    SPRITE_SCALE,
    SPRITES_DIR,
)
from brave_adventurer_papyrus.enemies import PapyrusCobra, PapyrusScarab, PapyrusScorpion
from brave_adventurer_papyrus.game import PapyrusBraveAdventurerScene
from brave_adventurer_papyrus.player import PapyrusPlayer
from brave_adventurer_papyrus.sprite_utils import prepare_papyrus_sprite
from brave_adventurer_papyrus.terrain import PapyrusGoldScarab
from glitchygames.ai_introspection import ReadOptions, read_object
from glitchygames.animation.state_machine import AnimationStateMachine
from glitchygames.checks import required
from glitchygames.collision.layers import collision_rect_offset, get_sprite_collision_rect
from glitchygames.display_mode import set_display_mode
from glitchygames.pixel_snap import PixelSnapMode, set_active_default_snap_mode, snap_to_pixel
from glitchygames.sprites import AnimatedSprite, FrameAnchor
from glitchygames.testing import ai_reads
from glitchygames.world import CoordinateSpace, position_world_sprites, screen_position_for
from tests.display_canvas import show_canvas_on_new_display

PAPYRUS_PACKAGE = Path(papyrus_package.__file__).parent
BRAVE_ADVENTURER_CORE_PACKAGE = Path(brave_adventurer_core_package.__file__).parent
PAPYRUS_WORLD_SPRITE_CLASSES = (
    PapyrusPlayer,
    PapyrusCobra,
    PapyrusScarab,
    PapyrusScorpion,
    PapyrusGoldScarab,
)
SCREEN_SIZE = (800, 480)


def _start_display():
    if not pygame.get_init():
        pygame.init()
    # Reopen a display of another size too: the scenes size the pit floor from it, and under
    # pytest another test may have left any size (BUGS.md #211 item 7)
    display_surface = pygame.display.get_surface()
    if display_surface is None or display_surface.get_size() != SCREEN_SIZE:
        # The harness's canvas pattern on it: a new display is black, which its black-frame
        # guard fails
        show_canvas_on_new_display(size=SCREEN_SIZE)


def _ground_segment(*, segment_width):
    """Return a real ground segment from the left edge of the world, outside every scene group."""
    return GroundSegment(
        world_x=0.0, segment_width=segment_width, groups=pygame.sprite.LayeredDirty()
    )


def _surface_bytes(surface):
    return pygame.image.tobytes(surface, 'RGBA')


class TestPapyrusFacingLeftHitbox:
    """Papyrus flips its image when facing left; the hitbox must be mirrored with it."""

    @pytest.fixture
    def papyrus_scene(self, mocker) -> PapyrusBraveAdventurerScene:
        """A Papyrus scene with a long flat floor and no walls.

        Returns:
            The scene.

        """
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = PapyrusBraveAdventurerScene(options={'input_mode': 'joystick'})
        mocker.patch.object(scene, 'sounds')
        scene.ground_sprites[:] = [_ground_segment(segment_width=2000)]
        scene.wall_sprites[:] = []
        return scene

    @staticmethod
    def _face_left(scene):
        player = scene.player
        player.facing_right = False
        player.velocity_x = 0.0
        player.dt_tick(0.0)
        return player

    def test_facing_left_hitbox_matches_the_flipped_figure(
        self, papyrus_scene: PapyrusBraveAdventurerScene
    ):
        """Hitbox == the flipped image's visible pixels (Papyrus hitboxes match its art)."""
        player = self._face_left(papyrus_scene)
        visible = player.image.get_bounding_rect()
        hitbox = get_sprite_collision_rect(player)
        # The image is drawn at rect = position + draw_offset (BOTTOM frame anchoring)
        assert hitbox.x - round(player.world_x) == visible.x + player.draw_offset[0]
        assert hitbox.width == visible.width

    def test_facing_right_is_unchanged(self, papyrus_scene: PapyrusBraveAdventurerScene):
        """Facing right the hitbox is the TOML hitbox, unmirrored."""
        player = papyrus_scene.player
        player.dt_tick(0.0)
        assert player.mirrored is False
        visible = player.image.get_bounding_rect()
        drawn_left = visible.x + player.draw_offset[0]
        assert get_sprite_collision_rect(player).x - round(player.world_x) == drawn_left

    def test_walking_left_into_a_wall_touches_it(self, papyrus_scene: PapyrusBraveAdventurerScene):
        """Hitbox left edge and the flipped figure's visible left edge both meet the wall."""
        scene = papyrus_scene
        wall_x = 300.0
        scene.wall_sprites[:] = [
            StoneWall(world_x=wall_x, wall_height=64, groups=pygame.sprite.LayeredDirty())
        ]
        wall_right = round(wall_x) + STONE_WALL_WIDTH
        player = self._face_left(scene)
        player.world_y = float(GROUND_Y - 50)
        offset_x, _ = collision_rect_offset(player)
        player.world_x = float(wall_right - offset_x - 3)  # 3 px into the wall
        player.velocity_x = -200.0

        scene._resolve_player_wall_collision()

        assert get_sprite_collision_rect(player).left == wall_right
        drawn_left = round(player.world_x) + player.draw_offset[0]
        assert drawn_left + player.image.get_bounding_rect().left == wall_right

    def test_world_left_edge_facing_left(self, papyrus_scene: PapyrusBraveAdventurerScene):
        """Facing left, the mirrored hitbox stops at the world's left edge."""
        player = self._face_left(papyrus_scene)
        player.world_x = -50.0
        player.velocity_x = -200.0
        player.dt_tick(0.0)
        assert get_sprite_collision_rect(player).left == 0


# The player's foot row in its native 40x56 TOML (the 2026-11-23 rework drew it at twice the old
# 20x28, whose foot row was 27, and set SPRITE_SCALE to 1 so the on-screen height is unchanged)
PLAYER_NATIVE_FOOT_ROW = 54


class TestPapyrusFeetAnchoring:
    """Papyrus frames stand their visible feet on one fixed foot line.

    The frames are top-aligned with different visible bottoms; each is drawn lower by its
    anchor offset, and its hitbox moves with it.
    """

    @pytest.fixture
    def standing_player(self, mocker) -> tuple[PapyrusBraveAdventurerScene, PapyrusPlayer]:
        """A Papyrus player standing on a long flat floor, facing right.

        Returns:
            The (scene, player) pair.

        """
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = PapyrusBraveAdventurerScene(options={'input_mode': 'joystick'})
        mocker.patch.object(scene, 'sounds')
        scene.ground_sprites[:] = [_ground_segment(segment_width=4000)]
        scene.wall_sprites[:] = []
        player = scene.player
        player.world_x = 200.0
        player.world_y = float(GROUND_Y - PAPYRUS_PLAYER_HEIGHT)
        return scene, player

    @staticmethod
    def _all_frames(player):
        return [
            (animation_name, frame_index)
            for animation_name, frames in player.animation_data.items()
            for frame_index in range(len(frames))
        ]

    def test_foot_row_is_the_sprite_hitbox_bottom_and_the_tallest_frame(
        self, standing_player: tuple[PapyrusBraveAdventurerScene, PapyrusPlayer]
    ):
        """The [sprite.hitbox] bottom and the tallest frame's hitbox bottom: the native foot row."""
        _, player = standing_player
        tallest_bottom = max(
            frame.hitbox.bottom
            for frames in player.animation_data.values()
            for frame in frames
            if frame.has_explicit_hitbox
        )
        assert player.default_hitbox is not None
        assert player.default_hitbox.bottom == tallest_bottom == PLAYER_NATIVE_FOOT_ROW
        assert player.frame_anchor is FrameAnchor.BOTTOM
        assert player.scale * PLAYER_NATIVE_FOOT_ROW == PAPYRUS_PLAYER_HEIGHT

    def test_every_frame_stands_its_visible_feet_on_the_ground(
        self, standing_player: tuple[PapyrusBraveAdventurerScene, PapyrusPlayer]
    ):
        """Lowest visible row on screen == ground line - 1 and hitbox bottom == ground line."""
        scene, player = standing_player
        misplaced = []
        for animation_name, frame_index in self._all_frames(player):
            player.set_animation(animation_name)
            player.set_frame(frame_index)
            # The engine places the player: snap(world) - snap(camera) plus the frame's offset
            position_world_sprites(sprites=[player], camera=scene.camera, screen_size=SCREEN_SIZE)
            screen_ground = GROUND_Y - snap_to_pixel(
                scene.camera.world_y, PixelSnapMode.NEAREST_HALF_UP
            )
            lowest_visible_row = (
                player.rect.y
                + player.image.get_bounding_rect().bottom
                - 1
                + GROUND_Y
                - screen_ground
            )
            hitbox_bottom = get_sprite_collision_rect(player).bottom
            if (lowest_visible_row, hitbox_bottom) != (GROUND_Y - 1, GROUND_Y):
                misplaced.append((animation_name, frame_index, lowest_visible_row, hitbox_bottom))
        assert misplaced == []

    def test_head_bob_is_the_frame_anchor_offset(
        self, standing_player: tuple[PapyrusBraveAdventurerScene, PapyrusPlayer]
    ):
        """Each frame is drawn (foot row - its hitbox bottom) * SPRITE_SCALE px lower: idle 0."""
        _, player = standing_player
        offsets = {}
        for animation_name, frame_index in self._all_frames(player):
            player.set_animation(animation_name)
            player.set_frame(frame_index)
            frame = player.get_current_frame()
            offsets[animation_name, frame_index] = player.draw_offset
            # BOTTOM moves frames only vertically: no horizontal shift per frame
            assert player.draw_offset == (
                0,
                (PLAYER_NATIVE_FOOT_ROW - required(frame, what='the current frame').hitbox.bottom)
                * SPRITE_SCALE,
            )
        assert offsets['idle', 0] == (0, 0)

    def test_running_cycle_never_leaves_the_ground(
        self, standing_player: tuple[PapyrusBraveAdventurerScene, PapyrusPlayer]
    ):
        """Running across flat ground through every run frame: on_ground stays True."""
        scene, player = standing_player
        scene._resolve_player_ground_collision()
        grounded_frames = []
        for _ in range(120):
            player.velocity_x = 220.0
            player.dt_tick(1 / 60)
            scene._resolve_player_ground_collision()
            scene._resolve_player_wall_collision()
            grounded_frames.append(player.on_ground)
        assert all(grounded_frames)


class _RecordingSprite:
    """Minimal sprite that records which animation the state machine plays."""

    def __init__(self) -> None:
        self.played_animations: list[str] = []

    def play(self, animation_name: str) -> None:
        self.played_animations.append(animation_name)


class TestPapyrusFallingTransitions:
    """Papyrus declares its falling transitions in player.toml, not in code."""

    @pytest.fixture
    def transitions(self) -> list[dict[str, str]]:
        with (SPRITES_DIR / 'player.toml').open('rb') as toml_file:
            return tomllib.load(toml_file)['transition']

    def test_falling_transitions_are_declared_in_toml(self, transitions: list[dict[str, str]]):
        expected_when = f'velocity_y > {PAPYRUS_FALLING_VELOCITY_THRESHOLD} and not on_ground'
        falling_sources = [
            transition['from'] for transition in transitions if transition['to'] == 'falling'
        ]
        assert falling_sources == ['idle', 'jumping', 'running']
        for transition in transitions:
            if transition['to'] == 'falling':
                assert transition['when'] == expected_when

    def test_toml_threshold_equals_constant(self, transitions: list[dict[str, str]]):
        for transition in transitions:
            if transition['to'] == 'falling':
                threshold_text = transition['when'].split()[2]
                assert float(threshold_text) == pytest.approx(PAPYRUS_FALLING_VELOCITY_THRESHOLD)

    def test_falling_comes_after_other_rules_from_same_state(
        self, transitions: list[dict[str, str]]
    ):
        for source in ('idle', 'jumping', 'running'):
            targets = [
                transition['to'] for transition in transitions if transition['from'] == source
            ]
            assert targets[-1] == 'falling'

    def test_player_has_no_code_defined_falling_transitions(self):
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        scene = PapyrusBraveAdventurerScene(options={'input_mode': 'joystick'})
        state_machine = scene.player.state_machine
        assert state_machine is not None
        falling_conditions = [
            transition.condition
            for transition in state_machine._transitions
            if transition.to_state == 'falling'
        ]
        assert len(falling_conditions) == 3
        for condition in falling_conditions:
            assert type(condition).__module__ == 'glitchygames.animation.expressions'

    def test_state_machine_idle_to_falling(self, transitions: list[dict[str, str]]):
        sprite = _RecordingSprite()
        state_machine = AnimationStateMachine(sprite)
        state_machine.load_from_toml(transitions)
        state_machine.set_state('idle')
        state_machine.evaluate({'velocity_x': 0.0, 'velocity_y': 20.0, 'on_ground': False})
        assert state_machine.current_state == 'falling'

    def test_state_machine_jumping_to_falling(self, transitions: list[dict[str, str]]):
        sprite = _RecordingSprite()
        state_machine = AnimationStateMachine(sprite)
        state_machine.load_from_toml(transitions)
        state_machine.set_state('jumping')
        state_machine.evaluate({'velocity_x': 0.0, 'velocity_y': 20.0, 'on_ground': False})
        assert state_machine.current_state == 'falling'

    def test_standing_still_on_ground_stays_idle(self, transitions: list[dict[str, str]]):
        sprite = _RecordingSprite()
        state_machine = AnimationStateMachine(sprite)
        state_machine.load_from_toml(transitions)
        state_machine.set_state('idle')
        state_machine.evaluate({'velocity_x': 0.0, 'velocity_y': 20.0, 'on_ground': True})
        assert state_machine.current_state == 'idle'


class TestPapyrusEngineWorldSpace:
    """Papyrus's own sprites are world sprites too: no Papyrus sprite positions itself."""

    @pytest.mark.parametrize(
        'sprite_class', PAPYRUS_WORLD_SPRITE_CLASSES, ids=lambda cls: cls.__name__
    )
    def test_world_sprite_classes_declare_world_space(self, sprite_class):
        assert sprite_class.COORDINATE_SPACE is CoordinateSpace.WORLD

    @pytest.mark.parametrize(
        'sprite_class', PAPYRUS_WORLD_SPRITE_CLASSES, ids=lambda cls: cls.__name__
    )
    def test_no_sprite_class_positions_itself_from_the_camera(self, sprite_class):
        assert not hasattr(sprite_class, 'apply_camera')

    @pytest.mark.parametrize(
        'source_path',
        sorted([*PAPYRUS_PACKAGE.glob('*.py'), *BRAVE_ADVENTURER_CORE_PACKAGE.glob('*.py')]),
        ids=lambda path: f'{path.parent.name}/{path.name}',
    )
    def test_no_module_culls_positions_or_rounds_world_positions(self, source_path):
        """Culling, positioning and snapping are the engine's (pit gaps use the drawn rects)."""
        source = source_path.read_text(encoding='utf-8')
        assert 'is_visible' not in source
        assert 'apply_camera' not in source
        assert 'camera.apply(' not in source
        assert re.search(r'rect\.(x|y|topleft)\s*=', source) is None
        assert re.search(r'round\([^()]*world_[xy]', source) is None

    def test_scene_has_no_camera_loop(self):
        assert '_follow_player_with_camera' not in vars(PapyrusBraveAdventurerScene)

    def test_foot_line_snaps_with_the_scene_mode(self, mocker):
        """The foot line is the snapped world y + PAPYRUS_PLAYER_HEIGHT, snapped as drawn.

        At y = GROUND_Y - PAPYRUS_PLAYER_HEIGHT - 0.4, FLOOR puts the feet 1 px above the
        ground (not landed yet); round() put them on it.
        """
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)
        scene = PapyrusBraveAdventurerScene(options={'input_mode': 'joystick'})
        mocker.patch.object(scene, 'sounds')
        scene.ground_sprites[:] = [_ground_segment(segment_width=2000)]
        scene.wall_sprites[:] = []
        set_active_default_snap_mode(PixelSnapMode.FLOOR)
        player = scene.player
        player.world_x = 200.0
        player.world_y = GROUND_Y - PAPYRUS_PLAYER_HEIGHT - 0.4
        player.velocity_y = 10.0

        scene._resolve_player_ground_collision()

        assert not player.on_ground

    def test_player_rect_is_the_engine_position_with_the_frame_draw_offset(self):
        """The engine adds the anchored frame's draw_offset once; Papyrus adds nothing itself."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)
        scene = PapyrusBraveAdventurerScene(options={'input_mode': 'joystick'})
        player = scene.player
        player.set_animation('running')
        player.set_frame(1)
        draw_offset_x, draw_offset_y = player.draw_offset
        assert draw_offset_y != 0  # a running frame is drawn lower than the idle one
        player.world_x = 200.4
        player.world_y = 312.5
        scene.camera.world_x = 50.6

        position_world_sprites(
            sprites=scene.all_sprites, camera=scene.camera, screen_size=SCREEN_SIZE
        )

        mode = PixelSnapMode.NEAREST_HALF_UP
        assert player.rect.topleft == screen_position_for(sprite=player, camera=scene.camera)
        assert player.rect.topleft == (
            snap_to_pixel(200.4, mode) - snap_to_pixel(50.6, mode) + draw_offset_x,
            snap_to_pixel(312.5, mode) - snap_to_pixel(scene.camera.world_y, mode) + draw_offset_y,
        )

    def test_off_screen_enemy_is_culled_by_the_engine_and_keeps_redrawing(self):
        """Engine culling hides an enemy beyond the margin and never sets dirty = 0."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=SCREEN_SIZE)
        scene = PapyrusBraveAdventurerScene(options={'input_mode': 'joystick'})
        scarab = PapyrusScarab(world_x=1000.0, groups=scene.all_sprites)

        scene.camera.world_x = scarab.world_x + 5000.0  # far off screen
        position_world_sprites(
            sprites=scene.all_sprites, camera=scene.camera, screen_size=SCREEN_SIZE
        )
        assert not scarab.visible
        assert scarab.dirty == 2

        scene.camera.world_x = scarab.world_x - 100.0  # back on screen
        position_world_sprites(
            sprites=scene.all_sprites, camera=scene.camera, screen_size=SCREEN_SIZE
        )
        assert scarab.visible
        assert scarab.dirty == 2


class TestPapyrusSpriteUtilities:
    """The Papyrus conversions handle a sprite with no frames and a scale of 1."""

    def test_a_sprite_without_frames_keeps_its_image(self):
        _start_display()
        sprite = AnimatedSprite(groups=pygame.sprite.LayeredDirty())
        image = sprite.image

        prepare_papyrus_sprite(sprite)

        assert sprite.image is image
        # 2026-11-23 rework: the scale is the constant (now 1), not a literal
        assert sprite.scale == SPRITE_SCALE

    def test_scale_one_draws_the_frame_itself(self):
        """At scale 1 image is the drawn frame itself, not a copy (BUGS.md #270)."""
        _start_display()
        sprite = AnimatedSprite(
            filename=str(SPRITES_DIR / 'cobra.toml'), groups=pygame.sprite.LayeredDirty()
        )

        prepare_papyrus_sprite(sprite, scale_factor=1)

        assert sprite.image is sprite.unlit_frame_surface()
        assert (
            sprite.image.get_size()
            == required(
                sprite.get_current_frame(), what="the cobra's current frame"
            ).image.get_size()
        )
        assert sprite.scale == 1

    @pytest.mark.parametrize(
        'make_sprite',
        [
            lambda groups: PapyrusCobra(world_x=100.0, groups=groups),
            lambda groups: PapyrusScarab(world_x=100.0, groups=groups),
            lambda groups: PapyrusGoldScarab(world_x=100.0, world_y=100.0, groups=groups),
            lambda groups: PapyrusScorpion(world_x=100.0, groups=groups),
            lambda groups: PapyrusPlayer(world_x=100.0, world_y=100.0, groups=groups),
        ],
        ids=['cobra', 'scarab', 'gold-scarab', 'scorpion-facing-right', 'player-facing-right'],
    )
    def test_a_tick_draws_the_cached_frame_without_copying_it(self, make_sprite):
        """Unflipped and unfaded, a sprite's image is the engine's cached frame (BUGS.md #270).

        Papyrus copied every sprite's frame every tick, 51 surfaces a frame in its golden.
        """
        _start_display()
        sprite = make_sprite(pygame.sprite.LayeredDirty())
        sprite.facing_right = True

        sprite.dt_tick(1 / 60)

        assert sprite.image is sprite.unlit_frame_surface()

    def test_the_players_fade_never_reaches_the_cached_frame(self):
        """The fade is the engine's alpha: it draws a faded copy, never the cached frame."""
        _start_display()
        player = PapyrusPlayer(world_x=100.0, world_y=100.0, groups=pygame.sprite.LayeredDirty())
        player.facing_right = True
        player.fade_alpha = 100.0

        player.dt_tick(1 / 60)

        assert player.image is not player.unlit_frame_surface()
        assert player.image.get_alpha() == 100
        assert player.unlit_frame_surface().get_alpha() in {None, 255}

        player.fade_alpha = 255.0
        player.dt_tick(1 / 60)

        # Faded in again: the frame itself, never faded
        assert player.image is player.unlit_frame_surface()
        assert player.unlit_frame_surface().get_alpha() in {None, 255}

    def test_a_flipped_player_fades_its_flipped_image(self):
        """Facing left and fading, the image is the mirrored frame faded; the frame is untouched."""
        _start_display()
        player = PapyrusPlayer(world_x=100.0, world_y=100.0, groups=pygame.sprite.LayeredDirty())
        player.facing_right = False
        player.fade_alpha = 100.0

        player.dt_tick(1 / 60)

        mirrored_frame = pygame.transform.flip(
            player.unlit_frame_surface(), flip_x=True, flip_y=False
        )
        assert player.mirrored is True
        assert player.alpha == 100
        assert player.image is not player.unlit_frame_surface()
        assert player.image.get_alpha() == 100
        assert _surface_bytes(player.image) == _surface_bytes(mirrored_frame)
        assert player.unlit_frame_surface().get_alpha() in {None, 255}

    def test_a_flip_each_tick_does_not_stack(self):
        """A scorpion facing left draws the same mirrored image every tick."""
        _start_display()
        scorpion = PapyrusScorpion(world_x=100.0, groups=pygame.sprite.LayeredDirty())
        scorpion.patrol_speed = 0.0
        scorpion.facing_right = False

        flipped_images = []
        for _ in range(2):
            scorpion.dt_tick(0.0)
            flipped_images.append(_surface_bytes(scorpion.image))

        assert flipped_images[0] == flipped_images[1]
        assert _surface_bytes(scorpion.unlit_frame_surface()) != flipped_images[0]
        assert flipped_images[0] == _surface_bytes(
            pygame.transform.flip(scorpion.unlit_frame_surface(), flip_x=True, flip_y=False)
        )

    @pytest.mark.parametrize(
        'make_sprite',
        [
            lambda groups: PapyrusPlayer(world_x=100.0, world_y=100.0, groups=groups),
            lambda groups: PapyrusCobra(world_x=100.0, groups=groups),
            lambda groups: PapyrusScarab(world_x=100.0, groups=groups),
            lambda groups: PapyrusScorpion(world_x=100.0, groups=groups),
        ],
        ids=['player', 'cobra', 'scarab', 'scorpion'],
    )
    def test_the_rect_is_the_scaled_images_size(self, make_sprite):
        """A scaled sprite's rect is its drawn image's size, not the native frame's (BUGS.md #59).

        Since the 2026-11-23 rework the scale is SPRITE_SCALE (1), applied to the double-size art.
        """
        _start_display()
        sprite = make_sprite(pygame.sprite.LayeredDirty())
        native_size = required(
            sprite.get_current_frame(), what="the cobra's current frame"
        ).image.get_size()

        assert sprite.image.get_size() == (
            native_size[0] * SPRITE_SCALE,
            native_size[1] * SPRITE_SCALE,
        )
        assert sprite.rect.size == sprite.image.get_size()


@pytest.mark.parametrize(
    ('make_sprite', 'on_screen_height'),
    [
        (lambda groups: PapyrusPlayer(world_x=100.0, world_y=100.0, groups=groups), 56),
        (lambda groups: PapyrusCobra(world_x=100.0, groups=groups), 32),
        (lambda groups: PapyrusScarab(world_x=100.0, groups=groups), 16),
        (lambda groups: PapyrusScorpion(world_x=100.0, groups=groups), 20),
    ],
    ids=['player', 'cobra', 'scarab', 'scorpion'],
)
def test_on_screen_size_is_what_it_was_before_the_8_bit_plus_rework(make_sprite, on_screen_height):
    """Each sprite is as tall on screen as before the 2026-11-23 rework (2x art drawn at 1x).

    The literals are the old native rows times the old scale of 2 (28*2, 16*2, 8*2, 10*2); the
    PAPYRUS_*_HEIGHT foot constants (27/16/8/10 old rows times 2) are unchanged too.
    """
    _start_display()
    sprite = make_sprite(pygame.sprite.LayeredDirty())

    assert sprite.rect.height == on_screen_height
    assert PAPYRUS_PLAYER_HEIGHT == 54
    assert (PAPYRUS_COBRA_HEIGHT, PAPYRUS_SCARAB_HEIGHT, PAPYRUS_SCORPION_HEIGHT) == (32, 16, 20)


@pytest.mark.parametrize(
    ('make_sprite', 'sprite_file'),
    [
        (lambda groups: PapyrusPlayer(world_x=100.0, world_y=100.0, groups=groups), 'player'),
        (lambda groups: PapyrusCobra(world_x=100.0, groups=groups), 'cobra'),
        (lambda groups: PapyrusScarab(world_x=100.0, groups=groups), 'scarab'),
        (lambda groups: PapyrusScorpion(world_x=100.0, groups=groups), 'scorpion'),
        (
            lambda groups: PapyrusGoldScarab(world_x=100.0, world_y=100.0, groups=groups),
            'gold_scarab',
        ),
    ],
    ids=['player', 'cobra', 'scarab', 'scorpion', 'gold_scarab'],
)
def test_the_ais_read_of_a_papyrus_sprite_has_no_absolute_path_and_no_raised_property(
    make_sprite, sprite_file
):
    """A game's sprite reaches the AI as the engine's do: its file relative to its package.

    Read with every part the AI's copies may read; a removed name's signpost is left out, and no
    path names the user's folders.
    """
    _start_display()
    sprite = make_sprite(pygame.sprite.LayeredDirty())
    every_part = ReadOptions(include_properties=True, include_private=True, include_engine=True)

    description = json.loads(json.dumps(read_object(value=sprite, depth=3, options=every_part)))

    assert description['source_path'] == f'brave_adventurer_papyrus/sprites/{sprite_file}.toml'
    ai_reads.check_ai_read_names_no_private_path(description=description, subject=sprite_file)
    ai_reads.check_ai_read_has_no_raised_property(description=description, subject=sprite_file)


# A player running right that has just left the ground and started to fall
RUNNING_OFF_A_LEDGE_CONTEXT = {'velocity_x': 200.0, 'velocity_y': 20.0, 'on_ground': False}


class TestRunningOffALedgeFalls:
    """Running off a ledge shows the falling pose in the Papyrus Edition (#209.7)."""

    def test_papyrus_player_goes_from_running_to_falling(self):
        _start_display()
        player = PapyrusPlayer(world_x=100.0, world_y=300.0, groups=pygame.sprite.LayeredDirty())
        assert player.state_machine is not None
        player.state_machine.set_state(PapyrusPlayer.RUNNING)

        player.state_machine.evaluate(RUNNING_OFF_A_LEDGE_CONTEXT)

        assert player.state_machine.current_state == PapyrusPlayer.FALLING
