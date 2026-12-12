"""Tests for AI sprite generation functionality."""

import tomllib

import pytest

from glitchygames.ai.sprite_generator import (
    PIXEL_ROWS_ERROR_PREFIX,
    SpriteGenerationPrompt,
    _check_mixed_format,
    _check_truncated_pixel_data,
    _reconstruct_animated_sprite,
    _reconstruct_static_sprite,
    build_refinement_messages,
    build_sprite_generation_messages,
    clean_ai_response,
    detect_animation_request,
    detect_refinement_request,
    format_training_example,
    get_sprite_size_hint,
    pixel_row_problems,
    validate_ai_response,
)
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.sprite_text import (
    pixel_row_repairs_of_text,
    sprite_from_text,
    sprite_to_text,
)
from glitchygames.sprites.sprite_toml import CURRENT_SPRITE_FORMAT_VERSION, TRANSPARENCY_KEY_ENTRY
from glitchygames.testing import sprite_files

# The transparency key's entry, declared in every file the writer writes
KEY_ENTRY = dict(TRANSPARENCY_KEY_ENTRY)


class TestSpriteGenerationMessages:
    """Tests for build_sprite_generation_messages."""

    def test_basic_message_structure(self):
        """Test basic message structure is correct."""
        messages = build_sprite_generation_messages(
            user_request='Create a red square',
            training_examples=None,
        )

        assert len(messages) == 4
        assert messages[0]['role'] == 'system'
        assert messages[1]['role'] == 'user'
        assert messages[2]['role'] == 'assistant'
        assert messages[3]['role'] == 'user'
        assert 'Create a red square' in messages[3]['content']

    def test_with_training_examples(self):
        """Test message building with training examples."""
        examples = [
            {
                'name': 'test_sprite',
                'sprite_type': 'static',
                'has_alpha': False,
                'pixels': 'ABC\nDEF',
                'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
            },
        ]

        messages = build_sprite_generation_messages(
            user_request='Create a sprite',
            training_examples=examples,
            max_examples=3,
        )

        # Check example is included in context
        assert 'test_sprite' in messages[1]['content']

    def test_size_hint_injection(self):
        """Test that size hints are added to request."""
        messages = build_sprite_generation_messages(
            user_request='Create a 32x32 sprite',
            training_examples=None,
            include_size_hint=True,
        )

        last_message = messages[3]['content']
        assert '32x32' in last_message
        assert 'IMPORTANT' in last_message

    def test_animation_hint_injection(self):
        """Test that animation hints are added."""
        messages = build_sprite_generation_messages(
            user_request='Create an animated walking sprite',
            training_examples=None,
            include_animation_hint=True,
        )

        last_message = messages[3]['content']
        assert 'ANIMATED' in last_message
        assert '[[animation]]' in last_message

    def test_max_examples_limit(self):
        """Test that example count is limited."""
        examples = [{'name': f'sprite_{i}'} for i in range(10)]

        messages = build_sprite_generation_messages(
            user_request='Create a sprite',
            training_examples=examples,
            max_examples=2,
        )

        # Should only include 2 examples
        context = messages[1]['content']
        assert context.count('sprite_0') == 1
        assert context.count('sprite_1') == 1
        assert 'sprite_2' not in context


class TestTrainingExampleFormatting:
    """Tests for format_training_example."""

    def test_static_sprite_formatting(self):
        """Test formatting of static sprite example."""
        example = {
            'name': 'RedSquare',
            'sprite_type': 'static',
            'has_alpha': False,
            'pixels': 'RR\nRR',
            'colors': {'R': {'red': 255, 'green': 0, 'blue': 0}},
        }

        result = format_training_example(example, include_raw=False)

        assert 'RedSquare' in result
        assert 'type=static' in result
        assert '[sprite]' in result
        assert 'pixels' in result
        assert '[colors."R"]' in result
        assert 'red = 255' in result

    def test_animated_sprite_formatting(self):
        """Test formatting of animated sprite example."""
        example = {
            'name': 'WalkingHero',
            'sprite_type': 'animated',
            'has_alpha': False,
            'animations': [
                {
                    'namespace': 'walk',
                    'frame_interval': 0.3,
                    'loop': True,
                    'frame': [{'frame_index': 0, 'pixels': 'AB\nCD'}],
                },
            ],
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
        }

        result = format_training_example(example, include_raw=False)

        assert 'WalkingHero' in result
        assert 'type=animated' in result
        assert '[[animation]]' in result
        assert 'namespace = "walk"' in result
        assert '[[animation.frame]]' in result

    def test_animated_example_with_a_pixels_summary_stays_animated(self):
        """An animated example that also carries a 'pixels' summary is rebuilt as animated."""
        example = {
            'name': 'selected_strip',
            'sprite_type': 'animated',
            'pixels': 'AB\n\nBA',
            'animations': [
                {
                    'namespace': 'blink',
                    'frame_interval': 0.5,
                    'loop': True,
                    'frame': [
                        {'frame_index': 0, 'pixels': 'AB'},
                        {'frame_index': 1, 'pixels': 'BA'},
                    ],
                },
            ],
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
        }

        result = format_training_example(example, include_raw=False)

        assert result.count('[[animation.frame]]') == 2
        # The engine writer writes every pixels value as a block of rows
        assert 'pixels = """\nBA\n"""' in result

    def test_alpha_sprite_formatting(self):
        """Test formatting includes alpha flag."""
        example = {
            'name': 'TransparentSprite',
            'sprite_type': 'static',
            'has_alpha': True,
            'pixels': 'A',
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0, 'alpha': 127}},
        }

        result = format_training_example(example, include_raw=False)

        assert 'alpha=yes' in result
        assert 'alpha = 127' in result

    def test_raw_content_preference(self):
        """Test that raw_content is used when available."""
        raw_toml = '[sprite]\nname = "Raw"\npixels = "X"'
        example = {'name': 'test', 'raw_content': raw_toml, 'pixels': 'should_not_appear'}

        result = format_training_example(example, include_raw=True)

        assert raw_toml in result
        assert 'should_not_appear' not in result

    def test_malformed_example_handling(self):
        """Test handling of malformed examples."""
        example = {'name': 'broken'}

        result = format_training_example(example, include_raw=False)

        assert 'broken' in result
        assert '(Format unavailable)' in result


