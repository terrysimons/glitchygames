"""Read a game's objects for the AI: its state, as JSON, kept small.

The AI's tools (plans/lucid-circuit-4b-mirror.md, "The console's design") read the game through
this, in the mirror's clone and its copies. The rules:

1. Nothing runs unless asked. By default only what an object stores is read: its instance
   ``__dict__`` and the values in its ``__slots__``. A property is code, which could do anything, so
   it runs only with ``ReadOptions.include_properties``, which is for the AI's copies of the game
   (the clone and its copies), never the live game (the owner, 2026-11-07). A property that raises
   reads as ``<raised ErrorName>``. No method is ever called. A game needs nothing to be read. A
   removed name's signpost (``glitchygames.removed_names.RemovedName``) is not state: never read.
2. Plumbing is left out unless asked for (``include_engine``): what the engine's sprites and scenes
   set up for drawing, dispatch and running (``ENGINE_PLUMBING``, found on real games' objects), and
   the fonts and sounds a game keeps. What's left is the game's state, which keeps prompts small.
   ``screenshot``, which renders a picture, never runs.
3. Every value becomes JSON: plain values as they are, an Enum by name, a rect as ``[x, y, width,
   height]``, a surface by its size, a colour as its channels, and a sprite's animation frame
   (``SpriteFrame``) by its size and duration, never its pixels: those are the artwork, not game
   state (a Papyrus frame read as 352 KB with them; plans/lucid-circuit-4b-mirror.md, step 1).
   Key states (pygame-ce's ``ScancodeWrapper``, from ``pygame.key.get_pressed()`` or
   ``InputSnapshot.pressed_keys``) refuse iteration, so they are read through the engine's own
   reader (``input.state.held_scancodes``) as the sorted list of held scancodes, empty when none.
   Scancodes, not key names: they name the physical key whatever the keyboard layout, so a reading
   means the same on every machine, and listing only the held ones keeps it small (the table of
   several hundred flags would be mostly False).
   Lists, sets and dictionaries keep their first ``MAXIMUM_ITEMS`` and say how many more there
   were.
4. Nested objects are read to a depth, and below it are named, never expanded: a sprite by its
   stable id (``Ball#3``, from the run's ``tracing.StableSpriteIds``), anything else by its class.
   An object met again inside itself is named, so a cycle ends. A sprite group is its members'
   names, from its own storage; a class is its name. Functions and methods are behaviour, left out.
5. Names starting with ``_`` are the object's own business: left out unless asked for. Dunders and
   name-mangled attributes (``__secret``, stored as ``_Class__secret``) never appear.
6. A path naming the user's folders reaches the AI one way (``private_path_replacement``): under
   a folder imports come from (a ``sys.path`` entry), relative to the deepest one, so a sprite's
   file reads as ``glitchygames/assets/raspberry.toml``; under only the home folder, by its file
   name. Every ``PurePath`` is rewritten so (by its file name outside both); a string or
   dictionary key only when it is such a path, so ``/api/v1/sprites`` or ``/usr/bin`` reach the
   AI as written. Strings are normalized as text, never resolved; the known folders are found
   once (``known_folders``). Dictionary keys that would meet are kept apart (``unique_key``). A
   game's own description (``Scene.describe_for_ai``) goes through the same rule
   (``with_paths_for_the_ai``). A value another name already sends is sent once
   (``SENT_ONCE_AS``: a sprite's ``source_name``, the file as its load spelled it, when its
   ``source_path`` names the file).
"""

from __future__ import annotations

import enum
import functools
import inspect
import os
import sys
from pathlib import Path, PurePath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

import pygame
from pydantic import BaseModel, ConfigDict
from pygame.key import ScancodeWrapper

from glitchygames.input.state import held_scancodes
from glitchygames.removed_names import RemovedName
from glitchygames.sprites.frame import SpriteFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Iterable

    from glitchygames.tracing import StableSpriteIds

type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None

