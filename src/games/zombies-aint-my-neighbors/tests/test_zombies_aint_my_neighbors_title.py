"""The title screen: four slots blinking PRESS START, each in its player's colour.

Real pygame and the real display (800x480); what is drawn is checked by its pixels. Frames are
stepped as the scene manager steps them: game time advances, then ``dt_tick`` runs.
"""

from __future__ import annotations

import contextlib
import importlib
import itertools
import json
from typing import TYPE_CHECKING, Any

import pygame
import pytest

from glitchygames.events import (
    ControllerButtonEvent,
    ControllerDeviceEvent,
    JoyButtonEvent,
    JoyDeviceRemovedEvent,
)
from glitchygames.fonts import font_manager
from glitchygames.input.input_devices import InputMode
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game, press, release
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import key_event, pad_button
from zombies_aint_my_neighbors.feature_card import FeatureCardScene
from zombies_aint_my_neighbors.game_over import GameOverScene
from zombies_aint_my_neighbors.intro import IntroScene
from zombies_aint_my_neighbors.neighborhood import NeighborhoodScene
from zombies_aint_my_neighbors.roster import (
    MAXIMUM_PLAYERS,
    PLAYER_COLOURS,
    DeviceIdentity,
    DeviceKind,
    JoinRoster,
)
from zombies_aint_my_neighbors.title import BLINK_SECONDS, Attraction, TitleScene

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockerFixture

    from glitchygames.replay.tools.golden_traces import (
        GoldenTraceEngine,
        GoldenTraceSceneManager,
    )
    from tests.running_game_support import RunningGame

support = importlib.import_module('src.games.zombies-aint-my-neighbors.tests.screen_support')
SCREEN_SIZE = support.SCREEN_SIZE
FRAME_SECONDS = support.FRAME_SECONDS
KEYBOARD = support.KEYBOARD
gamepad = support.gamepad
tick_to = support.tick_to
rendered = support.rendered
exact_colour_count = support.exact_colour_count
joined_devices = support.joined_devices
plug_in_the_pad = support.plug_in_the_pad
pad_start = support.pad_start
joystick_start = support.joystick_start
run_to = support.run_to
# The stand-in pads' identities, as a join records them
PAD = gamepad(STAND_IN_PAD.instance_id)
JOYSTICK_PAD = gamepad(support.JOYSTICK_PAD.instance_id)


@pytest.fixture
def scene() -> TitleScene:
    """A title screen, set up as the scene manager sets it up."""
    title = TitleScene(options={'input_mode': 'auto', 'no_unhandled_events': True})
    title.setup()
    return title


@pytest.fixture
def running() -> Generator[tuple[RunningGame, TitleScene]]:
    """The opening title, running in the engine's frame harness (screen_support.running_screen).

    Yields:
        The running game and its title.

    """
    with support.running_screen(scene_class=TitleScene) as (game, title):
        yield game, title


@contextlib.contextmanager
def running_title(**options: Any) -> Generator[tuple[GoldenTraceEngine, TitleScene]]:
    """Start the title on the real engine with a stand-in pad (screen_support.running_game).

    Yields:
        The engine and the title scene.

    """
    with support.running_game(scene_class=TitleScene, **options) as (engine, title):
        yield engine, title


def slot_shown(scene: TitleScene) -> list[bool]:
    """Return whether each slot's picture is shown.

    Returns:
        One flag per slot.

    """
    return [bool(picture.visible) for picture in scene.slot_pictures]


@pytest.mark.draws_frames
def test_each_unjoined_slot_shows_press_start_in_its_players_colour(scene):
    """Every slot draws in its own player's colour, and no other player's colour."""
    tick_to(scene, seconds=BLINK_SECONDS / 2)
    screen = rendered(scene)

    assert len(scene.slot_pictures) == MAXIMUM_PLAYERS
    for slot_index, picture in enumerate(scene.slot_pictures):
        for other_index, colour in enumerate(PLAYER_COLOURS):
            count = exact_colour_count(screen, picture.rect, colour)
            if other_index == slot_index:
                assert count > 0, f'slot {slot_index + 1} shows no pixels of its colour'
            else:
                assert count == 0, f'slot {slot_index + 1} shows player {other_index + 1}'


def test_the_slots_sit_side_by_side_without_overlapping(scene):
    """The four slots are laid out left to right in the bottom quarter of the screen."""
    rects = [picture.rect for picture in scene.slot_pictures]

    assert [rect.centerx for rect in rects] == sorted(rect.centerx for rect in rects)
    for left, right in itertools.pairwise(rects):
        assert left.right <= right.left
    for rect in rects:
        assert rect.top >= SCREEN_SIZE[1] * 3 // 4 - 1
        assert rect.bottom <= SCREEN_SIZE[1]


def test_unjoined_slots_blink_together_every_half_second(scene):
    """Shown for half a second, hidden for half a second, all four in step."""
    tick_to(scene, seconds=0.25)
    assert slot_shown(scene) == [True] * MAXIMUM_PLAYERS
    tick_to(scene, seconds=0.75)
    assert slot_shown(scene) == [False] * MAXIMUM_PLAYERS
    tick_to(scene, seconds=1.25)
    assert slot_shown(scene) == [True] * MAXIMUM_PLAYERS