class TestResponseCleaning:
    """Tests for clean_ai_response."""

    def test_remove_code_blocks(self):
        """Test removal of markdown code blocks."""
        content = '```toml\n[sprite]\nname = "test"\n```'

        result = required(clean_ai_response(content), what='the cleaned response')

        assert '```' not in result
        assert '[sprite]' in result
        assert 'name = "test"' in result

    def test_remove_backticks_only(self):
        """Test removal of code fences."""
        content = '```\n[sprite]\nname = "test"\n```'

        result = required(clean_ai_response(content), what='the cleaned response')

        assert '```' not in result
        assert '[sprite]' in result

    def test_remove_leading_text(self):
        """Test removal of leading explanatory text."""
        content = 'Here\'s your sprite:\n\nSome explanation\n\n[sprite]\nname = "test"'

        result = clean_ai_response(content)

        assert result is not None
        assert result.startswith('[sprite]')
        assert "Here's your sprite" not in result

    def test_preserve_valid_toml(self):
        """Test that valid TOML is preserved."""
        content = '[sprite]\nname = "test"\n\n[colors."X"]\nred = 255'

        result = clean_ai_response(content)

        assert result == content.strip()

    def test_empty_content(self):
        """Test handling of empty content."""
        assert not clean_ai_response('')
        assert clean_ai_response(None) is None


class TestResponseValidation:
    """Tests for validate_ai_response."""

    def test_valid_static_sprite(self):
        """Test validation of valid static sprite."""
        content = """
[sprite]
name = "test"
pixels = "X"

[colors."X"]
red = 255
green = 0
blue = 0
"""

        is_valid, error = validate_ai_response(content)

        assert is_valid
        assert not error

    def test_valid_animated_sprite(self):
        """Test validation of valid animated sprite."""
        content = """
[sprite]
name = "test"

[[animation]]
namespace = "idle"

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = "X"

[colors."X"]
red = 255
"""

        is_valid, error = validate_ai_response(content)

        assert is_valid
        assert not error

    def test_empty_response(self):
        """Test detection of empty response."""
        is_valid, error = validate_ai_response('')

        assert not is_valid
        assert 'Empty' in error

    def test_error_message_detection(self):
        """Test detection of error messages."""
        content = 'I apologize, but I cannot create that sprite.'

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert 'error message' in error

    def test_missing_sprite_section(self):
        """Test detection of missing [sprite] section."""
        content = '[colors."X"]\nred = 255'

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert '[sprite]' in error

    def test_missing_colors_section(self):
        """Test detection of missing [colors] section."""
        content = '[sprite]\nname = "test"\npixels = "X"'

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert '[colors]' in error

    def test_mixed_format_detection(self):
        """Test detection of mixed static/animated format."""
        content = """
[sprite]
name = "test"
pixels = "X"

[[animation]]
namespace = "idle"

[colors."X"]
red = 255
"""

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert 'Mixed' in error

    def test_comma_separated_colors(self):
        """Test detection of comma-separated color values."""
        content = """
[sprite]
name = "test"
pixels = "X"

[colors."X"]
red = 255, 0, 0
"""

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert 'comma' in error

    def test_markdown_code_blocks(self):
        """Test detection of uncleaned markdown."""
        content = '```toml\n[sprite]\nname = "test"\n```'

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert 'markdown' in error

    def test_truncated_response(self):
        """Test detection of truncated pixel data."""
        # Simulate truncated response with unclosed triple quotes
        content = (
            '[sprite]\nname = "test"\n\n'
            '[[animation.frame]]\nnamespace = "test"\n'
            'frame_index = 0\npixels = """\n'
            '0000000000000000\n0000000000000000\n00'
        )
        # Note: unclosed pixel block with short last line (just "00")

        is_valid, error = validate_ai_response(content)

        assert not is_valid
        assert 'truncated' in error.lower()


class TestSizeHintDetection:
    """Tests for get_sprite_size_hint."""

    def test_simple_size_pattern(self):
        """Test detection of simple size patterns."""
        assert get_sprite_size_hint('Create a 16x16 sprite') == (16, 16)
        assert get_sprite_size_hint('Make it 32x32') == (32, 32)
        assert get_sprite_size_hint('8x8 icon') == (8, 8)

    def test_size_with_spaces(self):
        """Test detection with spaces around x."""
        assert get_sprite_size_hint('16 x 16 sprite') == (16, 16)
        assert get_sprite_size_hint('32  x  32') == (32, 32)

    def test_multiplication_sign(self):
        """Test detection with × (multiplication sign)."""  # ruff: ignore[ambiguous-unicode-character-docstring]
        assert get_sprite_size_hint('Create 16×16 sprite') == (16, 16)  # ruff: ignore[ambiguous-unicode-character-string]

    def test_invalid_sizes(self):
        """Test rejection of invalid sizes."""
        assert get_sprite_size_hint('Create a 0x0 sprite') is None
        assert get_sprite_size_hint('Make it 100x100') is None  # Too large
        assert get_sprite_size_hint('Create sprite') is None

    def test_edge_cases(self):
        """Test edge case sizes."""
        assert get_sprite_size_hint('1x1 sprite') == (1, 1)
        assert get_sprite_size_hint('64x64 sprite') == (64, 64)
        assert get_sprite_size_hint('65x65 sprite') is None  # Out of range


class TestAnimationDetection:
    """Tests for detect_animation_request."""

    def test_animation_keywords(self):
        """Test detection of animation keywords."""
        assert detect_animation_request('Create an animated sprite')
        assert detect_animation_request('Make a walking character')
        assert detect_animation_request('2-frame animation')
        assert detect_animation_request('Create an idle loop')

    def test_static_sprite_request(self):
        """Test that static requests don't trigger animation."""
        assert not detect_animation_request('Create a red square')
        assert not detect_animation_request('Make a coin')
        assert not detect_animation_request('Simple icon')

    def test_case_insensitive(self):
        """Test that detection is case insensitive."""
        assert detect_animation_request('ANIMATED SPRITE')
        assert detect_animation_request('Walking Character')
        assert detect_animation_request('Multi-Frame')

    def test_partial_matches(self):
        """Test that partial keyword matches work."""
        assert detect_animation_request('animation')
        assert detect_animation_request('running')
        assert detect_animation_request('jumping')


