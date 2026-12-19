"""Tests for the voice table: allocation, stealing, time, pause, buses and pan (impl spec 7)."""

import logging
import math

import numpy as np
import pygame
import pytest

from glitchygames.audio.buses import BusTree
from glitchygames.audio.route import set_audible
from glitchygames.audio.voices import (
    SILENT_UNTIL_THE_GAINS,
    SoundHandle,
    VoiceCounters,
    constant_power_gains,
)
from glitchygames.checks import MissingValueError
from glitchygames.engine_context import EngineContext
from tests.audio.library_support import stop_mixer
from tests.audio.voice_support import (
    FRAME_SECONDS,
    GAME_SCENE,
    OTHER_SCENE,
    START_CALLS,
    RecordingChannel,
    StartWatchingChannel,
    advance_frames,
    baked_sound,
    calls_named,
    make_table,
    play,
    start_calls,
    start_reserved_mixer,
    unreserved_buses,
    volumes_set,
)

ONE_SECOND_SOUND_SECONDS = 1.0


@pytest.fixture(autouse=True)
def _mixer_stopped_afterwards():
    """Stop the mixer after each test so the harness restarts it with the run's format."""
    yield
    stop_mixer()


@pytest.fixture
def partition():
    """The default partition (4 live, 32 library, 8 legacy) on a fresh stereo mixer.

    Returns:
        The partition.
    """
    return start_reserved_mixer()


@pytest.fixture
def table(partition):
    """A voice table over the default partition and the default buses.

    Returns:
        The table.
    """
    return make_table(partition)


@pytest.fixture
def channel_calls(mocker):
    """Record every call the voice table makes on a mixer channel (the channels stay real).

    Returns:
        The list of (channel index, call, arguments).
    """
    RecordingChannel.calls.clear()
    mocker.patch('pygame.mixer.Channel', RecordingChannel)
    return RecordingChannel.calls


@pytest.fixture
def plays_watched(mocker):
    """Note each channel's state around every play the voice table makes (the channels stay real).

    Returns:
        The list of ``ChannelAtAPlay`` notes, oldest first.
    """
    RecordingChannel.calls.clear()
    StartWatchingChannel.plays.clear()
    mocker.patch('pygame.mixer.Channel', StartWatchingChannel)
    return StartWatchingChannel.plays


@pytest.fixture
def one_second_sound():
    """A sound exactly one second long.

    Returns:
        The sound.
    """
    return baked_sound(seconds=ONE_SECOND_SOUND_SECONDS)


# --- Pan ---


def test_constant_power_pan_keeps_power_within_a_tenth_of_a_db():
    """left² + right² is the same everywhere across the pan range (impl spec 7.2)."""
    powers = [
        sum(side**2 for side in constant_power_gains(pan=pan, gain=1.0))
        for pan in np.linspace(-1, 1, 21)
    ]

    assert 10 * np.log10(max(powers) / min(powers)) <= 0.1


def test_constant_power_pan_is_minus_three_db_at_the_centre_and_one_sided_at_the_ends():
    """θ = (pan + 1)·π/4: centre is cos(π/4) on both sides, the ends one side only."""
    left, right = constant_power_gains(pan=0.0, gain=1.0)
    hard_left = constant_power_gains(pan=-1.0, gain=0.5)
    hard_right = constant_power_gains(pan=1.0, gain=0.5)

    assert math.isclose(left, math.sqrt(0.5))
    assert math.isclose(right, math.sqrt(0.5))
    assert math.isclose(hard_left[0], 0.5)
    assert math.isclose(hard_left[1], 0.0, abs_tol=1e-12)
    assert math.isclose(hard_right[0], 0.0, abs_tol=1e-12)
    assert math.isclose(hard_right[1], 0.5)


# --- Allocation ---


def test_a_play_takes_the_lowest_free_library_channel_and_sets_its_gains(
    table, channel_calls, one_second_sound
):
    """Channel(4) starts the sound at its gains (``start_at_gains``, impl spec 7.2).

    Stopped and held at volume 0, played with ``loops=0``, then given set_volume(left, right).
    """
    play(table, one_second_sound, owner=GAME_SCENE, pan=-1.0)

    assert [(index, kind) for index, kind, _ in channel_calls] == start_calls(4)
    assert calls_named(channel_calls, 'set_volume')[0] == (4, (SILENT_UNTIL_THE_GAINS,))
    play_arguments = calls_named(channel_calls, 'play')[0][1]
    assert play_arguments[0] is one_second_sound.mixer_sound()
    assert play_arguments[1] == 0
    left, right = volumes_set(channel_calls)[0][1]
    assert math.isclose(left, 1.0)
    assert math.isclose(right, 0.0, abs_tol=1e-12)


START_SOUND_SECONDS = 1.0
# The frame-time fade a channel is still fading for on the device when the table reuses it
DEVICE_FADE_SECONDS = 2.0


def _start_on_an_idle_channel(*, mixer_channels):
    """A play on a channel nothing played on yet."""
    table = make_table(mixer_channels, buses=unreserved_buses())
    play(table, baked_sound(seconds=START_SOUND_SECONDS), owner=GAME_SCENE, pan=-0.5)


def _start_on_a_channel_the_device_still_plays(*, mixer_channels):
    """A play on a channel whose ended voice (by played time) the device still plays (R30)."""
    table = make_table(mixer_channels, buses=unreserved_buses())
    sound = baked_sound(seconds=START_SOUND_SECONDS)
    play(table, sound, owner=GAME_SCENE)
    advance_frames(table, count=round(START_SOUND_SECONDS / FRAME_SECONDS))
    play(table, sound, owner=GAME_SCENE, pan=0.5)


