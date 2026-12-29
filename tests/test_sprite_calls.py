"""The engine's one way to call a method on a sprite of any kind (glitchygames/sprite_calls.py).

bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md: a scene's group may
hold pygame's own sprites, which have none of the engine's methods, so the engine asks first.
"""

from typing import Any

import pygame
import pytest

from glitchygames.interfaces import SpriteInterface
from glitchygames.sprite_calls import (
    RemovalNotingGroup,
    SpriteHandlerPlans,
    call_sprite_handler,
    engine_groups_that_hear_every_removal_of,
    membership_check,
    skipping_removed,
    skipping_removed_from_group,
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

    def test_a_slotted_sprite_without_the_handler_is_passed_over_every_time(self):
        class Slotted:
            __slots__ = ()

        sprites = [Slotted(), Slotted()]
        plans = _plans()

        for _ in range(2):
            plans.call_on_each_present(sprites=sprites, present=set(sprites), handler_name='tick')

        assert plans.handler_for_sprite(sprites[0], 'tick') is None

    def test_a_handler_given_to_an_instance_after_its_class_was_decided_is_called(self):
        log: list[str] = []

        class DeclaresTickWithoutDefining(RootSprite):
            tick: object

        sprite = DeclaresTickWithoutDefining()
        plans = _plans()
        plans.call_on_each_present(sprites=[sprite], present={sprite}, handler_name='tick')
        sprite.tick = lambda: log.append('own')

        plans.call_on_each_present(sprites=[sprite], present={sprite}, handler_name='tick')

        assert log == ['own']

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


class _QuestionCountingSprite(pygame.sprite.DirtySprite):
    """A sprite counting how often a group table hashes it: each membership question does.

    The table is a ``dict`` (``spritedict``): ``sprite in table`` hashes the sprite once.
    """

    def __init__(self) -> None:
        """Start with no question asked."""
        super().__init__()
        self.questions = 0

    def __hash__(self) -> int:
        """Count the question, then hash as the base class does (by identity)."""
        self.questions += 1
        return id(self)

    def __eq__(self, other: object) -> bool:
        """Equal only to itself, as the base class."""
        return self is other

    def dt_tick(self, dt: float) -> None:
        """Do nothing: the walk's own cost is what is counted."""


def _question_counting_sprites(count: int) -> list[_QuestionCountingSprite]:
    return [_QuestionCountingSprite() for _ in range(count)]


def _questions(sprites: list[_QuestionCountingSprite]) -> int:
    """Return the membership questions asked about the sprites, and start counting again."""
    asked = sum(sprite.questions for sprite in sprites)
    for sprite in sprites:
        sprite.questions = 0
    return asked


def _sprites(count: int) -> list[pygame.sprite.DirtySprite]:
    return [pygame.sprite.DirtySprite() for _ in range(count)]


# The engine's group (notes who left) and a plain pygame group (asked per sprite): the walks'
# rule is the same for both, and for any other container a game may hand a scene
GROUP_KINDS = [
    pytest.param(RemovalNotingGroup, id='engine-group'),
    pytest.param(pygame.sprite.LayeredDirty, id='plain-pygame-group'),
    pytest.param(pygame.sprite.Group, id='plain-pygame-sprite-group'),
]


class TestRemovalNotingGroup:
    """``RemovalNotingGroup`` notes each removal and addition made while a walk is open.

    Every pygame removal goes through ``remove_internal`` (``kill()``, ``remove()``, ``empty()``),
    every addition through ``add_internal``.
    """

    def test_it_is_a_layered_dirty_group_that_holds_what_it_is_given(self):
        first, second = _sprites(2)

        group = RemovalNotingGroup(first, second)

        assert isinstance(group, pygame.sprite.LayeredDirty)
        assert group.sprites() == [first, second]

    def test_its_options_are_layered_dirtys(self):
        sprite = pygame.sprite.DirtySprite()

        group = RemovalNotingGroup(sprite, layer=3)

        assert group.get_layer_of_sprite(sprite) == 3

    def test_nothing_is_noted_while_no_walk_is_open(self):
        group = RemovalNotingGroup()
        sprite = pygame.sprite.DirtySprite()

        group.add(sprite)
        sprite.kill()
        log = group.begin_walk()

        assert log == []

    @pytest.mark.parametrize(
        'removal',
        [
            pytest.param(lambda group, sprite: sprite.kill(), id='kill'),
            pytest.param(lambda group, sprite: group.remove(sprite), id='remove'),
            pytest.param(lambda group, sprite: group.empty(), id='empty'),
        ],
    )
    def test_every_way_pygame_removes_a_sprite_is_noted(self, removal):
        group = RemovalNotingGroup()
        sprite = pygame.sprite.DirtySprite()
        group.add(sprite)
        log = group.begin_walk()

        removal(group, sprite)

        assert log == [(sprite, True)]
        assert sprite not in group

    def test_an_addition_is_noted_after_the_removal_it_follows(self):
        group = RemovalNotingGroup()
        sprite = pygame.sprite.DirtySprite()
        group.add(sprite)
        log = group.begin_walk()

        sprite.kill()
        group.add(sprite)

        assert log == [(sprite, True), (sprite, False)]
        assert sprite in group

    def test_walks_nest_and_each_closes_only_its_own_log(self):
        group = RemovalNotingGroup()
        first, second = _sprites(2)
        group.add(first, second)
        outer = group.begin_walk()
        first.kill()
        inner = group.begin_walk()
        second.kill()
        group.end_walk(inner)
        group.add(second)
        group.end_walk(outer)
        group.add(first)

        assert outer == [(first, True), (second, True), (second, False)]
        assert inner == [(second, True)]

    def test_a_walk_closed_out_of_order_closes_only_itself(self):
        group = RemovalNotingGroup()
        first, second = _sprites(2)
        group.add(first, second)
        outer = group.begin_walk()
        inner = group.begin_walk()

        group.end_walk(outer)
        first.kill()
        group.end_walk(inner)
        second.kill()

        assert outer == []
        assert inner == [(first, True)]

    def test_closing_a_log_that_is_not_open_changes_nothing(self):
        group = RemovalNotingGroup()
        sprite = pygame.sprite.DirtySprite()
        group.add(sprite)
        log = group.begin_walk()

        group.end_walk([])
        sprite.kill()

        assert log == [(sprite, True)]


class TestSkippingRemovedFromGroup:
    """``skipping_removed_from_group`` follows ``skipping_removed``'s rule on any kind of group.

    Removed means skipped; removed and added back is reached; never present at the start is
    reached; added during the walk waits for the next. The engine's group answers without asking
    when nothing left; the others are asked.
    """

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_a_sprite_removed_during_the_walk_is_skipped(self, group_class):
        group = group_class()
        first, second, third = _sprites(3)
        group.add(first, second, third)
        reached = []

        for sprite in skipping_removed_from_group([first, second, third], group=group):
            reached.append(sprite)
            second.kill()

        assert reached == [first, third]

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_a_sprite_removed_and_added_back_is_reached(self, group_class):
        group = group_class()
        first, second = _sprites(2)
        group.add(first, second)
        reached = []

        for sprite in skipping_removed_from_group([first, second], group=group):
            reached.append(sprite)
            if sprite is first:
                second.kill()
                group.add(second)

        assert reached == [first, second]

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_a_sprite_removed_added_back_and_removed_again_is_skipped(self, group_class):
        group = group_class()
        first, second = _sprites(2)
        group.add(first, second)
        reached = []

        for sprite in skipping_removed_from_group([first, second], group=group):
            reached.append(sprite)
            second.kill()
            group.add(second)
            second.kill()

        assert reached == [first]

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_a_sprite_that_was_never_in_the_group_is_reached(self, group_class):
        group = group_class()
        member, outsider = _sprites(2)
        group.add(member)
        reached = []

        for sprite in skipping_removed_from_group([member, outsider], group=group):
            reached.append(sprite)
            member.kill()

        assert reached == [member, outsider]

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_an_outsider_that_joins_and_leaves_during_the_walk_is_reached(self, group_class):
        group = group_class()
        member, outsider = _sprites(2)
        group.add(member)
        reached = []

        for sprite in skipping_removed_from_group([member, outsider], group=group):
            reached.append(sprite)
            if sprite is member:
                group.add(outsider)
                outsider.kill()

        assert reached == [member, outsider]

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_a_sprite_added_during_the_walk_waits_for_the_next(self, group_class):
        group = group_class()
        first, newcomer = _sprites(2)
        group.add(first)
        reached = []

        for sprite in skipping_removed_from_group([first], group=group):
            reached.append(sprite)
            group.add(newcomer)

        assert reached == [first]
        assert newcomer in group

    def test_a_plain_container_is_asked_with_in(self):
        members = ['a', 'b', 'c']
        reached = []

        for item in skipping_removed_from_group(list(members), group=members):
            reached.append(item)
            if item == 'a':
                members.remove('b')

        assert reached == ['a', 'c']

    def test_the_engines_group_is_asked_nothing_about_a_sprite_when_nothing_left(self):
        group = RemovalNotingGroup()
        sprites = _question_counting_sprites(5)
        group.add(*sprites)
        _questions(sprites)

        reached = list(skipping_removed_from_group(sprites, group=group))

        assert reached == sprites
        assert _questions(sprites) == 0

    def test_a_plain_pygame_group_is_asked_about_every_sprite(self):
        group = pygame.sprite.LayeredDirty()
        sprites = _question_counting_sprites(5)
        group.add(*sprites)
        _questions(sprites)

        reached = list(skipping_removed_from_group(sprites, group=group))

        assert reached == sprites
        # Once each at the start, once each as it is reached
        assert _questions(sprites) == 2 * len(sprites)

    def test_the_walk_is_closed_when_it_ends_early_or_fails(self):
        group = RemovalNotingGroup()
        sprites = _sprites(3)
        group.add(*sprites)

        for _ in skipping_removed_from_group(sprites, group=group):
            break
        walk = skipping_removed_from_group(sprites, group=group)
        next(walk)
        del walk

        assert group._walk_logs == []  # the proof that no walk is left open


def _walk_of(group: pygame.sprite.AbstractGroup[Any]) -> dict[str, Any]:
    """Return the ``sprites`` a walk of the group is given (none for the engine's group)."""
    if isinstance(group, RemovalNotingGroup):
        return {}
    return {'sprites': group.sprites()}


class TestCallOnEachPresentOnAGroup:
    """``call_on_each_present`` on a scene's group: the same rule for each kind of group."""

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_a_sprite_removed_by_an_earlier_call_is_skipped_and_one_added_back_is_called(
        self, group_class
    ):
        log: list[str] = []
        group = group_class()
        remover = _RecordingSprite(log=log)
        victim = _RecordingSprite(log=log)
        mover = _RecordingSprite(log=log)
        late = _RecordingSprite(log=log)

        class Removing(_RecordingSprite):
            def tick(self, amount):
                super().tick(amount)
                victim.kill()
                mover.kill()
                group.add(mover)
                group.add(late)

        acting = Removing(log=log)
        group.add(acting, remover, victim, mover)

        _plans().call_on_each_present(
            present=group, handler_name='tick', arguments=(1,), **_walk_of(group)
        )

        assert log == [f'{id(acting)}:1', f'{id(remover)}:1', f'{id(mover)}:1']

    @pytest.mark.parametrize('group_class', GROUP_KINDS)
    def test_the_whole_group_is_called_in_the_groups_order_when_nothing_leaves(self, group_class):
        log: list[str] = []
        group = group_class()
        sprites = [_RecordingSprite(log=log) for _ in range(4)]
        group.add(*sprites)

        _plans().call_on_each_present(
            present=group, handler_name='tick', arguments=(2,), **_walk_of(group)
        )

        assert log == [f'{id(sprite)}:2' for sprite in group.sprites()]

    def test_the_engines_group_is_asked_nothing_when_nothing_left(self):
        group = RemovalNotingGroup()
        sprites = _question_counting_sprites(5)
        group.add(*sprites)
        _questions(sprites)

        _plans().call_on_each_present(
            present=group, handler_name='dt_tick', arguments=(1,), **_walk_of(group)
        )

        assert _questions(sprites) == 0

    def test_a_plain_pygame_group_is_asked_about_every_sprite(self):
        group = pygame.sprite.LayeredDirty()
        sprites = _question_counting_sprites(5)
        group.add(*sprites)
        _questions(sprites)

        _plans().call_on_each_present(
            present=group, handler_name='dt_tick', arguments=(1,), **_walk_of(group)
        )

        assert _questions(sprites) == len(sprites)

    def test_a_walk_no_sprite_answers_opens_no_walk_log(self, mocker):
        """No sprite has the handler, so no code runs in the walk and nothing can leave in it.

        The log is a fixed cost of every walk (a list, an entry in the group's open walks, a
        close), and most frames' nested-sprites pass finds nothing to call
        (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md). A count, not a time.
        """
        group = RemovalNotingGroup()
        group.add(*_sprites(3), _EmptyHookSprite())
        plans = _plans()
        # The first walk decides each class (running the code that decides), so it opens a log
        plans.call_on_each_present(present=group, handler_name=HOOK)
        opened = mocker.spy(RemovalNotingGroup, 'begin_walk')

        for _ in range(2):
            plans.call_on_each_present(present=group, handler_name=HOOK)

        assert opened.call_count == 0

    def test_a_walk_opens_its_log_before_the_first_sprite_that_runs_code(self, mocker):
        """Sprites passed over come first; the sprite that kills a later one is still noted.

        The log opens at the first call, so a removal made by it is in the log and the victim,
        later in the same walk, is passed over.
        """
        log: list[str] = []
        group = RemovalNotingGroup()
        passed_over = pygame.sprite.DirtySprite()
        victim = _RecordingSprite(log=log)

        class Killer(_RecordingSprite):
            def tick(self, amount):
                super().tick(amount)
                victim.kill()

        killer = Killer(log=log)
        group.add(passed_over, killer, victim)
        opened = mocker.spy(RemovalNotingGroup, 'begin_walk')

        _plans().call_on_each_present(present=group, handler_name='tick', arguments=(1,))

        assert log == [f'{id(killer)}:1']
        assert opened.call_count == 1

    def test_a_handler_that_raises_leaves_no_walk_open(self):
        group = RemovalNotingGroup()

        class Failing(_RecordingSprite):
            def tick(self, amount):
                message = 'the tick failed'
                raise RuntimeError(message)

        group.add(Failing(log=[]))

        with pytest.raises(RuntimeError, match='the tick failed'):
            _plans().call_on_each_present(present=group, handler_name='tick', arguments=(1,))

        assert group._walk_logs == []  # the proof that no walk is left open

    def test_a_foreign_sprite_cannot_be_handed_to_the_engines_group_walk(self):
        """The engine group's walk takes its own snapshot: a sprites list is refused, none called.

        Its fast path asks nothing while nothing has left, so a sprite that is not in the group
        would be called; the way in is closed instead of documented.
        """
        log: list[str] = []
        group = RemovalNotingGroup()
        member, foreign = _RecordingSprite(log=log), _RecordingSprite(log=log)
        group.add(member)

        with pytest.raises(ValueError, match='own snapshot'):
            _plans().call_on_each_present(
                sprites=[member, foreign], present=group, handler_name='tick', arguments=(1,)
            )

        assert log == []

    def test_a_walk_of_a_container_that_is_no_group_needs_its_sprites(self):
        with pytest.raises(ValueError, match='needs the sprites'):
            _plans().call_on_each_present(present=set(), handler_name='tick')

    def test_a_foreign_sprite_handed_to_a_plain_group_walk_is_not_called(self):
        """As before: a sprite that is not present is passed over."""
        log: list[str] = []
        group = pygame.sprite.LayeredDirty()
        member, foreign = _RecordingSprite(log=log), _RecordingSprite(log=log)
        group.add(member)

        _plans().call_on_each_present(
            sprites=[member, foreign], present=group, handler_name='tick', arguments=(1,)
        )

        assert log == [f'{id(member)}:1']

    def test_a_plain_pygame_group_walk_takes_the_groups_snapshot_when_given_none(self):
        log: list[str] = []
        group = pygame.sprite.LayeredDirty()
        sprites = [_RecordingSprite(log=log) for _ in range(3)]
        group.add(*sprites)

        _plans().call_on_each_present(present=group, handler_name='tick', arguments=(1,))

        assert log == [f'{id(sprite)}:1' for sprite in group.sprites()]


class TestEngineGroupsThatHearEveryRemoval:
    """A pass may trust the engine groups' walk logs only for a sprite whose every group is one."""

    @pytest.mark.parametrize(
        ('group_kinds', 'heard'),
        [
            pytest.param([RemovalNotingGroup], True, id='engine-group'),
            pytest.param([RemovalNotingGroup, RemovalNotingGroup], True, id='two-engine-groups'),
            pytest.param([pygame.sprite.Group], False, id='plain-group'),
            pytest.param([RemovalNotingGroup, pygame.sprite.Group], False, id='mixed'),
            pytest.param([], False, id='no-group'),
        ],
    )
    def test_the_groups_are_returned_only_when_every_one_reports(self, group_kinds, heard):
        sprite = pygame.sprite.DirtySprite()
        groups = [kind() for kind in group_kinds]
        for group in groups:
            group.add(sprite)

        found = engine_groups_that_hear_every_removal_of(sprite)

        assert found == (groups if heard else None)

    def test_an_object_that_is_not_a_pygame_sprite_is_not_heard_from(self):
        assert engine_groups_that_hear_every_removal_of(object()) is None

    def test_a_kill_through_a_second_group_is_noted_in_each_groups_walk(self):
        first_group, second_group = RemovalNotingGroup(), RemovalNotingGroup()
        sprite = pygame.sprite.DirtySprite()
        first_group.add(sprite)
        second_group.add(sprite)
        groups = engine_groups_that_hear_every_removal_of(sprite)
        assert groups is not None
        logs = [group.begin_walk() for group in groups]

        sprite.kill()

        assert logs == [[(sprite, True)], [(sprite, True)]]