class TestRefinementDetection:
    """Tests for detect_refinement_request."""

    def test_refinement_keywords(self):
        """Test detection of refinement keywords."""
        assert detect_refinement_request('Make it bigger')
        assert detect_refinement_request('Change the color to blue')
        assert detect_refinement_request('Add more details')
        assert detect_refinement_request('Use less red')
        assert detect_refinement_request('Make it brighter')

    def test_non_refinement_request(self):
        """Test that non-refinement requests don't trigger detection."""
        assert not detect_refinement_request('Create a red square')
        assert not detect_refinement_request('Generate a dragon')
        assert not detect_refinement_request('32x32 sprite')

    def test_case_insensitive(self):
        """Test that detection is case insensitive."""
        assert detect_refinement_request('MAKE IT BIGGER')
        assert detect_refinement_request('Change Color')
        assert detect_refinement_request('more Details')


class TestRefinementMessages:
    """Tests for build_refinement_messages."""

    def test_basic_refinement_message(self):
        """Test basic refinement message structure."""
        last_sprite = '[sprite]\nname = "test"\npixels = "X"'
        messages = build_refinement_messages(
            user_request='Make it bigger',
            last_sprite_content=last_sprite,
        )

        assert len(messages) == 4
        assert messages[0]['role'] == 'system'
        assert messages[1]['role'] == 'user'
        assert messages[2]['role'] == 'assistant'
        assert messages[3]['role'] == 'user'

        # Check that last sprite is included in context
        assert last_sprite in messages[3]['content']
        assert 'Make it bigger' in messages[3]['content']

    def test_with_conversation_history(self):
        """Test refinement with existing conversation history."""
        last_sprite = '[sprite]\nname = "test"\npixels = "X"'
        history = [
            {'role': 'user', 'content': 'Create a red square'},
            {'role': 'assistant', 'content': last_sprite},
        ]

        messages = build_refinement_messages(
            user_request='Make it blue',
            last_sprite_content=last_sprite,
            conversation_history=history,
        )

        # Should have system, format, confirmation, history (2), and new request
        assert len(messages) == 6
        assert messages[3]['role'] == 'user'
        assert messages[3]['content'] == 'Create a red square'
        assert messages[4]['role'] == 'assistant'
        assert messages[4]['content'] == last_sprite

    def test_size_hint_in_refinement(self):
        """Test that refinement requests include the user's size request."""
        last_sprite = '[sprite]\nname = "test"\npixels = "X"'
        messages = build_refinement_messages(
            user_request='Make it 32x32',
            last_sprite_content=last_sprite,
            include_size_hint=True,
        )

        last_message = messages[-1]['content']
        # Should include user's request (which mentions size)
        assert '32x32' in last_message
        assert last_sprite in last_message

    def test_refinement_without_a_size_adds_no_size_instruction(self):
        """A refinement request naming no size gets no exact-size instruction."""
        messages = build_refinement_messages(
            user_request='Make it brighter',
            last_sprite_content='[sprite]\nname = "test"\npixels = "X"',
            include_size_hint=True,
        )

        assert 'Generate sprite at exactly' not in messages[-1]['content']

    def test_refinement_with_size_hints_off_adds_no_size_instruction(self):
        """With size hints off, even a sized request gets no exact-size instruction."""
        messages = build_refinement_messages(
            user_request='Make it 32x32',
            last_sprite_content='[sprite]\nname = "test"\npixels = "X"',
            include_size_hint=False,
        )

        assert 'Generate sprite at exactly' not in messages[-1]['content']
        assert '32x32' in messages[-1]['content']

    def test_animation_hint_in_refinement(self):
        """Test that refinement requests include the user's animation request."""
        last_sprite = '[sprite]\nname = "test"\npixels = "X"'
        messages = build_refinement_messages(
            user_request='Make it animated with 2 frames',
            last_sprite_content=last_sprite,
            include_animation_hint=True,
        )

        last_message = messages[-1]['content']
        # Should include user's request (which mentions animation)
        assert 'animated with 2 frames' in last_message
        assert last_sprite in last_message

    def test_preserves_all_frames_in_animated_refinement(self):
        """Test that animated sprite refinements include the full sprite content."""
        # Create a multi-frame animated sprite
        last_sprite = """[sprite]
name = "test"

[[animation]]
namespace = "jump"

[[animation.frame]]
namespace = "jump"
frame_index = 0
pixels = "A"

[[animation.frame]]
namespace = "jump"
frame_index = 1
pixels = "B"

[[animation.frame]]
namespace = "jump"
frame_index = 2
pixels = "C"

[colors."A"]
red = 255
"""
        messages = build_refinement_messages(
            user_request='Make it red',
            last_sprite_content=last_sprite,
        )

        last_message = messages[-1]['content']
        # Should include the full sprite content (with all frames)
        assert '[[animation.frame]]' in last_message
        assert 'frame_index = 0' in last_message
        assert 'frame_index = 1' in last_message
        assert 'frame_index = 2' in last_message
        # Should include user's request
        assert 'Make it red' in last_message

    def test_static_to_animated_conversion_hint(self):
        """Test that refinement requests include sprite content and user request."""
        last_sprite = '[sprite]\nname = "test"\npixels = "X"\n\n[colors."X"]\nred = 255'
        messages = build_refinement_messages(
            user_request='Make it animated with 2 frames',
            last_sprite_content=last_sprite,
            include_animation_hint=True,
        )

        last_message = messages[-1]['content']
        # Should include the full sprite content
        assert last_sprite in last_message
        # Should include user's request
        assert 'Make it animated with 2 frames' in last_message


class TestSpriteGenerationPrompt:
    """Test SpriteGenerationPrompt constants."""

    def test_format_spec_exists(self):
        assert len(SpriteGenerationPrompt.FORMAT_SPEC) > 0

    def test_system_message_exists(self):
        assert 'sprite' in SpriteGenerationPrompt.SYSTEM_MESSAGE.lower()

    def test_assistant_confirmation_exists(self):
        assert 'TOML' in SpriteGenerationPrompt.ASSISTANT_CONFIRMATION


