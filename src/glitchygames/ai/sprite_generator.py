"""AI Sprite Generation - Improved prompts and formatting for sprite generation.

This module provides clean, concise prompts and helper functions for AI-based
sprite generation in the TOML format used by GlitchyGames.
"""

import logging
import re
from typing import Any, cast

from glitchygames.color import MAX_COLOR_CHANNEL_VALUE
from glitchygames.file_header import HEADER_TABLE, make_header
from glitchygames.sprites.sprite_text import pixel_row_repairs_of_text
from glitchygames.sprites.sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    SPRITE_FILE_KIND,
    parse_toml_with_repairs,
    upgrade_sprite_document,
    write_sprite_toml,
)
from glitchygames.sprites.tags import TAGS_KEY, normalize_sprite_tags

# Starts the error validate_ai_response gives when a pixel block needs repair. Bitmappy's retry
# prompt matches it, and Bitmappy loads the last attempt anyway, repaired; so the repair texts
# (normalize_pixel_rows) must not contain the words other retry corrections match
PIXEL_ROWS_ERROR_PREFIX = 'Pixel rows need repair'

LOG = logging.getLogger('game.ai.sprite_generator')

MIN_VALID_PIXEL_LINE_LENGTH = 16
MAX_SPRITE_DIMENSION = 64


class SpriteGenerationPrompt:
    """Encapsulates sprite generation prompt templates and logic."""

    # Concise format specification for AI
    FORMAT_SPEC = """\
You generate sprites in TOML format. \
Return ONLY raw TOML, no markdown, no code blocks, no explanations.

STATIC SPRITE (single frame):
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "SpriteName"
tags = ["item", "weapon", "sword"]
pixels = \"\"\"
█A█
ABA
█A█
\"\"\"

[colors."A"]
red = 255
green = 0
blue = 0

[colors."B"]
red = 0
green = 255
blue = 0

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0

ANIMATED SPRITE (multiple frames):
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "AnimatedSprite"

[[animation]]
namespace = "idle"
frame_interval = 0.5  # Default timing for all frames
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
█A█
AAA
\"\"\"

[[animation.frame]]
namespace = "idle"
frame_index = 1
frame_interval = 1.0  # Override: hold this frame longer
pixels = \"\"\"
A█A
█A█
\"\"\"

[colors."A"]
red = 255
green = 0
blue = 0

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0

ANIMATED WITH VARIED TIMING:
[[animation]]
namespace = "blink"
frame_interval = 0.1  # Fast default

[[animation.frame]]
namespace = "blink"
frame_index = 0
frame_interval = 2.0  # Eyes open (hold 2 sec)
pixels = \"\"\"OO\"\"\"

[[animation.frame]]
namespace = "blink"
frame_index = 1
frame_interval = 0.1  # Eyes closed (quick blink)
pixels = \"\"\"--\"\"\"

CRITICAL RULES:
1. Use triple-quoted strings for pixels (\"\"\" not \")
2. Only define colors actually used in pixels
3. Static: [sprite] WITH pixels, NO [[animation]]
4. Animated: [sprite] WITHOUT pixels, WITH [[animation]]
5. Each color: separate red/green/blue fields (0-255)
6. Animated frames: include namespace AND frame_index
7. Character set: Use ASCII printable chars, and █ for transparent pixels
8. Add per-frame timing when frames should hold different durations
9. tags: a few lowercase words saying what kind of thing the sprite is, most general first
10. Start every sprite with the [glitchygames] header exactly as in the examples (kind = "sprite", \
version = 2)
11. Transparent pixels use the block glyph █, and every sprite declares it exactly as in the \
examples: [colors."█"] with red = 255, green = 0, blue = 255, alpha = 0 (the transparency key). \
Never give █ any other color
12. Only alpha = 0 is transparent: magenta under any other glyph is a visible color

PER-PIXEL ALPHA (optional):
[colors."A"]
red = 255
green = 0
blue = 0
alpha = 127    # 0=transparent, 255=opaque, omit for opaque


ANIMATION TIMING:
- Set frame_interval at [[animation]] level for default timing
- Override frame_interval in [[animation.frame]] for specific frames
- Use varied timing for: blinking (long open, quick close), anticipation, impact frames
- Default 0.5 seconds per frame if not specified

ANIMATION FEATURES:
- loop: true (repeat) or false (play once)
- Multiple animations: use different namespace values
- Each animation can have different timing patterns
"""

    SYSTEM_MESSAGE = (
        'You are a sprite generation assistant for a pixel art editor. '
        'You create sprites in TOML format for game developers. '
        'Generate both static (single-frame) and animated (multi-frame) sprites.'
    )

    ASSISTANT_CONFIRMATION = (
        'I understand the TOML sprite format. I will generate sprites with:\n'
        '- Correct TOML structure (static or animated)\n'
        '- Triple-quoted pixel strings\n'
        '- Only colors used in pixels\n'
        '- Separate red/green/blue fields\n'
        '- The transparency key: block glyph \u2588, magenta at alpha 0, in every palette\n'
        '- Per-pixel alpha when needed\n'
        '- Per-frame timing overrides for varied animation\n'
        '- Raw TOML output only (no markdown)'
    )


