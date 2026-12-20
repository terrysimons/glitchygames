"""Test the Mascot demo (the mascot_demo package): real pygame, the real display, real sprites.

One of the Lucid Circuit owls (OWL_NAMES, in Tab's order) is on screen. Arrow keys or WASD move
it in eight directions, as does the numeric keypad with one key per direction (it walks, or flies
with Space; Space alone hovers; it idles facing where it last went), the keys 1 to 9 and 0 play
the ten emotes, and Tab moves to the next owl. The expectations here are written from that spec: the
compass table, the emote order and the owls' order are spelled out, never read from the demo.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import math
import sys
import tomllib
from typing import TYPE_CHECKING

import pygame
import pytest

import mascot_demo
from glitchygames.checks import required
from glitchygames.display_mode import set_display_mode
from glitchygames.engine import GameEngine
from glitchygames.engine_context import current_context
from glitchygames.fonts.font_manager import FONT_OPTIONS_SLOT, FontManager, bundled_font
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.screen_fit import FitScreen
from glitchygames.sprites import AnimatedSprite
from glitchygames.testing.full_repaint import differing_area, full_repaint
from glitchygames.testing.keys import QWERTY_SCANCODES
from mascot_demo.forest import ForestPieceSprite
from mascot_demo.lamps import ForestLamp
from tests.demo_runs import engine_run_environment, run_demo_main, serve_fixed_frame_time
from tests.display_canvas import show_canvas_on_new_display
from tests.running_game_support import GameStart, key_event, running_game, running_game_from

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockerFixture

    from tests.running_game_support import RunningGame

# The demo's own default window (Game.DEFAULT_RESOLUTION), and the smaller one a player can ask for
# with --resolution 800x480
# The demo's default window where SDL has no desktop (the dummy driver: the fit of the reference
# 1920x1080 desktop), which is also what it fits on the owner's 1728x1117-point screen
DEMO_DISPLAY_SIZE = (1728, 972)
SMALL_DISPLAY_SIZE = (800, 480)
FRAME_SECONDS = 0.1
# Windows at exactly 1x, 3x and 6x the forest's 320 by 180 native pixels (one scale step per 160
# pixels of window height): a distance in native pixels is the same fraction of each
SCALE_STEP_WINDOWS = ((320, 180), (960, 540), (1920, 1080))
# The owl's speeds in the 1920 by 1080 window (6x), screen pixels per second, as they were before
# speeds were given in native pixels: every scale moves the owl by the same share of the window
SIX_TIMES_WALK_SPEED = 140
SIX_TIMES_FLY_SPEED = 260
# Flying diagonally from one edge of the 1728 by 972 window to the other takes under 200 frames
EDGE_TO_EDGE_FRAMES = 200
# Playing an animation out steps finer than any frame's duration, so none is skipped over
PLAYBACK_STEP_SECONDS = 0.02
# The screen's y axis points down: south faces the viewer. (right, down) -> the animation suffix
COMPASS = {
    (0, 1): 's',
    (1, 1): 'se',
    (1, 0): 'e',
    (1, -1): 'ne',
    (0, -1): 'n',
    (-1, -1): 'nw',
    (-1, 0): 'w',
    (-1, 1): 'sw',
}
# Two ways to hold each direction: the arrow keys, and WASD
KEY_FAMILIES = {
    'arrows': {
        'left': pygame.KSCAN_LEFT,
        'right': pygame.KSCAN_RIGHT,
        'up': pygame.KSCAN_UP,
        'down': pygame.KSCAN_DOWN,
    },
    'wasd': {
        'left': pygame.KSCAN_A,
        'right': pygame.KSCAN_D,
        'up': pygame.KSCAN_W,
        'down': pygame.KSCAN_S,
    },
}
# The numeric keypad, one key per direction, laid out as a compass (7 8 9 / 4 6 / 1 2 3)
KEYPAD_COMPASS = (
    (pygame.KSCAN_KP_7, 'nw'),
    (pygame.KSCAN_KP_8, 'n'),
    (pygame.KSCAN_KP_9, 'ne'),
    (pygame.KSCAN_KP_4, 'w'),
    (pygame.KSCAN_KP_6, 'e'),
    (pygame.KSCAN_KP_1, 'sw'),
    (pygame.KSCAN_KP_2, 's'),
    (pygame.KSCAN_KP_3, 'se'),
)
# The keys 1 to 9 and then 0, with the emote each plays
EMOTE_KEYS = (
    (pygame.KSCAN_1, 'emote_happy'),
    (pygame.KSCAN_2, 'emote_laugh'),
    (pygame.KSCAN_3, 'emote_love'),
    (pygame.KSCAN_4, 'emote_surprised'),
    (pygame.KSCAN_5, 'emote_confused'),
    (pygame.KSCAN_6, 'emote_sad'),
    (pygame.KSCAN_7, 'emote_angry'),
    (pygame.KSCAN_8, 'emote_sleepy'),
    (pygame.KSCAN_9, 'emote_thinking'),
    (pygame.KSCAN_0, 'emote_idea'),
)
# The screen behind the owl
GUNMETAL_BLUE = (38, 54, 80)
OWL_NAMES = (
    'Nixie',
    'Grimwire',
    'Triode',
    'Ohm',
    'Hertz',
    'Kelvin',
    'Henry',
    'Watt',
    'Farad',
    'Joule',
    'Diode',
    'Relay',
    'Fuse',
    'Patch',
    'Hex',
    'Qubit',
    'Ferro',
    'Byte',
    'Retort',
    'Argent',
    'Athanor',
    'Augur',
    'Nyx',
    'Cantrip',
    'Wyrd',
    'Cinder',
    'Bramble',
    'Tempest',
    'Lich',
    'Strix',
    'Glamour',
    'Púca',
    'Ogham',
)


@pytest.fixture
def engine_run(mocker: MockerFixture) -> Generator[None]:
    """Let the test start a real engine (see demo_runs.engine_run_environment).

    Yields:
        None, while the environment is in place.

    """
    yield from engine_run_environment(mocker)


@pytest.fixture
def scene() -> mascot_demo.Game:
    """Return the demo's scene on its default 1728 by 972 window, with nothing held.

    Returns:
        The scene.

    """
    set_display_mode(size=DEMO_DISPLAY_SIZE)
    hold()
    return mascot_demo.Game(options={})


@pytest.fixture
def small_scene() -> mascot_demo.Game:
    """Return the demo's scene on an explicit 800 by 480 window, with nothing held.

    Returns:
        The scene.

    """
    set_display_mode(size=SMALL_DISPLAY_SIZE)
    hold()
    return mascot_demo.Game(options={})


@pytest.fixture(params=[DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE], ids=['1728x972', '800x480'])
def scene_on_any_window(request: pytest.FixtureRequest) -> mascot_demo.Game:
    """Return the demo's scene on its default window and on the smaller one, nothing held.

    Returns:
        The scene.

    """
    set_display_mode(size=request.param)
    hold()
    return mascot_demo.Game(options={})


@pytest.fixture
def scene_with_given_groups() -> tuple[pygame.sprite.LayeredDirty, mascot_demo.Game]:
    """Return a sprite group and a scene made with it.

    Returns:
        The group and the scene.

    """
    set_display_mode(size=DEMO_DISPLAY_SIZE)
    hold()
    group = pygame.sprite.LayeredDirty()
    return group, mascot_demo.Game(options={}, groups=group)


def hold(*scancodes: int, fly: bool = False, shift: bool = False) -> None:
    """Make the frame's polled input hold exactly these keys (plus Space or Shift, when asked)."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset((*scancodes, *([pygame.KSCAN_SPACE] if fly else []))),
            modifiers=pygame.KMOD_LSHIFT if shift else 0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        )
    )