def _start_on_a_channel_the_device_still_fades(*, mixer_channels):
    """A play on a channel whose stopped voice's fade ran out in frame time, not on the device.

    The device fades over ``DEVICE_FADE_SECONDS`` of real time, far longer than the test runs, and
    SDL_mixer puts a fading channel's volume back to its level before the fade when the fade ends
    (``Mix_Volume(i, fade_volume_reset)``), so a mute set before the play would not hold.
    """
    table = make_table(mixer_channels, buses=unreserved_buses())
    sound = baked_sound(seconds=START_SOUND_SECONDS * 10)
    play(table, sound, owner=GAME_SCENE).stop(fade=DEVICE_FADE_SECONDS)
    advance_frames(table, count=round(DEVICE_FADE_SECONDS / FRAME_SECONDS) + 1)
    play(table, sound, owner=GAME_SCENE, volume=0.5)


def _start_after_a_steal(*, mixer_channels):
    """The waiting stealer's play on the next advance, after its victim's 10 ms fadeout."""
    table = make_table(mixer_channels, buses=unreserved_buses())
    sound = baked_sound(seconds=START_SOUND_SECONDS)
    play(table, sound, owner=GAME_SCENE)
    play(table, sound, owner=GAME_SCENE)
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())


@pytest.mark.parametrize(
    'start',
    [
        _start_on_an_idle_channel,
        _start_on_a_channel_the_device_still_plays,
        _start_on_a_channel_the_device_still_fades,
        _start_after_a_steal,
    ],
)
def test_a_starting_voice_is_silent_on_its_channel_until_its_gains_are_set(plays_watched, start):
    """No chunk the mixer mixes between a voice's play and its gains is louder than the gains.

    pygame-ce's two-argument ``set_volume`` is a pan effect SDL_mixer drops at a play, so a chunk
    mixed after the play and before the gains plays at the channel's one-argument volume on both
    sides. CircleCI's Windows job 8588 recorded three such chunks at gain 1.0 where the gains were
    0.71 (bugs/2026-11-24-channel-fade-step-off-a-chunk-boundary-on-windows.md). So the channel is
    idle (no fade left to put its volume back) and at volume 0 when the play lands, and still at
    0 after it: a late caller's start is late and silent, never loud. The volumes here are read
    faster than a chunk, so the stop is pinned by ``busy_before`` only (on a channel the device
    still plays without fading, the stop is the helper's rule rather than a need); its audible
    outcome, a running fade undoing the mute, is pinned on real audio by test_channel_fades.py's
    ``test_a_start_stalled_on_a_channel_still_fading_is_never_louder_than_its_gains``.
    """
    mixer_channels = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)

    start(mixer_channels=mixer_channels)

    last_play = plays_watched[-1]
    assert (last_play.busy_before, last_play.volume_before, last_play.volume_after) == (
        False,
        0.0,
        0.0,
    ), plays_watched
    # Every play the table made held its channel silent the same way
    assert all(seen.volume_after == 0.0 for seen in plays_watched), plays_watched


def test_a_looping_play_loops_forever_on_the_device(table, channel_calls, one_second_sound):
    """loop=True plays with loops=-1."""
    play(table, one_second_sound, owner=GAME_SCENE, loop=True)

    assert calls_named(channel_calls, 'play')[0][1][1] == -1


def test_every_play_goes_through_compile_for_play(partition):
    """The library compiles (cache none) or touches the LRU (cache ram) at every play."""
    compiled_sound = baked_sound(seconds=0.5, name='compiled')
    requested = []

    def compile_for_play(sound):
        requested.append(sound)
        return compiled_sound

    table = make_table(partition, compile_for_play=compile_for_play)
    asked_for = baked_sound(seconds=0.5, name='asked')

    play(table, asked_for, owner=GAME_SCENE)
    play(table, asked_for, owner=GAME_SCENE)

    assert requested == [asked_for, asked_for]
    assert table.is_playing_sound(compiled_sound)
    assert not table.is_playing_sound(baked_sound(seconds=0.5, name='other'))


def test_one_sound_played_many_times_is_many_voices(table, one_second_sound):
    """Stopping one play of a sound leaves its other plays alone."""
    handles = [play(table, one_second_sound, owner=GAME_SCENE) for _ in range(3)]

    handles[0].stop()

    assert [handle.is_playing for handle in handles[1:]] == [True, True]
    assert handles[0].is_playing is False


def test_a_channel_still_fading_on_the_device_is_skipped(table, one_second_sound):
    """A table-free channel whose device is still busy (a fade) is not used (impl spec 7.1)."""
    first = play(table, one_second_sound, owner=GAME_SCENE)
    # A five-second fade: the device is still fading when the table's time has run it out
    first.stop(fade=5.0)
    advance_frames(table, count=301)

    second = play(table, one_second_sound, owner=GAME_SCENE)

    assert table.snapshot()[4].state == 'idle'
    assert table.snapshot()[5].state == 'playing'
    assert second.slot == 1


def test_an_unknown_bus_is_a_key_error(table, one_second_sound):
    """The bus is looked up in the tree."""
    with pytest.raises(KeyError, match='sfx'):
        play(table, one_second_sound, owner=GAME_SCENE, bus='sfx')