@pytest.mark.draws_frames
def test_a_hidden_slot_draws_nothing(scene):
    """While hidden, a slot's area shows none of its colour."""
    tick_to(scene, seconds=0.75)
    screen = rendered(scene)

    for slot_index, picture in enumerate(scene.slot_pictures):
        assert exact_colour_count(screen, picture.rect, PLAYER_COLOURS[slot_index]) == 0


def test_a_joined_slot_is_steady():
    """A joined player's slot stays shown while the free slots blink."""
    first_pad = DeviceIdentity(kind=DeviceKind.GAMEPAD, instance_id=1)
    second_pad = DeviceIdentity(kind=DeviceKind.GAMEPAD, instance_id=3)
    # The second pad holds slot 2 (P2) once the first pad, in slot 1, has left
    roster = JoinRoster.empty().join(device=first_pad).join(device=second_pad)
    roster = roster.leave(device=first_pad)
    scene = TitleScene(options={'input_mode': 'joystick'}, roster=roster)
    scene.setup()

    tick_to(scene, seconds=0.75)

    assert slot_shown(scene) == [False, True, False, False]


def test_replay_arguments_rebuild_the_title_with_the_same_roster_through_json():
    """A replay rebuilds the title from its arguments as JSON gives them back (scene.py)."""
    roster = JoinRoster.empty().join(device=DeviceIdentity(kind=DeviceKind.GAMEPAD, instance_id=5))
    scene = TitleScene(options={'input_mode': 'joystick'}, roster=roster)

    arguments = json.loads(json.dumps(scene.replay_arguments()))
    rebuilt = TitleScene(options={'input_mode': 'joystick'}, **arguments)

    assert rebuilt.roster == roster


@pytest.mark.draws_frames
def test_the_title_scene_renders_no_text_after_setup(scene, mocker: MockerFixture):
    """Every text image is made in setup(); playing never renders text (decision 11)."""
    spy = mocker.spy(font_manager, 'render_line')

    tick_to(scene, seconds=2.0)
    rendered(scene)

    assert spy.call_count == 0


@pytest.mark.draws_frames
def test_the_background_is_black(scene):
    """The title sets its background explicitly (black, not the TV test pattern)."""
    screen = rendered(scene)

    assert tuple(screen.get_at((2, 2)))[:3] == (0, 0, 0)


# --- Joining (feature plan 1, Task 4) ---------------------------------------------------------


@pytest.mark.draws_frames
@pytest.mark.parametrize('key', [pygame.K_RETURN, pygame.K_KP_ENTER], ids=['enter', 'keypad-enter'])
def test_enter_joins_the_keyboard_in_slot_one(running, key):
    """Enter, or the keypad's, is the keyboard's start: it takes the first free slot on its press.

    Its release changes nothing.
    """
    game, title = running

    game.key_down(key)
    assert joined_devices(title) == [KEYBOARD, None, None, None]

    game.key_up(key)
    assert joined_devices(title) == [KEYBOARD, None, None, None]


@pytest.mark.draws_frames
def test_a_controller_start_joins_that_pad(running):
    """START on a mapped pad joins that pad, by its instance id."""
    game, title = running
    game.key_down(pygame.K_RETURN)

    game.run_frame(pad_start())

    assert joined_devices(title) == [KEYBOARD, PAD, None, None]


@pytest.mark.draws_frames
def test_a_joystick_start_joins_that_pad_in_joystick_mode(running):
    """START arriving on the joystick layer joins the pad the same way."""
    game, title = running

    game.run_frame(joystick_start())

    assert joined_devices(title) == [JOYSTICK_PAD, None, None, None]


@pytest.mark.draws_frames
@pytest.mark.parametrize('key', [pygame.K_SPACE, pygame.K_ESCAPE, pygame.K_a, pygame.K_q])
def test_space_escape_and_other_keys_never_join(running, key, mocker: MockerFixture):
    """Only Enter joins from the keyboard; Space and Esc belong to the engine's screens."""
    game, title = running
    pressed = mocker.spy(title, 'on_key_down_event')

    game.key_down(key)

    # The press arrived, and joined nobody
    assert pressed.call_count == 1
    assert joined_devices(title) == [None, None, None, None]


@pytest.mark.draws_frames
@pytest.mark.parametrize('button', [pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_BACK])
def test_other_pad_buttons_never_join(running, button, mocker: MockerFixture):
    """Only START joins from a pad, on either layer."""
    game, title = running
    controller_press_handler, _ = support.screen_pad_handlers(pad=STAND_IN_PAD)
    joystick_press_handler, _ = support.screen_pad_handlers(pad=support.JOYSTICK_PAD)
    controller_presses = mocker.spy(title, controller_press_handler)
    joystick_presses = mocker.spy(title, joystick_press_handler)

    game.run_frame(
        support.screen_pad_button(pad=STAND_IN_PAD, button=button),
        support.screen_pad_button(pad=support.JOYSTICK_PAD, button=button),
    )

    # Both presses arrived, and joined nobody
    assert (controller_presses.call_count, joystick_presses.call_count) == (1, 1)
    assert joined_devices(title) == [None, None, None, None]


