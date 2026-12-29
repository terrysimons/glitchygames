"""No per-frame path asks a runtime Protocol ``isinstance`` question about every sprite.

``isinstance(sprite, SomeProtocol)`` on a ``@runtime_checkable`` Protocol walks every member of
the Protocol each call (about 2.6 microseconds against 0.05 for an attribute read, measured on
Python 3.15). Asked of each sprite each frame it was 63% of the debug overlay's physics panel
(bugs/2026-12-29-runtime-protocol-isinstance-in-per-frame-paths.md).

Two checks hold the class:

1. Behavior: the three per-sprite paths (the physics panel, a tween's update, the hit test's rect
   list read) make no Protocol ``isinstance`` call at all, however many sprites they handle.
2. Source: every ``isinstance`` against a ``@runtime_checkable`` Protocol under ``src/`` is listed
   below with how often it runs. A new one fails: read the attribute instead, or decide once per
   class (``sprite_calls.SpriteHandlerPlans``), or list it here with its frequency. A listed one
   that is gone fails too, so the list stays exact.
"""

from __future__ import annotations

import ast
import typing
from collections import Counter
from typing import TYPE_CHECKING, cast

import pygame
import pytest

from glitchygames.debug.panels import draw_physics_panel
from glitchygames.effects.tween import Tween
from glitchygames.hit_test_rects import hits, note_rect_replaced
from glitchygames.sprites import Sprite
from tests.ast_scanning import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

SOURCE_ROOT = PROJECT_ROOT / 'src'
SPRITE_COUNT = 25

# (file under src, Protocol) -> why one isinstance there is acceptable
ISINSTANCE_ALLOWED: dict[tuple[str, str], str] = {
    # Once per frame, on the one device registry the pump holds: not per sprite
    ('glitchygames/live_sources.py', 'ReadsMidiInput'): 'once per frame, one object',
}


class _Body:
    """A physics body for the panel."""

    velocity_x = 1.0
    velocity_y = 0.0
    world_x = 0.0
    world_y = 0.0
    on_ground = True


class _PhysicsSprite:
    """A sprite with a physics body."""

    def __init__(self, *, x: int) -> None:
        """Place it."""
        self.rect = pygame.Rect(x, 0, 8, 8)
        self.physics = _Body()


class _Target:
    """A tween target with a dirty flag."""

    value = 0.0
    dirty = 0


def count_protocol_isinstance_calls(
    *, mocker: MockerFixture, action: Callable[[], object]
) -> Counter[str]:
    """Run ``action`` and count the Protocol ``isinstance`` calls it makes, by Protocol name.

    Returns:
        Protocol name -> calls.

    """
    metaclass = type(typing.SupportsInt)
    original = cast('Callable[[type, object], bool]', metaclass.__instancecheck__)
    calls: Counter[str] = Counter()

    def counting(protocol: type, instance: object) -> bool:
        calls[protocol.__name__] += 1
        return original(protocol, instance)

    mocker.patch.object(metaclass, '__instancecheck__', counting)
    action()
    return calls


def test_the_physics_panel_asks_no_protocol_question_per_sprite(mocker: MockerFixture) -> None:
    """Drawing the physics panel for many sprites makes no runtime Protocol isinstance call."""
    surface = pygame.Surface((400, 300))
    font = mocker.Mock()
    font.render.side_effect = lambda *_args, **_kwargs: pygame.Surface((4, 4))
    scene = mocker.Mock(all_sprites=[_PhysicsSprite(x=index * 10) for index in range(SPRITE_COUNT)])
    scene.all_sprites.append(object())

    calls = count_protocol_isinstance_calls(
        mocker=mocker,
        action=lambda: draw_physics_panel(
            surface=surface, scene=scene, screen_offset=(0, 0), font=font
        ),
    )

    assert not calls


def test_a_tween_update_asks_no_protocol_question(mocker: MockerFixture) -> None:
    """A tween marks its target dirty without a runtime Protocol isinstance call."""
    targets = [_Target() for _ in range(SPRITE_COUNT)]
    tweens = [
        Tween(target=target, property_name='value', end_value=10.0, duration=1.0)
        for target in targets
    ]

    def update_all() -> None:
        for tween in tweens:
            tween.update(0.1)

    calls = count_protocol_isinstance_calls(mocker=mocker, action=update_all)

    assert not calls
    assert all(target.dirty == 1 for target in targets)


def test_a_rect_list_read_asks_no_protocol_question_per_sprite(mocker: MockerFixture) -> None:
    """Rereading a group's rects after a replaced rect makes no runtime Protocol isinstance call."""
    group = pygame.sprite.LayeredDirty()
    for index in range(SPRITE_COUNT):
        Sprite(x=index * 8, y=0, width=16, height=16, groups=group)
    pointer = pygame.Rect(0, 0, 1, 1)
    hits(group=group, pointer_rect=pointer)

    def reread() -> None:
        note_rect_replaced()
        hits(group=group, pointer_rect=pointer)

    calls = count_protocol_isinstance_calls(mocker=mocker, action=reread)

    assert not calls


def runtime_protocol_names() -> frozenset[str]:
    """Find every ``@runtime_checkable`` class under ``src/``.

    Returns:
        Their names.

    """
    names: set[str] = set()
    for path in SOURCE_ROOT.rglob('*.py'):
        if 'tests' in path.relative_to(SOURCE_ROOT).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef) and any(
                (isinstance(decorator, ast.Name) and decorator.id == 'runtime_checkable')
                or (isinstance(decorator, ast.Attribute) and decorator.attr == 'runtime_checkable')
                for decorator in node.decorator_list
            ):
                names.add(node.name)
    return frozenset(names)


def protocol_isinstance_sites() -> Counter[tuple[str, str]]:
    """Count the ``isinstance`` calls against a runtime Protocol, by file and Protocol.

    Returns:
        (file under src, Protocol name) -> calls.

    """
    protocols = runtime_protocol_names()
    sites: Counter[tuple[str, str]] = Counter()
    for path in SOURCE_ROOT.rglob('*.py'):
        relative = path.relative_to(SOURCE_ROOT)
        if 'tests' in relative.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == 'isinstance'
                and len(node.args) == 2
            ):
                continue
            for name in ast.walk(node.args[1]):
                asked = name.id if isinstance(name, ast.Name) else None
                if isinstance(name, ast.Attribute):
                    asked = name.attr
                if asked in protocols:
                    sites[(relative.as_posix(), asked)] += 1
    return sites


def test_no_unlisted_runtime_protocol_isinstance_under_src() -> None:
    """Every runtime Protocol isinstance in src/ is listed with how often it runs."""
    sites = protocol_isinstance_sites()

    assert set(sites) == set(ISINSTANCE_ALLOWED)
    assert all(count == 1 for count in sites.values())
