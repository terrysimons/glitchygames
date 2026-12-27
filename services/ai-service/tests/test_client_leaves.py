"""A client that goes away while a model works: its model request ends and its claim is given back.

Over real sockets, on one event loop: the real service under uvicorn, a fake model server that holds
its answers and sees its connections close, and a client that closes its own. The tests wait for
events, never for a time. Two timeouts remain: HANG_SECONDS turns a hang into a failure, and the
service's health check, which every request passes first, is given longer than that
(``patient_health_checks``), as at its own 1 s a starved machine gets a 503 instead.
"""

import asyncio
import gc
import json
import socket
from contextlib import asynccontextmanager

import pytest
import uvicorn
from fastapi.responses import Response
from starlette.requests import Request

from glitchygames_ai_service.app import (
    CLIENT_CLOSED_REQUEST,
    ClaimedStreamingResponse,
    answer_unless_the_client_leaves,
    create_app,
)
from glitchygames_ai_service.settings import ModelRole
from tests.conftest import AUTHORIZED

HANG_SECONDS = 10
CHAT = '/v1/chat/completions'
EMBEDDINGS = '/v1/embeddings'
CHAT_BODY = {'messages': [{'role': 'user', 'content': 'hi'}]}

# Every request that waits on a model. A new endpoint that does joins this table, or
# test_every_endpoint_that_asks_a_model_is_in_the_table fails
MODEL_REQUESTS = {
    'chat': (CHAT, CHAT_BODY),
    'streamed chat': (CHAT, {**CHAT_BODY, 'stream': True}),
    'embeddings': (EMBEDDINGS, {'input': 'a small cat'}),
}


class HoldingModelServer:
    """A model server that is ready, but holds each answer until its connection closes."""

    def __init__(self):
        self.asked = asyncio.Event()
        self.connection_closed = asyncio.Event()
        # Held once the answer has begun, rather than before its first byte
        self.begins_its_answer = False
        # Answers at once, holding nothing
        self.answers = False

    async def serve_connection(self, reader, writer):
        try:
            while head := await self.read_head(reader):
                length = next(
                    int(line.split(b':')[1])
                    for line in [*head.lower().split(b'\r\n'), b'content-length: 0']
                    if line.startswith(b'content-length:')
                )
                await reader.readexactly(length)
                if head.startswith(b'GET /health') or self.answers:
                    writer.write(b'HTTP/1.1 200 OK\r\ncontent-length: 2\r\n\r\n{}')
                    continue
                if self.begins_its_answer:
                    writer.write(
                        b'HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n7\r\ndata: 4\r\n'
                    )
                self.asked.set()
                # The end of the stream is the service closing its connection
                await reader.read()
                self.connection_closed.set()
                return
        finally:
            writer.close()

    @staticmethod
    async def read_head(reader):
        try:
            return await reader.readuntil(b'\r\n\r\n')
        except asyncio.IncompleteReadError, ConnectionResetError:
            return b''


class RunningService:
    """The service and its fake model server, with every claim given back on record."""

    def __init__(self, *, application, model_server, port):
        self.application = application
        self.model_server = model_server
        self.port = port
        self.claim_given_back = asyncio.Event()
        self.claims_given_back = 0

    async def send(self, *, path, body):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        await self.send_on(writer=writer, path=path, body=body)
        return reader, writer

    @staticmethod
    async def send_on(*, writer, path, body):
        content = json.dumps(body).encode()
        writer.write(
            f'POST {path} HTTP/1.1\r\nhost: service\r\ncontent-type: application/json\r\n'
            f'authorization: {AUTHORIZED["Authorization"]}\r\n'
            f'content-length: {len(content)}\r\n\r\n'.encode()
            + content
        )
        await writer.drain()

    def record_claims(self, *, mocker):
        """Note each claim given back, from now on."""
        slots = self.application.state.slots
        give_back = slots.give_back

        def recorded():
            give_back()
            self.claims_given_back += 1
            self.claim_given_back.set()

        mocker.patch.object(slots, 'give_back', side_effect=recorded)


