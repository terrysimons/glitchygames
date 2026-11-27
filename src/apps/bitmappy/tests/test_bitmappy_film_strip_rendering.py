"""Tests for bitmappy.film_strip_rendering: frames, labels and the preview panel."""

import logging
from types import SimpleNamespace

import pygame
import pytest

from bitmappy import onion_skinning
from bitmappy.controllers.manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from bitmappy.controllers.modes import ControllerMode
from bitmappy.editor import BitmapEditorScene
from bitmappy.film_strip import FilmStripWidget
from bitmappy.film_strip_rendering import _counter_font, onion_indicator_surface
from glitchygames import clock
from glitchygames.fonts import FontManager
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

FRAME_SIZE = 8


def make_frame(*, color: tuple[int, int, int]) -> SpriteFrame:
    """Build an opaque single-colour frame.

    Args:
        color: The frame's colour.

    Returns:
        The frame.

    """
    surface = pygame.Surface((FRAME_SIZE, FRAME_SIZE), pygame.SRCALPHA)
    surface.fill((*color, 255))
    return SpriteFrame(surface, duration=0.5)


@pytest.fixture
def film_strip_with_two_frames() -> FilmStripWidget:
    """Build a film strip showing a red-then-green 'idle' animation.

    Returns:
        The film strip widget.

    """
    animated_sprite = AnimatedSprite()
    animated_sprite._animations = {  # pyright: ignore[reportPrivateUsage]
        'idle': [make_frame(color=(255, 0, 0)), make_frame(color=(0, 255, 0))],
    }
    animated_sprite.frame_manager.current_animation = 'idle'
    film_strip = FilmStripWidget(x=0, y=0, width=400, height=120)
    film_strip.set_animated_sprite(animated_sprite)
    film_strip.current_animation = 'idle'
    return film_strip


class TestRenderPreview:
    """Test FilmStripRendering.render_preview."""

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.film_strip',
        'FilmStripWidget: CRITICAL - Invalid preview frame index 7 for',
    )
    def test_out_of_range_preview_frame_falls_back_to_the_first_frame(
        self,
        film_strip_with_two_frames,
        mocker,
    ):
        """An out-of-range preview index shows frame 0 and restarts the preview clock."""
        film_strip = film_strip_with_two_frames
        film_strip.preview_animation_times['idle'] = 0.75
        mocker.patch.object(film_strip.animation, 'get_current_preview_frame', return_value=7)
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        film_strip.renderer.render_preview(surface)

        assert film_strip.preview_animation_times['idle'] == pytest.approx(0.0)
        preview_rect = film_strip.preview_rects['idle']
        center_color = tuple(surface.get_at(preview_rect.center))
        assert center_color[:3] == (255, 0, 0)

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.film_strip',
        'FilmStripWidget: CRITICAL - Invalid preview frame index -1 for',
    )
    def test_negative_preview_frame_falls_back_to_the_first_frame(
        self,
        film_strip_with_two_frames,
        mocker,
    ):
        """A negative preview index is also replaced by frame 0."""
        film_strip = film_strip_with_two_frames
        mocker.patch.object(film_strip.animation, 'get_current_preview_frame', return_value=-1)
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        film_strip.renderer.render_preview(surface)

        preview_rect = film_strip.preview_rects['idle']
        assert tuple(surface.get_at(preview_rect.center))[:3] == (255, 0, 0)

    def test_valid_preview_frame_is_shown(self, film_strip_with_two_frames, mocker):
        """A valid preview index shows that frame and keeps the preview clock."""
        film_strip = film_strip_with_two_frames
        film_strip.preview_animation_times['idle'] = 0.75
        mocker.patch.object(film_strip.animation, 'get_current_preview_frame', return_value=1)
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        film_strip.renderer.render_preview(surface)

        assert film_strip.preview_animation_times['idle'] == pytest.approx(0.75)
        preview_rect = film_strip.preview_rects['idle']
        assert tuple(surface.get_at(preview_rect.center))[:3] == (0, 255, 0)


def surface_contains_color(*, surface: pygame.Surface, color: tuple[int, int, int]) -> bool:
    """Report whether any pixel of the surface has exactly the given RGB colour.

    Args:
        surface: The surface to search.
        color: The RGB colour to look for.

    Returns:
        True if at least one pixel matches.

    """
    width, height = surface.get_size()
    return any(
        tuple(surface.get_at((pixel_x, pixel_y)))[:3] == color
        for pixel_y in range(height)
        for pixel_x in range(width)
    )


@pytest.fixture
def pygame_font_system(mocker):
    """Make FontManager hand out pygame.font fonts, as `--font-system pygame` does."""
    mocker.patch.dict(FontManager.OPTIONS, {'font_system': 'pygame'})


