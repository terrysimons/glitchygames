"""What the sprite cache's inventory and tool tests share: small sprites and a way to cache them.

(tests/sprites/test_sprite_cache_inventory.py, tests/replay/tools/test_sprite_cache_tools.py): the
tests take ``CURRENT`` as the compile version, so older and newer ones can exist whatever the real
one is, and write cache files as a game's loads would.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.disk_cache import (
    DiskSpriteCache,
    engine_sprites_directory,
    sprites_directory,
)
from tests.sprites.sprite_compile_comparison import compile_text

if TYPE_CHECKING:
    from pathlib import Path

# The compile version these tests take as current (the real one is 1)
CURRENT = 5
PALETTE = (
    '[colors."a"]\nred = 200\ngreen = 10\nblue = 10\n\n'
    '[colors."b"]\nred = 10\ngreen = 200\nblue = 10\n\n'
)
# A sprite whose rows differ in width: the loader repairs them (a warning), so it is never cached
RAGGED_ROWS_TOML = f'[sprite]\nname = "ragged"\npixels = """\nab\nb\n"""\n\n{PALETTE}'


def sprite_toml_text(number: int) -> str:
    """Return a small static sprite's text; each number is another text (so another file).

    Returns:
        The text.
    """
    return f'[sprite]\nname = "sprite {number}"\npixels = """\nab\nba\n"""\n\n{PALETTE}'


def write_sprites(
    root: Path, *, game: str, version: int = CURRENT, count: int, engine: bool = False
) -> Path:
    """Write ``count`` sprites into a game's (or the engine's) folder for a compile version.

    Returns:
        The version's folder.

    Raises:
        RuntimeError: A stand-in sprite could not be written (the compile is never cached).
    """
    folder = (
        engine_sprites_directory(root=root, compile_version=version)
        if engine
        else sprites_directory(root=root, game=game, compile_version=version)
    )
    cache = DiskSpriteCache(directory=folder, limit_bytes=64 * 1024 * 1024)
    for number in range(count):
        text = sprite_toml_text(number)
        written = cache.write(
            text=text,
            sprite_class=AnimatedSprite,
            compiled=compile_text(text=text, source_name='sprite.toml'),
        )
        if not written:
            message = f'the stand-in sprite {number} was not written'
            raise RuntimeError(message)
    return folder
