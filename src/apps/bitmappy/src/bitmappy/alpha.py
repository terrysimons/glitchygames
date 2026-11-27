"""Reading a sprite file as an AI training example, and whether its colors show alpha."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from pathlib import Path

from glitchygames.color import MAX_COLOR_CHANNEL_VALUE
from glitchygames.sprites.sprite_toml import TRANSPARENCY_KEY_GLYPH
from glitchygames.sprites.tags import TAGS_KEY, normalize_sprite_tags

from .toml_processing import normalize_toml_data
from .training_library import TRAINING_FORMAT


def sprite_colors_have_alpha(colors: dict[str, Any]) -> bool:
    """Return whether a sprite's colors show alpha: a color other than the key is not opaque.

    A color at alpha 1-254 is translucent, and one at alpha 0 under a glyph other than the key
    is invisible: either is alpha. The transparency key (``[colors."█"]`` at alpha 0), which
    every sprite declares since sprite format version 2, is not, and magenta is a color like
    any other. A color without an alpha is opaque. The colors are the file's ``[colors]``, for
    static and animated sprites alike (no sprite file has colors anywhere else).

    Args:
        colors: The sprite's colors, by glyph, as the sprite loader reads them.

    Returns:
        bool: True when some color other than the key is not opaque.

    """
    for glyph, color in colors.items():
        if glyph == TRANSPARENCY_KEY_GLYPH or not isinstance(color, dict):
            continue
        channels = cast('dict[str, int]', color)
        if channels.get('alpha', MAX_COLOR_CHANNEL_VALUE) != MAX_COLOR_CHANNEL_VALUE:
            return True
    return False


def parse_toml_sprite_data(config_file: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Parse a TOML sprite config file and extract sprite data.

    Args:
        config_file: Path to the TOML config file.

    Returns:
        Tuple of (config_data, sprite_data) dictionaries.

    """
    from glitchygames.sprites.sprite_toml import parse_sprite_toml

    # parse_sprite_toml reads the [glitchygames] header: a newer or other-kind file is refused
    config_data = parse_sprite_toml(
        text=config_file.read_text(encoding='utf-8'), source_name=str(config_file)
    )

    config_data = normalize_toml_data(config_data)

    sprite_data = {
        'name': config_data.get('sprite', {}).get('name', 'Unknown'),
        # What the example is: the AI's example choice scores these first (ai_worker)
        'tags': normalize_sprite_tags(config_data.get('sprite', {}).get(TAGS_KEY)),
        'format': TRAINING_FORMAT,
        'sprite_type': 'animated' if 'animation' in config_data else 'static',
    }

    if 'sprite' in config_data:
        sprite_data['pixels'] = config_data['sprite'].get('pixels', '')
        sprite_data['colors'] = config_data.get('colors', {})

    if 'animation' in config_data:
        sprite_data['animations'] = config_data['animation']

    # What the AI's example choice matches a request for transparency against (ai_worker)
    sprite_data['has_alpha'] = sprite_colors_have_alpha(config_data.get('colors', {}))

    return config_data, sprite_data
