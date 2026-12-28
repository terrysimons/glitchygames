"""Film strip sprite wrapper tests."""

from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.film_strip_support import (
    frame_color_for_index,
    make_real_animated_sprite,
)
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_manager,
    running_editor_with_posted_input,
)

from bitmappy import film_strip
from bitmappy.drop_answer import DropAnswer, DropOutcome
from bitmappy.film_strip_sprite import FilmStripSprite
from glitchygames import events
from glitchygames.checks import MissingValueError
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

if TYPE_CHECKING:
    from pathlib import Path


# The colour FilmStripSprite.force_redraw clears its image to before rendering the strip
COPPER_BROWN = (100, 70, 55)
# Frame colours far from magenta and from the strip's own colours
STRIP_BASE_COLOR = (200, 40, 10)
SPRITE_X = 10
SPRITE_Y = 20
STRIP_WIDTH = 400
STRIP_HEIGHT = 120


def left_click_event(position: tuple[int, int]) -> events.MouseButtonEvent:
    """Build a real left MOUSEBUTTONDOWN event.

    Returns:
        The event.

    """
    return events.MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=position, button=1)


def make_strip_sprite(*, with_animation: bool = True) -> FilmStripSprite:
    """Build a film strip sprite at (10, 20) over a real widget.

    Args:
        with_animation: Whether the widget shows a five-frame 'idle' animation.

    Returns:
        The film strip sprite.

    """
    widget = film_strip.FilmStripWidget(SPRITE_X, SPRITE_Y, STRIP_WIDTH, STRIP_HEIGHT)
    if with_animation:
        widget.set_animated_sprite(make_real_animated_sprite(base_color=STRIP_BASE_COLOR))
    return FilmStripSprite(
        widget,
        x=SPRITE_X,
        y=SPRITE_Y,
        width=STRIP_WIDTH,
        height=STRIP_HEIGHT,
        groups=pygame.sprite.LayeredDirty(),
    )


def screen_center_of_frame(sprite: FilmStripSprite, frame_index: int) -> tuple[int, int]:
    """Return the screen position of the centre of an 'idle' frame's thumbnail.

    Returns:
        The screen position.

    """
    assert sprite.film_strip_widget is not None
    frame_rect = sprite.film_strip_widget.frame_layouts['idle', frame_index]
    return (int(sprite.rect.x + frame_rect.centerx), int(sprite.rect.y + frame_rect.centery))


def drawn_thumbnail_color(sprite: FilmStripSprite, frame_index: int) -> tuple[int, int, int]:
    """Read the colour drawn at the centre of an 'idle' frame's thumbnail in the sprite image.

    Returns:
        The RGB colour.

    """
    assert sprite.film_strip_widget is not None
    frame_rect = sprite.film_strip_widget.frame_layouts['idle', frame_index]
    red, green, blue, _alpha = sprite.image.get_at(frame_rect.center)
    return (red, green, blue)


@pytest.fixture
def idle_editor():
    """The running editor with a five-frame 'idle' animation loaded, its frames' colours apart.

    Every click and motion its tests make is posted as a player's input (``post_input_event``)
    and delivered by the engine's own frame (``process_events``).

    Yields:
        UndoingEditor: The editor.

    """
    with running_editor_with_posted_input(UndoingEditor) as editor:
        editor.settle()
        editor.scene.film_strip_coordinator.on_sprite_loaded(
            make_real_animated_sprite(base_color=STRIP_BASE_COLOR),
        )
        editor.settle()
        yield editor


