"""Reading a game's objects for the AI: what's read, what never runs, and the JSON it becomes."""

from __future__ import annotations

import ast
import dataclasses
import enum
import functools
import importlib
import json
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

import pygame
import pytest

import glitchygames
from glitchygames import ai_introspection
from glitchygames.ai_introspection import MAXIMUM_ITEMS, ReadOptions, plain_value, read_object
from glitchygames.camera import ParallaxLayer
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import DEFAULT_FONT_NAME, TextFont, bundled_font
from glitchygames.game_objects.ball import BallSprite
from glitchygames.game_objects.paddle import BasePaddle, HorizontalPaddle, VerticalPaddle
from glitchygames.input.state import IDLE_INPUT, SCANCODE_COUNT, InputSnapshot
from glitchygames.movement import Horizontal
from glitchygames.removed_names import RemovedName
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.game_over_scene import CenteredLineSprite
from glitchygames.scenes.builtin_scenes.pause_scene import PauseOverlay
from glitchygames.sprites import SpriteFactory
from glitchygames.sprites.bitmappy_sprite import BitmappySprite
from glitchygames.sprites.hud_label import HudLabel, HudLabelStyle
from glitchygames.sprites.root_sprite import RootSprite
from glitchygames.sprites.spawned import SpawnedSprite
from glitchygames.testing import ai_reads
from glitchygames.tracing import StableSpriteIds
from glitchygames.ui.dialogs import ConfirmationDialogPanel
from glitchygames.ui.sliders import ColorWellSprite
from glitchygames.ui.text_widgets import TextLine

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def as_json(value: object) -> Any:
    """Round-trip a result through JSON, which also proves it is JSON.

    Returns:
        What JSON gives back.

    """
    return json.loads(json.dumps(value))


class Mood(enum.Enum):
    """An enum value a game might keep."""

    CALM = 1


class Guarded:
    """Stores values, and has a property that must never run."""

    def __init__(self) -> None:
        """Store a little of everything."""
        self.score = 7
        self.mood = Mood.CALM
        self._private_note = 'hidden'
        self.__mangled = 'never'
        self.handler = self.react
        self.callback = functools.partial(print, 'x')
        self.anonymous = lambda: None

    @property
    def explosive(self) -> int:
        """A property: code, so reading it is forbidden.

        Raises:
            AssertionError: Always, failing any test that reads it.

        """
        message = 'a property ran'
        raise AssertionError(message)

    def react(self) -> None:
        """A method: behaviour, not state."""


class Slotted:
    """Stores its values in slots, and has no __dict__."""

    # __weakref__ is a slot too, but holds no value of the object's own
    __slots__ = ('__weakref__', 'left_empty', 'speed')

    def __init__(self) -> None:
        """Fill one slot only."""
        self.speed = 3.5


class Node:
    """Points at another node, to make cycles."""

    def __init__(self, label: str) -> None:
        """Start pointing at nothing."""
        self.label = label
        self.other: Node | None = None


def test_only_stored_values_are_read_and_no_property_or_method_runs():
    """The property would fail the test if it ran; methods and partials are left out."""
    description = as_json(read_object(value=Guarded()))

    assert description == {'class': 'Guarded', 'score': 7, 'mood': 'CALM'}


def test_private_names_only_when_asked_and_dunders_never():
    """The object's own business stays out unless asked for."""
    description = as_json(read_object(value=Guarded(), options=ReadOptions(include_private=True)))

    assert description['_private_note'] == 'hidden'
    # __mangled is stored as _Guarded__mangled, which looks merely private: it must still stay out
    assert not [name for name in description if 'mangled' in name or name.startswith('__')]


def test_a_mangled_name_from_a_parent_class_stays_out_too():
    """Each class in the hierarchy mangles with its own name."""

    class Child(Guarded):
        """Inherits Guarded's mangled attribute."""

    assert '_Guarded__mangled' not in as_json(
        read_object(value=Child(), options=ReadOptions(include_private=True))
    )