class TestLabelsWithThePygameFontSystem:
    """Test that animation labels render with pygame.font fonts (`--font-system pygame`)."""

    def test_animation_label_draws_the_name_in_white(
        self,
        film_strip_with_two_frames,
        pygame_font_system,
    ):
        """The label of an animation that is not being edited shows its name in white."""
        film_strip = film_strip_with_two_frames
        label_rect = pygame.Rect(0, 0, 80, 20)

        label_surface = film_strip.renderer.render_animation_label('idle', label_rect)

        assert surface_contains_color(surface=label_surface, color=(255, 255, 255))

    def test_editing_label_draws_the_typed_text_in_light_blue(
        self,
        film_strip_with_two_frames,
        pygame_font_system,
    ):
        """While renaming, the typed text is drawn in the light blue editing colour."""
        film_strip = film_strip_with_two_frames
        film_strip.editing_text = 'walk'
        film_strip.cursor_visible = False
        film_strip.cursor_blink_time = clock.frame_clock_milliseconds()
        label_surface = pygame.Surface((80, 20), pygame.SRCALPHA)
        label_surface.fill((0, 0, 0, 255))

        film_strip.renderer.render_editing_label(label_surface, pygame.Rect(0, 0, 80, 20))

        assert surface_contains_color(surface=label_surface, color=(200, 220, 255))


def surface_pixels(surface: pygame.Surface) -> list[tuple[int, ...]]:
    """Read every pixel of a surface, row by row.

    Args:
        surface: The surface to read.

    Returns:
        The RGBA tuples.

    """
    width, height = surface.get_size()
    return [
        tuple(surface.get_at((pixel_x, pixel_y)))
        for pixel_y in range(height)
        for pixel_x in range(width)
    ]


class TestDecorationFailuresAreLogged:
    """Test that a failing frame number or onion skin indicator is logged, not raised."""

    @pytest.mark.expected_log('ERROR', 'game.tools.film_strip', 'Font rendering failed')
    def test_frame_number_font_failure_draws_nothing(
        self, film_strip_with_two_frames, mocker, caplog
    ):
        """A font that cannot be created leaves the frame surface untouched."""
        mocker.patch.object(pygame.font, 'Font', side_effect=pygame.error('no font'))
        surface = pygame.Surface((32, 32), pygame.SRCALPHA)
        pixels_before = surface_pixels(surface)

        film_strip_with_two_frames.renderer._draw_frame_number(surface, 0)

        assert surface_pixels(surface) == pixels_before
        assert 'Font rendering failed' in caplog.text

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.film_strip', 'Onion skinning indicator rendering failed'
    )
    def test_onion_skin_lookup_failure_draws_nothing(
        self, film_strip_with_two_frames, mocker, caplog
    ):
        """An onion skinning manager that fails leaves the frame surface untouched."""
        mocker.patch.object(
            onion_skinning,
            'get_onion_skinning_manager',
            side_effect=RuntimeError('no manager'),
        )
        surface = pygame.Surface((32, 32), pygame.SRCALPHA)
        pixels_before = surface_pixels(surface)

        film_strip_with_two_frames.renderer._draw_onion_skinning_indicator(surface, 'idle', 0)

        assert surface_pixels(surface) == pixels_before
        assert 'Onion skinning indicator rendering failed' in caplog.text

    @pytest.mark.expected_log('ERROR', 'game.tools.film_strip', 'Font rendering failed')
    def test_preview_frame_index_font_failure_draws_nothing(
        self,
        film_strip_with_two_frames,
        mocker,
        caplog,
    ):
        """A font that cannot be created leaves the preview untouched."""
        mocker.patch.object(pygame.font, 'Font', side_effect=pygame.error('no font'))
        surface = pygame.Surface((64, 64), pygame.SRCALPHA)
        pixels_before = surface_pixels(surface)

        film_strip_with_two_frames.renderer._draw_preview_frame_index(
            surface,
            pygame.Rect(0, 0, 64, 64),
            'idle',
        )

        assert surface_pixels(surface) == pixels_before
        assert 'Font rendering failed' in caplog.text


class TestCounterFollowsTheFontSystem:
    """Gap: every engine text site drew with pygame.font whatever --font-system said."""

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_the_frame_counter_is_drawn_in_the_selected_system(
        self, film_strip_with_two_frames, font_system
    ):
        FontManager.set_font_system(font_system=font_system)
        surface = pygame.Surface((64, 64), pygame.SRCALPHA)

        film_strip_with_two_frames.renderer._draw_frame_number(surface, 0)

        assert surface_contains_color(surface=surface, color=(255, 255, 255))
        assert _counter_font(12).is_freetype is (font_system == 'freetype')


ONION_INDICATOR_SIZE = 12
ONION_INDICATOR_MARGIN = 2


