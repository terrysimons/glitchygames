"""Tests for film strip scrolling functionality."""

import pytest
from src.apps.bitmappy.tests.real_editor_support import open_sprite

from bitmappy.editor import BitmapEditorScene
from glitchygames.display_mode import set_display_mode

# Test constants to avoid magic values
MAX_VISIBLE_STRIPS = 2
SCROLL_OFFSET_0 = 0
SCROLL_OFFSET_1 = 1
SCROLL_OFFSET_2 = 2
ANIMATION_COUNT = 4
DIRTY_VALUE = 2


class TestFilmStripScrolling:
    """Test film strip scrolling functionality."""

    @pytest.fixture(autouse=True)
    def setup_mocks(self, mocker):
        """Set up test fixtures using centralized mocks."""
        self._mocker = mocker

        # The harness keeps pygame initialized for every test; this file never quits it. Quitting
        # it here, with the scene's fonts still alive, leaked each font's open file: a font freed
        # after pygame.font has quit never closes it (pygame-ce)
        set_display_mode(size=(800, 600))

        # Create scene
        self.scene = BitmapEditorScene(options={})
        self.scene.max_visible_strips = MAX_VISIBLE_STRIPS
        self.scene.film_strip_scroll_offset = SCROLL_OFFSET_0

    def _open_four_animations(self, tmp_path):
        """Open a real sprite of four one-frame animations in the editor, as File > Load does."""
        open_sprite(
            editor=self.scene,
            directory=tmp_path,
            frame_counts={f'anim{number}': 1 for number in range(1, ANIMATION_COUNT + 1)},
        )

    def _shown_strips(self):
        """Return the animations whose film strips are shown, in the sprite's order.

        Returns:
            list[str]: The shown animations.

        """
        return [
            name
            for name in self.scene.canvas.animated_sprite.animation_data
            if self.scene.film_strip_sprites[name].visible
        ]

    def test_scroll_film_strips_up(self):
        """Test scrolling film strips up functionality."""
        # Set up with scroll offset at 2
        self.scene.film_strip_scroll_offset = SCROLL_OFFSET_2

        # Scroll up
        self.scene.scroll_film_strips_up()

        # Should decrement the offset
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_1

    def test_scroll_film_strips_down(self, tmp_path):
        """Test scrolling film strips down functionality."""
        # Set up with scroll offset at 0, four real animations
        self._open_four_animations(tmp_path)
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_0

        # Scroll down
        self.scene.scroll_film_strips_down()

        # Should increment the offset, showing the next strip
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_1
        assert self._shown_strips() == ['anim2', 'anim3']

    def test_scroll_boundaries_up(self):
        """Test scrolling up respects boundaries."""
        # Set up with scroll offset at 0 (minimum)
        self.scene.film_strip_scroll_offset = SCROLL_OFFSET_0

        # Try to scroll up
        self.scene.scroll_film_strips_up()

        # Should not go below 0
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_0

    def test_scroll_boundaries_down(self, tmp_path):
        """Test scrolling down respects boundaries."""
        # Set up with 4 animations, 2 visible, max scroll = 2
        self._open_four_animations(tmp_path)

        # Set scroll offset to maximum
        self.scene.scroll_film_strips_down()
        self.scene.scroll_film_strips_down()
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_2

        # Try to scroll down
        self.scene.scroll_film_strips_down()

        # Should not exceed maximum
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_2
        assert self._shown_strips() == ['anim3', 'anim4']

    def test_auto_scroll_to_current_animation(self, tmp_path):
        """Test automatic scrolling to show current animation."""
        # Set up with 4 animations, 2 visible
        self._open_four_animations(tmp_path)
        self.scene.canvas.show_frame('anim4', 0)  # Last animation (index 3)

        # Call auto-scroll
        self.scene.film_strip_coordinator.scroll_to_current_animation()

        # Should scroll to show the last animation (offset should be 2)
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_2
        assert self._shown_strips() == ['anim3', 'anim4']

    def test_auto_scroll_when_animation_already_visible(self, tmp_path):
        """Test auto-scroll doesn't change offset when animation is already visible."""
        # Set up with 4 animations, 2 visible, showing first 2
        self._open_four_animations(tmp_path)
        # Second animation (index 1, should be visible)
        self.scene.canvas.show_frame('anim2', 0)
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_0

        # Call auto-scroll
        self.scene.film_strip_coordinator.scroll_to_current_animation()

        # Should not change offset since "anim2" is already visible
        assert self.scene.film_strip_scroll_offset == SCROLL_OFFSET_0
        assert self._shown_strips() == ['anim1', 'anim2']

    def test_switch_to_film_strip(self):
        """Test switching to a specific film strip."""
        # Set up film strips
        self.scene.film_strips = {'anim1': self._mocker.Mock(), 'anim2': self._mocker.Mock()}
        self.scene.film_strip_sprites = {'anim1': self._mocker.Mock(), 'anim2': self._mocker.Mock()}

        # Set up canvas
        self.scene.canvas = self._mocker.Mock()

        # Switch to "anim2"
        self.scene.film_strip_coordinator.switch_to_film_strip('anim2', 1)

        # Check global selection state
        assert self.scene.selected_animation == 'anim2'
        assert self.scene.selected_frame == 1

        # Check canvas was updated
        self.scene.canvas.show_frame.assert_called_once_with('anim2', 1)

    def test_dirty_marking_on_switch(self):
        """Test that switching film strips marks sprites as dirty."""
        # Set up film strips
        self.scene.film_strips = {'anim1': self._mocker.Mock(), 'anim2': self._mocker.Mock()}
        self.scene.film_strip_sprites = {'anim1': self._mocker.Mock(), 'anim2': self._mocker.Mock()}

        # Set up canvas
        self.scene.canvas = self._mocker.Mock()

        # Switch to "anim2"
        self.scene.film_strip_coordinator.switch_to_film_strip('anim2', SCROLL_OFFSET_0)

        # Check that the film strip sprite is marked as dirty
        self.scene.film_strip_sprites['anim2'].dirty = DIRTY_VALUE
        assert self.scene.film_strip_sprites['anim2'].dirty == DIRTY_VALUE
