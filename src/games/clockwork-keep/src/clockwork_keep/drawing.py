"""Drawing helpers for Clockwork Keep.

The game's objects (the Tinker, cogs, platforms, the elevator car and moving gear, the
background gears, chain links and the clock's dial) are 8-bit+ sprite files in sprites/, loaded
by sprite_art.py. What stays drawn in code is what is procedural: the clock's rotating hands,
the tower's scrolling walls and windows, the furnace glow, the pipes and the pendulum chains.
"""

from __future__ import annotations

import math

import pygame

from clockwork_keep.constants import (
    ANIMATION_SPEED,
    ARM_SWING_AMPLITUDE,
    CLOCK_BRASS,
    CLOCK_CENTER_CAP_RADIUS,
    CLOCK_HOUR_HAND_LENGTH,
    CLOCK_HOUR_HAND_WIDTH,
    CLOCK_MINUTE_HAND_LENGTH,
    CLOCK_MINUTE_HAND_WIDTH,
    CLOCK_SECOND_HAND,
    CLOCK_SECOND_HAND_LENGTH,
    CLOCK_SECOND_HAND_TAIL_LENGTH,
    CLOCK_SECOND_HAND_WIDTH,
    CLOCK_SECONDS_PER_HALF_DAY,
    CLOCK_SECONDS_PER_HOUR,
    CLOCK_SECONDS_PER_MINUTE,
    CLOCK_START_SECONDS,
    LEG_SWING_AMPLITUDE,
    PLAYFIELD_LEFT,
    PLAYFIELD_RIGHT,
    PLAYFIELD_WIDTH,
    WALL_WIDTH,
)
from clockwork_keep.sprite_art import fitted_surface, load_animation_frames, load_static_surface

# ---------------------------------------------------------------------------
# Game objects: blits of the sprite files in sprites/ (see sprite_art.py)
# ---------------------------------------------------------------------------

# The running frames, one per (leg, arm) offset pair the swing makes: the legs round
# sin * LEG_SWING_AMPLITUDE and the arms round -sin * ARM_SWING_AMPLITUDE of one sine, so they
# change together and only these 11 pairs happen. The order is the sprite file's frame order.
TINKER_RUNNING_POSES: tuple[tuple[int, int], ...] = (
    (-3, 2),
    (-2, 2),
    (-2, 1),
    (-1, 1),
    (-1, 0),
    (0, 0),
    (1, 0),
    (1, -1),
    (2, -1),
    (2, -2),
    (3, -2),
)

# One cog gear turns through this many frames per tooth step (an eighth of a turn)
COG_FRAMES_PER_TOOTH_STEP = 8
COG_TOOTH_STEP = 2 * math.pi / 8

# The platform sprite's animation per floor theme (Boiler Room, Gear Works, Clock Face)
PLATFORM_THEMES = ('boiler', 'gear', 'clock')

# Rows kept at the top and bottom of the moving gear's tile as it is fitted to a height
MOVING_GEAR_TOP_ROWS = 3
MOVING_GEAR_BOTTOM_ROWS = 3


def tinker_frame(
    state: str,
    *,
    facing_right: bool,
    animation_timer: float,
) -> pygame.Surface:
    """Return the Tinker's frame for a state, facing and animation time.

    The running frame follows the same sine the leg and arm swing was drawn from, so every
    pose, and so every hitbox, is the one the drawn figure had.

    Args:
        state: One of 'idle', 'running', 'jumping', 'falling'.
        facing_right: True if facing right.
        animation_timer: Accumulated time for animation cycling.

    Returns:
        The frame's surface (shared: never draw on it).

    """
    facing = 'right' if facing_right else 'left'
    frames = load_animation_frames(sprite_name='tinker')[f'{state}_{facing}']
    if state != 'running':
        return frames[0]
    swing = math.sin(animation_timer * ANIMATION_SPEED)
    leg_offset = round(swing * LEG_SWING_AMPLITUDE)
    arm_offset = round(math.sin(animation_timer * ANIMATION_SPEED + math.pi) * ARM_SWING_AMPLITUDE)
    return frames[TINKER_RUNNING_POSES.index((leg_offset, arm_offset))]