def pixels_touching_the_circle() -> set[tuple[int, int]]:
    """The pixels of the indicator's square that any part of its inscribed circle covers.

    The circle is centered in the square with a radius of half the square; a pixel lies wholly
    outside it when the pixel's nearest point to the center is farther than the radius.

    Returns:
        set[tuple[int, int]]: The pixels, relative to the square's top-left corner.

    """
    radius = ONION_INDICATOR_SIZE / 2
    touching = set()
    for x in range(ONION_INDICATOR_SIZE):
        for y in range(ONION_INDICATOR_SIZE):
            nearest_x = min(max(radius, x), x + 1)
            nearest_y = min(max(radius, y), y + 1)
            if (nearest_x - radius) ** 2 + (nearest_y - radius) ** 2 < radius**2:
                touching.add((x, y))
    return touching


def render_idle_thumbnail(film_strip: FilmStripWidget, *, frame_index: int) -> pygame.Surface:
    """Render one 'idle' frame's film strip thumbnail.

    Returns:
        The thumbnail surface.

    """
    animated_sprite = film_strip.animated_sprite
    assert animated_sprite is not None
    frame = animated_sprite.animations['idle'][frame_index]
    return film_strip.renderer.render_frame_thumbnail(
        frame, frame_index=frame_index, animation_name='idle'
    )


def changed_pixels(*, before: pygame.Surface, after: pygame.Surface) -> set[tuple[int, int]]:
    """Return the positions whose color differs between two same-sized surfaces.

    Returns:
        The differing (x, y) positions.

    """
    return {
        (x, y)
        for x in range(before.get_width())
        for y in range(before.get_height())
        if before.get_at((x, y)) != after.get_at((x, y))
    }


class TestOnionSkinningIndicator:
    """A thumbnail shows the onion skinning indicator exactly when its frame is onion-skinned.

    Each test starts from the shared manager's startup state (the conftest's autouse
    ``fresh_onion_skinning_manager``), so the indicator is drawn here on purpose, not because an
    earlier test left a frame switched on
    (bugs/2026-11-20-onion-skin-indicator-covered-only-by-leaked-state.md). Onion skinning
    starts off, so each test switches it on first, as the O key does.
    """

    @pytest.fixture(autouse=True)
    def onion_skinning_switched_on(self) -> None:
        """Switch onion skinning on: marks show their indicator only while it is on."""
        onion_skinning.get_onion_skinning_manager().toggle_global_onion_skinning()

    def test_a_switched_on_frame_shows_a_yellow_circle_in_its_top_right_corner(
        self, film_strip_with_two_frames
    ):
        """Only pixels touching the circle in the 12x12 square 2 pixels in change, toward yellow.

        The square's corners lie wholly outside the circle and stay as they were (the owner,
        2026-11-26: the indicator is a circle, nothing around it).
        """
        film_strip = film_strip_with_two_frames
        plain = render_idle_thumbnail(film_strip, frame_index=0)
        onion_skinning.get_onion_skinning_manager().toggle_frame_onion_skinning('idle', 0)

        marked = render_idle_thumbnail(film_strip, frame_index=0)

        left = film_strip.frame_width - ONION_INDICATOR_SIZE - ONION_INDICATOR_MARGIN
        changed = changed_pixels(before=plain, after=marked)
        assert changed
        assert changed <= {
            (left + x, ONION_INDICATOR_MARGIN + y) for x, y in pixels_touching_the_circle()
        }
        center = (
            left + ONION_INDICATOR_SIZE // 2,
            ONION_INDICATOR_MARGIN + ONION_INDICATOR_SIZE // 2,
        )
        assert center in changed
        for position in changed:
            before, after = plain.get_at(position), marked.get_at(position)
            # Yellow over anything: red and green never fall, blue never rises, green rises
            assert after.r >= before.r
            assert after.g > before.g
            assert after.b <= before.b

    def test_a_frame_left_off_shows_no_indicator(self, film_strip_with_two_frames):
        """Switching frame 0 on leaves frame 1's thumbnail exactly as it was."""
        film_strip = film_strip_with_two_frames
        plain = render_idle_thumbnail(film_strip, frame_index=1)
        onion_skinning.get_onion_skinning_manager().toggle_frame_onion_skinning('idle', 0)

        assert not changed_pixels(
            before=plain, after=render_idle_thumbnail(film_strip, frame_index=1)
        )

    def test_global_onion_skinning_off_hides_a_switched_on_frames_indicator(
        self, film_strip_with_two_frames
    ):
        """With global onion skinning off, a switched-on frame draws as if it were off."""
        film_strip = film_strip_with_two_frames
        plain = render_idle_thumbnail(film_strip, frame_index=0)
        manager = onion_skinning.get_onion_skinning_manager()
        manager.toggle_frame_onion_skinning('idle', 0)
        manager.toggle_global_onion_skinning()

        assert not changed_pixels(
            before=plain, after=render_idle_thumbnail(film_strip, frame_index=0)
        )

    def test_the_indicator_is_a_yellow_dot_in_the_top_right_corner(
        self, film_strip_with_two_frames
    ):
        """On a clear surface the dot's center is pure yellow, and the far corner stays clear."""
        film_strip = film_strip_with_two_frames
        onion_skinning.get_onion_skinning_manager().toggle_frame_onion_skinning('idle', 0)
        width = film_strip.frame_width
        surface = pygame.Surface((width, width), pygame.SRCALPHA)

        film_strip.renderer._draw_onion_skinning_indicator(surface, 'idle', 0)

        half = ONION_INDICATOR_SIZE // 2
        red, green, blue, alpha = surface.get_at((
            width - ONION_INDICATOR_MARGIN - half,
            ONION_INDICATOR_MARGIN + half,
        ))
        assert (red, green, blue) == (255, 255, 0)
        assert alpha > 0
        assert surface.get_at((0, width - 1)).a == 0

    def test_the_circle_has_soft_edges_and_nothing_outside_it(self, film_strip_with_two_frames):
        """Drawn on a clear surface: the body at one alpha, edges between, outside it clear.

        The edge pixels carry partial alpha (anti-aliased), so the circle blends into any
        thumbnail; the circle is the same mirrored left to right and top to bottom.
        """
        film_strip = film_strip_with_two_frames
        onion_skinning.get_onion_skinning_manager().toggle_frame_onion_skinning('idle', 0)
        width = film_strip.frame_width
        surface = pygame.Surface((width, width), pygame.SRCALPHA)
        surface.fill((0, 0, 0, 0))

        film_strip.renderer._draw_onion_skinning_indicator(surface, 'idle', 0)

        left = width - ONION_INDICATOR_SIZE - ONION_INDICATOR_MARGIN
        alphas = {
            (x, y): surface.get_at((left + x, ONION_INDICATOR_MARGIN + y)).a
            for x in range(ONION_INDICATOR_SIZE)
            for y in range(ONION_INDICATOR_SIZE)
        }
        touching = pixels_touching_the_circle()
        assert all(alpha == 0 for position, alpha in alphas.items() if position not in touching)
        half = ONION_INDICATOR_SIZE // 2
        body = alphas[half, half]
        assert body > 0
        assert any(0 < alpha < body for alpha in alphas.values())
        assert all(alpha <= body for alpha in alphas.values())
        last = ONION_INDICATOR_SIZE - 1
        assert all(alphas[x, y] == alphas[last - x, y] == alphas[x, last - y] for x, y in alphas)


