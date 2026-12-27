"""Tests for sprite generation service.

The AI client (the local AI service's) is the boundary and is replaced with a fake.
"""

import logging

import pytest

from glitchygames import randomness
from glitchygames.ai.request_log import AI_SEED_BITS, AI_SEED_STREAM_NAME
from glitchygames.services.config import ServiceConfig
from glitchygames.services.exceptions import AIProviderError
from glitchygames.services.sprite_generation_service import (
    GenerationResult,
    SpriteGenerationService,
)
from tests.services.stand_in_ai_client import FakeAIClient


class TestGenerationResult:
    """Test suite for GenerationResult dataclass."""

    def test_successful_result(self):
        """Test successful generation result."""
        result = GenerationResult(
            success=True,
            toml_content="[sprite]\nname = 'test'",
            sprite_name='test',
            is_animated=False,
            frame_count=1,
        )

        assert result.success is True
        assert result.sprite_name == 'test'
        assert result.error is None

    def test_failed_result(self):
        """Test failed generation result."""
        result = GenerationResult(
            success=False,
            error='AI response invalid',
        )

        assert result.success is False
        assert result.toml_content is None
        assert result.error == 'AI response invalid'


class TestSpriteGenerationService:
    """Test suite for SpriteGenerationService."""

    def test_initialization_with_config(self):
        """Test service initialization with custom config."""
        config = ServiceConfig(ai_model='gpt-4')
        service = SpriteGenerationService(config)

        assert service.config.ai_model == 'gpt-4'

    def test_initialization_default_config(self):
        """Test service initialization with default config."""
        service = SpriteGenerationService()

        assert service.config is not None
        assert service._client is None  # Lazy initialization

    def test_ensure_client_service_not_installed(self, mocker):
        """AIProviderError is raised when the local AI service is not installed."""
        from glitchygames.ai.local_service import LocalAIServiceNotInstalledError

        service = SpriteGenerationService()
        mocker.patch(
            'glitchygames.ai.local_service.create_chat_client',
            side_effect=LocalAIServiceNotInstalledError('not installed'),
        )

        with pytest.raises(AIProviderError):
            service._ensure_client()

    def test_is_animation_request_true(self):
        """Test animation detection for animation keywords."""
        service = SpriteGenerationService()

        assert service.is_animation_request('create a walking animation') is True
        assert service.is_animation_request('make a 2-frame idle sprite') is True
        assert service.is_animation_request('bouncing ball') is True

    def test_is_animation_request_false(self):
        """Test animation detection for static requests."""
        service = SpriteGenerationService()

        assert service.is_animation_request('16x16 red heart') is False
        assert service.is_animation_request('simple sword sprite') is False

    def test_extract_sprite_metadata_static(self):
        """Test metadata extraction from static sprite."""
        service = SpriteGenerationService()

        toml_content = """
[sprite]
name = "heart"
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 255
green = 0
blue = 0
"""
        name, is_animated, frame_count = service._extract_sprite_metadata(toml_content)

        assert name == 'heart'
        assert is_animated is False
        assert frame_count == 1

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.services.sprite_generation',
        'Failed to parse TOML for metadata: the generated sprite: version 3 is newer',
    )
    def test_extract_sprite_metadata_reads_a_versioned_sprite_and_not_a_newer_one(self):
        """A version 1 header is read through; a newer file is not read as if it were old."""
        service = SpriteGenerationService()
        body = '[sprite]\nname = "heart"\npixels = "#"\n'

        headed = service._extract_sprite_metadata(
            '[glitchygames]\nkind = "sprite"\nversion = 1\n\n' + body
        )
        future = service._extract_sprite_metadata(
            '[glitchygames]\nkind = "sprite"\nversion = 3\n\n' + body
        )

        assert headed == ('heart', False, 1)
        assert future == ('unknown', False, 1)

    def test_extract_sprite_metadata_animated(self):
        """Test metadata extraction from animated sprite."""
        service = SpriteGenerationService()

        toml_content = """
[sprite]
name = "blink"

[[animation]]
namespace = "idle"
frame_interval = 0.5

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = "##"

[[animation.frame]]
namespace = "idle"
frame_index = 1
pixels = ".."

[colors."#"]
red = 255
green = 255
blue = 255

[colors."."]
red = 0
green = 0
blue = 0
"""
        name, is_animated, frame_count = service._extract_sprite_metadata(toml_content)

        assert name == 'blink'
        assert is_animated is True
        assert frame_count == 2

    @pytest.mark.parametrize('name_value', ['5', 'true', '["a", "b"]', '""', '"   "'])
    def test_a_name_that_is_not_text_is_no_name(self, name_value):
        """The model's name is a sprite's name only when it is text with something in it."""
        service = SpriteGenerationService()
        toml_content = f'[sprite]\nname = {name_value}\npixels = "#"\n'

        name, _is_animated, _frame_count = service._extract_sprite_metadata(toml_content)

        assert name is None

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.services.sprite_generation',
        'Failed to parse TOML for metadata: the generated sprite is not valid TOML',
    )
    def test_extract_sprite_metadata_invalid_toml(self):
        """Test metadata extraction with invalid TOML."""
        service = SpriteGenerationService()

        toml_content = 'this is not valid toml {'

        name, is_animated, frame_count = service._extract_sprite_metadata(toml_content)

        assert name == 'unknown'
        assert is_animated is False
        assert frame_count == 1


