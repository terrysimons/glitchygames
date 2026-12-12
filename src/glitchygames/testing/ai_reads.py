"""Checks of what the AI reads of an object, for the engine's tests and every package's.

The AI's tools read a game's objects through ``glitchygames.ai_introspection.read_object``. Two
things must never be in such a reading, whatever the object:

- a path naming the user's folders: anything under the home folder, or under a folder imports
  come from (a ``sys.path`` entry), written absolute. Paths reach the AI relative to their
  package (``glitchygames/assets/raspberry.toml``), by the introspection's path rule;
- a property that raised (``<raised AttributeError>``): on a freshly made object that is a bug,
  or a removed name's signpost not marked as one (``glitchygames.removed_names.RemovedName``).

The engine runs these on every engine sprite class (tests/test_ai_introspection.py) and Brave
Adventurer Papyrus on its sprites::

    from glitchygames.ai_introspection import ReadOptions, read_object
    from glitchygames.testing import ai_reads

    description = read_object(value=sprite, depth=3, options=ReadOptions(include_properties=True))
    ai_reads.check_ai_read_names_no_private_path(description=description, subject='cobra')

Each ``check_*`` function raises ``AssertionError`` naming the subject and what was found. They
are named ``check_*`` so pytest never collects them from a test module that imports this one.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Iterable

# What read_object writes for a property that raised: '<raised ErrorName>'
RAISED_PREFIX = '<raised '


def strings_anywhere(value: object) -> list[str]:
    """Return every string anywhere in some JSON, dictionary keys included.

    Args:
        value: A JSON-ready value (dictionaries, lists, strings, numbers, None).

    Returns:
        The strings, in the order met.

    """
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [
            text
            for key, item in cast('dict[object, object]', value).items()
            for text in [*strings_anywhere(key), *strings_anywhere(item)]
        ]
    if isinstance(value, (list, tuple)):
        return [text for item in cast('Iterable[object]', value) for text in strings_anywhere(item)]
    return []


def private_folders() -> list[str]:
    """Return the folders a path reaching the AI must never name, each as given and resolved.

    The home folder (unless it is a filesystem root, as in some containers, or there is none)
    and every folder imports come from (``sys.path``).

    Returns:
        The folders' texts, without a trailing separator.

    """
    folders: set[Path] = set()
    try:
        home = Path.home()
    except RuntimeError:
        home = None
    if home is not None:
        folders |= {home, home.resolve()}
    for entry in sys.path:
        given = Path(entry or os.curdir).absolute()
        if given.is_dir():
            folders |= {given, given.resolve()}
    return sorted(str(folder) for folder in folders if folder != Path(folder.anchor))


def check_ai_read_names_no_private_path(*, description: object, subject: str) -> None:
    """Check that no string in a reading names the home folder or an import folder.

    Args:
        description: What ``read_object`` returned (or anything JSON-ready sent to the AI).
        subject: What was read, named in the failure.

    Raises:
        AssertionError: Naming the subject and every string that names a private folder.

    """
    folders = private_folders()
    leaks = [
        text
        for text in strings_anywhere(description)
        if any(text == folder or folder + os.sep in text for folder in folders)
    ]
    if leaks:
        message = f'{subject}: the AI would be sent these private paths: {leaks}'
        raise AssertionError(message)


def check_ai_read_has_no_raised_property(*, description: object, subject: str) -> None:
    """Check that no property in a reading raised.

    Args:
        description: What ``read_object`` returned with ``include_properties``.
        subject: What was read, named in the failure.

    Raises:
        AssertionError: Naming the subject and each ``<raised ...>`` entry's key path.

    """
    raised = [
        path for path, text in _string_values(value=description) if text.startswith(RAISED_PREFIX)
    ]
    if raised:
        message = f'{subject}: these properties raised: {raised}'
        raise AssertionError(message)


def _string_values(*, value: object, path: str = '') -> list[tuple[str, str]]:
    # Every string value with where it is (a.b[2]), so a failure names the property
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, dict):
        return [
            found
            for key, item in cast('dict[object, object]', value).items()
            for found in _string_values(value=item, path=f'{path}.{key}' if path else str(key))
        ]
    if isinstance(value, (list, tuple)):
        return [
            found
            for index, item in enumerate(cast('Iterable[object]', value))
            for found in _string_values(value=item, path=f'{path}[{index}]')
        ]
    return []