class TestFormatTrainingExample:
    """Test format_training_example."""

    def test_with_raw_content(self):
        example = {
            'name': 'test_sprite',
            'sprite_type': 'static',
            'has_alpha': False,
            'raw_content': '[sprite]\nname = "test"',
        }
        result = format_training_example(example)
        assert 'test_sprite' in result
        assert '[sprite]' in result

    def test_with_alpha(self):
        example = {
            'name': 'alpha_sprite',
            'sprite_type': 'static',
            'has_alpha': True,
            'raw_content': '[sprite]\nname = "alpha"',
        }
        result = format_training_example(example)
        assert 'alpha=yes' in result

    def test_without_raw_content_static(self):
        example = {
            'name': 'test',
            'sprite_type': 'static',
            'pixels': 'AB\nCD',
            'colors': {
                'A': {'red': 255, 'green': 0, 'blue': 0},
                'B': {'red': 0, 'green': 255, 'blue': 0},
            },
        }
        result = format_training_example(example, include_raw=False)
        assert '[sprite]' in result
        assert 'red = 255' in result

    def test_without_raw_content_animated(self):
        example = {
            'name': 'test',
            'sprite_type': 'animated',
            'animations': [
                {
                    'namespace': 'idle',
                    'frame_interval': 0.5,
                    'loop': True,
                    'frame': [{'frame_index': 0, 'pixels': 'AB'}],
                },
            ],
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
        }
        result = format_training_example(example, include_raw=False)
        assert '[[animation]]' in result

    def test_fallback_no_data(self):
        example = {'name': 'empty'}
        result = format_training_example(example, include_raw=False)
        assert 'Format unavailable' in result

    def test_error_handling(self):
        # Pass a dict that will trigger KeyError
        example = {'name': 'test'}
        result = format_training_example(example, include_raw=False)
        assert 'test' in result

    @pytest.mark.expected_log(
        'WARNING',
        'game.ai.sprite_generator',
        'Error formatting training example: Cannot write the sprite document: sprite.pixe',
    )
    def test_example_whose_data_cannot_be_formatted_becomes_a_formatting_error_comment(self):
        """Pixels that are not text make the rebuild fail; the example is named, not raised."""
        example = {'name': 'broken_pixels', 'pixels': 5, 'colors': {}}

        result = format_training_example(example, include_raw=False)

        assert result == '# Example: broken_pixels (formatting error)'


class TestReconstructStaticSprite:
    """Test _reconstruct_static_sprite."""

    def test_basic(self):
        example = {
            'name': 'test',
            'pixels': 'A',
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
        }
        result = _reconstruct_static_sprite(example)
        assert '[sprite]' in result
        assert '[colors."A"]' in result

    def test_multiline_pixels(self):
        example = {
            'name': 'test',
            'pixels': 'AB\nCD',
            'colors': {'A': {'red': 0, 'green': 0, 'blue': 0}},
        }
        result = _reconstruct_static_sprite(example)
        assert '"""' in result

    def test_an_examples_tags_are_shown_to_the_ai(self):
        """A tagged example shows its tags (static and animated): the AI sees how to write them."""
        static_example = {
            'name': 'test',
            'tags': ['item', 'gem'],
            'pixels': 'A',
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
        }
        animated_example = {'name': 'test', 'tags': ['item', 'gem'], 'animations': []}

        assert tomllib.loads(_reconstruct_static_sprite(static_example))['sprite']['tags'] == [
            'item',
            'gem',
        ]
        assert tomllib.loads(_reconstruct_animated_sprite(animated_example))['sprite']['tags'] == [
            'item',
            'gem',
        ]
        assert 'tags' not in _reconstruct_static_sprite({**static_example, 'tags': []})

    def test_non_dict_color_entry_keeps_only_its_section_header(self):
        """A color that is not a table gets its header but no channel lines."""
        example = {'name': 'test', 'pixels': 'A', 'colors': {'A': 'not_a_table'}}

        result = _reconstruct_static_sprite(example)

        assert '[colors."A"]' in result
        # The entry has no channel lines (the key declared after it has its own)
        assert 'red =' not in result.split('[colors."A"]')[1].split('[colors.')[0]

    def test_with_alpha(self):
        example = {
            'name': 'test',
            'pixels': 'A',
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0, 'alpha': 128}},
        }
        result = _reconstruct_static_sprite(example)
        assert 'alpha = 128' in result

    def test_prompt_examples_are_valid_toml(self):
        """Examples with TOML's own characters as glyphs, in both pixel forms, parse back."""
        colors = {
            '\\': {'red': 1, 'green': 2, 'blue': 3},
            '"': {'red': 4, 'green': 5, 'blue': 6},
        }
        for pixels in ('\\"\n"\\', '\\"'):
            example = {'name': 'a "b"', 'pixels': pixels, 'colors': colors}
            reparsed = tomllib.loads(_reconstruct_static_sprite(example))
            assert reparsed['sprite']['pixels'].removesuffix('\n') == pixels
            assert reparsed['sprite']['name'] == 'a "b"'
            assert reparsed['colors'] == {**colors, '█': KEY_ENTRY}

        animated_example = {
            'name': 'x',
            'animations': [
                {'namespace': 'walk', 'frame': [{'frame_index': 0, 'pixels': '\\"\n"\\'}]}
            ],
            'colors': colors,
        }
        reparsed = tomllib.loads(_reconstruct_animated_sprite(animated_example))
        assert reparsed['animation'][0]['frame'][0]['pixels'].removesuffix('\n') == '\\"\n"\\'
        assert reparsed['colors'] == {**colors, '█': KEY_ENTRY}


class TestReconstructAnimatedSprite:
    """Test _reconstruct_animated_sprite."""

    def test_basic(self):
        example = {
            'name': 'test',
            'animations': [
                {
                    'namespace': 'idle',
                    'frame_interval': 0.5,
                    'loop': True,
                    'frame': [{'frame_index': 0, 'pixels': 'AB'}],
                },
            ],
            'colors': {'A': {'red': 255, 'green': 0, 'blue': 0}},
        }
        result = _reconstruct_animated_sprite(example)
        assert '[[animation]]' in result
        assert '[[animation.frame]]' in result

    def test_with_frame_interval_override(self):
        example = {
            'name': 'test',
            'animations': [
                {
                    'namespace': 'idle',
                    'frame': [{'frame_index': 0, 'pixels': 'A', 'frame_interval': 1.0}],
                },
            ],
            'colors': {},
        }
        result = _reconstruct_animated_sprite(example)
        assert 'frame_interval = 1.0' in result

    def test_skips_non_dict_animations(self):
        example = {
            'name': 'test',
            'animations': ['not_a_dict'],
            'colors': {},
        }
        result = _reconstruct_animated_sprite(example)
        assert '[[animation]]' not in result

    def test_translucent_color_writes_its_alpha(self):
        """An animated sprite's color with alpha below 255 keeps its alpha line."""
        example = {
            'name': 'test',
            'animations': [{'namespace': 'idle', 'frame': [{'frame_index': 0, 'pixels': 'A'}]}],
            'colors': {'A': {'red': 1, 'green': 2, 'blue': 3, 'alpha': 128}},
        }

        result = _reconstruct_animated_sprite(example)

        assert 'alpha = 128' in result

    def test_non_dict_color_entry_keeps_only_its_section_header(self):
        """An animated sprite's color that is not a table gets its header but no channels."""
        example = {
            'name': 'test',
            'animations': [{'namespace': 'idle', 'frame': [{'frame_index': 0, 'pixels': 'A'}]}],
            'colors': {'A': 'not_a_table'},
        }

        result = _reconstruct_animated_sprite(example)

        assert '[colors."A"]' in result
        # The entry has no channel lines (the key declared after it has its own)
        assert 'red =' not in result.split('[colors."A"]')[1].split('[colors.')[0]

    def test_skips_non_dict_frames(self):
        example = {
            'name': 'test',
            'animations': [
                {
                    'namespace': 'idle',
                    'frame': ['not_a_dict'],
                },
            ],
            'colors': {},
        }
        result = _reconstruct_animated_sprite(example)
        assert '[[animation.frame]]' not in result