class TestOnionIndicatorSurface:
    """The indicator is built once; every later call returns the cached surface (the owner)."""

    def test_a_second_call_returns_the_cached_surface(self, mocker):
        """Two calls give the same surface, and the second builds nothing."""
        onion_indicator_surface.cache_clear()
        first = onion_indicator_surface()
        alpha_writes = mocker.spy(pygame.surfarray, 'pixels_alpha')

        assert onion_indicator_surface() is first
        assert alpha_writes.call_count == 0


class TestCounterFont:
    """The frame counters use one cached bundled font (BUGS.md #178 item 6)."""

    def test_repeated_draws_build_one_font(self, film_strip_with_two_frames, mocker):
        """Drawing two thumbnails' frame numbers builds the font once."""
        font_constructor = mocker.spy(pygame.font, 'Font')
        surface = pygame.Surface((32, 32), pygame.SRCALPHA)

        film_strip_with_two_frames.renderer._draw_frame_number(surface, 0)
        film_strip_with_two_frames.renderer._draw_frame_number(surface, 1)

        assert font_constructor.call_count <= 1


class TestDrawPreviewFrameIndex:
    """Test FilmStripRendering._draw_preview_frame_index."""

    def test_unknown_animation_still_draws_an_index(self, film_strip_with_two_frames):
        """An animation the sprite does not have is labelled as one frame, in white."""
        surface = pygame.Surface((64, 64), pygame.SRCALPHA)

        film_strip_with_two_frames.renderer._draw_preview_frame_index(
            surface,
            pygame.Rect(0, 0, 64, 64),
            'missing',
        )

        assert surface_contains_color(surface=surface, color=(255, 255, 255))


class TestGetFrameImageForRendering:
    """Test FilmStripRendering.get_frame_image_for_rendering."""

    def test_frame_without_image_is_built_from_its_pixels(self, film_strip_with_two_frames):
        """A frame with no image gets one built from its pixel data."""
        frame = SimpleNamespace(
            image=None,
            get_pixel_data=lambda: [(0, 0, 255, 255)] * 4,
            get_size=lambda: (2, 2),
        )

        frame_image = film_strip_with_two_frames.renderer.get_frame_image_for_rendering(
            frame,
            is_selected=False,
        )

        assert frame_image is not None
        assert frame_image.get_size() == (2, 2)
        assert tuple(frame_image.get_at((1, 1))) == (0, 0, 255, 255)


