"""The WebSocket a game connects to, and what happens when the last one leaves."""

import asyncio
import contextlib
import functools
import itertools
import json
import logging
import random
import threading
import time

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from glitchygames_ai_service import app
from glitchygames_ai_service.app import (
    CLOSE_BAD_HELLO,
    CLOSE_PROTOCOL_MISMATCH,
    PROTOCOL_VERSION,
    RequestSlots,
    ServiceError,
    create_app,
    models_overall_state,
)
from glitchygames_ai_service.schemas import ModelDescription, ModelState
from glitchygames_ai_service.sessions import SessionTracker
from glitchygames_ai_service.settings import UNCLAIMED_MODELS_SECONDS
from tests.conftest import AUTHORIZED, portal_of, state_of

READY = ModelState.READY
STOPPED = ModelState.STOPPED
LOADING = ModelState.LOADING
HELLO = {'type': 'hello', 'protocol_version': PROTOCOL_VERSION}


def wait_for_file(*, path, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    return path.exists()


def test_a_session_is_welcomed_with_the_models(client, worker):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        welcome = session.receive_json()

    assert welcome['type'] == 'welcome'
    assert welcome['protocol_version'] == PROTOCOL_VERSION
    assert {model['id'] for model in welcome['models']} >= {'bonsai-2-27b'}


def test_a_session_answers_a_ping(client, worker):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()
        session.send_json({'type': 'ping', 'sequence': 7})

        assert session.receive_json() == {'type': 'pong', 'sequence': 7}


@pytest.mark.parametrize(
    ('text', 'code'),
    [
        ('not json', 'invalid_json'),
        ('[1]', 'unknown_message'),
        ('{"type": "x"}', 'unknown_message'),
    ],
)
def test_a_bad_message_is_answered_and_the_session_goes_on(client, worker, text, code):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()
        session.send_text(text)

        assert session.receive_json() == {'type': 'error', 'code': code}
        session.send_json({'type': 'ping', 'sequence': 1})
        assert session.receive_json()['type'] == 'pong'


def test_an_oversized_message_is_refused(settings, worker):
    small = settings.model_copy(update={'maximum_message_bytes': 64})
    with (
        TestClient(create_app(settings=small)) as client,
        client.websocket_connect('/v1/session', headers=AUTHORIZED) as session,
    ):
        session.send_json(HELLO)
        session.receive_json()
        session.send_text('x' * 65)

        assert session.receive_json() == {'type': 'error', 'code': 'message_too_large'}


def test_a_missing_token_is_refused(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect('/v1/session') as session:
        session.receive_json()


def test_a_wrong_token_is_refused(client):
    headers = {'Authorization': 'Bearer wrong'}
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect('/v1/session', headers=headers) as session,
    ):
        session.receive_json()


def test_a_website_is_refused_even_with_the_token(client):
    headers = {**AUTHORIZED, 'Origin': 'https://example.com'}
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect('/v1/session', headers=headers) as session,
    ):
        session.receive_json()


def test_an_allowed_origin_is_let_in(client, worker):
    headers = {**AUTHORIZED, 'Origin': 'http://127.0.0.1:23231'}
    with client.websocket_connect('/v1/session', headers=headers) as session:
        session.send_json(HELLO)

        assert session.receive_json()['type'] == 'welcome'


def test_another_protocol_version_is_refused_clearly(client):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json({'type': 'hello', 'protocol_version': PROTOCOL_VERSION + 1})

        assert session.receive_json() == {
            'type': 'refused',
            'reason': 'protocol_version',
            'protocol_version': PROTOCOL_VERSION,
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            session.receive_json()
    assert closed.value.code == CLOSE_PROTOCOL_MISMATCH
    assert state_of(client).sessions.count == 0


@pytest.mark.parametrize('first', ['not json', '[1]', json.dumps({'type': 'ping'})])
def test_anything_but_a_hello_first_is_refused(client, first):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_text(first)
        with pytest.raises(WebSocketDisconnect) as closed:
            session.receive_json()

    assert closed.value.code == CLOSE_BAD_HELLO
    assert state_of(client).sessions.count == 0


def test_leaving_before_a_hello_counts_nothing(client):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED):
        pass

    assert state_of(client).sessions.count == 0


def test_sessions_are_counted(client, worker):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()

        assert client.get('/v1/status', headers=AUTHORIZED).json()['sessions'] == 1


def test_the_last_session_closing_stops_the_models(client, worker, control_log):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()

    assert wait_for_file(path=control_log)
    assert control_log.read_text(encoding='utf-8').strip() == 'stop'


