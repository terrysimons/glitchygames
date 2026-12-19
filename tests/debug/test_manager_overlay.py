"""Tests for the debug overlay's SceneManager integration (keys, flag, frame history, present)."""

import argparse
from typing import Self, override

import pygame
import pytest

from glitchygames.audio.engine import (
    AudioDiagnosticsSnapshot,
    discard_audio_engine,
    existing_audio_engine,
)
from glitchygames.debug import DebugFrameInfo
from glitchygames.debug.overlay import DebugOverlay, DebugPanel
from glitchygames.display_mode import set_display_mode
from glitchygames.engine import GameEngine
from glitchygames.events import KeyEvent
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites import RootSprite, Sprite
from tests.display_canvas import show_canvas_on_new_display
from tests.ui.running_widgets_support import running_widgets

# Wider than a window manager's smallest window: XQuartz's widens a 64-pixel window to 72, so a
# real x11 display (nox -s compare-drivers' x11 configurations) would not be the size asked for
SCREEN_SIZE = (96, 64)
BACKGROUND_COLOR = (0, 0, 0)
MARKER_COLOR = (255, 255, 255)
MARKER_POSITION = (10, 20)
SHAKE_OFFSET = (0.0, 4.0)


@pytest.fixture(autouse=True)
def initialized_pygame():
    """Initialise pygame (fonts) for tests that draw real text."""
    pygame.init()


class InspectableScene(Scene):
    """A real scene whose debug_subject a test can point at another scene."""

    NAME = 'InspectableScene'

    def __init__(self: Self) -> None:
        """Make the scene; it inspects itself until a test says otherwise."""
        super().__init__(options={})
        self.inspected_scene: Scene = self

    @property
    @override
    def debug_subject(self: Self) -> Scene:
        """The scene the test points the overlay at (this scene by default).

        Returns:
            The inspected scene.

        """
        return self.inspected_scene


class PausedGameplayScene(Scene):
    """The named gameplay scene a pause-like scene presents."""

    NAME = 'Clockwork Keep'


class FocusableSprite(RootSprite):
    """A sprite with keyboard focus or not, as an input box has (``is_active``)."""

    def __init__(self, *, is_active: bool) -> None:
        """Focused or not, in a group of its own."""
        super().__init__()
        self.is_active = is_active


def focused_sprite(*, is_active: bool) -> FocusableSprite:
    """Return a sprite whose keyboard focus (is_active) is as given.

    Args:
        is_active: Whether the sprite has keyboard focus.

    Returns:
        The sprite.

    """
    return FocusableSprite(is_active=is_active)


@pytest.fixture
def scene(mocker):
    """A real scene on a 96x64 display, with no sprites and a recording key handler.

    Returns:
        The scene, made on a fresh SceneManager singleton (the manager fixture's).

    """
    SceneManager._reset()
    set_display_mode(size=SCREEN_SIZE)
    real_scene = InspectableScene()
    mocker.patch.object(real_scene, 'on_key_down_event')
    return real_scene


@pytest.fixture
def manager(scene):
    """The SceneManager the scene was made on, with a real 96x64 screen and the scene active.

    Yields:
        The SceneManager singleton.

    """
    scene_manager = SceneManager()
    scene_manager.screen = pygame.Surface(SCREEN_SIZE)
    scene_manager.screen.set_at(MARKER_POSITION, MARKER_COLOR)
    scene_manager.active_scene = scene
    yield scene_manager
    SceneManager._reset()


def key_down(key):
    """Build a key-down event.

    Args:
        key: The pygame key constant.

    Returns:
        A HashableEvent.

    """
    return KeyEvent(pygame.KEYDOWN, key=key, mod=0, unicode='')


def pixels_of(surface):
    """Read a surface's pixels as bytes.

    Args:
        surface: The surface to read.

    Returns:
        The raw pixel bytes.

    """
    return pygame.image.tobytes(surface, 'RGB')


def capture_at_flip(mocker, manager):
    """Patch pygame.display.flip to record manager.screen's pixels when it is called.

    Args:
        mocker: The pytest-mock fixture.
        manager: The SceneManager whose screen is inspected.

    Returns:
        The list that receives one pixel snapshot per flip.

    """
    snapshots = []
    mocker.patch(
        'pygame.display.flip',
        side_effect=lambda: snapshots.append(pixels_of(manager.screen)),
    )
    return snapshots