class TestRenderWithoutSprite:
    """Test that the film strip draws nothing until it has an animated sprite."""

    def test_render_draws_nothing(self):
        """render() leaves the surface untouched without a sprite."""
        film_strip = FilmStripWidget(x=0, y=0, width=400, height=120)
        surface = pygame.Surface((40, 40), pygame.SRCALPHA)
        pixels_before = surface_pixels(surface)

        film_strip.renderer.render(surface)

        assert surface_pixels(surface) == pixels_before

    def test_render_preview_draws_nothing(self):
        """render_preview() leaves the surface untouched without a sprite."""
        film_strip = FilmStripWidget(x=0, y=0, width=400, height=120)
        film_strip.preview_rects['idle'] = pygame.Rect(0, 0, 40, 40)
        surface = pygame.Surface((40, 40), pygame.SRCALPHA)
        pixels_before = surface_pixels(surface)

        film_strip.renderer.render_preview(surface)

        assert surface_pixels(surface) == pixels_before


class TestRenderPreviewEdges:
    """Test render_preview for animations it cannot show a frame of."""

    def test_animation_without_frames_shows_only_the_background(self, film_strip_with_two_frames):
        """A preview whose animation has no frames is filled with the background colour only."""
        film_strip = film_strip_with_two_frames
        film_strip.animated_sprite._animations['empty'] = []  # pyright: ignore[reportPrivateUsage]
        preview_rect = pygame.Rect(0, 0, 40, 40)
        film_strip.preview_rects = {'empty': preview_rect}
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        film_strip.renderer.render_preview(surface)

        center_color = tuple(surface.get_at((preview_rect.centerx, preview_rect.top + 8)))
        assert center_color[:3] == tuple(film_strip.background_color)[:3]

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.film_strip',
        'FilmStripWidget: CRITICAL - Invalid preview frame index 9 for',
    )
    def test_invalid_index_without_preview_time_falls_back_to_frame_zero(
        self,
        film_strip_with_two_frames,
        mocker,
    ):
        """An invalid index for an animation with no preview time shows frame 0 and adds none."""
        film_strip = film_strip_with_two_frames
        film_strip.preview_animation_times.pop('idle', None)
        mocker.patch.object(film_strip.animation, 'get_current_preview_frame', return_value=9)
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        film_strip.renderer.render_preview(surface)

        assert 'idle' not in film_strip.preview_animation_times
        preview_rect = film_strip.preview_rects['idle']
        assert tuple(surface.get_at(preview_rect.center))[:3] == (255, 0, 0)


class TestRenderFrameThumbnails:
    """Test FilmStripRendering._render_frame_thumbnails with stale layouts."""

    def test_stale_layout_entries_are_skipped(self, film_strip_with_two_frames):
        """Layouts for a missing animation or a removed frame draw nothing."""
        film_strip = film_strip_with_two_frames
        missing_animation_rect = pygame.Rect(300, 60, 20, 20)
        removed_frame_rect = pygame.Rect(330, 60, 20, 20)
        film_strip.frame_layouts['ghost', 0] = missing_animation_rect
        film_strip.frame_layouts['idle', 5] = removed_frame_rect
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)
        surface.fill((1, 2, 3, 255))

        film_strip.renderer._render_frame_thumbnails(surface)

        for stale_rect in (missing_animation_rect, removed_frame_rect):
            assert tuple(surface.get_at(stale_rect.center)) == (1, 2, 3, 255)


class TestRenderEditingLabelWithoutText:
    """Test render_editing_label with nothing typed yet."""

    def test_hidden_cursor_leaves_only_the_border(self, film_strip_with_two_frames):
        """With no text and the cursor in its hidden phase, only the edit border is drawn."""
        film_strip = film_strip_with_two_frames
        film_strip.editing_text = ''
        film_strip.cursor_visible = False
        film_strip.cursor_blink_time = clock.frame_clock_milliseconds()
        label_surface = pygame.Surface((80, 20), pygame.SRCALPHA)
        label_surface.fill((0, 0, 0, 255))

        film_strip.renderer.render_editing_label(label_surface, pygame.Rect(0, 0, 80, 20))

        assert tuple(label_surface.get_at((40, 10))) == (0, 0, 0, 255)
        assert tuple(label_surface.get_at((0, 0)))[:3] == (100, 180, 220)