MAXIMUM_ITEMS = 20
# What the engine's sprites and scenes set up for drawing, dispatch and running, read from real
# games' objects (PaddleSlap, Clockwork Keep and Mr. Muncher, 2026-11-07)
ENGINE_PLUMBING = frozenset({
    # AnimatedSprite's direct access to its frames for its frame manager: the same frames its
    # frames and animations properties show
    'animation_data',
    'blendmode',
    'callbacks',
    # A scene's records of the changes it asked for, beside next_scene and takeover_asked_for
    'change_after_takeover',
    'change_asked_for',
    'collisions',
    'debug_subject',
    'dirty',
    'dt',
    'dt_timer',
    'game_engine',
    'input_devices',
    # The scene manager's record of its cleanup of a scene
    'input_focus_holds_at_cleanup',
    # AnimatedSprite's store of lit frames as drawn: the debug panel's counters, which change
    # with how the game is drawn, never with its state
    'lit_surface_store_size',
    'lit_surface_store_traffic',
    # AnimatedSprite's notes for its next save, with unchosen_animation_name and was_one_frame:
    # they shape its file, never the game
    'looping_to_save',
    'next_scene',
    'options',
    'parent',
    'proxies',
    'rects',
    'saves',
    'scene_manager',
    'scene_start',
    'scene_start_capture',
    'screen',
    'screen_height',
    'screen_width',
    'snd',
    'source_rect',
    'takeover_asked_for',
    'timer',
    'tweens',
    'unchosen_animation_name',
    'use_gfxdraw',
    'was_one_frame',
})
# Renders a picture: never run, even when properties are
NEVER_READ = frozenset({'screenshot'})
# Values a game keeps that mean nothing to the AI
PLUMBING_VALUE_TYPES: tuple[type, ...] = (pygame.font.Font, pygame.mixer.Sound)
# A name left out when the name it duplicates holds a value: an AnimatedSprite's source_name is
# the file as its load spelled it, the same file as its source_path (the name stays for a sprite
# loaded from text, which has no source_path: the console's label, say)
SENT_ONCE_AS = MappingProxyType({'source_name': 'source_path'})


class ReadOptions(BaseModel):
    """How much of an object to read."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Names starting with _ (never dunders or mangled names)
    include_private: bool = False
    # Run properties: only in the AI's copies of the game, never the live game
    include_properties: bool = False
    # The engine's plumbing, and fonts and sounds
    include_engine: bool = False


DEFAULT_OPTIONS = ReadOptions()


class KnownFolders(BaseModel):
    """The folders the path rule knows: where imports come from, and the user's home.

    Each is kept as given (normalized as text) and resolved, so a path spelled through either
    matches without the rule ever resolving the path itself; each as text in the platform's case
    rule (``os.path.normcase``) ending in a separator, so a path is matched by a prefix test.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Every sys.path folder, the deepest first, so a member's src wins over the workspace's;
    # never a filesystem root or the home folder itself, under which nothing would be hidden
    resource_roots: tuple[str, ...]
    # The home folder, or none when the system has none
    home_folders: tuple[str, ...]


@functools.cache
def known_folders(
    *, search_path: tuple[str, ...], current_folder: str, home: str | None
) -> KnownFolders:
    """Find the folders the path rule knows, once per import path, current folder and home.

    The only step of the rule that touches the file system (each folder's ``is_dir`` and
    ``resolve``), and only for these folders, never for a value being read.

    Args:
        search_path: ``sys.path`` (an empty entry is the current folder).
        current_folder: The current folder, for relative entries.
        home: The home folder, or None when there is none.

    Returns:
        The folders.

    """

    def spellings(folder: Path) -> set[Path]:
        return {Path(os.path.normpath(folder)), folder.resolve()}

    def prefix(folder: Path) -> str:
        return os.path.normcase(folder) + os.sep

    homes: set[Path] = spellings(Path(home)) if home is not None else set()
    roots: set[Path] = set()
    for entry in search_path:
        folder = Path(current_folder, entry)
        if folder.is_dir():
            roots |= spellings(folder)
    return KnownFolders(
        resource_roots=tuple(
            prefix(root)
            for root in sorted(roots, key=lambda root: len(root.parts), reverse=True)
            if root not in homes and root != Path(root.anchor)
        ),
        home_folders=tuple(
            prefix(home_folder) for home_folder in homes if home_folder != Path(home_folder.anchor)
        ),
    )


def current_known_folders() -> KnownFolders:
    """Return the folders the path rule knows now (``known_folders``, cached).

    Returns:
        The folders, for this ``sys.path``, current folder and home.

    """
    try:
        current_folder = str(Path.cwd())
    except OSError:
        # The current folder was removed: relative import entries name nothing
        current_folder = ''
    try:
        home: str | None = str(Path.home())
    except RuntimeError:
        home = None
    return known_folders(search_path=tuple(sys.path), current_folder=current_folder, home=home)