VALID_STATIC_TOML = """[sprite]
name = "heart"
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 255
green = 0
blue = 0"""

VALID_ANIMATED_TOML = """[sprite]
name = "spinner"

[[animation]]
namespace = "spin"

[[animation.frame]]
pixels = "#"

[[animation.frame]]
pixels = "#"

[[animation.frame]]
pixels = "#"

[[animation]]
namespace = "rest"

[[animation.frame]]
pixels = "#"

[colors."#"]
red = 1
green = 2
blue = 3"""


def _service_answering(reply):
    """Build a service whose AI client answers `reply` (a string, None or an exception).

    Returns:
        The service and its fake client.

    """
    service = SpriteGenerationService(ServiceConfig(ai_model='model-x'))
    client = FakeAIClient(reply=reply)
    service._client = client
    return service, client


class TestEnsureClient:
    """_ensure_client imports the local service's client lazily, builds one and reuses it."""

    def test_builds_the_client_once(self, mocker):
        """The client comes from create_chat_client, with the config's timeout, and is cached."""
        client = object()
        create_chat_client = mocker.patch(
            'glitchygames.ai.local_service.create_chat_client',
            return_value=client,
        )
        service = SpriteGenerationService(ServiceConfig(ai_model='m', ai_timeout=42))

        assert service._ensure_client() is client
        assert service._ensure_client() is client
        create_chat_client.assert_called_once_with(timeout_seconds=42)

    def test_service_not_installed_names_the_local_provider(self, mocker):
        """Service not installed: an AIProviderError naming it and the original error."""
        from glitchygames.ai.local_service import LocalAIServiceNotInstalledError

        failure = LocalAIServiceNotInstalledError('not installed')
        mocker.patch('glitchygames.ai.local_service.create_chat_client', side_effect=failure)
        service = SpriteGenerationService(ServiceConfig(ai_model='m'))

        with pytest.raises(AIProviderError, match='Failed to initialize AI client') as raised:
            service._ensure_client()

        assert raised.value.provider == 'local-service'
        assert raised.value.original_error is failure
        assert service._client is None


class TestBuildEnhancedPrompt:
    """_build_enhanced_prompt appends size and animation hints in parentheses."""

    def test_no_hints_keeps_the_prompt(self):
        """Without hints the prompt is unchanged."""
        service = SpriteGenerationService(ServiceConfig())

        assert service._build_enhanced_prompt('a sword') == 'a sword'

    def test_size_needs_both_dimensions(self):
        """A width alone adds no size hint."""
        service = SpriteGenerationService(ServiceConfig())

        assert service._build_enhanced_prompt('a sword', width=16) == 'a sword'

    def test_all_hints(self):
        """Size, film strips, frames and duration are joined in order."""
        service = SpriteGenerationService(ServiceConfig())

        enhanced = service._build_enhanced_prompt(
            'a slime',
            width=32,
            height=24,
            frame_count=4,
            film_strip_count=2,
            animation_duration=1.5,
        )

        assert enhanced == (
            'a slime (32x24 pixels; 2 film strips, 4 frames each, animated across 1.5 seconds)'
        )

    def test_a_single_film_strip_is_not_mentioned(self):
        """film_strip_count of 1 adds nothing, and alone it leaves the prompt unchanged."""
        service = SpriteGenerationService(ServiceConfig())

        assert service._build_enhanced_prompt('a coin', film_strip_count=1) == 'a coin'
        assert (
            service._build_enhanced_prompt('a coin', film_strip_count=1, frame_count=3)
            == 'a coin (3 frames each)'
        )


