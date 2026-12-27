"""The client for the local AI service, against a real local HTTP server and a real script."""

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, override

import httpx2
import pytest

from glitchygames import ai_link
from glitchygames.ai import local_service
from glitchygames.ai.local_service import (
    LocalAIClient,
    LocalAIServiceError,
    LocalAIServiceNotInstalledError,
    create_chat_client,
)
from glitchygames.ai_link import INSTALL_ROOT_ENVIRONMENT_VARIABLE, ServiceLocations
from tests.ai_service_stand_in import SERVICE_KEY, install
from tests.leaked_state_guard import environment_holds

if TYPE_CHECKING:
    from pathlib import Path

# Every install here runs its control script, on Windows too (tests/ai_service_stand_in.py)
pytestmark = pytest.mark.usefixtures('stand_in_ai_control_scripts')

ANSWER: dict[str, object] = {
    'choices': [{'message': {'content': '42', 'reasoning_content': 'adding'}}],
    'timings': {},
}
MESSAGES = [{'role': 'user', 'content': 'What is 17 + 25?'}]


class FakeService:
    """How the fake service behaves, and what it was asked."""

    def __init__(self) -> None:
        """Start out healthy, answering 42."""
        self.ready_status = HTTPStatus.OK
        self.chat_status = HTTPStatus.OK
        self.chat_body: dict[str, object] = ANSWER
        self.requests: list[dict[str, object]] = []
        self.authorizations: list[str | None] = []
        self.ready_checks = 0
        # How many readiness checks answer 503 before it turns ready
        self.not_ready_for = 0
        # How many readiness checks get no answer until the test is over
        self.held_for = 0
        self.held_checks_end = threading.Event()


@pytest.fixture
def service():
    """Run the fake service on a real local port.

    Yields:
        The fake's state and its base URL.

    """
    fake = FakeService()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            fake.ready_checks += 1
            if fake.ready_checks <= fake.held_for:
                fake.held_checks_end.wait()
                return
            status = fake.ready_status
            if fake.ready_checks <= fake.not_ready_for:
                status = HTTPStatus.SERVICE_UNAVAILABLE
            self._answer(status=status, body={'ready': status == HTTPStatus.OK})

        def do_POST(self) -> None:
            length = int(self.headers['Content-Length'])
            fake.requests.append(json.loads(self.rfile.read(length)))
            fake.authorizations.append(self.headers.get('Authorization'))
            self._answer(status=fake.chat_status, body=fake.chat_body)

        def _answer(self, *, status: int, body: dict[str, object]) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        @override
        def log_message(self, format: str, *args: Any) -> None:
            """Keep the test output quiet."""
            del format, args

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield fake, f'http://127.0.0.1:{server.server_address[1]}'
    fake.held_checks_end.set()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def client_for(*, root: Path, base_url: str) -> LocalAIClient:
    """Build a client that doesn't really wait between checks.

    Returns:
        The client.

    """
    return LocalAIClient(
        locations=ServiceLocations.in_one_folder(root=root),
        base_url=base_url,
        sleep=lambda _seconds: None,
    )


def test_a_chat_request_reads_as_every_caller_expects(service, tmp_path):
    """The answer has the shape callers read, and the service gets the request and token."""
    fake, base_url = service
    install(root=tmp_path)

    client = client_for(root=tmp_path, base_url=base_url)
    response = client.chat.completions.create(model='reasoning', messages=MESSAGES, max_tokens=64)

    assert response.choices[0].message.content == '42'
    assert fake.requests == [{'model': 'reasoning', 'messages': MESSAGES, 'max_tokens': 64}]
    assert fake.authorizations == [f'Bearer {SERVICE_KEY}']


def test_no_output_limit_leaves_the_services_own(service, tmp_path):
    """Without max_tokens, none is sent, so the service's own limit applies."""
    fake, base_url = service
    install(root=tmp_path)

    client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert 'max_tokens' not in fake.requests[0]


def test_a_seed_is_sent_only_when_given(service, tmp_path):
    """The seed reaches the service in the request body; without one none is sent."""
    fake, base_url = service
    install(root=tmp_path)
    client = client_for(root=tmp_path, base_url=base_url)

    client.create(model='reasoning', messages=MESSAGES)
    client.create(model='reasoning', messages=MESSAGES, seed=77)

    assert 'seed' not in fake.requests[0]
    assert fake.requests[1]['seed'] == 77