class TestBuildSpriteGenerationMessages:
    """Test build_sprite_generation_messages."""

    def test_basic(self):
        messages = build_sprite_generation_messages('Create a mushroom sprite')
        assert len(messages) == 4
        assert messages[0]['role'] == 'system'
        assert messages[-1]['role'] == 'user'

    def test_with_size_hint(self):
        messages = build_sprite_generation_messages('Create a 16x16 mushroom')
        assert '16x16' in messages[-1]['content']

    def test_with_animation_hint(self):
        messages = build_sprite_generation_messages('Create an animated walking sprite')
        assert 'ANIMATED' in messages[-1]['content']

    def test_with_training_examples(self):
        examples = [{'name': 'test', 'raw_content': '[sprite]\nname = "test"'}]
        messages = build_sprite_generation_messages('Create a sprite', training_examples=examples)
        # System + format + confirmation + user
        assert len(messages) == 4
        assert 'Example sprites' in messages[1]['content']

    def test_no_size_hint(self):
        messages = build_sprite_generation_messages('Create a mushroom', include_size_hint=False)
        assert len(messages) == 4

    def test_no_animation_hint(self):
        messages = build_sprite_generation_messages(
            'Create an animated mushroom',
            include_animation_hint=False,
        )
        assert 'ANIMATED' not in messages[-1]['content']


class TestCheckTruncatedPixelData:
    """Test _check_truncated_pixel_data."""

    def test_no_pixel_data(self):
        is_valid, _msg = _check_truncated_pixel_data('[sprite]\nname = "test"')
        assert is_valid is True

    def test_valid_pixel_data(self):
        content = '[sprite]\npixels = """\nABCDEFGHIJKLMNOP\nABCDEFGHIJKLMNOP\n"""'
        is_valid, _msg = _check_truncated_pixel_data(content)
        assert is_valid is True

    def test_truncated_pixel_data(self):
        # Last line much shorter than previous
        content = 'pixels = """ABCDEFGHIJKLMNOPQRSTUVWX\nABCDEFGHIJKLMNOPQRSTUVWX\nA'
        is_valid, msg = _check_truncated_pixel_data(content)
        assert is_valid is False
        assert 'truncated' in msg.lower()

    def test_unclosed_block_with_short_last_line_is_truncated(self):
        """A last line not under a quarter of the previous one but under 16 chars is cut off."""
        content = 'pixels = """\nABCDEFGH\nABCDEFG'

        is_valid, message = _check_truncated_pixel_data(content)

        assert is_valid is False
        assert 'truncated' in message.lower()

    def test_unclosed_block_with_one_line_is_not_judged(self):
        """With no previous line to compare, a single unclosed line is not called truncated."""
        assert _check_truncated_pixel_data('pixels = """AB') == (True, '')

    def test_unclosed_block_with_full_lines_is_not_truncated(self):
        """An unclosed block whose last line is a full pixel row passes."""
        content = 'pixels = """\nABCDEFGHIJKLMNOP\nABCDEFGHIJKLMNOP'

        assert _check_truncated_pixel_data(content) == (True, '')


class TestCheckMixedFormat:
    """Test _check_mixed_format."""

    def test_static_only(self):
        content = '[sprite]\nname = "test"\npixels = "AB"'
        is_valid, _msg = _check_mixed_format(content)
        assert is_valid is True

    def test_animated_only(self):
        content = '[sprite]\nname = "test"\n[[animation]]\nnamespace = "idle"'
        is_valid, _msg = _check_mixed_format(content)
        assert is_valid is True

    def test_mixed_format_invalid(self):
        content = '[sprite]\npixels = "AB"\n[[animation]]\nnamespace = "idle"'
        is_valid, msg = _check_mixed_format(content)
        assert is_valid is False
        assert 'Mixed' in msg


class TestValidateAiResponse:
    """Test validate_ai_response."""

    def test_empty_response(self):
        is_valid, _msg = validate_ai_response('')
        assert is_valid is False

    def test_error_message(self):
        is_valid, _msg = validate_ai_response('I apologize, I cannot generate that sprite.')
        assert is_valid is False

    def test_markdown_code_blocks(self):
        is_valid, _msg = validate_ai_response('```toml\n[sprite]\n```')
        assert is_valid is False

    def test_missing_sprite_section(self):
        is_valid, _msg = validate_ai_response('[colors."A"]\nred = 255')
        assert is_valid is False

    def test_missing_colors_section(self):
        is_valid, _msg = validate_ai_response('[sprite]\nname = "test"\npixels = "A"')
        assert is_valid is False

    def test_comma_separated_colors(self):
        is_valid, _msg = validate_ai_response(
            '[sprite]\nname="test"\n[colors."A"]\nred = 255, green = 0',
        )
        assert is_valid is False

    def test_valid_response(self):
        content = (
            '[sprite]\nname = "test"\npixels = "A"\n[colors."A"]\nred = 255\ngreen = 0\nblue = 0'
        )
        is_valid, _msg = validate_ai_response(content)
        assert is_valid is True

    def test_error_phrase_with_toml_structure(self):
        # Has error phrase but also has TOML structure - should pass
        content = '[sprite]\nname = "I apologize sprite"\n[colors."A"]\nred = 255'
        is_valid, _msg = validate_ai_response(content)
        assert is_valid is True