@pytest.mark.parametrize(
    ('argument', 'value'),
    [('volume', -1.0), ('volume', 1.5), ('pan', 3.0), ('pan', math.nan), ('priority', 101)],
)
def test_an_invalid_playback_argument_is_a_value_error(table, one_second_sound, argument, value):
    """Volume 0-1, pan -1-1, priority 0-100; the message names the parameter."""
    with pytest.raises(ValueError, match=argument):
        play(table, one_second_sound, owner=GAME_SCENE, **{argument: value})


def test_without_a_mixer_a_play_is_a_silent_handle_and_one_warning(caplog, one_second_sound):
    """AUD-FUNC-006: no mixer, no channels: handles answer False and one warning is logged."""
    stop_mixer()
    from glitchygames.audio.voices import reserve_channels

    table = make_table(reserve_channels(live_pool=4, library_channels=32, legacy_channels=8))

    with caplog.at_level(logging.WARNING, logger='game.audio.voices'):
        first = play(table, one_second_sound, owner=GAME_SCENE)
        second = play(table, one_second_sound, owner=GAME_SCENE)

    assert [first.is_playing, second.is_playing, first.stop(), first.set_pan(0.5)] == [
        False,
        False,
        False,
        False,
    ]
    assert len([record for record in caplog.records if 'no mixer' in record.message]) == 1
    assert table.counters == VoiceCounters(steals=0, delayed_plays=0, dropped_plays=0)


def test_a_sound_without_samples_for_the_mixer_is_silent(table):
    """A sound the compile step left uncompiled has no pygame sound: a silent handle."""
    uncompiled = baked_sound(seconds=0.5)
    uncompiled.release()

    handle = play(table, uncompiled, owner=GAME_SCENE)

    assert handle.is_playing is False


# --- Stealing ---


def _steal_run():
    """Fill four channels with a mix of voices, then play more; return what survived.

    Returns:
        Which handles still play, by label, and the table's counters.
    """
    partition = start_reserved_mixer(live_pool=0, library_channels=4, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=2.0)
    loop_sound = baked_sound(seconds=0.5)
    handles = {
        'old_low': play(table, sound, owner=GAME_SCENE, priority=10),
        'new_low': play(table, sound, owner=GAME_SCENE, priority=10),
        'releasing_high': play(table, loop_sound, owner=GAME_SCENE, priority=40, loop=True),
        'high': play(table, sound, owner=GAME_SCENE, priority=60),
    }
    handles['releasing_high'].release()
    order = []
    for label in ('first', 'second', 'third'):
        handles[label] = play(table, sound, owner=GAME_SCENE, priority=50)
        order.append({name: handle.is_playing for name, handle in handles.items()})
    advance_frames(table, count=1)
    return order, table.counters


def test_stealing_is_deterministic_and_prefers_releasing_low_priority_old_voices():
    """AUD-MIX-003: releasing first, then lowest priority, then oldest; never a higher priority."""
    runs = []
    for _ in range(3):
        runs.append(_steal_run())
        stop_mixer()

    assert runs[0] == runs[1] == runs[2]
    order, counters = runs[0]
    assert order[0] == {
        'old_low': True,
        'new_low': True,
        'releasing_high': False,
        'high': True,
        'first': True,
    }
    assert order[1]['old_low'] is False
    assert order[1]['new_low'] is True
    assert order[2]['new_low'] is False
    assert order[2]['high'] is True
    assert counters == VoiceCounters(steals=3, delayed_plays=3, dropped_plays=0)


def test_a_play_nothing_can_be_stolen_for_is_dropped_and_counted():
    """Every voice outranks the new play: it is dropped, never an exception (feature spec 6.2)."""
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    keepers = [play(table, sound, owner=GAME_SCENE, priority=90) for _ in range(2)]

    dropped = play(table, sound, owner=GAME_SCENE, priority=20)

    assert dropped.is_playing is False
    assert dropped.stop() is False
    assert all(handle.is_playing for handle in keepers)
    assert table.counters.dropped_plays == 1


