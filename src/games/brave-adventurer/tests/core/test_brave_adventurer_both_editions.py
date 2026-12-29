"""Brave Adventurer, both editions: their scenes play by the same rules.

Each test runs on the classic edition (BraveAdventurerScene) and the Papyrus Edition
(PapyrusBraveAdventurerScene) unless it says otherwise: death and game-over rumble, terrain
hitboxes, world space, input, saves, the HUD, each game's main() and its level manager.
"""

import itertools
import math
import os
import random
import types
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pygame
import pytest

from brave_adventurer import game as brave_adventurer_game
from brave_adventurer.drawing import draw_player
from brave_adventurer.enemies import Scarab
from brave_adventurer.game import BraveAdventurerScene
from brave_adventurer.levels import ClassicLevelManager
from brave_adventurer_core.constants import (
    COLLECTIBLE_SCORE_BONUS,
    DEATH_RUMBLE_DURATION,
    DEATH_RUMBLE_HIGH,
    DEATH_RUMBLE_LOW,
    DISTANCE_SCORE_DIVISOR,
    GAME_OVER_RUMBLE_DURATION,
    GAME_OVER_RUMBLE_HIGH,
    GAME_OVER_RUMBLE_LOW,
    GROUND_Y,
    HUD_TEXT_COLOR,
    LAYER_HUD,
    PIT_DEATH_THRESHOLD,
    PIT_EDGE_COLOR,
    PIT_FLOOR_COLOR,
    PIT_WALL_COLOR,
    PIT_WALL_SHADOW,
    SCREEN_WIDTH,
    STONE_WALL_WIDTH,
)
from brave_adventurer_core.drawing import draw_dunes_and_oasis, draw_sky
from brave_adventurer_core.fonts import game_font
from brave_adventurer_core.levels import LEVEL_1, ScreenData
from brave_adventurer_core.terrain import GroundSegment, StoneWall
from brave_adventurer_papyrus import game as papyrus_game
from brave_adventurer_papyrus.constants import PAPYRUS_PLAYER_HEIGHT
from brave_adventurer_papyrus.enemies import PapyrusScarab
from brave_adventurer_papyrus.game import PapyrusBraveAdventurerScene
from brave_adventurer_papyrus.levels import PapyrusLevelManager
from glitchygames.camera import FollowAxes
from glitchygames.checks import required
from glitchygames.collision.layers import collision_rect_offset, get_sprite_collision_rect
from glitchygames.collision.solids import world_x_flush_left_of, world_x_flush_right_of
from glitchygames.display_mode import set_display_mode
from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT
from glitchygames.engine_context import current_context
from glitchygames.events import KeyEvent
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import render_line
from glitchygames.input.input_devices import InputMode
from glitchygames.pixel_snap import PixelSnapMode, set_active_default_snap_mode
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    command_line,
    golden_game,
    press,
    release,
)
from glitchygames.scenes import SceneManager
from glitchygames.scenes.builtin_scenes.game_over_scene import CenteredLineSprite, GameOverScene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.hud_label import HudLabel
from glitchygames.state import DiskSaveManager
from glitchygames.world import position_world_sprites
from tests.display_canvas import show_canvas_on_new_display
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.mock_support import recorded_mock
from tests.running_game_support import (
    FOREIGN_SPRITE_SIZE,
    GHOST_SECOND_SAMPLE_SECONDS,
    GHOST_SECOND_SAMPLE_WORLD_X,
    RunningGame,
    add_a_remover_and_its_victim,
    add_sprites_without_engine_hooks,
    look_after_each_logic,
    pad_button,
    pad_button_handlers,
    running_game,
)

if TYPE_CHECKING:
    import contextlib
    from collections.abc import Generator

    from brave_adventurer_core.scene import BraveAdventurerSceneBase

FRAME_SECONDS = 1 / 60
# Frames a screen runs before a test reads its pixels
IDLE_FRAMES = 30
# The member's golden replays: golden-classic.jsonl.gz, golden-papyrus.jsonl.gz
REPLAY_FIXTURES_DIRECTORY = Path(__file__).parents[1] / 'fixtures' / 'replays'
GAME_SCENE_CLASSES = [BraveAdventurerScene, PapyrusBraveAdventurerScene]
SCREEN_SIZE = (800, 480)
# How long the held-key tests hold a key: 4 seconds, about 100 of SDL's repeats
HELD_KEY_FRAMES = 240


