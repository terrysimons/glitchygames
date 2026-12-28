"""The engine's one way to call a method on a sprite of any kind (glitchygames/sprite_calls.py).

bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md: a scene's group may
hold pygame's own sprites, which have none of the engine's methods, so the engine asks first.
"""

import pygame
import pytest

from glitchygames.interfaces import SpriteInterface
from glitchygames.sprite_calls import (
    SpriteHandlerPlans,
    call_sprite_handler,
    membership_check,
    skipping_removed,
    sprite_method,
)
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


class TestMembershipCheck:
    """``membership_check``: the group's fastest "still in it" question, with ``in``'s answers.

    A pygame group answers from its own ``spritedict``; any other container is asked with
    ``in``. Both are views, so a later add or remove is seen (the walk asks as each item is
    reached).
    """

    def test_a_pygame_group_is_asked_through_its_sprite_table(self):
        group = pygame.sprite.LayeredDirty()
        member = pygame.sprite.DirtySprite()
        outsider = pygame.sprite.DirtySprite()
        group.add(member)

        check = membership_check(group)

        assert check == group.spritedict.__contains__
        assert check(member) is True
        assert check(outsider) is False

    def test_a_pygame_group_check_sees_a_later_removal_and_addition(self):
        group = pygame.sprite.Group()
        sprite = pygame.sprite.Sprite()
        group.add(sprite)
        check = membership_check(group)

        group.remove(sprite)
        assert check(sprite) is False
        group.add(sprite)
        assert check(sprite) is True

    def test_a_container_without_a_sprite_table_is_asked_with_in(self):
        members = ['a', 'b']
        check = membership_check(members)

        members.remove('b')

        assert check('a') is True
        assert check('b') is False

    def test_a_pygame_group_walk_skips_a_sprite_removed_during_it(self):
        group = pygame.sprite.LayeredDirty()
        first, second = pygame.sprite.DirtySprite(), pygame.sprite.DirtySprite()
        group.add(first, second)
        reached = []

        for sprite in skipping_removed([first, second], still_present=membership_check(group)):
            reached.append(sprite)
            group.remove(second)

        assert reached == [first]


HOOK = 'update_nested_sprites'


def _plans() -> SpriteHandlerPlans:
    """Return plans that know SpriteInterface's empty hook, as a scene's do."""
    return SpriteHandlerPlans(empty_defaults={HOOK: SpriteInterface.update_nested_sprites})


class _EmptyHookSprite(RootSprite):
    """An engine sprite with SpriteInterface's empty hook."""


class _OwnHookSprite(RootSprite):
    """An engine sprite whose hook does work."""

    def update_nested_sprites(self):
        """Note the call."""
        self.noted = True


