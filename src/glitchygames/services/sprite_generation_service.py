"""Sprite generation service, answered by the local AI service.

This service wraps the AI sprite generation functionality, providing a clean
interface for generating and refining sprites from text prompts.
"""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from glitchygames.ai.request_log import (
    FailedAttempt,
    draw_request_seed,
    log_failed_attempt,
)
from glitchygames.ai.sprite_generator import (
    build_refinement_messages,
    build_sprite_generation_messages,
    clean_ai_response,
    detect_animation_request,
    validate_ai_response,
)
from glitchygames.services.config import ServiceConfig
from glitchygames.services.exceptions import AIProviderError

if TYPE_CHECKING:
    from glitchygames.ai.chat_models import ChatClient

LOG = logging.getLogger('glitchygames.services.sprite_generation')

# What errors name as the source, as only the local service answers for now
LOCAL_PROVIDER = 'local-service'


@dataclass
class GenerationResult:
    """Result of a sprite generation request.

    Attributes:
        success: Whether the generation was successful
        toml_content: Generated TOML content (if successful)
        sprite_name: Extracted sprite name from TOML
        is_animated: Whether the sprite has animation
        frame_count: Number of frames (1 for static sprites)
        error: Error message (if unsuccessful)
        raw_response: Raw AI response before cleaning

    """

    success: bool
    toml_content: str | None = None
    sprite_name: str | None = None
    is_animated: bool = False
    frame_count: int = 1
    error: str | None = None
    raw_response: str | None = None


def _log_ai_failure(*, error: Exception) -> None:
    """Log a failed AI call, which the caller gets as ``AIProviderError``.

    The local AI service answering an error (not running, an unknown model) is expected, and the
    caller reports it in one line (the client's exit message, the route's 503 with its chained
    traceback), so its traceback is logged only at debug level. Anything else is a bug here and
    keeps its traceback.
    """
    from glitchygames.ai.local_service import LocalAIServiceError

    if isinstance(error, LocalAIServiceError):
        LOG.debug('AI API call failed', exc_info=error)
        return
    LOG.error('AI API call failed', exc_info=error)


def _log_failed_request(
    *,
    headline: str,
    messages: list[dict[str, Any]],
    reply: str | None,
    model: str,
    seed: int,
) -> None:
    """Log a failed request with what was asked, the reply (None if none came) and the seed.

    The service makes one attempt per request, so the attempt number is 1 of 1.
    """
    log_failed_attempt(
        log=LOG,
        failure=FailedAttempt(
            headline=headline,
            attempt=1,
            attempts_allowed=1,
            messages=messages,
            reply=reply,
            seed=seed,
            parameters={'model': model},
        ),
    )


