"""The feature card: the placeholder screen a joined player's second start opens.

It shows FEATURE PRESENTATION and each joined player in their colour; a joined player's start
goes back to the title with everyone still joined; unplugging the last player goes back too.
"""

from __future__ import annotations

import importlib
import json
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.events import ControllerDeviceEvent
from glitchygames.fonts import font_manager
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites import AnimatedSprite
from tests.input.stand_in_devices import STAND_IN_PAD
from zombies_aint_my_neighbors.feature_card import CARD_SECONDS, FeatureCardScene
from zombies_aint_my_neighbors.neighborhood import NeighborhoodScene, stage_needs
from zombies_aint_my_neighbors.roster import PLAYER_COLOURS, JoinRoster
from zombies_aint_my_neighbors.run_state import NeighborKind, RunState
from zombies_aint_my_neighbors.sprite_kit import Part, PartKind
from zombies_aint_my_neighbors.title import TitleScene

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.running_game_support import RunningGame

support = importlib.import_module('src.games.zombies-aint-my-neighbors.tests.screen_support')
KEYBOARD = support.KEYBOARD
gamepad = support.gamepad
OPTIONS = {'input_mode': 'auto', 'no_unhandled_events': True}
# The mapped stand-in pad's identity, as a join records it
PAD = gamepad(STAND_IN_PAD.instance_id)


def card_for(roster: JoinRoster) -> FeatureCardScene:
    """Return a feature card for a roster, set up as the scene manager sets it up.

    Returns:
        The card.

    """
    card = FeatureCardScene(options=dict(OPTIONS), roster=roster)
    card.setup()
    return card


@pytest.fixture
def running() -> Generator[tuple[RunningGame, TitleScene]]:
    """The opening title, running in the engine's frame harness (``running_screen``).

    Yields:
        The running game and its title.

    """
    with support.running_screen(scene_class=TitleScene) as (game, title):
        yield game, title


@pytest.mark.draws_frames
def test_a_joined_players_second_start_begins_the_feature(running):
    """On the title, a start from a device that has joined opens the feature card."""
    game, title = running
    support.tap(game, support.KEYBOARD_START)

    game.key_down(pygame.K_RETURN)

    card = game.manager.active_scene
    assert isinstance(card, FeatureCardScene)
    assert card.roster == title.roster
    # Draw it: the switch left the screen black
    game.run_frame()


@pytest.mark.draws_frames
def test_an_unjoined_devices_first_start_only_joins(running):
    """A new device's first start joins it and never also begins the feature."""
    game, title = running
    support.tap(game, support.KEYBOARD_START)

    game.run_frame(support.pad_start())

    assert game.manager.active_scene is title
    assert title.next_scene is None
    assert support.joined_devices(title) == [KEYBOARD, PAD, None, None]


@pytest.mark.draws_frames
def test_a_pads_second_start_on_the_joystick_layer_begins_the_feature_too(running):
    """Beginning works from a pad in joystick mode as from the keyboard."""
    game, _title = running
    support.tap(game, support.JOYSTICK_START)

    game.run_frame(support.joystick_start())

    assert isinstance(game.manager.active_scene, FeatureCardScene)
    # Draw it: the switch left the screen black
    game.run_frame()


@pytest.mark.draws_frames
def test_the_card_shows_each_joined_player_in_their_colour():
    """Joined players' colours are on the card; the free slots' colours are not."""
    roster = JoinRoster.empty().join(device=KEYBOARD).join(device=gamepad(3))
    roster = roster.leave(device=KEYBOARD).join(device=gamepad(5)).join(device=KEYBOARD)
    # P1: pad 5, P2: pad 3, P3: keyboard; P4 free
    card = card_for(roster)

    screen = support.rendered(card)

    whole = screen.get_rect()
    for slot_index in (0, 1, 2):
        assert support.exact_colour_count(screen, whole, PLAYER_COLOURS[slot_index]) > 0
    assert support.exact_colour_count(screen, whole, PLAYER_COLOURS[3]) == 0