class TestFilmStripSprite:
    """Test FilmStripSprite wrapper functionality."""

    def test_film_strip_sprite_initialization(self):
        """Test film strip sprite initialization."""
        film_strip_widget = film_strip.FilmStripWidget(0, 0, 100, 100)

        sprite = FilmStripSprite(film_strip_widget, x=10, y=20, width=200, height=150)

        assert sprite.film_strip_widget is film_strip_widget
        assert sprite.name == 'Film Strip'
        assert sprite.rect == pygame.Rect(10, 20, 200, 150)
        assert sprite.image.get_size() == (200, 150)
        assert sprite.image.get_flags() & pygame.SRCALPHA
        assert sprite.parent_scene is None
        assert sprite.dirty == 1  # Should be dirty initially

    def test_film_strip_sprite_methods(self):
        """Test film strip sprite methods."""
        film_strip_widget = film_strip.FilmStripWidget(0, 0, 100, 100)
        sprite = FilmStripSprite(film_strip_widget)

        # Test methods exist and are callable
        assert callable(sprite.update)
        assert callable(sprite.force_redraw)
        assert callable(sprite.on_left_mouse_button_down_event)
        assert callable(sprite.set_parent_canvas)

    def test_film_strip_sprite_update(self):
        """Test that update redraws a dirty sprite and leaves dirty for LayeredDirty to reset."""
        sprite = make_strip_sprite()
        sprite.image.fill((1, 2, 3, 255))
        assert sprite.dirty == 1

        sprite.update()

        assert drawn_thumbnail_color(sprite, frame_index=1) == frame_color_for_index(
            base_color=STRIP_BASE_COLOR,
            frame_index=1,
        )
        # dirty stays at 1 until LayeredDirty.draw() resets it
        assert sprite.dirty == 1

    def test_film_strip_sprite_force_redraw(self):
        """Test that force redraw clears the image to copper brown, then draws the strip."""
        sprite = make_strip_sprite(with_animation=False)
        sprite.image.fill((1, 2, 3, 255))

        sprite.force_redraw()

        # The widget has no sprite to draw, so only the copper brown background shows
        assert tuple(sprite.image.get_at((0, 0)))[:3] == COPPER_BROWN
        assert tuple(sprite.image.get_at((STRIP_WIDTH - 1, STRIP_HEIGHT - 1)))[:3] == COPPER_BROWN

    @pytest.mark.draws_frames
    def test_film_strip_sprite_mouse_click(self, idle_editor):
        """Test that a click on a frame thumbnail selects that frame."""
        widget = idle_editor.strip_sprite('idle').film_strip_widget

        idle_editor.click_frame(animation='idle', frame=1)

        assert widget.selected_frame == 1

    def test_film_strip_sprite_mouse_click_outside_bounds(self):
        """Test that a click outside the sprite changes nothing.

        It calls the handler itself: the editor hands a sprite only the clicks over it, so the
        sprite's own bounds check is reached no other way.
        """
        sprite = make_strip_sprite()
        widget = sprite.film_strip_widget
        assert widget is not None
        canvas = RecordingCanvas()
        sprite.set_parent_canvas(canvas)

        sprite.on_left_mouse_button_down_event(left_click_event((500, 500)))

        assert widget.selected_frame == 0
        assert canvas.shown_frames == []

    def test_film_strip_sprite_with_animations(self):
        """Test that a dirty sprite draws every laid-out frame of its animation."""
        sprite = make_strip_sprite()
        assert sprite.film_strip_widget is not None

        sprite.update()

        for _animation_name, frame_index in sprite.film_strip_widget.frame_layouts:
            assert drawn_thumbnail_color(sprite, frame_index) == frame_color_for_index(
                base_color=STRIP_BASE_COLOR,
                frame_index=frame_index,
            )

    def test_update_of_a_sprite_in_no_group_releases_its_widget(self):
        """Test that update() on a sprite in no sprite group drops its widget and draws nothing.

        A sprite outside every group has been removed from the scene; update() lets go of the
        widget so a stale strip cannot be redrawn.
        """
        sprite = make_strip_sprite()
        # Removed from its group directly (an emptied group), not through kill()
        for group in sprite.groups():
            group.remove(sprite)
        assert sprite.groups() == []
        sprite.image.fill((1, 2, 3, 255))

        sprite.update()

        assert sprite.film_strip_widget is None
        assert tuple(sprite.image.get_at((0, 0))) == (1, 2, 3, 255)

    def test_film_strip_sprite_parent_canvas(self):
        """Test film strip sprite parent canvas integration."""
        film_strip_widget = film_strip.FilmStripWidget(0, 0, 100, 100)
        sprite = FilmStripSprite(film_strip_widget)
        canvas = RecordingCanvas()

        sprite.set_parent_canvas(canvas)

        assert sprite.parent_canvas is canvas

    def test_film_strip_sprite_click_with_parent_canvas(self):
        """Test that clicking a frame shows it on the parent canvas.

        It calls the handler itself, on a strip with no scene: in the running editor one click
        shows the frame three times (plans/future-work.md), not once as this test expects.
        """
        sprite = make_strip_sprite()
        canvas = RecordingCanvas()
        sprite.set_parent_canvas(canvas)

        sprite.on_left_mouse_button_down_event(left_click_event(screen_center_of_frame(sprite, 0)))

        assert canvas.shown_frames == [('idle', 0)]

    @pytest.mark.draws_frames
    def test_film_strip_sprite_click_no_frame_selected(self, idle_editor, mocker):
        """Test that a click that selects no frame does not change the parent canvas.

        A click on the animation label starts renaming the animation and selects no frame.
        """
        sprite = idle_editor.strip_sprite('idle')
        widget = sprite.film_strip_widget
        shown = mocker.spy(sprite.parent_canvas, 'show_frame')
        label_rect = widget.animation_layouts['idle']

        idle_editor.click((
            int(sprite.rect.x + label_rect.centerx),
            int(sprite.rect.y + label_rect.centery),
        ))

        assert widget.editing_animation == 'idle'
        assert shown.call_args_list == []

    def test_film_strip_sprite_continuous_redraw_with_animations(self):
        """Test that a sprite left dirty is redrawn on every update, not just the first."""
        sprite = make_strip_sprite()
        expected_color = frame_color_for_index(base_color=STRIP_BASE_COLOR, frame_index=0)

        for _ in range(2):
            sprite.image.fill((1, 2, 3, 255))
            sprite.update()
            assert drawn_thumbnail_color(sprite, frame_index=0) == expected_color

    def test_film_strip_sprite_surface_initialization(self):
        """Test film strip sprite surface initialization."""
        film_strip_widget = film_strip.FilmStripWidget(0, 0, 100, 100)
        sprite = FilmStripSprite(film_strip_widget, x=0, y=0, width=200, height=150)

        assert isinstance(sprite.image, pygame.Surface)
        assert sprite.image.get_size() == (200, 150)
        assert sprite.rect.size == (200, 150)

    def test_film_strip_sprite_coordinate_conversion(self):
        """Test that screen coordinates are converted to film strip coordinates.

        The sprite sits at (10, 20), so only a converted position lands on frame 2.

        It calls the handler itself, on a strip with no scene: in the running editor one click
        shows the frame three times (plans/future-work.md), not once as this test expects.
        """
        sprite = make_strip_sprite()
        canvas = RecordingCanvas()
        sprite.set_parent_canvas(canvas)

        sprite.on_left_mouse_button_down_event(left_click_event(screen_center_of_frame(sprite, 2)))

        assert canvas.shown_frames == [('idle', 2)]

    @pytest.mark.draws_frames
    def test_film_strip_sprite_edge_cases(self, idle_editor):
        """Test that clicks without a parent canvas or without a widget do not crash."""
        sprite = idle_editor.strip_sprite('idle')
        widget = sprite.film_strip_widget
        assert widget is not None
        sprite.parent_canvas = None
        click = idle_editor.frame_position(animation='idle', frame=1)

        # Without a parent canvas the click still selects the frame
        idle_editor.click(click)
        assert widget.selected_frame == 1

        # Without a widget the click is ignored
        sprite.film_strip_widget = None
        idle_editor.click(click)
        assert sprite.film_strip_widget is None