def test_slots_are_read_and_an_empty_slot_is_left_out():
    """An object with no __dict__ is still read, from its slots."""
    assert as_json(read_object(value=Slotted())) == {'class': 'Slotted', 'speed': 3.5}


def test_an_attribute_stored_under_a_dunder_name_stays_out():
    """Even when a game stores one on purpose."""
    guarded = Guarded()
    guarded.__dict__['__note__'] = 'internal'

    assert '__note__' not in as_json(
        read_object(value=guarded, options=ReadOptions(include_private=True))
    )


def test_values_become_json():
    """Rects, colours, surfaces, classes and containers, all JSON-ready."""
    assert as_json(plain_value(value=pygame.Rect(1, 2, 3, 4), depth=1, sprite_ids=None)) == [
        1,
        2,
        3,
        4,
    ]
    assert as_json(plain_value(value=pygame.FRect(1.5, 2, 3, 4), depth=1, sprite_ids=None)) == [
        1.5,
        2,
        3,
        4,
    ]
    assert as_json(plain_value(value=pygame.Color(1, 2, 3), depth=1, sprite_ids=None)) == [
        1,
        2,
        3,
        255,
    ]
    assert as_json(plain_value(value=pygame.Surface((8, 6)), depth=1, sprite_ids=None)) == {
        'surface': [8, 6]
    }
    assert as_json(plain_value(value=Mood, depth=1, sprite_ids=None)) == '<class Mood>'
    assert as_json(plain_value(value=(1, 'two', None), depth=1, sprite_ids=None)) == [
        1,
        'two',
        None,
    ]
    assert as_json(plain_value(value={5: frozenset({True})}, depth=1, sprite_ids=None)) == {
        '5': [True]
    }


def test_long_containers_keep_their_first_items_and_say_how_many_more():
    """So a list of thousands can't flood a prompt."""
    many = list(range(MAXIMUM_ITEMS + 3))
    mapping = {number: number for number in many}

    listed = as_json(plain_value(value=many, depth=1, sprite_ids=None))
    mapped = as_json(plain_value(value=mapping, depth=1, sprite_ids=None))

    assert listed == [*range(MAXIMUM_ITEMS), '... 3 more']
    assert len(mapped) == MAXIMUM_ITEMS + 1
    assert mapped['...'] == '3 more'


def test_nested_objects_expand_to_the_depth_and_are_named_below_it():
    """One level down by default; deeper only when asked."""
    outer = Node('outer')
    outer.other = Node('inner')
    outer.other.other = Node('deepest')

    shallow = as_json(read_object(value=outer, depth=0))
    default = as_json(read_object(value=outer))

    assert shallow['other'] == '<Node>'
    assert default['other'] == {'class': 'Node', 'label': 'inner', 'other': '<Node>'}


def test_a_cycle_ends_at_the_object_met_again():
    """However deep the reading may go."""
    first, second = Node('first'), Node('second')
    first.other, second.other = second, first

    description = as_json(read_object(value=first, depth=50))

    assert description['other'] == {'class': 'Node', 'label': 'second', 'other': '<Node>'}


def test_sprites_are_named_by_their_stable_ids_and_groups_by_their_members():
    """As the AI and recordings name them, never by expanding a whole group."""
    sprite_ids = StableSpriteIds()
    group = pygame.sprite.Group()
    first = pygame.sprite.Sprite(group)
    second = pygame.sprite.Sprite(group)
    holder = Node('holder')
    holder.other = None
    holder.__dict__['group'] = group
    holder.__dict__['favourite'] = second

    description = as_json(read_object(value=holder, depth=0, sprite_ids=sprite_ids))
    expanded = as_json(read_object(value=first, sprite_ids=sprite_ids))

    assert sorted(description['group']) == ['Sprite#0', 'Sprite#1']
    assert description['favourite'] == sprite_ids.id_for(second)
    assert expanded['id'] == sprite_ids.id_for(first)