@asynccontextmanager
async def running_service(*, settings):
    """Serve the app and its fake model server, and check nothing is left when they end."""
    loop = asyncio.get_running_loop()
    problems = []
    loop.set_exception_handler(lambda _loop, context: problems.append(context['message']))
    model_server = HoldingModelServer()
    async with asyncio.timeout(HANG_SECONDS):
        listener = await asyncio.start_server(model_server.serve_connection, '127.0.0.1', 0)
        model_port = listener.sockets[0].getsockname()[1]
        application = create_app(
            settings=settings.model_copy(
                update={
                    'models': tuple(
                        model.model_copy(update={'port': model_port})
                        for model in settings.models
                        if model.alias != 'bonsai-2-2b'
                    )
                }
            )
        )
        with socket.socket() as service_socket:
            service_socket.bind(('127.0.0.1', 0))
            # Listening before the server starts: a client that connects early waits its turn
            service_socket.listen()
            # The graceful wait matters only to a failing test: a passing one leaves no request
            server = uvicorn.Server(
                uvicorn.Config(application, log_level='error', timeout_graceful_shutdown=1)
            )
            serving = asyncio.create_task(server.serve(sockets=[service_socket]))
            try:
                yield RunningService(
                    application=application,
                    model_server=model_server,
                    port=service_socket.getsockname()[1],
                )
            finally:
                server.should_exit = True
                await serving
                listener.close()
                listener.close_clients()
                await listener.wait_closed()
    gc.collect()
    assert problems == []


@pytest.mark.parametrize('begins_its_answer', [False, True], ids=['silent', 'answering'])
@pytest.mark.parametrize('name', MODEL_REQUESTS)
def test_a_client_that_leaves_ends_its_model_request_and_its_claim(
    settings, mocker, name, begins_its_answer
):
    """The invariant: no endpoint keeps a model working, or a claim, for a client that left."""
    path, body = MODEL_REQUESTS[name]

    async def scenario():
        async with running_service(settings=settings) as service:
            service.model_server.begins_its_answer = begins_its_answer
            _reader, writer = await service.send(path=path, body=body)
            await service.model_server.asked.wait()
            service.record_claims(mocker=mocker)
            assert service.application.state.sessions.requests == 1

            writer.close()

            await service.model_server.connection_closed.wait()
            await service.claim_given_back.wait()
            assert service.application.state.slots.in_use == 0
            assert service.application.state.sessions.requests == 0
        assert service.claims_given_back == 1

    asyncio.run(scenario())


def test_every_endpoint_that_asks_a_model_is_in_the_table(settings):
    paths = create_app(settings=settings).openapi()['paths']

    posts = {path for path, operations in paths.items() if 'post' in operations}

    assert posts == {path for path, _body in MODEL_REQUESTS.values()}


def test_one_client_leaving_does_not_end_anothers_request(settings):
    async def scenario():
        async with running_service(settings=settings) as service:
            service.model_server.answers = True
            first_reader, first_writer = await service.send(path=CHAT, body=CHAT_BODY)
            await first_reader.readuntil(b'{}')
            service.model_server.answers = False
            _reader, leaving = await service.send(path=CHAT, body=CHAT_BODY)
            await service.model_server.asked.wait()
            service.model_server.answers = True

            leaving.close()
            await service.model_server.connection_closed.wait()

            # The same connection again: watching for its client took nothing of its next request
            await service.send_on(writer=first_writer, path=EMBEDDINGS, body={'input': 'a cat'})
            assert (await first_reader.readline()).startswith(b'HTTP/1.1 200')
            first_writer.close()

    asyncio.run(scenario())


def test_a_client_that_leaves_while_its_model_is_looked_for_ends_the_search(settings, mocker):
    async def scenario():
        searching = asyncio.Event()
        search_ended = asyncio.Event()

        async def search(*, name, role):
            assert (name, role) == ('reasoning', ModelRole.REASONING)
            searching.set()
            try:
                await asyncio.Event().wait()
            finally:
                search_ended.set()

        async with running_service(settings=settings) as service:
            # One request through first: the workers exist once the service has started
            service.model_server.answers = True
            reader, writer = await service.send(path=CHAT, body=CHAT_BODY)
            await reader.readuntil(b'{}')
            mocker.patch.object(service.application.state.workers, 'resolve', side_effect=search)
            await service.send_on(writer=writer, path=CHAT, body=CHAT_BODY)
            await searching.wait()
            service.record_claims(mocker=mocker)

            writer.close()

            await search_ended.wait()
            await service.claim_given_back.wait()
            assert not service.model_server.asked.is_set()
            assert service.application.state.slots.in_use == 0

    asyncio.run(scenario())


class Connection:
    """The client's side of one request, as a server's ``receive`` gives it."""

    def __init__(self):
        self.messages = asyncio.Queue()
        self.request = Request({'type': 'http'}, receive=self.messages.get)

    def leave(self):
        self.messages.put_nowait({'type': 'http.disconnect'})


def run_and_expect_nothing_left(scenario):
    """Run a scenario, then check that it left no task running and no exception unretrieved."""
    problems = []

    async def checked():
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: problems.append(context['message'])
        )
        async with asyncio.timeout(HANG_SECONDS):
            await scenario()
        gc.collect()
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(checked())
    assert problems == []


