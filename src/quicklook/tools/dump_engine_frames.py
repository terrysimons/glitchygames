#!/usr/bin/env python3
"""Dump sprite frames exactly as the engine loads them, as golden data for the QuickLook tests.

For each sprite TOML, copies it to <out>/<stem>.toml and writes <out>/<stem>.json:

    {"animations": [{"name": str, "loop": bool | null,
                     "frames": [{"width": int, "height": int, "duration": float,
                                 "pixels": [[r, g, b, a], ...]}]}]}

The Swift tests (src/quicklook/Tests/SpriteCoreTests/GoldenFrameTests.swift) load each copied
TOML with SpriteCore and compare against the JSON, so the preview draws what the game draws.

Test-only. It reads the sprite only through the public API and the shared walk over drawn frames
(glitchygames.testing.sprite_fingerprints); it exits non-zero when the engine refuses a sprite.

Usage (from the repo root), regenerating the goldens from the golden sprites themselves:
    SDL_VIDEODRIVER=dummy uv run python src/quicklook/tools/dump_engine_frames.py \
        --out src/quicklook/Tests/SpriteCoreTests/Golden \
        src/quicklook/Tests/SpriteCoreTests/Golden/*.toml
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path


class SpriteRefusedError(Exception):
    """The engine's loader refused a sprite file; the message is its refusal."""


def dump_sprite(sprite_path: Path) -> dict[str, object]:
    """Load one sprite with the engine and return its golden data.

    The load and the walk over every drawn frame are the shared ones
    (``glitchygames.testing.sprite_fingerprints``): each frame's pixels are the sprite's own
    drawn ``image`` with that frame shown, read as stored (a clear pixel keeps its color).

    Returns:
        The animations, their loop flags and every frame's size, duration and RGBA pixels.

    Raises:
        SpriteRefusedError: If the engine's loader refuses the file.

    """
    from glitchygames.testing import sprite_fingerprints

    sprite = sprite_fingerprints.load_sprite_or_refusal(
        sprite_file=sprite_path, name=sprite_path.name
    )
    if isinstance(sprite, str):
        raise SpriteRefusedError(sprite)

    frames_by_animation: dict[str, list[dict[str, object]]] = {}
    for drawn in sprite_fingerprints.drawn_frames(sprite=sprite):
        width, height = drawn.image.get_size()
        frames_by_animation.setdefault(drawn.animation, []).append({
            'width': width,
            'height': height,
            'duration': drawn.frame.duration,
            'pixels': sprite_fingerprints.frame_rgba_pixels(surface=drawn.image),
        })
    # animation_order lists a repeated namespace once per table; dump each name once, where it
    # first appears
    animations: list[dict[str, object]] = [
        {
            'name': animation_name,
            'loop': sprite.animation_loop_flag(animation_name=animation_name),
            'frames': frames_by_animation[animation_name],
        }
        for animation_name in dict.fromkeys(sprite.animation_order)
    ]
    return {'animations': animations}


def golden_json_text(*, sprite_path: Path) -> str:
    """Return a sprite's golden JSON text, exactly as this tool writes it.

    Args:
        sprite_path: The sprite TOML.

    Returns:
        The JSON text, with its final newline.

    """
    return json.dumps(dump_sprite(sprite_path), indent=1) + '\n'


def main() -> int:
    """Dump every sprite named on the command line.

    Returns:
        The exit status: 0 when every sprite was dumped, 1 when the engine refused any.

    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', type=Path, required=True, help='golden directory to write into')
    parser.add_argument('sprites', type=Path, nargs='+', help='sprite TOML files')
    arguments = parser.parse_args()

    # The static-sprite path calls Surface.convert(), which needs a display mode
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    import pygame

    pygame.display.init()
    pygame.display.set_mode((1, 1))

    arguments.out.mkdir(parents=True, exist_ok=True)
    refused = 0
    for sprite_path in arguments.sprites:
        try:
            golden_text = golden_json_text(sprite_path=sprite_path)
        except SpriteRefusedError as refusal:
            print(f'{sprite_path}: refused: {refusal}', file=sys.stderr)  # ruff: ignore[print] - command-line tool output
            refused += 1
            continue
        golden_toml = arguments.out / f'{sprite_path.stem}.toml'
        # The goldens regenerate from themselves (a sprite already in the golden directory is
        # read in place), so a loader change redraws exactly the same art
        if sprite_path.resolve() != golden_toml.resolve():
            shutil.copyfile(sprite_path, golden_toml)
        golden_json = arguments.out / f'{sprite_path.stem}.json'
        golden_json.write_text(golden_text)
        print(f'{sprite_path} -> {golden_json}')  # ruff: ignore[print] - command-line tool output

    pygame.quit()
    return 1 if refused else 0


if __name__ == '__main__':
    sys.exit(main())