def test_a_running_service_is_left_alone(service, tmp_path):
    """A service already answering is not started again."""
    _fake, base_url = service
    calls = install(root=tmp_path)

    client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert not calls.exists()


def test_a_running_service_slow_to_answer_is_waited_for_not_started(service, tmp_path, mocker):
    """A check accepted but not answered in time is a running service (CircleCI job 6150)."""
    fake, base_url = service
    calls = install(root=tmp_path)
    mocker.patch.object(local_service, 'HEALTH_TIMEOUT_SECONDS', 0.2)
    fake.held_for = 2

    response = client_for(root=tmp_path, base_url=base_url).create(
        model='reasoning', messages=MESSAGES
    )

    assert response.choices[0].message.content == '42'
    assert fake.ready_checks > fake.held_for
    assert not calls.exists()


def test_a_hung_service_is_given_up_on_and_not_started(service, tmp_path, mocker):
    """Waiting for a service that accepts connections and never answers is bounded."""
    fake, base_url = service
    calls = install(root=tmp_path)
    mocker.patch.object(local_service, 'HEALTH_TIMEOUT_SECONDS', 0.2)
    fake.held_for = 1000
    readings = iter([0.0, 1.0, local_service.READY_TIMEOUT_SECONDS + 1.0])
    mocker.patch('glitchygames.clock.raw_counter_seconds', side_effect=lambda: next(readings))

    with pytest.raises(LocalAIServiceError, match='was not ready'):
        client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert not calls.exists()


@pytest.mark.parametrize('failure', [httpx2.ConnectError, httpx2.ConnectTimeout])
def test_a_service_that_accepts_no_connection_is_started(service, tmp_path, mocker, failure):
    """Refused is stopped, and so is a connection that times out, as Windows' closed ports do."""
    _fake, base_url = service
    calls = install(root=tmp_path)
    real_get = httpx2.get
    failures = [failure('nothing listens')]

    def fail_once(*arguments: Any, **keywords: Any) -> httpx2.Response:
        if failures:
            raise failures.pop()
        return real_get(*arguments, **keywords)

    mocker.patch.object(httpx2, 'get', side_effect=fail_once)

    client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert calls.read_text(encoding='utf-8').split() == ['start']


def test_a_slow_service_that_then_stops_is_started_once(service, tmp_path, mocker):
    """What was slow and is then gone is started, however many checks still find it gone."""
    _fake, base_url = service
    calls = install(root=tmp_path)
    real_get = httpx2.get
    failures = [
        httpx2.ReadTimeout('slow'),
        httpx2.ConnectError('gone'),
        httpx2.ConnectError('still starting'),
    ]

    def fail_first(*arguments: Any, **keywords: Any) -> httpx2.Response:
        if failures:
            raise failures.pop(0)
        return real_get(*arguments, **keywords)

    mocker.patch.object(httpx2, 'get', side_effect=fail_first)

    client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert calls.read_text(encoding='utf-8').split() == ['start']


def test_a_stopped_service_is_started_and_waited_for(service, tmp_path):
    """The control script starts it, and the request waits until the models answer."""
    fake, base_url = service
    calls = install(root=tmp_path)
    fake.not_ready_for = 3

    response = client_for(root=tmp_path, base_url=base_url).create(
        model='reasoning', messages=MESSAGES
    )

    assert calls.read_text(encoding='utf-8').strip() == 'start'
    assert response.choices[0].message.content == '42'


def test_a_service_nothing_answers_for_is_started(tmp_path):
    """Nothing listening means start it, and a failed start is reported."""
    calls = install(root=tmp_path, exit_code=1)

    with pytest.raises(LocalAIServiceError, match='would not start'):
        # Port 9 refuses: nothing listens there
        client_for(root=tmp_path, base_url='http://127.0.0.1:9').create(
            model='reasoning', messages=MESSAGES
        )

    assert calls.read_text(encoding='utf-8').strip() == 'start'