def private_path_replacement(*, text: str) -> str | None:
    """Name an absolute path under a known folder as the AI is sent it; None for anything else.

    Normalized as text (``os.path.normpath``): never resolved, so a game's string never follows
    a symlink or touches the file system (``/net/host/x`` could mount a share).

    Args:
        text: The string.

    Returns:
        Under an import folder, the path below the deepest one, in forward slashes
        (``glitchygames/assets/raspberry.toml``); under only the home folder, its file name;
        None when the text is not an absolute path under either (``/api/v1/sprites``).

    """
    normalized = os.path.normpath(text)
    if not PurePath(normalized).is_absolute():
        return None
    # With a separator, so a known folder itself matches its own prefix
    compared = os.path.normcase(normalized) + os.sep
    folders = current_known_folders()
    for root in folders.resource_roots:
        if compared.startswith(root):
            return PurePath(normalized[len(root) :]).as_posix()
    if any(compared.startswith(home_folder) for home_folder in folders.home_folders):
        return PurePath(normalized).name
    return None


def text_for_the_ai(*, text: str) -> str:
    """Send a string by the path rule: a path under a known folder rewritten, else as it is.

    Args:
        text: The string.

    Returns:
        ``private_path_replacement``'s form, or the text itself.

    """
    try:
        replacement = private_path_replacement(text=text)
    except ValueError:
        # Text no path can be (the platform refused it): sent as the game wrote it
        return text
    return text if replacement is None else replacement


def path_for_the_ai(*, path: PurePath) -> str:
    """Send a path object by the path rule: always rewritten, as it is a path.

    Args:
        path: The path; a relative one is taken from the current folder.

    Returns:
        ``private_path_replacement``'s form, or the file name when no known folder holds it.

    """
    try:
        replacement = private_path_replacement(text=str(Path(path).absolute()))
    except ValueError, OSError:
        # No current folder for a relative path, or text no path can be: its name alone
        return path.name
    return path.name if replacement is None else replacement


def with_paths_for_the_ai(*, value: object) -> object:
    """Apply the path rule through a JSON-ready value a game hands the AI (``describe_for_ai``).

    Args:
        value: Dictionaries, lists, tuples, strings, paths, numbers, None.

    Returns:
        The same shape, every string, path and dictionary key by the path rule; keys that would
        meet are kept apart (``unique_key``).

    """
    if isinstance(value, str):
        return text_for_the_ai(text=value)
    if isinstance(value, PurePath):
        return path_for_the_ai(path=value)
    if isinstance(value, dict):
        mapped: dict[str, object] = {}
        for key, item in cast('dict[object, object]', value).items():
            mapped[unique_key(text=key_text(key=key), taken=mapped)] = with_paths_for_the_ai(
                value=item
            )
        return mapped
    if isinstance(value, ScancodeWrapper):
        return held_keys_for_the_ai(key_states=value)
    if isinstance(value, (list, tuple)):
        return [with_paths_for_the_ai(value=item) for item in cast('Iterable[object]', value)]
    return value


def held_keys_for_the_ai(*, key_states: ScancodeWrapper) -> list[JsonValue]:
    """Send key states as the held scancodes, in order (empty when no key is held).

    Capped like every list: the first ``MAXIMUM_ITEMS``, then how many more (a replayed or test
    snapshot can hold every key).

    Args:
        key_states: pygame-ce's key states, which refuse iteration.

    Returns:
        The held scancodes, sorted, and a ``... N more`` tail past the cap.

    """
    held = sorted(held_scancodes(pressed=key_states))
    shown: list[JsonValue] = list(held[:MAXIMUM_ITEMS])
    if len(held) > MAXIMUM_ITEMS:
        shown.append(f'... {len(held) - MAXIMUM_ITEMS} more')
    return shown


def key_text(*, key: object) -> str:
    """Name a dictionary key as the AI is sent it: a path key follows the path rule too.

    Args:
        key: The key.

    Returns:
        Its text.

    """
    if isinstance(key, PurePath):
        return path_for_the_ai(path=key)
    return text_for_the_ai(text=str(key))


def unique_key(*, text: str, taken: Container[str]) -> str:
    """Keep a key apart from the keys already sent, marking a clash rather than losing a value.

    Two paths can rewrite to one name (two homes' ``save.json``), and ``1`` and ``'1'`` are one
    text.

    Args:
        text: The key's text.
        taken: The keys already sent.

    Returns:
        The text, or ``text (2)``, ``text (3)``... when it is taken.

    """
    unique = text
    number = 2
    while unique in taken:
        unique = f'{text} ({number})'
        number += 1
    return unique