@pytest.mark.draws_frames
def test_a_joined_players_start_on_the_card_skips_to_the_neighborhood(running):
    """Start skips the card: straight to the neighborhood, everyone still joined."""
    game, _title = running
    card = support.begin_the_feature(game, support.KEYBOARD_START, support.PAD_START)
    assert support.joined_devices(card) == [KEYBOARD, PAD, None, None]

    game.run_frame(support.pad_start())

    yard = game.manager.active_scene
    assert isinstance(yard, NeighborhoodScene)
    assert yard.roster == card.roster
    # Draw it: the switch left the screen black
    game.run_frame()


def test_the_card_shows_for_two_seconds_then_the_neighborhood_begins():
    """A TV title card: FEATURE PRESENTATION for 2 s, then the show."""
    roster = JoinRoster.empty().join(device=KEYBOARD)
    card = card_for(roster)

    support.tick_to(card, seconds=CARD_SECONDS - 0.1)
    assert card.next_scene is None
    support.tick_to(card, seconds=CARD_SECONDS + 0.05)

    assert isinstance(card.next_scene, NeighborhoodScene)
    assert card.next_scene.roster == roster


@pytest.mark.draws_frames
def test_backspace_on_the_card_goes_back_to_the_title_with_everyone_joined(running):
    """Back (Backspace) returns to the title, so more players can join."""
    game, _title = running
    card = support.begin_the_feature(game, support.KEYBOARD_START, support.PAD_START)

    game.key_down(pygame.K_BACKSPACE)

    title = game.manager.active_scene
    assert isinstance(title, TitleScene)
    assert not title.opening
    assert title.roster == card.roster
    assert support.joined_devices(title) == [KEYBOARD, PAD, None, None]
    # Draw it: the switch left the screen black
    game.run_frame()


@pytest.mark.draws_frames
@pytest.mark.parametrize(
    ('start', 'back'),
    [
        (
            support.PAD_START,
            support.screen_pad_button(pad=STAND_IN_PAD, button=pygame.CONTROLLER_BUTTON_BACK),
        ),
        (
            support.JOYSTICK_START,
            support.screen_pad_button(
                pad=support.JOYSTICK_PAD, button=pygame.CONTROLLER_BUTTON_BACK
            ),
        ),
    ],
    ids=['controller', 'joystick'],
)
def test_a_pads_back_button_on_the_card_goes_back_to_the_title(running, start, back):
    """A pad's BACK does the same, on either layer."""
    game, _title = running
    support.begin_the_feature(game, start)

    game.run_frame(back)

    title = game.manager.active_scene
    assert isinstance(title, TitleScene)
    assert not title.opening
    # Draw it: the switch left the screen black
    game.run_frame()


@pytest.mark.draws_frames
def test_other_keys_on_the_card_do_nothing(running, mocker):
    """Only start and back steer the card."""
    game, _title = running
    card = support.begin_the_feature(game, support.KEYBOARD_START)
    pressed = mocker.spy(card, 'on_key_down_event')

    game.key_down(pygame.K_a)

    assert pressed.call_count == 1
    assert game.manager.active_scene is card
    assert card.next_scene is None


@pytest.mark.draws_frames
def test_an_unjoined_devices_start_on_the_card_does_nothing(running, mocker):
    """Only joined players control the card."""
    game, _title = running
    card = support.begin_the_feature(game, support.KEYBOARD_START)
    heard = [
        mocker.spy(card, support.screen_pad_handlers(pad=pad)[0])
        for pad in (STAND_IN_PAD, support.JOYSTICK_PAD)
    ]

    game.run_frame(support.pad_start(), support.joystick_start())

    assert [spy.call_count for spy in heard] == [1, 1]
    assert game.manager.active_scene is card
    assert card.next_scene is None


@pytest.mark.draws_frames
def test_unplugging_a_player_on_the_card_drops_them():
    """A joined pad unplugged on the card leaves the roster (Review Focus 3)."""
    with support.running_game(scene_class=FeatureCardScene, plugged_in_at_start=False) as (
        engine,
        card,
    ):
        assert isinstance(card, FeatureCardScene)
        support.plug_in_the_pad(engine)
        pad = gamepad(STAND_IN_PAD.instance_id)
        card.roster = JoinRoster.empty().join(device=KEYBOARD).join(device=pad)

        support.unplug_the_pad(engine)

        assert support.joined_devices(card) == [KEYBOARD, None, None, None]
        assert card.next_scene is None