# ---------------------------------------------------------------------------
# Real-pygame tests: a real FilmStripWidget showing a real AnimatedSprite
# ---------------------------------------------------------------------------

FRAME_PIXELS_ACROSS = 2
FRAME_PIXELS_TALL = 2
TOP_LEFT_COLOR = (10, 20, 30, 40)
OTHER_COLOR = (200, 100, 50, 255)
BLUE = (0, 0, 255)


class RecordingFrameCoordinator:
    """A film strip coordinator stand-in that keeps the frame insertions it is told about."""

    def __init__(self) -> None:
        """Start with no frame insertions."""
        self.inserted_frames: list[tuple[str, int]] = []

    def on_frame_inserted(self, animation: str, frame_index: int) -> None:
        """Keep a frame insertion notification.

        Args:
            animation: The animation the frame was inserted into.
            frame_index: Where it was inserted.

        """
        self.inserted_frames.append((animation, frame_index))


class RecordingParentScene:
    """A parent scene stand-in that keeps the colour it is sent."""

    def __init__(self) -> None:
        """Start with no slider values and no frame insertions."""
        self.slider_values: dict[str, int] = {}
        # The film strip tells the editor's coordinator about insertions (BUGS.md #119)
        self.film_strip_coordinator = RecordingFrameCoordinator()

    @property
    def inserted_frames(self) -> list[tuple[str, int]]:
        """The frame insertions the coordinator was told about."""
        return self.film_strip_coordinator.inserted_frames

    def apply_color(self, *, red: int, green: int, blue: int, alpha: int) -> None:
        """Keep the color sent, by slider name.

        Args:
            red: The red channel.
            green: The green channel.
            blue: The blue channel.
            alpha: The alpha channel.

        """
        self.slider_values = {'R': red, 'G': green, 'B': blue, 'A': alpha}


