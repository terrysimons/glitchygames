"""The chat data the engine's AI callers read, apart from any client that fetches it.

The local AI service's client (``glitchygames.ai.local_service``) answers with these, and every AI
caller is written against the ``ChatClient`` Protocol. They live here, without the client, because
the client imports httpx2, which a browser page does not have: a module that names a chat type
(Bitmappy's AI worker, loaded on every Bitmappy page) imports this, never the client.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Sequence


class ChatMessage(BaseModel):
    """A choice's message. Fields the service adds beyond these are ignored."""

    model_config = ConfigDict(frozen=True, extra='ignore')

    content: str | None = None


class ChatChoice(BaseModel):
    """One choice of a chat completion."""

    model_config = ConfigDict(frozen=True, extra='ignore')

    message: ChatMessage


class StreamedPiece(BaseModel):
    """One piece of a streamed answer: the answer itself, or the model's reasoning before it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    text: str
    is_answer: bool


class ChatCompletion(BaseModel):
    """A chat completion."""

    model_config = ConfigDict(frozen=True, extra='ignore')

    choices: tuple[ChatChoice, ...]


class ChatResponse(Protocol):
    """What a caller reads from a completion: ``choices[0].message.content``."""

    @property
    def choices(self) -> Sequence[Any]:
        """The completion's choices."""
        ...


class ChatCompletions(Protocol):
    """The chat completions endpoint."""

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        seed: int | None = None,
    ) -> ChatResponse:
        """Request a chat completion."""
        ...


class ChatEndpoints(Protocol):
    """The client's chat namespace."""

    @property
    def completions(self) -> ChatCompletions:
        """The chat completions endpoint."""
        ...


class ChatClient(Protocol):
    """What every AI caller uses, whatever answers it."""

    @property
    def chat(self) -> ChatEndpoints:
        """The client's chat namespace."""
        ...
