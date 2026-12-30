"""Tests for Camera2D viewport system."""

import pygame
import pytest

from glitchygames.camera import Camera2D, TileAxes
from glitchygames.display_mode import set_display_mode
from glitchygames.effects.shake import Shake, ShakeAxis, ShakeStyle

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


class TestCamera2DApply:
    """World-to-screen coordinate conversion."""

    def test_apply_at_origin(self):
        """At camera origin, world coords equal screen coords."""
        camera = Camera2D(screen_width=800, screen_height=600)
        assert camera.apply(0.0, 0.0) == (0, 0)
        assert camera.apply(100.0, 200.0) == (100, 200)

    def test_apply_with_camera_offset(self):
        """Objects shift left/up by camera position."""
        camera = Camera2D(screen_width=800, screen_height=600)
        camera.world_x = 100.0
        camera.world_y = 50.0
        assert camera.apply(150.0, 75.0) == (50, 25)

    def test_apply_rounds_to_pixels(self):
        """Subpixel world coordinates are rounded to integer screen coords."""
        camera = Camera2D(screen_width=800, screen_height=600)
        camera.world_x = 0.3
        assert camera.apply(10.0, 0.0) == (10, 0)


class TestCamera2DHasBeenApplied:
    """Tracking whether any sprite is positioned through the camera."""

    def test_flips_on_first_apply(self):
        camera = Camera2D(screen_width=800, screen_height=600)
        assert camera.has_been_applied is False
        camera.apply(1.0, 2.0)
        assert camera.has_been_applied is True

    def test_world_to_screen_does_not_flip(self):
        """world_to_screen is for read-only tools and never marks the camera as applied."""
        camera = Camera2D(screen_width=800, screen_height=600)
        camera.world_to_screen(1.0, 2.0)
        assert camera.has_been_applied is False


class TestCamera2DUpdate:
    """Smooth follow behavior."""

    def test_moves_toward_target(self):
        """Camera moves toward target position over time."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=0.5)
        camera.update(target_x=500.0, target_y=300.0, dt=1.0 / 60.0)
        assert camera.world_x > 0.0
        assert camera.world_y > 0.0

    def test_smooth_factor_one_snaps(self):
        """With smooth_factor=1.0, camera snaps instantly to target."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=1.0)
        camera.update(target_x=500.0, target_y=300.0, dt=1.0 / 60.0)
        assert camera.world_x == pytest.approx(500.0, abs=0.1)
        assert camera.world_y == pytest.approx(300.0, abs=0.1)

    def test_lead_offset_applied(self):
        """Lead offsets the target so the tracked object isn't at viewport edge."""
        camera = Camera2D(
            screen_width=800,
            screen_height=600,
            smooth_factor=1.0,
            lead_x=250.0,
            lead_y=100.0,
        )
        camera.update(target_x=500.0, target_y=300.0, dt=1.0 / 60.0)
        # Target 500 minus lead 250 = 250
        assert camera.world_x == pytest.approx(250.0, abs=0.1)
        assert camera.world_y == pytest.approx(200.0, abs=0.1)

    def test_converges_over_multiple_frames(self):
        """Camera converges to target over many frames."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=0.1)
        for _ in range(300):
            camera.update(target_x=500.0, target_y=0.0, dt=1.0 / 60.0)
        assert camera.world_x == pytest.approx(500.0, abs=0.5)


class TestCamera2DBounds:
    """World bounds clamping."""

    def test_min_x_clamp(self):
        """Camera doesn't scroll left past min_x."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=1.0)
        camera.set_bounds(min_x=0.0)
        camera.update(target_x=-100.0, target_y=0.0, dt=1.0 / 60.0)
        assert camera.world_x == 0.0

    def test_min_y_clamp(self):
        """Camera doesn't scroll up past min_y."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=1.0)
        camera.set_bounds(min_y=0.0)
        camera.update(target_x=0.0, target_y=-100.0, dt=1.0 / 60.0)
        assert camera.world_y == 0.0

    def test_max_x_clamp(self):
        """Camera doesn't scroll right past max_x."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=1.0)
        camera.set_bounds(max_x=1000.0)
        camera.update(target_x=2000.0, target_y=0.0, dt=1.0 / 60.0)
        assert camera.world_x == 1000.0

    def test_no_bounds_by_default(self):
        """Without bounds, camera can go anywhere."""
        camera = Camera2D(screen_width=800, screen_height=600, smooth_factor=1.0)
        camera.update(target_x=-500.0, target_y=-300.0, dt=1.0 / 60.0)
        assert camera.world_x < 0.0
        assert camera.world_y < 0.0

    def test_bounds_property_reports_configured_edges(self):
        """Bounds returns (min_x, min_y, max_x, max_y), with None for unbounded edges."""
        camera = Camera2D(screen_width=200, screen_height=100)
        assert camera.bounds == (None, None, None, None)
        camera.set_bounds(min_x=0.0, max_x=400.0)
        assert camera.bounds == (0.0, None, 400.0, None)


