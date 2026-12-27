"""The service: REST for models, status and docs, and a WebSocket for each game's live link."""

import asyncio
import contextlib
import hmac
import json
import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Annotated, Any, TypeIs, override

import httpx2
from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse

from glitchygames_ai_service.schemas import (
    ChatRequest,
    EmbeddingRequest,
    ErrorBody,
    ErrorResponse,
    LiveResponse,
    ModelDescription,
    ModelList,
    ModelState,
    ReadyResponse,
    StatusResponse,
)
from glitchygames_ai_service.sessions import SessionTracker
from glitchygames_ai_service.settings import ModelEntry, ModelRole, Settings
from glitchygames_ai_service.workers import ModelUnavailableError, Workers

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine

    from starlette.types import Receive, Scope, Send

LOG = logging.getLogger(__name__)

# Bumped when the WebSocket's messages change incompatibly. A game and a service can be different
# versions, as they share no code, so they exchange this on connect
PROTOCOL_VERSION = 1
CLOSE_POLICY_VIOLATION = 1008
# WebSocket close codes in the range kept for applications
CLOSE_PROTOCOL_MISMATCH = 4001
CLOSE_BAD_HELLO = 4002
# The status nginx logs for a client that left before its answer. No client ever receives it
CLIENT_CLOSED_REQUEST = 499

# The default fonts off, as they'd reach the network, and no proxy configured for the same reason
DOCS_PAGE = """<!doctype html>
<html>
  <head>
    <title>GlitchyGames Local AI</title>
    <meta charset="utf-8">
  </head>
  <body>
    <script id="api-reference" data-url="/openapi.json"
      data-configuration='{"withDefaultFonts": false}'></script>
    <script src="/docs/scalar.js"></script>
  </body>
</html>
"""

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: {'model': ErrorResponse},
    status.HTTP_503_SERVICE_UNAVAILABLE: {'model': ErrorResponse},
}


class ServiceError(Exception):
    """An error with its own HTTP status, reported in the service's error format."""

    def __init__(self, *, status_code: int, code: str, message: str) -> None:
        """Describe the error.

        Args:
            status_code: The HTTP status.
            code: A stable, machine-readable name.
            message: What went wrong, for a person.

        """
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class RequestClaim:
    """One request's hold on a slot and on the models, given back once, however it ends."""

    def __init__(self, *, slots: RequestSlots) -> None:
        """Hold a slot.

        Args:
            slots: Where the slot goes back.

        """
        self.slots = slots
        self.released = False

    def release(self) -> None:
        """Give the slot back. A second call does nothing, so every path may call it."""
        if not self.released:
            self.released = True
            self.slots.give_back()


class RequestSlots:
    """A limit on requests in progress: over it, refuse rather than build an unbounded queue."""

    def __init__(self, *, limit: int, tracker: SessionTracker) -> None:
        """Start with every slot free.

        Args:
            limit: How many requests may run at once.
            tracker: Told of each request in flight: it uses the models, as a session does.

        """
        self.limit = limit
        self.tracker = tracker
        self.in_use = 0

    def take(self) -> RequestClaim:
        """Claim a slot.

        Returns:
            The claim, to release on every path (the response's own, for a stream).

        Raises:
            ServiceError: If every slot is in use.

        """
        if self.in_use >= self.limit:
            raise ServiceError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code='too_many_requests',
                message='Every request slot is in use; try again shortly',
            )
        self.in_use += 1
        self.tracker.request_started()
        return RequestClaim(slots=self)

    def give_back(self) -> None:
        """Free a slot: only a claim calls this, once."""
        self.in_use -= 1
        self.tracker.request_ended()


def error_json(*, code: str, message: str) -> dict[str, Any]:
    """Build the service's error body.

    Args:
        code: A stable, machine-readable name.
        message: What went wrong, for a person.

    Returns:
        The JSON-ready body.

    """
    return ErrorResponse(error=ErrorBody(code=code, message=message)).model_dump()