# The key at each physical position on a US QWERTY keyboard: a posted key event names both, as
# SDL's do (the demo reads only the position)
KEY_AT_SCANCODE = {scancode: key for key, scancode in QWERTY_SCANCODES.items()}


@contextlib.contextmanager
def running_demo(size: tuple[int, int]) -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo in the engine's frame harness on a window of this size, nothing held.

    The size is asked for as a player asks (``--resolution``), and the window is checked to be
    that size before the test starts: a case named for one window must never run on another. A
    frame takes no game time unless the test runs it with ``run_frame_taking``, so a key's own
    frame moves and plays nothing.

    Yields:
        The running game and the demo's scene.

    """
    width, height = size
    start = GameStart(extra_arguments=('--resolution', f'{width}x{height}'))
    with running_game_from(scene_class=mascot_demo.Game, start=start) as (game, scene):
        assert (scene.screen_width, scene.screen_height) == size
        yield game, scene


@pytest.fixture
def running() -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo on its default 1728 by 972 window, with nothing held.

    Yields:
        The running game and the demo's scene.

    """
    with running_demo(DEMO_DISPLAY_SIZE) as demo:
        yield demo


@pytest.fixture(params=[DEMO_DISPLAY_SIZE, SMALL_DISPLAY_SIZE], ids=['1728x972', '800x480'])
def running_on_any_window(
    request: pytest.FixtureRequest,
) -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo on its default window and on the smaller one, nothing held.

    Yields:
        The running game and the demo's scene.

    """
    with running_demo(request.param) as demo:
        yield demo


def press(game: RunningGame, scancode: int, *, shift: bool = False) -> None:
    """Press the key at a physical position (with Shift held, when asked), then run a frame."""
    game.key_down_with(KEY_AT_SCANCODE[scancode], modifiers=pygame.KMOD_LSHIFT if shift else 0)


def release(game: RunningGame, scancode: int, *, shift: bool = False) -> None:
    """Release the key at a physical position (with Shift held, when asked), then run a frame."""
    game.key_up_with(KEY_AT_SCANCODE[scancode], modifiers=pygame.KMOD_LSHIFT if shift else 0)


def hold_down(game: RunningGame, *scancodes: int, fly: bool = False) -> None:
    """Hold exactly these keys (plus Space, when asked): release the rest, press the new ones.

    In one frame that takes no game time. A frame's logic runs before its input, so the next
    frame's logic is the first that sees the keys held, as a player's would.
    """
    posted = required(game.posted_input, what="the running game's posted input")
    wanted = {*scancodes, *([pygame.KSCAN_SPACE] if fly else [])}
    held = set(posted.held_scancodes)
    game.run_frame(
        *(
            key_event(event_type=pygame.KEYUP, key=KEY_AT_SCANCODE[scancode])
            for scancode in sorted(held - wanted)
        ),
        *(
            key_event(event_type=pygame.KEYDOWN, key=KEY_AT_SCANCODE[scancode])
            for scancode in sorted(wanted - held)
        ),
    )


def release_once_it_plays(game: RunningGame, scene: mascot_demo.Game, scancode: int) -> None:
    """Hold an emote's key until its emote is past its first frame, then release it: no change.

    Released on the emote's first frame, a release that played the emote again would restart
    it where it already is, and no check could see it; held until the emote has moved on, such a
    restart would put it back on frame 0. The key is held for at most five frames.
    """
    emote = scene.active_owl.current_animation
    for _ in range(5):
        if scene.active_owl.current_frame > 0:
            break
        game.run_frame_taking(FRAME_SECONDS)
    playing_frame = scene.active_owl.current_frame
    assert playing_frame > 0
    assert scene.active_owl.current_animation == emote

    release(game, scancode)

    assert scene.active_owl.current_animation == emote
    assert scene.active_owl.current_frame == playing_frame


def owls_in_the_scene(scene: mascot_demo.Game) -> list[AnimatedSprite]:
    """Return the owl sprites in the scene's group: its animated sprites but the forest's.

    The forest's are its pieces and its lamps.

    Returns:
        The owls.

    """
    return [
        sprite
        for sprite in scene.all_sprites
        if isinstance(sprite, AnimatedSprite)
        and not isinstance(sprite, (ForestPieceSprite, ForestLamp))
    ]


def frame(scene: mascot_demo.Game, *, seconds: float = FRAME_SECONDS) -> None:
    """Run one frame's logic and sprite update, as the scene manager does."""
    scene.dt_tick(seconds)
    scene.update()


def play_out_the_animation(game: RunningGame, scene: mascot_demo.Game) -> float:
    """Run frames, nothing held, until the owl is no longer on an emote.

    Returns:
        The seconds it took, which the emote's own length must not exceed by more than slack.

    """
    total = scene.active_owl.current_animation_total_duration
    limit = math.ceil(total / PLAYBACK_STEP_SECONDS) * 2 + 5
    for frames_run in range(1, limit + 1):
        game.run_frame_taking(PLAYBACK_STEP_SECONDS)
        if not scene.active_owl.current_animation.startswith('emote_'):
            return frames_run * PLAYBACK_STEP_SECONDS
    return limit * PLAYBACK_STEP_SECONDS


def held_keys(family: str, *, left: bool, right: bool, up: bool, down: bool) -> tuple[int, ...]:
    """Return the scancodes of the directions asked for, in one key family.

    Returns:
        The scancodes.

    """
    keys = KEY_FAMILIES[family]
    wanted = {'left': left, 'right': right, 'up': up, 'down': down}
    return tuple(keys[direction] for direction, asked in wanted.items() if asked)


def test_the_demo_offers_every_owl_in_order_by_the_name_in_its_file(
    scene: mascot_demo.Game,
) -> None:
    """Tab's order is OWL_NAMES, and each name shown is the one its sprite file gives itself."""
    shown = []
    for _ in OWL_NAMES:
        shown.append((scene.active_owl.name, scene.name_line.text))
        scene.switch_owl(step=1)
    assert shown == [(name, name) for name in OWL_NAMES]


def test_only_nixie_is_loaded_and_shown_at_the_start(scene: mascot_demo.Game) -> None:
    """One owl sprite is in the scene, Nixie, standing and facing the viewer."""
    assert owls_in_the_scene(scene) == [scene.active_owl]
    assert scene.active_owl.name == 'Nixie'
    assert scene.active_owl.visible
    assert scene.active_owl.current_animation == 'idle_s'
    assert scene.name_line.text == 'Nixie'


