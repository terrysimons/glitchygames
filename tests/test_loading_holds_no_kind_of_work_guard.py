"""``glitchygames/loading/`` holds no kind of work: it imports no module of one.

The generic loader runs stages and steps; the fonts, the sounds and the sprite cache each bring
their own (``fonts/font_loader.py``, ``audio/startup.py``) and the engine hands them in
(``GameEngine._load_stages``). A ``glitchygames.fonts``, ``glitchygames.audio`` or
``glitchygames.sprites`` import inside ``loading/``, even one behind ``TYPE_CHECKING`` or inside a
function, ties the generic package to one kind of work again (owner, 2026-12-29).
"""

from __future__ import annotations

import ast

import pytest

from tests.ast_scanning import PROJECT_ROOT

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

LOADING_DIRECTORY = PROJECT_ROOT / 'src' / 'glitchygames' / 'loading'
KINDS_OF_WORK = ('glitchygames.fonts', 'glitchygames.audio', 'glitchygames.sprites')


def kind_of_work_imports(*, source: str) -> list[str]:
    """Return the modules of a kind of work a source imports, anywhere in it.

    Returns:
        Each such module name, as imported.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            names = [node.module or '']
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        found.extend(
            name
            for name in names
            if any(name == kind or name.startswith(f'{kind}.') for kind in KINDS_OF_WORK)
        )
    return found


def test_the_loading_package_has_files_to_scan():
    """An empty scan would pass for the wrong reason."""
    assert sorted(path.name for path in LOADING_DIRECTORY.glob('*.py')) != []


@pytest.mark.parametrize('path', sorted(LOADING_DIRECTORY.glob('*.py')), ids=lambda path: path.name)
def test_loading_imports_no_kind_of_work(path):
    """No file of loading/ imports fonts, audio or sprites."""
    assert kind_of_work_imports(source=path.read_text()) == []


def test_the_scan_sees_each_import_spelling():
    """The scan finds plain, from, in-function and TYPE_CHECKING imports."""
    source = (
        'import glitchygames.audio.startup\n'
        'from glitchygames.fonts.font_manager import FontManager\n'
        'from glitchygames import clock\n'
        'def later():\n'
        '    from glitchygames.sprites import AnimatedSprite\n'
        'if TYPE_CHECKING:\n'
        '    from glitchygames.audio import engine\n'
    )
    assert kind_of_work_imports(source=source) == [
        'glitchygames.audio.startup',
        'glitchygames.fonts.font_manager',
        'glitchygames.sprites',
        'glitchygames.audio',
    ]