class RecordingCanvas:
    """A canvas stand-in that keeps the frames it was asked to show."""

    def __init__(self, *, pixels_across: int = 4, pixels_tall: int = 3) -> None:
        """Start with no frames shown.

        Args:
            pixels_across: Canvas width in pixels.
            pixels_tall: Canvas height in pixels.

        """
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self.shown_frames: list[tuple[str, int]] = []

    def show_frame(self, animation: str, frame_index: int) -> None:
        """Keep the frame shown.

        Args:
            animation: The animation shown.
            frame_index: The frame shown.

        """
        self.shown_frames.append((animation, frame_index))


def make_two_by_two_frame() -> SpriteFrame:
    """Build a 2x2 frame whose top-left pixel differs from the other three.

    Returns:
        The frame.

    """
    surface = pygame.Surface((FRAME_PIXELS_ACROSS, FRAME_PIXELS_TALL), pygame.SRCALPHA)
    frame = SpriteFrame(surface, duration=0.5)
    frame.set_pixel_data([TOP_LEFT_COLOR, OTHER_COLOR, OTHER_COLOR, OTHER_COLOR])
    return frame


@pytest.fixture
def real_film_strip_sprite() -> FilmStripSprite:
    """Build a film strip sprite over a real widget showing two 'idle' frames.

    Returns:
        The film strip sprite, in a sprite group.

    """
    animated_sprite = AnimatedSprite()
    animated_sprite.animation_data = {
        'idle': [make_two_by_two_frame(), make_two_by_two_frame()],
    }
    animated_sprite.frame_manager.current_animation = 'idle'
    widget = film_strip.FilmStripWidget(x=0, y=0, width=400, height=120)
    widget.set_animated_sprite(animated_sprite)
    widget.current_animation = 'idle'
    group = pygame.sprite.LayeredDirty()
    return FilmStripSprite(widget, x=0, y=0, width=400, height=120, groups=group)


def frame_layout_of(sprite: FilmStripSprite, frame_index: int) -> pygame.Rect:
    """Return where a frame of the 'idle' animation is laid out in the film strip.

    Args:
        sprite: The film strip sprite.
        frame_index: The frame.

    Returns:
        The frame's layout rect.

    """
    assert sprite.film_strip_widget is not None
    return sprite.film_strip_widget.frame_layouts['idle', frame_index]


def write_png(*, path: Path, size: tuple[int, int], color: tuple[int, ...], alpha: bool) -> str:
    """Write a single-colour PNG.

    Args:
        path: Where to write it.
        size: Its size.
        color: Its colour.
        alpha: Whether it has an alpha channel.

    Returns:
        The path as a string.

    """
    surface = pygame.Surface(size, pygame.SRCALPHA) if alpha else pygame.Surface(size)
    surface.fill(color)
    pygame.image.save(surface, str(path))
    return str(path)


class TestFilmStripSpriteUpdateAndKill:
    """Test FilmStripSprite.update and kill with a real widget."""

    def test_clean_sprite_in_a_group_is_not_redrawn(self, real_film_strip_sprite):
        """A sprite that is not dirty keeps its image."""
        sprite = real_film_strip_sprite
        sprite.image.fill((1, 2, 3, 255))
        sprite.dirty = 0

        sprite.update()

        assert tuple(sprite.image.get_at((0, 0))) == (1, 2, 3, 255)

    def test_dirty_sprite_in_a_group_is_redrawn(self, real_film_strip_sprite):
        """A dirty sprite repaints its image with the film strip."""
        sprite = real_film_strip_sprite
        sprite.image.fill((1, 2, 3, 255))
        sprite.dirty = 1

        sprite.update()

        assert tuple(sprite.image.get_at((0, 0))) != (1, 2, 3, 255)

    def test_update_of_a_sprite_outside_every_group_drops_its_widget(
        self,
        real_film_strip_sprite,
    ):
        """A sprite taken out of its groups (not killed) lets go of its widget on update."""
        sprite = real_film_strip_sprite
        for group in sprite.groups():
            group.remove(sprite)
        assert sprite.film_strip_widget is not None

        sprite.update()

        assert sprite.film_strip_widget is None

    def test_kill_without_widget_attribute_still_leaves_the_groups(self, real_film_strip_sprite):
        """Killing a sprite whose widget attribute is gone still removes it from its groups."""
        sprite = real_film_strip_sprite
        del sprite.film_strip_widget

        sprite.kill()

        assert sprite.groups() == []


