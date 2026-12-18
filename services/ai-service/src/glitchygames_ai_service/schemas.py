"""The REST API's request and response bodies. Anything not declared here is refused."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# llama.cpp's LLAMA_DEFAULT_SEED (https://github.com/ggml-org/llama.cpp/blob/master/include/llama.h:
# ``#define LLAMA_DEFAULT_SEED 0xFFFFFFFF``): as a seed it means a random one
LLAMA_DEFAULT_SEED = 0xFFFFFFFF


class ReasoningEffort(StrEnum):
    """The efforts Bonsai 2's chat template accepts.

    Its template answers ``high`` with an HTTP 500, so that value is refused here. See
    https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/blob/main/KNOWN_ISSUES.md
    """

    NONE = 'none'
    LOW = 'low'
    MEDIUM = 'medium'
    XHIGH = 'xhigh'


class ChatMessage(BaseModel):
    """One message: text, or a list of text and image parts."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    role: str = Field(pattern='^(system|user|assistant|tool)$')
    content: str | list[dict[str, Any]]


class ChatRequest(BaseModel):
    """A chat completion request."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    model: str = 'reasoning'
    messages: list[ChatMessage] = Field(min_length=1)
    # None leaves it to the model server. Small limits end the model's reasoning before it
    # answers, which returns nothing
    max_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    top_p: float | None = Field(default=None, gt=0.0, le=1.0)
    # The model server's sampling seed: the same seed with the same request repeats an answer
    # on a model server that honors it (llama.cpp's llama-server takes ``seed`` per request).
    # 0xFFFFFFFF is llama.cpp's LLAMA_DEFAULT_SEED, which means "use a random seed"
    # (include/llama.h: "seed == LLAMA_DEFAULT_SEED to use a random seed"): it is not accepted
    # None leaves it to the model server
    seed: int | None = Field(default=None, ge=0, lt=LLAMA_DEFAULT_SEED)
    stream: bool = False
    response_format: dict[str, Any] | None = None
    reasoning_effort: ReasoningEffort | None = None


class EmbeddingRequest(BaseModel):
    """An embedding request."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    model: str = 'embedding'
    input: str | list[str]
    dimensions: int | None = Field(default=None, gt=0)


class ModelState(StrEnum):
    """A model's state. Each is distinct: installed isn't loaded, and loading isn't ready."""

    STOPPED = 'stopped'
    READY = 'ready'
    # Not answering yet: still loading, or too busy to answer its health check in time
    LOADING = 'loading'


class ModelDescription(BaseModel):
    """One model, as ``/v1/models`` and ``/v1/status`` report it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    id: str
    role: str
    state: ModelState
    dimensions: int | None = None


class ModelList(BaseModel):
    """The ``/v1/models`` response."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    object: str = 'list'
    data: list[ModelDescription]


class StatusResponse(BaseModel):
    """The ``/v1/status`` response."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    protocol_version: int
    sessions: int
    models: list[ModelDescription]


class LiveResponse(BaseModel):
    """The ``/health/live`` response."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    status: str = 'live'


class ReadyResponse(BaseModel):
    """The ``/health/ready`` response: ready means every model the last start selected answers.

    On a machine whose memory tier runs no embedding model, that is the reasoning model alone; with
    no selection yet, one model of each role (plans/lucid-circuit-linux.md, 6.4.1).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    ready: bool
    models: list[ModelDescription]


class ErrorBody(BaseModel):
    """An error's details."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Every error the service itself returns."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    error: ErrorBody