@pytest.mark.draws_frames
def test_unplugging_the_last_player_on_the_card_returns_to_the_title():
    """With nobody left, the card goes back to the title (Review Focus 3)."""
    with support.running_game(scene_class=FeatureCardScene, plugged_in_at_start=False) as (
        engine,
        card,
    ):
        assert isinstance(card, FeatureCardScene)
        support.plug_in_the_pad(engine)
        card.roster = JoinRoster.empty().join(device=gamepad(STAND_IN_PAD.instance_id))

        support.unplug_the_pad(engine)

        assert isinstance(card.next_scene, TitleScene)
        assert not card.next_scene.opening
        assert card.next_scene.roster == JoinRoster.empty()


@pytest.mark.draws_frames
@pytest.mark.parametrize('input_mode', ['auto', 'joystick'])
def test_the_card_handles_raw_device_events(input_mode):
    """Plugging, remapping and unplugging a pad on the card raises nothing."""
    with support.running_game(
        scene_class=FeatureCardScene, input_mode=input_mode, plugged_in_at_start=False
    ) as (engine, _card):
        support.plug_in_the_pad(engine)
        engine.process_controller_event(
            ControllerDeviceEvent(
                pygame.CONTROLLERDEVICEREMAPPED, instance_id=STAND_IN_PAD.instance_id
            )
        )
        support.unplug_the_pad(engine)


def test_replay_arguments_rebuild_the_card_with_the_same_roster_through_json():
    """A replay rebuilds the card from its arguments as JSON gives them back."""
    roster = JoinRoster.empty().join(device=gamepad(1)).join(device=KEYBOARD)
    card = FeatureCardScene(options=dict(OPTIONS), roster=roster)

    arguments = json.loads(json.dumps(card.replay_arguments()))
    rebuilt = FeatureCardScene(options=dict(OPTIONS), **arguments)

    assert rebuilt.roster == roster


@pytest.mark.draws_frames
def test_the_card_renders_no_text_after_setup(mocker):
    """Every text image is made in setup() (decision 11)."""
    card = card_for(JoinRoster.empty().join(device=KEYBOARD))
    spy = mocker.spy(font_manager, 'render_line')

    support.tick_to(card, seconds=1.0)
    support.rendered(card)

    assert spy.call_count == 0


@pytest.mark.draws_frames
@pytest.mark.black_frame_expected(
    reason="the screens' base draws nothing on its black background: it has no sprites"
)
def test_a_screen_that_does_not_say_what_start_does_fails_loudly():
    """RosterScene's own start press raises: each screen must say what start means."""
    roster_scene = importlib.import_module('zombies_aint_my_neighbors.roster_scene')

    with (
        support.running_screen(scene_class=roster_scene.RosterScene) as (game, _screen),
        pytest.raises(NotImplementedError, match='RosterScene does not say what a start press'),
    ):
        game.key_down(pygame.K_RETURN)


def test_setting_the_card_up_again_after_a_pause_keeps_one_set_of_sprites():
    """Resuming from the pause screen sets the card up again; it makes no second set."""
    card = card_for(JoinRoster.empty().join(device=KEYBOARD))
    sprites_before = set(card.all_sprites.sprites())

    card.setup()

    assert set(card.all_sprites.sprites()) == sprites_before


def test_a_given_sprite_group_is_used():
    """A screen draws into the group it is given (the engine's, or a test's)."""
    group = pygame.sprite.LayeredDirty()

    card = FeatureCardScene(options=dict(OPTIONS), groups=group, roster=JoinRoster.empty())

    assert card.all_sprites is group


@pytest.mark.draws_frames
def test_the_card_returns_to_the_title_when_its_last_pad_left_during_a_pause():
    """Resuming the card after its only player's pad was unplugged on the pause screen.

    The engine tells the card of the unplug at the hand-back (``Scene.unpause``;
    bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md).
    """
    with support.running_screen(scene_class=TitleScene) as (game, _title):
        card = support.begin_the_feature(game, support.PAD_START)
        game.key_down(pygame.K_p)
        assert isinstance(game.manager.active_scene, PauseScene)

        game.run_frame(*support.the_pad_unplugged())
        game.key_down(pygame.K_SPACE)
        game.key_up(pygame.K_SPACE)

        assert support.joined_devices(card) == [None, None, None, None]
        title = game.manager.active_scene
        assert isinstance(title, TitleScene)
        assert not title.opening
        # Draw it: the switch left the screen black
        game.run_frame()