class TestGenerateSprite:
    """generate_sprite sends the built messages and validates the reply."""

    def test_successful_generation(self):
        """A valid reply gives a successful result with the sprite's metadata."""
        service, client = _service_answering(VALID_STATIC_TOML)

        result = service.generate_sprite('a heart', width=8, height=8)

        assert result.success is True
        assert result.toml_content == VALID_STATIC_TOML
        assert result.sprite_name == 'heart'
        assert result.is_animated is False
        assert result.frame_count == 1
        assert result.raw_response == VALID_STATIC_TOML
        (request,) = client.requests
        assert request['model'] == 'model-x'
        assert 'max_tokens' not in request
        assert 'a heart (8x8 pixels)' in request['messages'][-1]['content']

    def test_model_override_and_training_examples(self):
        """A model override is used; training examples reach the prompt."""
        service, client = _service_answering(VALID_STATIC_TOML)
        example = {'name': 'example', 'raw_content': '[sprite]\nname = "example_marker"'}

        service.generate_sprite('a heart', model='bonsai-2-9b', training_examples=[example])

        request = client.requests[0]
        assert request['model'] == 'bonsai-2-9b'
        assert any('example_marker' in message['content'] for message in request['messages'])

    def test_markdown_wrapped_reply_is_cleaned(self):
        """A reply in a ```toml fence is cleaned before validation; raw_response keeps it."""
        raw_reply = f'Here you go:\n```toml\n{VALID_STATIC_TOML}\n```'
        service, _ = _service_answering(raw_reply)

        result = service.generate_sprite('a heart')

        assert result.success is True
        assert result.toml_content == VALID_STATIC_TOML
        assert result.raw_response == raw_reply

    def test_animated_reply_counts_the_longest_animation(self):
        """frame_count is the longest animation's frame count."""
        service, _ = _service_answering(VALID_ANIMATED_TOML)

        result = service.generate_sprite('a spinning thing')

        assert result.success is True
        assert result.is_animated is True
        assert result.frame_count == 3

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI returned empty response'
    )
    def test_empty_reply(self):
        """A None reply gives 'AI returned empty response'."""
        service, _ = _service_answering(None)

        result = service.generate_sprite('a heart')

        assert result.success is False
        assert result.error == 'AI returned empty response'
        assert result.raw_response is None

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.services.sprite_generation',
        'AI response validation failed: Missing [colors] section',
    )
    def test_invalid_reply(self):
        """A reply missing the colors section fails validation with that error."""
        raw_reply = '[sprite]\nname = "x"'
        service, _ = _service_answering(raw_reply)

        result = service.generate_sprite('a heart')

        assert result.success is False
        assert result.error == 'Missing [colors] section'
        assert result.raw_response == raw_reply

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.services.sprite_generation',
        'AI response validation failed: Missing [colors] section',
    )
    def test_failed_reply_is_logged_with_the_request_the_whole_reply_and_the_seed(self, caplog):
        """A failed attempt logs what was asked, what came back whole and the seed it sent."""
        raw_reply = '[sprite]\nname = "x"\n# the whole reply, to its last line'
        service, client = _service_answering(raw_reply)

        service.generate_sprite('a heart with a marker_prompt_text')

        (request,) = client.requests
        (record,) = [
            logged for logged in caplog.records if 'validation failed' in logged.getMessage()
        ]
        assert record.levelno == logging.WARNING
        text = record.getMessage()
        assert f'seed: {request["seed"]}' in text
        assert 'marker_prompt_text' in text
        assert raw_reply in text

    def test_each_request_sends_a_seed_drawn_from_the_named_stream(self):
        """The seed is the named stream's draw, so --random-seed repeats a request."""
        service, client = _service_answering(VALID_STATIC_TOML)

        randomness.reset_streams(seed=5)
        service.generate_sprite('a heart')
        service.refine_sprite('bigger', VALID_STATIC_TOML)
        randomness.reset_streams(seed=5)
        service.generate_sprite('a heart')

        first, refinement, repeated = (request['seed'] for request in client.requests)
        assert first == repeated
        assert first != refinement
        randomness.reset_streams(seed=5)
        assert first == randomness.random_stream(AI_SEED_STREAM_NAME).getrandbits(AI_SEED_BITS)

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI returned empty response'
    )
    def test_no_reply_logs_the_request_and_the_seed(self, caplog):
        """A reply with no content is a failed attempt: the record has the request and seed."""
        service, client = _service_answering(None)

        service.generate_sprite('a heart with a marker_prompt_text')

        (request,) = client.requests
        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI returned empty response')
        )
        assert f'seed: {request["seed"]}' in text
        assert 'marker_prompt_text' in text
        assert text.endswith('reply:\n(none)')

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.services.sprite_generation', 'AI API call failed'
    )
    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI generation failed: timed out'
    )
    def test_a_failed_generation_call_logs_the_request_and_the_seed(self, caplog):
        """A raised call on the generate path is logged with what was asked and the seed."""
        service, client = _service_answering(ConnectionError('timed out'))

        with pytest.raises(AIProviderError):
            service.generate_sprite('a heart with a marker_prompt_text')

        (request,) = client.requests
        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI generation failed')
        )
        assert f'seed: {request["seed"]}' in text
        assert 'marker_prompt_text' in text
        assert text.endswith('reply:\n(none)')

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.services.sprite_generation', 'AI API call failed'
    )
    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI refinement failed: timed out'
    )
    def test_a_failed_refinement_call_logs_the_request_and_the_seed(self, caplog):
        """A raised call is logged with what was asked and the seed it sent, on both paths."""
        service, client = _service_answering(ConnectionError('timed out'))

        with pytest.raises(AIProviderError):
            service.refine_sprite('bigger marker_prompt_text', VALID_STATIC_TOML)

        (request,) = client.requests
        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI refinement failed')
        )
        assert f'seed: {request["seed"]}' in text
        assert 'marker_prompt_text' in text
        assert text.endswith('reply:\n(none)')

    @pytest.mark.expected_log(
        'WARNING',
        'glitchygames.services.sprite_generation',
        'AI response validation failed: Empty response',
    )
    def test_blank_reply_fails_validation(self):
        """An empty-string reply is cleaned to '' and fails as an empty response."""
        service, _ = _service_answering('')

        result = service.generate_sprite('a heart')

        assert result.success is False
        assert result.error == 'Empty response'

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.services.sprite_generation', 'AI API call failed'
    )
    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI generation failed: timed out'
    )
    def test_api_failure_raises_provider_error(self):
        """An exception from the API becomes an AIProviderError naming the provider."""
        failure = ConnectionError('timed out')
        service, _ = _service_answering(failure)

        with pytest.raises(AIProviderError, match='AI generation failed: timed out') as raised:
            service.generate_sprite('a heart')

        assert raised.value.provider == 'local-service'
        assert raised.value.original_error is failure