def test_a_real_ball_shows_its_speed_and_turns_into_json():
    """PaddleSlap's balls keep speed where a description reading velocity_x couldn't see it."""
    ball = BallSprite()
    ball.speed.x, ball.speed.y = -275.0, 137.5

    description = as_json(read_object(value=ball, sprite_ids=StableSpriteIds()))

    assert description['speed']['x'] == pytest.approx(-275.0)
    assert description['speed']['y'] == pytest.approx(137.5)
    assert description['id'] == 'BallSprite#0'
    json.dumps(description)


class Reporting:
    """Has properties a copy of the game may run, and some it may never."""

    def __init__(self) -> None:
        """Store a stored value and some plumbing."""
        self.lives = 3
        self.dirty = 1
        self.hud_font = pygame.font.Font(None, 12)

    @property
    def on_ground(self) -> bool:
        """A property a game might compute."""
        return True

    @property
    def broken(self) -> int:
        """A property that raises.

        Raises:
            ValueError: Always.

        """
        message = 'broken'
        raise ValueError(message)

    @property
    def screenshot(self) -> int:
        """Renders a picture in a real scene: must never run.

        Raises:
            AssertionError: Always, failing any test that runs it.

        """
        message = 'screenshot ran'
        raise AssertionError(message)

    @property
    def _private_total(self) -> int:
        """A private property."""
        return 9

    @property
    def lives_left(self) -> int:
        """A property computed from what's stored."""
        return self.lives


def test_properties_run_only_when_asked_and_a_raising_one_is_named():
    """For the AI's copies of the game; screenshot never, private only when asked."""
    stored_only = as_json(read_object(value=Reporting()))
    with_properties = as_json(
        read_object(value=Reporting(), options=ReadOptions(include_properties=True))
    )
    everything = as_json(
        read_object(
            value=Reporting(), options=ReadOptions(include_properties=True, include_private=True)
        )
    )

    assert stored_only == {'class': 'Reporting', 'lives': 3}
    assert with_properties == {
        'class': 'Reporting',
        'lives': 3,
        'on_ground': True,
        'broken': '<raised ValueError>',
        'lives_left': 3,
    }
    assert everything['_private_total'] == 9
    assert 'screenshot' not in everything


def test_plumbing_fonts_and_sounds_only_when_asked():
    """The game's state is what's left by default."""
    assert as_json(read_object(value=Reporting(), options=ReadOptions(include_engine=True))) == {
        'class': 'Reporting',
        'lives': 3,
        'dirty': 1,
        'hud_font': {'class': 'Font'},
    }


def test_a_scene_left_behind_does_not_show_the_managers_record():
    """Whether the manager cleaned it up is how the engine runs it, not the game's state."""
    scene = Scene()
    scene.scene_manager.switch_to_scene(scene)
    scene.scene_manager.switch_to_scene(Scene())
    assert scene.input_focus_holds_at_cleanup is not None

    description = as_json(read_object(value=scene))

    assert not [name for name in description if 'cleanup' in name]


def test_a_real_ball_with_properties_has_its_position_and_no_plumbing():
    """What the tools on the clone read: position from properties, none of the engine's wiring."""
    ball = BallSprite()

    description = as_json(
        read_object(
            value=ball, sprite_ids=StableSpriteIds(), options=ReadOptions(include_properties=True)
        )
    )

    assert {'world_x', 'world_y', 'rect', 'speed', 'visible'} <= set(description)
    assert not {'dirty', 'blendmode', 'proxies', 'screen', 'snd'} & set(description)


def keys_anywhere(value: Any) -> set[str]:
    """Every dictionary key anywhere in some JSON.

    Returns:
        The keys.

    """
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys_anywhere(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys_anywhere(item)}
    return set()


# What an AnimatedSprite's reading holds as the tools read it (properties on): every key is sent
# with every sprite in every prompt, so a new one is added here on purpose (the read once grew past
# its bound unnoticed: three removed names' signposts and the source path twice, absolute)
ANIMATED_SPRITE_READ_KEYS = frozenset({
    'alpha',
    'animation_count',
    'animation_names',
    'animation_order',
    'animations',
    'class',
    'color_budget',
    'color_palette',
    'current_animation',
    'current_animation_frame_count',
    'current_animation_total_duration',
    'current_frame',
    'default_hitbox',
    'description',
    'draw_offset',
    'frame_anchor',
    'frame_count',
    'frame_interval',
    'frame_manager',
    'frames',
    'has_own_animation_order',
    'hitbox',
    'id',
    'image',
    'is_looping',
    'is_playing',
    'layer',
    'lighting',
    'loop',
    'mirrored',
    'name',
    'next_animation',
    'pixel_row_repairs',
    'rect',
    'scale',
    'source_path',
    'state_machine',
    'tags',
    'tint',
    'transition_data',
    'visible',
})