def test_one_game_leaving_keeps_the_models_for_another(client, worker, control_log):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as staying:
        staying.send_json(HELLO)
        staying.receive_json()
        with client.websocket_connect('/v1/session', headers=AUTHORIZED) as leaving:
            leaving.send_json(HELLO)
            leaving.receive_json()
        time.sleep(0.2)

        assert not control_log.exists()
        assert client.get('/v1/status', headers=AUTHORIZED).json()['sessions'] == 1


class ManualTimers:
    """A sleep that waits until the test says its time has come: no real time passes.

    Each call to ``sleep`` registers a wait of that many seconds; ``pass_time`` ends every wait
    registered for exactly that many seconds and lets the loop run until it is idle.
    """

    def __init__(self):
        self.waits: list[tuple[float, asyncio.Event]] = []
        # The time the test has let pass, for the tracker's clock
        self.now = 0.0

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        event = asyncio.Event()
        self.waits.append((seconds, event))
        try:
            await event.wait()
        finally:
            # Over, whether time passed or the wait was cancelled: it is no longer pending
            event.set()

    def pending_seconds(self, *, except_polls=5.0):
        """The pending waits, but for the watcher's own polls (a wait of ``except_polls``)."""
        return sorted(
            seconds
            for seconds, event in self.waits
            if not event.is_set() and seconds != except_polls
        )

    async def settle(self):
        """Let every task run until it waits again."""
        for _ in range(4):
            await asyncio.sleep(0)

    async def pass_time(self, *, seconds):
        await self.settle()
        self.now += seconds
        for waited, event in self.waits:
            if waited == seconds:
                event.set()
        await self.settle()


def make_tracker(*, timers, calls):
    async def shut_down():
        calls.append('stop')

    return SessionTracker(
        grace_seconds=30.0,
        unclaimed_seconds=UNCLAIMED_MODELS_SECONDS,
        on_last_session_gone=shut_down,
        sleep=timers.sleep,
        monotonic=timers.clock,
    )


def test_a_game_returning_in_the_grace_period_keeps_the_models(settings, worker, control_log):
    patient = settings.model_copy(update={'shutdown_grace_seconds': 30.0})
    timers = ManualTimers()
    stops = []
    with TestClient(create_app(settings=patient)) as client:
        sessions = state_of(client).sessions
        stop_models = sessions.on_last_session_gone

        async def recorded_stop():
            stops.append('stop')
            await stop_models()

        async def the_grace_ends():
            await timers.pass_time(seconds=30.0)

        # The waits are the test's from here on; the stop is still the service's own
        sessions.sleep = timers.sleep
        sessions.on_last_session_gone = recorded_stop
        with client.websocket_connect('/v1/session', headers=AUTHORIZED) as first:
            first.send_json(HELLO)
            first.receive_json()
        portal_of(client).call(timers.settle)
        assert timers.pending_seconds() == [30.0]
        with client.websocket_connect('/v1/session', headers=AUTHORIZED) as second:
            second.send_json(HELLO)
            second.receive_json()
            portal_of(client).call(the_grace_ends)

            assert stops == []
            assert not control_log.exists()


def test_the_tracker_runs_the_shutdown_once_after_the_grace_period():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.opened()
        tracker.closed()
        await timers.pass_time(seconds=30.0)
        assert calls == []
        tracker.closed()
        await timers.pass_time(seconds=30.0)
        # Again, for a second stop that a wait set by the first would bring
        await timers.pass_time(seconds=30.0)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_the_unclaimed_window_is_two_minutes():
    assert UNCLAIMED_MODELS_SECONDS == 120.0


def test_models_no_session_claims_within_the_window_are_stopped(caplog):
    """A game that quit during its launch never opens a session: bugs/2026-12-12-...-unclaimed."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    with caplog.at_level(logging.INFO, logger='glitchygames_ai_service.sessions'):
        asyncio.run(scenario())

    assert calls == ['stop']
    assert any('Nothing has used the models' in message for message in caplog.messages)


def test_a_session_opened_in_time_cancels_the_window():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        tracker.opened()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == []


def test_a_session_that_opens_and_closes_still_takes_the_grace_path():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        tracker.opened()
        tracker.closed()
        await asyncio.sleep(0)
        assert UNCLAIMED_MODELS_SECONDS not in timers.pending_seconds()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        assert calls == []
        await timers.pass_time(seconds=30.0)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_models_that_become_ready_while_a_game_is_connected_arm_no_window():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.models_ready()
        await asyncio.sleep(0)
        assert timers.pending_seconds() == []

    asyncio.run(scenario())

    assert calls == []


def test_models_that_stop_by_themselves_disarm_the_window():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        tracker.models_gone()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == []


def test_a_start_after_an_unload_arms_the_window_again():
    timers = ManualTimers()
    calls = []
    # Ready and unclaimed, unloaded by the window, gone, then ready again after a new start
    answers = [READY, STOPPED, READY]

    async def models_state():
        return answers.pop(0)

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_state=models_state, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        assert calls == ['stop']
        await timers.pass_time(seconds=5.0)  # the second poll finds the models gone
        await timers.pass_time(seconds=5.0)  # the third finds them ready again
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())

    assert calls == ['stop', 'stop']


def test_models_a_stop_left_running_are_stopped_again_at_the_next_window():
    """A stop script that failed leaves them ready: the watcher still sees them, and arms again."""
    timers = ManualTimers()
    calls = []

    async def models_state():
        return READY

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_state=models_state, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        await timers.pass_time(seconds=5.0)
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())

    assert calls == ['stop', 'stop']


def test_a_request_in_flight_at_the_end_of_the_window_blocks_the_stop():
    """REST-only clients (glitchygames-server) never open a session: their requests claim it."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await timers.settle()
        tracker.request_started()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        assert calls == []
        assert timers.pending_seconds() == []
        tracker.request_ended()
        await timers.settle()

        # The window starts again when the last request ends
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_the_window_restarts_only_when_the_last_request_ends():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.request_started()
        tracker.request_started()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == []
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        tracker.close()

    asyncio.run(scenario())

    assert calls == []


