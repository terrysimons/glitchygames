"""Compose every finished mascot into one contact sheet PNG, grouped by cluster.

Usage, from the glitchygames worktree:
    uv run python ~/Documents/lucid-circuit-mascots/tools/contact_sheet.py OUT.png [SCALE]

Each candidate is a block: its number, name and cluster, then one row per animation with every
frame. Candidates whose mascot.toml is missing are shown as "in progress".
"""

import os
import re
import sys
from pathlib import Path

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame

from glitchygames.sprites import AnimatedSprite

ROOT = Path.home() / 'Documents' / 'lucid-circuit-mascots'
MAGENTA = (255, 0, 255)
CLUSTERS = [
    ('Machines', ['1-treads', '2-unicycle', '3-drone']),
    (
        'Lab elementals',
        ['6-plasma-wisp', '9-silicon-sprite', '11-neon-jellyfish', '12-solder-slime'],
    ),
    ('Arcane-tech familiars', ['4-firefly', '7-tube-owl', '10-fiber-fox', '13-cable-wyrmling']),
    ('Living signals', ['5-crt', '8-living-sigil', '14-glitch-ghost', '15-scope-serpent']),
    ('Neon light', ['16-neon-sign', '17-hologram', '18-lantern-golem']),
]
# Proposed renames where two candidates chose the same name (the first to choose keeps it)
RENAMES = {'4-firefly': 'Flicker', '14-glitch-ghost': 'Static', '8-living-sigil': 'Runa'}
NAME_OVERRIDES = {
    '6-plasma-wisp': 'Zap',
    '3-drone': 'Glim',
    '5-crt': 'Scanline',
    '10-fiber-fox': 'Lumen',
}
BACKGROUND = (22, 22, 30)
PANEL = (34, 34, 46)
LIGHT_PANEL = (205, 205, 212)
TEXT = (230, 230, 240)
ACCENT = (79, 227, 255)


def mascot_name(folder: Path) -> str:
    notes = folder / 'NOTES.md'
    if not notes.exists():
        return '(unnamed)'
    text = notes.read_text()
    match = re.search(
        r'(?im)^\s*(?:[-*]\s*)?(?:#+\s*)?(?:\*\*)?(?:proposed\s+)?name(?:\*\*)?\s*[:\-]\s*\**\s*([^\n*(]+)',
        text,
    )
    if match:
        return match.group(1).strip().strip('*').strip()
    heading = re.search(r'(?m)^#\s+(?:.*?:\s*)?(.+)$', text)
    if heading:
        return heading.group(1).strip()
    heading = re.search(r'(?m)^#\s+(.+)$', text)
    return heading.group(1).strip() if heading else '(unnamed)'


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
    output = Path(sys.argv[1])
    scale = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    pygame.init()
    pygame.display.set_mode((1, 1))
    title_font = pygame.font.Font(None, 40)
    header_font = pygame.font.Font(None, 30)
    label_font = pygame.font.Font(None, 22)
    tile = 32 * scale
    gap = 6
    max_frames = 12
    block_width = 140 + (max_frames + 1) * (tile + gap)
    block_height = 28 + 2 * (tile + gap) + 10
    columns = 2
    rows_needed = sum((len(members) + columns - 1) // columns for _, members in CLUSTERS)
    width = columns * block_width + 3 * gap * 3
    height = 70 + len(CLUSTERS) * 44 + rows_needed * (block_height + gap)
    sheet = pygame.Surface((width, height))
    sheet.fill(BACKGROUND)
    sheet.blit(
        title_font.render(
            'Lucid Circuit mascot candidates (32x32; 16-bit+ where upgraded)', True, ACCENT
        ),
        (18, 18),
    )
    y = 70
    for cluster_name, members in CLUSTERS:
        sheet.blit(header_font.render(cluster_name, True, ACCENT), (18, y + 10))
        y += 44
        for start in range(0, len(members), columns):
            for column, folder_name in enumerate(members[start : start + columns]):
                folder = ROOT / folder_name
                x = 18 + column * (block_width + gap * 3)
                pygame.draw.rect(sheet, PANEL, (x, y, block_width, block_height), border_radius=6)
                number = folder_name.split('-')[0]
                plus_file = folder / 'mascot-16-bit-plus.toml'
                sprite_file = plus_file if plus_file.exists() else folder / 'mascot.toml'
                profile_label = '16-bit+' if plus_file.exists() else '16-bit'
                if not sprite_file.exists():
                    sheet.blit(
                        label_font.render(f'#{number} {folder_name}: in progress', True, TEXT),
                        (x + 10, y + 8),
                    )
                    continue
                sprite = AnimatedSprite(str(sprite_file))
                name = NAME_OVERRIDES.get(folder_name, mascot_name(folder))
                if folder_name in RENAMES:
                    name = f'{RENAMES[folder_name]} (proposed; chose "{name}", a duplicate)'
                sheet.blit(
                    label_font.render(f'#{number}  {name}   [{profile_label}]', True, TEXT),
                    (x + 10, y + 8),
                )
                for row, (animation_name, frames) in enumerate(list(sprite.animations.items())[:2]):
                    row_y = y + 28 + row * (tile + gap)
                    sheet.blit(
                        label_font.render(animation_name, True, ACCENT),
                        (x + 10, row_y + tile // 2 - 8),
                    )
                    # First tile: frame 0 on a light panel, to show it reads on light too
                    light_x = x + 140
                    pygame.draw.rect(sheet, LIGHT_PANEL, (light_x, row_y, tile, tile))
                    sheet.blit(
                        pygame.transform.scale(frame_surface(frames[0]), (tile, tile)),
                        (light_x, row_y),
                    )
                    for index, frame in enumerate(frames[:max_frames]):
                        frame_x = light_x + (index + 1) * (tile + gap)
                        sheet.blit(
                            pygame.transform.scale(frame_surface(frame), (tile, tile)),
                            (frame_x, row_y),
                        )
            y += block_height + gap
    pygame.image.save(sheet, str(output))
    print(f'wrote {output} {width}x{height}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