@pytest.fixture(params=[BraveAdventurerScene, PapyrusBraveAdventurerScene])
def adventurer_scene(request: pytest.FixtureRequest, mocker) -> BraveAdventurerSceneBase:
    """Each game's scene with rumble, sounds, respawn and saving replaced by mocks."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(800, 480))
    scene = request.param(options={'input_mode': 'joystick'})
    mocker.patch.object(scene.scene_manager.rumble, 'pulse')
    mocker.patch.object(scene, 'sounds')
    mocker.patch.object(scene, '_respawn_player')
    mocker.patch.object(scene, '_save_high_score', return_value=[])
    return scene


class TestDefaultTargetFps:
    """An explicit --target-fps 0 stays uncapped; the engine default supplies 60.01."""

    def test_setup_keeps_explicit_zero_target_fps_uncapped(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        adventurer_scene.target_fps = 0
        adventurer_scene.setup()
        assert math.isclose(adventurer_scene.target_fps, 0.0, abs_tol=1e-9)


class TestDeathRumble:
    """Losing a life rumbles; the last life rumbles harder."""

    def test_losing_a_life_pulses_the_death_rumble(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        adventurer_scene.player.lives = 2
        adventurer_scene._player_die()
        recorded_mock(adventurer_scene.scene_manager.rumble.pulse).assert_called_once_with(
            low_frequency=DEATH_RUMBLE_LOW,
            high_frequency=DEATH_RUMBLE_HIGH,
            duration=DEATH_RUMBLE_DURATION,
        )

    def test_last_life_pulses_the_game_over_rumble(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        adventurer_scene.player.lives = 1
        adventurer_scene._player_die()
        recorded_mock(adventurer_scene.scene_manager.rumble.pulse).assert_called_once_with(
            low_frequency=GAME_OVER_RUMBLE_LOW,
            high_frequency=GAME_OVER_RUMBLE_HIGH,
            duration=GAME_OVER_RUMBLE_DURATION,
        )


# --- Terrain resolution uses the player's collision rect (hitbox), not the drawn width ---


def _drawn_player(scene):
    """Tick and draw the player once, as a game frame does, and return it.

    dt_tick draws Brave Adventurer's pose and sets Papyrus's scale; update() is the
    render phase (Brave Adventurer's respawn fade, Papyrus's animation).
    """
    scene.player.dt_tick(0.0)
    scene.player.update()
    return scene.player


def _player_hitbox(scene):
    return get_sprite_collision_rect(scene.player)


def _widen_player_hitbox(scene, extra_pixels):
    """Simulate an animation frame or pose whose hitbox is wider on the right."""
    player = scene.player
    if isinstance(player, AnimatedSprite):
        frame = player.get_current_frame()
        native_hitbox = frame.hitbox if frame.has_explicit_hitbox else player.default_hitbox
        frame.hitbox = pygame.Rect(
            native_hitbox.x,
            native_hitbox.y,
            native_hitbox.width + extra_pixels // player.scale,
            native_hitbox.height,
        )
    else:
        visible = player.image.get_bounding_rect()
        player.image.fill(
            (200, 200, 200, 255),
            pygame.Rect(visible.right, visible.centery, extra_pixels, 2),
        )


class TestTerrainUsesHitbox:
    """Walls, ledges and pits are resolved against the collision rect, so no visible gap."""

    WALL_X = 400.0

    def _set_up_wall(self, scene):
        scene.wall_sprites[:] = [
            StoneWall(world_x=self.WALL_X, wall_height=64, groups=pygame.sprite.LayeredDirty())
        ]
        scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
        ]

    def _place_player_on_ground(self, scene, *, hitbox_left):
        """Put the player on the ground with its hitbox's left edge at hitbox_left."""
        player = _drawn_player(scene)
        offset_x, _ = collision_rect_offset(player)
        player.world_x = float(hitbox_left - offset_x)
        # Sunk into the ground and falling, so each game snaps it up onto its own foot line
        player.world_y = float(GROUND_Y - 20)
        player.velocity_y = 50.0
        scene._resolve_player_ground_collision()
        return player

    def test_walking_into_a_wall_stops_with_the_hitbox_flush(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Hitbox right edge ends exactly on the wall's left face (no transparent-margin gap)."""
        scene = adventurer_scene
        self._set_up_wall(scene)
        player = self._place_player_on_ground(scene, hitbox_left=0)
        hitbox_width = _player_hitbox(scene).width
        offset_x, _ = collision_rect_offset(player)
        player.world_x = self.WALL_X - hitbox_width - offset_x + 3  # 3 px into the wall
        player.velocity_x = 200.0

        scene._resolve_player_wall_collision()

        assert _player_hitbox(scene).right == round(self.WALL_X)

    def test_wider_frame_while_flush_is_pushed_back_out(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Standing flush, a frame with a wider hitbox must not leave the player in the wall."""
        scene = adventurer_scene
        self._set_up_wall(scene)
        player = self._place_player_on_ground(scene, hitbox_left=0)
        offset_x, _ = collision_rect_offset(player)
        player.world_x = self.WALL_X - _player_hitbox(scene).width - offset_x
        player.velocity_x = 0.0
        scene._resolve_player_wall_collision()
        assert _player_hitbox(scene).right == round(self.WALL_X)

        _widen_player_hitbox(scene, extra_pixels=6)
        assert _player_hitbox(scene).right > round(self.WALL_X)

        scene._resolve_player_wall_collision()

        assert _player_hitbox(scene).right == round(self.WALL_X)

    def test_fast_player_past_the_wall_centre_is_pushed_back_the_way_it_came(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Moving right, a player whose hitbox centre passed the wall's centre goes back left.

        A dt hitch can carry it that far; it must not be pushed through to the far side.
        """
        scene = adventurer_scene
        self._set_up_wall(scene)
        player = self._place_player_on_ground(scene, hitbox_left=0)
        offset_x, _ = collision_rect_offset(player)
        hitbox_width = _player_hitbox(scene).width
        # Hitbox centre 4 px right of the wall's centre
        wall_center = round(self.WALL_X) + STONE_WALL_WIDTH // 2
        player.world_x = float(wall_center + 4 - hitbox_width // 2 - offset_x)
        player.velocity_x = 900.0
        scene.dt = 0.1  # a hitch: 90 px this frame, from clear of the wall on its left

        scene._resolve_player_wall_collision()

        assert _player_hitbox(scene).right == round(self.WALL_X)

    def test_fast_player_moving_left_is_pushed_out_on_the_right(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Moving left with the hitbox centre left of the wall's centre: pushed out right."""
        scene = adventurer_scene
        self._set_up_wall(scene)
        player = self._place_player_on_ground(scene, hitbox_left=0)
        offset_x, _ = collision_rect_offset(player)
        hitbox_width = _player_hitbox(scene).width
        wall_center = round(self.WALL_X) + STONE_WALL_WIDTH // 2
        player.world_x = float(wall_center - 4 - hitbox_width // 2 - offset_x)
        player.velocity_x = -900.0
        scene.dt = 0.1  # a hitch: 90 px this frame, from clear of the wall on its right

        scene._resolve_player_wall_collision()

        assert _player_hitbox(scene).left == round(self.WALL_X) + STONE_WALL_WIDTH

    def test_wider_frame_while_moving_away_is_not_pushed_through_the_wall(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """A hitbox that widens into the wall while moving away is pushed back, not through.

        Flush on the wall's left, jumping away left: the wider frame overlaps the wall, and the
        player must end on the left side again, never on the wall's right side.
        """
        scene = adventurer_scene
        self._set_up_wall(scene)
        player = self._place_player_on_ground(scene, hitbox_left=0)
        offset_x, _ = collision_rect_offset(player)
        player.world_x = self.WALL_X - _player_hitbox(scene).width - offset_x
        _widen_player_hitbox(scene, extra_pixels=6)
        player.velocity_x = -200.0
        scene.dt = 1 / 60

        scene._resolve_player_wall_collision()

        assert _player_hitbox(scene).right == round(self.WALL_X)

    def test_ledge_falls_only_when_the_hitbox_leaves_the_segment(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Walking right off a ledge: still supported until the hitbox's back edge passes it."""
        scene = adventurer_scene
        self._set_up_wall(scene)
        segment_right = 300
        scene.ground_sprites[:] = [
            GroundSegment(
                world_x=0.0, segment_width=segment_right, groups=pygame.sprite.LayeredDirty()
            )
        ]
        scene.wall_sprites[:] = []
        player = self._place_player_on_ground(scene, hitbox_left=100)
        assert player.on_ground
        player.velocity_x = 200.0
        offset_x, _ = collision_rect_offset(player)

        player.world_x = float(segment_right - 1 - offset_x)
        scene._resolve_player_ground_collision()
        assert player.on_ground

        player.world_x = float(segment_right - offset_x)
        scene._resolve_player_ground_collision()
        assert not player.on_ground


def _make_scarab(scene):
    """Build each game's scarab, drawn once so its collision rect trims to its pixels.

    Returns:
        The scarab.

    """
    if isinstance(scene, PapyrusBraveAdventurerScene):
        from brave_adventurer_papyrus.enemies import PapyrusScarab

        scarab = PapyrusScarab(500.0, pygame.sprite.LayeredDirty())
        scarab.dt_tick(0.0)
    else:
        from brave_adventurer.enemies import Scarab

        scarab = Scarab(500.0, pygame.sprite.LayeredDirty())
        scarab.update()
    return scarab


class TestHitboxLooseEnds:
    """World edge, standing height and scarab ground contact use collision rects."""

    def test_world_left_edge_stops_the_hitbox(self, adventurer_scene: BraveAdventurerSceneBase):
        """The player's hitbox, not its transparent margin, meets the world's left edge."""
        player = _drawn_player(adventurer_scene)
        player.world_x = -50.0
        # A few frames walking left, then at rest against the edge. Turning or changing pose
        # moves the hitbox inside the image; the bound is refitted from the hitbox each tick,
        # so the edge is exact once the pose settles (Brave Adventurer refits it after drawing
        # its pose in dt_tick, so its edge is exact on every frame: see the test below).
        for _ in range(3):
            player.velocity_x = -200.0
            player.dt_tick(1 / 60)
            player.update()
        for _ in range(3):
            player.velocity_x = 0.0
            player.dt_tick(1 / 60)
            player.update()
        assert _player_hitbox(adventurer_scene).left == 0

    @pytest.mark.parametrize('adventurer_scene', [BraveAdventurerScene], indirect=True)
    def test_brave_adventurer_hitbox_never_passes_the_world_left_edge(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Walking left into the edge, turning right and back: the hitbox stays at x >= 0.

        The pose is drawn in dt_tick and the edge refitted to it, so a turn (which moves the
        hitbox inside the image) cannot leave the hitbox past the edge for a frame.
        """
        player = _drawn_player(adventurer_scene)
        player.world_x = 10.0
        hitbox_lefts = []
        for move in [player.move_left] * 20 + [player.move_right] * 2 + [player.move_left] * 5:
            move()
            player.dt_tick(1 / 60)
            hitbox_lefts.append(_player_hitbox(adventurer_scene).left)  # what collision used
            player.update()
            hitbox_lefts.append(_player_hitbox(adventurer_scene).left)  # what is drawn
        assert min(hitbox_lefts) == 0

    @pytest.mark.parametrize('adventurer_scene', [BraveAdventurerScene], indirect=True)
    def test_brave_adventurer_feet_stand_on_the_ground(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Brave Adventurer's figure ends 1 px above its 48 px image; the feet touch the ground.

        Papyrus keeps PAPYRUS_PLAYER_HEIGHT as its foot line: its per-frame hitboxes are 24-27
        native rows tall, so standing on the hitbox bottom would bounce between frames.
        """
        scene = adventurer_scene
        scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
        ]
        scene.wall_sprites[:] = []
        player = _drawn_player(scene)
        player.world_x = 100.0
        player.world_y = float(GROUND_Y - 40)
        player.velocity_y = 100.0

        scene._resolve_player_ground_collision()

        assert player.on_ground
        assert _player_hitbox(scene).bottom == GROUND_Y
        assert round(player.world_y) + player.image.get_bounding_rect().bottom == GROUND_Y

    def test_scarab_rolls_with_its_visible_bottom_on_the_ground(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """The scarab's hitbox bottom (2 px above its image bottom) rests on the ground."""
        scene = adventurer_scene
        scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
        ]
        scene.wall_sprites[:] = []
        scarab = _make_scarab(scene)
        scarab.world_y = float(GROUND_Y - 10)
        scarab.velocity_y = 100.0
        scene.enemy_sprites[:] = [scarab]

        scene._resolve_enemy_terrain_collisions()

        assert scarab.on_ground
        assert get_sprite_collision_rect(scarab).bottom == GROUND_Y


def _tick_like_the_game(scene):
    """One frame: player tick (Brave Adventurer draws its pose here), terrain, render phase.

    Returns:
        True if the player landed this frame (in the air before, on the ground after).

    """
    player = scene.player
    player.velocity_x = 0.0
    player.dt_tick(1 / 60)
    was_in_the_air = not player.on_ground
    scene._resolve_player_ground_collision()
    scene._resolve_player_wall_collision()
    player.update()
    return was_in_the_air and player.on_ground


class TestStableSupportAtEdges:
    """Standing at a ledge or wall-top edge never oscillates between idle and falling.

    Falling poses/frames are wider than idle ones, so support measured with the current
    hitbox would drop an idle player, catch it on the wider falling hitbox, and repeat.
    """

    SEGMENT_LEFT = 300
    SEGMENT_WIDTH = 200

    def _count_landings_at(self, scene, *, start_x, start_y, facing_right):
        player = scene.player
        player.facing_right = facing_right
        player.world_x = float(start_x)
        player.world_y = float(start_y)
        player.velocity_y = 0.0
        for _ in range(20):
            _tick_like_the_game(scene)
        return sum(_tick_like_the_game(scene) for _ in range(40))

    @pytest.mark.parametrize('facing_right', [True, False], ids=['facing_right', 'facing_left'])
    def test_ledge_edges(self, adventurer_scene: BraveAdventurerSceneBase, facing_right):
        """At every start position around both ends of a ledge: at most one landing."""
        scene = adventurer_scene
        scene.ground_sprites[:] = [
            GroundSegment(
                world_x=float(self.SEGMENT_LEFT),
                segment_width=self.SEGMENT_WIDTH,
                groups=pygame.sprite.LayeredDirty(),
            )
        ]
        scene.wall_sprites[:] = []
        segment_right = self.SEGMENT_LEFT + self.SEGMENT_WIDTH
        starts = [
            *range(self.SEGMENT_LEFT - 50, self.SEGMENT_LEFT + 10),
            *range(segment_right - 40, segment_right + 10),
        ]
        oscillating = []
        for start_x in starts:
            landings = self._count_landings_at(
                scene, start_x=start_x, start_y=GROUND_Y - 49, facing_right=facing_right
            )
            if landings > 1:
                oscillating.append((start_x, landings))
        assert oscillating == []

    @pytest.mark.parametrize('facing_right', [True, False], ids=['facing_right', 'facing_left'])
    def test_wall_top_edges(self, adventurer_scene: BraveAdventurerSceneBase, facing_right):
        """Standing on a wall top near either edge: at most one landing."""
        scene = adventurer_scene
        wall_x = 400.0
        wall_height = 64
        scene.wall_sprites[:] = [
            StoneWall(world_x=wall_x, wall_height=wall_height, groups=pygame.sprite.LayeredDirty())
        ]
        scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
        ]
        wall_left = round(wall_x)
        wall_right = wall_left + STONE_WALL_WIDTH
        oscillating = []
        for start_x in [
            *range(wall_left - 40, wall_left + 8),
            *range(wall_right - 30, wall_right + 10),
        ]:
            landings = self._count_landings_at(
                scene,
                start_x=start_x,
                start_y=GROUND_Y - wall_height - 49,
                facing_right=facing_right,
            )
            if landings > 1:
                oscillating.append((start_x, landings))
        assert oscillating == []


class TestOneDeathPerHit:
    """Touching two enemies in the same collision pass costs one life, not two."""

    def test_two_overlapping_enemies_cost_one_life_and_one_respawn(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Both enemies overlap the player; only the first contact kills."""
        scene = adventurer_scene
        player = _drawn_player(scene)
        player.lives = 3
        hitbox = _player_hitbox(scene)
        enemy_layer = scene.collisions.get_layer('enemies')
        enemy_layer.clear()
        for offset in (0, 4):
            enemy_layer.add(
                types.SimpleNamespace(
                    world_x=float(hitbox.x + offset),
                    world_y=float(hitbox.y),
                    rect=pygame.Rect(0, 0, 10, 10),
                )
            )

        scene._check_enemy_collisions()

        assert player.lives == 2
        scene._respawn_player.assert_called_once()


def _running_adventurer(
    scene_class: type[BraveAdventurerSceneBase], *, input_mode: InputMode = InputMode.JOYSTICK
) -> contextlib.AbstractContextManager[tuple[RunningGame, BraveAdventurerSceneBase]]:
    """Run an edition's game in the engine's frame harness (1/60 frames), a stand-in pad in.

    Returns:
        The running game and its scene, for the context's length (``running_game``).

    """
    return running_game(
        scene_class=scene_class,
        input_mode=input_mode,
        stand_in_devices=(STAND_IN_PAD,),
        frame_seconds=FRAME_SECONDS,
    )


class TestEngineWorldSpace:
    """The engine aims the camera and places the sprites; the games snap as it draws.

    The scene-level tests run for both editions (Papyrus shares the scene logic's shape); each
    edition's sprite and module scans are in its own tests (classic/, papyrus/), the shared
    primitives' in core/.
    """

    def test_setup_follows_the_player_on_the_x_axis(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        adventurer_scene.setup()
        assert adventurer_scene.camera.follow_target is adventurer_scene.player
        assert adventurer_scene.camera.follow_axes is FollowAxes.X

    def test_dt_tick_leaves_the_camera_to_the_engine(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """The game no longer calls camera.update(); the engine aims the camera."""
        adventurer_scene.camera.begin_frame()
        camera_position = (adventurer_scene.camera.world_x, adventurer_scene.camera.world_y)
        adventurer_scene.dt_tick(FRAME_SECONDS)
        assert not adventurer_scene.camera.updated_by_game_this_frame
        assert (adventurer_scene.camera.world_x, adventurer_scene.camera.world_y) == camera_position

    def test_dt_tick_still_updates_the_distance_score(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        adventurer_scene.player.world_x = 2000.0
        adventurer_scene.dt_tick(FRAME_SECONDS)
        assert adventurer_scene.player.max_distance >= 2000.0
        assert adventurer_scene.player.score > 0

    def test_camera_aims_at_the_player(self, adventurer_scene: BraveAdventurerSceneBase):
        adventurer_scene.setup()
        player = adventurer_scene.player
        assert adventurer_scene.camera_target() == (player.world_x, player.world_y)

    def test_camera_stops_following_at_game_over(self, adventurer_scene: BraveAdventurerSceneBase):
        """dt_tick stops after game over, and so does the camera: it follows nothing."""
        adventurer_scene.setup()
        adventurer_scene.player.lives = 1
        adventurer_scene._player_die()
        assert adventurer_scene.game_over_triggered
        assert adventurer_scene.camera.follow_target is None
        assert adventurer_scene.camera_target() is None

    def test_terrain_collision_snaps_with_the_scene_mode(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """Terrain edges are snapped as the engine draws them (FLOOR here), not with round()."""
        set_active_default_snap_mode(PixelSnapMode.FLOOR)
        segment_right = 300
        # A segment at 0.6 ends at 300 with FLOOR (300.6 floors to 300); round() gave 301
        adventurer_scene.ground_sprites[:] = [
            GroundSegment(
                world_x=0.6, segment_width=segment_right, groups=pygame.sprite.LayeredDirty()
            )
        ]
        adventurer_scene.wall_sprites[:] = []
        player = _drawn_player(adventurer_scene)
        player.world_y = float(GROUND_Y - 20)
        player.velocity_y = 50.0
        player.velocity_x = 200.0
        support_left, _ = adventurer_scene._player_support_span()
        player.world_x += segment_right - support_left

        adventurer_scene._resolve_player_ground_collision()

        assert not player.on_ground

    def test_wall_collision_snaps_with_the_scene_mode(
        self, adventurer_scene: BraveAdventurerSceneBase
    ):
        """A wall at 400.6 has its left face at 400 under FLOOR (round() put it at 401)."""
        set_active_default_snap_mode(PixelSnapMode.FLOOR)
        wall_x = 400.6
        adventurer_scene.wall_sprites[:] = [
            StoneWall(world_x=wall_x, wall_height=64, groups=pygame.sprite.LayeredDirty())
        ]
        adventurer_scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
        ]
        player = _drawn_player(adventurer_scene)
        offset_x, _ = collision_rect_offset(player)
        hitbox_width = _player_hitbox(adventurer_scene).width
        player.world_x = float(400 - hitbox_width - offset_x + 3)  # 3 px into the wall
        player.world_y = float(GROUND_Y - 47)
        player.velocity_x = 200.0

        adventurer_scene._resolve_player_wall_collision()

        assert _player_hitbox(adventurer_scene).right == 400


class TestPoseBeforeCollision:
    """The adventurer's pose (its hitbox) is final before collision runs: no one-frame wall lag.

    Both editions: Brave Adventurer draws its pose in dt_tick, Papyrus advances its animation
    frame there.

    Each frame runs as the engine runs it: scene logic (dt_tick), then input events, then
    the render phase (the sprite's update()). The hitbox is checked after logic (what
    collision used) and after the render phase (what is drawn and what the debug overlay
    shows).
    """

    WALL_X = 400.0
    WALL_HEIGHT = 64

    @pytest.fixture(params=GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def walled_game(
        self, request: pytest.FixtureRequest, mocker
    ) -> Generator[tuple[RunningGame, BraveAdventurerSceneBase]]:
        """Each edition's running game: one long ground segment, one real stone wall, no enemies.

        Yields:
            The running game and its scene.

        """
        with _running_adventurer(request.param) as (game, scene):
            wall = StoneWall(
                world_x=self.WALL_X,
                wall_height=self.WALL_HEIGHT,
                groups=pygame.sprite.LayeredDirty(),
            )
            scene.wall_sprites[:] = [wall]
            scene.ground_sprites[:] = [
                GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
            ]
            mocker.patch.object(scene, '_check_enemy_collisions')
            yield game, scene

    def _stand_flush_against_wall(self, game, scene, *, side, facing_right):
        """Stand the player on the ground with its hitbox flush against a side of the wall.

        Returns:
            The player.

        """
        player = scene.player
        player.world_x = self.WALL_X - 200.0
        game.settle(frames=30)  # settle onto the ground
        player.facing_right = facing_right
        player.dt_tick(0.0)
        player.update()
        offset_x, _ = collision_rect_offset(player)
        hitbox_width = get_sprite_collision_rect(player).width
        wall_left = round(self.WALL_X)
        wall_right = wall_left + STONE_WALL_WIDTH
        if side == 'left':
            player.world_x = float(wall_left - (offset_x + hitbox_width))
        else:
            player.world_x = float(wall_right - offset_x)
        game.settle(frames=1)
        hitbox = get_sprite_collision_rect(player)
        if side == 'left':
            assert hitbox.right == wall_left
        else:
            assert hitbox.left == wall_right
        assert player.on_ground
        return player

    def _hitbox_overlaps_the_wall(self, player):
        hitbox = get_sprite_collision_rect(player)
        wall_rect = pygame.Rect(
            round(self.WALL_X),
            GROUND_Y - self.WALL_HEIGHT,
            STONE_WALL_WIDTH,
            self.WALL_HEIGHT,
        )
        return hitbox.colliderect(wall_rect)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('side', ['left', 'right'])
    @pytest.mark.parametrize('facing_right', [True, False], ids=['facing_right', 'facing_left'])
    @pytest.mark.parametrize('move_key', [pygame.K_LEFT, pygame.K_RIGHT], ids=['left', 'right'])
    def test_turning_and_jumping_at_a_wall_never_puts_the_hitbox_in_it(
        self,
        walled_game: tuple[RunningGame, BraveAdventurerSceneBase],
        mocker,
        side,
        facing_right,
        move_key,
    ):
        game, scene = walled_game
        player = self._stand_flush_against_wall(game, scene, side=side, facing_right=facing_right)
        game.key_down(move_key)
        overlapping_frames = []
        on_ground_by_frame = []

        def after_logic():
            on_ground_by_frame.append(player.on_ground)
            if self._hitbox_overlaps_the_wall(player):
                overlapping_frames.append((len(on_ground_by_frame) - 1, 'collision'))

        look_after_each_logic(scene=scene, mocker=mocker, look=after_logic)
        for frame_number in range(20):
            if frame_number == 0:
                game.key_down(pygame.K_SPACE)
            else:
                game.settle(frames=1)
            if self._hitbox_overlaps_the_wall(player):
                overlapping_frames.append((frame_number, 'drawn'))
        # Jump pressed during frame 0's events: airborne from frame 1's logic on
        assert on_ground_by_frame[0]
        assert not on_ground_by_frame[1]
        assert overlapping_frames == []

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('walled_game', [BraveAdventurerScene], indirect=True)
    def test_dt_tick_draws_the_pose_collision_uses(
        self, walled_game: tuple[RunningGame, BraveAdventurerSceneBase], mocker
    ):
        """The image after dt_tick already shows this frame's facing; update() keeps it."""
        game, scene = walled_game
        player = self._stand_flush_against_wall(game, scene, side='left', facing_right=True)
        game.key_down(pygame.K_LEFT)
        bounds_after_logic = []
        look_after_each_logic(
            scene=scene,
            mocker=mocker,
            look=lambda: bounds_after_logic.append(player.image.get_bounding_rect()),
        )
        game.settle(frames=1)
        assert not player.facing_right
        assert player.image.get_bounding_rect() == bounds_after_logic[0]
        facing_left = player.image.copy()
        facing_left.fill((0, 0, 0, 0))
        draw_player(
            facing_left, player.state, facing_right=False, animation_timer=player.animation_timer
        )
        assert bounds_after_logic[0] == facing_left.get_bounding_rect()


class TestPitGapsMatchTheGround:
    """Pit gaps are drawn between the ground segments' drawn rects, so no seam can open."""

    def test_pit_edges_coincide_with_the_drawn_segments_at_a_half_pixel_camera(
        self, adventurer_scene: BraveAdventurerSceneBase, mocker
    ):
        """Camera at x.5: round(world - camera) and snap(world) - snap(camera) differ by 1 px.

        With the camera at 100.5, round(450 - 100.5) = 350 (half to even) while the engine
        draws the segment edge at 450 - 101 = 349.
        """
        scene = adventurer_scene
        sprite_group = pygame.sprite.LayeredDirty()
        left_segment = GroundSegment(world_x=0.0, segment_width=450, groups=sprite_group)
        right_segment = GroundSegment(world_x=550.0, segment_width=400, groups=sprite_group)
        scene.ground_sprites[:] = [left_segment, right_segment]
        scene.camera.world_x = 100.5
        position_world_sprites(sprites=sprite_group, camera=scene.camera, screen_size=(800, 480))
        draw_rect_spy = mocker.spy(pygame.draw, 'rect')

        scene._draw_pits(pygame.Surface((800, 480)))

        pit_fill_rect = draw_rect_spy.call_args_list[0].args[2]
        assert left_segment.rect.right == 349
        assert pit_fill_rect[0] == left_segment.rect.right
        assert pit_fill_rect[0] + pit_fill_rect[2] == right_segment.rect.left


def key_at(*, key: int, scancode: int) -> KeyEvent:
    """Return a key press reporting ``key`` at physical position ``scancode`` (another layout).

    Returns:
        The KEYDOWN event.

    """
    return KeyEvent(pygame.KEYDOWN, key=key, scancode=scancode, mod=0, unicode='')


class TestPositionalKeys:
    """Every control is a physical position, pause and quit included (both editions)."""

    @pytest.mark.parametrize(
        ('action', 'scancode', 'qwerty_key'),
        [
            ('move_right', pygame.KSCAN_RIGHT, pygame.K_RIGHT),
            ('move_left', pygame.KSCAN_LEFT, pygame.K_LEFT),
            ('jump', pygame.KSCAN_SPACE, pygame.K_SPACE),
            ('jump', pygame.KSCAN_UP, pygame.K_UP),
        ],
    )
    def test_a_positional_control_is_its_position(
        self, adventurer_scene: BraveAdventurerSceneBase, action, scancode, qwerty_key
    ):
        actions = adventurer_scene.actions
        assert actions.get_action(key_at(key=pygame.K_F13, scancode=scancode)) == action
        assert actions.get_action(key_at(key=qwerty_key, scancode=pygame.KSCAN_F13)) is None

    @pytest.mark.parametrize(
        ('action', 'scancode', 'qwerty_key'),
        [('pause', pygame.KSCAN_P, pygame.K_p), ('quit', pygame.KSCAN_Q, pygame.K_q)],
    )
    def test_pause_and_quit_are_positions_too(
        self, adventurer_scene: BraveAdventurerSceneBase, action, scancode, qwerty_key
    ):
        actions = adventurer_scene.actions
        assert actions.get_action(key_at(key=pygame.K_F13, scancode=scancode)) == action
        assert actions.get_action(key_at(key=qwerty_key, scancode=pygame.KSCAN_F13)) is None


class TestPausing:
    """The pause key pauses through the engine's Scene.pause (both editions)."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_the_pause_key_pauses_through_scene_pause(self, scene_class, mocker):
        """P pauses: the pause screen is active after the frame."""
        with _running_adventurer(scene_class) as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_p)
            pause.assert_called_once_with()
            assert isinstance(game.manager.active_scene, PauseScene)
            # The pause screen draws its first frame
            game.settle(frames=1)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_a_held_pause_key_pauses_once(self, scene_class, mocker):
        """P held for 4 seconds with SDL's key repeat on: one pause.

        A guard, not a test of ActionMap: the pause screen is active from P's press on, so P's
        repeats reach the pause screen, never the game's map. The test that can fail is
        ``test_p_held_through_the_resume_does_not_pause_again``.
        """
        with _running_adventurer(scene_class) as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.hold_key(pygame.K_p, frames=HELD_KEY_FRAMES)
            pause.assert_called_once_with()
            assert isinstance(game.manager.active_scene, PauseScene)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_p_held_through_the_resume_does_not_pause_again(self, scene_class, mocker):
        """P held, Space resumes, P's repeats then reach the game: no second pause.

        bugs/2026-12-19-a-held-key-repeats-its-action.md: a repeat named 'pause' as a press did,
        so the game paused again on P's first repeat after the resume.
        """
        with _running_adventurer(scene_class) as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_p)
            game.settle(frames=2)
            game.key_down(pygame.K_p)  # SDL's repeat of the held P, on the pause screen
            game.key_down(pygame.K_SPACE)
            game.key_up(pygame.K_SPACE)  # the pause screen resumes on Space's release
            assert game.manager.active_scene is scene
            for _ in range(3):
                game.key_down(pygame.K_p)  # P's repeats, now the game's
            game.key_up(pygame.K_p)
            game.settle(frames=2)
            pause.assert_called_once_with()
            assert game.manager.active_scene is scene

    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    @pytest.mark.draws_frames
    def test_escape_does_not_pause(self, scene_class, mocker):
        """Esc neither pauses nor quits: the pause screen quits on Esc (the owner, 2026-12-19).

        A player pressing Esc twice must not be paused, then quit. Esc's press and release each
        run a frame through the engine; Esc does nothing on the road.
        """
        with _running_adventurer(scene_class) as (game, scene):
            pause = mocker.spy(scene, 'pause')
            game.key_down(pygame.K_ESCAPE)
            game.key_up(pygame.K_ESCAPE)
            pause.assert_not_called()
            assert game.manager.active_scene is scene
            assert not game.manager.quit_requested


# --- Scene behaviour the golden replays never reach (both editions unless noted) ---

BACKGROUND_COLOR = (1, 2, 3)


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


@pytest.fixture(params=GAME_SCENE_CLASSES)
def real_scene(request: pytest.FixtureRequest) -> BraveAdventurerSceneBase:
    """Each game's scene with nothing replaced: real sounds, saves, rumble and respawn.

    Returns:
        The scene.

    """
    _start_display()
    return request.param(options={'input_mode': 'joystick'})


def _surface_bytes(surface):
    return pygame.image.tobytes(surface, 'RGBA')


def _filled_surface():
    surface = pygame.Surface(SCREEN_SIZE)
    surface.fill(BACKGROUND_COLOR)
    return surface


def _player_in_the_air(scene):
    player = _drawn_player(scene)
    player.on_ground = False
    player.velocity_y = 120.0
    return player


class TestSceneConstruction:
    """The scene uses a sprite group it is given, or makes its own."""

    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_a_given_group_holds_every_sprite(self, scene_class):
        _start_display()
        group = pygame.sprite.LayeredDirty()

        scene = scene_class(options={'input_mode': 'joystick'}, groups=group)

        assert scene.all_sprites is group
        assert scene.player in group
        assert all(enemy in group for enemy in scene.enemy_sprites)


class TestGameOverFreezesTheWorld:
    """After the last life, dt_tick moves nothing and a second death costs nothing."""

    def test_dt_tick_after_game_over_moves_nothing(self, real_scene: BraveAdventurerSceneBase):
        player = real_scene.player
        real_scene.game_over_triggered = True
        player.velocity_x = 200.0
        player.velocity_y = 300.0
        position = (player.world_x, player.world_y)

        real_scene.dt_tick(FRAME_SECONDS)

        assert (player.world_x, player.world_y) == position

    def test_dying_again_after_game_over_costs_no_life(self, real_scene: BraveAdventurerSceneBase):
        real_scene.game_over_triggered = True
        real_scene.player.lives = 0

        real_scene._player_die()

        assert real_scene.player.lives == 0


class TestFlatGroundWithoutSegments:
    """A level without ground segments stands the player on an endless flat floor."""

    def test_falling_player_lands_on_the_ground_line(self, real_scene: BraveAdventurerSceneBase):
        scene = real_scene
        scene.ground_sprites[:] = []
        player = _drawn_player(scene)
        player.world_y = float(GROUND_Y - 20)  # sunk into the floor, falling
        player.velocity_y = 50.0

        scene._resolve_player_ground_collision()

        assert player.on_ground
        assert player.velocity_y == 0.0
        if isinstance(scene, PapyrusBraveAdventurerScene):
            assert player.world_y == GROUND_Y - PAPYRUS_PLAYER_HEIGHT
        else:
            assert _player_hitbox(scene).bottom == GROUND_Y

    def test_rising_player_is_not_caught_by_the_ground_line(
        self, real_scene: BraveAdventurerSceneBase
    ):
        scene = real_scene
        scene.ground_sprites[:] = []
        player = _drawn_player(scene)
        player.world_y = float(GROUND_Y - 20)
        player.velocity_y = -50.0

        scene._resolve_player_ground_collision()

        assert not player.on_ground

    def test_no_pits_are_drawn(self, real_scene: BraveAdventurerSceneBase):
        real_scene.ground_sprites[:] = []
        surface = _filled_surface()
        before = _surface_bytes(surface)

        real_scene._draw_pits(surface)

        assert _surface_bytes(surface) == before

    def test_a_scarab_with_no_ground_rolls_on_the_pit_floor(
        self, real_scene: BraveAdventurerSceneBase
    ):
        scene = real_scene
        scene.ground_sprites[:] = []
        scene.wall_sprites[:] = []
        scarab = _make_scarab(scene)
        scarab.world_y = float(scene.screen_height)  # fallen past the pit floor
        scarab.velocity_y = 100.0
        scene.enemy_sprites[:] = [scarab]

        scene._resolve_enemy_terrain_collisions()

        assert scarab.on_ground
        assert scarab.velocity_y == 0.0
        assert get_sprite_collision_rect(scarab).bottom == scene.screen_height


class TestPitWalls:
    """In a pit, the next segment's edge is a wall the player cannot walk through."""

    PIT_LEFT = 300
    PIT_RIGHT = 400

    def test_walking_right_in_a_pit_stops_flush_with_the_far_edge(
        self, real_scene: BraveAdventurerSceneBase
    ):
        scene = real_scene
        scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=300, groups=pygame.sprite.LayeredDirty()),
            GroundSegment(
                world_x=float(self.PIT_RIGHT),
                segment_width=400,
                groups=pygame.sprite.LayeredDirty(),
            ),
        ]
        scene.wall_sprites[:] = []
        player = _drawn_player(scene)
        player.world_y = float(GROUND_Y + 10)  # down in the pit
        player.velocity_y = 0.0
        player.velocity_x = 200.0
        offset_x, _ = collision_rect_offset(player)
        hitbox_width = _player_hitbox(scene).width
        player.world_x = float(self.PIT_RIGHT - hitbox_width - offset_x + 3)  # 3 px into it

        scene._resolve_player_ground_collision()

        assert not player.on_ground
        assert _player_hitbox(scene).right == self.PIT_RIGHT

    def test_walking_left_in_a_pit_stops_flush_with_the_near_edge(
        self, real_scene: BraveAdventurerSceneBase
    ):
        scene = real_scene
        scene.ground_sprites[:] = [
            GroundSegment(
                world_x=0.0, segment_width=self.PIT_LEFT, groups=pygame.sprite.LayeredDirty()
            ),
            GroundSegment(
                world_x=float(self.PIT_RIGHT),
                segment_width=400,
                groups=pygame.sprite.LayeredDirty(),
            ),
        ]
        scene.wall_sprites[:] = []
        player = _drawn_player(scene)
        player.world_y = float(GROUND_Y + 10)  # down in the pit
        player.velocity_y = 0.0
        player.velocity_x = -200.0
        offset_x, _ = collision_rect_offset(player)
        player.world_x = float(self.PIT_LEFT - offset_x - 3)  # 3 px into the near edge

        scene._resolve_player_ground_collision()

        assert not player.on_ground
        assert _player_hitbox(scene).left == self.PIT_LEFT


class TestFallingIntoAPit:
    """Falling far enough below the screen costs a life, unless the player is respawning."""

    def _fall_below_the_screen(self, scene):
        scene.ground_sprites[:] = [
            GroundSegment(world_x=5000.0, segment_width=400, groups=pygame.sprite.LayeredDirty())
        ]
        scene.wall_sprites[:] = []
        scene.enemy_sprites[:] = []
        player = _drawn_player(scene)
        player.on_ground = False
        player.world_y = float(scene.screen_height + PIT_DEATH_THRESHOLD + 50)
        return player

    def test_falling_past_the_threshold_costs_a_life(self, real_scene: BraveAdventurerSceneBase):
        player = self._fall_below_the_screen(real_scene)
        lives_before = player.lives

        real_scene.dt_tick(FRAME_SECONDS)

        assert player.lives == lives_before - 1

    def test_a_respawning_player_below_the_screen_does_not_die_again(
        self, real_scene: BraveAdventurerSceneBase
    ):
        player = self._fall_below_the_screen(real_scene)
        player.is_respawning = True
        lives_before = player.lives

        real_scene.dt_tick(FRAME_SECONDS)

        assert player.lives == lives_before


class TestScarabsTurnAtWalls:
    """A scarab rolling into a stone wall stops flush with it and rolls back the other way."""

    WALL_X = 600.0

    @pytest.mark.parametrize('rolling_right', [True, False], ids=['rolling-right', 'rolling-left'])
    def test_a_scarab_stops_flush_with_the_wall_and_turns(
        self, real_scene: BraveAdventurerSceneBase, rolling_right
    ):
        scene = real_scene
        scene.ground_sprites[:] = [
            GroundSegment(world_x=0.0, segment_width=2000, groups=pygame.sprite.LayeredDirty())
        ]
        scene.wall_sprites[:] = [
            StoneWall(world_x=self.WALL_X, wall_height=64, groups=pygame.sprite.LayeredDirty())
        ]
        scarab = _make_scarab(scene)
        offset_x, _ = collision_rect_offset(scarab)
        width = get_sprite_collision_rect(scarab).width
        wall_right = self.WALL_X + STONE_WALL_WIDTH
        if rolling_right:
            scarab.world_x = self.WALL_X - width - offset_x + 3  # 3 px into the wall's left face
            scarab.roll_speed = abs(scarab.roll_speed)
        else:
            scarab.world_x = wall_right - offset_x - 3  # 3 px into its right face
            scarab.roll_speed = -abs(scarab.roll_speed)
        speed_before = scarab.roll_speed
        scene.enemy_sprites[:] = [scarab]

        scene._resolve_enemy_terrain_collisions()

        hitbox = get_sprite_collision_rect(scarab)
        if rolling_right:
            assert hitbox.right == self.WALL_X
        else:
            assert hitbox.left == wall_right
        assert scarab.roll_speed == -speed_before


class TestHighScores:
    """The last death saves the score to the game's real save files and shows the table."""

    @pytest.fixture
    def saving_scene(
        self, real_scene: BraveAdventurerSceneBase, tmp_path
    ) -> BraveAdventurerSceneBase:
        """The scene saving to a DiskSaveManager in tmp_path.

        Returns:
            The scene.

        """
        real_scene.saves = DiskSaveManager('brave-adventurer-test', save_dir=tmp_path)
        return real_scene

    def test_first_score_starts_the_table(self, saving_scene: BraveAdventurerSceneBase, tmp_path):
        saving_scene.player.score = 120
        saving_scene.player.lives = 1

        saving_scene._player_die()

        game_over_scene = saving_scene.next_scene
        assert isinstance(game_over_scene, GameOverScene)
        assert game_over_scene.final_score == 120
        assert game_over_scene.high_scores == [{'score': 120}]
        reread = DiskSaveManager('brave-adventurer-test', save_dir=tmp_path)
        assert reread.load('high_scores') == {'scores': [{'score': 120}]}

    def test_table_keeps_the_ten_best_in_descending_order(
        self, saving_scene: BraveAdventurerSceneBase, tmp_path
    ):
        saving_scene.saves.save(
            'high_scores', {'scores': [{'score': score} for score in range(100, 1100, 100)]}
        )
        saving_scene.player.score = 550

        high_scores = saving_scene._save_high_score()

        expected = [{'score': score} for score in (1000, 900, 800, 700, 600, 550, 500, 400)]
        expected += [{'score': 300}, {'score': 200}]
        assert high_scores == expected
        reread = DiskSaveManager('brave-adventurer-test', save_dir=tmp_path)
        assert reread.load('high_scores') == {'scores': expected}


class TestJumpInput:
    """Jump from the keyboard, a controller or a joystick: only from the ground, with a sound."""

    # Each jump source's input mode (the controller binds CONTROLLERBUTTON events)
    INPUT_MODES: ClassVar = {
        'keyboard': InputMode.JOYSTICK,
        'controller': InputMode.CONTROLLER,
        'joystick': InputMode.JOYSTICK,
    }

    @staticmethod
    def _press(game, source, *, button=pygame.CONTROLLER_BUTTON_A):
        """Press the jump source's button (Space on the keyboard) in a frame, held."""
        if source == 'keyboard':
            game.key_down(pygame.K_SPACE)
        else:
            input_mode = TestJumpInput.INPUT_MODES[source]
            game.run_frame(pad_button(input_mode=input_mode, button=button, pressed=True))

    @pytest.fixture(params=['keyboard', 'controller', 'joystick'])
    def jump_source(self, request: pytest.FixtureRequest) -> str:
        return request.param

    @pytest.fixture(params=GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def jump_game(
        self, request: pytest.FixtureRequest, jump_source: str, mocker
    ) -> Generator[tuple[RunningGame, BraveAdventurerSceneBase]]:
        """Each edition's running game, in the jump source's input mode, standing on the ground.

        Yields:
            The running game and its scene (its sounds a stand-in for the speakers).

        """
        input_mode = self.INPUT_MODES[jump_source]
        with _running_adventurer(request.param, input_mode=input_mode) as (game, scene):
            mocker.patch.object(scene, 'sounds')
            game.settle(frames=5)
            assert scene.player.on_ground
            assert scene.player.velocity_y == 0.0
            yield game, scene

    @pytest.mark.draws_frames
    def test_jump_from_the_ground_plays_the_jump_sound(
        self, jump_game: tuple[RunningGame, BraveAdventurerSceneBase], jump_source: str
    ):
        game, scene = jump_game
        player = scene.player

        self._press(game, jump_source)

        assert player.velocity_y < 0
        assert not player.on_ground
        recorded_mock(scene.sounds.jump.play).assert_called_once_with()

    @pytest.mark.draws_frames
    def test_jump_in_the_air_does_nothing(
        self, jump_game: tuple[RunningGame, BraveAdventurerSceneBase], jump_source: str
    ):
        game, scene = jump_game
        player = scene.player
        # Up in the air and falling, in a frame that passes no time: its logic (before the
        # press) leaves the fall as it is, so the press meets exactly this
        player.world_y -= 100.0
        player.on_ground = False
        player.velocity_y = 120.0
        game.manager.dt = 0.0

        self._press(game, jump_source)

        assert not player.on_ground
        assert player.velocity_y == 120.0
        recorded_mock(scene.sounds.jump.play).assert_not_called()

    @pytest.mark.draws_frames
    def test_an_unbound_button_does_nothing(
        self, jump_game: tuple[RunningGame, BraveAdventurerSceneBase], jump_source: str, mocker
    ):
        game, scene = jump_game
        player = scene.player
        if jump_source == 'keyboard':
            pressed = mocker.spy(scene, 'on_key_down_event')
            game.run_frame(
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_F13, scancode=pygame.KSCAN_F13, mod=0, unicode=''
                )
            )
        else:
            pressed_handler, _released_handler = pad_button_handlers(
                input_mode=self.INPUT_MODES[jump_source]
            )
            pressed = mocker.spy(scene, pressed_handler)
            self._press(game, jump_source, button=pygame.CONTROLLER_BUTTON_X)

        assert pressed.call_count == 1
        assert player.on_ground
        assert player.velocity_y == 0.0
        assert game.manager.active_scene is scene
        assert scene.next_scene is None
        # No quit either (the scene manager's flag: Scene has none, BUGS.md #203)
        assert not game.manager.quit_requested
        recorded_mock(scene.sounds.jump.play).assert_not_called()


class TestHeldJumpKey:
    """A held jump key jumps once (both editions)."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('with_repeats', [True, False], ids=['repeats', 'no repeats'])
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_a_held_jump_key_jumps_once(self, scene_class, with_repeats, mocker):
        """Up held for 4 seconds jumps once, with SDL's key repeat on or off.

        bugs/2026-12-19-a-held-key-repeats-its-action.md: each repeat was a new jump, so a held
        Up took off again on every landing (5 takeoffs in 240 frames in the classic edition).
        The adventurer lands during the hold, so a repeat could jump again.
        """
        with _running_adventurer(scene_class) as (game, scene):
            mocker.patch.object(scene, 'sounds')
            game.settle(frames=60)  # onto the ground
            player = scene.player
            assert player.on_ground
            takeoffs: list[int] = []
            landings: list[int] = []
            was_on_ground = player.on_ground

            def note_takeoffs_and_landings(frame: int) -> None:
                nonlocal was_on_ground
                if was_on_ground and not player.on_ground:
                    takeoffs.append(frame)
                if not was_on_ground and player.on_ground:
                    landings.append(frame)
                was_on_ground = player.on_ground

            game.hold_key(
                pygame.K_UP,
                frames=HELD_KEY_FRAMES,
                with_repeats=with_repeats,
                after_each_frame=note_takeoffs_and_landings,
            )
            assert takeoffs == [0]
            assert landings, 'the adventurer never landed during the hold'


class TestQuitKey:
    """Q (by position) ends the run."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'scene_class',
        [BraveAdventurerScene, PapyrusBraveAdventurerScene],
        ids=['brave_adventurer', 'brave_adventurer_papyrus'],
    )
    def test_quit_position_ends_the_run(self, scene_class):
        """Through the engine's frame loop (next_scene = None never ended it)."""
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            post_input_event(press(pygame.K_q))
            post_input_event(release(pygame.K_q))
            for _ in range(3):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert manager.quit_requested

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'scene_class',
        [BraveAdventurerScene, PapyrusBraveAdventurerScene],
        ids=['brave_adventurer', 'brave_adventurer_papyrus'],
    )
    def test_a_held_quit_position_asks_to_quit_once(self, scene_class, mocker):
        """Q held, with key repeat on: one QUIT for its press, none for SDL's repeats of it.

        A repeat is a press of a key already down, each here in a frame of its own; a QUIT posted
        reaches the scene manager a frame later
        (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
        """
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            quit_events = mocker.spy(manager, 'on_quit_event')
            for event in (press(pygame.K_q), press(pygame.K_q), press(pygame.K_q), None):
                if event is not None:
                    post_input_event(event)
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert quit_events.call_count == 1


class TestButtonsAndAxesHoldMovement:
    """A D-pad button held moves the player until released; joystick axes move nothing."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_holding_the_dpad_walks_right_until_released(self, scene_class):
        dpad_right = pygame.CONTROLLER_BUTTON_DPAD_RIGHT
        with _running_adventurer(scene_class) as (game, scene):
            player = scene.player
            start_x = player.world_x
            game.run_frame(
                pad_button(input_mode=InputMode.JOYSTICK, button=dpad_right, pressed=True)
            )
            game.settle(frames=10)
            assert scene.actions.is_held('move_right')
            assert player.world_x > start_x

            game.run_frame(
                pad_button(input_mode=InputMode.JOYSTICK, button=dpad_right, pressed=False)
            )

            assert not scene.actions.is_held('move_right')

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_releasing_a_controller_dpad_button_stops_holding(self, scene_class):
        dpad_right = pygame.CONTROLLER_BUTTON_DPAD_RIGHT
        with _running_adventurer(scene_class, input_mode=InputMode.CONTROLLER) as (game, scene):
            game.run_frame(
                pad_button(input_mode=InputMode.CONTROLLER, button=dpad_right, pressed=True)
            )
            assert scene.actions.is_held('move_right')

            game.run_frame(
                pad_button(input_mode=InputMode.CONTROLLER, button=dpad_right, pressed=False)
            )

            assert not scene.actions.is_held('move_right')

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_a_joystick_axis_moves_nothing(self, scene_class, mocker):
        """No action is bound to an axis: tilting the stick holds no action."""
        with _running_adventurer(scene_class) as (game, scene):
            tilted = mocker.spy(scene, 'on_joy_axis_motion_event')
            game.run_frame(
                pygame.event.Event(
                    pygame.JOYAXISMOTION,
                    joy=STAND_IN_PAD.instance_id,
                    instance_id=STAND_IN_PAD.instance_id,
                    axis=0,
                    value=1.0,
                )
            )

            assert tilted.call_count == 1
            for action in ('move_right', 'move_left', 'jump'):
                assert not scene.actions.is_held(action)


class TestHud:
    """The score and lives are sprites in the scene's group, drawn on top of everything."""

    def test_before_setup_the_scene_has_no_hud_labels(self, real_scene: BraveAdventurerSceneBase):
        assert real_scene.score_label is None
        assert real_scene.lives_label is None
        assert not [sprite for sprite in real_scene.all_sprites if isinstance(sprite, HudLabel)]

    def test_both_editions_declare_tiny5_and_vera(self, real_scene: BraveAdventurerSceneBase):
        """The game's font goes through the font path: declared, so cached, pinned and credited.

        Its fallback (Press Start 2P, from the pixel role's chain) is not declared: never required.
        """
        assert type(real_scene).FONTS == ('tiny5-regular', 'vera')

    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES)
    def test_a_scene_built_with_no_engine_draws_tiny5(self, scene_class):
        """The game names its catalog to the font lookup, so no running engine is needed.

        A tool or a test that builds a scene on its own (a screenshot, a thumbnail) draws the
        game's face, not pygame's default font for an unknown system font.
        """
        _start_display()
        assert current_context().value(slot=CURRENT_ENGINE_SLOT).engine is None
        scene = scene_class(options={'input_mode': 'joystick'})
        scene.setup()

        labels = [sprite for sprite in scene.all_sprites if isinstance(sprite, HudLabel)]
        assert labels
        for label in labels:
            assert (label.style.font.font.name, label.style.font.point_size) == ('Tiny5', 16)

    def test_every_label_is_in_tiny5_at_16(self, real_scene: BraveAdventurerSceneBase):
        """The declared pixel face, at a multiple of its 8-pixel grid (the owner, 2026-12-07).

        A face drawn from a font file measures the same on every platform (PR #328: pygame's
        default font laid out a pixel narrower on Windows).
        """
        real_scene.setup()
        labels = [sprite for sprite in real_scene.all_sprites if isinstance(sprite, HudLabel)]
        assert labels
        for label in labels:
            font = label.style.font
            # The game's font, scaled by --font-size too (relative): one cached TextFont
            assert font is game_font(size=16)
            assert (font.font.name, font.point_size) == ('Tiny5', 16)
            assert font.point_size % 8 == 0

    @pytest.mark.parametrize(
        ('score', 'lives'), [(0, 3), (999_999, 99)], ids=['start', 'longest-likely']
    )
    def test_the_labels_fit_on_the_screen_and_never_meet(
        self, real_scene: BraveAdventurerSceneBase, score, lives
    ):
        """Invariant: whatever the face measures, the labels stay whole and apart."""
        real_scene.setup()
        real_scene.player.score = score
        real_scene.player.lives = lives
        real_scene.render(_filled_surface())
        assert real_scene.score_label is not None
        assert real_scene.lives_label is not None
        screen_rect = pygame.Rect((0, 0), SCREEN_SIZE)
        score_rects = [sprite.rect for sprite in real_scene.score_label.sprites_in_draw_order]
        lives_rects = [sprite.rect for sprite in real_scene.lives_label.sprites_in_draw_order]
        for rect in (*score_rects, *lives_rects):
            assert screen_rect.contains(rect), rect
        assert (
            not score_rects[0]
            .unionall(score_rects)
            .colliderect(lives_rects[0].unionall(lives_rects))
        )

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES)
    def test_the_screen_shows_the_hud_in_tiny5(self, scene_class):
        """By screen pixels after idle frames: each label is Tiny5's own render at 16.

        Each label measures what Tiny5 at 16 measures for its text, and every white pixel of the
        HUD's band lies on a label, so nothing is clipped or misplaced.
        """
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, scene_class)
            for _ in range(IDLE_FRAMES):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            screen = required(pygame.display.get_surface(), what='the display')
            assert scene.score_label is not None
            assert scene.lives_label is not None
            labels = (scene.score_label, scene.lives_label)
            band = pygame.Rect(0, 0, SCREEN_SIZE[0], max(label.rect.bottom for label in labels))
            white_pixels = {
                (x, y)
                for y in range(band.top, band.bottom)
                for x in range(band.left, band.right)
                if screen.get_at((x, y))[:3] == HUD_TEXT_COLOR
            }
            assert white_pixels
            for label in labels:
                drawn = render_line(font=game_font(size=16), text=label.text, color=HUD_TEXT_COLOR)
                assert label.rect.size == drawn.get_size()
                on_label = {pixel for pixel in white_pixels if label.rect.collidepoint(pixel)}
                assert on_label, label.text
                white_pixels -= on_label
            assert not white_pixels

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_the_labels_follow_the_font_system(
        self, real_scene: BraveAdventurerSceneBase, font_system
    ):
        """Gap: every engine text site drew with pygame.font whatever --font-system said."""
        FontManager.set_font_system(font_system=font_system)
        real_scene.setup()
        labels = [sprite for sprite in real_scene.all_sprites if isinstance(sprite, HudLabel)]
        assert labels
        for label in labels:
            assert label.style.font.is_freetype is (font_system == 'freetype')
            assert label.image.get_bounding_rect().width > 0

    def test_after_setup_the_labels_show_the_score_and_lives_on_the_top_layer(
        self, real_scene: BraveAdventurerSceneBase
    ):
        real_scene.setup()
        score, lives = real_scene.score_label, real_scene.lives_label
        assert score is not None
        assert lives is not None
        assert (score.text, lives.text) == (
            f'Score: {real_scene.player.score}',
            f'Lives: {real_scene.player.lives}',
        )
        labels = [sprite for sprite in real_scene.all_sprites if isinstance(sprite, HudLabel)]
        assert labels == [score.shadow, score, lives.shadow, lives]
        assert {real_scene.all_sprites.get_layer_of_sprite(label) for label in labels} == {
            LAYER_HUD
        }
        assert real_scene.all_sprites.get_top_layer() == LAYER_HUD

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES)
    def test_pausing_and_unpausing_keeps_one_set_of_labels(self, scene_class):
        """A second set of labels would draw the HUD twice (it once did, on resuming)."""
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, scene_class)
            manager.dt = FRAME_SECONDS
            manager.run_frame()
            labels = [s for s in scene.all_sprites if isinstance(s, HudLabel)]
            assert labels
            scene.pause()
            for _ in range(2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert isinstance(manager.active_scene, PauseScene)
            scene.unpause()
            manager.dt = FRAME_SECONDS
            manager.run_frame()
            assert manager.active_scene is scene
            assert [s for s in scene.all_sprites if isinstance(s, HudLabel)] == labels

    def test_each_frame_shows_that_frames_score_and_lives(
        self, real_scene: BraveAdventurerSceneBase
    ):
        real_scene.setup()
        real_scene.player.score = 1250
        real_scene.player.lives = 1
        real_scene.render(_filled_surface())
        assert real_scene.score_label is not None
        assert real_scene.lives_label is not None
        assert real_scene.score_label.text == 'Score: 1250'
        assert real_scene.lives_label.text == 'Lives: 1'

    def test_the_player_drawn_after_the_sprites_never_covers_the_hud(
        self, real_scene: BraveAdventurerSceneBase, mocker
    ):
        """The post-draw pass (pits, enemies in a pit, the player) leaves the labels' pixels alone.

        No recording reaches it (Task 0: the player never rose above y=250 and no pit was drawn
        in any of Brave's four), so this places the player over the score label: the label's
        pixels after the group drew it must be its pixels in the finished frame.
        """
        real_scene.setup()
        score = real_scene.score_label
        assert score is not None
        labels = (required(score.shadow, what="the score label's shadow"), score)
        # A solid player, centred on the label (the classic player's pose is drawn in dt_tick,
        # so before the first tick its image is blank)
        player = real_scene.player
        player.image = pygame.Surface(player.rect.size)
        player.image.fill((255, 0, 0))
        player.rect.center = score.rect.center
        surface = _filled_surface()
        after_the_group: list[bytes] = []
        draw_the_group = real_scene.all_sprites.draw

        def draw_and_keep_the_labels(screen):
            dirty_rects = draw_the_group(screen)
            after_the_group.extend(
                pygame.image.tobytes(screen.subsurface(label.rect), 'RGB') for label in labels
            )
            return dirty_rects

        mocker.patch.object(real_scene.all_sprites, 'draw', side_effect=draw_and_keep_the_labels)
        real_scene.render(surface)
        assert after_the_group == [
            pygame.image.tobytes(surface.subsurface(label.rect), 'RGB') for label in labels
        ]

    def test_pits_lie_below_the_hud(self, real_scene: BraveAdventurerSceneBase):
        """A pit runs from the ground down, so the pit fill can never reach the labels."""
        real_scene.setup()
        sprite_group = pygame.sprite.LayeredDirty()
        left_segment = GroundSegment(world_x=0.0, segment_width=300, groups=sprite_group)
        right_segment = GroundSegment(world_x=500.0, segment_width=400, groups=sprite_group)
        real_scene.ground_sprites[:] = [left_segment, right_segment]
        position_world_sprites(
            sprites=sprite_group, camera=real_scene.camera, screen_size=SCREEN_SIZE
        )
        [pit] = real_scene._pit_rects()
        assert real_scene.score_label is not None
        assert pit.top == GROUND_Y
        assert (
            pit.top
            > required(real_scene.score_label.shadow, what="the score label's shadow").rect.bottom
        )


def _opaque_pixels_of(*, surface, color, offset=(0, 0)):
    """Return where a surface shows exactly a color, fully opaque, moved by ``offset``.

    Returns:
        The (x, y) of each such pixel.

    """
    width, height = surface.get_size()
    return {
        (x + offset[0], y + offset[1])
        for y in range(height)
        for x in range(width)
        if tuple(surface.get_at((x, y))) == (*color, 255)
    }


def _run_idle_frames(manager):
    for _ in range(IDLE_FRAMES):
        manager.dt = FRAME_SECONDS
        manager.run_frame()


def _run_frame_with(manager, *posted):
    for event in posted:
        post_input_event(event)
    manager.dt = FRAME_SECONDS
    manager.run_frame()


class TestPausingAsTheGameEnds:
    """The pause key (P) in the frame of the last death: the game over follows the pause.

    bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES)
    def test_the_game_over_screen_follows_the_resume(self, scene_class):
        """It once froze on "Lives: 0", and only quitting got the player out."""
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            _run_idle_frames(manager)
            scene = manager.active_scene
            assert isinstance(scene, scene_class)
            # The last life, at the bottom of a pit: the next frame's logic ends the game
            scene.player.lives = 1
            ground = sorted(scene.ground_sprites, key=lambda segment: segment.world_x)
            pit_left = next(
                segment.world_x + segment.segment_width
                for segment, following in itertools.pairwise(ground)
                if following.world_x > segment.world_x + segment.segment_width
            )
            scene.player.world_x = pit_left + 10
            scene.player.on_ground = False
            scene.player.world_y = scene.screen_height + PIT_DEATH_THRESHOLD + 100

            _run_frame_with(manager, press(pygame.K_p), release(pygame.K_p))

            assert scene.game_over_triggered
            assert isinstance(manager.active_scene, PauseScene)
            _run_idle_frames(manager)
            _run_frame_with(manager, press(pygame.K_SPACE))
            _run_frame_with(manager, release(pygame.K_SPACE))
            game_over = manager.active_scene
            assert isinstance(game_over, GameOverScene)
            assert game_over.high_scores == [{'score': game_over.final_score}]
            _run_idle_frames(manager)
            assert manager.active_scene is game_over
            _run_frame_with(manager, press(pygame.K_SPACE))
            _run_frame_with(manager, release(pygame.K_SPACE))
            restarted = manager.active_scene
            assert type(restarted) is scene_class
            assert restarted is not scene
            _run_idle_frames(manager)


class TestTheEngineScreens:
    """The engine's pause and game-over screens draw in the game's face (the owner, 2026-12-07)."""

    def test_both_editions_name_tiny5_as_their_screen_font(
        self, real_scene: BraveAdventurerSceneBase
    ):
        assert type(real_scene).SCREEN_FONT == 'tiny5-regular'

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES)
    def test_the_pause_screen_shows_paused_in_tiny5(self, scene_class):
        """By screen pixels: PAUSED at 48 (45 to the grid's nearest multiple), centered, whole."""
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            _run_idle_frames(manager)
            scene = manager.active_scene
            assert isinstance(scene, scene_class)
            scene.pause()
            _run_idle_frames(manager)
            assert isinstance(manager.active_scene, PauseScene)
            screen = required(pygame.display.get_surface(), what='the display')
            message = render_line(font=game_font(size=48), text='PAUSED', color=(255, 255, 255))
            rect = message.get_rect(center=(SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2))

            ink = _opaque_pixels_of(surface=message, color=(255, 255, 255), offset=rect.topleft)
            on_screen = _opaque_pixels_of(surface=screen, color=(255, 255, 255))

            assert ink
            assert on_screen == ink

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES)
    def test_the_game_over_screen_draws_every_line_in_tiny5(self, scene_class):
        """Each line is the face's own render at a multiple of 8, on screen, whole and apart.

        The screen's sizes (30, 19, 17, 14, 14) round to the grid's nearest multiple, ties up:
        32 and 16. Rounded down, the last two lines were 8 (capitals 5 pixels tall: unreadable).
        """
        with golden_game(scene_class=scene_class, random_seed=1) as manager:
            _run_idle_frames(manager)
            scene = manager.active_scene
            assert isinstance(scene, scene_class)
            scene.player.lives = 1
            scene._player_die()
            _run_idle_frames(manager)
            game_over = manager.active_scene
            assert isinstance(game_over, GameOverScene)
            screen = required(pygame.display.get_surface(), what='the display')
            score = game_over.final_score
            lines = [s for s in game_over.all_sprites if isinstance(s, CenteredLineSprite)]
            expected = [
                ('GAME OVER', (255, 0, 0), 32),
                (f'Score: {score}', (255, 255, 100), 16),
                ('HIGH SCORES', (200, 200, 200), 16),
                (f'1. {score}', (180, 180, 180), 16),
                ('Press SPACE or START to restart, ESC or BACK to quit', (255, 255, 255), 16),
            ]
            assert len(lines) == len(expected)
            screen_rect = screen.get_rect()
            for index, (line, (text, color, size)) in enumerate(zip(lines, expected, strict=True)):
                drawn = render_line(font=game_font(size=size), text=text, color=color)
                assert pygame.image.tobytes(line.image, 'RGBA') == pygame.image.tobytes(
                    drawn, 'RGBA'
                ), text
                assert screen_rect.contains(line.rect), text
                assert line.rect.collidelist([other.rect for other in lines[index + 1 :]]) == -1
                ink = _opaque_pixels_of(surface=drawn, color=color, offset=line.rect.topleft)
                on_screen = _opaque_pixels_of(
                    surface=screen.subsurface(line.rect), color=color, offset=line.rect.topleft
                )
                assert on_screen == ink, text


class TestMain:
    """Each game's console script entry point runs the real engine (here a headless replay).

    main() runs with its module's GameEngine replaced by GoldenTraceEngine: the real engine
    opening a plain window, since SDL's dummy video driver warns "no fast renderer available"
    for GameEngine's SCALED window, an error under pytest's filterwarnings.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('golden_name', 'game_module'),
        [('golden-classic', brave_adventurer_game), ('golden-papyrus', papyrus_game)],
    )
    def test_main_replays_the_golden_recording(self, mocker, golden_name, game_module):
        mocker.patch.object(game_module, 'GameEngine', GoldenTraceEngine)
        # GameEngine._shutdown quits pygame; later tests on this worker still need it
        mocker.patch('pygame.quit')
        mocker.patch('pygame.display.quit')
        # --headless sets the SDL driver variables; the test's own values come back afterwards
        mocker.patch.dict(os.environ)
        recording = REPLAY_FIXTURES_DIRECTORY / f'{golden_name}.jsonl.gz'
        SceneManager._reset()  # the engine starts from a fresh scene manager, as a process does
        try:
            with (
                command_line([
                    '--log-level',
                    'warning',
                    '--replay-trace',
                    str(recording),
                    '--headless',
                ]),
                pytest.raises(SystemExit) as exit_info,
            ):
                game_module.main()
        finally:
            pygame.event.clear()
            SceneManager._reset()

        assert exit_info.value.code == ExitCode.SUCCESS


class TestLevelManagers:
    """Both editions build the same level data; an enemy type neither knows is left out."""

    @pytest.mark.parametrize(
        ('manager_class', 'scarab_class'),
        [(ClassicLevelManager, Scarab), (PapyrusLevelManager, PapyrusScarab)],
        ids=['ClassicLevelManager', 'PapyrusLevelManager'],
    )
    def test_unknown_enemy_type_is_skipped(self, manager_class, scarab_class):
        _start_display()
        screen = ScreenData(
            ground_segments=[(0, 800)],
            enemies=[('sphinx', 100, {}), ('scarab', 300, {})],
        )

        manager = manager_class(level_data=[screen], groups=pygame.sprite.LayeredDirty())

        assert [type(enemy) for enemy in manager.enemy_sprites] == [scarab_class]

    def test_level_width_spans_every_screen(self):
        _start_display()
        manager = ClassicLevelManager(level_data=LEVEL_1, groups=pygame.sprite.LayeredDirty())

        last_segment = max(manager.ground_sprites, key=lambda segment: segment.world_x)

        assert manager.level_width == len(LEVEL_1) * SCREEN_WIDTH
        assert last_segment.world_x + last_segment.segment_width == manager.level_width


class TestPlayerJump:
    """A player in the air cannot jump again (both editions)."""

    def test_jump_in_the_air_keeps_the_fall(self, real_scene: BraveAdventurerSceneBase):
        player = _player_in_the_air(real_scene)

        player.jump()

        assert player.velocity_y == 120.0
        assert not player.on_ground


class TestCollectibleBonusIsKept:
    """A gold scarab's bonus stays in the score: score = distance score + bonus points (#204)."""

    def test_collecting_a_gold_scarab_adds_its_bonus_to_the_distance_score(
        self, real_scene: BraveAdventurerSceneBase
    ):
        player = real_scene.player
        collectible = next(iter(real_scene.collectible_sprites))
        collectible.world_x = player.world_x
        collectible.base_world_y = player.world_y + 10.0

        real_scene.dt_tick(FRAME_SECONDS)

        assert collectible not in real_scene.collectible_sprites
        assert player.bonus_points == COLLECTIBLE_SCORE_BONUS
        distance_score = round(player.max_distance / DISTANCE_SCORE_DIVISOR)
        assert player.score == distance_score + COLLECTIBLE_SCORE_BONUS

    def test_the_bonus_survives_later_frames(self, real_scene: BraveAdventurerSceneBase):
        real_scene._on_player_collect(real_scene.player, next(iter(real_scene.collectible_sprites)))

        for _ in range(3):
            real_scene.dt_tick(FRAME_SECONDS)

        distance_score = round(real_scene.player.max_distance / DISTANCE_SCORE_DIVISOR)
        assert real_scene.player.score == distance_score + COLLECTIBLE_SCORE_BONUS


class TestRespawnStopsWalking:
    """Respawning clears the walk target, so the fading player stands still (#206)."""

    def test_a_player_walking_when_it_dies_does_not_walk_on_while_it_fades(
        self, real_scene: BraveAdventurerSceneBase
    ):
        player = real_scene.player
        # Walking right as it dies: movement input is skipped while respawning, so the walk
        # target stays whatever it was
        player.move_right()

        real_scene._respawn_player()
        position_at_death = player.world_x
        # The fade out lasts 0.2 s: stay inside it (before the player is repositioned)
        for _ in range(6):
            real_scene.dt_tick(FRAME_SECONDS)

        assert player.is_respawning
        assert player.world_x == pytest.approx(position_at_death)


class TestRespawnNearTheStart:
    """A death within RESPAWN_OFFSET of the start respawns at x 0.0, a float like every x (#230)."""

    def test_the_clamped_respawn_position_is_a_float(self, real_scene: BraveAdventurerSceneBase):
        player = real_scene.player
        player.world_x = 50.0

        real_scene._respawn_player()
        # Past the 0.2 s fade out, where the player is repositioned
        for _ in range(30):
            real_scene.dt_tick(FRAME_SECONDS)

        assert not player.is_respawning
        assert player.world_x == 0.0
        assert type(player.world_x) is float


class TestScarabInAPitIsDrawn:
    """A scarab that rolled into a pit is drawn over the pit fill, as the player is (#209.5)."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('scene_class', 'scarab_class'),
        [(BraveAdventurerScene, Scarab), (PapyrusBraveAdventurerScene, PapyrusScarab)],
    )
    def test_a_scarab_on_the_pit_floor_is_visible(self, scene_class, scarab_class):
        _start_display()
        # The pit floor is the display's bottom: the game's own 800x480 display, which the
        # scene is rendered to (and presented, as a frame)
        screen = set_display_mode(size=SCREEN_SIZE)
        scene = scene_class(options={'input_mode': 'joystick'})
        scarab = next(enemy for enemy in scene.enemy_sprites if isinstance(enemy, scarab_class))
        # Screen 4's pit runs from world x 3550 to 3650
        scarab.world_x = 3590.0
        scarab.roll_speed = 0.0
        for _ in range(60):
            scarab.dt_tick(FRAME_SECONDS)
            scene._resolve_enemy_terrain_collisions()
        scene.camera.world_x = 3300.0
        position_world_sprites(
            sprites=scene.all_sprites, camera=scene.camera, screen_size=(800, 480)
        )
        scene.all_sprites.update()

        scene.render(screen)

        assert scarab.visible
        assert scarab.rect.top > GROUND_Y  # in the pit, below the ground line
        pit_colors = {PIT_WALL_COLOR, PIT_FLOOR_COLOR, PIT_EDGE_COLOR, PIT_WALL_SHADOW}
        scarab_pixels = {
            tuple(screen.get_at((x, y)))[:3]
            for x in range(scarab.rect.left, scarab.rect.right)
            for y in range(scarab.rect.top, min(scarab.rect.bottom, SCREEN_SIZE[1]))
        }
        assert scarab_pixels - pit_colors


class TestRunningOffALedgeFalls:
    """Running off a ledge shows the falling pose in both editions (#209.7)."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_running_on_the_ground_stays_running(self, scene_class):
        with _running_adventurer(scene_class) as (game, scene):
            game.key_down(pygame.K_RIGHT)

            game.settle(frames=30)

            assert scene.player.state_machine.current_state == 'running'


class TestBraveVersionFlag:
    """-v/--version prints the edition's name and version and exits (BUGS.md #178 item 25)."""

    @pytest.mark.parametrize(
        ('game_module', 'expected_output'),
        [
            (brave_adventurer_game, 'Brave Adventurer 1.0\n'),
            (papyrus_game, 'Brave Adventurer: Papyrus Edition 1.0\n'),
        ],
    )
    @pytest.mark.parametrize('version_flag', ['-v', '--version'])
    def test_version_flag_prints_the_version_and_exits(
        self, mocker, capsys, game_module, expected_output, version_flag
    ):
        mocker.patch.object(game_module, 'GameEngine', GoldenTraceEngine)
        # A game that ignored the flag would run its loop here; the flag must exit before start()
        start = mocker.patch.object(GoldenTraceEngine, 'start')
        with command_line([version_flag]), pytest.raises(SystemExit) as exit_info:
            game_module.main()

        assert exit_info.value.code == ExitCode.SUCCESS
        assert capsys.readouterr().out == expected_output
        start.assert_not_called()


@pytest.mark.draws_frames
@pytest.mark.parametrize('scene_class', [BraveAdventurerScene, PapyrusBraveAdventurerScene])
def test_p_pauses_and_one_escape_asks_to_quit_once(mocker, scene_class):
    """P pauses and asks for no quit; on the pause screen, one Esc asks to quit once.

    The game pauses on P, never Esc (the owner, 2026-12-19). Each half of each press counts
    (``RunningGame.quits_asked_for_by``): the pause screen quits on Esc's press and keeps its
    release (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with _running_adventurer(scene_class) as (game, _scene):
        releases = mocker.spy(PauseScene, 'on_key_up_event')

        assert game.quits_asked_for_by(pygame.K_p) == (0, 0)
        # P's release arrived, on the pause screen its press brought up
        assert releases.call_count == 1
        assert isinstance(game.manager.active_scene, PauseScene)

        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (1, 0)


class TestSpritesWithoutEngineHooks:
    """A scene's group may hold sprites the game did not make: its tick asks each one first.

    bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md: the scene's logic called
    ``dt_tick`` on every sprite of ``all_sprites``, so a replay's ghost added as its docstring
    says, or a plain pygame sprite, ended the game at the next frame.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_a_ghost_and_a_plain_pygame_sprite_in_the_scene_play_along(self, scene_class):
        """The frames run on, the ghost follows the scene's game time, the plain sprite stays."""
        with _running_adventurer(scene_class) as (game, scene):
            sprites = add_sprites_without_engine_hooks(scene=scene)
            game_time_before = scene.game_time

            game.settle(frames=3)

            assert scene.game_time >= game_time_before + GHOST_SECOND_SAMPLE_SECONDS
            assert isinstance(game.manager.active_scene, scene_class)
            assert sprites.ghost.alive()
            assert sprites.ghost.world_x == GHOST_SECOND_SAMPLE_WORLD_X
            ghost_rect = required(sprites.ghost.rect, what="the ghost's rect")
            assert ghost_rect.size == (FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE)
            assert sprites.plain in scene.all_sprites
            plain_rect = required(sprites.plain.rect, what="the plain sprite's rect")
            assert plain_rect.topleft == (FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_a_sprite_removed_by_an_earlier_sprites_tick_gets_no_tick_that_frame(self, scene_class):
        """The first sprite's tick removes the second: the second is not ticked that frame."""
        with _running_adventurer(scene_class) as (game, scene):
            pair = add_a_remover_and_its_victim(scene=scene)

            game.settle(frames=2)

            assert pair.remover.ticks >= 1
            assert pair.victim.ticks == 0
            assert not pair.victim.alive()


def _reference_resolve_enemy_terrain_collisions(scene):
    """The scarab-terrain pass as it was before the nearby-terrain change (the oracle).

    Every scarab checks every ground segment and every wall, asking each one's snapped left edge
    every time (bugs/2026-12-28-brave-enemies-check-only-nearby-terrain.md).
    """
    scarab_class = scene._scarab_class()
    for enemy in scene.enemy_sprites:
        if not isinstance(enemy, scarab_class):
            continue
        scarab_rect = get_sprite_collision_rect(enemy)
        _, scarab_offset_y = collision_rect_offset(enemy)
        scarab_feet = scarab_offset_y + scarab_rect.height
        scarab_bottom = enemy.world_y + scarab_feet
        landed = False
        if scene.ground_sprites:
            scarab_center_x = get_sprite_collision_rect(enemy).centerx
            for ground_segment in scene.ground_sprites:
                segment_left = scene._snapped_terrain_left(ground_segment)
                segment_right = segment_left + ground_segment.segment_width
                over_segment = scarab_center_x >= segment_left and scarab_center_x < segment_right
                if over_segment and scarab_bottom >= GROUND_Y and enemy.velocity_y >= 0:
                    enemy.world_y = float(GROUND_Y - scarab_feet)
                    enemy.velocity_y = 0.0
                    enemy.on_ground = True
                    landed = True
                    break
        pit_floor_y = scene.screen_height - scarab_feet
        if not landed and scarab_bottom >= scene.screen_height:
            enemy.world_y = float(pit_floor_y)
            enemy.velocity_y = 0.0
            enemy.on_ground = True
        for wall in scene.wall_sprites:
            wall_left = scene._snapped_terrain_left(wall)
            wall_right = wall_left + STONE_WALL_WIDTH
            scarab_rect = get_sprite_collision_rect(enemy)
            scarab_offset_x, _ = collision_rect_offset(enemy)
            if scarab_rect.right > wall_left and scarab_rect.left < wall_right:
                if enemy.roll_speed < 0:
                    enemy.world_x = world_x_flush_right_of(
                        solid_right=wall_right, collision_offset_x=scarab_offset_x
                    )
                else:
                    enemy.world_x = world_x_flush_left_of(
                        solid_left=wall_left,
                        collision_offset_x=scarab_offset_x,
                        collision_width=scarab_rect.width,
                    )
                enemy.roll_speed = -enemy.roll_speed


def _scarab_state(scarab):
    return (
        scarab.world_x,
        scarab.world_y,
        scarab.velocity_y,
        scarab.on_ground,
        scarab.roll_speed,
    )


def _terrain_row(scene, *, ground_lefts, wall_lefts, scarab_xs, scarab_ys):
    """Put terrain and scarabs in the scene; return the scarabs."""
    group = pygame.sprite.LayeredDirty()
    scene.ground_sprites[:] = [
        GroundSegment(world_x=float(left), segment_width=width, groups=group)
        for left, width in ground_lefts
    ]
    scene.wall_sprites[:] = [
        StoneWall(world_x=float(left), wall_height=60, groups=group) for left in wall_lefts
    ]
    scarabs = []
    for scarab_x, scarab_y in zip(scarab_xs, scarab_ys, strict=True):
        scarab = _make_scarab(scene)
        scarab.world_x = float(scarab_x)
        scarab.world_y = float(scarab_y)
        scarab.velocity_y = 100.0
        scarab.roll_speed = -80.0 if scarab_x % 2 else 80.0
        scarabs.append(scarab)
    scene.enemy_sprites[:] = scarabs
    return scarabs


class TestEnemiesCheckOnlyNearbyTerrain:
    """A scarab's terrain pass asks each piece's edge once a frame and reads only what is near."""

    def test_every_pieces_left_edge_is_asked_once_however_many_scarabs_there_are(
        self, adventurer_scene, mocker
    ):
        scene = adventurer_scene
        ground = [(index * 100, 90) for index in range(12)]
        _terrain_row(
            scene,
            ground_lefts=ground,
            wall_lefts=[150 + index * 100 for index in range(8)],
            scarab_xs=[40, 330, 560, 905],
            scarab_ys=[GROUND_Y - 10] * 4,
        )
        asked = mocker.spy(scene, '_snapped_terrain_left')

        scene._resolve_enemy_terrain_collisions()

        assert asked.call_count == len(scene.ground_sprites) + len(scene.wall_sprites)

    @pytest.mark.parametrize('seed', range(40))
    def test_results_match_the_every_piece_check(self, adventurer_scene, seed):
        """Property: any terrain (sorted or not, overlapping or not) gives the old results."""
        generator = random.Random(seed)
        scene = adventurer_scene
        ground = [
            (generator.randrange(0, 1500), generator.choice([30, 90, 200, 600]))
            for _ in range(generator.randrange(0, 9))
        ]
        walls = [generator.randrange(0, 1500) for _ in range(generator.randrange(0, 9))]
        if generator.random() < 0.5:
            ground.sort()
            walls.sort()
        scarab_xs = [generator.randrange(0, 1500) for _ in range(6)]
        scarab_ys = [generator.choice([GROUND_Y - 30, GROUND_Y - 4, 470]) for _ in range(6)]
        scarabs = _terrain_row(
            scene,
            ground_lefts=ground,
            wall_lefts=walls,
            scarab_xs=scarab_xs,
            scarab_ys=scarab_ys,
        )
        reference_scarabs = [_make_scarab(scene) for _ in scarabs]
        for reference, scarab in zip(reference_scarabs, scarabs, strict=True):
            reference.world_x = scarab.world_x
            reference.world_y = scarab.world_y
            reference.velocity_y = scarab.velocity_y
            reference.roll_speed = scarab.roll_speed

        scene._resolve_enemy_terrain_collisions()
        scene.enemy_sprites[:] = reference_scarabs
        _reference_resolve_enemy_terrain_collisions(scene)

        assert [_scarab_state(scarab) for scarab in scarabs] == [
            _scarab_state(scarab) for scarab in reference_scarabs
        ]

    @pytest.mark.parametrize('scene_class', GAME_SCENE_CLASSES, ids=lambda cls: cls.__name__)
    def test_the_levels_lists_are_sorted_by_their_snapped_left_edge(self, scene_class):
        """The levels build ground and walls left to right, so the pass may bisect them."""
        _start_display()
        scene = scene_class(options={'input_mode': 'joystick'})

        for terrain in (scene.ground_sprites, scene.wall_sprites):
            lefts = [scene._snapped_terrain_left(piece) for piece in terrain]
            assert lefts == sorted(lefts)


def sweep_camera(camera, *, camera_xs) -> None:
    """Snap the camera to each x in turn (every parallax layer redraws, checking its band)."""
    for camera_x in camera_xs:
        camera.snap_to(target_x=float(camera_x), target_y=0.0)


class TestParallaxLayerBands:
    """The parallax layers declare the rows they draw in, and draw nowhere else."""

    @pytest.fixture(params=[BraveAdventurerScene, PapyrusBraveAdventurerScene])
    def strict_scene(self, request: pytest.FixtureRequest) -> BraveAdventurerSceneBase:
        """Each game's scene in strict mode (--no-unhandled-events, as the tests run it)."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        return request.param(options={'input_mode': 'joystick', 'no_unhandled_events': True})

    def test_the_sky_layer_is_opaque_and_shows_the_skys_pixels(
        self, strict_scene: BraveAdventurerSceneBase
    ):
        """The sky fills the screen opaque, so its layer has no per-pixel alpha.

        A per-pixel-alpha blit is about 21 times slower in the browser's pygame than an opaque
        one: the sky layer's blit alone was 4.3 ms of a 16.7 ms frame
        (bugs/2026-12-29-brave-sky-layer-per-pixel-alpha.md).
        """
        sky_layer = next(
            layer
            for layer in strict_scene.camera._parallax_layers
            if layer.draw_function is draw_sky
        )
        reference = pygame.Surface(sky_layer.image.get_size(), pygame.SRCALPHA)
        draw_sky(reference, 0.0, 0.0)

        assert not sky_layer.image.get_flags() & pygame.SRCALPHA
        assert pygame.image.tobytes(sky_layer.image, 'RGB') == pygame.image.tobytes(
            reference, 'RGB'
        )

    def test_the_three_band_layers_are_hard_edged_and_the_sky_is_not(
        self, strict_scene: BraveAdventurerSceneBase
    ):
        """The bands' art is plain fills (alpha 0 or 255), so they blit with the SDL2 blend.

        pygame's default per-pixel-alpha blit takes a slow path in the browser's build; the SDL2
        blend is about 8 times faster there (bugs/2026-12-29-brave-bands-sdl2-blend.md).
        """
        scrolling = [layer for layer in strict_scene.camera._parallax_layers if not layer.is_static]
        sky_layer = next(
            layer
            for layer in strict_scene.camera._parallax_layers
            if layer.draw_function is draw_sky
        )

        assert len(scrolling) == 3
        assert all(layer.hard_edged for layer in scrolling)
        assert all(layer.blendmode == pygame.BLEND_ALPHA_SDL2 for layer in scrolling)
        assert not sky_layer.hard_edged
        assert sky_layer.blendmode == 0

    def test_the_sdl2_blend_shows_the_default_blends_screen_pixels_at_every_camera_x(
        self, strict_scene: BraveAdventurerSceneBase
    ):
        """On the screen: the sky with the three bands over it, each blend, every camera x."""
        scrolling = [layer for layer in strict_scene.camera._parallax_layers if not layer.is_static]
        sky = pygame.Surface((strict_scene.screen_width, strict_scene.screen_height))
        draw_sky(sky, 0.0, 0.0)

        def screen_with(*, use_sdl2_blend: bool) -> bytes:
            screen = sky.copy()
            for layer in scrolling:
                screen.blit(
                    layer.image,
                    layer.rect,
                    layer.source_rect,
                    pygame.BLEND_ALPHA_SDL2 if use_sdl2_blend else 0,
                )
            return pygame.image.tobytes(screen, 'RGB')

        for camera_x in (*range(0, 3300, 7), *range(3300, 30000, 53)):
            strict_scene.camera.snap_to(target_x=float(camera_x), target_y=0.0)
            assert screen_with(use_sdl2_blend=True) == screen_with(use_sdl2_blend=False)

    def test_the_three_scrolling_layers_declare_a_band_and_verify_it(
        self, strict_scene: BraveAdventurerSceneBase
    ):
        scrolling = [layer for layer in strict_scene.camera._parallax_layers if not layer.is_static]

        assert len(scrolling) == 3
        assert all(layer.band is not None and layer.verify_band for layer in scrolling)
        assert all(layer.rect == layer.band == layer.source_rect for layer in scrolling)
        assert all(layer.rect.height < strict_scene.screen_height for layer in scrolling)

    def test_no_camera_position_draws_outside_a_band(self, strict_scene: BraveAdventurerSceneBase):
        """Every whole-pixel camera x over the layers' repeats: a draw outside raises."""
        sweep_camera(strict_scene.camera, camera_xs=(*range(3200), *range(3200, 30000, 41)))

    def test_a_planted_wrong_band_is_caught(self, strict_scene: BraveAdventurerSceneBase):
        """The check can fail: shrink the dunes' band by a row and a sweep raises."""
        dunes = next(
            layer
            for layer in strict_scene.camera._parallax_layers
            if layer.draw_function is draw_dunes_and_oasis
        )
        band = required(dunes.band, what='the dunes band')
        dunes.band = pygame.Rect(0, band.top + 1, band.width, band.height - 1)

        with pytest.raises(ValueError, match='outside its band'):
            sweep_camera(strict_scene.camera, camera_xs=range(3200))

    def test_banded_frames_equal_unbanded_frames(self, strict_scene: BraveAdventurerSceneBase):
        """Blitting only the bands shows the same pixels as blitting whole layers."""
        camera = strict_scene.camera
        layers = [layer for layer in camera._parallax_layers if layer.band is not None]
        group = pygame.sprite.LayeredDirty(layers)
        banded = pygame.Surface(SCREEN_SIZE)
        whole = pygame.Surface(SCREEN_SIZE)
        for camera_x in range(0, 3000, 17):
            camera.snap_to(target_x=float(camera_x), target_y=0.0)
            banded.fill((9, 9, 9))
            whole.fill((9, 9, 9))
            for layer in sorted(layers, key=group.get_layer_of_sprite):
                banded.blit(layer.image, layer.rect, layer.source_rect)
                whole.blit(layer.image, (0, 0))
            assert pygame.image.tobytes(banded, 'RGBA') == pygame.image.tobytes(whole, 'RGBA')

    @pytest.mark.draws_frames
    def test_the_sky_shows_above_the_bands_on_every_frame(
        self, strict_scene: BraveAdventurerSceneBase
    ):
        """Rows above every band keep the sky's gradient, not the flat fill, frame after frame.

        Only the bands are dirty, so the screen above the pyramids is whatever render() put
        there before the layers drew: the sky gradient
        (bugs/2026-12-28-parallax-layers-draw-less.md).
        """
        screen = required(pygame.display.get_surface(), what='the display')
        sky = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        draw_sky(sky, 0.0, 0.0)
        for camera_x in range(6):
            strict_scene.camera.snap_to(target_x=float(camera_x * 7), target_y=0.0)
            strict_scene.render(screen)
            for row in (60, 100, 170):
                assert tuple(screen.get_at((100, row)))[:3] == tuple(sky.get_at((100, row)))[:3]


class TestDunesReuseTiles:
    """The dunes layer composes its frames from tiles, pixel for pixel what drawing them gives."""

    @pytest.fixture(params=[BraveAdventurerScene, PapyrusBraveAdventurerScene])
    def dunes_scene(self, request: pytest.FixtureRequest) -> BraveAdventurerSceneBase:
        """Each game's scene in strict mode, so every tile drawn is checked against the band."""
        if not pygame.get_init():
            pygame.init()
        if pygame.display.get_surface() is None:
            set_display_mode(size=(800, 480))
        return request.param(options={'input_mode': 'joystick', 'no_unhandled_events': True})

    @staticmethod
    def dunes_layer(scene: BraveAdventurerSceneBase):
        return next(
            layer
            for layer in scene.camera._parallax_layers
            if layer.draw_function is draw_dunes_and_oasis
        )

    @staticmethod
    def positions_differing_from_a_redraw(*, scene, layer, camera_xs) -> list[int]:
        """Return the camera positions where the layer's image is not a direct redraw."""
        differing = []
        for camera_x in camera_xs:
            scene.camera.snap_to(target_x=float(camera_x), target_y=0.0)
            direct = pygame.Surface(layer.image.get_size(), pygame.SRCALPHA)
            layer.draw_function(direct, *required(layer._drawn_offset, what='the dunes offset'))
            if pygame.image.tobytes(direct, 'RGBA') != pygame.image.tobytes(layer.image, 'RGBA'):
                differing.append(camera_x)
        return differing

    def test_only_the_dunes_reuse_tiles(self, dunes_scene: BraveAdventurerSceneBase):
        """Only the dunes: composed, the pyramids' wide band costs more than drawn.

        The near ground's sixteen rows cost about the same either way
        (bugs/2026-12-28-parallax-layers-draw-less.md).
        """
        reusing = [
            layer.draw_function
            for layer in dunes_scene.camera._parallax_layers
            if layer.reuse_tiles is not None
        ]

        assert reusing == [draw_dunes_and_oasis]

    def test_every_camera_position_of_the_level_equals_a_direct_redraw(
        self, dunes_scene: BraveAdventurerSceneBase
    ):
        """Whole level (20 screens = 15200 px, past it too): each whole-pixel camera x, ties too.

        The scroll factor 0.3 makes ten fractional phases, one a tie at 0.5 (round() to even).
        """
        layer = self.dunes_layer(dunes_scene)

        assert (
            self.positions_differing_from_a_redraw(
                scene=dunes_scene, layer=layer, camera_xs=[*range(3200), *range(3200, 16100, 7)]
            )
            == []
        )
        assert layer.tile_hits > 4000

    def test_a_planted_dunes_drawing_that_does_not_translate_is_caught(
        self, dunes_scene: BraveAdventurerSceneBase
    ):
        """The comparison can fail: a marker that never scrolls is carried off by the tiles."""
        layer = self.dunes_layer(dunes_scene)
        scrolling_dunes = layer.draw_function

        def dunes_with_a_fixed_marker(surface, offset_x, offset_y):
            scrolling_dunes(surface, offset_x, offset_y)
            surface.fill((255, 255, 255), (20, 400, 4, 4))

        layer.draw_function = dunes_with_a_fixed_marker

        assert (
            self.positions_differing_from_a_redraw(
                scene=dunes_scene, layer=layer, camera_xs=range(500, 1500)
            )
            != []
        )

    def test_a_walk_of_the_level_with_changing_speeds_hits_the_tiles_and_fits_the_cap(
        self, dunes_scene: BraveAdventurerSceneBase
    ):
        """Count: jittered frame times and speeds; tiles are found 99% of the time within the cap.

        The measured working set is 16 MiB (see DUNES_TILE_CACHE_BYTES); this walk covers the
        level once.
        """
        layer = self.dunes_layer(dunes_scene)
        sample = random.Random(20261228)
        position, speed = 1000.0, 160.0
        for _ in range(12000):
            frame_seconds = sample.choice((1 / 60, 1 / 60, 1 / 55, 1 / 70, 1 / 30))
            if sample.random() < 0.02:
                speed = sample.choice((0, 80, 160, 240, 320, -120, 200))
            position = max(0.0, min(15200.0, position + speed * frame_seconds))
            dunes_scene.camera.snap_to(target_x=position, target_y=0.0)
            assert layer._tile_bytes <= layer.tile_cache_bytes

        lookups = layer.tile_hits + layer.tile_misses
        assert lookups > 5000
        assert layer.tile_hits / lookups > 0.99