class TestCleanAiResponse:
    """Test clean_ai_response."""

    def test_empty(self):
        assert not clean_ai_response('')

    def test_none(self):
        assert clean_ai_response(None) is None

    def test_remove_code_fences(self):
        content = '```toml\n[sprite]\nname = "test"\n```'
        result = required(clean_ai_response(content), what='the cleaned response')
        assert '```' not in result
        assert '[sprite]' in result

    def test_remove_leading_text(self):
        content = 'Here is your sprite:\n[sprite]\nname = "test"'
        result = clean_ai_response(content)
        assert result is not None
        assert result.startswith('[sprite]')

    def test_clean_content(self):
        content = '[sprite]\nname = "test"'
        result = clean_ai_response(content)
        assert result == content

    def test_response_without_any_section_is_only_stripped(self):
        """A response with no [section] line keeps all its text."""
        assert clean_ai_response('  no sections here\nat all  ') == 'no sections here\nat all'

    def test_opening_fence_without_closing_fence_is_removed(self):
        """A response cut off before its closing fence loses only the opening one."""
        content = '```toml\n[sprite]\nname = "test"'

        assert clean_ai_response(content) == '[sprite]\nname = "test"'


class TestGetSpriteSizeHint:
    """Test get_sprite_size_hint."""

    def test_basic_16x16(self):
        result = get_sprite_size_hint('Create a 16x16 mushroom')
        assert result == (16, 16)

    def test_32x32(self):
        result = get_sprite_size_hint('Make a 32x32 sprite')
        assert result == (32, 32)

    def test_no_size(self):
        result = get_sprite_size_hint('Create a mushroom sprite')
        assert result is None

    def test_too_large(self):
        result = get_sprite_size_hint('Create a 256x256 sprite')
        assert result is None

    def test_with_unicode_x(self):
        result = get_sprite_size_hint('Create a 8\u00d78 sprite')
        assert result == (8, 8)


class TestDetectAnimationRequest:
    """Test detect_animation_request."""

    def test_animated_keyword(self):
        assert detect_animation_request('Create an animated sprite') is True

    def test_walking_keyword(self):
        assert detect_animation_request('Create a walking character') is True

    def test_idle_keyword(self):
        assert detect_animation_request('Create an idle animation') is True

    def test_no_animation(self):
        assert detect_animation_request('Create a static mushroom') is False

    def test_multi_frame(self):
        assert detect_animation_request('Create a multi-frame explosion') is True


class TestDetectRefinementRequest:
    """Test detect_refinement_request."""

    def test_make_it(self):
        assert detect_refinement_request('Make it bigger') is True

    def test_change(self):
        assert detect_refinement_request('Change the color to red') is True

    def test_brighter(self):
        assert detect_refinement_request('Make it brighter') is True

    def test_add(self):
        assert detect_refinement_request('Add a hat') is True

    def test_not_refinement(self):
        assert detect_refinement_request('Create a mushroom sprite') is False

    def test_give_him(self):
        assert detect_refinement_request('Give him a sword') is True


class TestBuildRefinementMessages:
    """Test build_refinement_messages."""

    def test_basic(self):
        messages = build_refinement_messages(
            'Make it red',
            '[sprite]\nname = "test"\npixels = "A"\n[colors."A"]\nred = 0\ngreen = 0\nblue = 255',
        )
        assert len(messages) >= 4
        assert messages[0]['role'] == 'system'

    def test_with_conversation_history(self):
        history = [
            {'role': 'user', 'content': 'Create a mushroom'},
            {'role': 'assistant', 'content': '[sprite]...'},
        ]
        messages = build_refinement_messages(
            'Make it bigger',
            '[sprite]\nname = "test"',
            conversation_history=history,
        )
        assert len(messages) >= 6

    def test_with_size_hint(self):
        messages = build_refinement_messages(
            'Make it 32x32',
            '[sprite]\nname = "test"',
        )
        last_content = messages[-1]['content']
        assert '32x32' in last_content

    def test_with_animation_hint(self):
        messages = build_refinement_messages(
            'Make it animated with walking frames',
            '[sprite]\nname = "test"',
        )
        last_content = messages[-1]['content']
        assert 'ANIMATED' in last_content


RAGGED_ANIMATED_RESPONSE = (
    '[sprite]\nname = "slime"\n\n'
    '[[animation]]\nnamespace = "walk"\nframe_interval = 0.5\nloop = true\n\n'
    '[[animation.frame]]\nnamespace = "walk"\nframe_index = 0\npixels = """\nAA\nA\n"""\n\n'
    '[colors."A"]\nred = 255\ngreen = 0\nblue = 0\n'
)