def _rect_value(value: pygame.Rect | pygame.FRect) -> JsonValue:
    return [value.x, value.y, value.width, value.height]


def _sprite_frame_value(value: SpriteFrame) -> JsonValue:
    # The engine's own frame: its image property only returns the surface it stores
    return {'sprite_frame': list(value.image.get_size()), 'duration': value.duration}


# Values that hold no objects, each with its JSON, checked in order: an Enum before the plain
# types, as an IntEnum is an int too
SCALAR_CONVERSIONS: tuple[tuple[type | tuple[type, ...], Callable[[Any], JsonValue]], ...] = (
    (enum.Enum, lambda value: value.name),
    # Before the plain types: a str Enum is an Enum, and a string may be a path
    (str, lambda value: text_for_the_ai(text=value)),
    (PurePath, lambda value: path_for_the_ai(path=value)),
    ((bool, int, float, type(None)), lambda value: value),
    (type, lambda value: f'<class {value.__qualname__}>'),
    ((pygame.Rect, pygame.FRect), _rect_value),
    (pygame.Color, list),
    (pygame.Surface, lambda value: {'surface': list(value.get_size())}),
    (SpriteFrame, _sprite_frame_value),
    # A tuple that refuses iteration: before any container walk, so it is never iterated
    (ScancodeWrapper, lambda value: held_keys_for_the_ai(key_states=value)),
)


def object_name(*, value: object, sprite_ids: StableSpriteIds | None) -> str:
    """Name an object that isn't expanded.

    Args:
        value: The object.
        sprite_ids: The run's sprite ids, or None to name every object by its class.

    Returns:
        A sprite's id, or ``<ClassName>``.

    """
    if sprite_ids is not None and isinstance(value, pygame.sprite.Sprite):
        return sprite_ids.id_for(value)
    return f'<{type(value).__qualname__}>'


def is_hidden_name(*, name: str, owner: type) -> bool:
    """Whether a name is a dunder or a name-mangled private one, which never appear.

    Args:
        name: The attribute's name as stored.
        owner: The object's class, whose hierarchy names the mangled attributes.

    Returns:
        True for ``__x__`` and for ``_Class__x`` of any class it inherits from.

    """
    if name.startswith('__'):
        return True
    return any(name.startswith(f'_{cls.__name__.lstrip("_")}__') for cls in owner.__mro__)


def is_left_out(*, name: str, owner: type, options: ReadOptions) -> bool:
    """Whether a name is left out of a reading, by the module's rules.

    Args:
        name: The attribute's or property's name.
        owner: The object's class.
        options: How much is being read.

    Returns:
        True if it isn't read.

    """
    return (
        is_hidden_name(name=name, owner=owner)
        or (name.startswith('_') and not options.include_private)
        or (name in ENGINE_PLUMBING and not options.include_engine)
    )


def stored_attributes(*, value: object, options: ReadOptions) -> dict[str, object]:
    """Return what an object stores, without running anything of its class.

    Args:
        value: The object.
        options: How much is being read.

    Returns:
        Its instance attributes, then its slot values, by name.

    """
    found: dict[str, object] = dict(getattr(value, '__dict__', {}))
    for cls in type(value).__mro__:
        for name in cls.__dict__.get('__slots__', ()):
            descriptor = cls.__dict__.get(name)
            # Only a slot's own descriptor reads storage; a property of that name would run code
            if not inspect.ismemberdescriptor(descriptor):
                continue
            try:
                found[name] = descriptor.__get__(value, cls)
            except AttributeError:
                # A slot never assigned holds nothing
                continue
    return {
        name: stored
        for name, stored in found.items()
        if not is_left_out(name=name, owner=type(value), options=options)
    }


def property_values(*, value: object, options: ReadOptions) -> dict[str, object]:
    """Run an object's properties, which only the AI's copies of the game may do.

    Args:
        value: The object.
        options: How much is being read.

    Returns:
        Each property's value by name, or ``<raised ErrorName>`` for one that raised.

    """
    found: dict[str, object] = {}
    for cls in type(value).__mro__:
        for name, member in vars(cls).items():
            if (
                # A removed name's signpost is not state
                isinstance(member, RemovedName)
                or not isinstance(member, property)
                or name in found
                or name in NEVER_READ
                or is_left_out(name=name, owner=type(value), options=options)
            ):
                continue
            try:
                found[name] = getattr(value, name)
            except Exception as error:  # ruff: ignore[blind-except] - a game's property may raise anything
                found[name] = f'<raised {type(error).__name__}>'
    return found