def test_a_request_overlapping_a_games_exit_holds_the_models_through_the_grace():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.request_started()
        tracker.closed()
        await timers.settle()
        # The game left, but a request still uses the models: no grace has started
        assert timers.pending_seconds() == []
        tracker.request_ended()
        await timers.settle()
        # The game's grace runs after the last claim of either kind ends, not the longer window
        assert timers.pending_seconds() == [30.0]
        assert calls == []
        await timers.pass_time(seconds=30.0)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_a_session_opening_while_a_request_runs_keeps_the_models_after_it_ends():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.request_started()
        tracker.opened()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == []

    asyncio.run(scenario())

    assert calls == []


def test_models_ready_while_the_grace_is_pending_arm_no_window_and_the_grace_fires_once():
    """A game that quit while the models loaded: its grace is the one wait, never two."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.closed()
        await timers.settle()
        tracker.models_ready()
        await timers.settle()
        assert timers.pending_seconds() == [30.0]
        await timers.pass_time(seconds=30.0)
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_a_rest_client_arriving_after_a_game_left_gets_the_window_not_the_grace():
    """R1: a session closing counts only for the wait that directly follows it."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.closed()
        await timers.settle()
        assert timers.pending_seconds() == [30.0]
        # The game is gone, and a REST client's request comes and goes in the grace
        tracker.request_started()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        # And so for every later request
        tracker.request_started()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        tracker.close()

    asyncio.run(scenario())


def test_one_failed_health_read_keeps_the_pending_grace():
    """R2 case B: a model that answers late once must not turn the grace into the longer window."""
    timers = ManualTimers()
    calls = []
    answers = [READY, LOADING, READY]

    async def models_state():
        return answers.pop(0)

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.closed()
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_state=models_state, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=5.0)
        await timers.pass_time(seconds=5.0)
        assert timers.pending_seconds() == [30.0]
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())


def test_a_model_that_never_loads_does_not_disarm_the_wait_of_the_one_that_did():
    """R2 case C: one model keeps loading, the other stays ready: the wait is kept and fires.

    On Linux a crash-looping model reads STOPPED for 10 s between restarts (``RestartSec``), so
    the set settles and the other's wait is armed at once. On macOS a model that crashed after
    more than 10 s of loading is respawned at once (``ThrottleInterval`` only spaces spawns), so
    it reads LOADING throughout and only the loading cap arms the other's wait.
    """
    timers = ManualTimers()
    calls = []

    async def models_state():
        # One model ready and one not: the service's reading of the set is that something is up
        return READY

    async def loading_only():
        return LOADING

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.closed()
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_state=loading_only, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=5.0)
        await timers.pass_time(seconds=5.0)
        assert timers.pending_seconds() == [30.0]
        await timers.pass_time(seconds=30.0)
        watcher.cancel()
        # With no game at all, models that are up but never all ready still get their window
        other = make_tracker(timers=timers, calls=calls)
        second = asyncio.create_task(
            other.watch_readiness(models_state=models_state, poll_seconds=5.0)
        )
        await timers.settle()
        assert UNCLAIMED_MODELS_SECONDS in timers.pending_seconds()
        second.cancel()
        other.close()

    asyncio.run(scenario())

    assert calls == ['stop']


def test_models_that_have_all_stopped_disarm_the_wait():
    timers = ManualTimers()
    calls = []

    async def models_state():
        return STOPPED

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.closed()
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_state=models_state, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=5.0)
        assert timers.pending_seconds() == []
        watcher.cancel()

    asyncio.run(scenario())

    assert calls == []


