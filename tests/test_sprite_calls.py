"""The engine's one way to call a method on a sprite of any kind (glitchygames/sprite_calls.py).

bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md: a scene's group may
hold pygame's own sprites, which have none of the engine's methods, so the engine asks first.
"""

import pygame
import pytest

from glitchygames.sprite_calls import call_sprite_handler, skipping_removed, sprite_method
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


class TestSkippingRemoved:
    """``skipping_removed``: the one walk for a dispatch over a snapshot ("removed means skipped").

    The owner's rule, 2026-12-28: an item present when the walk began and not when reached is
    skipped; one removed and added back is delivered; one never present at the start is
    delivered; one added during the walk waits for the next.
    """

    def test_an_item_removed_during_the_walk_is_skipped(self):
        present = {'a', 'b', 'c'}
        reached = []
        for item in skipping_removed(['a', 'b', 'c'], still_present=present.__contains__):
            reached.append(item)
            present.discard('b')
        assert reached == ['a', 'c']

    def test_an_item_removed_and_added_back_is_delivered(self):
        present = {'a', 'b'}
        reached = []
        for item in skipping_removed(['a', 'b'], still_present=present.__contains__):
            reached.append(item)
            present.discard('b')
            present.add('b')
        assert reached == ['a', 'b']

    def test_an_item_never_present_at_the_start_is_delivered(self):
        present = {'a'}
        reached = list(skipping_removed(['a', 'outsider'], still_present=present.__contains__))
        assert reached == ['a', 'outsider']

    def test_an_item_added_during_the_walk_waits_for_the_next(self):
        present = {'a'}
        reached = []
        for item in skipping_removed(['a'], still_present=present.__contains__):
            reached.append(item)
            present.add('late')
        assert reached == ['a']

    def test_the_snapshot_is_taken_when_the_walk_starts(self):
        source = ['a', 'b']
        walk = skipping_removed(source, still_present=lambda item: True)
        first = next(walk)
        source.append('late')
        assert [first, *walk] == ['a', 'b']
