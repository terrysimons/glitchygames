"""Install a training library for one test (bitmappy.training_library).

The installed library is shared, read-only package data that only Bitmappy's ``main()`` loads, so a
test that needs examples installs its own for the test: the conftest's autouse
``fresh_ai_training_state`` empties it again before the next test.

It also holds sprite file texts the training examples' ``has_alpha`` tests build examples from.
"""

from typing import TYPE_CHECKING, Any, Literal

from bitmappy import training_library
from bitmappy.training_library import TrainingLibrary

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

# Sprite files for the training examples' has_alpha: each declares the key and an opaque color,
# and {colors} adds more. Version 1 wrote the key as opaque magenta; loading upgrades it
HAS_ALPHA_COLORS = """[colors."█"]
red = 255
green = 0
blue = 255
{key_alpha}
[colors."b"]
red = 10
green = 20
blue = 30

{{colors}}"""
HAS_ALPHA_STATIC = (
    '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
    '[sprite]\nname = "example"\npixels = """\n█b\n"""\n\n'
) + HAS_ALPHA_COLORS.format(key_alpha='alpha = 0\n')
HAS_ALPHA_ANIMATED = (
    '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
    '[sprite]\nname = "example"\n\n'
    '[[animation]]\nnamespace = "idle"\n\n'
    '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\npixels = """\n█b\n"""\n\n'
) + HAS_ALPHA_COLORS.format(key_alpha='alpha = 0\n')
HAS_ALPHA_VERSION_ONE = (
    '[glitchygames]\nkind = "sprite"\nversion = 1\n\n'
    '[sprite]\nname = "example"\npixels = """\n█b\n"""\n\n'
) + HAS_ALPHA_COLORS.format(key_alpha='')
OPAQUE_MAGENTA_COLOR = '[colors."m"]\nred = 255\ngreen = 0\nblue = 255\n'


def use_training_library(
    mocker: MockerFixture,
    *,
    examples: list[dict[str, Any]],
    training_format: Literal['toml'] | None = 'toml',
) -> TrainingLibrary:
    """Install a library of ``examples`` for this test.

    Returns:
        The installed library.

    """
    library = TrainingLibrary.of(examples=examples, training_format=training_format)
    mocker.patch.object(training_library._INSTALLED, 'library', library)  # pyright: ignore[reportPrivateUsage]
    return library