class ModelOfTheRules:
    """The rules, written out plainly: a transcription of the tracker's rules, to compare it with.

    It checks the plumbing (pending tasks, cancelling, one wait at a time, stops after time passes)
    against the rules, and cannot tell a wrong rule from a right one: the named scenario tests
    above are the rules' specification.

    Claims are sessions and requests. While any is held nothing is pending. The last claim ending
    starts the grace if a session closed since the models were last idle, else the window. A claim
    starting while nothing is claimed begins a new period. Ready with nothing claimed and nothing
    pending starts a new period with the window. All stopped cancels. Loading changes nothing.
    """

    def __init__(self):
        self.sessions = 0
        self.requests = 0
        self.session_closed = False
        self.pending = None
        self.stops = 0

    def unclaimed(self):
        return self.sessions == 0 and self.requests == 0

    def apply(self, *, event):
        getattr(self, f'on_{event}')()

    def on_opened(self):
        if self.unclaimed():
            self.session_closed = False
        self.sessions += 1
        self.pending = None

    def on_closed(self):
        self.sessions -= 1
        self.session_closed = True
        if self.unclaimed():
            self.pending = 30.0

    def on_request_started(self):
        if self.unclaimed():
            self.session_closed = False
        self.requests += 1
        self.pending = None

    def on_request_ended(self):
        self.requests -= 1
        if self.unclaimed():
            self.pending = 30.0 if self.session_closed else UNCLAIMED_MODELS_SECONDS

    def on_ready(self):
        if self.unclaimed() and self.pending is None:
            self.session_closed = False
            self.pending = UNCLAIMED_MODELS_SECONDS

    def on_stopped(self):
        self.pending = None

    def on_loading(self):
        pass

    def on_time(self):
        if self.pending is not None:
            self.stops += 1
            self.pending = None

    def allows(self, *, event):
        if event == 'closed':
            return self.sessions > 0
        if event == 'request_ended':
            return self.requests > 0
        return True


MODEL_EVENTS = (
    'opened',
    'closed',
    'request_started',
    'request_ended',
    'ready',
    'stopped',
    'loading',
    'time',
)


def sequences_to_check():
    """Every sequence of four events, and a fixed batch of longer ones (the seed is recorded)."""
    yield from itertools.product(MODEL_EVENTS, repeat=4)
    chooser = random.Random(20261212)  # noqa: S311 - a fixed seed for a test, not a secret
    for _ in range(300):
        yield tuple(chooser.choice(MODEL_EVENTS) for _ in range(9))


def test_the_tracker_agrees_with_the_rules_after_every_event():
    """Which wait is pending, and when the stop fires, over every short sequence of events."""

    async def run(*, sequence):
        timers = ManualTimers()
        calls = []
        tracker = make_tracker(timers=timers, calls=calls)
        model = ModelOfTheRules()
        for event in sequence:
            if not model.allows(event=event):
                continue
            if event == 'time':
                pending = timers.pending_seconds()
                if pending:
                    await timers.pass_time(seconds=pending[0])
            elif event in {'ready', 'stopped', 'loading'}:
                state = {'ready': READY, 'stopped': STOPPED, 'loading': LOADING}[event]
                tracker.apply_models_state(state=state)
            else:
                getattr(tracker, event)()
            model.apply(event=event)
            await timers.settle()
            expected = [] if model.pending is None else [model.pending]
            assert timers.pending_seconds() == expected, (sequence, event)
            assert len(calls) == model.stops, (sequence, event)
        tracker.close()

    async def run_all():
        for sequence in sequences_to_check():
            await run(sequence=sequence)

    asyncio.run(run_all())


def test_a_session_or_loss_during_a_running_shutdown_leaves_it_to_finish_once():
    """The stop script, once started, runs to the end: nothing cancels or doubles it."""
    timers = ManualTimers()
    calls = []
    release = asyncio.Event
    holder = {}

    async def shut_down():
        await holder['release'].wait()
        calls.append('stop')

    async def scenario():
        holder['release'] = release()
        tracker = SessionTracker(
            grace_seconds=30.0,
            unclaimed_seconds=UNCLAIMED_MODELS_SECONDS,
            on_last_session_gone=shut_down,
            sleep=timers.sleep,
        )
        tracker.models_ready()
        await timers.settle()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        # The stop is running now, held by the test
        tracker.opened()
        tracker.models_gone()
        tracker.closed()
        tracker.request_started()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == []
        holder['release'].set()
        await timers.settle()

    asyncio.run(scenario())

    assert calls == ['stop']