class TestValidateAiResponsePixelRows:
    """validate_ai_response's strict pixel-row check (normalize_pixel_rows)."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'the response: pixel rows repaired: walk frame 0: row widths differ (1, 2); short',
    )
    def test_ragged_rows_fail_validation(self):
        """A frame whose rows differ in width fails, naming the frame."""
        is_valid, message = validate_ai_response(RAGGED_ANIMATED_RESPONSE)
        assert is_valid is False
        assert message.startswith(f'{PIXEL_ROWS_ERROR_PREFIX}: walk frame 0: row widths differ')

    @pytest.mark.parametrize('check_pixel_rows', [True, False], ids=['rows checked', 'rows not'])
    def test_a_reply_that_is_not_toml_is_refused_quoting_the_parsers_error(self, check_pixel_rows):
        """Nothing parses text that is not TOML now: the reply is refused, the error quoted.

        The retry prompt quotes the message (build_retry_prompt), so the model sees the line.
        """
        content = RAGGED_ANIMATED_RESPONSE + 'broken = = 1\n'

        is_valid, message = validate_ai_response(content, check_pixel_rows=check_pixel_rows)

        assert is_valid is False
        assert message.startswith('the response is not valid TOML: ')
        assert f'line {content.count(chr(10))}' in message

    def test_a_reply_with_a_key_given_twice_is_not_refused(self):
        """The loader keeps the last of a key given twice, and reports it: no retry for that."""
        content = (
            '[sprite]\nname = "a"\nname = "b"\npixels = """\nA\n"""\n\n'
            '[colors."A"]\nred = 1\ngreen = 2\nblue = 3\n'
        )

        assert validate_ai_response(content, check_pixel_rows=False) == (True, '')

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        "the response: pixel rows repaired: text: [sprite]: 'name' was given twice; kept the last",
    )
    def test_with_rows_checked_a_key_given_twice_is_quoted_as_the_loader_reports_it(self):
        """The loader repairs it and says so; that report goes back, as a ragged row's does."""
        content = (
            '[sprite]\nname = "a"\nname = "b"\npixels = """\nA\n"""\n\n'
            '[colors."A"]\nred = 1\ngreen = 2\nblue = 3\n'
        )

        assert validate_ai_response(content) == (
            False,
            f"{PIXEL_ROWS_ERROR_PREFIX}: text: [sprite]: 'name' was given twice; kept the last",
        )

    def test_a_header_the_engine_cannot_read_fails_validation_naming_what_to_do(self):
        """A response of another kind, or from a newer format, is refused before it loads."""
        body = (
            '[sprite]\nname = "x"\npixels = """\nA\n"""\n\n'
            '[colors."A"]\nred = 1\ngreen = 2\nblue = 3\n'
        )
        future = validate_ai_response('[glitchygames]\nkind = "sprite"\nversion = 3\n\n' + body)
        sounds = validate_ai_response('[glitchygames]\nkind = "sounds"\nversion = 1\n\n' + body)
        # An older reply's version 1 form is upgraded by the loader
        current = validate_ai_response('[glitchygames]\nkind = "sprite"\nversion = 1\n\n' + body)

        assert future[0] is False
        assert 'version 3 is newer than this engine reads' in future[1]
        assert sounds[0] is False
        assert "kind must be 'sprite'" in sounds[1]
        assert current == (True, '')

    def test_the_prompt_and_the_reconstructed_examples_carry_the_header(self):
        """The prompt asks for the current version; examples are the writer's, at that version."""
        current = f'[glitchygames]\nkind = "sprite"\nversion = {CURRENT_SPRITE_FORMAT_VERSION}\n'
        assert SpriteGenerationPrompt.FORMAT_SPEC.count(current) == 2
        assert _reconstruct_static_sprite({'name': 'a'}).startswith(current)
        assert _reconstruct_animated_sprite({'name': 'a'}).startswith(current)

    def test_space_pyramid_passes(self):
        """Spaces are transparent pixels: a pyramid drawn with them needs no repair."""
        content = (
            '[sprite]\nname = "pyramid"\npixels = """\n  A  \n AAA \nAAAAA\n"""\n\n'
            '[colors."A"]\nred = 255\ngreen = 0\nblue = 0\n'
        )
        assert validate_ai_response(content) == (True, '')

    def test_frame_without_pixels_has_nothing_to_check(self):
        """A frame with no pixels key is left to the loader, which skips it."""
        content = '[[animation]]\nnamespace = "walk"\n\n[[animation.frame]]\nframe_index = 0\n'
        assert not pixel_row_problems(content)

    @pytest.mark.parametrize(
        'content',
        [
            '[sprite]\nname = "x"\n[animation]\nnamespace = "walk"\n',
            (
                '[sprite]\nname = "x"\n[[animation]]\nnamespace = "walk"\n[animation.frame]\n'
                'pixels = "A"\n'
            ),
            '[[sprite]]\nname = "x"\n',
            'animation = ["walk"]\n',
            '[[animation]]\nnamespace = "walk"\nframe = ["AA"]\n',
        ],
        ids=[
            'animation table',
            'frame table',
            'sprite array',
            'animation strings',
            'frame strings',
        ],
    )
    def test_wrong_shaped_toml_is_left_to_the_other_checks(self, content):
        """Tables where arrays belong (and the reverse) don't crash the row check."""
        assert not pixel_row_problems(content)

    def test_row_check_can_be_turned_off(self):
        """Bitmappy runs the row check itself, on what it loads."""
        assert validate_ai_response(RAGGED_ANIMATED_RESPONSE, check_pixel_rows=False) == (True, '')


# One loader for every sprite text (plans/2026-11-25-sprite-cleanup.md, Task 5b step 3): an AI
# reply is read by the loader, which repairs and reports; the AI path keeps no rules of its own
RAGGED_REPLY = (
    '[sprite]\nname = "ball"\npixels = """\nab\na\n"""\n\n'
    '[colors."a"]\nred = 200\ngreen = 0\nblue = 0\n\n'
    '[colors."b"]\nred = 0\ngreen = 0\nblue = 200\n'
)
DOT_KEY_REPLY = (
    '[sprite]\nname = "dot"\npixels = """\n.a\n"""\n\n'
    '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n\n'
    '[colors."a"]\nred = 200\ngreen = 0\nblue = 0\n'
)


def test_a_reply_without_a_header_reads_its_opaque_magenta_dot_as_the_key():
    """No header is version 0, where opaque magenta on any glyph is the transparency key."""
    sprite = sprite_from_text(text=DOT_KEY_REPLY, source_name='the response')

    assert next(iter(sprite.animations.values()))[0].get_pixel_data()[0] == TRANSPARENCY_KEY_COLOR


@pytest.mark.expected_log(
    'WARNING',
    'game.sprites.animated',
    'the response: pixel rows repaired: sprite: row widths differ (1, 2); short rows padded wit',
)
def test_a_ragged_reply_is_reported_from_the_loaders_own_repairs():
    """The repairs the AI path quotes are the loader's: the same list, labelled the same way."""
    repairs = pixel_row_repairs_of_text(text=RAGGED_REPLY, source_name='the response')

    assert repairs == (
        'sprite: row widths differ (1, 2); short rows padded with transparent pixels to 2',
    )
    assert pixel_row_problems(RAGGED_REPLY) == f'{PIXEL_ROWS_ERROR_PREFIX}: {repairs[0]}'


def test_the_same_ragged_text_in_the_repository_fails_the_sprite_checks(tmp_path):
    """A repaired reply never lets a ragged file into the repository: the check names the repair."""
    sprite_file = tmp_path / 'ball.toml'
    sprite_file.write_text(RAGGED_REPLY, encoding='utf-8')

    with pytest.raises(AssertionError, match='row widths differ'):
        sprite_files.check_rows_have_equal_lengths(sprite_file=sprite_file)


