"""Check a sprite file with the engine's loader and render every animation's frames to a PNG.

Usage, from the glitchygames worktree:
    uv run python ~/Documents/lucid-circuit-mascots/tools/render_sprite_sheet.py SPRITE.toml OUT.png [SCALE]

One row per animation, frames left to right, each scaled up by SCALE (default 6), on a gray
checkerboard so transparency shows. Prints the color count per frame and across the sprite
(the magenta key counts as one entry, as the color profiles plan counts it).
"""

import os
import sys
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame

from glitchygames.sprites import AnimatedSprite
from glitchygames.sprites.sprite_file_schema import validate_sprite_file
from glitchygames.sprites.sprite_toml import parse_sprite_toml

MAGENTA = (255, 0, 255)


def main() -> int:
    sprite_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2])
    scale = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    pygame.init()
    pygame.display.set_mode((1, 1))
    text = sprite_path.read_text()
    validate_sprite_file(data=parse_sprite_toml(text=text, source_name=str(sprite_path)), source_name=str(sprite_path))
    print('schema: ok')
    sprite = AnimatedSprite(str(sprite_path))
    rows = list(sprite.animations.items())
    width = max(len(frames) for _, frames in rows)
    frame_width, frame_height = rows[0][1][0].get_size()
    cell = (frame_width * scale + 8, frame_height * scale + 8)
    sheet = pygame.Surface((cell[0] * width, cell[1] * len(rows)))
    sheet.fill((90, 90, 90))
    all_colors = set()
    for row_index, (name, frames) in enumerate(rows):
        for column_index, frame in enumerate(frames):
            size = frame.get_size()
            pixels = frame.get_pixel_data()
            colors = {tuple(pixel[:4]) if len(pixel) == 4 else (*pixel, 255) for pixel in pixels}
            all_colors |= colors
            print(f'{name}[{column_index}] {size[0]}x{size[1]} colors={len(colors)}')
            surface = pygame.Surface(size, pygame.SRCALPHA)
            for index, pixel in enumerate(pixels):
                rgba = tuple(pixel) if len(pixel) == 4 else (*pixel, 255)
                if rgba[:3] == MAGENTA:
                    rgba = (0, 0, 0, 0)
                surface.set_at((index % size[0], index // size[0]), rgba)
            origin = (column_index * cell[0] + 4, row_index * cell[1] + 4)
            for checker_y in range(0, size[1] * scale, scale * 2):
                for checker_x in range(0, size[0] * scale, scale * 2):
                    pygame.draw.rect(sheet, (120, 120, 120), (origin[0] + checker_x, origin[1] + checker_y, scale, scale))
                    pygame.draw.rect(sheet, (120, 120, 120), (origin[0] + checker_x + scale, origin[1] + checker_y + scale, scale, scale))
            sheet.blit(pygame.transform.scale(surface, (size[0] * scale, size[1] * scale)), origin)
    print(f'animations={[name for name, _ in rows]} sprite_colors={len(all_colors)}')
    pygame.image.save(sheet, str(output_path))
    return 0


if __name__ == '__main__':
    sys.exit(main())
