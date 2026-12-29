"""The ``sprite-cache-*`` tools: thin commands over the sprite cache's API (``cache_inventory``).

plans/2026-12-28-persistent-sprite-compile-cache.md, decision 13: the logic is
``sprites.cache_inventory``'s (the tests call it too); these only find the root and the games, call
it and print what it says. They are ``sound_cache_tools``'s twin, so both forms exist:

- ``<game> --sprite-cache-<action>`` works on that game's own folder: its package
  (``identity.game_package``) and, for ``fill``, the sprite files its package holds; ``fill`` also
  writes the engine's own sprites once into the engine folder (``disk_cache`` rule 8), which a
  game's ``clear`` leaves.
- ``glitchygames sprite-cache-<action> --game GAME`` runs each named game that way, as a child.
- ``glitchygames sprite-cache-<action>`` with no game: ``list``, ``size``, ``verify`` and ``clear``
  work on the whole cache root (every game's folders, the engine folder, stale versions and
  ``no-game`` included); ``fill`` needs each game's package, so it runs the project's
  ``[tool.glitchygames] games``, each as a child.

The root is ``GLITCHYGAMES_SPRITE_CACHE_ROOT``'s (``disk_cache.sprite_cache_root``; children
inherit it). With it empty there is no disk cache, and each tool says so and exits
``ExitCode.OPTIONS_REFUSED``, a command before it looks up or starts any game. Results go to
standard output, one line each. ``verify`` exits ``ExitCode.UNUSABLE_INPUT`` when it found a
damaged file, so a test or a CI step can rely on it; a command passes on the worst of its games'
exit codes (``measure.combined_exit_code``).

Only ``fill`` with no game reads the project's settings (``--project-root`` is the project, as
for ``verify``). The other four never do: a broken ``pyproject.toml`` is no reason to refuse to
size the cache, so their ``--project-root`` is only where a named game runs.

What both cache families share (the root's refusal, each game as a child, the project's games for
``fill``) is glitchygames/replay/tools/cache_tools.py.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from glitchygames.exit_codes import ExitCode
from glitchygames.replay.tools.cache_tools import (
    CacheRoot,
    cache_command,
    game_root_or_refusal,
    kilobytes,
    say_line,
)
from glitchygames.replay.tools.identity import game_package, package_directory_of
from glitchygames.sprites.cache_inventory import clear, fill, inventory, verify
from glitchygames.sprites.disk_cache import SPRITE_CACHE_ROOT_VARIABLE, sprite_cache_root

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable
    from pathlib import Path

    from glitchygames.replay.tools.registry import Tool
    from glitchygames.scenes import Scene
    from glitchygames.sprites.cache_inventory import CacheInventory, VerifyReport

NO_ROOT_MESSAGE = (
    f'{SPRITE_CACHE_ROOT_VARIABLE} is empty, so there is no sprite cache (unset it for the '
    "platform's cache folder, or give it a folder)"
)


def _cache() -> CacheRoot:
    """The sprite cache's root now (``disk_cache.sprite_cache_root``, read at call time).

    Returns:
        The root and why it may be missing.
    """
    return CacheRoot(root=sprite_cache_root(), missing_message=NO_ROOT_MESSAGE)


# --- What each action says (one place, for the game flag and the command alike) ---


def describe_inventory(found: CacheInventory, *, game: str | None = None) -> list[str]:
    """One line per cache folder, then the total (``sprite-cache-list``).

    Returns:
        The lines.
    """
    folders = [folder for folder in found.folders if game is None or folder.game == game]
    lines = [
        f'{folder.game} compile {folder.compile_version}: {folder.sprite_count} sprites, '
        f'{kilobytes(folder.size_bytes)}{" (stale)" if folder.stale else ""}'
        for folder in folders
    ]
    total = sum(folder.size_bytes for folder in folders)
    lines.append(f'total: {len(folders)} folders, {kilobytes(total)} in {found.root}')
    return lines


def describe_size(found: CacheInventory, *, game: str | None = None) -> str:
    """The cache's size in one line, stale versions counted apart (``sprite-cache-size``).

    Returns:
        The line.
    """
    folders = [folder for folder in found.folders if game is None or folder.game == game]
    total = sum(folder.size_bytes for folder in folders)
    stale = sum(folder.size_bytes for folder in folders if folder.stale)
    sprites = sum(folder.sprite_count for folder in folders)
    return f'{sprites} sprites, {kilobytes(total)} ({kilobytes(stale)} stale) in {found.root}'


def describe_verify(report: VerifyReport) -> list[str]:
    """Each damaged file and why, then the count (``sprite-cache-verify``).

    Returns:
        The lines.
    """
    lines = [f'{damaged.path}: {damaged.reason}' for damaged in report.damaged]
    lines.append(f'checked {report.checked} sprites: {len(report.damaged)} damaged')
    return lines


# --- The game flags: one game's own folder ---


def _game_action(
    *, flag: str, game: type[Scene] | Scene, action: Callable[[Path, str], ExitCode]
) -> ExitCode:
    """Run an action on one game's folder, once the root is found.

    Returns:
        The action's exit code, or the refusal.
    """
    root = game_root_or_refusal(cache=_cache(), flag=flag)
    if isinstance(root, ExitCode):
        return root
    return action(root, game_package(game=game))


def sprite_cache_list_on_the_game(
    *, options: dict[str, Any], game: type[Scene] | Scene
) -> ExitCode:
    """Run ``--sprite-cache-list`` on a game: its folders.

    Returns:
        ``ExitCode.SUCCESS``, or the refusal without a disk cache.
    """
    del options

    def list_folders(root: Path, name: str) -> ExitCode:
        for line in describe_inventory(inventory(root=root), game=name):
            say_line(line)
        return ExitCode.SUCCESS

    return _game_action(flag='--sprite-cache-list', game=game, action=list_folders)


def sprite_cache_size_on_the_game(
    *, options: dict[str, Any], game: type[Scene] | Scene
) -> ExitCode:
    """Run ``--sprite-cache-size`` on a game: what its folders hold.

    Returns:
        ``ExitCode.SUCCESS``, or the refusal without a disk cache.
    """
    del options

    def size(root: Path, name: str) -> ExitCode:
        say_line(describe_size(inventory(root=root), game=name))
        return ExitCode.SUCCESS

    return _game_action(flag='--sprite-cache-size', game=game, action=size)


def sprite_cache_verify_on_the_game(
    *, options: dict[str, Any], game: type[Scene] | Scene
) -> ExitCode:
    """Run ``--sprite-cache-verify`` on a game: read its files back.

    Returns:
        ``ExitCode.SUCCESS``, ``ExitCode.UNUSABLE_INPUT`` for a damaged file, or the refusal
        without a disk cache.
    """
    del options

    def check(root: Path, name: str) -> ExitCode:
        report = verify(root=root, game=name)
        for line in describe_verify(report):
            say_line(line)
        return ExitCode.UNUSABLE_INPUT if report.damaged else ExitCode.SUCCESS

    return _game_action(flag='--sprite-cache-verify', game=game, action=check)


def sprite_cache_clear_on_the_game(
    *, options: dict[str, Any], game: type[Scene] | Scene
) -> ExitCode:
    """Run ``--sprite-cache-clear`` on a game: remove its folders (``--stale-only``: older ones).

    Returns:
        ``ExitCode.SUCCESS``, or the refusal without a disk cache.
    """

    def remove(root: Path, name: str) -> ExitCode:
        report = clear(root=root, game=name, stale_only=bool(options.get('stale_only')))
        say_line(f'removed {report.removed_sprites} sprites ({kilobytes(report.freed_bytes)})')
        return ExitCode.SUCCESS

    return _game_action(flag='--sprite-cache-clear', game=game, action=remove)


def sprite_cache_fill_on_the_game(
    *, options: dict[str, Any], game: type[Scene] | Scene
) -> ExitCode:
    """Run ``--sprite-cache-fill`` on a game: compile its sprites into its folder ahead of time.

    Returns:
        ``ExitCode.SUCCESS``, or the refusal without a disk cache.
    """
    del options

    def fill_folder(root: Path, name: str) -> ExitCode:
        report = fill(
            root=root, game_name=name, package_directory=package_directory_of(package=name)
        )
        say_line(
            f'{name}: {report.written} sprites written, {report.already_kept} already kept, '
            f'{report.skipped} never cached, in {report.folder} and the engine folder '
            f'{report.engine_folder}'
        )
        return ExitCode.SUCCESS

    return _game_action(flag='--sprite-cache-fill', game=game, action=fill_folder)


# --- The commands ---


def _command(
    *, tool: Tool, arguments: argparse.Namespace, whole_root: Callable[[Path], int] | None
) -> int:
    """Run a command over the sprite cache's root (``cache_tools.cache_command``).

    Args:
        tool: The tool.
        arguments: The subcommand's parsed arguments.
        whole_root: What the command does with no game named, given the root; None to run the
            project's ``[tool.glitchygames] games`` instead (``fill``).

    Returns:
        The exit code.
    """
    return cache_command(tool=tool, arguments=arguments, cache=_cache(), whole_root=whole_root)


def sprite_cache_list_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames sprite-cache-list [--game GAME ...]``.

    Returns:
        The exit code.
    """
    del game_arguments

    def list_folders(root: Path) -> int:
        for line in describe_inventory(inventory(root=root)):
            say_line(line)
        return ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=list_folders)