def token_matches(*, authorization: str | None, expected: str) -> bool:
    """Check a request's bearer token, in constant time.

    Args:
        authorization: The Authorization header, if any.
        expected: The service's token.

    Returns:
        Whether it matches.

    """
    return hmac.compare_digest(authorization or '', f'Bearer {expected}')


def merged_messages(*, request: ChatRequest) -> list[dict[str, Any]]:
    """Merge every system message into one leading message.

    Bonsai 2's template answers anything else with an HTTP 500. See
    https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/blob/main/KNOWN_ISSUES.md

    Args:
        request: The chat request.

    Returns:
        The messages to send.

    """
    system_texts = [
        str(message.content) for message in request.messages if message.role == 'system'
    ]
    others = [message.model_dump() for message in request.messages if message.role != 'system']
    if system_texts:
        return [{'role': 'system', 'content': '\n\n'.join(system_texts)}, *others]
    return others


def worker_chat_body(*, request: ChatRequest, alias: str) -> dict[str, Any]:
    """Build what a model server receives for a chat request.

    Args:
        request: The chat request.
        alias: The model that will answer.

    Returns:
        The JSON-ready body.

    """
    body: dict[str, Any] = {
        'model': alias,
        'messages': merged_messages(request=request),
        'stream': request.stream,
    }
    for name in ('max_tokens', 'temperature', 'top_p', 'seed', 'response_format'):
        value = getattr(request, name)
        if value is not None:
            body[name] = value
    if request.reasoning_effort is not None:
        body['chat_template_kwargs'] = {'reasoning_effort': request.reasoning_effort.value}
    return body


def worker_failed(*, error: httpx2.HTTPError) -> ServiceError:
    """Describe a model server's failure, without its request or any payload.

    Args:
        error: What httpx2 raised.

    Returns:
        The error to report.

    """
    LOG.warning('A model server failed: %s', type(error).__name__)
    return ServiceError(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        code='model_failed',
        message=f'The model server failed: {type(error).__name__}',
    )


def workers_of(request: Request) -> Workers:
    """Return the app's model servers.

    Args:
        request: The current request.

    Returns:
        The workers.

    """
    return request.app.state.workers


WorkersDependency = Annotated[Workers, Depends(workers_of)]


class ClaimedStreamingResponse(StreamingResponse):
    """A streamed response that owns what it holds: the model's stream and the request's claim.

    Starlette sends the response's start before it first pulls from the body, so a client that is
    gone by then leaves the body's generator never started, and a ``finally`` inside it never runs;
    one that leaves mid-stream leaves the generator to be finalized whenever it is collected. Both
    are the response's, closed and released when its ASGI call ends, whatever became of the body:
    an upstream stream left open is a model generating an answer nobody reads.
    """

    def __init__(
        self,
        content: AsyncIterator[bytes],
        *,
        upstream: httpx2.Response,
        claim: RequestClaim,
        status_code: int,
        media_type: str,
    ) -> None:
        """Hold the model's stream and the claim for the response's life.

        Args:
            content: The body.
            upstream: The model server's open response, which feeds the body.
            claim: The request's claim.
            status_code: The response's status.
            media_type: The response's media type.

        """
        super().__init__(content, status_code=status_code, media_type=media_type)
        self.upstream = upstream
        self.claim = claim

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Send the response, then close the model's stream and give the claim back."""
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.close()

    async def close(self) -> None:
        """Close the model's stream and give the claim back, whether or not it was ever sent."""
        try:
            await self.upstream.aclose()
        finally:
            self.claim.release()