def test_scheduling_a_wait_cancels_the_one_pending():
    """Held by construction: no event order reaches two waits, so this calls the step directly."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker._schedule(seconds=30.0, reason='first')  # noqa: SLF001
        await timers.settle()
        tracker._schedule(seconds=120.0, reason='second')  # noqa: SLF001
        await timers.settle()
        assert timers.pending_seconds() == [120.0]
        tracker.close()

    asyncio.run(scenario())


def test_the_watcher_goes_on_after_a_failed_check(caplog):
    timers = ManualTimers()
    calls = []
    answers = [RuntimeError('a check that failed'), READY]

    async def models_state():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_state=models_state, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=5.0)
        await timers.settle()
        armed = UNCLAIMED_MODELS_SECONDS in timers.pending_seconds()
        watcher.cancel()
        tracker.close()
        return armed

    with caplog.at_level(logging.ERROR, logger='glitchygames_ai_service.sessions'):
        assert asyncio.run(scenario())

    assert any('readiness check failed' in message for message in caplog.messages)


def test_request_slots_tell_the_tracker_what_is_in_flight():
    async def unload():
        """Never reached: the tracker is closed within its grace."""

    async def scenario():
        tracker = SessionTracker(grace_seconds=30.0, on_last_session_gone=unload)
        slots = RequestSlots(limit=1, tracker=tracker)

        claim = slots.take()
        assert tracker.requests == 1
        with pytest.raises(ServiceError):
            slots.take()
        assert tracker.requests == 1
        claim.release()
        claim.release()  # a second release is nothing: every path may call it
        assert tracker.requests == 0
        assert slots.in_use == 0
        tracker.close()

    asyncio.run(scenario())


def test_the_service_arms_the_window_when_its_models_answer(settings, worker, control_log, mocker):
    """End to end: a started service whose models are ready and that no game claims unloads them.

    The service is real but for its tracker's time, which passes only when the test says so: a
    later check that finds the models still up can't start a second window while the test runs.
    """
    timers = ManualTimers()
    mocker.patch.object(
        app,
        'SessionTracker',
        functools.partial(SessionTracker, sleep=timers.sleep, monotonic=timers.clock),
    )
    # Not the default, which the tracker would use if the service didn't pass it the setting
    window_seconds = UNCLAIMED_MODELS_SECONDS + 25.0
    configured = settings.model_copy(update={'unclaimed_models_seconds': window_seconds})
    poll_seconds = configured.readiness_poll_seconds

    def wait_for_checks(*, count):
        """Wait until the watcher has asked the models this often, as it sleeps after each."""
        deadline = time.monotonic() + 5.0
        while [seconds for seconds, _ in timers.waits].count(poll_seconds) < count:
            assert time.monotonic() < deadline, f'the models were not checked {count} times'
            time.sleep(0.01)

    with TestClient(create_app(settings=configured)) as client:

        def pass_time(*, seconds):
            portal_of(client).call(functools.partial(timers.pass_time, seconds=seconds))

        async def unloaded():
            await state_of(client).sessions.shutdown_task

        wait_for_checks(count=1)
        pass_time(seconds=poll_seconds)
        wait_for_checks(count=2)
        portal_of(client).call(timers.settle)
        # One window ever started, which the second check left alone; nothing stopped before its end
        windows = [seconds for seconds, _ in timers.waits if seconds != poll_seconds]
        assert windows == [window_seconds]
        assert not control_log.exists()

        pass_time(seconds=window_seconds)
        portal_of(client).call(unloaded)

    assert control_log.read_text(encoding='utf-8').splitlines() == ['stop']


def test_a_game_connecting_claims_the_models_of_a_started_service(settings, worker, control_log):
    """Its session cancels the window, whenever the window was armed: nothing pending, no stop."""
    patient = settings.model_copy(
        update={'unclaimed_models_seconds': 600.0, 'readiness_poll_seconds': 0.05}
    )
    with (
        TestClient(create_app(settings=patient)) as client,
        client.websocket_connect('/v1/session', headers=AUTHORIZED) as session,
    ):
        session.send_json(HELLO)
        session.receive_json()

        assert state_of(client).sessions.shutdown_task is None
        assert not control_log.exists()


def test_a_service_that_ends_leaves_no_wait_and_no_watcher_behind(settings, worker):
    patient = settings.model_copy(
        update={'unclaimed_models_seconds': 600.0, 'readiness_poll_seconds': 0.05}
    )
    with TestClient(create_app(settings=patient)) as client:
        deadline = time.monotonic() + 5.0
        while state_of(client).sessions.shutdown_task is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert state_of(client).sessions.shutdown_task is not None
        sessions = state_of(client).sessions
        watcher = state_of(client).watcher

    assert sessions.shutdown_task is None
    assert watcher.done()


def test_a_stop_script_that_fails_is_logged(settings, worker, control_log, caplog):
    settings.control_script.write_text('#!/bin/sh\nexit 7\n', encoding='utf-8')
    quick = settings.model_copy(
        update={'unclaimed_models_seconds': 0.1, 'readiness_poll_seconds': 0.05}
    )
    with (
        caplog.at_level(logging.WARNING, logger='glitchygames_ai_service.app'),
        TestClient(create_app(settings=quick)),
    ):
        deadline = time.monotonic() + 5.0
        while not caplog.messages and time.monotonic() < deadline:
            time.sleep(0.01)

    assert any('exited with 7' in message for message in caplog.messages)


def chat_scope(*, spec_version):
    return {
        'type': 'http',
        'asgi': {'version': '3.0', 'spec_version': spec_version},
        'http_version': '1.1',
        'method': 'POST',
        'scheme': 'http',
        'path': '/v1/chat/completions',
        'raw_path': b'/v1/chat/completions',
        'query_string': b'',
        'root_path': '',
        'client': ('127.0.0.1', 1),
        'server': ('127.0.0.1', 23231),
        'headers': [
            (b'authorization', AUTHORIZED['Authorization'].encode()),
            (b'content-type', b'application/json'),
        ],
        'state': {},
    }


@pytest.mark.parametrize('spec_version', ['2.3', '2.4'])
def test_a_client_gone_before_the_first_byte_of_a_stream_still_gives_its_claim_back(
    client, worker, spec_version
):
    """R3, reproduced against the real Starlette: the response never started its body.

    Starlette sends ``http.response.start`` before it first pulls from the body, so a client that
    left by then leaves the body's generator never started, and a ``finally`` inside it never runs.
    The claim is the response's: it is given back whatever happens to the body.
    """
    body = json.dumps({'stream': True, 'messages': [{'role': 'user', 'content': 'hi'}]}).encode()

    async def drive():
        messages = [{'type': 'http.request', 'body': body, 'more_body': False}]
        # Gone when its send fails, not after a time: the service watches for it from the start
        client_is_gone = asyncio.Event()

        async def receive():
            if messages:
                return messages.pop(0)
            await client_is_gone.wait()
            return {'type': 'http.disconnect'}

        async def send(message):
            if message['type'] == 'http.response.start':
                client_is_gone.set()
                message = 'the client is gone'
                raise OSError(message)

        with pytest.raises(Exception):  # noqa: B017, PT011 - OSError or ClientDisconnect by spec
            await client.app(chat_scope(spec_version=spec_version), receive, send)

    portal_of(client).call(drive)

    assert state_of(client).slots.in_use == 0
    assert state_of(client).sessions.requests == 0


def test_claims_balance_on_every_way_a_request_can_end(client, worker):
    """Every take has a release: whatever the request did, nothing is left claimed."""
    ok = {'messages': [{'role': 'user', 'content': 'hi'}]}
    client.post('/v1/chat/completions', headers=AUTHORIZED, json=ok)
    client.post('/v1/chat/completions', headers=AUTHORIZED, json={**ok, 'model': 'no-such-model'})
    client.post('/v1/embeddings', headers=AUTHORIZED, json={'input': 'a small cat'})
    client.post(
        '/v1/embeddings', headers=AUTHORIZED, json={'input': 'a small cat', 'dimensions': 3}
    )
    with client.stream(
        'POST', '/v1/chat/completions', headers=AUTHORIZED, json={**ok, 'stream': True}
    ) as response:
        response.read()
    worker.health_status = 503
    client.post('/v1/chat/completions', headers=AUTHORIZED, json=ok)

    assert state_of(client).slots.in_use == 0
    assert state_of(client).sessions.requests == 0


def test_a_request_in_flight_holds_the_models_through_the_app(settings, worker, control_log):
    """R6: a real chat request, through the app, keeps the window from being armed until it ends."""
    patient = settings.model_copy(
        update={'unclaimed_models_seconds': 600.0, 'readiness_poll_seconds': 0.05}
    )
    worker.chat_released.clear()
    outcome = {}

    def ask(client):
        outcome['response'] = client.post(
            '/v1/chat/completions',
            headers=AUTHORIZED,
            json={'messages': [{'role': 'user', 'content': 'hi'}]},
        )

    with TestClient(create_app(settings=patient)) as client:
        asking = threading.Thread(target=ask, args=(client,))
        asking.start()
        try:
            deadline = time.monotonic() + 5.0
            while state_of(client).sessions.requests == 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            # In flight, and the polls have had their chances to arm a wait: none is pending
            time.sleep(0.2)
            assert state_of(client).sessions.requests == 1
            assert state_of(client).sessions.shutdown_task is None
        finally:
            worker.chat_released.set()
            asking.join(timeout=10)
        deadline = time.monotonic() + 5.0
        while state_of(client).sessions.shutdown_task is None and time.monotonic() < deadline:
            time.sleep(0.01)

        assert outcome['response'].status_code == 200
        # The window starts again when the request ends
        assert state_of(client).sessions.shutdown_task is not None
        assert not control_log.exists()


def described(*states):
    return [
        ModelDescription(id=f'model-{index}', role='reasoning', state=state)
        for index, state in enumerate(states)
    ]


@pytest.mark.parametrize(
    ('states', 'expected'),
    [
        # Settled: something answers and nothing is loading
        ((READY,), READY),
        ((READY, STOPPED), READY),
        ((READY, READY, STOPPED), READY),
        # Nothing left to stop
        ((STOPPED,), STOPPED),
        ((STOPPED, STOPPED), STOPPED),
        # Not settled: a model still loading counts against none of the waits (R8)
        ((READY, LOADING), LOADING),
        ((READY, LOADING, STOPPED), LOADING),
        ((LOADING,), LOADING),
        # A loading model may still need stopping, so a part stopped is not all stopped (R10)
        ((STOPPED, LOADING), LOADING),
    ],
)
def test_the_models_overall_state(states, expected):
    assert models_overall_state(models=described(*states)) is expected


def test_models_still_loading_beyond_the_cap_start_the_window_anyway():
    """A model that loads indefinitely is bounded: the cap, in elapsed time, then the window."""
    timers = ManualTimers()
    calls = []

    async def models_state():
        return LOADING

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(
                models_state=models_state, poll_seconds=5.0, settle_cap_seconds=20.0
            )
        )
        await timers.settle()
        # The first reading is at 0 s: 5, 10 and 15 s later is not yet the cap
        for _ in range(3):
            await timers.pass_time(seconds=5.0)
            assert timers.pending_seconds() == []
        # The fifth reading is 20 s after the first
        await timers.pass_time(seconds=5.0)
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())


def test_the_cap_is_elapsed_time_not_a_count_of_polls():
    """R12: slow health reads (each a timeout of a model) stretch a poll; the cap still holds."""
    timers = ManualTimers()
    calls = []

    async def models_state():
        # The check itself takes 6 s: a model that times out
        timers.now += 6.0
        return LOADING

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(
                models_state=models_state, poll_seconds=5.0, settle_cap_seconds=20.0
            )
        )
        await timers.settle()
        # Readings at 6, 17 and 28 s: 22 s since the first, though only three polls were made
        await timers.pass_time(seconds=5.0)
        assert timers.pending_seconds() == []
        await timers.pass_time(seconds=5.0)
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())


def test_the_cap_warns_once_per_stretch_of_loading(caplog):
    """R14: once when the cap is reached, again only after a settled or stopped reading."""
    timers = ManualTimers()
    calls = []
    # Loading at 0 s, 5, 10 (the cap, 10 s), 15 and 20 (still capped), stopped, then a new stretch
    answers = [LOADING, LOADING, LOADING, LOADING, LOADING, STOPPED, LOADING, LOADING, LOADING]

    async def models_state():
        return answers.pop(0)

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(
                models_state=models_state, poll_seconds=5.0, settle_cap_seconds=10.0
            )
        )
        await timers.settle()
        for _ in range(8):
            await timers.pass_time(seconds=5.0)
        watcher.cancel()
        tracker.close()

    with caplog.at_level(logging.WARNING, logger='glitchygames_ai_service.sessions'):
        asyncio.run(scenario())

    still_loading = [message for message in caplog.messages if 'still loading' in message]
    # One for the first stretch (reached at its third reading), one for the second
    assert len(still_loading) == 2


def test_a_settled_reading_restarts_the_count_toward_the_cap():
    timers = ManualTimers()
    calls = []
    answers = [LOADING, LOADING, STOPPED, LOADING, LOADING]

    async def models_state():
        return answers.pop(0)

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(
                models_state=models_state, poll_seconds=5.0, settle_cap_seconds=15.0
            )
        )
        await timers.settle()
        for _ in range(4):
            await timers.pass_time(seconds=5.0)
        # Loading from 0 to 5 s, stopped at 10 s, loading from 15 to 20 s: never 15 s in a row
        assert timers.pending_seconds() == []
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())


def test_a_streamed_request_holds_the_models_until_its_body_ends(settings, worker, control_log):
    """R7: the claim goes with the response, not with the route's return."""
    patient = settings.model_copy(
        update={'unclaimed_models_seconds': 600.0, 'readiness_poll_seconds': 0.05}
    )
    worker.stream_released.clear()
    outcome = {}

    def ask(client):
        outcome['response'] = client.post(
            '/v1/chat/completions',
            headers=AUTHORIZED,
            json={'stream': True, 'messages': [{'role': 'user', 'content': 'hi'}]},
        )

    with TestClient(create_app(settings=patient)) as client:
        asking = threading.Thread(target=ask, args=(client,))
        asking.start()
        try:
            assert worker.stream_started.wait(timeout=10)
            # Mid-stream, the route long since returned, and the polls have had their chances
            time.sleep(0.3)
            assert state_of(client).sessions.requests == 1
            assert state_of(client).sessions.shutdown_task is None
        finally:
            worker.stream_released.set()
            asking.join(timeout=10)
        deadline = time.monotonic() + 5.0
        while state_of(client).sessions.shutdown_task is None and time.monotonic() < deadline:
            time.sleep(0.01)

        assert '[DONE]' in outcome['response'].text
        assert state_of(client).sessions.requests == 0
        # Released after the last chunk: the window starts then
        assert state_of(client).sessions.shutdown_task is not None
        assert not control_log.exists()