def sprite_cache_size_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames sprite-cache-size [--game GAME ...]``.

    Returns:
        The exit code.
    """
    del game_arguments

    def size(root: Path) -> int:
        say_line(describe_size(inventory(root=root)))
        return ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=size)


def sprite_cache_verify_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames sprite-cache-verify [--game GAME ...]``.

    Returns:
        The exit code (``ExitCode.UNUSABLE_INPUT`` for a damaged file).
    """
    del game_arguments

    def check(root: Path) -> int:
        report = verify(root=root)
        for line in describe_verify(report):
            say_line(line)
        return ExitCode.UNUSABLE_INPUT if report.damaged else ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=check)


def sprite_cache_clear_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames sprite-cache-clear [--stale-only] [--game GAME ...]``.

    Returns:
        The exit code.
    """
    del game_arguments

    def remove(root: Path) -> int:
        report = clear(root=root, stale_only=bool(arguments.stale_only))
        say_line(f'removed {report.removed_sprites} sprites ({kilobytes(report.freed_bytes)})')
        return ExitCode.SUCCESS

    return _command(tool=tool, arguments=arguments, whole_root=remove)


def sprite_cache_fill_command(
    *, tool: Tool, arguments: argparse.Namespace, game_arguments: list[str]
) -> int:
    """Run ``glitchygames sprite-cache-fill [--game GAME ...]`` (default: the project's games).

    Returns:
        The games' combined exit code.
    """
    del game_arguments
    return _command(tool=tool, arguments=arguments, whole_root=None)