class TestRefineSprite:
    """refine_sprite sends the current sprite and history and validates the reply."""

    def test_successful_refinement(self):
        """The current TOML and the history reach the request; the reply is validated."""
        service, client = _service_answering(VALID_STATIC_TOML)
        history = [
            {'role': 'user', 'content': 'earlier request'},
            {'role': 'assistant', 'content': 'earlier sprite'},
        ]

        result = service.refine_sprite(
            'make it red', '[sprite]\nname = "old"', conversation_history=history
        )

        assert result.success is True
        assert result.sprite_name == 'heart'
        request = client.requests[0]
        assert request['model'] == 'model-x'
        assert 'max_tokens' not in request
        assert request['messages'][3:5] == history
        assert 'name = "old"' in request['messages'][-1]['content']
        assert 'make it red' in request['messages'][-1]['content']

    @pytest.mark.expected_log(
        'ERROR', 'glitchygames.services.sprite_generation', 'AI API call failed'
    )
    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI refinement failed: overloaded'
    )
    def test_api_failure_raises_provider_error(self):
        """An exception from the API becomes an AIProviderError."""
        failure = RuntimeError('overloaded')
        service, _ = _service_answering(failure)

        with pytest.raises(AIProviderError, match='AI refinement failed: overloaded') as raised:
            service.refine_sprite('make it red', VALID_STATIC_TOML)

        assert raised.value.original_error is failure

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.services.sprite_generation', 'AI returned empty response'
    )
    def test_empty_reply(self):
        """A None reply gives an unsuccessful result."""
        service, _ = _service_answering(None)

        result = service.refine_sprite('make it red', VALID_STATIC_TOML)

        assert result.success is False
        assert result.error == 'AI returned empty response'


class TestExtractSpriteMetadataShapes:
    """_extract_sprite_metadata handles every shape the animation key can take."""

    def test_single_animation_table(self):
        """A single [animation] table counts its frames."""
        service = SpriteGenerationService(ServiceConfig())
        toml_content = """
[sprite]
name = "single"

[animation]
namespace = "idle"

[[animation.frame]]
pixels = "#"

[[animation.frame]]
pixels = "#"
"""
        assert service._extract_sprite_metadata(toml_content) == ('single', True, 2)

    def test_animations_without_frames_and_unnamed_sprite(self):
        """Animations with no frames leave the count at 1; a missing name is 'unnamed'."""
        service = SpriteGenerationService(ServiceConfig())
        toml_content = """
[[animation]]
namespace = "empty"
"""
        assert service._extract_sprite_metadata(toml_content) == ('unnamed', True, 1)

    def test_animation_of_another_type(self):
        """A scalar animation value is animated with the default count."""
        service = SpriteGenerationService(ServiceConfig())

        assert service._extract_sprite_metadata('animation = "yes"') == ('unnamed', True, 1)


def test_the_stand_in_client_takes_only_the_contracts_keywords():
    """A misspelled keyword is an error, as with the real client (ChatCompletions.create)."""
    client = FakeAIClient(reply=VALID_STATIC_TOML)

    with pytest.raises(TypeError):
        client.chat.completions.create(model='m', messages=[], sed=1)

    client.chat.completions.create(model='m', messages=[], max_tokens=5, seed=1)
    assert client.requests == [{'model': 'm', 'messages': [], 'max_tokens': 5, 'seed': 1}]
