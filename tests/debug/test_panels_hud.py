"""Tests for the debug overlay camera, performance, mode line, hooks and drawing."""

import dataclasses
import types
from typing import override

import pygame
import pytest

from glitchygames.audio.engine import AudioDiagnosticsSnapshot
from glitchygames.audio.library import CacheMode
from glitchygames.camera import Camera2D
from glitchygames.collision.layers import CollisionManager
from glitchygames.debug import overlay as overlay_module
from glitchygames.debug import panels as panels_module
from glitchygames.debug.overlay import DebugOverlay, DebugPanel
from glitchygames.debug.panels import (
    BOUNDS_COLOR,
    GRAPH_BAR_COLOR,
    HUD_LINE_HEIGHT,
    MILLISECONDS_PER_SECOND,
    SLOW_FRAME_TOLERANCE_MILLISECONDS,
    TARGET_LINE_COLOR,
    TEXT_BACKING_PADDING,
    DebugFrameInfo,
    draw_camera_panel,
    draw_mode_line,
    draw_performance_panel,
)
from glitchygames.engine_context import current_context

SURFACE_SIZE = (400, 300)
BLACK = (0, 0, 0, 255)
MARKER_COLOR = (255, 0, 255)
PURE_RED = (255, 0, 0)


@pytest.fixture(autouse=True)
def initialized_pygame():
    """Initialise pygame (fonts) for tests that use a real font."""
    pygame.init()


@pytest.fixture
def surface():
    """A real, black surface.

    Returns:
        A pygame.Surface.

    """
    return pygame.Surface(SURFACE_SIZE)


@pytest.fixture
def camera():
    """An unscrolled camera.

    Returns:
        A Camera2D.

    """
    return Camera2D(SURFACE_SIZE[0], SURFACE_SIZE[1])


@pytest.fixture
def font(mocker):
    """A font whose render returns a small real surface.

    Returns:
        A mock font.

    """
    mock_font = mocker.Mock()
    mock_font.render.side_effect = lambda *args, **kwargs: pygame.Surface((4, 4))
    return mock_font


def marker_surface():
    """Build a 4x4 surface filled with MARKER_COLOR (stands in for rendered text).

    Returns:
        A pygame.Surface.

    """
    text_surface = pygame.Surface((4, 4))
    text_surface.fill(MARKER_COLOR)
    return text_surface


def rendered_texts(font):
    """Collect the text strings passed to a mock font's render.

    Returns:
        A list of strings.

    """
    return [call.args[0] for call in font.render.call_args_list]


def non_black_pixel_count(surface, *, area):
    """Count non-black pixels inside an area.

    Returns:
        The number of pixels that are not black.

    """
    return sum(
        1
        for x in range(area.left, area.right)
        for y in range(area.top, area.bottom)
        if surface.get_at((x, y)) != BLACK
    )


def build_frame_info(**overrides):
    """Build a DebugFrameInfo (defaults: 60 FPS target, no voices, rumble, shake or mouse).

    Returns:
        A DebugFrameInfo.

    """
    return dataclasses.replace(
        DebugFrameInfo(
            target_fps=60.0,
            audio=None,
            rumble_levels=(0.0, 0.0),
            screen_shake_offset=(0.0, 0.0),
            mouse_position=None,
        ),
        **overrides,
    )


def audio_snapshot(*, live):
    """Build an audio snapshot with a count of playing live voices.

    Returns:
        An AudioDiagnosticsSnapshot.

    """
    return AudioDiagnosticsSnapshot(
        cache_mode=CacheMode.RAM,
        device='no mixer',
        voices_live=live,
        voices_library=0,
        voices_legacy=0,
        compiles_last_second=0,
        cache_hit_rate=None,
        frame_work_by_kind={},
        frame_processing_seconds=None,
        channels=(),
        bus_levels={},
        muted_buses=frozenset(),
        soloed_buses=frozenset(),
        recently_stolen_channels=frozenset(),
        compile_log=(),
    )


def pixels_of_color(surface, *, color):
    """Count pixels of an exact RGB colour on the surface.

    Returns:
        The number of matching pixels.

    """
    return sum(
        1
        for x in range(surface.get_width())
        for y in range(surface.get_height())
        if surface.get_at((x, y))[:3] == color
    )