@pytest.mark.draws_frames
def test_a_pad_and_the_keyboard_on_the_same_frame_both_join_in_event_order(running):
    """Two presses before the next frame both join, in the order they arrived (Review Focus 2)."""
    game, title = running

    game.run_frame(pad_start(), key_event(event_type=pygame.KEYDOWN, key=pygame.K_RETURN))

    assert joined_devices(title) == [PAD, KEYBOARD, None, None]


@pytest.mark.draws_frames
def test_a_joined_slot_shows_ready_steadily_after_the_press(running):
    """Once joined, a slot stops blinking from the next frame."""
    game, title = running
    game.key_down(pygame.K_RETURN)

    run_to(game, title, seconds=0.75)

    assert slot_shown(title) == [True, False, False, False]


@pytest.mark.draws_frames
def test_p_pauses(running):
    """P pauses the title (the shared pause screen resumes with Space)."""
    game, _title = running

    game.key_down(pygame.K_p)

    assert isinstance(game.manager.active_scene, PauseScene)
    game.settle()


@pytest.mark.draws_frames
def test_a_pad_plugged_in_before_the_game_starts_can_join(running):
    """A pad the title was never told about (no on_input_device_added) joins on START.

    Review Focus 4: pads plugged in before the game starts are never announced to the scene
    (game_engine.py: "no scene is running yet to be told"), so joining reads the press's
    instance id alone.
    """
    game, title = running

    game.run_frame(pad_start())

    assert joined_devices(title) == [PAD, None, None, None]


@pytest.mark.draws_frames
def test_unplugging_a_pad_frees_its_slot_and_its_slot_blinks_again(running):
    """A pad that is unplugged gives up its slot, which goes back to PRESS START."""
    game, title = running
    game.run_frame(pad_start())
    assert joined_devices(title) == [PAD, None, None, None]

    game.run_frame(*support.the_pad_unplugged())
    run_to(game, title, seconds=0.75)

    assert joined_devices(title) == [None, None, None, None]
    assert slot_shown(title) == [False, False, False, False]


@pytest.mark.draws_frames
@pytest.mark.parametrize('input_mode', ['auto', 'joystick'])
def test_raw_device_events_are_handled_under_no_unhandled_events(input_mode):
    """Plugging, remapping and unplugging a pad raises nothing (Review Focus 5)."""
    with running_title(input_mode=input_mode, plugged_in_at_start=False) as (engine, title):
        pad_id = STAND_IN_PAD.instance_id
        plug_in_the_pad(engine)
        engine.process_controller_event(
            ControllerDeviceEvent(pygame.CONTROLLERDEVICEREMAPPED, instance_id=pad_id)
        )
        engine.process_joystick_event(
            JoyDeviceRemovedEvent(pygame.JOYDEVICEREMOVED, instance_id=pad_id)
        )
        engine.process_controller_event(
            ControllerDeviceEvent(pygame.CONTROLLERDEVICEREMOVED, instance_id=pad_id)
        )

        assert joined_devices(title) == [None, None, None, None]


@pytest.mark.draws_frames
@pytest.mark.parametrize('mouse_events', support.MOUSE_INPUTS.values(), ids=support.MOUSE_INPUTS)
@pytest.mark.parametrize(
    'scene_class',
    [TitleScene, IntroScene, FeatureCardScene, NeighborhoodScene, GameOverScene],
)
def test_every_screen_ignores_the_mouse(scene_class, mouse_events, mocker):
    """The game has no mouse control, and every screen says so: nothing raises, nothing changes.

    The attract screen, which needs an inner game's channels, is in its own test file.

    Through the real engine with unhandled events raising
    (bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md).
    """
    with support.running_game(scene_class=scene_class) as (engine, scene):
        pygame.event.clear()
        deliveries = mocker.spy(engine, 'deliver_pygame_event')
        for event in mouse_events:
            post_input_event(event)

        assert engine.process_events() is True
        # The input arrived (it is ignored, not lost)
        assert deliveries.call_count == len(mouse_events)
        assert engine.scene_manager.active_scene is scene


# Everything a pad sends but its buttons, by the title's handler that hears it: the unmapped
# pad's stick, trackball and hat (the joystick layer), the mapped pad's stick, touchpad and
# sensors (the controller layer)
PAD_MOVES = {
    'on_joy_axis_motion_event': pygame.event.Event(
        pygame.JOYAXISMOTION, instance_id=JOYSTICK_PAD.instance_id, axis=0, value=0.5
    ),
    'on_joy_ball_motion_event': pygame.event.Event(
        pygame.JOYBALLMOTION, instance_id=JOYSTICK_PAD.instance_id, ball=0, rel=(1, 0)
    ),
    'on_joy_hat_motion_event': pygame.event.Event(
        pygame.JOYHATMOTION, instance_id=JOYSTICK_PAD.instance_id, hat=0, value=(1, 0)
    ),
    'on_controller_axis_motion_event': pygame.event.Event(
        pygame.CONTROLLERAXISMOTION, instance_id=PAD.instance_id, axis=0, value=1000
    ),
    **{
        handler: pygame.event.Event(
            event_type,
            instance_id=PAD.instance_id,
            touchpad=0,
            finger=0,
            x=0.5,
            y=0.5,
            pressure=1.0,
        )
        for handler, event_type in (
            ('on_controller_touchpad_down_event', pygame.CONTROLLERTOUCHPADDOWN),
            ('on_controller_touchpad_motion_event', pygame.CONTROLLERTOUCHPADMOTION),
            ('on_controller_touchpad_up_event', pygame.CONTROLLERTOUCHPADUP),
        )
    },
    'on_controller_sensor_update_event': pygame.event.Event(
        pygame.CONTROLLERSENSORUPDATE, instance_id=PAD.instance_id, sensor=1, data=(0.0, 0.0, 0.0)
    ),
}