# The card between stages (feature plan 7)


def test_the_first_card_is_the_feature_presentation_and_starts_a_new_run():
    """From the title, no run yet: FEATURE PRESENTATION, then stage 1."""
    card = card_for(JoinRoster.empty().join(device=KEYBOARD))
    support.tick_to(card, seconds=CARD_SECONDS + 0.05)

    assert card.card_text == 'FEATURE PRESENTATION'
    assert isinstance(card.next_scene, NeighborhoodScene)
    assert card.next_scene.run == RunState.new_run()


def test_a_later_stages_card_names_the_stage_and_carries_the_run():
    """After a stage clear: STAGE 2, then the neighborhood with that run."""
    run = RunState.new_run().next_stage(rescued=(NeighborKind.PIZZA_TEEN,))
    card = FeatureCardScene(
        options=dict(OPTIONS), roster=JoinRoster.empty().join(device=KEYBOARD), run=run
    )
    card.setup()
    support.tick_to(card, seconds=CARD_SECONDS + 0.05)

    assert card.card_text == 'STAGE 2'
    assert isinstance(card.next_scene, NeighborhoodScene)
    assert card.next_scene.run == run


def test_replay_arguments_carry_the_run_through_json():
    """A replay starting on a stage's card gets its run back."""
    run = RunState.new_run().next_stage(rescued=(NeighborKind.LAWN_CHAIR_READER,))
    card = FeatureCardScene(options=dict(OPTIONS), roster=JoinRoster.empty(), run=run)

    arguments = json.loads(json.dumps(card.replay_arguments()))

    assert FeatureCardScene(options=dict(OPTIONS), **arguments).run == run


@pytest.mark.draws_frames
def test_back_on_a_later_stages_card_keeps_the_run():
    """Back between stages keeps the run; the title's next start brings back the same card.

    The owner, 2026-11-15: a new run there would dodge the shrinking pool.
    """
    roster = JoinRoster.empty().join(device=KEYBOARD)
    run = RunState.new_run().lose_life(slot_index=0).next_stage(rescued=(NeighborKind.PIZZA_TEEN,))
    with support.running_screen(scene_class=TitleScene) as (game, opening_title):
        # The card a cleared stage hands over to (the neighborhood's own hand-over)
        support.hand_over_to(
            game, FeatureCardScene(options=opening_title.options, roster=roster, run=run)
        )

        game.key_down(pygame.K_BACKSPACE)

        title = game.manager.active_scene
        assert isinstance(title, TitleScene)
        assert title.run == run
        game.key_up(pygame.K_BACKSPACE)
        game.key_down(pygame.K_RETURN)
        card = game.manager.active_scene
        assert isinstance(card, FeatureCardScene)
        assert card.run == run
        # Draw it: the switch left the screen black
        game.run_frame()


@pytest.mark.draws_frames
def test_back_on_the_first_card_leaves_the_title_to_start_afresh(running):
    """Before stage 1 nothing is lost: the title holds no run, and its card starts a new one."""
    game, _title = running
    support.begin_the_feature(game, support.KEYBOARD_START)

    game.key_down(pygame.K_BACKSPACE)

    title = game.manager.active_scene
    assert isinstance(title, TitleScene)
    assert title.run is None
    assert 'run' not in title.replay_arguments()
    # Draw it: the switch left the screen black
    game.run_frame()


def test_a_titles_kept_run_survives_its_replay_arguments():
    """A replay starting on that title gets the run back through JSON."""
    run = RunState.new_run().next_stage(rescued=(NeighborKind.LAWN_CHAIR_READER,))
    title = TitleScene(options=dict(OPTIONS), roster=JoinRoster.empty(), run=run)

    arguments = json.loads(json.dumps(title.replay_arguments()))

    assert TitleScene(options=dict(OPTIONS), **arguments).run == run


# Building the coming stage ahead (feature plan 9)


def coming_needs(card: FeatureCardScene):
    """Return the parts the card's coming stage takes.

    Returns:
        The needs.

    """
    return stage_needs(
        run=card.run, joined_slots={player.slot_index for player in card.roster.joined_players}
    )