def test_the_owl_is_drawn_at_a_whole_scale_that_fits_the_window(scene: mascot_demo.Game) -> None:
    """On the default window the owl is drawn 6 times as big (a 192-pixel figure), whole on screen.

    972 high is 6 steps of 160 pixels: the figure is 192 of the window's 972 pixels, about a
    fifth of its height.

    Nixie's frame is 40 by 46 pixels (its figure's 32-pixel square at the center, and room for
    everything it draws around it), so 240 by 276 on screen.
    """
    assert scene.active_owl.scale == scene.owl_scale == 6
    assert scene.figure_size == 192
    owl_rect = scene.active_owl.rect
    assert owl_rect.size == (240, 276)
    assert pygame.Rect(0, 0, *DEMO_DISPLAY_SIZE).contains(owl_rect)


def test_the_legend_lists_every_control(scene: mascot_demo.Game) -> None:
    """The legend names the movement keys, Space, Tab, Shift+Tab, F, L, Esc and every emote."""
    text = ' '.join(line.text for line in scene.legend_lines)
    for expected in (
        'Arrows',
        'WASD',
        'keypad',
        'Space',
        'Tab',
        'Shift+Tab',
        'F: floor',
        'L: lighting',
        'Esc',
    ):
        assert expected in text
    for emote in ('happy', 'laugh', 'love', 'surprised', 'confused', 'sad'):
        assert emote in text
    for emote in ('angry', 'sleepy', 'thinking', 'idea'):
        assert emote in text
    assert all(line in scene.all_sprites for line in scene.legend_lines)


@pytest.mark.parametrize('family', sorted(KEY_FAMILIES))
@pytest.mark.parametrize(
    'asked',
    list(itertools.product([False, True], repeat=4)),
    ids=lambda asked: (
        '-'.join(
            name
            for name, wanted in zip(('left', 'right', 'up', 'down'), asked, strict=True)
            if wanted
        )
        or 'none'
    ),
)
def test_every_direction_key_combination_walks_the_right_way(
    scene: mascot_demo.Game, family: str, asked: tuple[bool, bool, bool, bool]
) -> None:
    """Held keys give walk_<suffix> by the compass; opposing keys cancel; none leaves it idle."""
    left, right, up, down = asked
    horizontal = int(right) - int(left)
    vertical = int(down) - int(up)

    hold(*held_keys(family, left=left, right=right, up=up, down=down))
    frame(scene)

    if (horizontal, vertical) == (0, 0):
        assert scene.active_owl.current_animation == 'idle_s'
    else:
        assert scene.active_owl.current_animation == f'walk_{COMPASS[horizontal, vertical]}'


def test_arrows_and_wasd_can_be_mixed(scene: mascot_demo.Game) -> None:
    """Up on the arrows and D on WASD together walk north-east."""
    hold(pygame.KSCAN_UP, pygame.KSCAN_D)

    frame(scene)

    assert scene.active_owl.current_animation == 'walk_ne'


@pytest.mark.parametrize(('scancode', 'suffix'), KEYPAD_COMPASS, ids=[s for _, s in KEYPAD_COMPASS])
def test_each_keypad_key_alone_walks_its_compass_direction(
    scene: mascot_demo.Game, scancode: int, suffix: str
) -> None:
    """One keypad key walks its way: 7 9 1 3 are the diagonals nw ne sw se, 8 4 6 2 are n w e s."""
    hold(scancode)

    frame(scene)

    assert scene.active_owl.current_animation == f'walk_{suffix}'


@pytest.mark.parametrize(('scancode', 'suffix'), KEYPAD_COMPASS, ids=[s for _, s in KEYPAD_COMPASS])
def test_each_keypad_key_with_space_flies_its_compass_direction(
    scene: mascot_demo.Game, scancode: int, suffix: str
) -> None:
    """Space with one keypad key flies that way, diagonals included."""
    hold(scancode, fly=True)

    frame(scene)

    assert scene.active_owl.current_animation == f'fly_{suffix}'


def test_a_keypad_diagonal_moves_the_owl_both_ways_at_once(scene: mascot_demo.Game) -> None:
    """Keypad 9 (north-east) moves the owl right and up, as Up and Right held together do."""
    start = scene.active_owl.rect.center

    hold(pygame.KSCAN_KP_9)
    frame(scene)

    moved_x, moved_y = scene.active_owl.rect.center
    assert moved_x > start[0]
    assert moved_y < start[1]


@pytest.mark.parametrize('owl_index', range(len(OWL_NAMES)), ids=OWL_NAMES)
def test_every_owl_has_idle_walk_and_fly_in_all_eight_directions(
    scene: mascot_demo.Game, owl_index: int
) -> None:
    """Each owl has idle_, walk_ and fly_ for s se e ne n nw w sw: 24 looping animations."""
    scene.switch_owl(step=owl_index)
    owl = scene.active_owl
    assert owl.name == OWL_NAMES[owl_index]
    for pose in ('idle', 'walk', 'fly'):
        for suffix in COMPASS.values():
            owl.play(f'{pose}_{suffix}')
            assert owl.current_animation == f'{pose}_{suffix}'
            assert owl.frame_count >= 2


@pytest.mark.parametrize(('direction', 'suffix'), [(vector, COMPASS[vector]) for vector in COMPASS])
def test_holding_space_while_moving_flies_instead_of_walking(
    scene: mascot_demo.Game, direction: tuple[int, int], suffix: str
) -> None:
    """Space with any of the eight directions plays fly_<suffix>."""
    keys = KEY_FAMILIES['wasd']
    horizontal, vertical = direction
    held = [
        *([keys['right']] if horizontal > 0 else []),
        *([keys['left']] if horizontal < 0 else []),
        *([keys['down']] if vertical > 0 else []),
        *([keys['up']] if vertical < 0 else []),
    ]

    hold(*held, fly=True)
    frame(scene)

    assert scene.active_owl.current_animation == f'fly_{suffix}'


def test_space_alone_hovers_in_place_facing_the_last_direction(scene: mascot_demo.Game) -> None:
    """Space with no direction key held plays fly_<facing> where the owl is, without moving."""
    hold(pygame.KSCAN_LEFT)
    frame(scene)
    position = (scene.position_x, scene.position_y)

    hold(fly=True)
    for _ in range(3):
        frame(scene)

    assert scene.active_owl.current_animation == 'fly_w'
    assert scene.active_owl.is_playing
    assert (scene.position_x, scene.position_y) == position


def test_letting_go_of_space_lands_the_hovering_owl(scene: mascot_demo.Game) -> None:
    """Released, a hovering owl idles facing the same way."""
    hold(fly=True)
    frame(scene)
    assert scene.active_owl.current_animation == 'fly_s'

    hold()
    frame(scene)

    assert scene.active_owl.current_animation == 'idle_s'


def test_shift_does_not_fly(scene: mascot_demo.Game) -> None:
    """Shift is not the fly key: with a direction it walks, alone it stays idle."""
    hold(shift=True)
    frame(scene)
    assert scene.active_owl.current_animation == 'idle_s'

    hold(pygame.KSCAN_RIGHT, shift=True)
    frame(scene)
    assert scene.active_owl.current_animation == 'walk_e'