class TestCamera2DVisibility:
    """Viewport visibility culling."""

    def test_onscreen_object_visible(self):
        """Object within viewport is visible."""
        camera = Camera2D(screen_width=800, screen_height=600)
        assert camera.is_visible(world_x=100.0, width=50.0) is True

    def test_offscreen_left_not_visible(self):
        """Object far to the left is not visible."""
        camera = Camera2D(screen_width=800, screen_height=600)
        camera.world_x = 1000.0
        assert camera.is_visible(world_x=0.0, width=50.0) is False

    def test_offscreen_right_not_visible(self):
        """Object far to the right is not visible."""
        camera = Camera2D(screen_width=800, screen_height=600)
        assert camera.is_visible(world_x=2000.0, width=50.0) is False

    def test_margin_allows_near_edge(self):
        """Objects just outside the viewport are visible within the margin."""
        camera = Camera2D(
            screen_width=800,
            screen_height=600,
            visibility_margin=100.0,
        )
        # Object at x=-90 with width=50 is within 100px margin of left edge
        assert camera.is_visible(world_x=-90.0, width=50.0) is True

    def test_x_only_check_when_no_height(self):
        """With height=0, only X-axis is checked (backward compatible)."""
        camera = Camera2D(screen_width=800, screen_height=600)
        # Object in X range but way off in Y -- still visible with height=0
        assert camera.is_visible(world_x=100.0, width=50.0, world_y=9999.0) is True

    def test_y_check_when_height_provided(self):
        """With height > 0, both axes are checked."""
        camera = Camera2D(screen_width=800, screen_height=600)
        # Object in X range but way off in Y
        assert (
            camera.is_visible(
                world_x=100.0,
                width=50.0,
                world_y=9999.0,
                height=50.0,
            )
            is False
        )


class TestCamera2DParallax:
    """Parallax layers follow the camera (regression for BUGS.md #21)."""

    @staticmethod
    def _add_recording_layer(camera, mocker):
        if not pygame.get_init():
            pygame.init()
        layer = camera.add_background_layer(
            scroll_factor=0.5,
            draw_function=lambda surface, offset_x, offset_y: None,
            layer_depth=0,
            groups=pygame.sprite.LayeredDirty(),
        )
        return mocker.patch.object(layer, 'update_scroll')

    def test_update_scrolls_parallax_layers(self, mocker):
        """update() passes the new camera position to every parallax layer."""
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        update_scroll = self._add_recording_layer(camera, mocker)
        camera.update(target_x=300.0, target_y=40.0, dt=1.0 / 60.0)
        update_scroll.assert_called_once_with(
            pytest.approx(camera.world_x), pytest.approx(camera.world_y)
        )

    def test_snap_to_scrolls_parallax_layers_once(self, mocker):
        """snap_to() updates each layer exactly once (the duplicate loop is gone)."""
        camera = Camera2D(screen_width=200, screen_height=100)
        update_scroll = self._add_recording_layer(camera, mocker)
        camera.snap_to(target_x=120.0, target_y=30.0)
        update_scroll.assert_called_once_with(120.0, 30.0)


class RecordingDrawFunction:
    """A real layer draw function: records each call and draws whatever the game state says.

    The marker's color comes from `color` (game state the camera knows nothing about), so a
    layer that redraws after it changes shows the new color, and one that did not keeps the old.
    """

    def __init__(self) -> None:
        """Start with no calls recorded and a red marker."""
        self.calls: list[tuple[float, float]] = []
        self.color = (200, 40, 40)

    def __call__(self, surface: pygame.Surface, offset_x: float, offset_y: float) -> None:
        self.calls.append((offset_x, offset_y))
        pygame.draw.rect(surface, self.color, (round(offset_x) % 150, round(offset_y) % 60, 20, 20))


def _add_layer(*, camera, scroll_factor, animated=False):
    """Add a layer drawn by a RecordingDrawFunction; return (layer, draw function, group)."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(200, 100))
    draw_function = RecordingDrawFunction()
    group = pygame.sprite.LayeredDirty()
    layer = camera.add_background_layer(
        scroll_factor=scroll_factor,
        draw_function=draw_function,
        layer_depth=0,
        groups=group,
        animated=animated,
    )
    return layer, draw_function, group


def _rendered_pixels(group) -> bytes:
    """Draw the layer group onto a fresh opaque surface and return its RGBA pixels."""
    target = pygame.Surface((200, 100), depth=32)
    target.fill((0, 0, 0))
    group.draw(target)
    return pygame.image.tobytes(target, 'RGBA')


class GradientDrawFunction:
    """Paints every pixel of the surface opaque (a vertical gradient), as an opaque layer must."""

    def __call__(self, surface, _offset_x, _offset_y):
        for row in range(surface.get_height()):
            surface.fill((row * 2 % 256, 90, 200 - row % 100), (0, row, surface.get_width(), 1))


def _opaque_options_layer(*, camera, opaque, **options):
    """Add a static GradientDrawFunction layer; return (layer, group)."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(200, 100))
    group = pygame.sprite.LayeredDirty()
    layer = camera.add_background_layer(
        scroll_factor=0.0,
        draw_function=GradientDrawFunction(),
        layer_depth=0,
        groups=group,
        opaque=opaque,
        **options,
    )
    return layer, group