class TestFilmStripSpriteColorSampling:
    """Test sampling a frame pixel into the colour sliders."""

    @pytest.mark.draws_frames
    def test_right_click_samples_the_rgba_of_the_clicked_pixel(self, mocker):
        """A right-click on a frame's top-left pixel sends its RGBA to the sliders.

        The real running editor, frame 1 of its animation given a top-left pixel unlike the
        rest; the plain right-click (no key held) is posted as a player's input and delivered by
        the engine's own frame.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            animation = editor.scene.selected_animation
            editor.click_tab(animation=animation, tab_class_name='FilmTabWidget')
            frame = editor.scene.canvas.animated_sprite.animation_data[animation][1]
            width, height = frame.get_size()
            frame.set_pixel_data([TOP_LEFT_COLOR] + [OTHER_COLOR] * (width * height - 1))
            sprite = editor.strip_sprite(animation)
            handled = mocker.spy(sprite, 'on_right_mouse_button_up_event')
            frame_layout = sprite.film_strip_widget.frame_layouts[animation, 1]
            # Inside the thumbnail's first pixel (a thumbnail is larger than its frame)
            position = (sprite.rect.x + frame_layout.x + 1, sprite.rect.y + frame_layout.y + 1)

            editor.run_frame(
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=3),
                pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=3),
            )

            assert handled.spy_return is True
            scene = editor.scene
            assert {
                'R': scene.red_slider.value,
                'G': scene.green_slider.value,
                'B': scene.blue_slider.value,
                'A': scene.alpha_slider.value,
            } == {'R': 10, 'G': 20, 'B': 30, 'A': 40}

    def test_bottom_right_pixel_is_sampled_too(self, real_film_strip_sprite):
        """A click near a frame's bottom-right corner samples the last pixel."""
        sprite = real_film_strip_sprite
        parent_scene = RecordingParentScene()
        sprite.parent_scene = parent_scene  # type: ignore[assignment]
        frame_layout = frame_layout_of(sprite, frame_index=0)

        sprite._sample_color_from_frame('idle', 0, frame_layout.right - 5, frame_layout.bottom - 5)

        assert parent_scene.slider_values == {'R': 200, 'G': 100, 'B': 50, 'A': 255}

    def test_rgb_pixel_is_sampled_as_opaque(self, real_film_strip_sprite):
        """A frame holding RGB pixels is sampled with alpha 255."""
        sprite = real_film_strip_sprite
        parent_scene = RecordingParentScene()
        sprite.parent_scene = parent_scene  # type: ignore[assignment]
        assert sprite.film_strip_widget is not None
        assert sprite.film_strip_widget.animated_sprite is not None
        frame = sprite.film_strip_widget.animated_sprite.animations['idle'][0]
        frame.pixels = [(1, 2, 3)] * 4
        frame_layout = frame_layout_of(sprite, frame_index=0)

        sprite._sample_color_from_frame('idle', 0, frame_layout.x + 5, frame_layout.y + 5)

        assert parent_scene.slider_values == {'R': 1, 'G': 2, 'B': 3, 'A': 255}

    def test_click_outside_the_frame_samples_nothing(self, real_film_strip_sprite):
        """Coordinates outside the frame's layout leave the sliders alone."""
        sprite = real_film_strip_sprite
        parent_scene = RecordingParentScene()
        sprite.parent_scene = parent_scene  # type: ignore[assignment]
        frame_layout = frame_layout_of(sprite, frame_index=0)

        sprite._sample_color_from_frame('idle', 0, frame_layout.right + 1, frame_layout.y + 5)

        assert parent_scene.slider_values == {}

    def test_pixel_beyond_short_pixel_data_samples_nothing(self, real_film_strip_sprite):
        """Pixel data shorter than the frame leaves the sliders alone for missing pixels."""
        sprite = real_film_strip_sprite
        parent_scene = RecordingParentScene()
        sprite.parent_scene = parent_scene  # type: ignore[assignment]
        assert sprite.film_strip_widget is not None
        assert sprite.film_strip_widget.animated_sprite is not None
        frame = sprite.film_strip_widget.animated_sprite.animations['idle'][0]
        frame.pixels = [TOP_LEFT_COLOR]
        frame_layout = frame_layout_of(sprite, frame_index=0)

        sprite._sample_color_from_frame('idle', 0, frame_layout.right - 5, frame_layout.bottom - 5)

        assert parent_scene.slider_values == {}

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: Error sampling color from frame'
    )
    def test_malformed_pixel_is_logged_not_raised(self, real_film_strip_sprite, caplog):
        """A pixel that is not RGB or RGBA is logged and the sliders are left alone."""
        sprite = real_film_strip_sprite
        parent_scene = RecordingParentScene()
        sprite.parent_scene = parent_scene  # type: ignore[assignment]
        assert sprite.film_strip_widget is not None
        assert sprite.film_strip_widget.animated_sprite is not None
        frame = sprite.film_strip_widget.animated_sprite.animations['idle'][0]
        frame.pixels = [(1, 2)] * 4
        frame_layout = frame_layout_of(sprite, frame_index=0)

        sprite._sample_color_from_frame('idle', 0, frame_layout.x + 5, frame_layout.y + 5)

        assert parent_scene.slider_values == {}
        assert 'Error sampling color from frame' in caplog.text

    def test_a_slider_failure_is_not_reported_as_a_sampling_error(
        self,
        real_film_strip_sprite,
        mocker,
        caplog,
    ):
        """Only reading the pixel is guarded: a ValueError setting the sliders propagates."""
        caplog.set_level('ERROR', logger='game.tools.bitmappy')
        sprite = real_film_strip_sprite
        parent_scene = RecordingParentScene()
        sprite.parent_scene = parent_scene  # type: ignore[assignment]
        mocker.patch.object(
            parent_scene,
            'apply_color',
            side_effect=ValueError('slider update failed'),
        )
        frame_layout = frame_layout_of(sprite, frame_index=0)

        with pytest.raises(ValueError, match='slider update failed'):
            sprite._sample_color_from_frame('idle', 0, frame_layout.x + 5, frame_layout.y + 5)

        assert 'Error sampling color from frame' not in caplog.text