def format_training_example(example: dict[str, Any], *, include_raw: bool = True) -> str:
    """Format a training example as clean TOML for AI context.

    Args:
        example: Training example dict with sprite data
        include_raw: If True, include raw_content if available (more accurate)

    Returns:
        Formatted TOML string for AI context

    """
    # Extract key information
    name = example.get('name', 'unknown')
    sprite_type = example.get('sprite_type', 'unknown')
    has_alpha = example.get('has_alpha', False)

    # Build description
    desc_parts = [f'name="{name}"', f'type={sprite_type}']
    if has_alpha:
        desc_parts.append('alpha=yes')

    description = f'# {", ".join(desc_parts)}\n'

    try:
        return description + _training_example_body(example, include_raw=include_raw)
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        LOG.warning('Error formatting training example: %s', e)
        return f'# Example: {example.get("name", "unknown")} (formatting error)'


def _training_example_body(example: dict[str, Any], *, include_raw: bool) -> str:
    """Return a training example's sprite TOML: raw if available and requested, else rebuilt.

    Args:
        example: Training example dict with sprite data
        include_raw: If True, use raw_content if available (more accurate)

    Returns:
        The sprite TOML, or a comment when the example has no usable sprite data

    """
    # Get raw content if available and requested
    if include_raw and 'raw_content' in example:
        return example['raw_content']

    # Fallback to sprite data reconstruction. Animations first: an animated example may also
    # carry a 'pixels' summary of its frames (Bitmappy's strip context does), which must not
    # turn it into one static sprite
    if 'animations' in example:
        return _reconstruct_animated_sprite(example)
    if 'pixels' in example and 'colors' in example:
        return _reconstruct_static_sprite(example)

    return '# (Format unavailable)'


def _example_pixels(pixels: object) -> object:
    """Return an example's pixels as the loader reads them: rows, the last ending in a newline.

    A value that is not a string is returned as it is, for the writer to refuse (the example
    then becomes a formatting-error comment).

    Returns:
        object: The rows, or the value as given.

    """
    if not isinstance(pixels, str):
        return pixels
    return pixels.removesuffix('\n') + '\n'


def _example_sprite_table(example: dict[str, Any]) -> dict[str, Any]:
    """Return the ``[sprite]`` table of an example: its name and tags (so the AI sees tags).

    Returns:
        dict[str, Any]: The table.

    """
    table: dict[str, Any] = {'name': str(example.get('name', 'unknown'))}
    tags = normalize_sprite_tags(example.get(TAGS_KEY))
    if tags:
        table[TAGS_KEY] = list(tags)
    return table