async def stream_chat(
    *, workers: Workers, url: str, body: dict[str, Any], claim: RequestClaim
) -> StreamingResponse:
    """Start a streamed chat request, holding its claim until the response ends.

    Args:
        workers: The model servers.
        url: The model server's chat URL.
        body: What to send it.
        claim: The request's claim, which the response gives back.

    Returns:
        The streaming response.

    Raises:
        ServiceError: If the model server can't be reached.

    """
    try:
        upstream = await workers.client.send(
            workers.client.build_request('POST', url, json=body), stream=True
        )
    except httpx2.HTTPError as error:
        raise worker_failed(error=error) from error

    async def forward() -> AsyncIterator[bytes]:
        # Closing the upstream when the client leaves is what cancels the model's work. A failure
        # mid-stream is never retried, as part of the answer has already gone out
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            claim.release()

    return ClaimedStreamingResponse(
        forward(),
        upstream=upstream,
        status_code=upstream.status_code,
        media_type='text/event-stream',
        claim=claim,
    )


async def wait_for_the_client_to_leave(*, request: Request) -> None:
    """Wait until a request's client closes its connection.

    Only for a request whose body has been read, as this reads whatever the server has next.

    Args:
        request: The request.

    """
    while True:
        message = await request.receive()
        if message['type'] == 'http.disconnect':
            return


async def drop_answer(*, answering: asyncio.Task[Response]) -> None:
    """Stop an answer nobody will read, and close what it holds if it was already there.

    Args:
        answering: The task that gets the answer.

    """
    answering.cancel()
    await asyncio.wait((answering,))
    if answering.cancelled():
        return
    error = answering.exception()
    if error is not None:
        LOG.info('A model request nobody waits for had failed: %s', type(error).__name__)
        return
    response = answering.result()
    if isinstance(response, ClaimedStreamingResponse):
        await response.close()


async def answer_unless_the_client_leaves(
    *, request: Request, answer: Coroutine[Any, Any, Response]
) -> Response:
    """Get an answer, watching the client's connection meanwhile.

    A server tells an app that its client left only when asked (``receive``), so an endpoint that
    just awaits a model goes on for a client that is gone. When the client leaves first, the answer
    is cancelled, which closes its connection to the model server, and llama-server then stops
    generating. If both are there at once, the client has left: nobody would read the answer.

    Args:
        request: The request, its body already read.
        answer: Gets the answer. It is this one request's own work, so cancelling it must not stop
            anything another request waits for.

    Returns:
        The answer, or an empty response for a client that left. Whatever the answer raises is
        raised here.

    """
    answering = asyncio.create_task(answer)
    leaving = asyncio.create_task(wait_for_the_client_to_leave(request=request))
    answer_is_wanted = False
    try:
        await asyncio.wait((answering, leaving), return_when=asyncio.FIRST_COMPLETED)
        # Ended before the response starts, as a streamed one listens for the client itself
        leaving.cancel()
        await asyncio.wait((leaving,))
        if not leaving.cancelled():
            # Raises what the server raised, if its receive failed
            leaving.result()
            LOG.info('A client left before its answer')
            return Response(status_code=CLIENT_CLOSED_REQUEST)
        answer_is_wanted = True
        return answering.result()
    finally:
        if not answer_is_wanted:
            leaving.cancel()
            await drop_answer(answering=answering)


async def answer_from_a_model(
    *, request: Request, ask: Callable[[RequestClaim], Coroutine[Any, Any, Response]]
) -> Response:
    """Answer a request that needs a model: the one path every such endpoint takes.

    It claims a slot and the models for as long as the request lasts, and gives them up, with the
    request to the model server, as soon as the client leaves.

    Args:
        request: The request, its body already read.
        ask: Finds the model and asks it. A ``ClaimedStreamingResponse`` it returns takes the claim
            over; the claim is given back here for any other end.

    Returns:
        The response.

    Raises:
        ServiceError: If every slot is in use, or the model server failed.

    """
    slots: RequestSlots = request.app.state.slots
    claim = slots.take()
    # A stream's response gives the claim back itself, as it may end before its body starts
    handed_to_the_response = False
    try:
        response = await answer_unless_the_client_leaves(request=request, answer=ask(claim))
        handed_to_the_response = isinstance(response, ClaimedStreamingResponse)
    except httpx2.HTTPError as error:
        raise worker_failed(error=error) from error
    finally:
        if not handed_to_the_response:
            claim.release()
    return response