class TestSpriteHandlerPlans:
    """``SpriteHandlerPlans.handler_for_sprite`` answers as ``sprite_method`` does, per class."""

    def test_a_class_defining_the_hook_gives_the_bound_method(self):
        sprite = _OwnHookSprite()

        assert _plans().handler_for_sprite(sprite, HOOK) == sprite.update_nested_sprites

    def test_the_empty_default_and_a_missing_hook_give_nothing(self):
        plans = _plans()

        assert plans.handler_for_sprite(_EmptyHookSprite(), HOOK) is None
        assert plans.handler_for_sprite(pygame.sprite.DirtySprite(), HOOK) is None

    def test_a_hook_given_to_one_instance_is_found_though_its_class_has_none(self):
        plans = _plans()
        sprite = _EmptyHookSprite()
        assert plans.handler_for_sprite(sprite, HOOK) is None
        sprite.update_nested_sprites = lambda: None

        assert plans.handler_for_sprite(sprite, HOOK) == sprite.update_nested_sprites

    def test_a_sprite_answering_for_any_name_is_asked_by_name(self):
        class AnswersForAnyName(pygame.sprite.DirtySprite):
            def __getattr__(self, name):
                if name == HOOK:
                    return lambda: None
                raise AttributeError(name)

        sprite = AnswersForAnyName()

        assert _plans().handler_for_sprite(sprite, HOOK) is not None
        assert _plans().handler_for_sprite(sprite, 'on_key_up_event') is None

    def test_a_value_under_the_name_is_not_a_handler(self):
        assert _plans().handler_for_sprite(KeyPressSprite(), 'on_key_up_event') is None

    def test_a_sprite_without_an_instance_dict_has_nothing_unless_its_class_does(self):
        class Slotted:
            __slots__ = ()

        assert _plans().handler_for_sprite(Slotted(), HOOK) is None

    def test_the_decision_is_kept_per_class_and_per_instance_of_the_plans(self, mocker):
        plans = _plans()
        decide = mocker.spy(plans, '_decide')

        for _ in range(3):
            plans.handler_for_sprite(_OwnHookSprite(), HOOK)
        plans.handler_for_sprite(_EmptyHookSprite(), HOOK)
        _plans().handler_for_sprite(_OwnHookSprite(), HOOK)

        assert decide.call_count == 2

    def test_a_kind_is_decided_once_per_class(self, mocker):
        plans = _plans()
        sprite = _OwnHookSprite()

        assert plans.is_kind_of(sprite, RootSprite) is True
        assert plans.is_kind_of(sprite, pygame.sprite.Group) is False
        assert plans.is_kind_of(_OwnHookSprite(), RootSprite) is True
        assert plans.is_kind_of(_EmptyHookSprite(), _OwnHookSprite) is False


class _RecordingSprite(pygame.sprite.DirtySprite):
    """A sprite that notes each ``tick`` it is called with."""

    def __init__(self, *, log: list[str]) -> None:
        super().__init__()
        self.log = log

    def tick(self, amount: float) -> None:
        self.log.append(f'{id(self)}:{amount}')


class TestCallOnEachPresent:
    """``call_on_each_present`` is the per-frame pass: ask first, per class, in the walk's order."""

    def test_each_present_sprite_is_called_in_order_with_the_arguments(self):
        log: list[str] = []
        sprites = [_RecordingSprite(log=log) for _ in range(3)]

        _plans().call_on_each_present(
            sprites=sprites, present=set(sprites), handler_name='tick', arguments=(0.5,)
        )

        assert log == [f'{id(sprite)}:0.5' for sprite in sprites]

    def test_a_sprite_that_is_not_present_when_its_turn_comes_is_passed_over(self):
        log: list[str] = []
        first, second = _RecordingSprite(log=log), _RecordingSprite(log=log)
        present = {first, second}

        class Removing(_RecordingSprite):
            def tick(self, amount):
                super().tick(amount)
                present.discard(second)

        remover = Removing(log=log)
        present.add(remover)
        _plans().call_on_each_present(
            sprites=[remover, second, first], present=present, handler_name='tick', arguments=(1,)
        )

        assert log == [f'{id(remover)}:1', f'{id(first)}:1']

    def test_sprites_without_the_handler_are_passed_over_and_one_with_its_own_is_called(self):
        log: list[str] = []

        class GivenItsOwn(pygame.sprite.DirtySprite):
            def __init__(self):
                super().__init__()
                self.tick = lambda amount: log.append(f'own:{amount}')

        sprites = [pygame.sprite.DirtySprite(), GivenItsOwn(), _EmptyHookSprite()]

        _plans().call_on_each_present(
            sprites=sprites, present=set(sprites), handler_name='tick', arguments=(2,)
        )

        assert log == ['own:2']

    def test_a_class_is_decided_once_over_many_calls(self, mocker):
        log: list[str] = []
        sprites = [_RecordingSprite(log=log) for _ in range(4)]
        plans = _plans()
        decide = mocker.spy(plans, '_decide')

        for _ in range(3):
            plans.call_on_each_present(
                sprites=sprites, present=set(sprites), handler_name='tick', arguments=(1,)
            )

        assert decide.call_count == 1
        assert len(log) == 12