class TestDebugOverlayFlag:
    """The --debug-overlay flag and the game_engine setter."""

    @staticmethod
    def _parse(arguments):
        parser = argparse.ArgumentParser()
        GameEngine.args(parser)
        return vars(parser.parse_args(arguments))

    def test_defaults_to_off(self):
        """Test the flag is off unless passed."""
        assert self._parse([])['debug_overlay'] is False

    def test_flag_turns_it_on(self):
        """Test passing the flag sets the option."""
        assert self._parse(['--debug-overlay'])['debug_overlay'] is True

    @pytest.mark.parametrize('option_value', [True, False])
    def test_game_engine_setter_applies_the_option(self, manager, mocker, option_value):
        """Test the setter makes the overlay's visibility match the option."""
        manager.debug_overlay.is_visible = not option_value
        engine = mocker.Mock()
        engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': 1000,
            'debug_overlay': option_value,
        }
        manager.game_engine = engine
        assert manager.debug_overlay.is_visible is option_value

    def test_sound_diagnostics_open_the_overlay(self, manager, mocker):
        """--sound-diagnostics starts with the overlay on (its Audio panel: impl spec 10.5)."""
        engine = mocker.Mock()
        engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': 1000,
            'debug_overlay': False,
            'sound_diagnostics': True,
        }
        manager.game_engine = engine
        assert manager.debug_overlay.is_visible is True

    def test_sound_diagnostics_starts_on_the_audio_panel(self, manager, mocker):
        """--sound-diagnostics opens the overlay on its Audio panel, not on All."""
        engine = mocker.Mock()
        engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': 1000,
            'debug_overlay': False,
            'sound_diagnostics': True,
        }
        manager.game_engine = engine
        assert manager.debug_overlay.panel is DebugPanel.AUDIO

    def test_the_debug_overlay_option_alone_starts_on_all_panels(self, manager, mocker):
        """--debug-overlay without --sound-diagnostics keeps the All panel."""
        engine = mocker.Mock()
        engine.options = {
            'update_type': 'update',
            'fps_log_interval_ms': 1000,
            'debug_overlay': True,
        }
        manager.game_engine = engine
        assert manager.debug_overlay.panel is DebugPanel.ALL

    def test_game_engine_setter_defaults_to_hidden(self, manager, mocker):
        """Test an engine whose options lack the key leaves the overlay hidden."""
        manager.debug_overlay.is_visible = True
        engine = mocker.Mock()
        engine.options = {'update_type': 'update', 'fps_log_interval_ms': 1000}
        manager.game_engine = engine
        assert manager.debug_overlay.is_visible is False

    def test_manager_owns_an_overlay(self, manager):
        """Test the manager creates a hidden DebugOverlay."""
        assert isinstance(manager.debug_overlay, DebugOverlay)
        assert manager.debug_overlay.is_visible is False