def draw_camera(*, surface, camera, font, screen_offset=(0, 0), **frame_overrides):
    """Call draw_camera_panel with keyword arguments."""
    draw_camera_panel(
        surface=surface,
        camera=camera,
        screen_offset=screen_offset,
        font=font,
        frame_info=build_frame_info(**frame_overrides),
    )


def draw_performance(*, surface, overlay, font, **frame_overrides):
    """Call draw_performance_panel with keyword arguments."""
    draw_performance_panel(
        surface=surface,
        overlay=overlay,
        font=font,
        frame_info=build_frame_info(**frame_overrides),
    )


class TestCameraPanel:
    """Bounds, lead crosshair, mouse world position and shake readout."""

    def test_bound_on_screen_draws_dashed_line(self, surface, camera, font):
        """min_x=0 with the camera at 0 draws a dashed vertical line at screen x=0."""
        camera.set_bounds(min_x=0)
        draw_camera(surface=surface, camera=camera, font=font)
        column = [surface.get_at((0, y)) != BLACK for y in range(20, SURFACE_SIZE[1])]
        assert pixels_of_color(surface, color=BOUNDS_COLOR) > 0
        assert any(column)
        assert not all(column)  # dashed, not solid

    def test_right_edge_is_last_world_pixel_at_the_clamp(self, font):
        """With the camera clamped at max_x=100 on a 200 px screen the line is at x=199."""
        small_surface = pygame.Surface((200, 100))
        small_camera = Camera2D(200, 100)
        small_camera.set_bounds(max_x=100)
        small_camera.world_x = 100
        draw_camera(surface=small_surface, camera=small_camera, font=font)
        assert small_surface.get_at((199, 0))[:3] == BOUNDS_COLOR

    def test_right_edge_off_surface_one_pixel_before_the_clamp(self, font):
        """At world_x=99 the last world pixel (299) is at screen x=200, so nothing is drawn."""
        small_surface = pygame.Surface((200, 100))
        small_camera = Camera2D(200, 100)
        small_camera.set_bounds(max_x=100)
        small_camera.world_x = 99
        draw_camera(surface=small_surface, camera=small_camera, font=font)
        assert pixels_of_color(small_surface, color=BOUNDS_COLOR) == 0

    def test_far_bound_draws_nothing(self, font):
        """A bound far to the right of the visible world draws no line."""
        small_surface = pygame.Surface((200, 100))
        small_camera = Camera2D(200, 100)
        small_camera.set_bounds(max_x=1000)
        draw_camera(surface=small_surface, camera=small_camera, font=font)
        assert pixels_of_color(small_surface, color=BOUNDS_COLOR) == 0

    def test_bottom_edge_is_last_world_pixel_at_the_clamp(self, font):
        """With the camera clamped at max_y=50 on a 100 px screen the line is at y=99."""
        small_surface = pygame.Surface((200, 100))
        small_camera = Camera2D(200, 100)
        small_camera.set_bounds(max_y=50)
        small_camera.world_y = 50
        draw_camera(surface=small_surface, camera=small_camera, font=font)
        assert small_surface.get_at((0, 99))[:3] == BOUNDS_COLOR

    def test_bottom_edge_off_surface_one_pixel_before_the_clamp(self, font):
        """At world_y=49 the last world pixel (149) is at screen y=100, so nothing is drawn."""
        small_surface = pygame.Surface((200, 100))
        small_camera = Camera2D(200, 100)
        small_camera.set_bounds(max_y=50)
        small_camera.world_y = 49
        draw_camera(surface=small_surface, camera=small_camera, font=font)
        assert pixels_of_color(small_surface, color=BOUNDS_COLOR) == 0

    def test_lead_crosshair_drawn_at_lead_plus_offset(self, surface, font):
        """The crosshair centre sits at (lead_x, lead_y) plus the screen offset."""
        lead_camera = Camera2D(SURFACE_SIZE[0], SURFACE_SIZE[1], lead_x=100, lead_y=80)
        draw_camera(surface=surface, camera=lead_camera, font=font, screen_offset=(5, 3))
        assert surface.get_at((105, 83)) != BLACK

    def test_mouse_world_text_is_camera_plus_mouse(self, surface, camera, font):
        """Mouse world position is the camera world position plus the mouse position."""
        camera.world_x = 50
        camera.world_y = 20
        draw_camera(surface=surface, camera=camera, font=font, mouse_position=(10, 5))
        assert any('(60, 25)' in text for text in rendered_texts(font))

    def test_no_mouse_text_when_mouse_missing(self, surface, camera, font):
        """mouse_position=None draws no mouse text."""
        draw_camera(surface=surface, camera=camera, font=font, mouse_position=None)
        assert not any('mouse' in text.lower() for text in rendered_texts(font))

    def test_no_shake_text_when_neither_offset_is_set(self, surface, camera, font):
        """No shake text appears with both offsets zero."""
        draw_camera(surface=surface, camera=camera, font=font)
        assert not any('shake' in text.lower() for text in rendered_texts(font))

    def test_world_shake_text_alone(self, surface, camera, font):
        """A non-zero WORLD shake offset shows a world line and no screen line."""
        camera.shake_effect = types.SimpleNamespace(offset=(1.0, -2.0))
        draw_camera(surface=surface, camera=camera, font=font)
        texts = rendered_texts(font)
        assert any('world shake' in text and '1.0' in text and '-2.0' in text for text in texts)
        assert not any('screen shake' in text for text in texts)

    def test_screen_shake_text_alone(self, surface, camera, font):
        """A non-zero SCREEN shake offset shows a screen line and no world line."""
        draw_camera(surface=surface, camera=camera, font=font, screen_shake_offset=(0.0, 2.0))
        texts = rendered_texts(font)
        assert any('screen shake' in text and '2.0' in text for text in texts)
        assert not any('world shake' in text for text in texts)

    def test_both_shake_texts(self, surface, camera, font):
        """Both offsets non-zero show both lines."""
        camera.shake_effect = types.SimpleNamespace(offset=(3.0, 0.0))
        draw_camera(surface=surface, camera=camera, font=font, screen_shake_offset=(0.0, 2.0))
        texts = rendered_texts(font)
        assert any('world shake' in text for text in texts)
        assert any('screen shake' in text for text in texts)

    def test_mouse_text_drawn_next_to_cursor(self, surface, camera):
        """The mouse world text is blitted at the cursor plus (12, 12), not in the top-left."""
        marker_font = types.SimpleNamespace(render=lambda *args, **kwargs: marker_surface())
        camera.world_x = 50
        draw_camera(surface=surface, camera=camera, font=marker_font, mouse_position=(100, 100))
        assert surface.get_at((112, 112))[:3] == MARKER_COLOR
        assert surface.get_at((4, 4 + 2 * HUD_LINE_HEIGHT))[:3] != MARKER_COLOR

    def test_mouse_text_kept_inside_surface(self, surface, camera):
        """A cursor in the bottom-right corner keeps the text on the surface."""
        marker_font = types.SimpleNamespace(render=lambda *args, **kwargs: marker_surface())
        draw_camera(
            surface=surface,
            camera=camera,
            font=marker_font,
            mouse_position=(SURFACE_SIZE[0] - 1, SURFACE_SIZE[1] - 1),
        )
        assert surface.get_at((SURFACE_SIZE[0] - 2, SURFACE_SIZE[1] - 2))[:3] == MARKER_COLOR

    def test_screen_shake_does_not_change_mouse_world_value(self, surface, camera, font):
        """The mouse world value is camera.world + mouse, unshaken."""
        camera.world_x = 50
        draw_camera(
            surface=surface,
            camera=camera,
            font=font,
            mouse_position=(10, 5),
            screen_shake_offset=(7.0, 7.0),
        )
        assert any('(60, 5)' in text for text in rendered_texts(font))


