"""The ``[glitchygames]`` header every versioned glitchygames file carries, read in one place.

A versioned file (a sprite file, and in time others) may start with:

```toml
[glitchygames]
kind = "sprite"
version = 1
```

``kind`` says what the file is, so a sound file passed as a sprite is refused by name. ``version``
says which revision of that kind's format the file uses. A file with no header is version 0, the
legacy format: reading never requires a header. This module is the one code path that reads and
validates a header; each kind of file brings its own kind name and its own current and legacy
versions. It imports only the standard library, so ``sprite_toml`` (which may import nothing
else) can use it and a pygame-free package can lift both.

The sound format (``audio/assets.py``) wrote this rule first; its reader still has its own copy,
because it collects every problem of a file into one error, in different words.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

HEADER_TABLE: Final[str] = 'glitchygames'


class FileHeaderError(ValueError):
    """A file's ``[glitchygames]`` header is not one this reader accepts.

    The message names the file and says what to do.
    """


def make_header(*, kind: str, version: int) -> dict[str, Any]:
    """Return the header table for a kind and a version, keys in the order they are written.

    Returns:
        The table's contents (the value of the ``glitchygames`` key).

    """
    return {'kind': kind, 'version': version}


def read_file_header(
    *,
    document: Mapping[str, Any],
    expected_kind: str,
    current_version: int,
    legacy_version: int,
    source_name: str,
) -> int:
    """Read and validate a parsed file's header, and return its format version.

    Args:
        document: The parsed file (a TOML document).
        expected_kind: The ``kind`` the reader accepts (``'sprite'``).
        current_version: The newest version this reader understands.
        legacy_version: The version of a file with no header (0).
        source_name: The file, named in every error.

    Returns:
        ``legacy_version`` when the document has no header table, else the header's version
        (from above ``legacy_version`` up to ``current_version``).

    Raises:
        FileHeaderError: Naming ``source_name`` and what to do, when the header is not a table,
            its ``kind`` is missing or not ``expected_kind``, its ``version`` is missing or not
            an integer (a bool is not one), the version is not above ``legacy_version`` (version
            0 means no header), or the version is newer than ``current_version``.

    """
    if HEADER_TABLE not in document:
        return legacy_version
    header = document[HEADER_TABLE]
    if not isinstance(header, dict):
        message = (
            f'{source_name}: [{HEADER_TABLE}] must be a table with kind = "{expected_kind}" '
            f'and version = {current_version}'
        )
        raise FileHeaderError(message)
    fields = cast('dict[str, object]', header)
    kind = fields.get('kind')
    if kind != expected_kind:
        message = (
            f"{source_name}: [{HEADER_TABLE}] kind must be '{expected_kind}', got {kind!r}; "
            f'this file is not a {expected_kind} file'
        )
        raise FileHeaderError(message)
    version = fields.get('version')
    if not isinstance(version, int) or isinstance(version, bool):
        message = (
            f'{source_name}: [{HEADER_TABLE}] version must be an integer, got {version!r}; '
            f'write version = {current_version}'
        )
        raise FileHeaderError(message)
    if version <= legacy_version:
        message = (
            f'{source_name}: version {version} is not valid in a header (version {legacy_version} '
            f'files have no header); write version = {current_version}'
        )
        raise FileHeaderError(message)
    if version > current_version:
        message = (
            f'{source_name}: version {version} is newer than this engine reads (version '
            f'{current_version}); update glitchygames'
        )
        raise FileHeaderError(message)
    return version
