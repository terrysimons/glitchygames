"""Papyrus Edition constants.

Re-exports shared physics/gameplay constants from brave_adventurer_core,
and defines papyrus-specific sprite dimensions for TOML pixel art.
"""

from __future__ import annotations

from pathlib import Path

# Re-export all shared constants from brave_adventurer_core.
# Physics, camera, layers, parallax, scoring, terrain colors, HUD colors.
from brave_adventurer_core.constants import (
    ANIMATION_SPEED,
    CAMERA_LEAD,
    COLLECTIBLE_SCORE_BONUS,
    DARK_SAND,
    DISTANCE_SCORE_DIVISOR,
    FALLING_VELOCITY_THRESHOLD,
    GRAVITY,
    GROUND_HEIGHT,
    GROUND_Y,
    HUD_SHADOW_COLOR,
    HUD_TEXT_COLOR,
    JUMP_VELOCITY,
    JUMPING_VELOCITY_THRESHOLD,
    LAYER_COLLECTIBLES,
    LAYER_ENEMIES,
    LAYER_FAR_BACKGROUND,
    LAYER_MID_BACKGROUND,
    LAYER_NEAR_BACKGROUND,
    LAYER_PLAYER,
    LAYER_SKY,
    LAYER_TERRAIN,
    MAX_FALL_SPEED,
    MOVING_VELOCITY_THRESHOLD,
    PARALLAX_FAR,
    PARALLAX_MID,
    PARALLAX_NEAR,
    PARALLAX_SKY,
    PIT_DEATH_THRESHOLD,
    PIT_EDGE_COLOR,
    PIT_FLOOR_COLOR,
    PIT_WALL_COLOR,
    PIT_WALL_HIGHLIGHT,
    PIT_WALL_SHADOW,
    PLAYER_ACCELERATION,
    PLAYER_DECELERATION,
    PLAYER_RUN_SPEED,
    RESPAWN_OFFSET,
    SAND_COLOR,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    SKY_COLOR,
    STARTING_LIVES,
    STONE_COLOR,
    STONE_MORTAR,
    STONE_WALL_WIDTH,
)

__all__ = [
    'ANIMATION_SPEED',
    'CAMERA_LEAD',
    'COLLECTIBLE_SCORE_BONUS',
    'DARK_SAND',
    'DISTANCE_SCORE_DIVISOR',
    'FALLING_VELOCITY_THRESHOLD',
    'GRAVITY',
    'GROUND_HEIGHT',
    'GROUND_Y',
    'HUD_SHADOW_COLOR',
    'HUD_TEXT_COLOR',
    'JUMPING_VELOCITY_THRESHOLD',
    'JUMP_VELOCITY',
    'LAYER_COLLECTIBLES',
    'LAYER_ENEMIES',
    'LAYER_FAR_BACKGROUND',
    'LAYER_MID_BACKGROUND',
    'LAYER_NEAR_BACKGROUND',
    'LAYER_PLAYER',
    'LAYER_SKY',
    'LAYER_TERRAIN',
    'MAGENTA_KEY',
    'MAX_FALL_SPEED',
    'MOVING_VELOCITY_THRESHOLD',
    'PAPYRUS_COBRA_HEIGHT',
    'PAPYRUS_PLAYER_HEIGHT',
    'PAPYRUS_SCARAB_HEIGHT',
    'PAPYRUS_SCORPION_HEIGHT',
    'PARALLAX_FAR',
    'PARALLAX_MID',
    'PARALLAX_NEAR',
    'PARALLAX_SKY',
    'PIT_DEATH_THRESHOLD',
    'PIT_EDGE_COLOR',
    'PIT_FLOOR_COLOR',
    'PIT_WALL_COLOR',
    'PIT_WALL_HIGHLIGHT',
    'PIT_WALL_SHADOW',
    'PLAYER_ACCELERATION',
    'PLAYER_DECELERATION',
    'PLAYER_RUN_SPEED',
    'RESPAWN_OFFSET',
    'SAND_COLOR',
    'SCREEN_HEIGHT',
    'SCREEN_WIDTH',
    'SKY_COLOR',
    'SPRITES_DIR',
    'SPRITE_SCALE',
    'STARTING_LIVES',
    'STONE_COLOR',
    'STONE_MORTAR',
    'STONE_WALL_WIDTH',
]

# Display scale factor: the TOML sprites are drawn 1:1. Until the 2026-11-23 rework to 8-bit+ at
# double resolution this was 2, with sprites drawn at half their present size (player 20x28,
# cobra 12x16, scarab 10x8, scorpion 14x10, gold scarab 10x10) and scaled up 2x at runtime. The
# sprites are now drawn at twice that, so each is the same size on screen at scale 1; every
# on-screen size, position, foot line and hitbox is unchanged.
SPRITE_SCALE = 1

# Magenta transparency key
MAGENTA_KEY = (255, 0, 255)

# Papyrus sprite heights (native TOML size * SPRITE_SCALE) place feet on the ground and walls.
# The native sizes below are the 2026-11-23 double-resolution ones (see SPRITE_SCALE), so the
# heights equal the old 27/16/8/10-row heights times the old scale of 2.
# (game.py); the engine culls world sprites by their rects, so no widths are needed.
# Horizontal terrain contact and sprite-vs-sprite hits use each sprite's collision rect: the
# TOML [hitbox] sections, scaled by AnimatedSprite.scale.
# Player native image: 40x56. Visible feet end at row 54 in the tallest frames (idle),
# row 50 in falling and rows 48-50 in running and jumping. The player sets
# frame_anchor = FrameAnchor.BOTTOM: each frame is drawn lower so its feet sit on the
# 54-row foot line, which is what the player stands on.
PAPYRUS_PLAYER_HEIGHT = 54 * SPRITE_SCALE
PAPYRUS_COBRA_HEIGHT = 32 * SPRITE_SCALE
PAPYRUS_SCARAB_HEIGHT = 16 * SPRITE_SCALE
PAPYRUS_SCORPION_HEIGHT = 20 * SPRITE_SCALE

# Path to TOML sprite files
SPRITES_DIR = Path(__file__).parent / 'sprites'