def draw_tinker(
    surface: pygame.Surface,
    state: str,
    *,
    facing_right: bool,
    animation_timer: float,
) -> None:
    """Draw the Tinker from his sprite file's frames.

    Args:
        surface: Surface to draw onto (PLAYER_WIDTH x PLAYER_HEIGHT).
        state: One of 'idle', 'running', 'jumping', 'falling'.
        facing_right: True if facing right.
        animation_timer: Accumulated time for animation cycling.

    """
    surface.blit(
        tinker_frame(state, facing_right=facing_right, animation_timer=animation_timer), (0, 0)
    )


def draw_platform(surface: pygame.Surface, theme: str) -> None:
    """Draw a metallic platform: its theme's 20 px tile, repeated across the width.

    Args:
        surface: Surface to draw onto (any width, PLATFORM_HEIGHT tall).
        theme: One of PLATFORM_THEMES.

    """
    (tile,) = load_animation_frames(sprite_name='platforms')[theme]
    surface.blit(fitted_surface(tile=tile, size=surface.get_size()), (0, 0))


def draw_elevator(surface: pygame.Surface) -> None:
    """Draw the elevator car with its caution stripes and up-arrow.

    Args:
        surface: Surface to draw onto (ELEVATOR_WIDTH x ELEVATOR_HEIGHT).

    """
    surface.blit(load_static_surface(sprite_name='elevator'), (0, 0))


def draw_moving_gear(surface: pygame.Surface) -> None:
    """Draw the moving gear bar: its toothed 8 px tile, repeated across the width.

    Args:
        surface: Surface to draw onto (width a multiple of 8, any height of 6 or more).

    """
    fitted = fitted_surface(
        tile=load_static_surface(sprite_name='moving_gear'),
        size=surface.get_size(),
        top_rows=MOVING_GEAR_TOP_ROWS,
        bottom_rows=MOVING_GEAR_BOTTOM_ROWS,
    )
    surface.blit(fitted, (0, 0))


def draw_cog_collectible(
    surface: pygame.Surface,
    cog_type: str,
    rotation: float,
) -> None:
    """Draw a collectible cog (static: bobbing is done by moving the sprite).

    Args:
        surface: Surface to draw onto (COG_SIZE x COG_SIZE).
        cog_type: One of 'bronze', 'silver', 'gold' (the sprite's animation).
        rotation: Rotation angle in radians for gear tooth animation.

    """
    frames = load_animation_frames(sprite_name='cogs')[cog_type]
    turn = (rotation % COG_TOOTH_STEP) / COG_TOOTH_STEP
    surface.blit(frames[int(turn * COG_FRAMES_PER_TOOTH_STEP) % COG_FRAMES_PER_TOOTH_STEP], (0, 0))


# ---------------------------------------------------------------------------
# Tower backgrounds — called by Camera2D parallax system
# Each receives (surface, camera_x, camera_y)
# ---------------------------------------------------------------------------


def _draw_tower_walls(
    surface: pygame.Surface,
    camera_y: float,
    wall_color: tuple[int, int, int],
    accent_color: tuple[int, int, int],
    window_sky_color: tuple[int, int, int],
) -> None:
    """Draw tower walls with brick pattern and windows.

    Args:
        surface: Surface to draw onto.
        camera_y: Vertical camera position for scrolling brick/window pattern.
        wall_color: Main wall color.
        accent_color: Brick mortar / accent color.
        window_sky_color: Color visible through windows.

    """
    height = surface.get_height()

    # Left wall
    pygame.draw.rect(surface, wall_color, (0, 0, WALL_WIDTH, height))
    # Right wall
    pygame.draw.rect(surface, wall_color, (PLAYFIELD_RIGHT, 0, WALL_WIDTH, height))

    # Brick pattern (horizontal lines)
    brick_height = 20
    y_offset = round(camera_y) % brick_height
    for wall_y in range(-y_offset, height + brick_height, brick_height):
        pygame.draw.line(surface, accent_color, (0, wall_y), (WALL_WIDTH, wall_y), 1)
        pygame.draw.line(
            surface,
            accent_color,
            (PLAYFIELD_RIGHT, wall_y),
            (PLAYFIELD_RIGHT + WALL_WIDTH, wall_y),
            1,
        )

    # Windows (periodic openings showing sky)
    window_height = 40
    window_width = 50
    window_spacing = 160
    window_y_offset = round(camera_y) % window_spacing
    for win_y in range(-window_y_offset, height + window_spacing, window_spacing):
        # Left wall window
        win_x_left = (WALL_WIDTH - window_width) // 2
        pygame.draw.rect(
            surface,
            window_sky_color,
            (win_x_left, win_y, window_width, window_height),
        )
        # Window frame
        pygame.draw.rect(
            surface,
            accent_color,
            (win_x_left, win_y, window_width, window_height),
            2,
        )
        # Cross bars
        mid_x = win_x_left + window_width // 2
        mid_y = win_y + window_height // 2
        win_right_edge = win_x_left + window_width
        pygame.draw.line(surface, accent_color, (win_x_left, mid_y), (win_right_edge, mid_y), 1)
        pygame.draw.line(surface, accent_color, (mid_x, win_y), (mid_x, win_y + window_height), 1)

        # Right wall window
        win_x_right = PLAYFIELD_RIGHT + (WALL_WIDTH - window_width) // 2
        pygame.draw.rect(
            surface,
            window_sky_color,
            (win_x_right, win_y, window_width, window_height),
        )
        pygame.draw.rect(
            surface,
            accent_color,
            (win_x_right, win_y, window_width, window_height),
            2,
        )
        mid_x_r = win_x_right + window_width // 2
        win_right_edge_r = win_x_right + window_width
        pygame.draw.line(surface, accent_color, (win_x_right, mid_y), (win_right_edge_r, mid_y), 1)
        win_bottom = win_y + window_height
        pygame.draw.line(surface, accent_color, (mid_x_r, win_y), (mid_x_r, win_bottom), 1)