@pytest.mark.draws_frames
def test_sticks_hats_trackballs_touchpads_and_sensors_are_ignored(running, mocker: MockerFixture):
    """Moving anything on a pad raises nothing and joins nobody, even with unhandled events on."""
    game, title = running
    heard = {name: mocker.spy(title, name) for name in PAD_MOVES}

    game.run_frame(*PAD_MOVES.values())

    # Each arrived, and joined nobody
    assert {name: spy.call_count for name, spy in heard.items()} == dict.fromkeys(PAD_MOVES, 1)
    assert joined_devices(title) == [None, None, None, None]


# START on a layer the engine never delivers in that input mode, as a map lookup sees it
CONTROLLER_LAYER_START = ControllerButtonEvent(
    pygame.CONTROLLERBUTTONDOWN,
    instance_id=STAND_IN_PAD.instance_id,
    button=pygame.CONTROLLER_BUTTON_START,
)
JOYSTICK_LAYER_START = JoyButtonEvent(
    pygame.JOYBUTTONDOWN,
    instance_id=STAND_IN_PAD.instance_id,
    joy=STAND_IN_PAD.instance_id,
    button=pygame.CONTROLLER_BUTTON_START,
)


@pytest.mark.draws_frames
@pytest.mark.parametrize(
    ('input_mode', 'delivered_starts', 'joined', 'undelivered_start'),
    [
        pytest.param(
            InputMode.AUTO,
            (pad_start(), joystick_start()),
            [PAD, JOYSTICK_PAD],
            None,
            id='auto',
        ),
        pytest.param(
            InputMode.JOYSTICK,
            (
                pad_button(
                    input_mode=InputMode.JOYSTICK,
                    button=pygame.CONTROLLER_BUTTON_START,
                    pressed=True,
                ),
            ),
            [PAD],
            CONTROLLER_LAYER_START,
            id='joystick',
        ),
        pytest.param(
            InputMode.CONTROLLER,
            (
                pad_button(
                    input_mode=InputMode.CONTROLLER,
                    button=pygame.CONTROLLER_BUTTON_START,
                    pressed=True,
                ),
            ),
            [PAD],
            JOYSTICK_LAYER_START,
            id='controller',
        ),
    ],
)
def test_start_follows_the_engines_input_mode(
    input_mode, delivered_starts, joined, undelivered_start
):
    """A pad's START is read on the layers the engine delivers in each input mode.

    In joystick mode the engine blocks controller events, and in controller mode it drops the
    joystick layer's (game_engine.py, input modes), so the map binds only what can arrive: the
    delivered layer's START is posted and joins, the other layer's is looked up in the map,
    which binds it to nothing (the engine never hands it to the title).
    """
    with support.running_screen(scene_class=TitleScene, input_mode=input_mode) as (game, title):
        game.run_frame(*delivered_starts)

        assert [device for device in joined_devices(title) if device is not None] == joined
        if undelivered_start is not None:
            assert title.actions.get_action(undelivered_start) is None


def test_setting_the_title_up_again_after_a_pause_keeps_one_set_of_sprites(scene):
    """Resuming from the pause screen sets the title up again; it makes no second set."""
    sprites_before = set(scene.all_sprites.sprites())

    scene.setup()

    assert set(scene.all_sprites.sprites()) == sprites_before


def test_a_font_that_never_fits_falls_back_to_the_smallest_size():
    """When no size fits the width, the smallest size is used (text clips rather than fails)."""
    font = font_manager.fitted_font(texts=('PRESS START',), width=1, largest=24)

    smallest = font_manager.bundled_font(bold=True, size=font_manager.SMALLEST_FONT_SIZE)
    assert font.get_height() == smallest.get_height()


@pytest.mark.draws_frames
def test_a_pad_unplugged_while_paused_frees_its_slot_on_resume(running):
    """The pause screen hears an unplug, not the title; resuming still frees the pad's slot.

    The engine keeps a device change made on the pause screen for the paused scene and tells it
    at the hand-back (``on_input_device_removed`` in ``Scene.unpause``;
    bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md). Without it the pad would
    keep its slot for the rest of the run, and, replugged with a new instance id, could not
    rejoin a full roster (final review, Important 1). The game's own work-around for this
    (``RosterScene.unpause``) is gone (the owner, 2026-12-14): this test guards the engine.
    """
    game, title = running
    game.run_frame(pad_start())
    game.key_down(pygame.K_RETURN)
    game.key_down(pygame.K_p)
    assert isinstance(game.manager.active_scene, PauseScene)

    game.run_frame(*support.the_pad_unplugged())
    resume_the_title(game, title)

    # The pad's slot is free; the keyboard, never unplugged, keeps its slot
    assert joined_devices(title) == [None, KEYBOARD, None, None]