class TestFilmStripSpriteHover:
    """Test FilmStripSprite.on_mouse_motion_event hover tracking."""

    @pytest.mark.draws_frames
    def test_motion_is_ignored_without_a_widget(self, idle_editor):
        """A sprite whose widget is gone ignores mouse motion."""
        sprite = idle_editor.strip_sprite('idle')
        position = idle_editor.frame_position(animation='idle', frame=0)
        sprite.film_strip_widget = None

        idle_editor.move_mouse(position)

        assert sprite.film_strip_widget is None

    @pytest.mark.draws_frames
    def test_moving_within_the_same_frame_does_not_redirty(self, idle_editor, mocker):
        """A second motion over the same frame does not mark the widget for redraw.

        In the running editor the frame's own drawing clears ``force_redraw``, so the mark
        itself is watched (``mark_dirty``).
        """
        widget = idle_editor.strip_sprite('idle').film_strip_widget
        center_x, center_y = idle_editor.frame_position(animation='idle', frame=0)
        idle_editor.move_mouse((center_x, center_y))
        marked = mocker.spy(widget, 'mark_dirty')

        idle_editor.move_mouse((center_x + 1, center_y))

        assert widget.hovered_frame == ('idle', 0)
        assert marked.call_count == 0

    @pytest.mark.draws_frames
    def test_moving_outside_without_hover_changes_nothing(self, idle_editor, mocker):
        """Motion outside the strip with nothing hovered leaves the widget clean.

        In the running editor the frame's own drawing clears ``force_redraw``, so the marks
        themselves are watched (``mark_dirty`` and the hover clearing).
        """
        sprite = idle_editor.strip_sprite('idle')
        marked = mocker.spy(sprite.film_strip_widget, 'mark_dirty')
        cleared = mocker.spy(sprite, '_clear_hover_effects')

        idle_editor.move_mouse(idle_editor.canvas_point(x=3, y=3))

        assert marked.call_count == 0
        assert cleared.call_count == 0

    def test_clearing_hover_without_a_widget_does_nothing(self, real_film_strip_sprite):
        """Clearing hover effects after the widget is gone is harmless."""
        sprite = real_film_strip_sprite
        sprite.film_strip_widget = None

        sprite._clear_hover_effects()

        assert sprite.film_strip_widget is None


class TestFilmStripSpriteCanvasDimensions:
    """Test FilmStripSprite._get_canvas_dimensions."""

    def test_parent_canvas_size_wins(self, real_film_strip_sprite):
        """The parent canvas's pixel size is used first."""
        sprite = real_film_strip_sprite
        sprite.parent_canvas = RecordingCanvas(pixels_across=5, pixels_tall=6)  # type: ignore[assignment]

        assert sprite._get_canvas_dimensions() == (5, 6)

    def test_parent_scene_canvas_size_is_used_without_a_parent_canvas(
        self,
        real_film_strip_sprite,
        bitmap_editor,
    ):
        """Without a parent canvas, the parent scene's (the real editor's) canvas size is used."""
        sprite = real_film_strip_sprite
        sprite.parent_canvas = None
        sprite.parent_scene = bitmap_editor

        assert sprite._get_canvas_dimensions() == (
            bitmap_editor.canvas.pixels_across,
            bitmap_editor.canvas.pixels_tall,
        )

    def test_default_size_is_32_by_32(self, real_film_strip_sprite):
        """With no canvas anywhere, the size is 32x32."""
        sprite = real_film_strip_sprite

        assert sprite._get_canvas_dimensions() == (32, 32)


