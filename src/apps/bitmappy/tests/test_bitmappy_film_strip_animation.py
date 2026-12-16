"""Tests for bitmappy.film_strip_animation: preview timing and frame images."""

import logging

import pygame
import pytest

from bitmappy.film_strip import FilmStripWidget
from glitchygames.checks import required
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

FRAME_SIZE = 2


def make_film_strip() -> FilmStripWidget:
    """Build a film strip showing a two-frame 'idle' animation.

    Returns:
        The film strip widget.

    """
    animated_sprite = AnimatedSprite()
    frames = [
        SpriteFrame(pygame.Surface((FRAME_SIZE, FRAME_SIZE), pygame.SRCALPHA), duration=0.5)
        for _ in range(2)
    ]
    animated_sprite.add_animation('idle', frames)
    film_strip = FilmStripWidget(x=0, y=0, width=400, height=120)
    film_strip.set_animated_sprite(animated_sprite)
    film_strip.current_animation = 'idle'
    return film_strip


class TestUpdateAnimations:
    """Test FilmStripAnimation.update_animations preview timing."""

    def test_zero_length_animation_time_is_not_wrapped(self):
        """With a total duration of zero, the preview time keeps growing instead of looping."""
        film_strip = make_film_strip()
        film_strip.preview_frame_durations['idle'] = [0.0, 0.0]
        film_strip.preview_animation_speeds['idle'] = 1.0
        film_strip.preview_animation_times['idle'] = 3.0

        film_strip.animation.update_animations(0.25)

        assert film_strip.preview_animation_times['idle'] == pytest.approx(3.25)


class TestDumpAnimationDebugState:
    """Test FilmStripAnimation.dump_animation_debug_state."""

    def test_dump_logs_the_widget_state_it_has(self, caplog):
        """The dump reads the widget's own redraw flag and preview timing, not stand-in defaults.

        It once read a misspelled ``_force_redraw`` by name, so it always logged False.
        """
        film_strip = make_film_strip()
        film_strip.force_redraw = True
        film_strip.preview_animation_times['idle'] = 1.25

        with caplog.at_level(logging.DEBUG, logger='game.tools.film_strip'):
            film_strip.animation.dump_animation_debug_state(0.016)

        messages = [record.getMessage() for record in caplog.records]
        assert '  force_redraw: True' in messages
        assert any(
            message.startswith('  preview_animation_times: ') and "'idle': 1.25" in message
            for message in messages
        )


class TestDumpAnimatedSpriteDebug:
    """Test FilmStripAnimation.dump_animated_sprite_debug."""

    def test_sprite_without_animations_dumps_only_the_frame_manager(self, caplog):
        """A sprite with no animations logs no per-animation lines but still its FrameManager."""
        film_strip = FilmStripWidget(x=0, y=0, width=400, height=120)
        film_strip.animated_sprite = AnimatedSprite()

        with caplog.at_level(logging.DEBUG, logger='game.tools.film_strip'):
            film_strip.animation.dump_animated_sprite_debug()

        messages = [record.getMessage() for record in caplog.records]
        assert not any(message.startswith("  Animation '") for message in messages)
        assert '  FrameManager debug info:' in messages


class TestRefreshPreviewFrameDurations:
    """Test FilmStripAnimation.refresh_preview_frame_durations."""

    def test_a_changed_duration_is_read_again_without_restarting_the_preview(self):
        """The durations follow the frames; the preview keeps its place in the animation."""
        film_strip = make_film_strip()
        film_strip.animation.initialize_preview_animations()
        film_strip.preview_animation_times['idle'] = 0.25
        required(film_strip.animated_sprite, what='the strip sprite').animation_data['idle'][
            0
        ].duration = 2.0

        film_strip.animation.refresh_preview_frame_durations()

        assert film_strip.preview_frame_durations['idle'] == [2.0, 0.5]
        assert film_strip.preview_animation_times['idle'] == pytest.approx(0.25)

    def test_a_strip_with_no_sprite_has_no_durations_to_read(self):
        """Nothing to read, nothing set, no error."""
        film_strip = FilmStripWidget(x=0, y=0, width=400, height=120)

        film_strip.animation.refresh_preview_frame_durations()

        assert film_strip.preview_frame_durations == {}