@pytest.mark.draws_frames
def test_pausing_and_resuming_keeps_every_connected_player(running):
    """A pause and a resume, with nothing unplugged, changes nobody's slot."""
    game, title = running
    game.run_frame(pad_start())
    game.key_down(pygame.K_p)
    assert isinstance(game.manager.active_scene, PauseScene)

    resume_the_title(game, title)

    assert joined_devices(title) == [PAD, None, None, None]


def resume_the_title(game: RunningGame, title: TitleScene) -> None:
    """Press and let go of SPACE on the pause screen, then run the resumed title's first frame."""
    game.key_down(pygame.K_SPACE)
    game.key_up(pygame.K_SPACE)
    assert game.manager.active_scene is title
    game.run_frame()


def run_frame_with(manager: GoldenTraceSceneManager, *posted: pygame.event.Event) -> None:
    """Run one whole frame with these events posted."""
    for event in posted:
        post_input_event(event)
    manager.dt = FRAME_SECONDS
    manager.run_frame()


def resume(manager: GoldenTraceSceneManager) -> None:
    """Let SPACE go on the pause screen, which must be up."""
    assert isinstance(manager.active_scene, PauseScene)
    run_frame_with(manager, press(pygame.K_SPACE))
    run_frame_with(manager, release(pygame.K_SPACE))


@pytest.mark.draws_frames
def test_a_start_and_a_pause_in_one_frame_are_both_kept():
    """On the title, then on the card: the pause shows, and the start follows the resume.

    The start was lost, and had to be pressed again
    (bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md).
    """
    with golden_game(scene_class=TitleScene, random_seed=1) as manager:
        run_frame_with(manager, press(pygame.K_RETURN))
        run_frame_with(manager, release(pygame.K_RETURN))

        run_frame_with(manager, press(pygame.K_RETURN), press(pygame.K_p))
        resume(manager)
        assert isinstance(manager.active_scene, FeatureCardScene)

        run_frame_with(manager, release(pygame.K_RETURN), release(pygame.K_p))
        run_frame_with(manager, press(pygame.K_RETURN), press(pygame.K_p))
        resume(manager)
        assert isinstance(manager.active_scene, NeighborhoodScene)


@pytest.mark.draws_frames
def test_the_last_pad_unplugged_as_the_game_is_paused_still_goes_back_to_the_title():
    """The yard played on with nobody in it, until every neighbor was lost.

    bugs/2026-12-16-a-pause-in-the-frame-the-game-ends-loses-the-game-over.md
    """
    with support.running_game(scene_class=NeighborhoodScene, plugged_in_at_start=False) as (
        engine,
        yard,
    ):
        assert isinstance(yard, NeighborhoodScene)
        manager = engine.scene_manager
        plug_in_the_pad(engine)
        yard.roster = JoinRoster.empty().join(device=gamepad(STAND_IN_PAD.instance_id))
        instance_id = STAND_IN_PAD.instance_id

        run_frame_with(
            manager,
            pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id),
            pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id),
            press(pygame.K_p),
        )
        resume(manager)

        assert isinstance(manager.active_scene, TitleScene)
        # Draw it: the switch left the screen black
        run_frame_with(manager)


# The launch showing (feature plan 12, task 4): the opening title hands over to the intro on its
# first frame wherever the CRT power-on would play. The test harness turns the power-on off for
# every run (tests/sdl_defaults.py), so these pass --crt-power-on auto, which wins over it, and
# stand in a real video driver for the dummy one.
LAUNCH_OPTIONS = {'input_mode': 'auto', 'no_unhandled_events': True, 'crt_power_on': 'auto'}


def launching_title(mocker: MockerFixture, *, driver: str = 'cocoa', **options: Any) -> TitleScene:
    """Return an opening title as it starts on a driver someone can see, set up.

    Returns:
        The scene.
    """
    mocker.patch(
        'zombies_aint_my_neighbors.launch_showing.current_video_driver', return_value=driver
    )
    title = TitleScene(options={**LAUNCH_OPTIONS, **options})
    title.setup()
    return title


def test_the_opening_title_hands_over_to_the_intro_at_launch(mocker: MockerFixture):
    """On its first frame the opening title starts the intro, showing at launch."""
    from zombies_aint_my_neighbors.intro import IntroScene, IntroShowing

    title = launching_title(mocker)

    tick_to(title, seconds=FRAME_SECONDS)

    assert isinstance(title.next_scene, IntroScene)
    assert title.next_scene.showing is IntroShowing.LAUNCH


def test_the_launch_showing_plays_at_every_launch(mocker: MockerFixture):
    """Two launches in turn: each opening title starts the intro (nothing remembers the first)."""
    from zombies_aint_my_neighbors.intro import IntroScene

    for _ in range(2):
        title = launching_title(mocker)
        tick_to(title, seconds=FRAME_SECONDS)
        assert isinstance(title.next_scene, IntroScene)