class TestRender:
    """Test FilmStripRendering.render bookkeeping and overlays."""

    def test_every_fiftieth_render_is_logged(self, film_strip_with_two_frames, caplog):
        """The 50th render logs its count and the current frame."""
        film_strip = film_strip_with_two_frames
        film_strip.render_count = 49
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        with caplog.at_level(logging.DEBUG, logger='game.tools.film_strip'):
            film_strip.renderer.render(surface)

        assert film_strip.render_count == 50
        assert 'FilmStripWidget: Render #50, current_frame=0' in caplog.messages

    def test_render_without_a_forced_redraw_keeps_the_flag_clear(self, film_strip_with_two_frames):
        """A render that was not forced leaves force_redraw False."""
        film_strip = film_strip_with_two_frames
        film_strip.force_redraw = False
        surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)

        film_strip.renderer.render(surface)

        assert film_strip.force_redraw is False


KEYBOARD_WHITE = (255, 255, 255)
CONTROLLER_RED = (255, 0, 0)
CONTROLLER_GREEN = (0, 255, 0)
INDICATOR_SPACING = 8


@pytest.fixture
def real_editor(mocker) -> BitmapEditorScene:
    """Build a real Bitmappy editor on the real display, with a fresh controller manager.

    The editor starts with one animation ('strip_1') of one frame, selected by the keyboard.

    Returns:
        The editor.

    """
    mocker.patch.object(MultiControllerManager, '_instance', None)
    return BitmapEditorScene(options={})


def connect_film_strip_controller(
    *,
    editor: BitmapEditorScene,
    controller_id: int,
    color: tuple[int, int, int],
    animation: str,
    frame: int,
) -> None:
    """Connect a controller, let the editor register it, and select a frame with it.

    The editor registers a new controller in film strip mode
    (VisualIndicators._register_new_controllers); the frame is then selected and the
    indicators updated again, as the editor's update does every frame.

    Args:
        editor: The editor.
        controller_id: The controller's id (also its instance id).
        color: The controller's colour.
        animation: The animation to select.
        frame: The frame to select.

    """
    manager = editor.multi_controller_manager
    manager.controllers[controller_id] = ControllerInfo(
        controller_id=controller_id,
        instance_id=controller_id,
        status=ControllerStatus.ACTIVE,
        color=color,
    )
    # Just scanned: no joystick is plugged in, so a scan now would disconnect it
    manager.last_scan_time = clock.elapsed_seconds()
    editor.controller_handler.render_visual_indicators()
    editor.controller_selections[controller_id].set_selection(animation, frame)
    editor.controller_handler.render_visual_indicators()


def indicator_row_colors(
    *,
    editor: BitmapEditorScene,
    animation: str,
    frame: int,
    offsets: tuple[int, ...],
) -> list[tuple[int, ...]]:
    """Redraw the animation's film strip sprite and read the indicator row over a frame.

    Indicators sit 4 px above the frame, INDICATOR_SPACING apart, centred as a group on
    the frame's centre.

    Args:
        editor: The editor.
        animation: The film strip's animation.
        frame: The frame whose indicator row to read.
        offsets: The x offsets from the frame's centre to read.

    Returns:
        The RGB colours at those offsets.

    """
    film_strip_sprite = editor.film_strip_sprites[animation]
    film_strip_sprite.force_redraw()
    frame_rect = editor.film_strips[animation].frame_layouts[animation, frame]
    return [
        tuple(film_strip_sprite.image.get_at((frame_rect.centerx + offset, frame_rect.top - 4)))[:3]
        for offset in offsets
    ]


class TestControllerIndicatorsInTheEditor:
    """Test that film strip controllers draw their triangles in a real editor."""

    def test_film_strip_controller_draws_its_triangle_beside_the_keyboard(self, real_editor):
        """A controller on the keyboard's frame draws its triangle to the right of the white one."""
        animation = real_editor.selected_animation
        assert animation
        connect_film_strip_controller(
            editor=real_editor,
            controller_id=0,
            color=CONTROLLER_RED,
            animation=animation,
            frame=0,
        )

        half_spacing = INDICATOR_SPACING // 2
        row_colors = indicator_row_colors(
            editor=real_editor,
            animation=animation,
            frame=0,
            offsets=(-half_spacing, half_spacing),
        )

        assert row_colors == [KEYBOARD_WHITE, CONTROLLER_RED]

    def test_controllers_on_one_frame_are_spread_in_color_order(self, real_editor):
        """Two controllers and the keyboard on one frame draw three spaced triangles."""
        animation = real_editor.selected_animation
        assert animation
        for controller_id, color in ((1, CONTROLLER_GREEN), (0, CONTROLLER_RED)):
            connect_film_strip_controller(
                editor=real_editor,
                controller_id=controller_id,
                color=color,
                animation=animation,
                frame=0,
            )

        row_colors = indicator_row_colors(
            editor=real_editor,
            animation=animation,
            frame=0,
            offsets=(-INDICATOR_SPACING, 0, INDICATOR_SPACING),
        )

        assert row_colors == [KEYBOARD_WHITE, CONTROLLER_RED, CONTROLLER_GREEN]

    def test_controller_in_canvas_mode_draws_no_triangle(self, real_editor):
        """A controller that left film strip mode leaves only the keyboard's triangle."""
        animation = real_editor.selected_animation
        assert animation
        connect_film_strip_controller(
            editor=real_editor,
            controller_id=0,
            color=CONTROLLER_RED,
            animation=animation,
            frame=0,
        )
        real_editor.mode_switcher.controller_modes[0].switch_to_mode(
            ControllerMode.CANVAS, clock.elapsed_seconds()
        )
        real_editor.controller_handler.render_visual_indicators()

        half_spacing = INDICATOR_SPACING // 2
        row_colors = indicator_row_colors(
            editor=real_editor,
            animation=animation,
            frame=0,
            offsets=(-half_spacing, 0, half_spacing),
        )

        assert row_colors[1] == KEYBOARD_WHITE
        assert CONTROLLER_RED not in row_colors