class TestOverlayKeys:
    """F3 and F4 handling, and routing of every other key."""

    def test_f3_toggles_and_is_not_forwarded(self, manager, scene):
        """Test F3 toggles the overlay and the scene never sees it."""
        manager.on_key_down_event(key_down(pygame.K_F3))
        assert manager.debug_overlay.is_visible is True
        scene.on_key_down_event.assert_not_called()

    def test_f4_cycles_and_is_not_forwarded(self, manager, scene):
        """Test F4 cycles the panel and the scene never sees it."""
        manager.on_key_down_event(key_down(pygame.K_F4))
        assert manager.debug_overlay.panel is DebugPanel.COLLISION
        scene.on_key_down_event.assert_not_called()

    def test_other_keys_are_forwarded_unchanged(self, manager, scene):
        """Test any other key reaches the active scene as the same event, its press recorded."""
        event = key_down(pygame.K_a)
        manager.on_key_down_event(event)
        scene.on_key_down_event.assert_called_once_with(event)
        # Recorded before dispatch, so a release of this key may quit the scene
        assert pygame.K_a in scene._keys_pressed_in_scene
        assert manager.debug_overlay.is_visible is False
        assert manager.debug_overlay.panel is DebugPanel.ALL

    def test_f3_reaches_a_focused_sprite_and_does_not_toggle(self, manager, scene):
        """Test F3 is forwarded, not intercepted, while a sprite has keyboard focus."""
        scene.all_sprites.add(focused_sprite(is_active=True))
        event = key_down(pygame.K_F3)
        manager.on_key_down_event(event)
        scene.on_key_down_event.assert_called_once_with(event)
        assert manager.debug_overlay.is_visible is False

    def test_f4_reaches_a_focused_sprite_and_does_not_cycle(self, manager, scene):
        """Test F4 is forwarded while a sprite has keyboard focus."""
        scene.all_sprites.add(focused_sprite(is_active=True))
        event = key_down(pygame.K_F4)
        manager.on_key_down_event(event)
        scene.on_key_down_event.assert_called_once_with(event)
        assert manager.debug_overlay.panel is DebugPanel.ALL

    def test_unfocused_sprites_do_not_block_f3(self, manager, scene):
        """Test sprites without focus (or without is_active) do not block the toggle."""
        scene.all_sprites.add(focused_sprite(is_active=False), pygame.sprite.DirtySprite())
        manager.on_key_down_event(key_down(pygame.K_F3))
        assert manager.debug_overlay.is_visible is True

    def test_without_an_active_scene_other_keys_go_to_the_game_engine(self, manager, mocker):
        """Test the old proxy fallback survives: no scene means the game engine gets the event."""
        manager.active_scene = None
        engine = mocker.Mock()
        manager._game_engine = engine
        event = key_down(pygame.K_a)
        manager.on_key_down_event(event)
        engine.on_key_down_event.assert_called_once_with(event)

    def test_f3_without_an_active_scene_still_toggles(self, manager):
        """Test the overlay keys work with no active scene (nothing can have focus)."""
        manager.active_scene = None
        manager.on_key_down_event(key_down(pygame.K_F3))
        assert manager.debug_overlay.is_visible is True


class F3TakingSprite(Sprite):
    """A focused sprite whose focus ends on an F3 press; it notes each F3 press handed to it."""

    def __init__(self: Self, *, groups: pygame.sprite.LayeredDirty) -> None:
        """Make an 8x8 sprite, focused."""
        super().__init__(0, 0, 8, 8, name='F3 taker', groups=groups)
        self.is_active = True
        self.f3_presses = 0

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Note the press and let go of the focus."""
        self.f3_presses += 1
        self.is_active = False


class TestOverlayKeysHeldWithKeyRepeat:
    """A held F3 or F4 with the game's key repeat on: its repeats go where its press went."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'key',
        [
            # F3 shows the overlay: its performance panel draws measured frame times
            pytest.param(
                pygame.K_F3,
                marks=pytest.mark.frames_vary(reason='the debug overlay draws measured times'),
                id='f3',
            ),
            pytest.param(pygame.K_F4, id='f4'),
        ],
    )
    def test_holding_an_overlay_key_acts_once(self, key):
        """F3 or F4 held: the press shows the overlay or moves to the next panel, repeats do not."""
        with running_widgets() as stage:
            overlay = stage.manager.debug_overlay
            # The press and three repeats: an even count, so toggling on each leaves it hidden
            for _ in range(4):
                stage.key_down(key)
            stage.key_up(key)

            if key == pygame.K_F3:
                assert overlay.is_visible is True
            else:
                assert overlay.panel is DebugPanel.COLLISION

    @pytest.mark.draws_frames
    def test_a_repeat_of_f3_a_sprite_took_stays_with_the_sprite(self):
        """F3 pressed in a sprite that lets go of the focus on it: the repeat is the sprite's."""
        with running_widgets() as stage:
            sprite = F3TakingSprite(groups=stage.groups)
            stage.place(sprite)
            stage.key_down(pygame.K_F3)
            stage.key_down(pygame.K_F3)
            stage.key_up(pygame.K_F3)

            assert sprite.f3_presses == 2
            assert stage.manager.debug_overlay.is_visible is False


class TestFrameHistory:
    """Frame times are recorded each frame."""

    def test_update_frame_services_records_dt(self, manager, mocker):
        """Test _update_frame_services records the frame time in the overlay."""
        spy = mocker.spy(manager.debug_overlay, 'record_frame')
        manager.dt = 0.0125
        manager._update_frame_services()
        spy.assert_called_once_with(frame_seconds=0.0125, audio_work_by_kind=None)
        assert manager.debug_overlay.frame_times() == [0.0125]