def test_the_card_builds_the_coming_stage_before_it_ends():
    """By the card's last frame every sprite the stage takes is built, four players' kids too."""
    roster = JoinRoster.empty().join(device=KEYBOARD)
    for instance_id in (1, 2, 3):
        roster = roster.join(device=gamepad(instance_id))
    card = card_for(roster)

    support.tick_to(card, seconds=CARD_SECONDS - 0.1)

    assert card.next_scene is None
    assert card.kit.is_ready_for(needs=coming_needs(card))


def test_no_tick_of_the_card_builds_more_than_a_dozen_frames(mocker):
    """The card's build is spread so no frame stalls: a whole kid in one tick was 109 ms."""
    frames_built = mocker.spy(AnimatedSprite, '_create_toml_frame')
    card = card_for(JoinRoster.empty().join(device=KEYBOARD))
    largest = 0
    for _ in range(100):
        before = frames_built.call_count
        card.dt_tick(1 / 60)
        largest = max(largest, frames_built.call_count - before)

    assert frames_built.call_count > 12
    assert largest <= 12


def test_a_stage_begun_after_the_whole_card_loads_no_sprite_file(mocker):
    """The pause the stage's build was (0.34 s) is gone: the card built it all."""
    card = card_for(JoinRoster.empty().join(device=KEYBOARD))
    support.tick_to(card, seconds=CARD_SECONDS - 0.05)
    loads = mocker.spy(AnimatedSprite, '__init__')

    support.tick_to(card, seconds=CARD_SECONDS + 0.05)

    assert isinstance(card.next_scene, NeighborhoodScene)
    assert loads.call_count == 0


def test_a_later_stages_card_builds_its_own_neighbors():
    """Stage 2 with three Pizza Teens saved: the card builds three Pizza Teens, no Readers."""
    run = RunState.new_run().next_stage(rescued=(NeighborKind.PIZZA_TEEN,) * 3)
    card = FeatureCardScene(
        options=dict(OPTIONS), roster=JoinRoster.empty().join(device=KEYBOARD), run=run
    )
    card.setup()

    support.tick_to(card, seconds=CARD_SECONDS - 0.1)

    assert card.kit.ready(Part(kind=PartKind.NEIGHBOR, variant=NeighborKind.PIZZA_TEEN)) == 3
    assert card.kit.ready(Part(kind=PartKind.NEIGHBOR, variant=NeighborKind.LAWN_CHAIR_READER)) == 0


def test_the_card_gives_its_stage_the_kit_it_built():
    """The stage takes the sprites the card built: the same kit, handed over."""
    card = card_for(JoinRoster.empty().join(device=KEYBOARD))

    support.tick_to(card, seconds=CARD_SECONDS + 0.05)

    assert isinstance(card.next_scene, NeighborhoodScene)
    assert card.next_scene.kit is card.kit


def test_a_card_given_no_kit_makes_its_own():
    """From the title (or a replay's rebuild) a card starts an empty kit of its own."""
    first = card_for(JoinRoster.empty().join(device=KEYBOARD))
    second = card_for(JoinRoster.empty().join(device=KEYBOARD))

    assert first.kit is not second.kit
    assert first.kit.storage.sprites() == []


# The score is built while the game starts, never on the card (feature plan 11)


def compiles(card: FeatureCardScene) -> int:
    """Return how many sounds the card's audio engine has compiled so far.

    Returns:
        The count.

    """
    return card.scene_manager.audio.accountant.compile_count


def test_the_card_compiles_no_sound_from_start_to_end():
    """Four players' card shown to its end: the score was built while the game started."""
    roster = JoinRoster.empty().join(device=KEYBOARD)
    for instance_id in (1, 2, 3):
        roster = roster.join(device=gamepad(instance_id))
    card = card_for(roster)

    support.tick_to(card, seconds=CARD_SECONDS - 0.1)

    assert card.next_scene is None
    assert compiles(card) == 0


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once():
    """One Esc, pressed then let go, asks to quit once: on its release, as every scene does.

    Each half counts (``RunningGame.quits_asked_for_by``), so a press that quit as well would
    show (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with support.running_screen(scene_class=FeatureCardScene) as (game, _scene):
        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (0, 1)