class TestDrawUnifiedIndicators:
    """Test FilmStripRendering._draw_unified_indicators."""

    def test_controller_alone_is_centered_over_the_frame(self, film_strip_with_two_frames):
        """Without a keyboard selection, a single controller's triangle sits at the centre."""
        frame_rect = pygame.Rect(20, 20, 30, 30)
        surface = pygame.Surface((80, 80), pygame.SRCALPHA)

        film_strip_with_two_frames.renderer._draw_unified_indicators(
            surface,
            frame_rect,
            [{'type': 'controller_2', 'frame': 0, 'color': (0, 0, 255), 'priority': 2}],
        )

        assert tuple(surface.get_at((frame_rect.centerx, frame_rect.top - 4)))[:3] == (0, 0, 255)


class TestDrawFilmSprockets:
    """Test FilmStripRendering.draw_film_sprockets around the animation label."""

    def test_without_a_current_animation_top_sprockets_cross_the_label_area(
        self,
        film_strip_with_two_frames,
    ):
        """With no current animation there is no label to skip, so top sprockets fill the width."""
        film_strip = film_strip_with_two_frames
        label_rect = film_strip.animation_layouts['idle']
        sprocket_color = (60, 50, 40)

        def top_sprocket_pixels_in_label(*, current_animation: str) -> int:
            film_strip.current_animation = current_animation
            surface = pygame.Surface(film_strip.rect.size, pygame.SRCALPHA)
            film_strip.renderer.draw_film_sprockets(surface)
            return sum(
                tuple(surface.get_at((pixel_x, 10)))[:3] == sprocket_color
                for pixel_x in range(label_rect.left, label_rect.right)
            )

        assert top_sprocket_pixels_in_label(current_animation='idle') == 0
        assert top_sprocket_pixels_in_label(current_animation='') > 0


class TestFrameNumberClearsTheBorder:
    """Gap: the "1/1" counter was placed by its line box and sat on the thumbnail's border."""

    SELECTION_BORDER_WIDTH = 3
    CLEAR_ROWS_WANTED = 3

    def test_the_counter_leaves_clear_rows_above_the_selection_border(
        self, film_strip_with_two_frames
    ):
        widget = film_strip_with_two_frames
        surface = pygame.Surface((widget.frame_width, widget.frame_height), pygame.SRCALPHA)

        widget.renderer._draw_frame_number(surface, 0)

        ink_rows = [
            y
            for y in range(surface.get_height())
            if any(surface.get_at((x, y)).a > 0 for x in range(surface.get_width()))
        ]
        border_top = surface.get_height() - self.SELECTION_BORDER_WIDTH
        assert ink_rows
        assert border_top - 1 - ink_rows[-1] >= self.CLEAR_ROWS_WANTED