@pytest.mark.parametrize(
    ('driver', 'options'),
    [
        ('dummy', {}),
        ('cocoa', {'replay_trace': 'run.jsonl.gz'}),
        ('cocoa', {'record_trace': 'run.jsonl.gz'}),
        ('cocoa', {'audit': ['run.jsonl.gz']}),
        ('cocoa', {'rebaseline': 'new.jsonl.gz'}),
        ('cocoa', {'crt_power_on': 'off'}),
    ],
    ids=['dummy-driver', 'replay', 'record', 'audit', 'rebaseline', 'power-on-off'],
)
def test_the_launch_showing_is_skipped_where_the_power_on_is(
    mocker: MockerFixture, driver: str, options: dict[str, Any]
):
    """Where the CRT power-on would not play, the opening title stays the title."""
    title = launching_title(mocker, driver=driver, **options)

    tick_to(title, seconds=1.0)

    assert title.next_scene is None


def test_a_title_that_is_not_the_opening_one_never_plays_the_intro(mocker: MockerFixture):
    """A title built after the launch (opening=False) stays the title, and replays as one."""
    mocker.patch(
        'zombies_aint_my_neighbors.launch_showing.current_video_driver', return_value='cocoa'
    )
    title = TitleScene(options=dict(LAUNCH_OPTIONS), opening=False)
    title.setup()

    tick_to(title, seconds=1.0)

    assert title.next_scene is None
    assert title.replay_arguments()['opening'] is False
    assert TitleScene(options=dict(LAUNCH_OPTIONS), **title.replay_arguments()).opening is False


def test_the_opening_title_replays_with_no_opening_key(scene):
    """The opening title's replay arguments are what they were before feature plan 12."""
    assert 'opening' not in scene.replay_arguments()
    assert scene.opening is True


# The idle loop (feature plan 12, task 5): an idle title, nobody joined and no run, hands over to
# the intro after IDLE_SECONDS; the title the intro hands back waits until every key and button
# is up before a press counts, so the press that skipped the intro can't join anyone.


def test_an_idle_title_shows_the_demo_first_after_twenty_seconds(scene):
    """Not a frame before IDLE_SECONDS; on the frame that reaches it, the attract demo.

    The demo comes first: the intro has just played at launch (the owner, 2026-11-19).
    """
    from zombies_aint_my_neighbors.attract import AttractScene
    from zombies_aint_my_neighbors.title import IDLE_SECONDS

    tick_to(scene, seconds=IDLE_SECONDS - FRAME_SECONDS)
    assert scene.next_scene is None

    tick_to(scene, seconds=IDLE_SECONDS)

    assert IDLE_SECONDS == 20.0
    assert scene.next_attraction is Attraction.DEMO
    assert isinstance(scene.next_scene, AttractScene)


def test_a_title_owing_the_intro_shows_it_after_twenty_seconds():
    """The title the demo hands back shows the intro at its next idle: the two alternate."""
    from zombies_aint_my_neighbors.intro import IntroScene, IntroShowing
    from zombies_aint_my_neighbors.title import IDLE_SECONDS

    title = TitleScene(
        options={'input_mode': 'auto', 'no_unhandled_events': True},
        opening=False,
        next_attraction=Attraction.INTRO,
    )
    title.setup()

    tick_to(title, seconds=IDLE_SECONDS)

    assert isinstance(title.next_scene, IntroScene)
    assert title.next_scene.showing is IntroShowing.LOOP


def test_a_title_owing_the_intro_replays_owing_it():
    """The attraction owed is a replay argument; a title owing the demo writes none (as before)."""
    owing_the_intro = TitleScene(opening=False, next_attraction=Attraction.INTRO)
    owing_the_demo = TitleScene(opening=False)

    arguments = json.loads(json.dumps(owing_the_intro.replay_arguments()))

    assert arguments['next_attraction'] == 'intro'
    assert TitleScene(**arguments).next_attraction is Attraction.INTRO
    assert 'next_attraction' not in owing_the_demo.replay_arguments()


# A press of each kind, with the title's handler that hears it
PRESSES = {
    'a-key': (
        'on_key_down_event',
        key_event(event_type=pygame.KEYDOWN, key=pygame.K_a),
    ),
    'pad-button': (
        support.screen_pad_handlers(pad=STAND_IN_PAD)[0],
        support.screen_pad_button(pad=STAND_IN_PAD, button=pygame.CONTROLLER_BUTTON_A),
    ),
    'joystick-button': (
        support.screen_pad_handlers(pad=support.JOYSTICK_PAD)[0],
        support.screen_pad_button(pad=support.JOYSTICK_PAD, button=3),
    ),
}


@pytest.mark.draws_frames
@pytest.mark.parametrize(('handler', 'press'), PRESSES.values(), ids=PRESSES.keys())
def test_any_press_starts_the_count_again(running, handler, press, mocker: MockerFixture):
    """A press at 15 s: no demo at 20 s, and the count reaches 20 s again only at 35 s."""
    from zombies_aint_my_neighbors.attract import AttractScene

    game, title = running
    pressed = mocker.spy(title, handler)
    run_to(game, title, seconds=15.0 - FRAME_SECONDS)
    # The press comes in the frame whose logic reaches 15 s
    game.run_frame(press)
    assert pressed.call_count == 1
    run_to(game, title, seconds=34.9)
    assert game.manager.active_scene is title
    assert title.idle_seconds == pytest.approx(19.9, abs=FRAME_SECONDS)

    run_to(game, title, seconds=35.0)

    assert isinstance(game.manager.active_scene, AttractScene)