def record_upstream_streams(*, client, mocker):
    """Wrap the service's HTTP client so a test sees every upstream stream it opened."""
    opened = []
    workers = state_of(client).workers
    real_send = workers.client.send

    async def recording_send(*args, **kwargs):
        response = await real_send(*args, **kwargs)
        # Only the streams: the service's health reads go through the same client
        if kwargs.get('stream'):
            opened.append(response)
        return response

    mocker.patch.object(workers.client, 'send', side_effect=recording_send)
    return opened


@pytest.mark.parametrize('spec_version', ['2.3', '2.4'])
@pytest.mark.parametrize('leaves_at', ['before the response starts', 'mid-stream', 'never'])
def test_every_upstream_stream_opened_is_closed(client, worker, mocker, leaves_at, spec_version):
    """The invariant: however the client's side of a stream ends, the model's side is closed.

    A stream left open is a model generating an answer nobody reads, in one of llama-server's
    parallel slots (bugs/2026-12-12-ai-service-models-stay-loaded-when-no-session-opens.md, R9).
    The fake's stream is held mid-body, so only a close ends it.
    """
    opened = record_upstream_streams(client=client, mocker=mocker)
    worker.stream_released.clear()
    body = json.dumps({'stream': True, 'messages': [{'role': 'user', 'content': 'hi'}]}).encode()
    message_that_fails = {
        'before the response starts': 'http.response.start',
        'mid-stream': 'http.response.body',
        'never': None,
    }[leaves_at]

    async def drive():
        messages = [{'type': 'http.request', 'body': body, 'more_body': False}]
        # Gone when its send fails, not after a time: the service watches for it from the start
        client_is_gone = asyncio.Event()

        async def receive():
            if messages:
                return messages.pop(0)
            await client_is_gone.wait()
            return {'type': 'http.disconnect'}

        async def send(message):
            if message['type'] == message_that_fails:
                client_is_gone.set()
                text = 'the client is gone'
                raise OSError(text)
            if message['type'] == 'http.response.body' and message_that_fails is None:
                # A client that stays to the end, once the fake lets the stream finish
                worker.stream_released.set()

        if message_that_fails is None:
            worker.stream_released.set()
        with contextlib.suppress(Exception):
            await client.app(chat_scope(spec_version=spec_version), receive, send)

    try:
        portal_of(client).call(drive)
    finally:
        worker.stream_released.set()

    assert opened
    assert all(response.is_closed for response in opened)
    assert state_of(client).slots.in_use == 0