def scalar_value(*, value: object) -> tuple[bool, JsonValue]:
    """Turn a value that holds no objects into JSON.

    Returns:
        Whether it was one, and its JSON (None when it wasn't).

    """
    for kinds, conversion in SCALAR_CONVERSIONS:
        if isinstance(value, kinds):
            return True, conversion(value)
    return False, None


def plain_value(
    *,
    value: object,
    depth: int,
    sprite_ids: StableSpriteIds | None,
    options: ReadOptions = DEFAULT_OPTIONS,
    seen: frozenset[int] = frozenset(),
) -> JsonValue:
    """Turn one value into JSON by the module's rules.

    Args:
        value: The value.
        depth: How many levels of nested objects may still be expanded.
        sprite_ids: The run's sprite ids, or None.
        options: How much of nested objects is read.
        seen: The objects being expanded above this one, by ``id``, to end cycles.

    Returns:
        A JSON-ready value.

    """
    is_scalar, scalar = scalar_value(value=value)
    if is_scalar:
        return scalar
    convert = functools.partial(
        plain_value, depth=depth, sprite_ids=sprite_ids, options=options, seen=seen
    )
    if isinstance(value, pygame.sprite.AbstractGroup):
        # Its members, from what it stores (spritedict), never by calling it, and only named
        members: list[object] = list(cast('Iterable[object]', value.spritedict))
        return [object_name(value=member, sprite_ids=sprite_ids) for member in members]
    if isinstance(value, (list, tuple, set, frozenset)):
        items: list[object] = list(cast('Iterable[object]', value))
        converted: list[JsonValue] = [convert(value=item) for item in items[:MAXIMUM_ITEMS]]
        if len(items) > MAXIMUM_ITEMS:
            converted.append(f'... {len(items) - MAXIMUM_ITEMS} more')
        return converted
    if isinstance(value, dict):
        pairs = list(cast('dict[object, object]', value).items())
        mapped: dict[str, JsonValue] = {}
        for key, item in pairs[:MAXIMUM_ITEMS]:
            mapped[unique_key(text=key_text(key=key), taken=mapped)] = convert(value=item)
        if len(pairs) > MAXIMUM_ITEMS:
            mapped['...'] = f'{len(pairs) - MAXIMUM_ITEMS} more'
        return mapped
    if depth <= 0 or id(value) in seen:
        return object_name(value=value, sprite_ids=sprite_ids)
    return read_object(
        value=value, depth=depth - 1, sprite_ids=sprite_ids, options=options, seen=seen
    )


def read_object(
    *,
    value: object,
    depth: int = 1,
    sprite_ids: StableSpriteIds | None = None,
    options: ReadOptions = DEFAULT_OPTIONS,
    seen: frozenset[int] = frozenset(),
) -> dict[str, JsonValue]:
    """Read an object's state, as JSON, by the module's rules.

    Args:
        value: The object: a sprite, a scene, or anything the game keeps.
        depth: How many levels of nested objects to expand below this one.
        sprite_ids: The run's sprite ids, so sprites are named as the AI and recordings name them.
        options: How much to read: private names, properties (copies only), plumbing.
        seen: The objects being expanded above this one, by ``id``, to end cycles.

    Returns:
        ``class``, a sprite's ``id``, then its state by name: what it stores, then its properties
        when they're read.

    """
    inside = seen | {id(value)}
    description: dict[str, JsonValue] = {'class': type(value).__qualname__}
    if sprite_ids is not None and isinstance(value, pygame.sprite.Sprite):
        description['id'] = sprite_ids.id_for(value)
    state = stored_attributes(value=value, options=options)
    if options.include_properties:
        state |= property_values(value=value, options=options)
    for name, item in state.items():
        duplicated_by = SENT_ONCE_AS.get(name)
        if duplicated_by is not None and state.get(duplicated_by) is not None:
            continue
        if inspect.isroutine(item) or isinstance(item, functools.partial):
            continue
        if isinstance(item, PLUMBING_VALUE_TYPES) and not options.include_engine:
            continue
        description[name] = plain_value(
            value=item, depth=depth, sprite_ids=sprite_ids, options=options, seen=inside
        )
    return description