@pytest.mark.draws_frames
def test_stick_movement_is_not_activity(running, mocker: MockerFixture):
    """A stick or a hat moving (a resting stick drifts) leaves the count running."""
    from zombies_aint_my_neighbors.attract import AttractScene

    game, title = running
    moved = [
        mocker.spy(title, name)
        for name in ('on_controller_axis_motion_event', 'on_joy_hat_motion_event')
    ]
    run_to(game, title, seconds=15.0 - FRAME_SECONDS)
    game.run_frame(
        pygame.event.Event(
            pygame.CONTROLLERAXISMOTION, instance_id=PAD.instance_id, axis=0, value=900
        ),
        pygame.event.Event(
            pygame.JOYHATMOTION, instance_id=JOYSTICK_PAD.instance_id, hat=0, value=(1, 0)
        ),
    )
    assert [spy.call_count for spy in moved] == [1, 1]

    run_to(game, title, seconds=20.0)

    assert isinstance(game.manager.active_scene, AttractScene)


@pytest.mark.draws_frames
def test_a_title_with_a_joined_slot_never_loops(running):
    """Someone has joined: the title waits for them, however long."""
    game, title = running
    game.key_down(pygame.K_RETURN)

    run_to(game, title, seconds=60.0)

    assert joined_devices(title)[0] == KEYBOARD
    assert game.manager.active_scene is title


def test_a_title_holding_a_run_never_loops():
    """Back from a STAGE n card, the title holds the run: someone is playing."""
    from zombies_aint_my_neighbors.run_state import RunState

    title = TitleScene(
        options={'input_mode': 'auto', 'no_unhandled_events': True},
        run=RunState.new_run(),
        opening=False,
    )
    title.setup()

    tick_to(title, seconds=60.0)

    assert title.next_scene is None


@contextlib.contextmanager
def skipping_the_intro(*skip: pygame.event.Event) -> Generator[tuple[RunningGame, TitleScene]]:
    """Run the idle loop's intro, skip it with these presses (still held), and on to the title.

    Yields:
        The running game and the title the skip handed over to, its first frame run.

    """
    from zombies_aint_my_neighbors.intro import IntroScene

    with support.running_screen(scene_class=IntroScene) as (game, _intro):
        game.run_frame()
        game.run_frame(*skip)
        title = game.manager.active_scene
        assert isinstance(title, TitleScene)
        # The title's first frame: it notes what is held as it opens
        game.run_frame()
        yield game, title


@pytest.mark.draws_frames
def test_the_intro_hands_back_a_title_that_waits_for_release():
    """The intro's end and its skip both build a title that waits for every key to come up."""
    from zombies_aint_my_neighbors.intro import IntroScene

    with support.running_screen(scene_class=IntroScene) as (game, intro):
        run_to(game, intro, seconds=1.0)
        game.key_down(pygame.K_SPACE)

        title = game.manager.active_scene
        assert isinstance(title, TitleScene)
        assert title.awaiting_release
        assert title.replay_arguments()['awaiting_release'] is True
        # The title's first frame, drawn
        game.run_frame()


@pytest.mark.draws_frames
def test_a_key_still_held_after_a_skip_never_joins(mocker: MockerFixture):
    """Enter held from the skip, and its repeats, join nobody; once it is seen up, Enter joins."""
    enter = key_event(event_type=pygame.KEYDOWN, key=pygame.K_RETURN)
    with skipping_the_intro(enter) as (game, title):
        pressed = mocker.spy(title, 'on_key_down_event')

        # Its repeats, held all along
        game.run_frame(enter)
        game.run_frame(enter)
        assert pressed.call_count == 2
        assert joined_devices(title) == [None] * MAXIMUM_PLAYERS

        game.key_up(pygame.K_RETURN)
        game.key_down(pygame.K_RETURN)

        assert joined_devices(title)[0] == KEYBOARD
        assert not title.awaiting_release


@pytest.mark.draws_frames
def test_a_latched_button_blocks_only_itself():
    """A pad button held for good (a latched toggle) never stops anyone else joining.

    The final review's I1: waiting until everything was up locked every device out for as long
    as any one input stayed down. The latched button is the unmapped pad's, held from the skip.
    """
    latched = support.screen_pad_button(
        pad=support.JOYSTICK_PAD, button=pygame.CONTROLLER_BUTTON_LEFTSHOULDER
    )
    with skipping_the_intro(latched) as (game, title):
        game.key_down(pygame.K_RETURN)
        game.run_frame(pad_start())

        assert title.awaiting_release
        assert joined_devices(title)[:2] == [KEYBOARD, PAD]


def test_every_title_recording_ends_before_the_idle_loop():
    """Each golden and bundled demo of this game that starts on the title is under IDLE_SECONDS.

    The loop is game logic, so a recording that idled past it would record the intro (the plan's
    anti-goal: never by accident).
    """
    import gzip
    from pathlib import Path

    from zombies_aint_my_neighbors.title import IDLE_SECONDS

    member = Path(__file__).resolve().parents[1]
    recordings = [
        *(member / 'tests' / 'fixtures' / 'replays').glob('*.jsonl.gz'),
        *(member / 'src' / 'zombies_aint_my_neighbors' / 'demos').glob('*.jsonl.gz'),
    ]
    on_the_title = 0
    for recording in recordings:
        with gzip.open(recording, 'rt', encoding='utf-8') as lines:
            records = [json.loads(line) for line in lines]
        starts = [record['scene_start'] for record in records if record.get('scene_start')]
        if not starts or starts[0]['scene_class'] != 'TitleScene':
            continue
        on_the_title += 1
        recorded_seconds = sum(record.get('dt', 0.0) for record in records)
        assert recorded_seconds < IDLE_SECONDS, recording.name

    assert on_the_title >= 1