def test_a_stolen_channel_fades_for_ten_ms_and_the_stealer_starts_next_frame(channel_calls):
    """Steal: fadeout(10) and the channel is fading; the waiting play starts on the next advance."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    victim = play(table, sound, owner=GAME_SCENE)
    channel_calls.clear()

    stealer = play(table, sound, owner=GAME_SCENE)

    assert victim.is_playing is False
    assert stealer.is_playing is True
    assert [(index, kind) for index, kind, _ in channel_calls] == [(0, 'fadeout')]
    assert calls_named(channel_calls, 'fadeout')[0][1] == (10,)
    assert table.snapshot()[0].state == 'fading'
    assert table.counters.delayed_plays == 1

    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())

    assert [kind for _, kind, _ in channel_calls[1:]] == list(START_CALLS)
    assert table.snapshot()[0].state == 'playing'
    # The waiting frame is not played time: the voice starts at 0 when it starts
    advance_frames(table, count=59)
    assert stealer.is_playing is True
    advance_frames(table, count=1)
    assert stealer.is_playing is False


def test_a_stolen_channel_is_recent_for_ten_frames_then_forgotten():
    """The table remembers each steal for 10 advances (the debug panel's flash), boundedly."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=5.0)
    play(table, sound, owner=GAME_SCENE)
    assert table.recently_stolen_channels() == frozenset()

    play(table, sound, owner=GAME_SCENE)

    assert table.recently_stolen_channels() == frozenset({partition.library[0]})
    advance_frames(table, count=9)
    assert table.recently_stolen_channels() == frozenset({partition.library[0]})
    advance_frames(table, count=1)
    assert table.recently_stolen_channels() == frozenset()


def test_a_channel_still_fading_in_the_table_is_not_free_whatever_the_device_says(
    channel_calls,
):
    """R30: a stopped voice's channel is not free until its fade ends in frame time.

    A play steals even when the device has already finished that fade: the table alone decides.
    """
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    stopped = play(table, sound, owner=GAME_SCENE)
    playing = play(table, sound, owner=GAME_SCENE)
    stopped.stop(fade=0.5)
    pygame.mixer.Channel(0).stop()  # the device finished that fade early
    channel_calls.clear()

    newcomer = play(table, sound, owner=GAME_SCENE)

    assert [playing.is_playing, newcomer.is_playing] == [False, True]
    assert [(index, kind) for index, kind, _ in channel_calls] == [(1, 'fadeout')]
    assert table.counters == VoiceCounters(steals=1, delayed_plays=1, dropped_plays=0)


def test_voices_ended_by_played_time_free_their_channels_while_the_device_still_plays(
    channel_calls,
):
    """R30: voices ended by played time free their channels; nothing is stolen.

    The device is still busy on those channels; the plays take them anyway, cutting at most one
    device buffer of the ended voices' tails.
    """
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    ended = [play(table, sound, owner=GAME_SCENE) for _ in range(2)]
    advance_frames(table, count=60)
    device_busy = [pygame.mixer.Channel(index).get_busy() for index in (0, 1)]
    channel_calls.clear()

    newcomers = [play(table, sound, owner=GAME_SCENE) for _ in range(2)]

    assert device_busy == [True, True]
    assert [handle.is_playing for handle in ended] == [False, False]
    assert [handle.is_playing for handle in newcomers] == [True, True]
    assert [(index, kind) for index, kind, _ in channel_calls] == start_calls(0) + start_calls(1)
    assert table.counters == VoiceCounters(steals=0, delayed_plays=0, dropped_plays=0)


def test_stopped_handles_answer_false_at_once_while_the_channel_fades(table, one_second_sound):
    """R31: is_playing is False right after stop() or cancel(); the channel stays fading."""
    stopped = play(table, one_second_sound, owner=GAME_SCENE)
    cancelled = play(table, one_second_sound, owner=GAME_SCENE)

    stopped.stop()
    cancelled.cancel()

    assert [stopped.is_playing, cancelled.is_playing] == [False, False]
    assert [state.state for state in table.snapshot()[4:6]] == ['fading', 'fading']


def test_a_stealer_its_steal_brings_under_its_reservation_plays_at_once(channel_calls):
    """Impl spec 7.1 step 2: after the steal, a channel its bus may now use is taken at once."""
    partition = start_reserved_mixer(live_pool=0, library_channels=3, legacy_channels=8)
    buses = BusTree()
    buses['music'].reserved_channels = 1
    table = make_table(partition, buses=buses)
    sound = baked_sound(seconds=1.0)
    clicks = [play(table, sound, owner=GAME_SCENE, bus='ui', priority=80) for _ in range(2)]
    channel_calls.clear()

    # ui is at its reservation and the free channel is music's, so the third click steals the
    # oldest click; ui is then under its reservation and may take the free channel at once
    third = play(table, sound, owner=GAME_SCENE, bus='ui', priority=80)

    assert [clicks[0].is_playing, clicks[1].is_playing, third.is_playing] == [False, True, True]
    assert [(index, kind) for index, kind, _ in channel_calls] == [
        (0, 'fadeout'),
        *start_calls(2),
    ]
    assert table.counters == VoiceCounters(steals=1, delayed_plays=0, dropped_plays=0)
    assert [state.state for state in table.snapshot()[:3]] == ['fading', 'playing', 'playing']


def test_the_ui_reservation_is_never_starved_by_an_effects_storm(table):
    """100 effects plays at top priority still leave ui (and music) their reserved channels."""
    sound = baked_sound(seconds=1.0)
    storm = [play(table, sound, owner=GAME_SCENE, priority=100) for _ in range(100)]

    click = play(table, sound, owner=GAME_SCENE, bus='ui', priority=80)
    second_click = play(table, sound, owner=GAME_SCENE, bus='ui', priority=80)
    music = play(table, sound, owner=GAME_SCENE, bus='music', priority=90)

    # 28 voices take the channels left over, 28 more steal them (waiting a frame), then nothing
    # playing is left to steal and the remaining 44 are dropped
    assert sum(handle.is_playing for handle in storm) == 28
    assert [click.is_playing, second_click.is_playing, music.is_playing] == [True, True, True]
    assert table.counters == VoiceCounters(steals=28, delayed_plays=28, dropped_plays=44)


def test_a_voice_on_a_bus_at_its_reservation_is_not_stolen_by_another_bus():
    """Stealing a ui voice would drop ui under its reservation, so an effects play is dropped."""
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    buses = BusTree()
    buses['music'].reserved_channels = 0
    table = make_table(partition, buses=buses)
    sound = baked_sound(seconds=1.0)
    clicks = [play(table, sound, owner=GAME_SCENE, bus='ui', priority=0) for _ in range(2)]

    effect = play(table, sound, owner=GAME_SCENE, priority=100)

    assert effect.is_playing is False
    assert all(handle.is_playing for handle in clicks)
    assert table.counters.dropped_plays == 1


# --- Time, pause and silence ---


def test_is_playing_follows_played_time_not_the_device(table, one_second_sound):
    """A one-second voice plays for exactly 60 frames of 1/60 s, whatever the device says."""
    handle = play(table, one_second_sound, owner=GAME_SCENE)
    pygame.mixer.Channel(4).stop()

    advance_frames(table, count=59)
    still_playing = handle.is_playing
    advance_frames(table, count=1)

    assert still_playing is True
    assert handle.is_playing is False
    assert table.snapshot()[4].state == 'idle'


def test_a_paused_voice_is_never_reaped_or_reused(table, one_second_sound, channel_calls):
    """Impl spec 7.3: a paused owner's voice keeps its channel and place while it waits."""
    handle = play(table, one_second_sound, owner=GAME_SCENE)

    advance_frames(table, count=300, paused_owners={GAME_SCENE})
    other = play(table, one_second_sound, owner=OTHER_SCENE)

    assert handle.is_playing
    assert other.slot != handle.slot
    assert table.snapshot()[4].state == 'paused'
    assert calls_named(channel_calls, 'pause') == [(4, ())]


def test_a_paused_voice_is_never_stolen():
    """Stealing considers playing voices only; a held voice keeps its channel."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    held = play(table, sound, owner=GAME_SCENE, priority=0)
    advance_frames(table, count=1, paused_owners={GAME_SCENE})

    newcomer = play(table, sound, owner=OTHER_SCENE, priority=100)

    assert held.is_playing is True
    assert newcomer.is_playing is False
    assert table.counters.dropped_plays == 1


def test_a_resumed_voice_plays_out_its_remaining_time(table, one_second_sound, channel_calls):
    """Pause stops the voice's time; resume unpauses the channel and the time goes on."""
    handle = play(table, one_second_sound, owner=GAME_SCENE)
    advance_frames(table, count=30)
    advance_frames(table, count=100, paused_owners={GAME_SCENE})

    advance_frames(table, count=1)
    advance_frames(table, count=28)
    before_end = handle.is_playing
    advance_frames(table, count=1)

    assert before_end is True
    assert handle.is_playing is False
    assert calls_named(channel_calls, 'unpause') == [(4, ())]


def test_silenced_keeps_the_voice_its_generation_and_its_played_time(table, one_second_sound):
    """FrameSilencer stopped the channel; the voice still ends by frame time (impl 7.3).

    A silenced frame must not change what the game sees: its handle plays on until its played
    time reaches the sound's length, as in the run that was not silenced.
    """
    handle = play(table, one_second_sound, owner=GAME_SCENE)
    other = play(table, one_second_sound, owner=GAME_SCENE)
    pygame.mixer.Channel(4).stop()

    table.silenced(4)
    table.silenced(0)
    table.silenced(40)

    assert handle.is_playing is True
    assert other.is_playing is True
    assert table.voice_count == 2
    # Only the channel is quiet: the debug panel shows it idle
    assert table.snapshot()[4].state == 'idle'
    assert table.snapshot()[5].state == 'playing'
    advance_frames(table, count=59)
    assert handle.is_playing is True
    advance_frames(table, count=1)
    assert handle.is_playing is False
    assert other.is_playing is False


def _steal_after_one_frame(*, silenced: bool) -> tuple[bool, bool, VoiceCounters]:
    """Play on a one-channel table, maybe silence it, advance a frame, then play again.

    Returns:
        Whether the first and second plays' handles are playing, and the counters.
    """
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    first = play(table, sound, owner=GAME_SCENE)
    if silenced:
        pygame.mixer.Channel(0).stop()
        table.silenced(0)
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())
    second = play(table, sound, owner=GAME_SCENE)
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())
    return first.is_playing, second.is_playing, table.counters