def test_the_claim_is_released_even_when_closing_the_upstream_raises(client, worker, mocker):
    """The close and the release are separate: a failing close must not keep the claim."""
    opened = record_upstream_streams(client=client, mocker=mocker)
    body = json.dumps({'stream': True, 'messages': [{'role': 'user', 'content': 'hi'}]}).encode()

    async def drive():
        messages = [{'type': 'http.request', 'body': body, 'more_body': False}]
        # Gone when its send fails, not after a time: the service watches for it from the start
        client_is_gone = asyncio.Event()

        async def receive():
            if messages:
                return messages.pop(0)
            await client_is_gone.wait()
            return {'type': 'http.disconnect'}

        gone_once = []

        async def send(message):
            # Only the response's own start fails: the error handler's reply then goes through
            if message['type'] == 'http.response.start' and not gone_once:
                gone_once.append(True)
                # The upstream is open by now: its close is the thing that fails
                text = 'the close failed'
                mocker.patch.object(opened[0], 'aclose', side_effect=RuntimeError(text))
                client_is_gone.set()
                gone = 'the client is gone'
                raise OSError(gone)

        # Whatever the middleware makes of the failures, the close was tried and failed
        with contextlib.suppress(Exception):
            await client.app(chat_scope(spec_version='2.4'), receive, send)

    portal_of(client).call(drive)

    opened[0].aclose.assert_awaited()
    assert state_of(client).slots.in_use == 0
    assert state_of(client).sessions.requests == 0