class TestPresentation:
    """What is on the display at flip time, and what is left on the surface after."""

    def test_visible_overlay_is_drawn_for_the_flip_only(self, manager, mocker):
        """Test the flip sees overlay pixels, and the surface is clean again afterwards."""
        clean_pixels = pixels_of(manager.screen)
        snapshots = capture_at_flip(mocker, manager)
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        assert len(snapshots) == 1
        assert snapshots[0] != clean_pixels
        assert pixels_of(manager.screen) == clean_pixels

    def test_overlay_is_not_in_screenshots(self, manager, mocker):
        """Test a capture taken after presenting has no overlay pixels."""
        clean_pixels = pixels_of(manager.screen)
        capture_at_flip(mocker, manager)
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        assert pixels_of(manager.screen.copy()) == clean_pixels

    def test_the_audio_panel_is_absent_from_screenshots(self, manager, mocker):
        """Test a capture taken after presenting the Audio panel has no overlay pixels."""
        clean_pixels = pixels_of(manager.screen)
        capture_at_flip(mocker, manager)
        manager.debug_overlay.is_visible = True
        manager.debug_overlay.panel = DebugPanel.AUDIO
        manager._present_frame(full_update=False)
        assert pixels_of(manager.screen.copy()) == clean_pixels

    def test_frame_information_has_no_audio_before_the_engine_exists(self, manager):
        """Drawing the panel never creates the audio engine: the frame carries audio=None."""
        discard_audio_engine()
        frame_info = manager._debug_frame_info(shake_offset=(0.0, 0.0), inspected_scene_label=None)
        assert frame_info.audio is None
        assert existing_audio_engine() is None

    def test_frame_information_carries_the_audio_snapshot(self, manager):
        """With an audio engine, the frame carries its snapshot."""
        discard_audio_engine()
        try:
            audio_engine = manager.audio
            frame_info = manager._debug_frame_info(
                shake_offset=(0.0, 0.0), inspected_scene_label=None
            )
            assert isinstance(frame_info.audio, AudioDiagnosticsSnapshot)
            assert frame_info.audio.device == audio_engine.snapshot().device
        finally:
            discard_audio_engine()

    @pytest.mark.draws_frames
    def test_a_hidden_overlay_builds_no_audio_snapshot(self, manager, mocker):
        """The overlay off costs nothing: no snapshot is built for a frame it does not draw."""
        discard_audio_engine()
        try:
            audio_engine = manager.audio
            snapshot = mocker.spy(audio_engine, 'snapshot')
            manager.debug_overlay.is_visible = False
            manager._present_frame(full_update=False)
            manager._update_frame_services()
            snapshot.assert_not_called()
        finally:
            discard_audio_engine()

    def test_audio_work_is_recorded_beside_frame_times_when_visible(self, manager, mocker):
        """The frame's audio work goes into the history by the path that records frame times."""
        discard_audio_engine()
        try:
            audio_engine = manager.audio
            mocker.patch.object(
                audio_engine, 'last_frame_work_by_kind', return_value={'compile': 0.002}
            )
            mocker.patch.object(manager, '_performance_frame_seconds', return_value=0.01)
            manager.debug_overlay.is_visible = True
            manager._update_frame_services()
            assert manager.debug_overlay.graph_audio_work() == [{'compile': 0.002}]
        finally:
            discard_audio_engine()

    def test_an_empty_work_entry_is_recorded_when_hidden(self, manager, mocker):
        """A hidden overlay still records the frame, with no work, so the histories stay aligned."""
        discard_audio_engine()
        try:
            audio_engine = manager.audio
            work = mocker.patch.object(audio_engine, 'last_frame_work_by_kind')
            mocker.patch.object(manager, '_performance_frame_seconds', return_value=0.01)
            manager.debug_overlay.is_visible = False
            manager._update_frame_services()
            work.assert_not_called()
            assert manager.debug_overlay.graph_audio_work() == [{}]
        finally:
            discard_audio_engine()

    def test_no_audio_engine_records_an_empty_work_entry(self, manager, mocker):
        """Without an engine, a visible overlay records frames with no audio work."""
        discard_audio_engine()
        mocker.patch.object(manager, '_performance_frame_seconds', return_value=0.01)
        manager.debug_overlay.is_visible = True
        manager._update_frame_services()
        assert manager.debug_overlay.graph_audio_work() == [{}]
        assert existing_audio_engine() is None

    def test_draw_receives_frame_information(self, manager, mocker):
        """Test draw is called with the scene, the pixel offset and a DebugFrameInfo."""
        capture_at_flip(mocker, manager)
        manager.target_fps = 60.44
        draw = mocker.patch.object(manager.debug_overlay, 'draw')
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        draw.assert_called_once()
        assert draw.call_args.args == (manager.screen,)
        keyword_arguments = draw.call_args.kwargs
        assert keyword_arguments['scene'] is manager.active_scene
        assert keyword_arguments['screen_offset'] == (0, 0)
        frame_info = keyword_arguments['frame_info']
        assert isinstance(frame_info, DebugFrameInfo)
        assert frame_info.target_fps == 60.44
        assert frame_info.audio is None
        assert frame_info.screen_shake_offset == (0.0, 0.0)

    def test_hidden_overlay_does_not_draw_and_uses_the_update_path(self, manager, mocker):
        """Test a hidden overlay costs nothing: no draw, configured display update."""
        draw = mocker.patch.object(DebugOverlay, 'draw')
        flip = mocker.patch('pygame.display.flip')
        update_display = mocker.patch.object(manager, '_update_display')
        manager._present_frame(full_update=False)
        draw.assert_not_called()
        flip.assert_not_called()
        update_display.assert_called_once_with()

    def test_visible_overlay_without_an_active_scene_does_not_draw(self, manager, mocker):
        """Test there is nothing to draw with no scene, but the frame is still presented."""
        manager.active_scene = None
        draw = mocker.patch.object(DebugOverlay, 'draw')
        flip = mocker.patch('pygame.display.flip')
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        draw.assert_not_called()
        flip.assert_called_once_with()

    def test_hiding_the_overlay_forces_one_full_flip(self, manager, mocker):
        """Test the next present after hiding is a full flip, then updates resume."""
        capture_at_flip(mocker, manager)
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        manager.debug_overlay.is_visible = False

        flip = mocker.patch('pygame.display.flip')
        update_display = mocker.patch.object(manager, '_update_display')
        manager._present_frame(full_update=False)
        flip.assert_called_once_with()
        update_display.assert_not_called()

        manager._present_frame(full_update=False)
        flip.assert_called_once_with()
        update_display.assert_called_once_with()

    def test_screen_shake_shifts_the_frame_and_the_overlay_offset(self, manager, mocker):
        """Test a SCREEN shake shifts the flipped frame, passes its offset, and restores."""
        clean_pixels = pixels_of(manager.screen)
        mocker.patch.object(
            type(manager.screen_shake),
            'offset',
            new_callable=mocker.PropertyMock,
            return_value=SHAKE_OFFSET,
        )
        snapshots = capture_at_flip(mocker, manager)
        draw = mocker.patch.object(manager.debug_overlay, 'draw')
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)

        assert draw.call_args.kwargs['screen_offset'] == (0, 4)
        assert draw.call_args.kwargs['frame_info'].screen_shake_offset == SHAKE_OFFSET
        shifted = pygame.Surface(SCREEN_SIZE)
        shifted.blit(manager.screen, (0, 4))
        assert snapshots[0] == pixels_of(shifted)
        assert snapshots[0] != clean_pixels
        assert pixels_of(manager.screen) == clean_pixels

    def test_overlay_draws_after_the_shift(self, manager, mocker):
        """Test the HUD marker stays put while the clean content shifts with the SCREEN shake."""
        hud_marker_position = (40, 5)
        mocker.patch.object(
            type(manager.screen_shake),
            'offset',
            new_callable=mocker.PropertyMock,
            return_value=SHAKE_OFFSET,
        )
        snapshots = capture_at_flip(mocker, manager)
        draw = mocker.patch.object(
            manager.debug_overlay,
            'draw',
            side_effect=lambda surface, **_: surface.set_at(hud_marker_position, MARKER_COLOR),
        )
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)

        assert draw.call_args.kwargs['screen_offset'] == (0, 4)
        flipped = pygame.image.frombytes(snapshots[0], SCREEN_SIZE, 'RGB')
        assert tuple(flipped.get_at(hud_marker_position))[:3] == MARKER_COLOR
        shifted_content = (MARKER_POSITION[0], MARKER_POSITION[1] + 4)
        assert tuple(flipped.get_at(shifted_content))[:3] == MARKER_COLOR
        assert tuple(flipped.get_at(MARKER_POSITION))[:3] == BACKGROUND_COLOR

    def test_full_update_with_overlay_draws_and_restores(self, manager, mocker):
        """Test a full_update present also overlays for the flip and restores the clean frame."""
        clean_pixels = pixels_of(manager.screen)
        snapshots = capture_at_flip(mocker, manager)
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=True)
        assert len(snapshots) == 1
        assert snapshots[0] != clean_pixels
        assert pixels_of(manager.screen) == clean_pixels

    def test_ending_shake_forces_one_full_flip(self, manager, mocker):
        """Test the present after a shake ends is one full flip, then updates resume."""
        offset = mocker.patch.object(
            type(manager.screen_shake),
            'offset',
            new_callable=mocker.PropertyMock,
            return_value=SHAKE_OFFSET,
        )
        capture_at_flip(mocker, manager)
        manager._present_frame(full_update=False)
        offset.return_value = (0.0, 0.0)

        flip = mocker.patch('pygame.display.flip')
        update_display = mocker.patch.object(manager, '_update_display')
        manager._present_frame(full_update=False)
        flip.assert_called_once_with()
        update_display.assert_not_called()
        manager._present_frame(full_update=False)
        flip.assert_called_once_with()
        update_display.assert_called_once_with()