def test_a_steal_after_a_silenced_frame_matches_the_run_that_was_not_silenced():
    """The steal decision follows the table, not the silenced device (impl spec 7.3)."""
    silenced_run = _steal_after_one_frame(silenced=True)
    unsilenced_run = _steal_after_one_frame(silenced=False)

    assert silenced_run == unsilenced_run
    assert silenced_run == (
        False,
        True,
        VoiceCounters(steals=1, delayed_plays=1, dropped_plays=0),
    )


def test_a_silenced_waiting_channel_still_starts_its_play(channel_calls):
    """A play waiting for its stolen channel starts on the next advance, silenced or not."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    stolen = play(table, sound, owner=GAME_SCENE)
    waiting = play(table, sound, owner=GAME_SCENE)

    table.silenced(0)
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())

    assert stolen.is_playing is False
    assert waiting.is_playing is True
    assert table.snapshot()[0].state == 'playing'
    assert len(calls_named(channel_calls, 'play')) == 2


def test_a_silenced_fading_channel_stays_fading_until_its_fade_runs_out_in_frame_time():
    """A channel the silencer stopped mid-fade is free only once its fade ran out (R30)."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    play(table, sound, owner=GAME_SCENE).stop(fade=0.05)

    table.silenced(0)

    # Still fading for the table, with no voice to steal: the play is dropped, as unsilenced
    assert play(table, sound, owner=GAME_SCENE).is_playing is False
    assert table.counters.dropped_plays == 1
    advance_frames(table, count=3)
    assert play(table, sound, owner=GAME_SCENE).is_playing is True


@pytest.mark.parametrize('loop', [True, False])
def test_a_zero_length_sound_is_never_handed_to_the_device(table, channel_calls, loop):
    """A sound with no samples gets the silent handle and no channel call, looping or not.

    SDL_mixer's mixing thread can loop forever on, or crash with, a zero-length chunk (an xdist
    worker died on one), so the table never gives the device an empty sound.
    """
    handle = play(table, baked_sound(seconds=0.0), owner=GAME_SCENE, loop=loop)

    assert handle == SoundHandle(slot=-1, generation=-1)
    assert handle.table is table
    assert handle.is_playing is False
    assert handle.release() is False
    assert channel_calls == []
    assert table.voice_count == 0
    assert table.counters == VoiceCounters(steals=0, delayed_plays=0, dropped_plays=1)