class TestThumbnailsShowTransparencyByAlpha:
    """A film strip thumbnail hides only alpha-0 pixels, over a checkerboard (format version 2).

    Gap: the thumbnails turned every magenta pixel transparent, so a frame painted opaque
    magenta (a visible color since version 2) showed as empty.
    """

    @staticmethod
    def _paint_whole_frame(editor: BitmapEditorScene, color: tuple[int, int, int, int]) -> None:
        """Paint every pixel of the 2x2 canvas with real mouse clicks."""
        from glitchygames import events

        canvas = editor.canvas
        canvas.active_color = color
        for x in range(2):
            for y in range(2):
                position = (
                    canvas.rect.x + x * canvas.pixel_width + 1,
                    canvas.rect.y + y * canvas.pixel_height + 1,
                )
                editor.on_left_mouse_button_down_event(
                    events.MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=position, button=1),
                )
                editor.on_mouse_button_up_event(
                    events.MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=position, button=1),
                )

    @staticmethod
    def _thumbnail_center_color(editor: BitmapEditorScene) -> tuple[int, ...]:
        """Redraw the current animation's film strip and read its first thumbnail's center.

        Returns:
            The RGB color.

        """
        animation = editor.canvas.current_animation
        film_strip_sprite = editor.film_strip_sprites[animation]
        film_strip_sprite.force_redraw()
        frame_rect = editor.film_strips[animation].frame_layouts[animation, 0]
        return tuple(film_strip_sprite.image.get_at(frame_rect.center))[:3]

    def test_an_opaque_magenta_frame_shows_magenta(self, real_editor):
        """A frame painted opaque magenta shows magenta in its thumbnail."""
        real_editor.on_new_file_event('2x2')
        self._paint_whole_frame(real_editor, (255, 0, 255, 255))

        assert self._thumbnail_center_color(real_editor) == (255, 0, 255)

    def test_a_translucent_frame_blends_over_the_checkerboard(self, real_editor):
        """A frame painted at alpha 128 shows its color over the checks, opaque in the thumbnail."""
        from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT

        color = (10, 200, 10, 128)
        real_editor.on_new_file_event('2x2')
        self._paint_whole_frame(real_editor, color)
        animation = real_editor.canvas.current_animation
        film_strip_sprite = real_editor.film_strip_sprites[animation]
        film_strip_sprite.force_redraw()
        center = real_editor.film_strips[animation].frame_layouts[animation, 0].center

        drawn = tuple(film_strip_sprite.image.get_at(center))
        blends = [
            tuple(round((top * 128 + under * 127) / 255) for top, under in zip(color[:3], check))
            for check in (CHECKERBOARD_LIGHT, CHECKERBOARD_DARK)
        ]
        assert drawn[3] == 255
        assert any(
            all(abs(channel - want) <= 1 for channel, want in zip(drawn[:3], blend, strict=True))
            for blend in blends
        ), (drawn, blends)

    def test_a_transparent_frame_shows_the_checkerboard(self, real_editor):
        """A new frame (every pixel the key) shows the checkerboard, not magenta."""
        from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT

        real_editor.on_new_file_event('2x2')

        assert self._thumbnail_center_color(real_editor) in {CHECKERBOARD_LIGHT, CHECKERBOARD_DARK}


# A sprite whose picture marks its own edges: a red border, opaque, one pixel wide
EDGE_RED = (255, 0, 0)


def _edges_sprite_file(directory, *, size: int):
    """Write a square sprite drawn as a one-pixel red border on transparent pixels.

    Returns:
        The file.

    """
    from glitchygames.sprites.sprite_text import sprite_text_from_frames

    frame = pygame.Surface((size, size), pygame.SRCALPHA)
    frame.fill((0, 0, 0, 0))
    pygame.draw.rect(frame, (*EDGE_RED, 255), frame.get_rect(), 1)
    sprite_file = directory / 'edges.toml'
    sprite_file.write_text(
        sprite_text_from_frames(frames=[frame], frame_intervals=[0.5], name='edges'),
        encoding='utf-8',
    )
    return sprite_file


def _red_margins(area: pygame.Rect) -> tuple[int, int, int, int]:
    """Return the screen's margins around the red border inside an area: left, right, top, bottom.

    Returns:
        tuple[int, int, int, int]: The margins, in screen pixels.

    """
    screen = pygame.display.get_surface()
    red = [
        (x, y)
        for x in range(area.left, area.right)
        for y in range(area.top, area.bottom)
        if tuple(screen.get_at((x, y)))[:3] == EDGE_RED
    ]
    left = min(x for x, _ in red) - area.left
    right = area.right - 1 - max(x for x, _ in red)
    top = min(y for _, y in red) - area.top
    bottom = area.bottom - 1 - max(y for _, y in red)
    return left, right, top, bottom


@pytest.mark.draws_frames
class TestTheFramePictureIsCentered:
    """A thumbnail and the preview each show the frame's picture centered (the owner, 2026-11-26).

    The thumbnail's picture was nudged one pixel right, so its gray bevel showed on the left and
    the picture ran into the selection border on the right. Read on the screen: the margins
    around the picture match, the odd pixel (if any) on the right or the bottom.
    """

    @pytest.mark.parametrize('size', [32, 16, 8])
    def test_the_thumbnail_and_the_preview_center_the_picture(self, tmp_path, size):
        """Left and right margins match, and top and bottom, in both places."""
        from src.apps.bitmappy.tests.running_editor_support import (
            RunningEditor,
            running_editor_manager,
        )

        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.scene.load_opened_file(_edges_sprite_file(tmp_path, size=size))
            editor.settle()
            (strip,) = editor.scene.film_strip_sprites.values()
            widget = strip.film_strip_widget
            (thumbnail,) = widget.frame_layouts.values()
            (preview,) = widget.preview_rects.values()

            for area in (thumbnail, preview):
                left, right, top, bottom = _red_margins(area.move(strip.rect.topleft))
                assert 0 <= right - left <= 1
                assert 0 <= bottom - top <= 1