class SpriteGenerationService:
    """Service for generating sprites.

    This service handles communication with the local AI service,
    building prompts, validating responses, and extracting sprite metadata.
    """

    def __init__(self, config: ServiceConfig | None = None) -> None:
        """Initialize the sprite generation service.

        Args:
            config: Service configuration. Uses defaults if not provided.

        """
        self.config = config or ServiceConfig.from_env()
        self._client: ChatClient | None = None

    def _ensure_client(self) -> ChatClient:
        """Lazily initialize the AI client.

        Returns:
            The client.

        Raises:
            AIProviderError: If the local AI service isn't available

        """
        if self._client is not None:
            return self._client

        # Imported here: a game that makes no AI request never loads the client
        from glitchygames.ai.local_service import LocalAIServiceError, create_chat_client

        try:
            self._client = create_chat_client(timeout_seconds=self.config.ai_timeout)
        except LocalAIServiceError as e:
            message = f'Failed to initialize AI client: {e}'
            raise AIProviderError(message, provider=LOCAL_PROVIDER, original_error=e) from e
        LOG.info('AI client initialized successfully')
        return self._client

    def _build_enhanced_prompt(
        self,
        prompt: str,
        *,
        width: int | None = None,
        height: int | None = None,
        frame_count: int | None = None,
        film_strip_count: int | None = None,
        animation_duration: float | None = None,
    ) -> str:
        """Build an enhanced prompt with size and animation hints.

        Args:
            prompt: The base prompt text.
            width: Optional sprite width in pixels.
            height: Optional sprite height in pixels.
            frame_count: Number of frames per animation.
            film_strip_count: Number of film strips/animations to create.
            animation_duration: Duration of animation in seconds.

        Returns:
            The enhanced prompt string with hints appended.

        """
        hints: list[str] = []

        if width and height:
            hints.append(f'{width}x{height} pixels')

        # Add animation hints if specified
        if frame_count or film_strip_count or animation_duration:
            animation_parts: list[str] = []
            if film_strip_count and film_strip_count > 1:
                animation_parts.append(f'{film_strip_count} film strips')
            if frame_count:
                animation_parts.append(f'{frame_count} frames each')
            if animation_duration:
                animation_parts.append(f'animated across {animation_duration} seconds')

            if animation_parts:
                hints.append(', '.join(animation_parts))

        if hints:
            return f'{prompt} ({"; ".join(hints)})'

        return prompt

    def _validate_and_build_result(
        self,
        raw_content: str | None,
        *,
        messages: list[dict[str, Any]],
        model: str,
        seed: int,
    ) -> GenerationResult:
        """Validate AI response content and build a GenerationResult.

        A reply that fails validation is logged with the request, the whole reply and the seed.

        Args:
            raw_content: Raw AI response content (may be None).
            messages: The messages the request sent.
            model: The model the request asked.
            seed: The seed the request sent.

        Returns:
            GenerationResult with validated sprite data or error details.

        """
        if raw_content is None:
            _log_failed_request(
                headline='AI returned empty response',
                messages=messages,
                reply=None,
                model=model,
                seed=seed,
            )
            return GenerationResult(
                success=False,
                error='AI returned empty response',
            )

        # Clean and validate the response (cleaning a str always gives a str; the `or ''` only
        # narrows the type)
        cleaned_content = clean_ai_response(raw_content) or ''

        is_valid, error_message = validate_ai_response(cleaned_content)

        if not is_valid:
            _log_failed_request(
                headline=f'AI response validation failed: {error_message}',
                messages=messages,
                reply=raw_content,
                model=model,
                seed=seed,
            )
            return GenerationResult(
                success=False,
                error=error_message,
                raw_response=raw_content,
            )

        # Extract metadata from the TOML
        sprite_name, is_animated, frame_count = self._extract_sprite_metadata(cleaned_content)

        LOG.info(
            'Successfully generated sprite: %s (animated=%s, frames=%s)',
            sprite_name,
            is_animated,
            frame_count,
        )

        return GenerationResult(
            success=True,
            toml_content=cleaned_content,
            sprite_name=sprite_name,
            is_animated=is_animated,
            frame_count=frame_count,
            raw_response=raw_content,
        )

    def generate_sprite(
        self,
        prompt: str,
        *,
        width: int | None = None,
        height: int | None = None,
        frame_count: int | None = None,
        film_strip_count: int | None = None,
        animation_duration: float | None = None,
        training_examples: list[dict[str, Any]] | None = None,
        model: str | None = None,
    ) -> GenerationResult:
        """Generate a new sprite from a text prompt.

        Args:
            prompt: User's sprite generation request
            width: Optional sprite width (adds size hint to prompt)
            height: Optional sprite height (adds size hint to prompt)
            frame_count: Number of frames per animation
            film_strip_count: Number of film strips/animations to create
            animation_duration: Duration of animation in seconds
            training_examples: Optional training examples for context
            model: Optional model override: a role, or an exact size's alias (e.g., 'bonsai-2-9b')

        Returns:
            GenerationResult with sprite data or error

        Raises:
            AIProviderError: If there's an issue with the AI provider

        """
        client = self._ensure_client()

        # Determine which model to use
        model_string = model or self.config.ai_model

        # Build enhanced prompt with all hints
        enhanced_prompt = self._build_enhanced_prompt(
            prompt,
            width=width,
            height=height,
            frame_count=frame_count,
            film_strip_count=film_strip_count,
            animation_duration=animation_duration,
        )

        # Build messages using the existing prompt builder
        messages = build_sprite_generation_messages(
            enhanced_prompt,
            training_examples=training_examples,
            include_size_hint=True,
            include_animation_hint=True,
        )

        # Make the API call
        seed = draw_request_seed()
        try:
            LOG.info('Generating sprite with model: %s (seed %s)', model_string, seed)
            response = client.chat.completions.create(
                model=model_string,
                messages=messages,
                seed=seed,
            )

            raw_content: str | None = response.choices[0].message.content
            LOG.debug('Raw AI response length: %s chars', len(raw_content or ''))

        except Exception as e:
            _log_ai_failure(error=e)
            _log_failed_request(
                headline=f'AI generation failed: {e}',
                messages=messages,
                reply=None,
                model=model_string,
                seed=seed,
            )
            message = f'AI generation failed: {e}'
            raise AIProviderError(
                message,
                provider=LOCAL_PROVIDER,
                original_error=e,
            ) from e

        return self._validate_and_build_result(
            raw_content, messages=messages, model=model_string, seed=seed
        )

    def refine_sprite(
        self,
        prompt: str,
        current_toml: str,
        conversation_history: list[dict[str, str]] | None = None,
    ) -> GenerationResult:
        """Refine an existing sprite based on a text prompt.

        Args:
            prompt: User's refinement request
            current_toml: Current sprite TOML content
            conversation_history: Optional previous conversation messages

        Returns:
            GenerationResult with refined sprite data or error

        Raises:
            AIProviderError: If there's an issue with the AI provider

        """
        client = self._ensure_client()

        # Build refinement messages
        messages = build_refinement_messages(
            prompt,
            current_toml,
            conversation_history=conversation_history,
        )

        # Make the API call
        seed = draw_request_seed()
        try:
            LOG.info('Refining sprite with model: %s (seed %s)', self.config.ai_model, seed)
            response = client.chat.completions.create(
                model=self.config.ai_model,
                messages=messages,
                seed=seed,
            )

            raw_content: str | None = response.choices[0].message.content
            LOG.debug('Raw AI response length: %s chars', len(raw_content or ''))

        except Exception as e:
            _log_ai_failure(error=e)
            _log_failed_request(
                headline=f'AI refinement failed: {e}',
                messages=messages,
                reply=None,
                model=self.config.ai_model,
                seed=seed,
            )
            message = f'AI refinement failed: {e}'
            raise AIProviderError(
                message,
                provider=LOCAL_PROVIDER,
                original_error=e,
            ) from e

        return self._validate_and_build_result(
            raw_content, messages=messages, model=self.config.ai_model, seed=seed
        )

    def _extract_sprite_metadata(self, toml_content: str) -> tuple[str | None, bool, int]:
        """Extract metadata from sprite TOML content.

        Args:
            toml_content: Sprite TOML content

        Returns:
            Tuple of (sprite_name, is_animated, frame_count); the name is None when the
            model's is not text with something in it.

        """
        from glitchygames.sprites.sprite_toml import parse_sprite_toml

        try:
            data = parse_sprite_toml(text=toml_content, source_name='the generated sprite')
        except (ValueError, KeyError, TypeError) as e:
            LOG.warning('Failed to parse TOML for metadata: %s', e)
            return 'unknown', False, 1

        # Get sprite name: the model's, only when it is text with something in it (a number or
        # a list there is no name, and callers use the name as text)
        name: object = data.get('sprite', {}).get('name', 'unnamed')
        sprite_name = name if isinstance(name, str) and name.strip() else None

        # Check if animated
        is_animated = 'animation' in data
        frame_count = 1

        if is_animated:
            # Count frames across all animations
            animations: Any = data.get('animation', [])
            if isinstance(animations, list):
                for animation in cast('list[Any]', animations):
                    animation_dict = cast('dict[str, Any]', animation)
                    if isinstance(animation, dict) and 'frame' in animation_dict:
                        animation_frames = cast('list[Any]', animation_dict.get('frame', []))
                        frame_count = max(frame_count, len(animation_frames))
            elif isinstance(animations, dict):
                # Single animation
                animation_single = cast('dict[str, Any]', animations)
                single_frames = cast('list[Any]', animation_single.get('frame', []))
                frame_count = len(single_frames)

        return sprite_name, is_animated, frame_count

    def is_animation_request(self, prompt: str) -> bool:
        """Check if the prompt is requesting an animated sprite.

        Args:
            prompt: User's sprite generation request

        Returns:
            True if animation keywords detected

        """
        return detect_animation_request(prompt)