class _EqualToEveryOwner:
    """An owner equal to every other object: owners are compared by identity, never ``==``."""

    def __eq__(self, other: object) -> bool:
        return True

    __hash__ = object.__hash__


def test_owners_are_compared_by_identity_for_stopping_and_pausing(table, one_second_sound):
    """An owner equal to another but not it neither stops nor pauses that owner's voices."""
    owner = _EqualToEveryOwner()
    lookalike = _EqualToEveryOwner()
    handle = play(table, one_second_sound, owner=owner)

    table.stop_owner(lookalike)
    advance_frames(table, count=1, paused_owners=[lookalike])

    assert handle.is_playing is True
    assert table.snapshot()[4].state == 'playing'
    advance_frames(table, count=1, paused_owners=[owner])
    assert table.snapshot()[4].state == 'paused'
    advance_frames(table, count=1, paused_owners=[lookalike])
    assert table.snapshot()[4].state == 'playing'
    table.stop_owner(owner)
    assert handle.is_playing is False


def test_a_waiting_play_of_a_paused_owner_starts_paused(channel_calls):
    """A play waiting for its stolen channel starts on the next advance, paused if its owner is."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    sound = baked_sound(seconds=1.0)
    play(table, sound, owner=OTHER_SCENE)
    waiting = play(table, sound, owner=GAME_SCENE)

    advance_frames(table, count=100, paused_owners={GAME_SCENE})

    assert waiting.is_playing is True
    assert table.snapshot()[0].state == 'paused'
    assert [kind for _, kind, _ in channel_calls][-3:] == ['play', 'set_volume', 'pause']


# --- Owners and shutdown ---


def test_stop_owner_fades_its_voices_but_not_persisting_ones(
    table, one_second_sound, channel_calls
):
    """Scene clean-up: the owner's voices fade over 50 ms; persist=True voices play on."""
    scene_voice = play(table, one_second_sound, owner=GAME_SCENE)
    persisting = play(table, one_second_sound, owner=GAME_SCENE, persist=True)
    other_scene = play(table, one_second_sound, owner=OTHER_SCENE)

    table.stop_owner(GAME_SCENE)

    assert [scene_voice.is_playing, persisting.is_playing, other_scene.is_playing] == [
        False,
        True,
        True,
    ]
    assert calls_named(channel_calls, 'fadeout') == [(4, (50,))]
    assert table.snapshot()[4].state == 'fading'
    advance_frames(table, count=3)
    assert table.snapshot()[4].state == 'idle'


def test_close_fades_every_voice_and_refuses_later_plays(table, one_second_sound, channel_calls):
    """Shutdown fades all voices, persisting ones too; plays after close are silent."""
    handles = [
        play(table, one_second_sound, owner=GAME_SCENE, persist=True),
        play(table, one_second_sound, owner=None),
    ]

    table.close()
    late = play(table, one_second_sound, owner=GAME_SCENE)

    assert [handle.is_playing for handle in handles] == [False, False]
    assert late.is_playing is False
    assert calls_named(channel_calls, 'fadeout') == [(4, (50,)), (5, (50,))]
    assert table.counters.dropped_plays == 0


def test_is_playing_sound_spares_fading_sounds_from_eviction(table, one_second_sound):
    """The device still reads a fading voice's samples, so the library must not drop them."""
    handle = play(table, one_second_sound, owner=GAME_SCENE)
    handle.stop(fade=0.05)

    fading = table.is_playing_sound(one_second_sound)
    advance_frames(table, count=3)

    assert fading is True
    assert table.is_playing_sound(one_second_sound) is False


# --- Buses ---


def test_bus_volume_applies_to_playing_channels(partition, channel_calls, one_second_sound):
    """A bus change re-applies left/right gains to that bus's playing voices on the next advance."""
    buses = BusTree()
    table = make_table(partition, buses=buses)
    play(table, one_second_sound, owner=GAME_SCENE, volume=0.8)
    play(table, one_second_sound, owner=GAME_SCENE, bus='ui')
    channel_calls.clear()

    buses['effects'].volume = 0.5
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())

    volume_calls = volumes_set(channel_calls)
    assert [index for index, _ in volume_calls] == [4, 5]
    expected = constant_power_gains(pan=0.0, gain=0.8 * 0.5)
    assert all(map(math.isclose, volume_calls[0][1], expected, strict=True))
    unchanged = constant_power_gains(pan=0.0, gain=1.0)
    assert all(map(math.isclose, volume_calls[1][1], unchanged, strict=True))


def test_solo_mutes_non_soloed_siblings_on_the_device(partition, channel_calls, one_second_sound):
    """Soloing ui sets the effects voice's gains to zero."""
    buses = BusTree()
    table = make_table(partition, buses=buses)
    play(table, one_second_sound, owner=GAME_SCENE)
    play(table, one_second_sound, owner=GAME_SCENE, bus='ui')
    channel_calls.clear()

    buses['ui'].solo = True
    table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())

    gains = dict(volumes_set(channel_calls))
    assert gains[4] == (0.0, 0.0)
    assert math.isclose(gains[5][0], math.sqrt(0.5))