@pytest.mark.draws_frames
@pytest.mark.parametrize(
    ('start', 'handler', 'pad'),
    [
        (pad_start, support.screen_pad_handlers(pad=STAND_IN_PAD)[0], PAD),
        (joystick_start, support.screen_pad_handlers(pad=support.JOYSTICK_PAD)[0], JOYSTICK_PAD),
    ],
    ids=['controller-start', 'joystick-start'],
)
def test_a_pad_start_held_after_a_skip_never_joins(start, handler, pad, mocker: MockerFixture):
    """A pad's START still down from the skip joins nobody until it is seen up.

    As before the move, its second press comes with no release between (as a held key repeats).
    """
    with skipping_the_intro(start()) as (game, title):
        pressed = mocker.spy(title, handler)

        game.run_frame(start())
        assert pressed.call_count == 1
        assert joined_devices(title) == [None] * MAXIMUM_PLAYERS
        assert title.awaiting_release

        game.run_frame(start(pressed=False))
        game.run_frame(start())

        assert joined_devices(title)[0] == pad


@pytest.mark.draws_frames
def test_a_recorded_run_that_idles_into_the_demo_replays(tmp_path, mocker, caplog):
    """A recorded run that idles round the loop, demo and intro in turn, replays matching.

    The run starts on the title, idles into the demo, back to the title, into the intro, back to
    the title and into the demo again; its replay matches, the demo inside it included (feature
    plan 13, Review focus 4).

    The idle wait, the intro and the demo are shortened (patched) so the round trip takes about
    a hundred frames: 0.3 s idle, an intro of 0.2 s, and the shipped demo's first 40 frames.
    """
    caplog.set_level('WARNING', logger='game.zombies_aint_my_neighbors.attract')
    import gzip

    from glitchygames.inner_game import InnerGame, InnerGameState
    from tests.world.test_frame_integration import running_scene, step
    from zombies_aint_my_neighbors import attract, intro, title
    from zombies_aint_my_neighbors.intro_timeline import CueKind, IntroCue

    shipped = attract.attract_demo_path()
    assert shipped is not None
    with gzip.open(shipped, 'rt', encoding='utf-8') as recording:
        lines = recording.read().splitlines()
    short_demo = tmp_path / 'short.jsonl.gz'
    with gzip.open(short_demo, 'wt', encoding='utf-8') as recording:
        recording.write('\n'.join(lines[:41]) + '\n')
    mocker.patch.object(title, 'IDLE_SECONDS', 0.3)
    mocker.patch.object(
        intro,
        'INTRO_TIMELINE',
        (
            IntroCue(at_seconds=0.0, kind=CueKind.OVAL_FADE_IN),
            IntroCue(at_seconds=0.2, kind=CueKind.END),
        ),
    )
    mocker.patch.object(attract, 'attract_demo_path', return_value=short_demo)
    finished = mocker.spy(InnerGame, 'finish')

    def the_demo_played_to_its_end_matching() -> bool:
        """Return whether a demo finished at its end, matching its recording (not a fallback)."""
        return any(
            outcome.state is InnerGameState.ENDED and outcome.diverged is False
            for outcome in finished.spy_return_list
        )

    frames = 130
    session = tmp_path / 'idle.jsonl.gz'

    with running_scene(TitleScene) as manager:
        engine = manager.game_engine
        assert engine is not None
        engine.start_trace_recording(path=session)
        seen = []
        for _ in range(frames):
            step(manager, frames=1)
            seen.append(type(manager.active_scene).__name__)
        engine.stop_trace_recording()
        # As quitting does: the active scene is cleaned up, so the demo playing is finished
        manager.terminate()
    assert the_demo_played_to_its_end_matching()
    finished.reset_mock()
    # The loop, round once and into its second round: the demo and the intro take turns
    assert [name for name, _ in itertools.groupby(seen)][:6] == [
        'TitleScene',
        'AttractScene',
        'TitleScene',
        'IntroScene',
        'TitleScene',
        'AttractScene',
    ]

    with running_scene(
        TitleScene, extra_arguments=['--replay-trace', str(session), '--headless']
    ) as manager:
        engine = manager.game_engine
        assert engine is not None
        replay_sources = engine.replay_sources
        assert replay_sources is not None
        step(manager, frames=frames)
        replay_sources.finish_run()
        assert replay_sources.result.divergence is None
        manager.terminate()
    assert the_demo_played_to_its_end_matching()
    assert not [record for record in caplog.records if record.name == attract.LOG.name]


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once():
    """One Esc, pressed then let go, asks to quit once: on its release, as every scene does.

    Each half counts (``RunningGame.quits_asked_for_by``), so a press that quit as well would
    show (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with support.running_screen(scene_class=TitleScene) as (game, _scene):
        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (0, 1)