def test_the_control_script_gets_the_same_environment_as_from_the_link(tmp_path, monkeypatch):
    """One environment for every caller of ai-service.sh: the folders and the user's bus."""
    record = tmp_path / 'environment'
    install(root=tmp_path, exit_code=1, environment_record=record)
    for name in ai_link.CONTROL_SCRIPT_ENVIRONMENT_VARIABLES:
        monkeypatch.setenv(name, f'/set/for/{name}')

    with pytest.raises(LocalAIServiceError, match='would not start'):
        client_for(root=tmp_path, base_url='http://127.0.0.1:9').create(
            model='reasoning', messages=MESSAGES
        )

    lines = record.read_text(encoding='utf-8').splitlines()
    recorded = dict(line.split('=', 1) for line in lines if '=' in line)
    expected = ai_link.control_script_environment()
    assert set(ai_link.CONTROL_SCRIPT_ENVIRONMENT_VARIABLES) <= expected.keys()
    assert {name: recorded.get(name) for name in expected} == expected


def test_too_little_memory_says_so_and_can_be_retried(service, tmp_path):
    """The script's memory exit becomes a clear error with a retryable status."""
    fake, base_url = service
    install(root=tmp_path, exit_code=ai_link.EXIT_NOT_ENOUGH_MEMORY)
    fake.ready_status = HTTPStatus.SERVICE_UNAVAILABLE

    with pytest.raises(LocalAIServiceError, match='not enough free memory') as error:
        client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert error.value.status_code == HTTPStatus.SERVICE_UNAVAILABLE


def test_a_service_that_never_gets_ready_stops_waiting(service, tmp_path, mocker):
    """Waiting for the models is bounded."""
    fake, base_url = service
    install(root=tmp_path)
    fake.ready_status = HTTPStatus.SERVICE_UNAVAILABLE
    readings = iter([0.0, 1.0, local_service.READY_TIMEOUT_SECONDS + 1.0])
    mocker.patch('glitchygames.clock.raw_counter_seconds', side_effect=lambda: next(readings))

    with pytest.raises(LocalAIServiceError, match='was not ready'):
        client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)


def test_waiting_uses_the_engines_sleep_by_default(service, tmp_path, mocker):
    """Without an injected sleep, waiting goes through the engine's clock."""
    fake, base_url = service
    install(root=tmp_path)
    fake.not_ready_for = 2
    sleep = mocker.patch('glitchygames.clock.raw_sleep')

    LocalAIClient(
        locations=ServiceLocations.in_one_folder(root=tmp_path), base_url=base_url
    ).create(model='reasoning', messages=MESSAGES)

    sleep.assert_called_with(local_service.READY_POLL_SECONDS)


def test_a_refusal_carries_its_status_for_the_callers_retries(service, tmp_path):
    """The service's status reaches the error, as Bitmappy's retries read it."""
    fake, base_url = service
    install(root=tmp_path)
    fake.chat_status = HTTPStatus.UNPROCESSABLE_ENTITY
    fake.chat_body = {'error': {'code': 'x', 'message': 'no'}}

    with pytest.raises(LocalAIServiceError, match='answered 422') as error:
        client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert error.value.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_a_dropped_connection_is_reported(service, tmp_path, mocker):
    """A transport failure becomes the client error, with no status."""
    _fake, base_url = service
    install(root=tmp_path)
    failure = local_service.httpx2.ReadError('the connection dropped')
    mocker.patch.object(local_service.httpx2, 'post', side_effect=failure)

    with pytest.raises(LocalAIServiceError, match='ReadError') as error:
        client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)

    assert error.value.status_code is None


def test_an_uninstalled_service_is_refused_at_once_and_not_retried(tmp_path):
    """Without the service there is nothing to retry, so the error is a ValueError."""
    with pytest.raises(LocalAIServiceNotInstalledError, match='not installed') as error:
        client_for(root=tmp_path, base_url='http://127.0.0.1:9')

    # Bitmappy's retries give up at once on a ValueError
    assert isinstance(error.value, ValueError)