def test_an_animated_sprite_reads_its_frames_as_summaries_never_their_pixels():
    """A frame is the sprite's artwork: its size and duration, not every pixel.

    Brave Adventurer Papyrus's frame read as 352 KB, each sprite's animation pixels three times
    over (frames, animations and animation_data; plans/lucid-circuit-4b-mirror.md, step 1).
    """
    sprite = SpriteFactory.load_sprite()
    (frame,) = next(iter(sprite.animation_data.values()))

    description = as_json(
        read_object(
            value=sprite,
            depth=3,
            sprite_ids=StableSpriteIds(),
            options=ReadOptions(include_properties=True),
        )
    )

    assert 'pixels' not in keys_anywhere(description)
    # animation_data is the frame manager's access to what frames and animations show
    assert 'animation_data' not in description
    for name in ('frames', 'animations'):
        assert description[name] == {
            animation: [{'sprite_frame': [16, 16], 'duration': frame.duration}]
            for animation in sprite.animation_data
        }
    # Each failure names the keys: one the read gained, or one it lost
    assert set(description) - ANIMATED_SPRITE_READ_KEYS == set()
    assert ANIMATED_SPRITE_READ_KEYS - set(description) == set()


EVERY_PART = ReadOptions(include_properties=True, include_private=True, include_engine=True)


class Signposted:
    """Renamed old_score to score, keeping a signpost at the old name."""

    old_score = RemovedName(new_name='score', message='Signposted.old_score is now score')

    def __init__(self) -> None:
        """Keep a score."""
        self.score = 3


def test_a_removed_names_signpost_is_never_read():
    """A signpost is not state: never listed, even with properties and private names read."""
    description = as_json(read_object(value=Signposted(), options=EVERY_PART))

    assert description == {'class': 'Signposted', 'score': 3}


ENGINE_PACKAGE = Path(glitchygames.__file__).parent
ENGINE_ASSETS = ENGINE_PACKAGE / 'assets'
STATIC_SPRITE_TEXT = """\
[sprite]
name = "bar"
pixels = \"\"\"
##
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 255
"""


def _base_name(base: ast.expr) -> str | None:
    """Name a class base as the engine spells its own classes, or None for any other.

    Returns:
        ``Sprite`` for ``Sprite`` or ``BasePaddle[Horizontal]``'s ``BasePaddle``; None for
        pygame's classes (``pygame.sprite.Sprite``), which are not the engine's.

    """
    if isinstance(base, ast.Subscript):
        return _base_name(base.value)
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute) and not ast.unparse(base).startswith('pygame.'):
        return base.attr
    return None


def engine_sprite_classes_in_source() -> set[str]:
    """Find every engine class standing on RootSprite, from the engine's source alone.

    Returns:
        Each class as ``module.ClassName``.

    """
    classes: dict[str, tuple[str, set[str]]] = {}
    for path in sorted(ENGINE_PACKAGE.rglob('*.py')):
        module = '.'.join(['glitchygames', *path.relative_to(ENGINE_PACKAGE).with_suffix('').parts])
        module = module.removesuffix('.__init__')
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'), filename=str(path))):
            if isinstance(node, ast.ClassDef):
                bases = {name for base in node.bases if (name := _base_name(base)) is not None}
                classes[f'{module}.{node.name}'] = (node.name, bases)
    sprite_names = {'RootSprite'}
    while True:
        grown = sprite_names | {name for name, bases in classes.values() if bases & sprite_names}
        if grown == sprite_names:
            break
        sprite_names = grown
    # By its bases, not its name: sprite_file_schema's Sprite is a pydantic model, not a sprite
    return {
        qualified
        for qualified, (_name, bases) in classes.items()
        if bases & sprite_names or qualified == 'glitchygames.sprites.root_sprite.RootSprite'
    }