def is_json_object(value: object) -> TypeIs[dict[str, Any]]:
    """Say whether a value parsed from JSON is an object, whose keys JSON makes strings.

    Args:
        value: What ``json.loads`` returned.

    Returns:
        Whether it is an object.

    """
    return isinstance(value, dict)


async def serve_session(*, websocket: WebSocket, maximum_message_bytes: int) -> None:
    """Answer a session's messages until it closes. Agents join this in a later stage.

    Args:
        websocket: The session.
        maximum_message_bytes: The largest message accepted.

    """
    while True:
        text = await websocket.receive_text()
        if len(text) > maximum_message_bytes:
            await websocket.send_json({'type': 'error', 'code': 'message_too_large'})
            continue
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            await websocket.send_json({'type': 'error', 'code': 'invalid_json'})
            continue
        if is_json_object(message) and message.get('type') == 'ping':
            await websocket.send_json({'type': 'pong', 'sequence': message.get('sequence')})
        else:
            await websocket.send_json({'type': 'error', 'code': 'unknown_message'})


async def read_hello(*, websocket: WebSocket) -> dict[str, Any] | None:
    """Read a session's first message.

    Args:
        websocket: The session.

    Returns:
        The hello, or None if the first message isn't one (the session is then closed).

    """
    hello: object = None
    try:
        hello = json.loads(await websocket.receive_text())
    except json.JSONDecodeError:
        LOG.info('A session opened with something other than JSON')
    except WebSocketDisconnect:
        return None
    if is_json_object(hello) and hello.get('type') == 'hello':
        return hello
    await websocket.close(code=CLOSE_BAD_HELLO, reason='Expected a hello')
    return None


def models_are_ready(
    *, models: list[ModelDescription], selected: tuple[ModelEntry, ...] | None
) -> bool:
    """Say whether every model a run started answers, a reasoning model among them.

    Args:
        models: Every installed model as it is now.
        selected: The models the last start chose, or None when no start has named any.

    Returns:
        Whether they are ready. Before any run has named its models, a reasoning and an embedding
        model must both answer.

    """
    if selected is None:
        ready_roles = {model.role for model in models if model.state is ModelState.READY}
        return {ModelRole.REASONING.value, ModelRole.EMBEDDING.value} <= ready_roles
    selected_aliases = {model.alias for model in selected}
    return any(model.role is ModelRole.REASONING for model in selected) and all(
        model.state is ModelState.READY for model in models if model.id in selected_aliases
    )


def models_overall_state(*, models: list[ModelDescription]) -> ModelState:
    """Sum up the models for the shutdown timers: is anything up, and has the set settled?

    Args:
        models: Every installed model as it is now.

    Returns:
        ``READY`` when the set has settled: some model answers and none is loading (the rest are
        stopped, so a model that crashed leaves the others to be stopped). That holds on Linux,
        where a crashed model waits 10 s (``RestartSec``) before it restarts and so reads stopped
        between restarts; on macOS a model that crashed after more than 10 s of loading is
        respawned at once (``ThrottleInterval`` only spaces spawns), reads loading throughout, and
        only the loading cap ends the others' wait. ``STOPPED`` when every
        one is stopped (nothing is left to stop). ``LOADING`` for anything else: one that is still
        loading may yet need stopping, and a slow load must not start the unclaimed window.

    """
    states = {model.state for model in models}
    if states <= {ModelState.STOPPED}:
        return ModelState.STOPPED
    if ModelState.LOADING not in states:
        return ModelState.READY
    return ModelState.LOADING