def _example_colors(example: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Return an example's colors sorted by glyph, an opaque alpha left out.

    Returns:
        dict[str, dict[str, int]]: Glyph to color.

    """
    colors: dict[str, Any] = example.get('colors', {})
    written: dict[str, dict[str, int]] = {}
    for char, color_data in sorted(colors.items()):
        if not isinstance(color_data, dict):
            # Not a color: its table is written empty, as the example gave nothing to write
            written[char] = {}
            continue
        color = cast('dict[str, int]', color_data)
        entry = {part: color.get(part, 0) for part in ('red', 'green', 'blue')}
        if 'alpha' in color and color['alpha'] != MAX_COLOR_CHANNEL_VALUE:
            entry['alpha'] = color['alpha']
        written[char] = entry
    return written


def _current_header() -> dict[str, Any]:
    """Return the current version's header, for a document of version 2 data.

    An example is read by ``parse_sprite_toml`` (so it is current-version data); written without
    a header the writer would take it for version 0 and migrate it, turning opaque magenta under
    any glyph into the key.

    Returns:
        dict[str, Any]: ``{'glitchygames': {'kind': 'sprite', 'version': <current>}}``.

    """
    return {HEADER_TABLE: make_header(kind=SPRITE_FILE_KIND, version=CURRENT_SPRITE_FORMAT_VERSION)}


def _reconstruct_static_sprite(example: dict[str, Any]) -> str:
    """Reconstruct static sprite TOML from example data, through the engine's one writer.

    Returns:
        str: The resulting string.

    """
    sprite = _example_sprite_table(example)
    sprite['pixels'] = _example_pixels(example.get('pixels', ''))
    return write_sprite_toml(
        data={**_current_header(), 'sprite': sprite, 'colors': _example_colors(example)}
    )


def _reconstruct_animated_sprite(example: dict[str, Any]) -> str:
    """Reconstruct animated sprite TOML from example data, through the engine's one writer.

    Returns:
        str: The resulting string.

    """
    animations: list[dict[str, Any]] = []
    for anim in example.get('animations', []):
        if not isinstance(anim, dict):
            continue
        anim_dict = cast('dict[str, Any]', anim)
        namespace = str(anim_dict.get('namespace', 'default'))
        frames: list[dict[str, Any]] = []
        for frame in anim_dict.get('frame', []):
            if not isinstance(frame, dict):
                continue
            frame_dict = cast('dict[str, Any]', frame)
            frame_table: dict[str, Any] = {
                'namespace': namespace,
                'frame_index': frame_dict.get('frame_index', 0),
                'pixels': _example_pixels(frame_dict.get('pixels', '')),
            }
            if 'frame_interval' in frame_dict:
                frame_table['frame_interval'] = frame_dict['frame_interval']
            frames.append(frame_table)
        animations.append({
            'namespace': namespace,
            'frame_interval': anim_dict.get('frame_interval', 0.5),
            'loop': anim_dict.get('loop', True),
            'frame': frames,
        })
    document: dict[str, Any] = {**_current_header(), 'sprite': _example_sprite_table(example)}
    # An example with no animations writes none (an empty array would be a root value)
    if animations:
        document['animation'] = animations
    document['colors'] = _example_colors(example)
    return write_sprite_toml(data=document)


def build_sprite_generation_messages(
    user_request: str,
    training_examples: list[dict[str, Any]] | None = None,
    *,
    max_examples: int = 3,
    include_size_hint: bool = True,
    include_animation_hint: bool = True,
) -> list[dict[str, str]]:
    """Build optimized AI message conversation for sprite generation.

    Args:
        user_request: User's sprite generation request
        training_examples: List of example sprites for context (optional)
        max_examples: Maximum number of examples to include
        include_size_hint: If True, detect and emphasize size hints
        include_animation_hint: If True, detect and emphasize animation hints

    Returns:
        List of message dicts for AI API

    """
    # Build context from examples
    example_context = ''
    if training_examples:
        # Limit examples to avoid token bloat
        examples = training_examples[:max_examples]
        formatted_examples = '\n\n---\n\n'.join([format_training_example(ex) for ex in examples])
        example_context = f'\n\nExample sprites:\n\n{formatted_examples}'

    # Build enhanced user request with hints
    enhanced_request = user_request

    # Add size hint if detected
    if include_size_hint:
        size_hint = get_sprite_size_hint(user_request)
        if size_hint:
            width, height = size_hint
            enhanced_request += (
                f'\n\nIMPORTANT: Generate sprite at exactly {width}x{height} pixels.'
            )

    # Add animation hint if detected
    if include_animation_hint and detect_animation_request(user_request):
        enhanced_request += (
            '\n\nIMPORTANT: This should be an ANIMATED sprite with multiple frames. '
            'Use [[animation]] and [[animation.frame]] sections.'
        )

    return [
        {'role': 'system', 'content': SpriteGenerationPrompt.SYSTEM_MESSAGE},
        {'role': 'user', 'content': f'{SpriteGenerationPrompt.FORMAT_SPEC}{example_context}'},
        {'role': 'assistant', 'content': SpriteGenerationPrompt.ASSISTANT_CONFIRMATION},
        {'role': 'user', 'content': enhanced_request},
    ]


def _check_truncated_pixel_data(content: str) -> tuple[bool, str]:
    """Check if pixel data appears truncated (unclosed pixel blocks).

    Args:
        content: AI response content

    Returns:
        Tuple of (is_valid, error_message)

    """
    if 'pixels = """' not in content:
        return True, ''

    # Check for unclosed pixel blocks
    unclosed = re.findall(r'pixels = """([^"]+)$', content, re.DOTALL)
    if not unclosed:
        return True, ''

    # Check if last line is incomplete (much shorter than expected)
    last_block = unclosed[0]
    lines = last_block.strip().split('\n')
    if lines and len(lines) > 1:
        # Compare last line length to previous line
        last_line = lines[-1].strip()
        prev_line = lines[-2].strip() if len(lines) > 1 else ''

        # If last line is much shorter than previous (< 25%), likely truncated
        if prev_line and len(last_line) < len(prev_line) * 0.25:
            return False, 'Response appears truncated (incomplete pixel data)'

        # Or if last line is very short (< 16 chars) for pixel data
        if len(last_line) < MIN_VALID_PIXEL_LINE_LENGTH:
            return False, 'Response appears truncated (incomplete pixel data)'

    return True, ''


def _check_mixed_format(content: str) -> tuple[bool, str]:
    """Check for invalid mixed static and animated format.

    Args:
        content: AI response content

    Returns:
        Tuple of (is_valid, error_message)

    """
    # Mixed format: [sprite] section with pixels AND [[animation]] sections
    # Note: animated sprites can have pixels in [[animation.frame]] sections, that's valid
    if '[sprite]' not in content or '[[animation]]' not in content:
        return True, ''

    # Check if pixels appears in [sprite] section (invalid for animated)
    lines = content.split('\n')
    in_sprite_section = False
    for line in lines:
        stripped = line.strip()
        if stripped == '[sprite]':
            in_sprite_section = True
        elif stripped.startswith('[') and not stripped.startswith('[colors'):
            in_sprite_section = False
        elif in_sprite_section and stripped.startswith('pixels'):
            return False, 'Mixed static and animated format (invalid)'

    return True, ''


def _toml_problem(content: str) -> str:
    """Return why a response is not TOML the loader can read, or ''.

    The loader repairs a key given twice (``sprite_toml.parse_toml_with_repairs``, the same step
    it runs), so that is no problem here; anything else that is not TOML is, quoting the
    parser's error so a retry can name the line. Nothing reads a reply that is not TOML: Bitmappy's
    own fallback parser was removed (2026-11-27) for the one reader.

    Returns:
        str: '' when the loader can parse the response, else ``'the response is not valid
            TOML: <the parser's error>'``.

    """
    try:
        parse_toml_with_repairs(text=content, source_name='the response')
    except ValueError as error:
        return str(error)
    return ''


def _header_or_pixel_row_problems(content: str) -> str:
    """Check a response's ``[glitchygames]`` header, then its pixel rows.

    Runs only on content ``_toml_problem`` passed, so the content parses (a key given twice
    repaired, as the loader repairs it; the loader then reports that repair with the rows').

    Returns:
        '' when all is well; otherwise the header's error (a kind that is not ``sprite``, a
        version newer than this engine reads, ...) or the pixel rows' error.

    """
    document, _ = parse_toml_with_repairs(text=content, source_name='the response')
    try:
        upgrade_sprite_document(document=document, source_name='the response')
    except ValueError as error:
        return str(error)
    return pixel_row_problems(content)


def pixel_row_problems(content: str) -> str:
    """Describe what the one loader would repair loading a response's text.

    The repairs come from the loader itself (``sprite_text.pixel_row_repairs_of_text``), labelled
    as it labels them ('palette', 'sprite', or '<namespace> frame <frame_index>'), so the AI path
    keeps no repair rules of its own (sprite clean-up Task 5b step 3).

    Args:
        content: The response's TOML text.

    Returns:
        str: '' when nothing needs repair, or the text is not a sprite the loader can load (the
            other checks and the load report that); otherwise PIXEL_ROWS_ERROR_PREFIX, then every
            repair.

    """
    try:
        repairs = pixel_row_repairs_of_text(text=content, source_name='the response')
    except ValueError, TypeError, KeyError, AttributeError:
        return ''
    if not repairs:
        return ''
    return f'{PIXEL_ROWS_ERROR_PREFIX}: ' + '; '.join(repairs)


def validate_ai_response(content: str, *, check_pixel_rows: bool = True) -> tuple[bool, str]:
    """Validate AI response for common errors.

    Args:
        content: AI response content
        check_pixel_rows: Also reject pixel blocks the loader would have to repair
            (pixel_row_problems). Runs last, and only on content that parses as TOML. Bitmappy
            turns it off and checks what it loads itself.

    Returns:
        Tuple of (is_valid, error_message)

    """
    if not content or not content.strip():
        return False, 'Empty response'

    content_lower = content.lower().strip()

    # Run all validation checks in sequence, returning the first failure
    error = _check_error_message(content_lower)
    if not error:
        error = _check_markdown_blocks(content, content_lower)
    if not error:
        _, error = _check_truncated_pixel_data(content)
    if not error:
        error = _check_required_sections(content_lower)
    if not error:
        _, error = _check_mixed_format(content)
    if not error and re.search(r'(red|green|blue)\s*=\s*\d+\s*,', content):
        error = 'Color values contain commas (should be separate fields)'
    if not error:
        error = _toml_problem(content)
    if not error and check_pixel_rows:
        error = _header_or_pixel_row_problems(content)

    if error:
        return False, error
    return True, ''


def _check_error_message(content_lower: str) -> str:
    """Check if content looks like an error message instead of TOML.

    Args:
        content_lower: Lowercased AI response content

    Returns:
        Error message string, or empty string if valid

    """
    error_indicators = [
        'i apologize',
        "i'm sorry",
        'i cannot',
        "i can't",
        'unable to',
        'error:',
        'failed to',
    ]

    has_error_phrase = any(phrase in content_lower for phrase in error_indicators)
    has_toml_structure = any(
        marker in content_lower for marker in ['[sprite]', '[colors', '[[animation]]']
    )

    if has_error_phrase and not has_toml_structure:
        return 'AI returned error message instead of sprite'
    return ''


def _check_markdown_blocks(content: str, content_lower: str) -> str:
    """Check for markdown code blocks that should have been cleaned.

    Args:
        content: AI response content
        content_lower: Lowercased AI response content

    Returns:
        Error message string, or empty string if valid

    """
    if content.startswith('```') or '```toml' in content_lower:
        return 'Response contains markdown code blocks (should be cleaned first)'
    return ''


def _check_required_sections(content_lower: str) -> str:
    """Check for required TOML sections.

    Args:
        content_lower: Lowercased AI response content

    Returns:
        Error message string, or empty string if valid

    """
    if '[sprite]' not in content_lower:
        return 'Missing [sprite] section'
    if '[colors' not in content_lower:
        return 'Missing [colors] section'
    return ''


def clean_ai_response(content: str | None) -> str | None:
    """Clean markdown and formatting from AI response.

    Args:
        content: Raw AI response

    Returns:
        Cleaned TOML content

    """
    if not content:
        return content

    cleaned = content.strip()

    # Remove markdown code blocks
    if cleaned.startswith('```'):
        lines = cleaned.split('\n')
        # Remove the first line: it starts with the code fence just checked
        lines = lines[1:]
        # Remove last line if it's a code fence
        if lines and lines[-1].strip() == '```':
            lines = lines[:-1]
        cleaned = '\n'.join(lines)

    # Remove inline code fences
    cleaned = cleaned.replace('```toml', '').replace('```', '')

    # Remove any leading/trailing explanatory text
    # Find first [sprite] or [colors section
    lines = cleaned.split('\n')
    first_section = -1
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('['):
            first_section = i
            break

    if first_section > 0:
        cleaned = '\n'.join(lines[first_section:])

    return cleaned.strip()


def get_sprite_size_hint(request: str) -> tuple[int, int] | None:
    """Extract sprite size hint from user request.

    Args:
        request: User's sprite generation request

    Returns:
        Tuple of (width, height) if found, None otherwise

    """
    # Look for patterns like "16x16", "32x32", "8x8"
    size_pattern = r'(\d{1,3})\s*[x×]\s*(\d{1,3})'  # ruff: ignore[ambiguous-unicode-character-string]
    match = re.search(size_pattern, request, re.IGNORECASE)

    if match:
        width = int(match.group(1))
        height = int(match.group(2))

        # Validate reasonable sizes (1-64 pixels)
        if 1 <= width <= MAX_SPRITE_DIMENSION and 1 <= height <= MAX_SPRITE_DIMENSION:
            return (width, height)

    return None


def detect_animation_request(request: str) -> bool:
    """Detect if user is requesting an animated sprite.

    Args:
        request: User's sprite generation request

    Returns:
        True if animation keywords detected

    """
    request_lower = request.lower()

    animation_keywords = [
        'animat',
        'frame',
        'walk',
        'run',
        'jump',
        'idle',
        '2-frame',
        'multi-frame',
        'loop',
        'cycle',
        'sequence',
        'moving',
        'spinning',
        'rotating',
        'bouncing',
    ]

    return any(keyword in request_lower for keyword in animation_keywords)


def detect_refinement_request(request: str) -> bool:
    """Detect if user is requesting a refinement of a previous sprite.

    Args:
        request: User's sprite generation request

    Returns:
        True if refinement keywords detected

    """
    request_lower = request.lower()

    refinement_keywords = [
        'make it',
        'change',
        'modify',
        'update',
        'adjust',
        'more',
        'less',
        'bigger',
        'smaller',
        'larger',
        'wider',
        'taller',
        'brighter',
        'darker',
        'lighter',
        'add',
        'remove',
        'replace',
        'different',
        'another',
        'new color',
        # Possessive pronouns indicating existing sprite
        'make his',
        'make her',
        'make their',
        'make its',
        'give him',
        'give her',
        'give it',
        'give them',
        'turn it',
        'turn the',
        'turn his',
        'turn her',
        # Direct references to "the sprite" or specific parts
        'make the',
        'change the',
        'update the',
    ]

    return any(keyword in request_lower for keyword in refinement_keywords)


def build_refinement_messages(
    user_request: str,
    last_sprite_content: str,
    conversation_history: list[dict[str, str]] | None = None,
    *,
    include_size_hint: bool = True,
    include_animation_hint: bool = True,
) -> list[dict[str, str]]:
    """Build message conversation for sprite refinement.

    Args:
        user_request: User's refinement request (e.g., "make it bigger")
        last_sprite_content: The last successfully generated sprite TOML
        conversation_history: Previous conversation messages (optional)
        include_size_hint: If True, detect and emphasize size hints
        include_animation_hint: If True, detect and emphasize animation hints

    Returns:
        List of message dicts for AI API

    """
    # Start with base system message and format spec
    messages = [
        {'role': 'system', 'content': SpriteGenerationPrompt.SYSTEM_MESSAGE},
        {'role': 'user', 'content': SpriteGenerationPrompt.FORMAT_SPEC},
        {'role': 'assistant', 'content': SpriteGenerationPrompt.ASSISTANT_CONFIRMATION},
    ]

    # Add conversation history if available
    if conversation_history:
        messages.extend(conversation_history)

    # Build enhanced user request with hints
    enhanced_request = user_request

    # Add size hint if detected
    if include_size_hint:
        size_hint = get_sprite_size_hint(user_request)
        if size_hint:
            width, height = size_hint
            enhanced_request += (
                f'\n\nIMPORTANT: Generate sprite at exactly {width}x{height} pixels.'
            )

    # Add animation hint if detected
    if include_animation_hint and detect_animation_request(user_request):
        enhanced_request += (
            '\n\nIMPORTANT: This should be an ANIMATED sprite with multiple frames. '
            'Use [[animation]] and [[animation.frame]] sections.'
        )

    # Add the previous sprite as context with explicit preservation instructions
    refinement_context = (
        f'Here is the current sprite:\n\n'
        f'```toml\n{last_sprite_content}\n```\n\n'
        f"User's request: {enhanced_request}\n\n"
        f'CRITICAL INSTRUCTIONS:\n'
        f'1. Return the EXACT same sprite structure with ONLY the changes requested\n'
        f'2. Preserve ALL animation namespaces (film strip labels) that exist\n'
        f'3. Preserve the EXACT number of frames in each animation'
        f' UNLESS the user explicitly asks to add/remove frames\n'
        f'4. Preserve ALL [[animation]] and'
        f' [[animation.frame]] sections\n'
        f'5. Only modify what the user specifically requested'
        f" (e.g., if they say 'make it red', only change colors)\n"
        f'6. If the user asks to add frames, add them.'
        f' If they ask to remove frames, remove them.'
        f' Otherwise, keep the same count.\n\n'
        f'Return ONLY the complete updated sprite in TOML format.'
    )

    messages.append({'role': 'user', 'content': refinement_context})

    return messages