def engine_sprite_classes() -> list[type]:
    """Import every engine module defining a sprite class; return each such class, by walk.

    Returns:
        RootSprite and every engine subclass of it, by ``__subclasses__``.

    """
    for qualified in engine_sprite_classes_in_source():
        importlib.import_module(qualified.rsplit('.', 1)[0])
    found: set[type] = set()
    unvisited: list[type] = [RootSprite]
    while unvisited:
        sprite_class = unvisited.pop()
        found.add(sprite_class)
        unvisited.extend(set(sprite_class.__subclasses__()) - found)
    return sorted(
        (
            sprite_class
            for sprite_class in found
            if sprite_class.__module__.startswith('glitchygames.')
        ),
        key=qualified_name,
    )


def qualified_name(sprite_class: type) -> str:
    """Return a class's ``module.ClassName``.

    Returns:
        The name.

    """
    return f'{sprite_class.__module__}.{sprite_class.__qualname__}'


def _text_font() -> TextFont:
    return FontManager.text_font(font_config={'font_name': DEFAULT_FONT_NAME, 'font_size': 14})


# Engine sprite classes built neither with no arguments nor with a dialog-sized rect's (x, y,
# width, height)
SPRITE_FACTORIES: dict[str, Callable[[], object]] = {
    'glitchygames.camera.ParallaxLayer': lambda: ParallaxLayer(
        scroll_factor=0.5,
        draw_function=lambda surface, offset_x, offset_y: None,
        layer_depth=0,
        groups=pygame.sprite.LayeredDirty(),
        screen_width=16,
        screen_height=16,
    ),
    'glitchygames.game_objects.paddle.BasePaddle': lambda: BasePaddle(
        axis=Horizontal, speed=5, name='paddle', color=(255, 0, 0), x=0, y=0, width=16, height=4
    ),
    'glitchygames.game_objects.paddle.HorizontalPaddle': lambda: HorizontalPaddle(
        'paddle', (16, 4), (0, 0), (255, 255, 255), 5
    ),
    'glitchygames.game_objects.paddle.VerticalPaddle': lambda: VerticalPaddle(
        'paddle', (4, 16), (0, 0), (255, 255, 255), 5
    ),
    'glitchygames.scenes.builtin_scenes.game_over_scene.CenteredLineSprite': lambda: (
        CenteredLineSprite('GAME OVER', (16, 16))
    ),
    'glitchygames.scenes.builtin_scenes.pause_scene.PauseOverlay': lambda: PauseOverlay(
        Scene(options={}), pygame.Surface((16, 16))
    ),
    'glitchygames.sprites.hud_label.HudLabel': lambda: HudLabel(
        groups=pygame.sprite.LayeredDirty(),
        text='Score: 0',
        position=(0, 0),
        style=HudLabelStyle(font=bundled_font(bold=True, size=16), color=(255, 255, 255)),
    ),
    'glitchygames.ui.dialogs.ConfirmationDialogPanel': lambda: ConfirmationDialogPanel(
        title='Sure?',
        message='',
        labels=['Yes', 'No'],
        center=(160, 80),
        groups=pygame.sprite.LayeredDirty(),
    ),
    'glitchygames.ui.sliders.ColorWellSprite': lambda: ColorWellSprite(
        x=0, y=0, width=16, height=16, name='well'
    ),
    'glitchygames.ui.text_widgets.TextLine': lambda: TextLine(
        font=_text_font(), text='Hi', name='line', groups=pygame.sprite.LayeredDirty()
    ),
}


def build_sprite(sprite_class: type) -> object:
    """Build a fresh sprite of an engine class: its listed factory, else the plain ways.

    Returns:
        The sprite.

    """
    factory = SPRITE_FACTORIES.get(qualified_name(sprite_class))
    if factory is not None:
        return factory()
    try:
        return sprite_class()
    except TypeError:
        pass
    try:
        return sprite_class(x=0, y=0, width=320, height=160)
    except TypeError as error:
        pytest.fail(
            f'{qualified_name(sprite_class)}: no way to build one ({error}); add its factory to '
            'SPRITE_FACTORIES'
        )