@pytest.mark.parametrize(('direction', 'suffix'), [(vector, COMPASS[vector]) for vector in COMPASS])
def test_stopping_idles_facing_the_last_direction(
    scene: mascot_demo.Game, direction: tuple[int, int], suffix: str
) -> None:
    """After walking or flying a way, letting go plays idle_<that way>, and it stays there."""
    keys = KEY_FAMILIES['arrows']
    horizontal, vertical = direction
    held = [
        *([keys['right']] if horizontal > 0 else []),
        *([keys['left']] if horizontal < 0 else []),
        *([keys['down']] if vertical > 0 else []),
        *([keys['up']] if vertical < 0 else []),
    ]
    hold(*held, fly=True)
    frame(scene)
    assert scene.active_owl.current_animation == f'fly_{suffix}'

    hold()
    for _ in range(3):
        frame(scene)

    assert scene.active_owl.current_animation == f'idle_{suffix}'


def test_a_held_key_does_not_restart_its_animation_every_frame(scene: mascot_demo.Game) -> None:
    """The walk animation runs on: its frame advances while the key stays held."""
    hold(pygame.KSCAN_RIGHT)

    frames_seen = set()
    for _ in range(30):
        frame(scene)
        frames_seen.add(scene.active_owl.current_frame)

    assert len(frames_seen) > 1
    assert scene.active_owl.current_animation == 'walk_e'


def test_walking_moves_the_owl_by_speed_times_dt(scene: mascot_demo.Game) -> None:
    """Moving right for a frame changes x by the walking speed times dt, and not y."""
    start = (scene.position_x, scene.position_y)
    hold(pygame.KSCAN_RIGHT)

    frame(scene, seconds=0.1)

    assert scene.position_x - start[0] == pytest.approx(
        SIX_TIMES_WALK_SPEED / 6 * scene.owl_scale * 0.1
    )
    assert scene.position_y == start[1]
    assert scene.active_owl.rect.centerx == round(scene.position_x)


def test_a_diagonal_is_as_fast_as_a_straight_line(scene: mascot_demo.Game) -> None:
    """Moving down-right covers the same distance in a frame as moving right."""
    start = (scene.position_x, scene.position_y)
    hold(pygame.KSCAN_RIGHT, pygame.KSCAN_DOWN)

    frame(scene, seconds=0.1)

    travelled = math.hypot(scene.position_x - start[0], scene.position_y - start[1])
    assert travelled == pytest.approx(SIX_TIMES_WALK_SPEED / 6 * scene.owl_scale * 0.1)


def scene_on_window(size: tuple[int, int]) -> mascot_demo.Game:
    """Return the demo's scene on a new window of that size (the canvas shown), nothing held.

    Returns:
        The scene.

    """
    show_canvas_on_new_display(size=size)
    hold()
    return mascot_demo.Game(options={})


@pytest.mark.parametrize(
    ('fly', 'six_times_speed'),
    [(False, SIX_TIMES_WALK_SPEED), (True, SIX_TIMES_FLY_SPEED)],
    ids=['walking', 'flying'],
)
def test_the_owl_crosses_the_same_share_of_the_window_at_every_scale(
    *, fly: bool, six_times_speed: int
) -> None:
    """In the same served time the owl crosses the same fraction of the window's width.

    At 1x, 3x and 6x: speeds are native pixels per second times the owl's scale, so the owl
    moves as fast relative to itself, the forest and the window at 1x as at 6x (before, a speed
    in screen pixels made it 6 times faster at 1x than at 6x).
    """
    shares = []
    for size in SCALE_STEP_WINDOWS:
        scene = scene_on_window(size)
        start_x = scene.position_x
        hold(pygame.KSCAN_RIGHT, fly=fly)
        for _ in range(10):
            frame(scene, seconds=0.1)
        shares.append((scene.position_x - start_x) / scene.screen_width)

    # One second at 6x covers the speed's pixels of 1920; every scale covers the same share
    assert shares == pytest.approx([six_times_speed / 1920] * len(SCALE_STEP_WINDOWS))


def test_the_help_text_margin_is_the_same_share_of_the_window_at_every_scale() -> None:
    """The legend's offset from the corner and its line spacing are the same share of the window.

    At 1x, 3x and 6x, measured on the legend as drawn: its first line's left and top, and the
    space between its first two lines beyond the font's line height.
    """
    measured = []
    for size in SCALE_STEP_WINDOWS:
        scene = scene_on_window(size)
        first_line, second_line = scene.legend_lines[:2]
        spacing = second_line.rect.top - first_line.rect.top - scene.font.get_linesize()
        width, height = size
        measured.append((
            first_line.rect.left / width,
            first_line.rect.top / height,
            spacing / height,
        ))

    assert all(margins == pytest.approx(measured[0]) for margins in measured)
    assert all(share > 0 for share in measured[0])


def test_flying_is_faster_than_walking(scene: mascot_demo.Game) -> None:
    """The same frame moves the owl further with Space held."""
    start_x = scene.position_x
    hold(pygame.KSCAN_RIGHT)
    frame(scene)
    walked = scene.position_x - start_x

    start_x = scene.position_x
    hold(pygame.KSCAN_RIGHT, fly=True)
    frame(scene)
    flown = scene.position_x - start_x

    assert flown > walked > 0


def test_the_owl_stops_at_the_edges_of_the_window(scene_on_any_window: mascot_demo.Game) -> None:
    """Held toward each edge for long enough, the whole owl (and its name) stays on screen."""
    scene = scene_on_any_window
    window = pygame.Rect(0, 0, scene.screen_width, scene.screen_height)
    for keys in (
        (pygame.KSCAN_LEFT, pygame.KSCAN_UP),
        (pygame.KSCAN_RIGHT, pygame.KSCAN_DOWN),
    ):
        hold(*keys, fly=True)
        for _ in range(EDGE_TO_EDGE_FRAMES):
            frame(scene)
        assert window.contains(scene.active_owl.rect)
        assert window.contains(scene.name_line.rect)


@pytest.mark.draws_frames
@pytest.mark.parametrize(('scancode', 'emote'), EMOTE_KEYS)
def test_each_number_key_plays_its_emote_facing_the_viewer(
    running: tuple[RunningGame, mascot_demo.Game], scancode: int, emote: str
) -> None:
    """Keys 1 to 9 and 0 play the ten emotes in order, whichever way the owl was facing.

    The press plays it; its release changes nothing.
    """
    game, scene = running
    hold_down(game, pygame.KSCAN_LEFT)
    game.run_frame_taking(FRAME_SECONDS)
    hold_down(game)

    press(game, scancode)

    assert scene.active_owl.current_animation == emote
    assert scene.active_owl.current_frame == 0
    assert scene.active_owl.is_playing
    release_once_it_plays(game, scene, scancode)