def test_a_bus_change_reaches_a_paused_voice_too(partition, channel_calls, one_second_sound):
    """A held voice resumes at the bus's new gain: the change reaches its paused channel."""
    buses = BusTree()
    table = make_table(partition, buses=buses)
    play(table, one_second_sound, owner=GAME_SCENE)
    advance_frames(table, count=1, paused_owners={GAME_SCENE})
    channel_calls.clear()

    buses['effects'].mute = True
    advance_frames(table, count=1, paused_owners={GAME_SCENE})

    assert channel_calls == [(4, 'set_volume', (0.0, 0.0))]


def test_silencing_an_idle_library_channel_changes_nothing(table, one_second_sound):
    """The silencer stops every channel; an idle one keeps its generation, so handles hold."""
    handle = play(table, one_second_sound, owner=GAME_SCENE)

    table.silenced(5)

    assert handle.is_playing is True
    assert table.snapshot()[5].state == 'idle'


# --- A silent context (Arcade sub-plan 4, decision 3) ---


def _play_every_kind_of_mixer_call(table, *, buses) -> list[tuple[object, ...]]:
    """Drive a three-channel table through every mixer call it makes, frame by frame.

    Plays, a release, volume and pan changes, a volume fade, a bus change, a pause and resume, a
    stop while paused, a steal with its delayed play, a dropped play, a stop, a cancel and the
    close.

    Returns:
        Per frame, what the game sees: each handle's ``is_playing``, the counters and the voices.
    """
    looping = play(table, baked_sound(seconds=0.25), owner=GAME_SCENE, loop=True)
    short = play(table, baked_sound(seconds=0.1), owner=GAME_SCENE)
    held = play(table, baked_sound(seconds=1.0), owner=OTHER_SCENE)
    handles = [looping, short, held]
    seen: list[tuple[object, ...]] = []
    for frame in range(40):
        if frame == 1:
            looping.set_volume(0.5)
            looping.set_pan(-0.5)
            short.set_volume(0.25, fade=0.05)
        elif frame == 2:
            buses['effects'].volume = 0.5
            looping.release()
        elif frame == 6:
            held.stop()
        elif frame == 8:
            handles.extend([
                play(table, baked_sound(seconds=1.0), owner=GAME_SCENE),
                play(table, baked_sound(seconds=1.0), owner=GAME_SCENE),
                play(table, baked_sound(seconds=1.0), owner=GAME_SCENE, priority=0),
            ])
        elif frame == 12:
            handles[3].stop(fade=0.02)
            handles[4].cancel()
        elif frame == 30:
            table.close()
        paused_owners = {GAME_SCENE, OTHER_SCENE} if frame in {3, 4, 5} else frozenset()
        table.advance(dt=FRAME_SECONDS, paused_owners=paused_owners)
        seen.append((
            tuple(handle.is_playing for handle in handles),
            table.counters,
            table.voice_count,
        ))
    return seen


def test_a_silent_contexts_table_answers_as_a_heard_one_without_touching_a_channel(
    channel_calls,
):
    """Silent: no mixer call at all, and every frame's answers equal the heard table's."""
    partition = start_reserved_mixer(live_pool=0, library_channels=3, legacy_channels=8)
    context = EngineContext(name='silent tile')
    with context.active():
        set_audible(audible=False)
        silent_buses = unreserved_buses()
        silent_table = make_table(partition, buses=silent_buses)
        silent_answers = _play_every_kind_of_mixer_call(silent_table, buses=silent_buses)
    silent_calls = list(channel_calls)
    heard_buses = unreserved_buses()
    heard_table = make_table(partition, buses=heard_buses)

    heard_answers = _play_every_kind_of_mixer_call(heard_table, buses=heard_buses)

    assert silent_calls == []
    assert silent_answers == heard_answers
    # The heard run made every kind of call the silent one held back
    assert {kind for _, kind, _ in channel_calls} == {
        'play',
        'set_volume',
        'fadeout',
        'stop',
        'pause',
        'unpause',
    }
    assert heard_answers[-1][1] == VoiceCounters(steals=1, delayed_plays=1, dropped_plays=1)


def test_a_silent_contexts_table_reads_every_channel_as_idle():
    """Its free channel is the table's lowest, busy or not, and its snapshot shows them idle."""
    partition = start_reserved_mixer(live_pool=1, library_channels=2, legacy_channels=1)
    busy_elsewhere = baked_sound(seconds=2.0).mixer_sound()
    assert busy_elsewhere is not None
    for index in (0, 1, 3):
        pygame.mixer.Channel(index).play(busy_elsewhere)
    context = EngineContext(name='silent tile')
    with context.active():
        set_audible(audible=False)
        silent_table = make_table(partition, buses=unreserved_buses())
        silent_handle = play(silent_table, baked_sound(seconds=1.0), owner=GAME_SCENE)
        silent_snapshot = silent_table.snapshot()
    heard_table = make_table(partition, buses=unreserved_buses())
    heard_handle = play(heard_table, baked_sound(seconds=1.0), owner=GAME_SCENE)
    heard_snapshot = heard_table.snapshot()
    pygame.mixer.stop()

    assert silent_handle.slot == 0
    # The mixer keeps its 8 channels (the table only grows), so channels 3-7 are legacy
    assert [channel.state for channel in silent_snapshot] == ['idle', 'playing'] + ['idle'] * 6
    assert heard_handle.slot == 1
    assert [channel.state for channel in heard_snapshot] == [
        'playing',
        'idle',
        'playing',
        'playing',
    ] + ['idle'] * 4