def test_the_class_walk_finds_every_engine_sprite_class_in_the_source():
    """The invariants below cover what the source defines, not what tests happened to import."""
    assert {qualified_name(cls) for cls in engine_sprite_classes()} == (
        engine_sprite_classes_in_source()
    )


def test_every_listed_factory_names_an_engine_sprite_class():
    """A factory for a class that is gone or renamed covers nothing."""
    assert set(SPRITE_FACTORIES) - {qualified_name(cls) for cls in engine_sprite_classes()} == set()


def test_a_class_with_no_way_to_build_it_fails_naming_itself():
    """A new sprite class that needs arguments is not silently skipped."""

    class NeedsArguments(RootSprite):
        def __init__(self, *, colour: str) -> None:
            super().__init__()
            self.colour = colour

    with pytest.raises(pytest.fail.Exception, match=r'NeedsArguments: no way to build one'):
        build_sprite(NeedsArguments)


# Loaded sprites besides a fresh one of each class: the ways a game gets a sprite from a file
LOADED_SPRITES: dict[str, Callable[[], object]] = {
    'AnimatedSprite, the default file': SpriteFactory.load_sprite,
    'AnimatedSprite, an engine file': lambda: SpriteFactory.load_sprite(
        filename=str(ENGINE_ASSETS / 'eraser.toml')
    ),
    'AnimatedSprite, from text': lambda: SpriteFactory.load_sprite_from_text(
        text=STATIC_SPRITE_TEXT, source_name='console'
    ),
    'SpawnedSprite, from text': lambda: SpawnedSprite.from_text(
        text=STATIC_SPRITE_TEXT, source_name='#1', center_x=10.0, center_y=10.0
    ),
    'BitmappySprite, from a file': lambda: BitmappySprite(
        x=0, y=0, filename=str(ENGINE_ASSETS / 'eraser.toml')
    ),
}


def every_engine_sprite_setup() -> list[Any]:
    """Every engine sprite class built fresh, and every way of loading one from a file.

    Returns:
        pytest params, each a function building the sprite, by name.

    """
    fresh = [
        pytest.param(functools.partial(build_sprite, sprite_class), id=qualified_name(sprite_class))
        for sprite_class in engine_sprite_classes()
    ]
    loaded = [pytest.param(build, id=made_as) for made_as, build in LOADED_SPRITES.items()]
    return [*fresh, *loaded]


@pytest.mark.parametrize('build', every_engine_sprite_setup())
def test_the_ai_reads_no_private_path_and_no_raised_property_of_any_engine_sprite(request, build):
    """Read with every part the AI's copies may read: no user's folder, no property that raised.

    A removed name's signpost is a ``RemovedName`` and is left out; anything else reading as
    ``<raised ...>`` is a property broken for a sprite the AI can see.
    """
    description = as_json(
        read_object(value=build(), depth=3, sprite_ids=StableSpriteIds(), options=EVERY_PART)
    )

    ai_reads.check_ai_read_names_no_private_path(description=description, subject=request.node.name)
    ai_reads.check_ai_read_has_no_raised_property(
        description=description, subject=request.node.name
    )


def test_a_sprite_from_a_file_names_its_source_once_relative_to_its_package():
    """One path, relative to the package root, however the load spelled it."""
    description = as_json(
        read_object(value=SpriteFactory.load_sprite(), options=ReadOptions(include_properties=True))
    )

    assert description['source_path'] == 'glitchygames/assets/raspberry.toml'
    # source_name is the same file as the load spelled it: sent once, as source_path
    assert 'source_name' not in description


def test_a_sprite_from_text_names_where_the_text_came_from():
    """No file: source_path is None and source_name, the console's label, is the source."""
    description = as_json(
        read_object(
            value=SpriteFactory.load_sprite_from_text(
                text=STATIC_SPRITE_TEXT, source_name='console'
            ),
            options=ReadOptions(include_properties=True),
        )
    )

    assert description['source_path'] is None
    assert description['source_name'] == 'console'