@pytest.mark.expected_log(
    'WARNING',
    'game.sprites.animated',
    'the response: pixel rows repaired: sprite: row widths differ (1, 2); short rows padded wit',
)
def test_a_repaired_reply_saves_clean():
    """Conservative in what we send: the writer writes full rows, so the saved text needs none."""
    sprite = sprite_from_text(text=RAGGED_REPLY, source_name='the response')

    saved = sprite_to_text(sprite=sprite)

    assert pixel_row_repairs_of_text(text=saved, source_name='saved') == ()


# A version 2 reply as the prompt asks for it: █ is the key, M opaque magenta (a visible color)
VERSION_TWO_REPLY_BODY = (
    '[sprite]\nname = "gem"\npixels = """\n█aM\n"""\n\n'
    '[colors."a"]\nred = 10\ngreen = 20\nblue = 30\n\n'
    '[colors."M"]\nred = 255\ngreen = 0\nblue = 255\n'
)
VERSION_TWO_HEADER = '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
KEY_TEXT = '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n'


def drawn_row(text):
    """Return the drawn colors of a one-row sprite text's pixels.

    Returns:
        list[tuple[int, ...]]: One color per pixel, as the frame holds it.

    """
    sprite = sprite_from_text(text=text, source_name='the response')
    return next(iter(sprite.animations.values()))[0].get_pixel_data()


def test_the_prompt_asks_for_version_two_with_the_key_declared():
    """Both prompt examples carry the version 2 header and declare █ at alpha 0, never version 1."""
    spec = SpriteGenerationPrompt.FORMAT_SPEC

    assert spec.count(VERSION_TWO_HEADER.removesuffix('\n')) == 2
    assert 'version = 1' not in spec
    assert spec.count(KEY_TEXT) >= 2
    assert 'magenta under any other glyph is a visible color' in spec


def test_the_prompts_static_example_loads_as_written():
    """The prompt's own static example needs no repair: what it teaches is what loads clean."""
    spec = SpriteGenerationPrompt.FORMAT_SPEC
    start = spec.index('[glitchygames]')
    static_example = spec[start : spec.index('ANIMATED SPRITE')]

    assert pixel_row_repairs_of_text(text=static_example, source_name='the prompt') == ()


@pytest.mark.expected_log(
    'WARNING',
    'game.sprites.animated',
    'the response: pixel rows repaired: palette: no [colors."█"]: declared the transparency key',
)
def test_a_version_two_reply_missing_its_key_loads_with_the_repair_reported():
    """Liberal in what we accept: the key is declared for it, and the loader says so."""
    reply = VERSION_TWO_HEADER + VERSION_TWO_REPLY_BODY

    repairs = pixel_row_repairs_of_text(text=reply, source_name='the response')

    assert repairs == ('palette: no [colors."█"]: declared the transparency key',)
    assert drawn_row(reply) == [TRANSPARENCY_KEY_COLOR, (10, 20, 30, 255), (255, 0, 255, 255)]


@pytest.mark.expected_log(
    'WARNING',
    'game.sprites.animated',
    'the response: pixel rows repaired: palette: colors.█ was (255, 0, 255): made it the transp',
)
def test_a_version_two_reply_with_the_block_as_opaque_magenta_loads_with_the_key():
    """The version 1 habit (█ opaque magenta) in a version 2 reply is repaired to the key."""
    block_as_magenta = '\n[colors."█"]\nred = 255\ngreen = 0\nblue = 255\n'
    reply = VERSION_TWO_HEADER + VERSION_TWO_REPLY_BODY + block_as_magenta

    (repair,) = pixel_row_repairs_of_text(text=reply, source_name='the response')

    assert repair.startswith('palette: colors.█ was ')
    assert drawn_row(reply)[0] == TRANSPARENCY_KEY_COLOR


def test_opaque_magenta_under_another_glyph_in_a_version_two_reply_stays_visible():
    """In version 2 only the key hides: M draws opaque magenta, with nothing to repair."""
    reply = VERSION_TWO_HEADER + VERSION_TWO_REPLY_BODY + '\n' + KEY_TEXT

    assert pixel_row_repairs_of_text(text=reply, source_name='the response') == ()
    assert drawn_row(reply)[2] == (255, 0, 255, 255)
    assert validate_ai_response(reply) == (True, '')


def test_a_version_one_reply_still_loads_through_the_migration():
    """An older reply's opaque magenta is version 1's key: the migration makes it transparent."""
    reply = '[glitchygames]\nkind = "sprite"\nversion = 1\n\n' + VERSION_TWO_REPLY_BODY

    assert drawn_row(reply)[2] == TRANSPARENCY_KEY_COLOR
    assert validate_ai_response(reply) == (True, '')


def test_a_reconstructed_example_keeps_opaque_magenta_visible():
    """Library examples are version 2 data: the writer must not migrate M into the key."""
    example = {
        'name': 'gem',
        'pixels': '█aM',
        'colors': {
            'a': {'red': 10, 'green': 20, 'blue': 30},
            'M': {'red': 255, 'green': 0, 'blue': 255},
            '█': KEY_ENTRY,
        },
    }

    for text in (
        _reconstruct_static_sprite(example),
        _reconstruct_animated_sprite({
            **example,
            'animations': [{'namespace': 'idle', 'frame': [{'frame_index': 0, 'pixels': '█aM'}]}],
        }),
    ):
        assert tomllib.loads(text)['colors']['M'] == {'red': 255, 'green': 0, 'blue': 255}


def test_the_same_reply_missing_its_key_in_the_repository_fails_the_sprite_checks(tmp_path):
    """A repaired reply never lets a file without its key into the repository."""
    sprite_file = tmp_path / 'gem.toml'
    sprite_file.write_text(VERSION_TWO_HEADER + VERSION_TWO_REPLY_BODY, encoding='utf-8')

    with pytest.raises(AssertionError, match=r'no \[colors\."█"\]'):
        sprite_files.check_values_match_the_schema(sprite_file=sprite_file)


@pytest.mark.expected_log(
    'WARNING',
    'game.sprites.animated',
    'the response: pixel rows repaired: palette: no [colors."█"]: declared the transparency key',
)
def test_a_reply_repaired_for_its_key_saves_clean():
    """Conservative in what we send: the saved text declares the key and needs no repair."""
    sprite = sprite_from_text(
        text=VERSION_TWO_HEADER + VERSION_TWO_REPLY_BODY, source_name='the response'
    )

    saved = sprite_to_text(sprite=sprite)

    assert pixel_row_repairs_of_text(text=saved, source_name='saved') == ()
    assert KEY_TEXT in saved