class TestPerformancePanel:
    """FPS text, the frame-time graph and the optional lines."""

    @staticmethod
    def _red_pixels_for_frame(font, *, frame_seconds):
        frame_surface = pygame.Surface(SURFACE_SIZE)
        overlay = DebugOverlay(visible=True)
        overlay.record_frame(frame_seconds=frame_seconds)
        draw_performance(surface=frame_surface, overlay=overlay, font=font)
        return pixels_of_color(frame_surface, color=PURE_RED)

    def test_bar_over_target_frame_time_plus_tolerance_is_red(self, font):
        """At 60 FPS (16.67 ms, red above 17.67 ms) 18 ms is red; 17 ms and 16 ms are not."""
        assert SLOW_FRAME_TOLERANCE_MILLISECONDS == 1.0
        assert self._red_pixels_for_frame(font, frame_seconds=0.018) > 0
        assert self._red_pixels_for_frame(font, frame_seconds=0.017) == 0
        assert self._red_pixels_for_frame(font, frame_seconds=0.016) == 0

    def test_bar_exactly_at_target_plus_tolerance_is_not_red(self, font):
        """Red means strictly slower than the target frame time plus the tolerance."""
        boundary_milliseconds = MILLISECONDS_PER_SECOND / 60.0 + SLOW_FRAME_TOLERANCE_MILLISECONDS
        boundary_seconds = boundary_milliseconds / MILLISECONDS_PER_SECOND
        assert self._red_pixels_for_frame(font, frame_seconds=boundary_seconds) == 0

    def test_uncapped_has_no_red_bars(self, surface, font):
        """With no target FPS even a 40 ms frame is not red."""
        overlay = DebugOverlay(visible=True)
        overlay.record_frame(frame_seconds=0.040)
        draw_performance(surface=surface, overlay=overlay, font=font, target_fps=0.0)
        assert pixels_of_color(surface, color=PURE_RED) == 0
        assert pixels_of_color(surface, color=GRAPH_BAR_COLOR) > 0

    def test_target_line_row_for_sixty_and_none_when_uncapped(self, surface, font):
        """At 60 FPS the target line fills one row of the graph; uncapped has no line."""
        overlay = DebugOverlay(visible=True)
        draw_performance(surface=surface, overlay=overlay, font=font, target_fps=60.0)
        graph_left = SURFACE_SIZE[0] - 4 - 200
        graph_bottom = SURFACE_SIZE[1] - 4 - 60 - HUD_LINE_HEIGHT + 60
        line_y = graph_bottom - 1 - round(1000.0 / 60.0 * 60 / 50)
        assert all(
            surface.get_at((x, line_y))[:3] == TARGET_LINE_COLOR
            for x in range(graph_left, graph_left + 200)
        )
        assert not any('uncapped' in text for text in rendered_texts(font))

        font.render.reset_mock()
        uncapped_surface = pygame.Surface(SURFACE_SIZE)
        draw_performance(surface=uncapped_surface, overlay=overlay, font=font, target_fps=0.0)
        assert any('uncapped' in text for text in rendered_texts(font))
        assert pixels_of_color(uncapped_surface, color=TARGET_LINE_COLOR) == 0

    def test_target_line_stays_inside_graph_for_low_targets(self, surface, font):
        """At 10 FPS (100 ms) the graph ceiling grows so the line is still inside the graph."""
        draw_performance(
            surface=surface, overlay=DebugOverlay(visible=True), font=font, target_fps=10.0
        )
        graph_top = SURFACE_SIZE[1] - 4 - 60 - HUD_LINE_HEIGHT
        rows = [
            y
            for y in range(SURFACE_SIZE[1])
            if surface.get_at((SURFACE_SIZE[0] - 10, y))[:3] == TARGET_LINE_COLOR
        ]
        assert len(rows) == 1
        assert graph_top <= rows[0] < graph_top + 60

    def test_two_seconds_of_frames_fill_the_graph_width(self, surface, font):
        """The x-axis is time: 2 s of 60 FPS frames reach both edges of the graph."""
        overlay = DebugOverlay(visible=True)
        for _ in range(120):
            overlay.record_frame(frame_seconds=1 / 60)
        draw_performance(surface=surface, overlay=overlay, font=font)
        graph_left = SURFACE_SIZE[0] - 4 - 200
        bottom_row = SURFACE_SIZE[1] - 4 - HUD_LINE_HEIGHT - 1
        bar_colors = {GRAPH_BAR_COLOR, PURE_RED}
        assert surface.get_at((graph_left, bottom_row))[:3] in bar_colors
        assert surface.get_at((graph_left + 199, bottom_row))[:3] in bar_colors

    def test_bar_width_is_proportional_to_frame_time(self, surface, font):
        """A 50 ms hitch spans 50/2000 of the 200 px graph (5 columns) and is drawn red."""
        overlay = DebugOverlay(visible=True)
        for _ in range(60):
            overlay.record_frame(frame_seconds=0.016)
        overlay.record_frame(frame_seconds=0.050)
        for _ in range(55):
            overlay.record_frame(frame_seconds=0.016)
        draw_performance(surface=surface, overlay=overlay, font=font)
        graph_left = SURFACE_SIZE[0] - 4 - 200
        bottom_row = SURFACE_SIZE[1] - 4 - HUD_LINE_HEIGHT - 1
        red_columns = [
            x
            for x in range(graph_left, graph_left + 200)
            if surface.get_at((x, bottom_row))[:3] == PURE_RED
        ]
        assert 5 <= len(red_columns) <= 6
        assert red_columns == list(range(red_columns[0], red_columns[0] + len(red_columns)))

    def test_short_history_is_drawn_against_the_right_edge(self, surface, font):
        """With under 2 s recorded, bars end at the right edge (newest); the left is empty."""
        overlay = DebugOverlay(visible=True)
        for _ in range(30):
            overlay.record_frame(frame_seconds=1 / 60)
        draw_performance(surface=surface, overlay=overlay, font=font)
        graph_left = SURFACE_SIZE[0] - 4 - 200
        bottom_row = SURFACE_SIZE[1] - 4 - HUD_LINE_HEIGHT - 1
        assert surface.get_at((graph_left + 199, bottom_row))[:3] == GRAPH_BAR_COLOR
        assert surface.get_at((graph_left, bottom_row))[:3] != GRAPH_BAR_COLOR

    def test_graph_has_a_translucent_backing(self, surface, font):
        """The graph area is dimmed so its extent is visible even where no bar is drawn."""
        surface.fill((200, 200, 200))
        draw_performance(surface=surface, overlay=DebugOverlay(visible=True), font=font)
        graph_left = SURFACE_SIZE[0] - 4 - 200
        graph_top = SURFACE_SIZE[1] - 4 - 60 - HUD_LINE_HEIGHT
        dimmed = surface.get_at((graph_left + 100, graph_top + 2))[:3]
        assert all(0 < channel < 200 for channel in dimmed)

    def test_frame_time_readout_from_last_frame(self, surface, font):
        """The last recorded frame is shown with one decimal; none recorded shows no readout."""
        overlay = DebugOverlay(visible=True)
        draw_performance(surface=surface, overlay=overlay, font=font)
        assert not any(text.startswith('frame:') for text in rendered_texts(font))
        overlay.record_frame(frame_seconds=0.0165)
        draw_performance(surface=surface, overlay=overlay, font=font)
        assert 'frame: 16.5 ms' in rendered_texts(font)

    def test_voice_line_only_when_count_given(self, surface, font):
        """The voices line appears only when an audio snapshot is supplied."""
        overlay = DebugOverlay(visible=True)
        draw_performance(surface=surface, overlay=overlay, font=font, audio=None)
        assert not any('voices' in text for text in rendered_texts(font))
        draw_performance(surface=surface, overlay=overlay, font=font, audio=audio_snapshot(live=3))
        assert any('voices: 3' in text for text in rendered_texts(font))

    def test_rumble_line_only_when_a_level_is_positive(self, surface, font):
        """The rumble line appears only when either motor level is above zero."""
        overlay = DebugOverlay(visible=True)
        draw_performance(surface=surface, overlay=overlay, font=font, rumble_levels=(0.0, 0.0))
        assert not any('rumble' in text for text in rendered_texts(font))
        draw_performance(surface=surface, overlay=overlay, font=font, rumble_levels=(0.0, 0.5))
        assert any('rumble' in text for text in rendered_texts(font))

    def test_footnote_mentions_overlay_drawing(self, surface, font):
        """The footnote warns that overlay drawing is included in the timings."""
        draw_performance(surface=surface, overlay=DebugOverlay(visible=True), font=font)
        assert any('overlay drawing included' in text for text in rendered_texts(font))


