"""Tests for a paddle's or ball's optional sprite file (game_objects/sprite_file_look.py)."""

import pygame
import pytest

from glitchygames.collision.layers import get_sprite_collision_rect
from glitchygames.game_objects import BallSprite, VerticalPaddle
from glitchygames.game_objects.paddle import HorizontalPaddle
from glitchygames.game_objects.sprite_file_look import SpriteFileLook
from glitchygames.sprites.sprite_text import sprite_text_from_frames

RED = (200, 0, 0)
BLUE = (0, 0, 200)
HALF_TINT = (128, 255, 255)
PADDLE_SIZE = (20, 100)
FRAME_SECONDS = 0.1


def solid_frame(*, size, color):
    """Return an opaque frame of one color."""
    surface = pygame.Surface(size, pygame.SRCALPHA)
    surface.fill((*color, 255))
    return surface


def write_two_frame_sprite(tmp_path, *, size):
    """Write a red-then-blue sprite file of the size and return its path."""
    text = sprite_text_from_frames(
        frames=[solid_frame(size=size, color=RED), solid_frame(size=size, color=BLUE)],
        frame_intervals=[FRAME_SECONDS, FRAME_SECONDS],
        name='flash',
    )
    path = tmp_path / 'flash.toml'
    path.write_text(text, encoding='utf-8')
    return path


def write_circle_sprite(tmp_path):
    """Write a one-frame 20x20 sprite whose opaque pixels are a plain ball's circle."""
    plain = BallSprite()
    frame = pygame.Surface((20, 20), pygame.SRCALPHA)
    for x in range(20):
        for y in range(20):
            if plain.image.get_at((x, y))[:3] != (0, 0, 0):
                frame.set_at((x, y), (*RED, 255))
    path = tmp_path / 'circle.toml'
    path.write_text(
        sprite_text_from_frames(frames=[frame], frame_intervals=[1.0], name='circle'),
        encoding='utf-8',
    )
    return path


def test_look_scales_every_frame_to_the_size(tmp_path):
    """Frames drawn at a different size are scaled to exactly the object's size."""
    look = SpriteFileLook(
        sprite_file=write_two_frame_sprite(tmp_path, size=(10, 20)), size=PADDLE_SIZE
    )
    image = pygame.Surface(PADDLE_SIZE)

    look.draw_onto(image=image)

    assert look.frame_count == 2
    assert image.get_size() == PADDLE_SIZE
    assert image.get_at((0, 0))[:3] == RED
    assert image.get_at((19, 99))[:3] == RED


def test_look_plays_its_frames_by_dt_and_loops(tmp_path):
    """advance() reports a frame change, keeps leftover time and loops at the end."""
    look = SpriteFileLook(
        sprite_file=write_two_frame_sprite(tmp_path, size=PADDLE_SIZE), size=PADDLE_SIZE
    )

    assert look.advance(FRAME_SECONDS / 2) is False
    assert look.frame_index == 0
    assert look.advance(FRAME_SECONDS / 2) is True
    assert look.frame_index == 1
    assert look.advance(FRAME_SECONDS) is True
    assert look.frame_index == 0
    # Two whole cycles in one step land on the same frame: no change to draw
    assert look.advance(FRAME_SECONDS * 4) is False


def test_look_with_one_frame_never_changes(tmp_path):
    """A one-frame sprite is drawn once and never redrawn."""
    look = SpriteFileLook(sprite_file=write_circle_sprite(tmp_path), size=(20, 20))

    assert look.advance(10.0) is False


def test_look_tint_multiplies_the_frame(tmp_path):
    """A tint multiplies each pixel; white leaves the frame as drawn."""
    look = SpriteFileLook(
        sprite_file=write_two_frame_sprite(tmp_path, size=PADDLE_SIZE), size=PADDLE_SIZE
    )
    image = pygame.Surface(PADDLE_SIZE)

    look.draw_onto(image=image, tint=HALF_TINT)

    assert image.get_at((5, 5))[:3] == (round(RED[0] * HALF_TINT[0] / 255), 0, 0)


def test_look_leaves_transparent_pixels_at_the_colorkey(tmp_path):
    """On an image with a colorkey, transparent frame pixels stay the colorkey."""
    look = SpriteFileLook(sprite_file=write_circle_sprite(tmp_path), size=(20, 20))
    image = pygame.Surface((20, 20))
    image.set_colorkey(0)

    look.draw_onto(image=image)

    assert image.get_at((0, 0))[:3] == (0, 0, 0)
    assert image.get_at((10, 10))[:3] == RED