def test_a_heard_voice_plays_on_while_a_silent_context_plays_on_its_channel(channel_calls):
    """Review Focus 1: a silent table's plays, steals and stops on the heard voice's channel."""
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    heard_table = make_table(partition, buses=unreserved_buses())
    heard_handle = play(heard_table, baked_sound(seconds=1.0), owner=GAME_SCENE)
    heard_channel = pygame.mixer.Channel(partition.library[0])
    heard_mixer_sound = heard_channel.get_sound()
    channel_calls.clear()
    context = EngineContext(name='silent tile')
    with context.active():
        set_audible(audible=False)
        silent_table = make_table(partition, buses=unreserved_buses())
        silent_handles = [
            play(silent_table, baked_sound(seconds=2.0), owner=GAME_SCENE) for _ in range(3)
        ]
        advance_frames(silent_table, count=2, paused_owners={GAME_SCENE})
        advance_frames(silent_table, count=2)
        silent_handles[1].stop()
        silent_table.close()
    silent_steals = silent_table.counters.steals
    calls_while_silent = list(channel_calls)
    still_busy = heard_channel.get_busy()
    still_its_sound = heard_channel.get_sound()
    heard_answers = []
    for _ in range(60):
        heard_answers.append(heard_handle.is_playing)
        heard_table.advance(dt=FRAME_SECONDS, paused_owners=frozenset())

    assert silent_steals == 1
    assert calls_while_silent == []
    assert still_busy is True
    assert still_its_sound is heard_mixer_sound
    assert heard_answers == [True] * 60
    assert heard_handle.is_playing is False


def test_going_silent_fades_the_heard_channels_within_fifty_ms_and_then_leaves_the_mixer(
    channel_calls,
):
    """Faded first (paused and long-fading channels stopped), then quiet; the game sees the same."""
    partition = start_reserved_mixer(live_pool=0, library_channels=5, legacy_channels=8)
    context = EngineContext(name='tile')
    with context.active():
        table = make_table(partition, buses=unreserved_buses())
        playing = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)
        held = play(table, baked_sound(seconds=1.0), owner=OTHER_SCENE)
        long_fade = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)
        short_fade = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)
        released = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE, loop=True)
        advance_frames(table, count=1, paused_owners={OTHER_SCENE})
        long_fade.stop(fade=2.0)
        short_fade.stop(fade=0.02)
        released.release()
        channel_calls.clear()

        table.fade_out_of_the_mixer(fade_seconds=0.05)
        set_audible(audible=False)
        calls_going_silent = list(channel_calls)
        channel_calls.clear()
        advance_frames(table, count=10)
        playing.set_volume(0.5)
        answers_after_going_silent = (playing.is_playing, held.is_playing, released.is_playing)
        table.close()

    assert calls_going_silent == [
        (0, 'fadeout', (50,)),
        (1, 'stop', ()),
        (2, 'stop', ()),
        (4, 'stop', ()),
    ]
    assert channel_calls == []
    assert answers_after_going_silent == (True, True, True)


def test_going_audible_again_starts_nothing_already_under_way(channel_calls):
    """A voice played silent is never heard; the next play after going audible is."""
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    context = EngineContext(name='tile')
    with context.active():
        set_audible(audible=False)
        table = make_table(partition, buses=unreserved_buses())
        under_way = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)
        set_audible(audible=True)
        advance_frames(table, count=2, paused_owners={GAME_SCENE})
        advance_frames(table, count=1)
        under_way.set_pan(0.5)
        calls_for_the_voice_under_way = list(channel_calls)
        heard = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)

    assert calls_for_the_voice_under_way == []
    assert under_way.is_playing is True
    assert heard.is_playing is True
    assert [(index, kind) for index, kind, _ in channel_calls] == start_calls(1)


def test_going_silent_leaves_idle_and_briefly_fading_channels_alone(channel_calls):
    """An idle table, and a channel fading from a steal (10 ms, within the 50): no call."""
    partition = start_reserved_mixer(live_pool=0, library_channels=1, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    table.fade_out_of_the_mixer(fade_seconds=0.05)
    idle_calls = list(channel_calls)
    sound = baked_sound(seconds=1.0)
    play(table, sound, owner=GAME_SCENE)
    waiting = play(table, sound, owner=GAME_SCENE)
    channel_calls.clear()

    table.fade_out_of_the_mixer(fade_seconds=0.05)

    assert idle_calls == []
    assert channel_calls == []
    assert waiting.is_playing is True


def test_going_silent_leaves_a_silenced_channel_alone(channel_calls):
    """A channel the silencer stopped is no longer the context's sound: no fade, no stop."""
    partition = start_reserved_mixer(live_pool=0, library_channels=2, legacy_channels=8)
    table = make_table(partition, buses=unreserved_buses())
    silenced = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)
    sounding = play(table, baked_sound(seconds=1.0), owner=GAME_SCENE)
    table.silenced(partition.library[silenced.slot])
    channel_calls.clear()

    table.fade_out_of_the_mixer(fade_seconds=0.05)

    assert channel_calls == [(partition.library[sounding.slot], 'fadeout', (50,))]
    assert silenced.is_playing is True


def test_a_slot_with_no_mixer_channel_raises_a_named_error_when_asked_for_its_channel(
    table, mocker
):
    """A table that reaches the mixer holds its heard set; a slot without a channel is a bug."""
    slot = table._slots[0]
    mocker.patch.object(table, '_mixer_channel', return_value=None)

    with pytest.raises(MissingValueError, match=r'^the voice slot\'s mixer channel is missing$'):
        table._channel(slot)
