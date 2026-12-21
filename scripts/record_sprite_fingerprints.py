"""Re-take the pixel fingerprints of every sprite file the repository tracks.

Every frame of every sprite file has a fingerprint (its size and a digest of the RGBA pixels it
draws, through the engine's loader: glitchygames/testing/sprite_fingerprints.py), recorded in
``tests/fixtures/sprite_pixel_fingerprints.toml``, which
tests/test_repository_sprite_pixel_fingerprints.py compares with what each file draws now. Re-take
them only deliberately, as a golden is re-recorded: after an intended art change, an added or
removed sprite file, or an engine change to what sprites draw, and review the diff, which names
each changed frame's file, animation and frame.

It prints every difference from the recording it replaces, then writes the new one. Sprite files
are found as every repository sprite check finds them (``repository_sprite_files``: tracked files
whose content is a sprite's), so a new sprite file must be added to git first.

Exit codes: ``ExitCode.SUCCESS``; ``INTERNAL_ERROR`` when the sprite files cannot be listed (git
fails) or the recording it replaces cannot be read; ``CANNOT_WRITE_OUTPUT`` when the recording
cannot be written.

Usage:
    uv run python -m scripts.record_sprite_fingerprints
"""

from __future__ import annotations

import argparse
import os
import sys
import tomllib
from pathlib import Path

import pydantic

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame

from glitchygames.exit_codes import ExitCode
from glitchygames.testing import sprite_fingerprints

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FINGERPRINTS_PATH = PROJECT_ROOT / 'tests' / 'fixtures' / 'sprite_pixel_fingerprints.toml'
RETAKE_COMMAND = 'uv run python -m scripts.record_sprite_fingerprints'
HEADER = (
    'Pixel fingerprints of every sprite file: do not edit. Written by\n'
    f'`{RETAKE_COMMAND}`.\n'
    'Each frame: its size and the first 16 hex digits of the SHA-256 of the RGBA pixels it draws\n'
    '(glitchygames/testing/sprite_fingerprints.py). Re-take only deliberately, after an intended\n'
    'art change, and review the diff (tests/test_repository_sprite_pixel_fingerprints.py).'
)
# The display a sprite load needs (nothing is drawn on it)
DISPLAY_SIZE = (1, 1)


def record(*, repository_root: Path, fingerprints_path: Path) -> ExitCode:
    """Fingerprint every sprite file, print the differences from the recording, write the new one.

    A display must be set (a sprite load needs one): ``main`` sets one.

    Args:
        repository_root: The repository whose tracked sprite files are fingerprinted.
        fingerprints_path: The recording to replace (it need not exist).

    Returns:
        ExitCode: SUCCESS, INTERNAL_ERROR (listing or reading failed) or CANNOT_WRITE_OUTPUT.

    """
    try:
        current = sprite_fingerprints.repository_fingerprints(repository_root=repository_root)
    except RuntimeError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.INTERNAL_ERROR
    recorded: list[sprite_fingerprints.SpriteFingerprint] = []
    if fingerprints_path.exists():
        try:
            recorded = sprite_fingerprints.parse_fingerprints(
                text=fingerprints_path.read_text(encoding='utf-8')
            )
        except (tomllib.TOMLDecodeError, KeyError, pydantic.ValidationError) as error:
            sys.stderr.write(f'cannot read {fingerprints_path}: {error}\n')
            return ExitCode.INTERNAL_ERROR
    found = sprite_fingerprints.differences(recorded=recorded, current=current)
    for line in found:
        sys.stdout.write(f'{line}\n')
    text = sprite_fingerprints.fingerprints_text(fingerprints=current, header=HEADER)
    try:
        fingerprints_path.write_text(text, encoding='utf-8')
    except OSError as error:
        sys.stderr.write(f'cannot write {fingerprints_path}: {error}\n')
        return ExitCode.CANNOT_WRITE_OUTPUT
    frame_count = sum(
        len(animation.frames) for sprite in current for animation in sprite.animations
    )
    sys.stdout.write(
        f'{len(current)} sprite files, {frame_count} frames, {len(found)} difference(s) '
        f'-> {fingerprints_path}\n'
    )
    return ExitCode.SUCCESS


def main(argv: list[str] | None = None) -> None:
    """Re-take every sprite file's fingerprints; ``--help`` prints the usage and records nothing.

    Args:
        argv: The arguments (default: the command line's).

    """
    argparse.ArgumentParser(
        description=(
            'Re-take the pixel fingerprints of every tracked sprite file into '
            f'{FINGERPRINTS_PATH.relative_to(PROJECT_ROOT)}; it overwrites the committed '
            'recording, so only deliberately, and review the diff'
        )
    ).parse_args(argv)
    pygame.init()
    pygame.display.set_mode(DISPLAY_SIZE)
    try:
        exit_code = record(repository_root=PROJECT_ROOT, fingerprints_path=FINGERPRINTS_PATH)
    finally:
        pygame.quit()
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