class TestMissingKeyHandler:
    """The key-down fallback when nothing can handle the event."""

    def test_raises_when_neither_scene_nor_engine_has_a_handler(self, manager):
        """Test the old proxy's AttributeError survives with no scene and no game engine."""
        manager.active_scene = None
        manager._game_engine = None
        with pytest.raises(AttributeError, match='on_key_down_event'):
            manager.on_key_down_event(key_down(pygame.K_a))


class TestPausedSceneInspection:
    """The overlay inspects the paused gameplay scene, not the pause screen showing it."""

    def test_scene_inspects_itself_by_default(self):
        """A plain Scene's debug_subject is the scene itself."""
        plain_scene = Scene(options={})
        assert plain_scene.debug_subject is plain_scene

    def test_pause_scene_inspects_the_scene_it_paused(self, mocker):
        """After setup, PauseScene.debug_subject is the scene that was active before the pause."""
        show_canvas_on_new_display(size=SCREEN_SIZE)
        SceneManager._reset()
        scene_manager = SceneManager()
        gameplay_scene = Scene(options={})
        scene_manager.previous_scene = gameplay_scene
        scene_manager.game_engine = mocker.Mock(
            options={
                'update_type': 'dirty',
                'fps_refresh_rate': 1,
                'target_fps': 60,
                'fps_log_interval_ms': 1000.0,
            }
        )
        mocker.patch(
            'glitchygames.scenes.builtin_scenes.pause_scene.PauseOverlay',
            return_value=pygame.sprite.DirtySprite(),
        )
        pause_scene = PauseScene(options={})
        assert pause_scene.debug_subject is pause_scene  # nothing paused yet
        pause_scene.setup()
        assert pause_scene.debug_subject is gameplay_scene
        SceneManager._reset()

    def test_draw_receives_the_debug_subject_and_a_label(self, manager, scene, mocker):
        """A pause-like active scene hands the overlay its subject and names it in frame_info."""
        capture_at_flip(mocker, manager)
        paused_gameplay = PausedGameplayScene(options={})
        scene.inspected_scene = paused_gameplay
        draw = mocker.patch.object(manager.debug_overlay, 'draw')
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        assert draw.call_args.kwargs['scene'] is paused_gameplay
        assert draw.call_args.kwargs['frame_info'].inspected_scene_label == 'Clockwork Keep'

    def test_no_label_when_the_active_scene_inspects_itself(self, manager, mocker):
        """frame_info carries no label for an ordinary scene."""
        capture_at_flip(mocker, manager)
        draw = mocker.patch.object(manager.debug_overlay, 'draw')
        manager.debug_overlay.is_visible = True
        manager._present_frame(full_update=False)
        assert draw.call_args.kwargs['scene'] is manager.active_scene
        assert draw.call_args.kwargs['frame_info'].inspected_scene_label is None