class TestModeLine:
    """The top-centre mode line."""

    @pytest.mark.parametrize(
        ('panel', 'title'),
        [
            (DebugPanel.ALL, 'All'),
            (DebugPanel.COLLISION, 'Collision'),
            (DebugPanel.PHYSICS, 'Physics'),
            (DebugPanel.CAMERA, 'Camera'),
            (DebugPanel.PERFORMANCE, 'Performance'),
            (DebugPanel.AI, 'AI'),
        ],
    )
    def test_text_names_the_panel(self, surface, font, panel, title):
        """The mode line names the panel and the keys."""
        draw_mode_line(surface=surface, font=font, panel=panel)
        assert rendered_texts(font) == [f'DEBUG: {title} (F3 off, F4 next)']

    def test_drawn_horizontally_centred(self, surface, mocker):
        """The text is blitted so that it is centred on the surface."""
        text_surface = pygame.Surface((100, 10))
        text_surface.fill((255, 255, 255))
        mock_font = mocker.Mock()
        mock_font.render.return_value = text_surface
        draw_mode_line(surface=surface, font=mock_font, panel=DebugPanel.ALL)
        # The text sits TEXT_BACKING_PADDING below the top edge so its backing stays on screen.
        text_row = TEXT_BACKING_PADDING + 1
        assert surface.get_at((SURFACE_SIZE[0] // 2, text_row))[:3] == (255, 255, 255)
        assert surface.get_at((SURFACE_SIZE[0] // 2 - 60, text_row)) == BLACK

    def test_names_the_inspected_scene_when_given(self, surface, font):
        """The mode line says which paused scene the overlay is showing."""
        draw_mode_line(
            surface=surface, font=font, panel=DebugPanel.ALL, inspected_scene_label='Keep'
        )
        assert rendered_texts(font) == ['DEBUG: All (F3 off, F4 next) | paused: Keep']

    def test_text_has_a_translucent_dark_backing(self, surface, mocker):
        """Debug text is drawn over a dark backing that dims, but does not hide, the game."""
        surface.fill((200, 200, 200))
        text_surface = pygame.Surface((100, 10), pygame.SRCALPHA)  # fully transparent text
        mock_font = mocker.Mock()
        mock_font.render.return_value = text_surface
        draw_mode_line(surface=surface, font=mock_font, panel=DebugPanel.ALL)
        dimmed = surface.get_at((SURFACE_SIZE[0] // 2, TEXT_BACKING_PADDING + 1))[:3]
        assert all(0 < channel < 200 for channel in dimmed)


class HookScene:
    """A scene with a debug hook and a camera."""

    def __init__(self, *, camera, sprites=()):
        """Initialize the test double."""
        self.camera = camera
        self.all_sprites = list(sprites)
        self.collisions = CollisionManager()
        self.debug_calls = []

    def debug_draw(self, surface, camera):
        """Record the call."""
        self.debug_calls.append((surface, camera))


class RaisingHookScene(HookScene):
    """A scene whose debug hook records the call and fails."""

    @override
    def debug_draw(self, surface, camera):
        """Record the call and fail.

        Raises:
            RuntimeError: Always.

        """
        self.debug_calls.append((surface, camera))
        message = 'scene hook failure'
        raise RuntimeError(message)


class HookSprite:
    """A sprite with a debug hook."""

    def __init__(self):
        """Initialize the test double."""
        self.rect = pygame.Rect(0, 0, 10, 10)
        self.debug_calls = []

    def debug_draw(self, surface, camera):
        """Record the call."""
        self.debug_calls.append((surface, camera))


class PlainSprite:
    """A sprite without a debug hook."""

    def __init__(self):
        """Initialize the test double."""
        self.rect = pygame.Rect(30, 30, 10, 10)


class PhysicsPlainSprite(PlainSprite):
    """A plain sprite in the world with a physics body, drawn or not (``dirty``)."""

    def __init__(self, *, world_x: float, world_y: float, physics: object, dirty: int) -> None:
        """Place it with its body."""
        super().__init__()
        self.world_x = world_x
        self.world_y = world_y
        self.physics = physics
        self.dirty = dirty


class RaisingSprite(HookSprite):
    """A sprite whose hook raises."""

    def debug_draw(self, surface, camera):
        """Record the call and fail.

        Raises:
            RuntimeError: Always.

        """
        self.debug_calls.append((surface, camera))
        message = 'hook failure'
        raise RuntimeError(message)


def draw_overlay(*, overlay, surface, scene, mouse_position=(1, 1)):
    """Call DebugOverlay.draw exactly as the scene manager will.

    Returns:
        None.

    """
    return overlay.draw(
        surface,
        scene=scene,
        screen_offset=(0, 0),
        frame_info=build_frame_info(mouse_position=mouse_position),
    )


class TestOverlayDraw:
    """DebugOverlay.draw: hooks, lazy font and read-only behaviour."""

    def test_hooks_called_once_with_surface_and_camera(self, surface, camera):
        """The scene hook and the hooked sprite are called; the plain sprite is skipped."""
        hooked = HookSprite()
        scene = HookScene(camera=camera, sprites=[hooked, PlainSprite()])
        draw_overlay(overlay=DebugOverlay(visible=True), surface=surface, scene=scene)
        assert scene.debug_calls == [(surface, camera)]
        assert hooked.debug_calls == [(surface, camera)]

    def test_no_hooks_in_performance_mode(self, surface, camera):
        """PERFORMANCE mode calls no hook."""
        hooked = HookSprite()
        scene = HookScene(camera=camera, sprites=[hooked])
        overlay = DebugOverlay(visible=True)
        overlay.panel = DebugPanel.PERFORMANCE
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        assert scene.debug_calls == []
        assert hooked.debug_calls == []

    @pytest.mark.parametrize('panel', [DebugPanel.COLLISION, DebugPanel.PHYSICS, DebugPanel.CAMERA])
    def test_single_panel_mode_skips_the_performance_panel(self, surface, camera, mocker, panel):
        """A mode other than ALL or PERFORMANCE draws no performance panel, but the mode line."""
        performance_panel = mocker.spy(panels_module, 'draw_performance_panel')
        mode_line = mocker.spy(panels_module, 'draw_mode_line')
        overlay = DebugOverlay(visible=True)
        overlay.panel = panel
        draw_overlay(overlay=overlay, surface=surface, scene=HookScene(camera=camera))
        performance_panel.assert_not_called()
        mode_line.assert_called_once()

    def test_raising_hook_logged_once_and_disabled(self, surface, camera, mocker):
        """A hook that raises is logged once, disabled, and the draw keeps going."""
        mock_log = mocker.patch.object(overlay_module, 'log')
        raising = RaisingSprite()
        scene = HookScene(camera=camera, sprites=[raising])
        overlay = DebugOverlay(visible=True)
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        assert len(raising.debug_calls) == 1
        assert mock_log.exception.call_count == 1
        assert len(scene.debug_calls) == 2  # the healthy hook is unaffected

    def test_raising_scene_hook_is_disabled_too(self, surface, camera, mocker):
        """A scene whose own hook raises is logged once and not called again."""
        mock_log = mocker.patch.object(overlay_module, 'log')
        scene = RaisingHookScene(camera=camera)
        overlay = DebugOverlay(visible=True)
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        assert len(scene.debug_calls) == 1
        assert mock_log.exception.call_count == 1

    def test_font_created_once_across_draws(self, surface, camera, mocker):
        """The font is created lazily, on the first draw only."""
        real_font = pygame.font.Font(None, 16)
        mock_font_class = mocker.patch.object(pygame.font, 'Font', return_value=real_font)
        overlay = DebugOverlay(visible=True)
        scene = HookScene(camera=camera)
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        draw_overlay(overlay=overlay, surface=surface, scene=scene)
        assert mock_font_class.call_count == 1

    def test_full_overlay_draws_with_real_font(self, surface, camera):
        """Drawing every panel with a real font draws pixels and does not raise."""
        camera.set_bounds(min_x=0)
        scene = HookScene(camera=camera, sprites=[PlainSprite()])
        draw_overlay(overlay=DebugOverlay(visible=True), surface=surface, scene=scene)
        assert non_black_pixel_count(surface, area=surface.get_rect()) > 0

    def test_draw_is_read_only(self, surface, camera):
        """Drawing changes no sprite rect, physics state or camera position."""
        body = types.SimpleNamespace(
            velocity_x=50.0, velocity_y=-10.0, world_x=5.0, world_y=6.0, on_ground=True
        )
        sprite = PhysicsPlainSprite(world_x=5.0, world_y=6.0, physics=body, dirty=0)
        camera.world_x = 12.0
        scene = HookScene(camera=camera, sprites=[sprite])
        before = (
            sprite.rect.copy(),
            vars(body).copy(),
            (camera.world_x, camera.world_y),
            sprite.dirty,
        )
        draw_overlay(overlay=DebugOverlay(visible=True), surface=surface, scene=scene)
        after = (
            sprite.rect.copy(),
            vars(body).copy(),
            (camera.world_x, camera.world_y),
            sprite.dirty,
        )
        assert after == before
        assert camera.has_been_applied is False


class TestRenderedTextCache:
    """A line of overlay text is rendered once, then redrawn from the cache until it changes."""

    def test_an_unchanged_frame_renders_no_text_again(self, surface, font):
        """Drawing the same panel twice renders each line once (a browser pays for each render)."""
        overlay = DebugOverlay(visible=True)
        draw_performance(surface=surface, overlay=overlay, font=font, audio=audio_snapshot(live=3))
        first_frame_renders = font.render.call_count
        assert first_frame_renders > 0

        draw_performance(surface=surface, overlay=overlay, font=font, audio=audio_snapshot(live=3))

        assert font.render.call_count == first_frame_renders

    def test_changed_text_is_rendered_again(self, surface, font):
        """A line whose text changed (the voice count) renders; the lines that did not do not."""
        overlay = DebugOverlay(visible=True)
        draw_performance(surface=surface, overlay=overlay, font=font, audio=audio_snapshot(live=3))
        font.render.reset_mock()

        draw_performance(surface=surface, overlay=overlay, font=font, audio=audio_snapshot(live=4))

        assert rendered_texts(font) == ['voices: 4']

    def test_same_text_in_another_color_is_a_different_line(self, font):
        """The color is part of the key: the same words in two colors render twice."""
        red = panels_module._rendered_text(font=font, text='hit', color=(255, 0, 0))
        green = panels_module._rendered_text(font=font, text='hit', color=(0, 255, 0))
        again = panels_module._rendered_text(font=font, text='hit', color=(255, 0, 0))

        assert font.render.call_count == len(('red', 'green'))
        assert again is red
        assert green is not red

    def test_another_font_is_a_different_line(self, font, mocker):
        """The font is part of the key: two fonts never share a rendered line."""
        other_font = mocker.Mock()
        other_font.render.side_effect = lambda *args, **kwargs: pygame.Surface((4, 4))

        first = panels_module._rendered_text(font=font, text='hit', color=(255, 0, 0))
        second = panels_module._rendered_text(font=other_font, text='hit', color=(255, 0, 0))

        assert first is not second

    def test_the_cache_is_bounded(self, font):
        """Text that changes every frame (a counter) cannot grow the cache without limit."""
        for number in range(panels_module.RENDERED_TEXT_CACHE_LIMIT * 3):
            panels_module._rendered_text(font=font, text=f'frame {number}', color=(255, 0, 0))

        cache = current_context().value(slot=panels_module.RENDERED_TEXT_SLOT)
        assert len(cache) <= panels_module.RENDERED_TEXT_CACHE_LIMIT


class TestBackingSurfaceCache:
    """Translucent backings are reused by size instead of allocated every frame."""

    def test_same_size_returns_the_same_filled_surface(self):
        """Two requests for a 200x60 backing share one surface, filled with the backing colour."""
        from glitchygames.debug import panels

        first = panels._backing_surface((200, 60))
        second = panels._backing_surface((200, 60))
        assert first is second
        assert tuple(first.get_at((10, 10))) == panels.TEXT_BACKING_COLOR
        assert panels._backing_surface((20, 6)) is not first

    def test_cache_is_bounded(self):
        """Many distinct text sizes cannot grow the cache without limit."""
        from glitchygames.debug import panels

        for width in range(1, 400):
            panels._backing_surface((width, 16))
        assert len(panels._BACKING_SURFACES) <= panels.BACKING_SURFACE_CACHE_LIMIT