def draw_boiler_background(
    surface: pygame.Surface,
    _camera_x: float,
    camera_y: float,
) -> None:
    """Draw Boiler Room background — furnace glow, pipes, and tower walls.

    Args:
        surface: Surface to draw onto.
        _camera_x: Horizontal camera (unused — tower is 1 screen wide).
        camera_y: Vertical camera position.

    """
    from clockwork_keep.constants import (
        BOILER_BG,
        BOILER_GLOW,
        BOILER_WALL,
        BOILER_WALL_ACCENT,
        BOILER_WINDOW_SKY,
    )

    surface.fill(BOILER_BG)
    height = surface.get_height()

    # Distant vertical pipes in the playfield background
    pipe_color = (50, 35, 20)
    pipe_spacing = 80
    for pipe_x in range(PLAYFIELD_LEFT + 30, PLAYFIELD_RIGHT, pipe_spacing):
        pygame.draw.rect(surface, pipe_color, (pipe_x, 0, 6, height))

    # Furnace glow at bottom of view
    glow_y = height - 30 + round(camera_y * 0.05)
    for glow_x in range(PLAYFIELD_LEFT + 50, PLAYFIELD_RIGHT - 50, 150):
        pygame.draw.ellipse(surface, BOILER_GLOW, (glow_x, glow_y, 60, 20))

    # Tower walls with windows
    _draw_tower_walls(surface, camera_y, BOILER_WALL, BOILER_WALL_ACCENT, BOILER_WINDOW_SKY)


def draw_gear_background(
    surface: pygame.Surface,
    _camera_x: float,
    camera_y: float,
) -> None:
    """Draw Gear Works background — gears and machinery behind platforms.

    Args:
        surface: Surface to draw onto.
        _camera_x: Horizontal camera (unused).
        camera_y: Vertical camera position.

    """
    from clockwork_keep.constants import (
        GEAR_BG,
        GEAR_WALL,
        GEAR_WALL_ACCENT,
        GEAR_WINDOW_SKY,
    )

    surface.fill(GEAR_BG)
    height = surface.get_height()

    # Background gears (large, dark silhouettes), a sprite blit at each spot
    gear = load_static_surface(sprite_name='background_gear')
    gear_radius = gear.get_width() // 2
    gear_spacing = 200
    y_offset = round(camera_y * 0.15) % gear_spacing
    for gy in range(-y_offset, height + gear_spacing, gear_spacing):
        for gx in [250, 550]:
            surface.blit(gear, (gx - gear_radius, gy - gear_radius))

    # Copper chain running vertically
    chain_link = load_static_surface(sprite_name='chain_link')
    chain_x = 400
    link_height = chain_link.get_height()
    chain_offset = round(camera_y * 0.2) % (link_height * 2)
    for chain_y in range(-chain_offset, height + link_height * 2, link_height * 2):
        surface.blit(chain_link, (chain_x - 4, chain_y))

    _draw_tower_walls(surface, camera_y, GEAR_WALL, GEAR_WALL_ACCENT, GEAR_WINDOW_SKY)