def test_a_missing_key_is_reported_as_not_installed(service, tmp_path):
    """A damaged install is reported, not sent unauthenticated."""
    _fake, base_url = service
    install(root=tmp_path)
    (tmp_path / 'config' / 'service-api-key').unlink()

    with pytest.raises(LocalAIServiceNotInstalledError, match='no key'):
        client_for(root=tmp_path, base_url=base_url).create(model='reasoning', messages=MESSAGES)


def test_the_factory_makes_a_local_client_with_the_timeout(tmp_path, monkeypatch):
    """Only the local service answers for now, with the timeout asked for."""
    install(root=tmp_path)
    monkeypatch.setenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE, str(tmp_path))

    client = create_chat_client(timeout_seconds=12.0)

    assert isinstance(client, LocalAIClient)
    assert client.locations == ServiceLocations.in_one_folder(root=tmp_path)
    assert client.timeout_seconds == 12.0


def test_no_test_can_reach_the_real_service():
    """The harness points the install nowhere, so a client that isn't given one is refused.

    Without this, a test forgetting a fake client would start real models, on a machine with
    the service installed and only there.
    """
    assert not environment_holds(name=INSTALL_ROOT_ENVIRONMENT_VARIABLE, value=None)
    with pytest.raises(LocalAIServiceNotInstalledError):
        create_chat_client()


def test_without_the_variable_the_usual_install_is_used(monkeypatch, tmp_path):
    """Out of tests, the client looks where the Ansible role and the package install."""
    install(root=tmp_path)
    monkeypatch.delenv(INSTALL_ROOT_ENVIRONMENT_VARIABLE)
    monkeypatch.setenv(ai_link.USER_ROOT_ENVIRONMENT_VARIABLE, str(tmp_path))
    monkeypatch.setenv(ai_link.PROGRAM_ROOT_ENVIRONMENT_VARIABLE, str(tmp_path))

    assert LocalAIClient().locations == ServiceLocations.in_one_folder(root=tmp_path)


def test_a_platform_without_the_service_is_not_installed(monkeypatch, mocker):
    """No locations at all (Windows, a browser) is the same refusal as a missing script."""
    for name in (
        INSTALL_ROOT_ENVIRONMENT_VARIABLE,
        ai_link.PROGRAM_ROOT_ENVIRONMENT_VARIABLE,
        ai_link.USER_ROOT_ENVIRONMENT_VARIABLE,
    ):
        monkeypatch.delenv(name, raising=False)
    mocker.patch.object(ai_link.sys, 'platform', 'win32')

    with pytest.raises(LocalAIServiceNotInstalledError, match=r'ansible/ai_service\.yml'):
        LocalAIClient()


def test_the_client_reads_the_link_exit_code():
    """One copy of the control script's exit code: the link's."""
    assert local_service.EXIT_NOT_ENOUGH_MEMORY is ai_link.EXIT_NOT_ENOUGH_MEMORY


def test_a_stream_line_with_nothing_in_it_gives_nothing():
    """Blank lines, comments, the end marker and empty deltas."""
    for line in ('', ': comment', 'data: [DONE]', 'data: {"choices": [{"delta": {}}]}', 'data: {}'):
        assert local_service.pieces_of_stream_line(line=line) == []


def test_a_stream_line_tells_reasoning_from_answer():
    """llama.cpp writes them as separate fields."""
    line = 'data: {"choices": [{"delta": {"reasoning_content": "r", "content": "a"}}]}'

    pieces = local_service.pieces_of_stream_line(line=line)

    assert [(piece.text, piece.is_answer) for piece in pieces] == [('r', False), ('a', True)]


def test_a_dropped_stream_is_a_service_error(tmp_path, mocker):
    """The caller only ever sees the one error type."""
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin' / 'ai-service.sh').touch()
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config' / 'service-api-key').write_text('key', encoding='utf-8')
    client = local_service.LocalAIClient(locations=ServiceLocations.in_one_folder(root=tmp_path))
    mocker.patch.object(client, '_readiness', return_value=local_service.Readiness.READY)
    failure = local_service.httpx2.ReadError('the connection dropped')
    mocker.patch.object(local_service.httpx2, 'stream', side_effect=failure)

    with pytest.raises(local_service.LocalAIServiceError, match='ReadError'):
        list(client.stream(model='reasoning', messages=[]))