@pytest.mark.draws_frames
@pytest.mark.parametrize(('scancode', 'emote'), EMOTE_KEYS)
def test_an_emote_plays_once_then_the_owl_idles_facing_where_it_was(
    running: tuple[RunningGame, mascot_demo.Game], scancode: int, emote: str
) -> None:
    """After one run of the frames the owl is back on idle_<facing>, not stuck on the emote."""
    game, scene = running
    hold_down(game, pygame.KSCAN_UP, pygame.KSCAN_LEFT)
    game.run_frame_taking(FRAME_SECONDS)
    hold_down(game)
    press(game, scancode)
    assert scene.active_owl.current_animation == emote
    release(game, scancode)
    assert scene.active_owl.current_animation == emote

    total = scene.active_owl.current_animation_total_duration
    seconds = play_out_the_animation(game, scene)

    assert scene.active_owl.current_animation == 'idle_nw'
    assert scene.active_owl.is_playing
    # It played its whole length once (not cut short, not looped on): the sum of its frames'
    # durations, plus at most one step of float slack per frame
    frame_count = len(scene.active_owl.animations[emote])
    assert total - PLAYBACK_STEP_SECONDS <= seconds
    assert seconds <= total + (frame_count + 1) * PLAYBACK_STEP_SECONDS


@pytest.mark.draws_frames
def test_an_emote_key_pressed_again_restarts_the_emote(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """Pressing the emote's key while it plays starts it over from its first frame.

    Its release changes nothing, the first time or the second.
    """
    game, scene = running
    press(game, pygame.KSCAN_1)
    release_once_it_plays(game, scene, pygame.KSCAN_1)
    assert scene.active_owl.current_frame > 0

    press(game, pygame.KSCAN_1)

    assert scene.active_owl.current_animation == 'emote_happy'
    assert scene.active_owl.current_frame == 0
    release_once_it_plays(game, scene, pygame.KSCAN_1)


@pytest.mark.draws_frames
def test_a_new_emote_replaces_the_one_playing(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """A different emote key switches straight to that emote; its release changes nothing."""
    game, scene = running
    press(game, pygame.KSCAN_1)
    release_once_it_plays(game, scene, pygame.KSCAN_1)
    assert scene.active_owl.current_animation == 'emote_happy'

    press(game, pygame.KSCAN_2)

    assert scene.active_owl.current_animation == 'emote_laugh'
    assert scene.active_owl.current_frame == 0
    release_once_it_plays(game, scene, pygame.KSCAN_2)


@pytest.mark.draws_frames
def test_moving_cancels_an_emote(running: tuple[RunningGame, mascot_demo.Game]) -> None:
    """A direction key held while an emote plays turns it into a walk."""
    game, scene = running
    press(game, pygame.KSCAN_4)
    release_once_it_plays(game, scene, pygame.KSCAN_4)
    assert scene.active_owl.current_animation == 'emote_surprised'

    hold_down(game, pygame.KSCAN_D)
    game.run_frame_taking(FRAME_SECONDS)

    assert scene.active_owl.current_animation == 'walk_e'


@pytest.mark.draws_frames
def test_an_emote_key_pressed_while_a_direction_is_held_does_nothing(
    running: tuple[RunningGame, mascot_demo.Game], mocker: MockerFixture
) -> None:
    """With a direction key held the owl keeps walking: no one-frame emote flicker.

    The key reaches the scene (its handler is called once), so nothing is what it did.
    """
    game, scene = running
    hold_down(game, pygame.KSCAN_S)
    game.run_frame_taking(FRAME_SECONDS)
    assert scene.active_owl.current_animation == 'walk_s'
    key_handler = mocker.spy(scene, 'on_key_down_event')

    hold_down(game, pygame.KSCAN_S, pygame.KSCAN_5)

    assert key_handler.call_count == 1
    assert key_handler.call_args.args[0].scancode == pygame.KSCAN_5
    assert scene.active_owl.current_animation == 'walk_s'
    game.run_frame_taking(FRAME_SECONDS)
    assert scene.active_owl.current_animation == 'walk_s'


@pytest.mark.draws_frames
def test_an_emote_key_pressed_while_hovering_does_nothing(
    running: tuple[RunningGame, mascot_demo.Game], mocker: MockerFixture
) -> None:
    """With Space held the owl keeps hovering: no one-frame emote flicker.

    The key reaches the scene (its handler is called once), so nothing is what it did.
    """
    game, scene = running
    hold_down(game, fly=True)
    game.run_frame_taking(FRAME_SECONDS)
    assert scene.active_owl.current_animation == 'fly_s'
    key_handler = mocker.spy(scene, 'on_key_down_event')

    hold_down(game, pygame.KSCAN_5, fly=True)

    assert key_handler.call_count == 1
    assert key_handler.call_args.args[0].scancode == pygame.KSCAN_5
    assert scene.active_owl.current_animation == 'fly_s'
    game.run_frame_taking(FRAME_SECONDS)
    assert scene.active_owl.current_animation == 'fly_s'


@pytest.mark.draws_frames
def test_space_cancels_an_emote(running: tuple[RunningGame, mascot_demo.Game]) -> None:
    """Pressing Space mid-emote takes off: the owl hovers instead of finishing the emote."""
    game, scene = running
    press(game, pygame.KSCAN_1)
    release_once_it_plays(game, scene, pygame.KSCAN_1)
    assert scene.active_owl.current_animation == 'emote_happy'

    hold_down(game, fly=True)
    game.run_frame_taking(FRAME_SECONDS)

    assert scene.active_owl.current_animation == 'fly_s'


@pytest.mark.draws_frames
def test_tab_cycles_through_every_owl_and_back_to_the_first(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """Each Tab shows the next owl and its name, alone; after the last, Nixie comes back.

    The press switches; its release changes nothing.
    """
    game, scene = running
    for expected_index in [*range(1, len(OWL_NAMES)), 0]:
        press(game, pygame.KSCAN_TAB)

        assert scene.active_owl.name == OWL_NAMES[expected_index]
        assert owls_in_the_scene(scene) == [scene.active_owl]
        assert scene.name_line.text == OWL_NAMES[expected_index]
        release(game, pygame.KSCAN_TAB)
        assert scene.active_owl.name == OWL_NAMES[expected_index]


@pytest.mark.draws_frames
def test_every_owl_figure_lands_in_the_same_place(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """Owls' frames differ in size, but each figure is at its frame's center: nothing jumps.

    Every owl's frame is centered on the same point, at a whole pixel (its sides are even), so
    each figure's 32-pixel square, and its feet in it, land where every other owl's does; the
    name stays on the same line below the figure.
    """
    game, scene = running
    center = scene.active_owl.rect.center
    name_top = scene.name_line.rect.top
    sizes = set()
    for _ in OWL_NAMES:
        game.press_key(pygame.K_TAB)
        owl_rect = scene.active_owl.rect
        sizes.add(owl_rect.size)

        assert owl_rect.center == center
        step = 2 * scene.owl_scale
        assert owl_rect.width % step == owl_rect.height % step == 0
        figure = pygame.Rect(0, 0, scene.figure_size, scene.figure_size)
        figure.center = center
        assert owl_rect.contains(figure)
        assert scene.name_line.rect.top == name_top
    # The test means something only if the owls' frames do differ
    assert len(sizes) > 1


# The four corners, as the keys that drive the owl into each
CORNERS = {
    'top-left': (pygame.KSCAN_LEFT, pygame.KSCAN_UP),
    'top-right': (pygame.KSCAN_RIGHT, pygame.KSCAN_UP),
    'bottom-left': (pygame.KSCAN_LEFT, pygame.KSCAN_DOWN),
    'bottom-right': (pygame.KSCAN_RIGHT, pygame.KSCAN_DOWN),
}


@pytest.mark.draws_frames
@pytest.mark.parametrize('corner', sorted(CORNERS))
def test_tab_in_a_corner_keeps_every_owl_on_screen_and_in_place(
    running_on_any_window: tuple[RunningGame, mascot_demo.Game], corner: str
) -> None:
    """Pressed into a corner, Tab through all 33 owls: none off screen, none ever moves.

    The limits are every owl's, not the active one's (the largest frame and the tallest name),
    so after Tab the next owl is whole on screen where the last one was, and a step further into
    the corner moves nothing (it would jump if the limits changed with the owl). On the default
    1728 by 972 window and on an explicit 800 by 480 one.
    """
    game, scene = running_on_any_window
    window = pygame.Rect(0, 0, scene.screen_width, scene.screen_height)
    hold_down(game, *CORNERS[corner], fly=True)
    for _ in range(60):
        game.run_frame_taking(FRAME_SECONDS)
    hold_down(game)
    position = (scene.position_x, scene.position_y)
    for _ in OWL_NAMES:
        game.press_key(pygame.K_TAB)

        assert (scene.position_x, scene.position_y) == position, scene.active_owl.name
        assert window.contains(scene.active_owl.rect), scene.active_owl.name
        assert window.contains(scene.name_line.rect), scene.active_owl.name
        hold_down(game, *CORNERS[corner])
        game.run_frame_taking(FRAME_SECONDS)
        hold_down(game)
        assert (scene.position_x, scene.position_y) == position, scene.active_owl.name


def test_the_limits_are_the_largest_frame_and_the_tallest_name(scene: mascot_demo.Game) -> None:
    """The edge limits come from every owl's sprite file: the widest and tallest frames.

    Read here with the full TOML parser, independently of how the demo reads them.
    """
    widths, heights, name_heights = [], [], []
    for file_name in mascot_demo.game.OWL_FILES:
        text = (mascot_demo.game.SPRITE_DIRECTORY / file_name).read_text(encoding='utf-8')
        document = tomllib.loads(text)
        rows = document['animation'][0]['frame'][0]['pixels'].split()
        widths.append(len(rows[0]))
        heights.append(len(rows))
        name_heights.append(scene.font.size(document['sprite']['name'])[1])

    assert scene.largest_frame == (max(widths), max(heights)) == (50, 48)
    assert scene.tallest_name_height == max(name_heights)
    assert scene.name_room() == scene.name_gap + max(name_heights)


@pytest.mark.draws_frames
@pytest.mark.parametrize('owl_name', ['Wyrd', 'Ferro', 'Byte'])
def test_every_owl_size_stops_at_the_edges_of_the_window(
    running_on_any_window: tuple[RunningGame, mascot_demo.Game], owl_name: str
) -> None:
    """The widest (Wyrd), tallest (Ferro) and smallest (Byte) frames stay whole on screen.

    Each stops where the largest frame (Wyrd's 50x48) would touch the edge, centered on the same
    point, so a smaller owl stops short of the edge by half the difference.
    """
    game, scene = running_on_any_window
    while scene.active_owl.name != owl_name:
        game.press_key(pygame.K_TAB)
    window = pygame.Rect(0, 0, scene.screen_width, scene.screen_height)
    owl_rect = scene.active_owl.rect
    gap_x = (50 * scene.owl_scale - owl_rect.width) // 2
    gap_y = (48 * scene.owl_scale - owl_rect.height) // 2
    for keys in (
        (pygame.KSCAN_LEFT, pygame.KSCAN_UP),
        (pygame.KSCAN_RIGHT, pygame.KSCAN_DOWN),
    ):
        hold_down(game, *keys, fly=True)
        for _ in range(EDGE_TO_EDGE_FRAMES):
            game.run_frame_taking(FRAME_SECONDS)
        owl_rect = scene.active_owl.rect
        assert window.contains(owl_rect)
        assert window.contains(scene.name_line.rect)
        if keys[0] == pygame.KSCAN_LEFT:
            assert (owl_rect.left, owl_rect.top) == (gap_x, gap_y)
        else:
            assert (window.right - owl_rect.right, window.bottom - owl_rect.bottom) == (
                gap_x,
                gap_y,
            )


@pytest.mark.draws_frames
def test_shift_tab_goes_back_through_the_owls(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """Shift+Tab shows the previous owl: from Nixie, the last one, then back down.

    The press switches; its release changes nothing.
    """
    game, scene = running
    for expected_index in [len(OWL_NAMES) - 1, len(OWL_NAMES) - 2]:
        press(game, pygame.KSCAN_TAB, shift=True)

        assert scene.active_owl.name == OWL_NAMES[expected_index]
        assert owls_in_the_scene(scene) == [scene.active_owl]
        assert scene.name_line.text == OWL_NAMES[expected_index]
        release(game, pygame.KSCAN_TAB, shift=True)
        assert scene.active_owl.name == OWL_NAMES[expected_index]

    press(game, pygame.KSCAN_TAB)

    assert scene.active_owl.name == OWL_NAMES[-1]
    release(game, pygame.KSCAN_TAB)
    assert scene.active_owl.name == OWL_NAMES[-1]


@pytest.mark.parametrize(
    ('held', 'fly', 'expected_animation'),
    [
        ((), False, 'idle_w'),
        ((pygame.KSCAN_UP, pygame.KSCAN_LEFT), False, 'walk_nw'),
        ((pygame.KSCAN_DOWN,), True, 'fly_s'),
    ],
    ids=['standing', 'walking', 'flying'],
)
@pytest.mark.draws_frames
def test_tab_keeps_position_facing_and_state(
    running: tuple[RunningGame, mascot_demo.Game],
    held: tuple[int, ...],
    *,
    fly: bool,
    expected_animation: str,
) -> None:
    """The other owl appears where the first was, facing the same way, doing the same thing.

    The keys stay held through Tab, and Tab's release changes nothing.
    """
    game, scene = running
    hold_down(game, pygame.KSCAN_LEFT)
    for _ in range(3):
        game.run_frame_taking(FRAME_SECONDS)
    hold_down(game, *held, fly=fly)
    game.run_frame_taking(FRAME_SECONDS)
    position = (scene.position_x, scene.position_y)
    center = scene.active_owl.rect.center
    assert scene.active_owl.current_animation == expected_animation

    hold_down(game, *held, pygame.KSCAN_TAB, fly=fly)

    assert (scene.position_x, scene.position_y) == position
    assert scene.active_owl.rect.center == center
    assert scene.active_owl.name == 'Grimwire'
    assert scene.active_owl.current_animation == expected_animation
    assert scene.active_owl.is_playing
    hold_down(game, *held, fly=fly)
    assert scene.active_owl.name == 'Grimwire'
    assert (scene.position_x, scene.position_y) == position
    # And it carries on from there: held on, the second owl keeps moving the same way
    game.run_frame_taking(FRAME_SECONDS)
    assert scene.active_owl.current_animation == expected_animation


@pytest.mark.draws_frames
def test_tab_during_an_emote_plays_that_emote_on_the_other_owl(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """The state is the emote: Grimwire plays it, and then idles."""
    game, scene = running
    press(game, pygame.KSCAN_7)
    release_once_it_plays(game, scene, pygame.KSCAN_7)

    press(game, pygame.KSCAN_TAB)

    assert scene.active_owl.name == 'Grimwire'
    assert scene.active_owl.current_animation == 'emote_angry'
    release(game, pygame.KSCAN_TAB)
    assert scene.active_owl.name == 'Grimwire'
    assert scene.active_owl.current_animation == 'emote_angry'
    play_out_the_animation(game, scene)
    assert scene.active_owl.current_animation == 'idle_s'


@pytest.mark.draws_frames
def test_the_owl_tab_leaves_is_taken_out_of_the_scene(
    running: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """Tab removes the old owl's sprite from every group, so only the new one is drawn."""
    game, scene = running
    leaving = scene.active_owl

    game.press_key(pygame.K_TAB)

    assert not leaving.alive()
    assert scene.active_owl is not leaving
    assert scene.active_owl.is_playing


@pytest.mark.draws_frames
def test_an_unbound_key_is_handed_to_the_scene(
    running: tuple[RunningGame, mascot_demo.Game], mocker: MockerFixture
) -> None:
    """A key that is neither an emote nor Tab goes to the base scene (Esc and Q quit there).

    The demo's own handler hands on the very event the engine handed it, and nothing else.
    """
    game, scene = running
    demo_handler = mocker.spy(scene, 'on_key_down_event')
    base_handler = mocker.patch.object(mascot_demo.game.Scene, 'on_key_down_event')

    press(game, pygame.KSCAN_Z)

    assert demo_handler.call_count == 1
    (handed,) = demo_handler.call_args.args
    assert handed.scancode == pygame.KSCAN_Z
    base_handler.assert_called_once_with(handed)
    assert scene.active_owl.name == 'Nixie'
    assert scene.active_owl.current_animation == 'idle_s'


@pytest.mark.draws_frames
def test_the_screen_shows_the_owl_pixels_and_the_name(scene: mascot_demo.Game) -> None:
    """The owl's opaque pixels are on the screen where its rect is, and the name is drawn."""
    assert scene.screen is not None
    scene.update()
    scene.render(scene.screen)

    owl = scene.active_owl
    # The owl is drawn at whole pixels: its rect as a Rect
    owl_rect = pygame.Rect(owl.rect)
    sampled = 0
    for x_position in range(0, owl_rect.width, 7):
        for y_position in range(0, owl_rect.height, 7):
            pixel = owl.image.get_at((x_position, y_position))
            if pixel.a == 255:
                shown = scene.screen.get_at((owl_rect.x + x_position, owl_rect.y + y_position))
                assert tuple(shown)[:3] == tuple(pixel)[:3]
                sampled += 1
    assert sampled > 20
    name_area = pygame.Rect(scene.name_line.rect)
    assert any(
        tuple(scene.screen.get_at((x_position, y_position)))[:3] != GUNMETAL_BLUE
        for x_position in range(name_area.left, name_area.right)
        for y_position in range(name_area.top, name_area.bottom)
    )


@pytest.mark.draws_frames
def test_a_walking_owl_equals_a_full_repaint_on_every_frame(scene: mascot_demo.Game) -> None:
    """The owl, pinned at dirty 2, animates and moves by its rect; no frame shows a stale owl.

    A frame change used to drop the pin to dirty 1, so after one draw the owl was clean and its
    moves left the old pixels on screen
    (bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md).
    """
    assert scene.screen is not None
    hold(pygame.KSCAN_RIGHT, pygame.KSCAN_DOWN)
    frame_changes = 0
    moves = 0
    for _ in range(90):
        owl = scene.active_owl
        shown_before = (owl.current_animation, owl.frame_manager.current_frame)
        center_before = owl.rect.center
        frame(scene, seconds=1 / 60)
        scene.render(scene.screen)
        frame_changes += (owl.current_animation, owl.frame_manager.current_frame) != shown_before
        moves += owl.rect.center != center_before
        repainted = full_repaint(scene=scene, background=scene.background)

        assert differing_area(drawn=scene.screen, repainted=repainted) is None
        assert owl.dirty == 2
    # The hazard was reached: the owl changed frames and moved, many times
    assert frame_changes > 5
    assert moves > 60


def test_the_background_behind_the_forest_is_gunmetal_blue(scene: mascot_demo.Game) -> None:
    """The scene's background, behind the forest, is gunmetal blue.

    The forest covers the window at every size since the forest came in (2026-11-24,
    test_mascot_demo_forest.py checks that no edge shows the background), so the color is read
    from the scene, not from the screen.
    """
    assert tuple(required(scene.background_color, what='the background color'))[:3] == GUNMETAL_BLUE


@pytest.mark.draws_frames
def test_the_other_owl_is_drawn_after_tab(running: tuple[RunningGame, mascot_demo.Game]) -> None:
    """After Tab the screen at the owl's place shows Grimwire's pixels, not Nixie's."""
    game, scene = running
    game.run_frame()
    assert scene.screen is not None
    nixie_area = scene.screen.subsurface(scene.active_owl.rect).copy()

    game.press_key(pygame.K_TAB)
    assert scene.active_owl.name == 'Grimwire'
    grimwire_area = scene.screen.subsurface(scene.active_owl.rect).copy()

    assert pygame.image.tobytes(nixie_area, 'RGB') != pygame.image.tobytes(grimwire_area, 'RGB')


def test_the_owl_is_smaller_in_a_smaller_window(small_scene: mascot_demo.Game) -> None:
    """The scale follows the window height: 480 high gives 3 times (Nixie's 40x46 frame)."""
    assert small_scene.owl_scale == 3
    assert small_scene.figure_size == 96
    assert small_scene.active_owl.rect.size == (120, 138)


def test_the_demo_help_says_its_default_window_fits_the_screen(
    mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--help`` says the default window is the largest 16:9 that fits the screen."""
    mocker.patch.object(sys, 'argv', ['mascot-demo', '--help'])
    with pytest.raises(SystemExit):
        GameEngine.initialize_arguments(mascot_demo.Game)

    assert 'the resolution to use (default: fits the screen at 16:9)' in ' '.join(
        capsys.readouterr().out.split()
    )


def test_the_demo_declares_a_16_by_9_window_that_fits_the_screen(mocker: MockerFixture) -> None:
    """The demo's default is the largest 16:9 window that fits; --resolution replaces it.

    A fixed 1920x1080 was larger than the owner's 1728x1117-point screen, so the window ran off
    its edge (pygame's SCALED scales only by whole factors: it opened at 1x, cut off; 2026-11-24).
    """
    declared = mascot_demo.Game.DEFAULT_RESOLUTION
    assert declared == FitScreen(aspect=(16, 9))

    mocker.patch.object(sys, 'argv', ['mascot-demo'])
    assert GameEngine.initialize_arguments(mascot_demo.Game)['resolution'] == FitScreen(
        aspect=(16, 9)
    )

    mocker.patch.object(sys, 'argv', ['mascot-demo', '--resolution', '800x480'])
    assert GameEngine.initialize_arguments(mascot_demo.Game)['resolution'] == '800x480'


def test_args_adds_the_version_flag() -> None:
    """``--version`` prints the demo's name and version and exits."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    with pytest.raises(SystemExit):
        parser.parse_args(['--version'])


def test_a_scene_given_sprite_groups_keeps_them(
    scene_with_given_groups: tuple[pygame.sprite.LayeredDirty, mascot_demo.Game],
) -> None:
    """The scene is added to the groups it is given (and makes its own when it is given none)."""
    group, game = scene_with_given_groups

    assert game.all_sprites is group
    assert game.active_owl in group


@pytest.mark.parametrize(
    ('display_size', 'expected_points'),
    [(DEMO_DISPLAY_SIZE, 24), (SMALL_DISPLAY_SIZE, 12)],
    ids=['6x', '3x'],
)
def test_the_text_size_follows_the_owl_scale(
    display_size: tuple[int, int], expected_points: int
) -> None:
    """Four points of text per step of the owl's scale: 24 at 6x, 12 at 3x (the owner, 2026-11-24).

    The text keeps its proportion to the owl and the window, drawn at its size by the font.
    """
    show_canvas_on_new_display(size=display_size)
    hold()
    scene = mascot_demo.Game(options={})

    assert scene.font_size == expected_points
    assert scene.font.point_size == expected_points


def test_the_text_size_never_goes_below_the_minimum() -> None:
    """A window too small for 3x keeps text at 10 points, the smallest the demo draws."""
    show_canvas_on_new_display(size=(320, 200))
    hold()
    scene = mascot_demo.Game(options={})

    assert scene.owl_scale == 1
    assert scene.font_size == 10


@pytest.mark.parametrize(
    ('display_size', 'expected_points'),
    [(SMALL_DISPLAY_SIZE, 10), (DEMO_DISPLAY_SIZE, 14)],
    ids=['3x', '6x'],
)
def test_the_minimum_holds_after_font_size_scaling(
    display_size: tuple[int, int], expected_points: int
) -> None:
    """``--font-size 8`` never takes the text under 10 points: the minimum is applied last.

    At 3x the 12 points scale to 7 (12 x 8 / 14), so the text is drawn at the minimum, 10; at 6x
    the 24 points scale to 14, above it.
    """
    current_context().value(slot=FONT_OPTIONS_SLOT)['font_size'] = 8
    show_canvas_on_new_display(size=display_size)
    hold()
    scene = mascot_demo.Game(options={})

    assert scene.font_size == expected_points
    assert scene.font.point_size == expected_points


def test_font_size_still_scales_the_demo_text() -> None:
    """``--font-size`` scales the demo's text, as every relative engine text size (14 is 1x)."""
    current_context().value(slot=FONT_OPTIONS_SLOT)['font_size'] = 28
    show_canvas_on_new_display(size=DEMO_DISPLAY_SIZE)
    hold()
    scene = mascot_demo.Game(options={})

    assert scene.font.point_size == 48


def test_the_name_and_legend_are_rendered_at_that_size(
    scene_on_any_window: mascot_demo.Game,
) -> None:
    """The name and every legend line are drawn by a font of that size, never scaled after.

    Each line's image is exactly the font's own render of its text at that size: its size is
    the one the font's metrics give the text (``size``: a line may be a pixel taller than the
    font's height, as with Vera's descenders), and its pixels are the render's (an image
    rendered at another size and scaled would differ in both).
    """
    scene = scene_on_any_window
    points = {6: 24, 3: 12}[scene.owl_scale]
    font = bundled_font(bold=False, size=points, relative=True)

    for line in (scene.name_line, *scene.legend_lines):
        rendered = font.render(line.text, antialias=FontManager.antialias(), color=line.text_color)
        assert line.image.get_size() == font.size(line.text), line.text
        assert font.get_height() <= line.image.get_height() <= font.get_height() + 1, line.text
        assert line.image.get_size() == rendered.get_size(), line.text
        assert pygame.image.tobytes(line.image, 'RGBA') == pygame.image.tobytes(rendered, 'RGBA'), (
            line.text
        )


def test_the_name_gap_follows_the_owl_scale(scene_on_any_window: mascot_demo.Game) -> None:
    """Two screen pixels per step of scale between the figure and its name: 12 at 6x, 6 at 3x.

    Two of the owl's own pixels either way, so the name keeps its place in proportion, as the
    text's size does.
    """
    scene = scene_on_any_window

    assert scene.name_gap == 2 * scene.owl_scale
    assert scene.name_line.rect.top == (
        round(scene.position_y) + scene.figure_size // 2 + scene.name_gap
    )


@pytest.mark.draws_frames
def test_no_name_covers_its_owl(
    running_on_any_window: tuple[RunningGame, mascot_demo.Game],
) -> None:
    """No owl's name is drawn over the owl's own opaque pixels, at either window size.

    The name grows with the scale: with a gap that did not (6 pixels at 6x, one owl pixel), the
    24-point names of Nixie, Wyrd and Ogham covered the pixels their frames draw below the figure
    (2026-11-24).
    """
    game, scene = running_on_any_window
    for _ in OWL_NAMES:
        owl = scene.active_owl
        overlap = pygame.Rect(owl.rect.clip(scene.name_line.rect))
        covered = [
            (x_position, y_position)
            for x_position in range(overlap.left, overlap.right)
            for y_position in range(overlap.top, overlap.bottom)
            if owl.image.get_at((x_position - owl.rect.x, y_position - owl.rect.y)).a == 255
        ]
        assert covered == [], owl.name
        game.press_key(pygame.K_TAB)


def test_the_legend_fits_the_window_at_its_size(scene_on_any_window: mascot_demo.Game) -> None:
    """Every legend line is whole on screen at the text size the owl's scale gives."""
    scene = scene_on_any_window
    window = pygame.Rect(0, 0, scene.screen_width, scene.screen_height)

    for line in scene.legend_lines:
        assert window.contains(line.rect), line.text


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
def test_main_runs_the_demo_through_the_engine(mocker: MockerFixture) -> None:
    """A real engine run: an emote, Tab and the quit key all reach the scene, then it quits."""
    # The throb follows the frame clock: a fixed frame time, so every driver draws the same
    serve_fixed_frame_time(mocker=mocker)
    script = run_demo_main(
        mocker=mocker,
        module=mascot_demo.game,
        main=mascot_demo.main,
        resolution='x'.join(str(length) for length in DEMO_DISPLAY_SIZE),
        events_by_frame={
            0: [
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_3,
                    mod=0,
                    unicode='3',
                    scancode=pygame.KSCAN_3,
                    window=None,
                )
            ],
            2: [
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_TAB,
                    mod=0,
                    unicode='\t',
                    scancode=pygame.KSCAN_TAB,
                    window=None,
                )
            ],
        },
    )

    scenes = [seen for seen in script.scenes_seen if seen is not None]
    assert isinstance(scenes[-1], mascot_demo.Game)
    assert scenes[-1].active_owl.name == 'Grimwire'
    assert scenes[-1].active_owl.current_animation == 'emote_love'


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once() -> None:
    """One Esc, pressed then let go, asks to quit once: on its release, as every scene does.

    Each half counts (``RunningGame.quits_asked_for_by``), so a press that quit as well would
    show (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with running_game(scene_class=mascot_demo.Game) as (game, _scene):
        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (0, 1)
