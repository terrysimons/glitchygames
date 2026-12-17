"""Data models for the Bitmappy pixel art editor."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AIRequest:
    """Data structure for AI sprite generation requests."""

    prompt: str
    request_id: str
    messages: list[dict[str, str]]
    # The seed the AI service is asked to answer with; None sends none (glitchygames.ai.request_log)
    seed: int | None = None


@dataclass
class AIResponse:
    """Data structure for AI responses."""

    content: str | None
    error: str | None = None


@dataclass
class AIRequestState:
    """Tracks state of an AI request including retries."""

    original_prompt: str
    retry_count: int = 0
    last_error: str | None = None
    training_examples: list[dict[str, Any]] | None = None
    conversation_history: list[dict[str, str]] | None = None  # For multi-turn refinement
    last_sprite_content: str | None = None  # Last successfully generated sprite
    # What the current attempt sent, kept to log a failed attempt (glitchygames.ai.request_log).
    # Left out of comparisons: they are a record of the attempt, not part of the request's identity
    first_seed: int | None = field(default=None, compare=False)
    current_seed: int | None = field(default=None, compare=False)
    current_messages: list[dict[str, str]] | None = field(default=None, compare=False)