def test_a_file_under_the_home_folder_and_no_root_is_named_by_its_file_name(tmp_path, mocker):
    """A sprite in a user's folder gives the AI its name only, never the folders."""
    mocker.patch.object(Path, 'home', return_value=tmp_path)
    sprite_file = tmp_path / 'Documents' / 'mine.toml'
    sprite_file.parent.mkdir()
    sprite_file.write_text(STATIC_SPRITE_TEXT, encoding='utf-8')

    description = as_json(
        read_object(
            value=SpriteFactory.load_sprite(filename=str(sprite_file)),
            options=ReadOptions(include_properties=True),
        )
    )

    assert description['source_path'] == 'mine.toml'


@pytest.mark.parametrize(
    'value',
    [
        # Absolute, but in no resource root and not the user's: sent exactly as they are
        '/api/v1/sprites',
        '/usr/bin',
        '/a/../../etc/passwd',
        # A console command, a relative path, nothing
        '/sprite',
        'glitchygames/assets/raspberry.toml',
        '',
    ],
)
def test_a_string_outside_every_resource_root_and_the_home_folder_is_sent_as_it_is(value):
    """Only paths naming the user's folders are rewritten: an API route is not a path."""
    assert plain_value(value=value, depth=1, sprite_ids=None) == value


def test_a_string_is_normalized_as_text_never_followed_as_a_symlink(tmp_path):
    """A link into the engine's folder is not followed: the string names where it says it is."""
    link = tmp_path / 'link'
    link.symlink_to(ENGINE_ASSETS, target_is_directory=True)
    through_link = str(link / 'raspberry.toml')

    assert not str(plain_value(value=through_link, depth=1, sprite_ids=None)).startswith(
        'glitchygames/'
    )


def test_a_string_with_dot_dot_under_a_root_is_normalized_by_text():
    """``sprites/../assets`` is the assets folder: normalized, as the load spelled it."""
    spelled = str(ENGINE_PACKAGE / 'sprites' / '..' / 'assets' / 'raspberry.toml')

    assert plain_value(value=spelled, depth=1, sprite_ids=None) == (
        'glitchygames/assets/raspberry.toml'
    )


def test_text_that_cannot_be_a_path_is_sent_as_it_is():
    """A NUL or a lone surrogate under a root is no file name: the read never fails on it."""
    for odd in (f'{ENGINE_PACKAGE}/a\x00b/c', f'{ENGINE_PACKAGE}/\ud800/b'):
        read = plain_value(value=odd, depth=1, sprite_ids=None)

        # Sent as it is or relative, never with the folders above the package
        assert isinstance(read, str)
        # The relative spelling as the product makes it, below the folder above the package, in
        # forward slashes: a path operation, as Windows' separator there is a backslash
        relative = PurePath(odd).relative_to(ENGINE_PACKAGE.parent).as_posix()
        assert read in {odd, relative}


def test_no_home_folder_still_reads(mocker):
    """A system with no home folder (``Path.home`` raises) still reads, its roots still apply."""
    mocker.patch.object(Path, 'home', side_effect=RuntimeError('no home'))

    assert plain_value(value=str(ENGINE_ASSETS / 'raspberry.toml'), depth=1, sprite_ids=None) == (
        'glitchygames/assets/raspberry.toml'
    )


def test_a_path_object_and_a_dictionary_key_follow_the_path_rule():
    """Every spelling of a path reaching the AI goes through the one rule."""
    absolute = ENGINE_ASSETS / 'raspberry.toml'

    assert plain_value(value=absolute, depth=1, sprite_ids=None) == (
        'glitchygames/assets/raspberry.toml'
    )
    assert plain_value(value={str(absolute): 1}, depth=1, sprite_ids=None) == {
        'glitchygames/assets/raspberry.toml': 1
    }
    assert plain_value(value={absolute: 1}, depth=1, sprite_ids=None) == {
        'glitchygames/assets/raspberry.toml': 1
    }


