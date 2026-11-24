"""Render a character's full sheet: one labeled row per animation, grouped into sections.

Usage, from the glitchygames worktree:
    uv run python ~/Documents/lucid-circuit-mascots/tools/character_sheet.py SPRITE.toml OUT.png [SCALE] [TITLE]

Validates the file with the engine's schema and loader first. Sections: idle, walk, fly (by
animation name prefix) and emotes. Prints the color count for the whole sprite.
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
BACKGROUND = (22, 22, 30)
PANEL = (34, 34, 46)
LIGHT_PANEL = (205, 205, 212)
TEXT = (230, 230, 240)
ACCENT = (79, 227, 255)
SECTIONS = [('Idle', 'idle_'), ('Walk', 'walk_'), ('Fly', 'fly_'), ('Emotes', 'emote_')]


def frame_surface(frame) -> pygame.Surface:
    size = frame.get_size()
    surface = pygame.Surface(size, pygame.SRCALPHA)
    for index, pixel in enumerate(frame.get_pixel_data()):
        rgba = tuple(pixel) if len(pixel) == 4 else (*pixel, 255)
        if rgba[:3] == MAGENTA:
            rgba = (0, 0, 0, 0)
        surface.set_at((index % size[0], index // size[0]), rgba)
    return surface


def main() -> int:
    sprite_path = Path(sys.argv[1])
    output = Path(sys.argv[2])
    scale = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    title = sys.argv[4] if len(sys.argv) > 4 else sprite_path.stem
    pygame.init()
    pygame.display.set_mode((1, 1))
    text = sprite_path.read_text()
    validate_sprite_file(data=parse_sprite_toml(text=text, source_name=str(sprite_path)), source_name=str(sprite_path))
    sprite = AnimatedSprite(str(sprite_path))
    animations = list(sprite.animations.items())
    colors = set()
    for _, frames in animations:
        for frame in frames:
            colors |= {tuple(p) if len(p) == 4 else (*p, 255) for p in frame.get_pixel_data()}
    print(f'schema: ok animations={len(animations)} sprite_colors={len(colors)}')
    for name, frames in animations:
        print(f'  {name}: {len(frames)} frames')
    tile = 32 * scale
    gap = 6
    label_width = 150
    max_frames = max(len(frames) for _, frames in animations)
    title_font = pygame.font.Font(None, 40)
    header_font = pygame.font.Font(None, 30)
    label_font = pygame.font.Font(None, 24)
    rows = []
    for section_title, prefix in SECTIONS:
        members = [(n, f) for n, f in animations if n.startswith(prefix)]
        if members:
            rows.append(('header', section_title, None))
            rows.extend(('row', n, f) for n, f in members)
    others = [(n, f) for n, f in animations if not any(n.startswith(p) for _, p in SECTIONS)]
    if others:
        rows.append(('header', 'Other', None))
        rows.extend(('row', n, f) for n, f in others)
    width = 18 + label_width + (max_frames + 1) * (tile + gap) + 18
    height = 70 + sum(44 if kind == 'header' else tile + gap for kind, _, _ in rows) + 18
    sheet = pygame.Surface((width, height))
    sheet.fill(BACKGROUND)
    sheet.blit(title_font.render(f'{title}  ({len(colors)} colors, 32x32, 16-bit+)', True, ACCENT), (18, 18))
    y = 70
    for kind, name, frames in rows:
        if kind == 'header':
            sheet.blit(header_font.render(name, True, ACCENT), (18, y + 12))
            y += 44
            continue
        pygame.draw.rect(sheet, PANEL, (12, y - 2, width - 24, tile + 4), border_radius=4)
        sheet.blit(label_font.render(name, True, TEXT), (24, y + tile // 2 - 8))
        light_x = 18 + label_width
        pygame.draw.rect(sheet, LIGHT_PANEL, (light_x, y, tile, tile))
        sheet.blit(pygame.transform.scale(frame_surface(frames[0]), (tile, tile)), (light_x, y))
        for index, frame in enumerate(frames):
            sheet.blit(pygame.transform.scale(frame_surface(frame), (tile, tile)), (light_x + (index + 1) * (tile + gap), y))
        y += tile + gap
    pygame.image.save(sheet, str(output))
    print(f'wrote {output} {width}x{height}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