class TestFilmStripSpriteImageDrops:
    """Test replacing and inserting frames from dropped image files."""

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: Failed to convert image'
    )
    def test_unreadable_file_converts_to_nothing(self, real_film_strip_sprite, tmp_path):
        """A file that is not an image gives a refusal carrying the error, not a frame."""
        sprite = real_film_strip_sprite
        bogus_path = tmp_path / 'bogus.png'
        bogus_path.write_bytes(b'not a png')

        refusal = sprite._convert_image_to_sprite_frame(str(bogus_path))

        assert isinstance(refusal, DropAnswer)
        assert refusal.outcome is DropOutcome.REFUSED
        assert refusal.error is not None

    def test_png_converts_to_a_frame_of_the_canvas_size(self, real_film_strip_sprite, tmp_path):
        """A dropped PNG is scaled to the canvas size and keeps its colour."""
        sprite = real_film_strip_sprite
        sprite.parent_canvas = RecordingCanvas(pixels_across=4, pixels_tall=3)  # type: ignore[assignment]
        image_path = write_png(
            path=tmp_path / 'red.png',
            size=(8, 8),
            color=(255, 0, 0),
            alpha=False,
        )

        frame = sprite._convert_image_to_sprite_frame(image_path)

        assert isinstance(frame, SpriteFrame)
        assert frame.get_size() == (4, 3)
        assert frame.get_pixel_data()[0] == (255, 0, 0, 255)

    def test_png_with_alpha_keeps_its_alpha_and_pixel_order(self, real_film_strip_sprite, tmp_path):
        """A PNG with an alpha channel keeps each pixel's alpha, row by row (BUGS.md #87)."""
        sprite = real_film_strip_sprite
        sprite.parent_canvas = RecordingCanvas(pixels_across=2, pixels_tall=2)  # type: ignore[assignment]
        surface = pygame.Surface((2, 2), pygame.SRCALPHA)
        surface.fill((0, 0, 255, 255))
        surface.set_at((1, 0), (10, 20, 30, 0))
        surface.set_at((0, 1), (40, 50, 60, 128))
        image_path = tmp_path / 'alpha.png'
        pygame.image.save(surface, str(image_path))

        frame = sprite._convert_image_to_sprite_frame(str(image_path))

        assert isinstance(frame, SpriteFrame)
        assert frame.get_size() == (2, 2)
        assert frame.get_pixel_data() == [
            (0, 0, 255, 255),
            (10, 20, 30, 0),
            (40, 50, 60, 128),
            (0, 0, 255, 255),
        ]

    @pytest.mark.draws_frames
    def test_dropped_png_replaces_the_frame(self, tmp_path):
        """A real dropped PNG (no mocked conversion) replaces the frame it was dropped on."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            image_path = editor.write_picture(tmp_path / 'green.png', color=(0, 255, 0))
            canvas = editor.scene.canvas

            replaced = editor.strip_sprite('strip_1')._replace_frame_with_image(
                str(image_path), 'strip_1', 0
            )

            assert replaced.outcome is DropOutcome.TAKEN
            assert canvas.animated_sprite.animations['strip_1'][0].get_pixel_data() == [
                (0, 255, 0, 255)
            ] * (canvas.pixels_across * canvas.pixels_tall)

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: Failed to convert image'
    )
    def test_replace_fails_when_the_image_cannot_be_converted(
        self,
        real_film_strip_sprite,
        tmp_path,
    ):
        """A drop that cannot be converted leaves the frame in place."""
        sprite = real_film_strip_sprite
        widget = sprite.film_strip_widget
        assert widget is not None
        assert widget.animated_sprite is not None
        original_frame = widget.animated_sprite.animations['idle'][0]
        broken_path = tmp_path / 'broken.png'
        broken_path.write_bytes(b'not a png')

        assert (
            sprite._replace_frame_with_image(str(broken_path), 'idle', 0).outcome
            is DropOutcome.REFUSED
        )
        assert widget.animated_sprite.animations['idle'][0] is original_frame

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: No animated sprite available'
    )
    def test_replace_fails_without_an_animated_sprite(self, real_film_strip_sprite, tmp_path):
        """A widget with no sprite cannot have a frame replaced."""
        sprite = real_film_strip_sprite
        assert sprite.film_strip_widget is not None
        sprite.film_strip_widget.animated_sprite = None
        image_path = write_png(path=tmp_path / 'blue.png', size=(2, 2), color=BLUE, alpha=False)

        assert (
            sprite._replace_frame_with_image(image_path, 'idle', 0).outcome is DropOutcome.REFUSED
        )

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: Frame index 5 out of range'
    )
    def test_replace_fails_for_a_frame_that_does_not_exist(self, real_film_strip_sprite, tmp_path):
        """A frame index past the animation's end is refused."""
        sprite = real_film_strip_sprite
        assert sprite.film_strip_widget is not None
        assert sprite.film_strip_widget.animated_sprite is not None
        frames_before = list(sprite.film_strip_widget.animated_sprite.animations['idle'])
        image_path = write_png(path=tmp_path / 'blue.png', size=(2, 2), color=BLUE, alpha=False)

        assert (
            sprite._replace_frame_with_image(image_path, 'idle', 5).outcome is DropOutcome.REFUSED
        )
        assert sprite.film_strip_widget.animated_sprite.animations['idle'] == frames_before

    @pytest.mark.draws_frames
    def test_replacing_the_selected_frame_shows_it_on_the_canvas(self, tmp_path):
        """Replacing the frame the editor has selected shows the new pixels on the screen."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            image_path = editor.write_picture(tmp_path / 'blue.png', color=BLUE)

            editor.strip_sprite('strip_1')._replace_frame_with_image(str(image_path), 'strip_1', 0)
            editor.settle()

            assert editor.canvas_screen_rgb(x=1, y=1) == BLUE

    def test_a_replace_needs_the_editor(self, real_film_strip_sprite, tmp_path):
        """A strip with no editor has no undo history to put the replace on: it is refused."""
        sprite = real_film_strip_sprite
        image_path = write_png(path=tmp_path / 'blue.png', size=(2, 2), color=BLUE, alpha=False)

        with pytest.raises(MissingValueError, match='parent scene'):
            sprite._replace_frame_with_image(image_path, 'idle', 0)

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: Failed to convert image'
    )
    def test_insert_fails_when_the_image_cannot_be_converted(
        self, real_film_strip_sprite, tmp_path
    ):
        """A drop that cannot be converted adds no frame."""
        sprite = real_film_strip_sprite
        broken_path = tmp_path / 'broken.png'
        broken_path.write_bytes(b'not a png')

        assert (
            sprite._insert_image_as_new_frame(str(broken_path), 0, 0).outcome is DropOutcome.REFUSED
        )
        assert sprite.film_strip_widget is not None
        assert sprite.film_strip_widget.animated_sprite is not None
        assert len(sprite.film_strip_widget.animated_sprite.animations['idle']) == 2

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: No current animation selected'
    )
    def test_insert_fails_without_a_current_animation(self, real_film_strip_sprite, tmp_path):
        """A widget with no current animation cannot take a new frame."""
        sprite = real_film_strip_sprite
        assert sprite.film_strip_widget is not None
        sprite.film_strip_widget.current_animation = ''
        image_path = write_png(path=tmp_path / 'blue.png', size=(2, 2), color=BLUE, alpha=False)

        assert sprite._insert_image_as_new_frame(image_path, 0, 0).outcome is DropOutcome.REFUSED
        assert sprite.film_strip_widget.animated_sprite is not None
        assert len(sprite.film_strip_widget.animated_sprite.animations['idle']) == 2

    @pytest.mark.draws_frames
    def test_insert_appends_the_frame_and_tells_the_scene(self, tmp_path):
        """An inserted frame goes at the end and is selected, in the strip and the editor."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            image_path = editor.write_picture(tmp_path / 'blue.png', color=BLUE)
            strip = editor.strip_sprite('strip_1')
            canvas = editor.scene.canvas

            assert (
                strip._insert_image_as_new_frame(str(image_path), 0, 0).outcome is DropOutcome.TAKEN
            )
            frames = canvas.animated_sprite.animations['strip_1']
            assert len(frames) == 2
            assert frames[1].get_pixel_data() == [(*BLUE, 255)] * (
                canvas.pixels_across * canvas.pixels_tall
            )
            assert strip.film_strip_widget.selected_frame == 1
            assert (editor.scene.selected_animation, editor.scene.selected_frame) == ('strip_1', 1)
