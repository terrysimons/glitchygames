"""The engine's one way to call a method on a sprite of any kind (glitchygames/sprite_calls.py).

bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md: a scene's group may
hold pygame's own sprites, which have none of the engine's methods, so the engine asks first.
"""

import pygame
import pytest

from glitchygames.sprite_calls import call_sprite_handler, sprite_method
from glitchygames.sprites.root_sprite import RootSprite


class KeyPressSprite(pygame.sprite.DirtySprite):
    """pygame's own sprite with one engine handler, noting what it is handed."""

    # Not a method: a sprite may carry a value under a handler's name
    on_key_up_event = 'not a handler'

    def __init__(self) -> None:
        """Start with nothing handed."""
        super().__init__()
        self.handed: list[object] = []

    def on_key_down_event(self, event: object) -> None:
        """Note the event."""
        self.handed.append(event)


def test_a_sprite_with_the_method_is_called_with_the_arguments():
    """The method is called once, with what was given, and the call says it was made."""
    sprite = KeyPressSprite()

    assert call_sprite_handler(sprite, 'on_key_down_event', 'the press') is True
    assert sprite.handed == ['the press']


def test_a_plain_pygame_sprite_is_passed_over():
    """A sprite of pygame's own has none of the engine's methods: nothing is called or raises."""
    sprite = pygame.sprite.DirtySprite()

    assert call_sprite_handler(sprite, 'update_nested_sprites') is False
    assert sprite_method(sprite, 'on_key_up_event') is None


def test_a_value_under_a_methods_name_is_not_a_method():
    """Something under the name that cannot be called is passed over, as no method."""
    sprite = KeyPressSprite()

    assert sprite_method(sprite, 'on_key_up_event') is None
    assert call_sprite_handler(sprite, 'on_key_up_event', 'the release') is False
    assert sprite.handed == []


def test_an_engine_sprite_has_every_hook_the_scene_calls():
    """A RootSprite answers with its own bound method, the one a direct call would reach."""
    sprite = RootSprite()

    method = sprite_method(sprite, 'update_nested_sprites')

    assert method is not None
    assert method == sprite.update_nested_sprites


class FailingHandlerSprite(pygame.sprite.DirtySprite):
    """pygame's own sprite whose handler fails, as a game's handler with a bug would."""

    def on_key_down_event(self, event: object) -> None:
        """Fail with an AttributeError, the error asking would otherwise be mistaken for.

        Raises:
            AttributeError: Always.

        """
        message = f'the handler failed on {event!r}'
        raise AttributeError(message)


def test_an_error_inside_a_handler_reaches_the_caller():
    """Asking catches nothing: a handler's own error, even an AttributeError, propagates."""
    sprite = FailingHandlerSprite()

    with pytest.raises(AttributeError, match='the handler failed'):
        call_sprite_handler(sprite, 'on_key_down_event', 'the press')