def clock_hand_angles(clock_seconds: float) -> tuple[float, float, float]:
    """Return the hour, minute and second hand angles for a time on a 12-hour dial.

    The hands sweep smoothly: each one advances continuously with the fractional seconds.

    Args:
        clock_seconds: Seconds since midnight (wraps every 12 hours).

    Returns:
        (hour, minute, second) angles in radians, clockwise from 12 o'clock.

    """
    full_turn = 2 * math.pi
    hour_angle = (
        full_turn * (clock_seconds % CLOCK_SECONDS_PER_HALF_DAY) / CLOCK_SECONDS_PER_HALF_DAY
    )
    minute_angle = full_turn * (clock_seconds % CLOCK_SECONDS_PER_HOUR) / CLOCK_SECONDS_PER_HOUR
    second_angle = full_turn * (clock_seconds % CLOCK_SECONDS_PER_MINUTE) / CLOCK_SECONDS_PER_MINUTE
    return (hour_angle, minute_angle, second_angle)


def _clock_hand_end(center: tuple[int, int], *, clock_angle: float, length: int) -> tuple[int, int]:
    """Return the pixel at length from center along a clockwise-from-12 angle."""
    screen_angle = clock_angle - math.pi / 2
    return (
        center[0] + round(length * math.cos(screen_angle)),
        center[1] + round(length * math.sin(screen_angle)),
    )


def draw_clock_background(
    surface: pygame.Surface,
    _camera_x: float,
    camera_y: float,
    *,
    clock_seconds: float = CLOCK_START_SECONDS,
) -> None:
    """Draw Clock Face background — midnight blue with a working clock.

    Args:
        surface: Surface to draw onto.
        _camera_x: Horizontal camera (unused).
        camera_y: Vertical camera position.
        clock_seconds: Seconds since midnight shown by the hands (12-hour dial).

    """
    from clockwork_keep.constants import (
        CLOCK_BG,
        CLOCK_WALL,
        CLOCK_WALL_ACCENT,
        CLOCK_WINDOW_SKY,
    )

    surface.fill(CLOCK_BG)
    height = surface.get_height()

    # Large clock face centered in background
    center_x = PLAYFIELD_LEFT + PLAYFIELD_WIDTH // 2
    center_y = height // 2 - round(camera_y * 0.05)
    # The dial: its ring and twelve hour studs, one sprite centered on the clock
    dial = load_static_surface(sprite_name='clock_face')
    surface.blit(dial, (center_x - dial.get_width() // 2, center_y - dial.get_height() // 2))

    # Clock hands, sweeping smoothly with clock_seconds
    center = (center_x, center_y)
    hour_angle, minute_angle, second_angle = clock_hand_angles(clock_seconds)
    pygame.draw.line(
        surface,
        CLOCK_BRASS,
        center,
        _clock_hand_end(center, clock_angle=hour_angle, length=CLOCK_HOUR_HAND_LENGTH),
        CLOCK_HOUR_HAND_WIDTH,
    )
    pygame.draw.line(
        surface,
        CLOCK_BRASS,
        center,
        _clock_hand_end(center, clock_angle=minute_angle, length=CLOCK_MINUTE_HAND_LENGTH),
        CLOCK_MINUTE_HAND_WIDTH,
    )
    pygame.draw.line(
        surface,
        CLOCK_SECOND_HAND,
        _clock_hand_end(
            center, clock_angle=second_angle + math.pi, length=CLOCK_SECOND_HAND_TAIL_LENGTH
        ),
        _clock_hand_end(center, clock_angle=second_angle, length=CLOCK_SECOND_HAND_LENGTH),
        CLOCK_SECOND_HAND_WIDTH,
    )
    pygame.draw.circle(surface, CLOCK_BRASS, center, CLOCK_CENTER_CAP_RADIUS)

    # Pendulum chains
    for px in [300, 500]:
        pygame.draw.line(surface, (30, 30, 50), (px, 0), (px, height), 1)

    _draw_tower_walls(surface, camera_y, CLOCK_WALL, CLOCK_WALL_ACCENT, CLOCK_WINDOW_SKY)