@pytest.mark.parametrize('paddle_class', [VerticalPaddle, HorizontalPaddle])
def test_paddle_with_a_sprite_file_keeps_its_rect_and_animates(tmp_path, paddle_class):
    """A sprite-file paddle has the rect of a plain one; its image changes as dt passes."""
    sprite_file = write_two_frame_sprite(tmp_path, size=PADDLE_SIZE)
    plain = paddle_class('p', PADDLE_SIZE, (30, 40), (255, 255, 255), 400)
    sprited = paddle_class(
        'p', PADDLE_SIZE, (30, 40), (255, 255, 255), 400, sprite_file=sprite_file
    )

    assert sprited.rect == plain.rect
    assert sprited.image.get_size() == plain.image.get_size()
    assert sprited.image.get_at((5, 5))[:3] == RED
    sprited.dirty = 0

    sprited.dt_tick(FRAME_SECONDS)

    assert sprited.image.get_at((5, 5))[:3] == BLUE
    assert sprited.dirty == 1
    assert sprited.rect.size == plain.rect.size


def test_paddle_without_a_sprite_file_draws_its_color():
    """No sprite file: the paddle is still its plain colored rectangle."""
    paddle = VerticalPaddle('p', PADDLE_SIZE, (0, 0), RED, 400)

    paddle.dt_tick(1.0)

    assert paddle.image.get_at((5, 5))[:3] == RED


def test_paddle_sprite_is_tinted_by_its_color(tmp_path):
    """A sprite-file paddle multiplies its sprite by its color."""
    sprite_file = write_two_frame_sprite(tmp_path, size=PADDLE_SIZE)

    paddle = VerticalPaddle('p', PADDLE_SIZE, (0, 0), HALF_TINT, 400, sprite_file=sprite_file)

    assert paddle.image.get_at((5, 5))[0] == round(RED[0] * HALF_TINT[0] / 255)


def test_ball_with_a_sprite_file_keeps_its_hitbox(tmp_path):
    """The sprite-file ball's visible pixels are the plain ball's circle, its rect the same."""
    plain = BallSprite()
    sprited = BallSprite(sprite_file=write_circle_sprite(tmp_path))

    assert sprited.rect == plain.rect
    assert sprited.radius == plain.radius
    for x in range(20):
        for y in range(20):
            assert (sprited.image.get_at((x, y))[:3] != (0, 0, 0)) == (
                plain.image.get_at((x, y))[:3] != (0, 0, 0)
            )


def test_ball_sprite_takes_its_color_and_animates(tmp_path):
    """Setting color retints the sprite; dt_tick plays the animation and redraws on a change."""
    path = tmp_path / 'ball_flash.toml'
    frames = []
    for color in (RED, BLUE):
        frame = pygame.Surface((20, 20), pygame.SRCALPHA)
        pygame.draw.circle(frame, (*color, 255), (10, 10), 5)
        frames.append(frame)
    path.write_text(
        sprite_text_from_frames(
            frames=frames, frame_intervals=[FRAME_SECONDS, FRAME_SECONDS], name='ball_flash'
        ),
        encoding='utf-8',
    )
    ball = BallSprite(sprite_file=path)
    assert ball.image.get_at((10, 10))[:3] == RED

    ball.color = HALF_TINT
    assert ball.image.get_at((10, 10))[0] == round(RED[0] * HALF_TINT[0] / 255)
    ball.dt_tick(FRAME_SECONDS)

    assert ball.image.get_at((10, 10))[:3] == (0, 0, round(BLUE[2] * HALF_TINT[2] / 255))


def test_a_tinted_ball_sprite_keeps_its_circle_as_its_hitbox(tmp_path):
    """Tinting never reveals the sprite's transparent pixels: the visible pixels stay the circle."""
    plain = BallSprite()
    sprited = BallSprite(sprite_file=write_circle_sprite(tmp_path))

    sprited.color = (123, 45, 200)

    assert sprited.image.get_bounding_rect() == plain.image.get_bounding_rect()
    assert get_sprite_collision_rect(sprited).size == get_sprite_collision_rect(plain).size