def streamed_answer(*, mocker):
    """Build a streamed response whose model stream and claim record their end."""

    async def content():
        yield b''

    return ClaimedStreamingResponse(
        content(),
        upstream=mocker.Mock(aclose=mocker.AsyncMock()),
        claim=mocker.Mock(),
        status_code=200,
        media_type='text/event-stream',
    )


def test_a_stream_that_opens_as_its_client_leaves_is_closed(mocker):
    streaming = streamed_answer(mocker=mocker)

    async def scenario():
        connection = Connection()

        async def answer():
            # Both are there when the wait ends
            connection.leave()
            return streaming

        response = await answer_unless_the_client_leaves(
            request=connection.request, answer=answer()
        )

        assert response.status_code == CLIENT_CLOSED_REQUEST
        streaming.upstream.aclose.assert_awaited_once()
        streaming.claim.release.assert_called_once()

    run_and_expect_nothing_left(scenario)


def test_an_answer_that_is_ready_as_its_client_leaves_is_dropped():
    async def scenario():
        connection = Connection()

        async def answer():
            # Both are there when the wait ends
            connection.leave()
            return Response(content=b'42')

        response = await answer_unless_the_client_leaves(
            request=connection.request, answer=answer()
        )

        assert response.status_code == CLIENT_CLOSED_REQUEST
        assert response.body == b''

    run_and_expect_nothing_left(scenario)


@pytest.mark.parametrize('fails_while_cancelled', [False, True])
def test_a_model_that_fails_as_its_client_leaves_leaves_no_exception_behind(fails_while_cancelled):
    async def scenario():
        connection = Connection()

        async def answer():
            connection.leave()
            message = 'the model failed'
            try:
                if fails_while_cancelled:
                    await asyncio.Event().wait()
            finally:
                raise RuntimeError(message)

        response = await answer_unless_the_client_leaves(
            request=connection.request, answer=answer()
        )

        assert response.status_code == CLIENT_CLOSED_REQUEST

    run_and_expect_nothing_left(scenario)


def test_only_a_disconnect_is_taken_for_the_client_leaving():
    async def scenario():
        connection = Connection()
        answered = Response(content=b'42')
        more_body_read = asyncio.Event()

        async def receive():
            if connection.messages.empty():
                more_body_read.set()
            return await connection.messages.get()

        connection.messages.put_nowait({'type': 'http.request', 'body': b'', 'more_body': False})

        async def answer():
            await more_body_read.wait()
            return answered

        response = await answer_unless_the_client_leaves(
            request=Request({'type': 'http'}, receive=receive), answer=answer()
        )

        assert response is answered

    run_and_expect_nothing_left(scenario)


def test_a_request_cancelled_by_the_server_cancels_its_model_request():
    async def scenario():
        connection = Connection()
        asked = asyncio.Event()
        ended = asyncio.Event()

        async def answer():
            asked.set()
            try:
                await asyncio.Event().wait()
            finally:
                ended.set()

        handling = asyncio.create_task(
            answer_unless_the_client_leaves(request=connection.request, answer=answer())
        )
        await asked.wait()
        handling.cancel()
        with pytest.raises(asyncio.CancelledError):
            await handling

        assert ended.is_set()

    run_and_expect_nothing_left(scenario)


def test_a_request_cancelled_just_as_its_stream_opens_closes_the_stream(mocker):
    streaming = streamed_answer(mocker=mocker)

    async def scenario():
        watch_is_ending = asyncio.Event()

        async def receive():
            try:
                await asyncio.Event().wait()
            finally:
                # The stream is open and the watch told to end: hold it there for the server's
                # cancel, which ends this wait too
                watch_is_ending.set()
                await asyncio.Event().wait()

        async def answer():
            return streaming

        handling = asyncio.create_task(
            answer_unless_the_client_leaves(
                request=Request({'type': 'http'}, receive=receive), answer=answer()
            )
        )
        await watch_is_ending.wait()
        handling.cancel()
        with pytest.raises(asyncio.CancelledError):
            await handling

        streaming.upstream.aclose.assert_awaited_once()
        streaming.claim.release.assert_called_once()

    run_and_expect_nothing_left(scenario)


def test_a_server_whose_receive_fails_is_not_taken_for_a_client_leaving():
    async def scenario():
        asked = asyncio.Event()
        ended = asyncio.Event()

        async def receive():
            await asked.wait()
            message = 'receive failed'
            raise RuntimeError(message)

        async def answer():
            asked.set()
            try:
                await asyncio.Event().wait()
            finally:
                ended.set()

        with pytest.raises(RuntimeError, match='receive failed'):
            await answer_unless_the_client_leaves(
                request=Request({'type': 'http'}, receive=receive), answer=answer()
            )

        assert ended.is_set()

    run_and_expect_nothing_left(scenario)