def test_dictionary_keys_never_collide():
    """Keys that are not paths stay apart, and two rewritten to one name keep both values."""
    routes = {'/api/v1/x': 1, '/api/v2/x': 2}
    same_file_name = {
        str(ENGINE_PACKAGE / 'sprites' / 'x.toml'): 1,
        str(ENGINE_PACKAGE / 'assets' / 'x.toml'): 2,
        1: 3,
        '1': 4,
    }

    assert plain_value(value=routes, depth=1, sprite_ids=None) == routes
    read = plain_value(value=same_file_name, depth=1, sprite_ids=None)
    assert isinstance(read, dict)
    numbers = [value for value in read.values() if isinstance(value, int)]
    assert len(numbers) == len(read)
    assert sorted(numbers) == [1, 2, 3, 4]


def test_a_removed_current_folder_still_reads(mocker):
    """No current folder (it was deleted): the absolute import folders still apply."""
    mocker.patch.object(Path, 'cwd', side_effect=FileNotFoundError('gone'))

    assert plain_value(value=str(ENGINE_ASSETS / 'raspberry.toml'), depth=1, sprite_ids=None) == (
        'glitchygames/assets/raspberry.toml'
    )


def test_text_the_platform_refuses_as_a_path_is_sent_as_written(mocker):
    """A string the path step fails on is sent as the game wrote it; a path object by its name."""
    mocker.patch.object(
        ai_introspection, 'private_path_replacement', side_effect=ValueError('not a path')
    )
    absolute = ENGINE_ASSETS / 'raspberry.toml'

    assert plain_value(value=str(absolute), depth=1, sprite_ids=None) == str(absolute)
    assert plain_value(value=absolute, depth=1, sprite_ids=None) == 'raspberry.toml'


def test_a_path_object_outside_every_known_folder_is_named_by_its_file_name():
    """A path object is a path: outside the known folders, its name alone."""
    assert plain_value(value=Path('/api/v1/sprites.json'), depth=1, sprite_ids=None) == (
        'sprites.json'
    )


class SnapshotKeeper:
    """A scene-like object that keeps its frame's input, as a game storing it would."""

    def __init__(self, *, input_snapshot: InputSnapshot) -> None:
        """Keep the snapshot."""
        self.input_snapshot = input_snapshot
        self.pressed_keys = input_snapshot.pressed_keys


def test_key_states_are_read_as_the_held_scancodes():
    """The invariant: the AI's reader reads key states, held or not, instead of raising.

    pygame-ce's ScancodeWrapper (``InputSnapshot.pressed_keys``) refuses iteration; a scene
    holding one, or a snapshot whose keys were read, was a TypeError (found in Bundle 4).
    """
    held = dataclasses.replace(IDLE_INPUT, pressed_scancodes=frozenset({4, 80}))
    idle = IDLE_INPUT

    for snapshot, scancodes in ((held, [4, 80]), (idle, [])):
        wrapper = snapshot.pressed_keys
        assert as_json(plain_value(value=wrapper, depth=3, sprite_ids=None)) == scancodes
        assert ai_introspection.with_paths_for_the_ai(value={'keys': wrapper}) == {
            'keys': scancodes
        }
        keeper = SnapshotKeeper(input_snapshot=snapshot)
        reading = as_json(read_object(value=keeper, depth=3))
        assert reading['pressed_keys'] == scancodes
        assert sorted(reading['input_snapshot']['pressed_scancodes']) == scancodes


def test_a_wrapper_with_every_key_held_is_capped_like_any_list():
    """A replayed or test snapshot can hold all keys: the first MAXIMUM_ITEMS, then the count."""
    everything = dataclasses.replace(IDLE_INPUT, pressed_scancodes=frozenset(range(SCANCODE_COUNT)))
    read = as_json(plain_value(value=everything.pressed_keys, depth=1, sprite_ids=None))
    assert read == [*range(MAXIMUM_ITEMS), f'... {SCANCODE_COUNT - MAXIMUM_ITEMS} more']