def create_app(*, settings: Settings) -> FastAPI:  # noqa: C901, PLR0915 - every route, in one place
    """Build the service.

    Args:
        settings: The service's settings.

    Returns:
        The application.

    """
    service_key = settings.service_key_file.read_text(encoding='utf-8').strip()

    async def stop_models() -> None:
        """Run ``ai-service.sh stop``, which stops this service last."""
        process = await asyncio.create_subprocess_exec(str(settings.control_script), 'stop')
        returncode = await process.wait()
        if returncode != 0:
            # The models may be running still: the watcher sees them, and a later window stops them
            LOG.warning('ai-service.sh stop exited with %s', returncode)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
        application.state.workers = Workers(settings=settings)
        application.state.sessions = SessionTracker(
            grace_seconds=settings.shutdown_grace_seconds,
            on_last_session_gone=stop_models,
            unclaimed_seconds=settings.unclaimed_models_seconds,
        )
        application.state.slots = RequestSlots(
            limit=settings.maximum_concurrent_requests, tracker=application.state.sessions
        )

        async def models_state() -> ModelState:
            workers: Workers = application.state.workers
            return models_overall_state(models=await workers.describe_all())

        application.state.watcher = asyncio.create_task(
            application.state.sessions.watch_readiness(
                models_state=models_state, poll_seconds=settings.readiness_poll_seconds
            )
        )
        try:
            yield
        finally:
            application.state.watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await application.state.watcher
            application.state.sessions.close()
            await application.state.workers.close()

    application = FastAPI(
        title='GlitchyGames Local AI',
        version='0.1.0',
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )

    @application.exception_handler(ServiceError)
    async def service_error(_request: Request, error: ServiceError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=error_json(code=error.code, message=error.message),
        )

    @application.exception_handler(ModelUnavailableError)
    async def model_unavailable(_request: Request, error: ModelUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error_json(code='model_unavailable', message=str(error)),
        )

    async def require_token(request: Request) -> None:
        if not token_matches(
            authorization=request.headers.get('authorization'), expected=service_key
        ):
            raise ServiceError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code='unauthorized',
                message='A valid bearer token is required',
            )

    authorized = [Depends(require_token)]

    @application.get('/health/live', operation_id='healthLive', tags=['health'])
    async def health_live() -> LiveResponse:
        """Whether the API process is up."""
        return LiveResponse()

    @application.get(
        '/health/ready',
        operation_id='healthReady',
        tags=['health'],
        response_model=ReadyResponse,
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {'model': ReadyResponse}},
    )
    async def health_ready(workers: WorkersDependency) -> JSONResponse:
        """Whether every model this run started is answering, a reasoning model among them.

        A machine whose memory has no room for an embedding model runs a reasoning model alone.
        Before any run has named its models, a reasoning and an embedding model must both answer.
        """
        models = await workers.describe_all()
        ready = models_are_ready(models=models, selected=workers.selected_models())
        return JSONResponse(
            status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
            content=ReadyResponse(ready=ready, models=models).model_dump(mode='json'),
        )

    @application.get(
        '/v1/models',
        operation_id='listModels',
        tags=['models'],
        dependencies=authorized,
        responses=ERROR_RESPONSES,
    )
    async def list_models(workers: WorkersDependency) -> ModelList:
        """Every installed model and its state. Installed isn't the same as ready."""
        return ModelList(data=await workers.describe_all())

    @application.get(
        '/v1/status',
        operation_id='getStatus',
        tags=['status'],
        dependencies=authorized,
        responses=ERROR_RESPONSES,
    )
    async def get_status(request: Request, workers: WorkersDependency) -> StatusResponse:
        """Live sessions and each model's state."""
        return StatusResponse(
            protocol_version=PROTOCOL_VERSION,
            sessions=request.app.state.sessions.count,
            models=await workers.describe_all(),
        )

    @application.post(
        '/v1/embeddings',
        operation_id='createEmbeddings',
        tags=['models'],
        dependencies=authorized,
        responses=ERROR_RESPONSES,
    )
    async def create_embeddings(
        body: EmbeddingRequest, request: Request, workers: WorkersDependency
    ) -> Response:
        """Dense vectors from the embedding model, on a machine that runs one."""
        if not workers.has_role(role=ModelRole.EMBEDDING):
            raise ServiceError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code='no_embedding_model',
                message='this machine has no embedding model',
            )

        async def ask(_claim: RequestClaim) -> Response:
            model = await workers.resolve(name=body.model, role=ModelRole.EMBEDDING)
            if body.dimensions is not None and body.dimensions != model.dimensions:
                raise ServiceError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code='unsupported_dimensions',
                    message=f'{model.alias} makes {model.dimensions} dimensions only, for now',
                )
            response = await workers.client.post(
                f'{workers.base_url(model=model)}/v1/embeddings',
                json={'model': model.alias, 'input': body.input},
            )
            return Response(
                content=response.content,
                status_code=response.status_code,
                media_type='application/json',
            )

        return await answer_from_a_model(request=request, ask=ask)

    @application.post(
        '/v1/chat/completions',
        operation_id='createChatCompletion',
        tags=['models'],
        dependencies=authorized,
        responses=ERROR_RESPONSES,
    )
    async def create_chat_completion(
        body: ChatRequest, request: Request, workers: WorkersDependency
    ) -> Response:
        """Text and image requests to the reasoning model.

        Disconnecting cancels it. With ``stream``, the answer arrives as server-sent events.
        """

        async def ask(claim: RequestClaim) -> Response:
            model = await workers.resolve(name=body.model, role=ModelRole.REASONING)
            url = f'{workers.base_url(model=model)}/v1/chat/completions'
            worker_body = worker_chat_body(request=body, alias=model.alias)
            if body.stream:
                return await stream_chat(workers=workers, url=url, body=worker_body, claim=claim)
            response = await workers.client.post(url, json=worker_body)
            return Response(
                content=response.content,
                status_code=response.status_code,
                media_type='application/json',
            )

        return await answer_from_a_model(request=request, ask=ask)

    @application.get('/docs', include_in_schema=False)
    async def docs() -> HTMLResponse:
        return HTMLResponse(DOCS_PAGE)

    @application.get('/docs/scalar.js', include_in_schema=False)
    async def scalar_script() -> FileResponse:
        return FileResponse(settings.scalar_file, media_type='text/javascript')

    @application.websocket('/v1/session')
    async def session(websocket: WebSocket) -> None:
        """One game's live link. A browser can reach loopback, so token and Origin both count."""
        origin = websocket.headers.get('origin')
        if origin is not None and origin not in settings.allowed_origins:
            await websocket.close(code=CLOSE_POLICY_VIOLATION, reason='Origin not allowed')
            return
        if not token_matches(
            authorization=websocket.headers.get('authorization'), expected=service_key
        ):
            await websocket.close(code=CLOSE_POLICY_VIOLATION, reason='Invalid token')
            return
        await websocket.accept()
        hello = await read_hello(websocket=websocket)
        if hello is None:
            return
        if hello.get('protocol_version') != PROTOCOL_VERSION:
            await websocket.send_json(
                {
                    'type': 'refused',
                    'reason': 'protocol_version',
                    'protocol_version': PROTOCOL_VERSION,
                }
            )
            await websocket.close(code=CLOSE_PROTOCOL_MISMATCH, reason='Protocol version')
            return

        tracker: SessionTracker = websocket.app.state.sessions
        tracker.opened()
        try:
            workers: Workers = websocket.app.state.workers
            models = await workers.describe_all()
            await websocket.send_json(
                {
                    'type': 'welcome',
                    'protocol_version': PROTOCOL_VERSION,
                    'models': [model.model_dump(mode='json') for model in models],
                }
            )
            await serve_session(
                websocket=websocket, maximum_message_bytes=settings.maximum_message_bytes
            )
        except WebSocketDisconnect:
            LOG.info('A session closed')
        finally:
            tracker.closed()

    return application