class TestParallaxLayerOpaque:
    """An opaque layer has no per-pixel alpha: the browser's pygame blits those ~21x slower."""

    def test_a_layer_is_transparent_by_default(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _draw_function, _group = _add_layer(camera=camera, scroll_factor=0.5)

        assert layer.image.get_flags() & pygame.SRCALPHA

    def test_an_opaque_layer_has_no_per_pixel_alpha(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _opaque_options_layer(camera=camera, opaque=True)

        assert not layer.image.get_flags() & pygame.SRCALPHA

    def test_an_opaque_layer_shows_the_pixels_a_transparent_one_shows(self):
        opaque_camera = Camera2D(screen_width=200, screen_height=100)
        _opaque_layer, opaque_group = _opaque_options_layer(camera=opaque_camera, opaque=True)
        plain_camera = Camera2D(screen_width=200, screen_height=100)
        _plain_layer, plain_group = _opaque_options_layer(camera=plain_camera, opaque=False)

        assert _rendered_pixels(opaque_group) == _rendered_pixels(plain_group)

    def test_an_opaque_layer_redrawn_by_a_moved_camera_shows_the_new_drawing(self):
        """The redraw does not clear to transparent: the draw function covers every pixel."""
        camera = Camera2D(screen_width=200, screen_height=100)
        group = pygame.sprite.LayeredDirty()
        _opaque_options_layer(camera=camera, opaque=True)  # makes sure a display exists
        function = RecordingDrawFunction()
        layer = camera.add_background_layer(
            scroll_factor=0.5,
            draw_function=function,
            layer_depth=0,
            groups=group,
            opaque=True,
        )
        camera.snap_to(target_x=100.0, target_y=0.0)

        assert function.calls == [(50.0, 0.0)]
        assert not layer.image.get_flags() & pygame.SRCALPHA

    def test_an_opaque_banded_layer_is_not_checked_against_its_band(self):
        """Its surface has no transparent pixels, so verify_band has nothing to look for."""
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _opaque_options_layer(
            camera=camera, opaque=True, band=BAND, verify_band=True
        )

        assert layer.band == BAND

    def test_an_opaque_layer_cannot_reuse_tiles(self):
        """Tiles are composed by adding alpha pixels onto a transparent surface."""
        camera = Camera2D(screen_width=200, screen_height=100)
        _opaque_options_layer(camera=camera, opaque=False)  # makes sure a display exists

        with pytest.raises(ValueError, match='opaque'):
            camera.add_background_layer(
                scroll_factor=0.5,
                draw_function=GradientDrawFunction(),
                layer_depth=0,
                groups=pygame.sprite.LayeredDirty(),
                opaque=True,
                reuse_tiles=TileAxes.X,
            )


class HardEdgedDrawFunction:
    """A real hard-edged layer: opaque fills on transparency, moving with the offset."""

    def __call__(self, surface, offset_x, _offset_y):
        left = round(offset_x) % 150
        pygame.draw.rect(surface, (200, 40, 40, 255), (left, 10, 30, 30))
        pygame.draw.rect(surface, (30, 160, 70, 255), (left + 17, 25, 40, 30))


class PartlyTransparentDrawFunction:
    """A layer that draws one pixel at alpha 128, between transparent and opaque."""

    def __call__(self, surface, _offset_x, _offset_y):
        surface.fill((200, 40, 40, 255), (0, 0, 10, 10))
        surface.set_at((50, 50), (10, 20, 30, 128))


def _hard_edged_layer(*, camera, draw_function=None, hard_edged=True, **options):
    """Add a layer over a display; return (layer, group)."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(200, 100))
    group = pygame.sprite.LayeredDirty()
    layer = camera.add_background_layer(
        scroll_factor=0.5,
        draw_function=draw_function or HardEdgedDrawFunction(),
        layer_depth=0,
        groups=group,
        hard_edged=hard_edged,
        **options,
    )
    return layer, group


def _rendered_over_gradient(group) -> bytes:
    """Draw the group over a gradient (so the blend decides every edge pixel's color)."""
    target = pygame.Surface((200, 100), depth=32)
    GradientDrawFunction()(target, 0.0, 0.0)
    group.draw(target)
    return pygame.image.tobytes(target, 'RGB')


class TestParallaxLayerHardEdged:
    """A hard-edged layer is blitted with the SDL2 blend: ~8x faster in the browser."""

    def test_a_layer_blits_with_the_default_blend_by_default(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _hard_edged_layer(camera=camera, hard_edged=False)

        assert layer.blendmode == 0
        assert not layer.hard_edged

    def test_a_hard_edged_layer_blits_with_the_sdl2_blend(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _hard_edged_layer(camera=camera)

        assert layer.blendmode == pygame.BLEND_ALPHA_SDL2
        assert layer.hard_edged

    def test_a_hard_edged_layer_shows_the_default_blends_pixels_at_every_camera_x(self):
        plain_camera = Camera2D(screen_width=200, screen_height=100)
        _plain, plain_group = _hard_edged_layer(camera=plain_camera, hard_edged=False)
        hard_camera = Camera2D(screen_width=200, screen_height=100)
        _hard, hard_group = _hard_edged_layer(camera=hard_camera)

        for camera_x in range(0, 700, 3):
            plain_camera.snap_to(target_x=float(camera_x), target_y=0.0)
            hard_camera.snap_to(target_x=float(camera_x), target_y=0.0)
            assert _rendered_over_gradient(hard_group) == _rendered_over_gradient(plain_group)

    def test_a_hard_edged_banded_layer_with_tiles_shows_the_default_blends_pixels(self):
        options = {'band': BAND, 'verify_band': True, 'reuse_tiles': TileAxes.X}
        plain_camera = Camera2D(screen_width=200, screen_height=100)
        _plain, plain_group = _hard_edged_layer(
            camera=plain_camera,
            hard_edged=False,
            draw_function=HardEdgedBandDrawFunction(),
            **options,
        )
        hard_camera = Camera2D(screen_width=200, screen_height=100)
        hard, hard_group = _hard_edged_layer(
            camera=hard_camera, draw_function=HardEdgedBandDrawFunction(), **options
        )

        for camera_x in range(0, 700, 5):
            plain_camera.snap_to(target_x=float(camera_x), target_y=0.0)
            hard_camera.snap_to(target_x=float(camera_x), target_y=0.0)
            assert _rendered_over_gradient(hard_group) == _rendered_over_gradient(plain_group)
        assert hard.tile_misses > 0

    def test_verifying_refuses_a_partly_transparent_pixel(self):
        camera = Camera2D(screen_width=200, screen_height=100)

        _hard_edged_layer(
            camera=camera, draw_function=PartlyTransparentDrawFunction(), verify_band=True
        )

        with pytest.raises(ValueError, match='hard_edged but drew 1 partly transparent'):
            camera.snap_to(target_x=100.0, target_y=0.0)

    def test_verifying_refuses_a_partly_transparent_pixel_in_a_banded_layer(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        band = pygame.Rect(0, 0, 200, 60)

        _hard_edged_layer(
            camera=camera,
            draw_function=PartlyTransparentDrawFunction(),
            verify_band=True,
            band=band,
        )

        with pytest.raises(ValueError, match='partly transparent'):
            camera.snap_to(target_x=100.0, target_y=0.0)

    def test_without_verifying_a_partly_transparent_pixel_is_not_checked(self):
        camera = Camera2D(screen_width=200, screen_height=100)

        layer, _group = _hard_edged_layer(
            camera=camera, draw_function=PartlyTransparentDrawFunction()
        )
        camera.snap_to(target_x=100.0, target_y=0.0)

        assert layer.hard_edged

    def test_a_partly_transparent_layer_that_is_not_hard_edged_verifies(self):
        camera = Camera2D(screen_width=200, screen_height=100)

        layer, _group = _hard_edged_layer(
            camera=camera,
            draw_function=PartlyTransparentDrawFunction(),
            hard_edged=False,
            verify_band=True,
        )
        camera.snap_to(target_x=100.0, target_y=0.0)

        assert layer.blendmode == 0

    def test_a_hard_edged_layer_still_checks_its_band(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        _hard_edged_layer(camera=camera, hard_edged=False)  # makes sure a display exists

        with pytest.raises(ValueError, match='outside its band'):
            _hard_edged_static_outside_band(camera=camera)

    def test_an_opaque_layer_cannot_be_hard_edged(self):
        """An opaque layer has no alpha to blend."""
        camera = Camera2D(screen_width=200, screen_height=100)

        with pytest.raises(ValueError, match='hard_edged'):
            _hard_edged_layer(camera=camera, opaque=True)


class HardEdgedBandDrawFunction:
    """Hard-edged fills inside BAND's rows, moving sideways with the offset."""

    def __call__(self, surface, offset_x, _offset_y):
        left = round(offset_x) % 150
        pygame.draw.rect(surface, (200, 40, 40, 255), (left, 55, 30, 10))
        pygame.draw.rect(surface, (30, 160, 70, 255), (left + 17, 60, 40, 20))


def _hard_edged_static_outside_band(*, camera):
    """Add a static hard-edged layer whose drawing is outside its band."""
    group = pygame.sprite.LayeredDirty()
    return camera.add_background_layer(
        scroll_factor=0.0,
        draw_function=HardEdgedDrawFunction(),
        layer_depth=0,
        groups=group,
        band=pygame.Rect(0, 80, 200, 10),
        verify_band=True,
        hard_edged=True,
    )


class TestParallaxLayerRedrawsOnlyOnChange:
    """A layer redraws when its offset changes; an animated layer redraws every frame."""

    def test_still_camera_does_not_redraw_a_scrolling_layer(self):
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        _layer, draw_function, _group = _add_layer(camera=camera, scroll_factor=0.5)

        camera.snap_to(target_x=100.0, target_y=20.0)
        camera.snap_to(target_x=100.0, target_y=20.0)
        camera.update(target_x=100.0, target_y=20.0, dt=1.0 / 60.0)
        camera.advance_shake(dt=1.0 / 60.0)

        assert draw_function.calls == [(50.0, 10.0)]

    def test_camera_move_within_the_same_pixel_does_not_redraw(self):
        """Layers scroll from the snapped camera, so a sub-pixel move changes no offset."""
        camera = Camera2D(screen_width=200, screen_height=100)
        _layer, draw_function, _group = _add_layer(camera=camera, scroll_factor=0.5)

        camera.snap_to(target_x=100.0, target_y=0.0)
        camera.snap_to(target_x=100.2, target_y=0.0)

        assert draw_function.calls == [(50.0, 0.0)]

    def test_moved_camera_redraws_a_scrolling_layer(self):
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        _layer, draw_function, _group = _add_layer(camera=camera, scroll_factor=0.5)

        camera.snap_to(target_x=100.0, target_y=0.0)
        camera.update(target_x=101.0, target_y=0.0, dt=1.0 / 60.0)

        assert draw_function.calls == [(50.0, 0.0), (50.5, 0.0)]

    def test_static_layer_draws_once(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, draw_function, _group = _add_layer(camera=camera, scroll_factor=0.0)

        camera.snap_to(target_x=100.0, target_y=0.0)
        camera.snap_to(target_x=300.0, target_y=0.0)

        assert draw_function.calls == [(0.0, 0.0)]
        assert layer.dirty == 1

    def test_animated_scrolling_layer_redraws_every_frame_on_a_still_camera(self):
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        layer, draw_function, _group = _add_layer(camera=camera, scroll_factor=0.5, animated=True)
        assert layer.animated is True

        camera.snap_to(target_x=100.0, target_y=0.0)
        camera.update(target_x=100.0, target_y=0.0, dt=1.0 / 60.0)
        camera.begin_frame()
        camera.advance_shake(dt=1.0 / 60.0)  # the engine's still-camera step: no aim, no shake

        assert draw_function.calls == [(50.0, 0.0)] * 3

    def test_animated_static_layer_redraws_every_frame(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, draw_function, _group = _add_layer(camera=camera, scroll_factor=0.0, animated=True)

        camera.snap_to(target_x=100.0, target_y=0.0)
        camera.advance_shake(dt=1.0 / 60.0)

        assert draw_function.calls == [(0.0, 0.0)] * 3
        assert layer.dirty == 2

    def test_still_frame_keeps_the_previous_frames_pixels(self):
        """Without a redraw the layer shows exactly what it drew last frame."""
        camera = Camera2D(screen_width=200, screen_height=100)
        _layer, draw_function, group = _add_layer(camera=camera, scroll_factor=0.5)
        camera.snap_to(target_x=100.0, target_y=20.0)
        first_frame_pixels = _rendered_pixels(group)

        draw_function.color = (40, 200, 40)  # a redraw now would draw green
        camera.snap_to(target_x=100.0, target_y=20.0)

        assert _rendered_pixels(group) == first_frame_pixels
        camera.snap_to(target_x=101.0, target_y=20.0)
        assert _rendered_pixels(group) != first_frame_pixels

    def test_animated_layer_shows_the_new_state_on_a_still_camera(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        _layer, draw_function, group = _add_layer(camera=camera, scroll_factor=0.5, animated=True)
        camera.snap_to(target_x=100.0, target_y=20.0)
        first_frame_pixels = _rendered_pixels(group)

        draw_function.color = (40, 200, 40)
        camera.snap_to(target_x=100.0, target_y=20.0)

        assert _rendered_pixels(group) != first_frame_pixels


class BandedDrawFunction:
    """A real layer draw function that draws a marker inside, and optionally outside, a band."""

    def __init__(self, *, leak_outside: bool = False) -> None:
        """Draw only inside the band, or also at the top row when leak_outside is set."""
        self.leak_outside = leak_outside

    def __call__(self, surface: pygame.Surface, offset_x: float, offset_y: float) -> None:
        pygame.draw.rect(surface, (200, 40, 40), (round(offset_x) % 150, 60, 20, 20))
        if self.leak_outside:
            surface.set_at((3, 0), (40, 200, 40, 255))


BAND = pygame.Rect(0, 50, 200, 40)


def _add_banded_layer(*, camera, draw_function, verify_band=False, band=BAND, scroll_factor=0.5):
    """Add a banded layer; return (layer, group)."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(200, 100))
    group = pygame.sprite.LayeredDirty()
    layer = camera.add_background_layer(
        scroll_factor=scroll_factor,
        draw_function=draw_function,
        layer_depth=0,
        groups=group,
        band=band,
        verify_band=verify_band,
    )
    return layer, group


class TestParallaxLayerBand:
    """A layer may declare the rows it ever draws into: only that band is cleared and blitted."""

    def test_banded_layer_shows_the_same_pixels_as_an_unbanded_one(self):
        banded_camera = Camera2D(screen_width=200, screen_height=100)
        _banded, banded_group = _add_banded_layer(
            camera=banded_camera, draw_function=BandedDrawFunction()
        )
        plain_camera = Camera2D(screen_width=200, screen_height=100)
        plain_layer, _function, plain_group = _add_layer(camera=plain_camera, scroll_factor=0.5)
        plain_layer.draw_function = BandedDrawFunction()
        for camera_x in (0.0, 41.0, 133.0, 142.0):
            banded_camera.snap_to(target_x=camera_x, target_y=0.0)
            plain_camera.snap_to(target_x=camera_x, target_y=0.0)
            assert _rendered_pixels(banded_group) == _rendered_pixels(plain_group)

    def test_band_is_the_layers_rect_and_source_rect(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _add_banded_layer(camera=camera, draw_function=BandedDrawFunction())

        assert layer.rect == BAND
        assert layer.source_rect == BAND

    def test_unbanded_layer_blits_its_whole_surface(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _draw_function, _group = _add_layer(camera=camera, scroll_factor=0.5)

        assert layer.rect == pygame.Rect(0, 0, 200, 100)
        assert layer.source_rect is None

    def test_update_scroll_never_touches_rows_outside_the_band(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _add_banded_layer(camera=camera, draw_function=BandedDrawFunction())
        layer.image.set_at((5, 5), (1, 2, 3, 255))

        camera.snap_to(target_x=40.0, target_y=0.0)

        assert layer.image.get_at((5, 5)) == (1, 2, 3, 255)

    def test_update_scroll_clears_the_band_before_drawing(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _add_banded_layer(camera=camera, draw_function=BandedDrawFunction())
        camera.snap_to(target_x=40.0, target_y=0.0)
        assert layer.image.get_at((20, 70)) == (200, 40, 40, 255)

        camera.snap_to(target_x=100.0, target_y=0.0)

        assert layer.image.get_at((20, 70)) == (0, 0, 0, 0)

    def test_a_draw_outside_the_band_fails_loudly_when_verified(self):
        """A static layer draws at construction, so the declaration is checked there."""
        camera = Camera2D(screen_width=200, screen_height=100)

        with pytest.raises(ValueError, match='outside its band'):
            _add_banded_layer(
                camera=camera,
                draw_function=BandedDrawFunction(leak_outside=True),
                verify_band=True,
                scroll_factor=0.0,
            )

    def test_a_scrolling_draw_outside_the_band_fails_on_the_scroll(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _add_banded_layer(
            camera=camera, draw_function=BandedDrawFunction(), verify_band=True
        )
        layer.draw_function = BandedDrawFunction(leak_outside=True)

        with pytest.raises(ValueError, match='outside its band'):
            camera.snap_to(target_x=40.0, target_y=0.0)

    def test_an_unverified_draw_outside_the_band_is_not_checked(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        layer, _group = _add_banded_layer(
            camera=camera, draw_function=BandedDrawFunction(leak_outside=True)
        )

        camera.snap_to(target_x=40.0, target_y=0.0)

        assert layer.image.get_at((3, 0)) == (40, 200, 40, 255)

    def test_a_band_outside_the_surface_is_refused(self):
        camera = Camera2D(screen_width=200, screen_height=100)

        with pytest.raises(ValueError, match='band'):
            _add_banded_layer(
                camera=camera,
                draw_function=BandedDrawFunction(),
                band=pygame.Rect(0, 80, 200, 40),
            )


class TranslatingDrawFunction:
    """A real layer draw function: a world of rectangles, a polygon and a half-clear tint.

    Every shape is placed at round(world - offset), so a fractional offset of 0.5 puts its ties
    at the mercy of round()'s half-to-even rule. ``scrolls_down`` moves the shapes with
    offset_y too (a layer for TileAxes.BOTH); ``fixed_marker`` adds a dot that does not scroll
    (a draw function that is NOT a translation, which tiles must not be used for).
    """

    def __init__(self, *, scrolls_down=False, fixed_marker=False) -> None:
        """Start with no calls counted."""
        self.scrolls_down = scrolls_down
        self.fixed_marker = fixed_marker
        self.calls = 0

    def __call__(self, surface: pygame.Surface, offset_x: float, offset_y: float) -> None:
        self.calls += 1
        shift_y = offset_y if self.scrolls_down else 0.0
        for world_x in range(-60, 700, 37):
            for world_y in range(-60, 400, 53) if self.scrolls_down else (40,):
                left = round(world_x - offset_x)
                top = round(world_y - shift_y)
                pygame.draw.rect(surface, (200, 40 + world_x % 200, 40, 255), (left, top, 23, 11))
                pygame.draw.polygon(
                    surface,
                    (30, 90, 200, 140),
                    [(left, top + 20), (left + 14, top + 20), (left + 7, top + 12)],
                )
        if self.fixed_marker:
            surface.set_at((5, 40), (255, 255, 255, 255))


def _pixels(surface: pygame.Surface) -> bytes:
    return pygame.image.tobytes(surface, 'RGBA')


def _tiled_layer(*, draw_function, axes, width=200, height=100, scroll_factor=0.5, **options):
    """Return (camera, layer) with a tiled layer, and a function giving a direct redraw."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(200, 100))
    camera = Camera2D(screen_width=width, screen_height=height)
    layer = camera.add_background_layer(
        scroll_factor=scroll_factor,
        draw_function=draw_function,
        layer_depth=0,
        groups=pygame.sprite.LayeredDirty(),
        reuse_tiles=axes,
        **options,
    )
    return camera, layer


def _tiles_differ_from_a_redraw(*, camera, layer, draw_function, camera_positions) -> int:
    """Count the camera positions where the layer's tiled image is not a direct redraw."""
    differing = 0
    for camera_x, camera_y in camera_positions:
        camera.snap_to(target_x=camera_x, target_y=camera_y)
        direct = pygame.Surface(layer.image.get_size(), pygame.SRCALPHA)
        offset_x, offset_y = layer._drawn_offset
        draw_function(direct, offset_x, offset_y)
        differing += _pixels(direct) != _pixels(layer.image)
    return differing


class TestParallaxLayerReusesTiles:
    """A layer whose drawing is a translation composes frames from tiles, pixel for pixel."""

    @pytest.mark.parametrize('scroll_factor', [0.5, 0.3, 0.7, 1.0, 0.1])
    @pytest.mark.parametrize('width', [200, 203])
    def test_x_tiles_equal_a_direct_redraw_at_every_position(self, scroll_factor, width):
        draw_function = TranslatingDrawFunction()
        camera, layer = _tiled_layer(
            draw_function=draw_function,
            axes=TileAxes.X,
            width=width,
            scroll_factor=scroll_factor,
        )
        positions = [(float(x), 7.0) for x in range(-30, 900, 1)]

        assert (
            _tiles_differ_from_a_redraw(
                camera=camera,
                layer=layer,
                draw_function=TranslatingDrawFunction(),
                camera_positions=positions,
            )
            == 0
        )

    @pytest.mark.parametrize('scroll_factor', [0.5, 0.3, 1.0])
    def test_both_axes_tiles_equal_a_direct_redraw(self, scroll_factor):
        draw_function = TranslatingDrawFunction(scrolls_down=True)
        camera, layer = _tiled_layer(
            draw_function=draw_function,
            axes=TileAxes.BOTH,
            height=101,
            scroll_factor=scroll_factor,
        )
        positions = [(float(x * 3), float(y * 5)) for x in range(-5, 120) for y in range(-4, 40, 7)]

        assert (
            _tiles_differ_from_a_redraw(
                camera=camera,
                layer=layer,
                draw_function=TranslatingDrawFunction(scrolls_down=True),
                camera_positions=positions,
            )
            == 0
        )

    def test_a_banded_layer_tiles_only_its_band_and_still_equals_a_redraw(self):
        band = pygame.Rect(0, 30, 200, 40)
        draw_function = TranslatingDrawFunction()
        camera, layer = _tiled_layer(
            draw_function=draw_function, axes=TileAxes.X, band=band, verify_band=True
        )

        assert (
            _tiles_differ_from_a_redraw(
                camera=camera,
                layer=layer,
                draw_function=TranslatingDrawFunction(),
                camera_positions=[(float(x), 0.0) for x in range(500)],
            )
            == 0
        )
        assert all(tile.get_height() == band.height for tile in layer._tiles.values())

    def test_a_draw_that_does_not_translate_is_caught(self):
        """The comparison can fail: a fixed marker is shifted by the tiles, a redraw keeps it."""
        camera, layer = _tiled_layer(
            draw_function=TranslatingDrawFunction(fixed_marker=True), axes=TileAxes.X
        )

        differing = _tiles_differ_from_a_redraw(
            camera=camera,
            layer=layer,
            draw_function=TranslatingDrawFunction(fixed_marker=True),
            camera_positions=[(float(x), 0.0) for x in range(400)],
        )

        assert differing > 0

    def test_the_draw_function_is_called_for_misses_only(self):
        """Count: a long walk draws a handful of tiles, not once per offset change."""
        draw_function = TranslatingDrawFunction()
        camera, layer = _tiled_layer(draw_function=draw_function, axes=TileAxes.X)
        offset_changes = 0
        for camera_x in range(0, 1000, 2):
            before = layer._drawn_offset
            camera.snap_to(target_x=float(camera_x), target_y=0.0)
            offset_changes += layer._drawn_offset != before

        assert offset_changes == 500
        assert draw_function.calls == layer.tile_misses
        assert layer.tile_misses < offset_changes / 10
        assert layer.tile_hits > 10 * layer.tile_misses

    def test_a_layer_without_tiles_draws_on_every_offset_change(self):
        draw_function = TranslatingDrawFunction()
        camera = Camera2D(screen_width=200, screen_height=100)
        plain_layer, _function, _group = _add_layer(camera=camera, scroll_factor=0.5)
        plain_layer.draw_function = draw_function
        for camera_x in range(0, 1000, 2):
            camera.snap_to(target_x=float(camera_x), target_y=0.0)

        assert draw_function.calls == 500

    def test_tiles_stay_within_the_byte_cap_oldest_first(self):
        draw_function = TranslatingDrawFunction()
        one_tile = 200 * 100 * 4
        camera, layer = _tiled_layer(
            draw_function=draw_function, axes=TileAxes.X, tile_cache_bytes=3 * one_tile
        )

        for camera_x in range(0, 3000, 5):
            camera.snap_to(target_x=float(camera_x), target_y=0.0)
            assert layer._tile_bytes <= 3 * one_tile
            assert layer._tile_bytes == sum(
                tile.get_width() * tile.get_height() * 4 for tile in layer._tiles.values()
            )

        assert len(layer._tiles) == 3

    def test_a_cap_smaller_than_a_tile_still_composes_correctly(self):
        camera, layer = _tiled_layer(
            draw_function=TranslatingDrawFunction(), axes=TileAxes.X, tile_cache_bytes=1
        )

        assert (
            _tiles_differ_from_a_redraw(
                camera=camera,
                layer=layer,
                draw_function=TranslatingDrawFunction(),
                camera_positions=[(float(x), 0.0) for x in range(0, 300, 3)],
            )
            == 0
        )

    def test_a_changed_offset_y_makes_new_tiles_for_x_tiles(self):
        draw_function = TranslatingDrawFunction()
        camera, layer = _tiled_layer(draw_function=draw_function, axes=TileAxes.X)
        camera.snap_to(target_x=10.0, target_y=0.0)
        misses = layer.tile_misses

        camera.snap_to(target_x=10.0, target_y=8.0)

        assert layer.tile_misses > misses

    @pytest.mark.parametrize(
        ('scroll_factor', 'camera_x'),
        [
            (1.0, -7),  # a negative offset: a tile's origin is farther from zero than the offset
            (0.7, 45),  # offset 31.499999999999996: a fraction just under the tie at 0.5
            (1.0000000000001, 3),  # 3.0000000000003: a fraction just over a whole number
            (0.99999999999999, 3),  # 2.99999999999997: a fraction just under one
        ],
    )
    def test_an_offset_at_a_rounding_threshold_is_drawn_directly(self, scroll_factor, camera_x):
        draw_function = TranslatingDrawFunction()
        camera, layer = _tiled_layer(
            draw_function=draw_function, axes=TileAxes.X, scroll_factor=scroll_factor
        )

        camera.snap_to(target_x=float(camera_x), target_y=0.0)

        assert draw_function.calls == 1
        assert layer.tile_misses == 0
        assert layer.tile_hits == 0

    def test_an_offset_exactly_on_a_tie_uses_tiles_at_the_matching_parity(self):
        """A fraction of exactly 0.5 (round() ties to even) is tiled per the parity of its whole."""
        camera, layer = _tiled_layer(draw_function=TranslatingDrawFunction(), axes=TileAxes.X)
        camera.snap_to(target_x=1.0, target_y=0.0)  # offset 0.5, whole 0
        camera.snap_to(target_x=3.0, target_y=0.0)  # offset 1.5, whole 1

        parities = {key[2] for key in layer._tiles}

        assert parities == {0, 1}

    def test_an_offset_whose_tile_origin_sum_is_inexact_is_drawn_directly(self):
        """The second tile starts at 200: 200 + 0.4 is not exact, so the draw is direct."""
        draw_function = TranslatingDrawFunction()
        camera, layer = _tiled_layer(
            draw_function=draw_function, axes=TileAxes.X, scroll_factor=0.7
        )

        camera.snap_to(target_x=2.0, target_y=0.0)  # offset 1.4: the window crosses 200

        assert layer.tile_misses == 0
        assert draw_function.calls == 1

    def test_an_animated_layer_cannot_reuse_tiles(self):
        with pytest.raises(ValueError, match='only from its offset'):
            _tiled_layer(draw_function=TranslatingDrawFunction(), axes=TileAxes.X, animated=True)

    def test_whole_tiles_cannot_have_a_band(self):
        with pytest.raises(ValueError, match=r'TileAxes\.X'):
            _tiled_layer(
                draw_function=TranslatingDrawFunction(),
                axes=TileAxes.BOTH,
                band=pygame.Rect(0, 10, 200, 10),
            )


def _bounce(strength=10.0):
    return Shake(
        style=ShakeStyle.BOUNCE,
        strength=strength,
        duration=1.0,
        frequency=2.0,
        axis=ShakeAxis.VERTICAL,
    )


class TestCamera2DShake:
    """Screen shake applied to world sprites and parallax layers."""

    def test_apply_includes_shake_offset(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        camera.shake_effect.add(_bounce())
        assert camera.apply(50.0, 50.0) == (50, 40)

    def test_world_to_screen_matches_apply_when_scrolled_and_shaken(self):
        camera = Camera2D(screen_width=200, screen_height=100)
        camera.world_x = 30.0
        camera.world_y = 5.0
        camera.shake_effect.add(_bounce())
        expected = camera.apply(50.0, 50.0)
        assert camera.world_to_screen(50.0, 50.0) == expected

    def test_update_advances_shake(self):
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        camera.shake_effect.add(_bounce())
        camera.update(target_x=0.0, target_y=0.0, dt=1.0)
        assert not camera.shake_effect.is_active

    def test_world_position_is_unshaken(self):
        """Collision and visibility use world_x/world_y, which shake never changes."""
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        camera.shake_effect.add(_bounce())
        camera.update(target_x=30.0, target_y=0.0, dt=1.0 / 60.0)
        assert camera.world_x == pytest.approx(30.0, abs=0.1)

    def test_shake_intensity_zero_disables(self):
        camera = Camera2D(screen_width=200, screen_height=100, shake_intensity=0.0)
        camera.shake_effect.add(_bounce())
        assert camera.apply(50.0, 50.0) == (50, 50)

    def test_parallax_receives_shaken_position(self, mocker):
        camera = Camera2D(screen_width=200, screen_height=100, smooth_factor=1.0)
        update_scroll = TestCamera2DParallax._add_recording_layer(camera, mocker)
        camera.shake_effect.add(_bounce())
        camera.update(target_x=0.0, target_y=0.0, dt=0.0)
        update_scroll.assert_called_once_with(pytest.approx(0.0), pytest.approx(10.0))

    def test_snap_to_ignores_shake(self, mocker):
        camera = Camera2D(screen_width=200, screen_height=100)
        update_scroll = TestCamera2DParallax._add_recording_layer(camera, mocker)
        camera.shake_effect.add(_bounce())
        camera.snap_to(target_x=0.0, target_y=0.0)
        update_scroll.assert_called_once_with(0.0, 0.0)
