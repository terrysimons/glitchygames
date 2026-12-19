"""No test posts an event straight to pygame: input goes through the engine's proxy.

The owner's rule (2026-12-17): a test's mouse, keyboard, controller and joystick input is posted
with ``glitchygames.recording.post_input_event`` and delivered by the engine's own frame
(``GameEngine.process_events``, through ``HeldPresses`` in glitchygames/scenes/scene.py), as a
player's is. ``pygame.event.post`` skips that proxy: the event carries no external origin, so a
recording does not keep it and the held-press bookkeeping a real press goes through can be
missed, and a test that passes that way says nothing of what a player's press does.

So this scans every Python file under the engine's ``tests/`` and every member's ``tests/``
under ``src/`` (test modules, conftests and their helper modules alike: a helper is how most
tests post) and fails naming the file and line of:

- any use of ``pygame.event.post`` or ``pygame.fastevent.post``, however it is imported: a call,
  a variable bound to it (``put = pygame.event.post``), the function handed on as a callable
  (``map(pygame.event.post, ...)``, a mock's ``side_effect``) or ``getattr(pygame.event,
  'post')``;
- ``glitchygames.recording.post_event`` with a player's input, the game's own poster, which
  posts without the input mark: a call whose event is built in place with an input type
  (``KEYDOWN``, a mouse, controller, joystick, drop, text or finger type), a call whose event
  is not built in place (so its type cannot be read), and the function handed on or fetched by
  ``getattr``. A call posting a built event of another type (``USEREVENT``, ``QUIT``) is the
  game's own event, as engine code posts it, and is not reported.

The rule's second half, no handler called by hand, is the second scan here: no test
calls a mouse, keyboard, controller, joystick or drop handler (``on_*_event``) itself, unless it
is listed in ALLOWED_HANDLER_CALLS (per test) or ALLOWED_HANDLER_CALLS_BY_FILE (per file, the
calls still to move), which only shrink too.

Where the rule stops:

- The engine's own recording and replay tools post to pygame by design (glitchygames/replay/
  tools/golden_traces.py, for one). They live in the engine's source, not under a ``tests/``
  folder, so the scan does not read them; tests/test_engine_doors.py guards the engine's own
  posts.
- The files in ALLOWED_DIRECT_POSTS post to pygame (or ``post_event`` a player's input) because
  the test is about the engine's event path itself: what a recording, a replay's blocked input
  types or the harness's queue check do with an event in pygame's own queue. Each keeps the exact
  number of posts it has, with its own reason: one more fails, and so does one fewer, until its
  entry is lowered (or removed), so the list only shrinks.
- Both scans read the source, so they find a poster or handler that is named in it, through
  imports, aliases and ``getattr`` chains with a constant name. The poster scan cannot find one
  reached only at run time: ``vars(pygame.event)['post']``, ``pygame.event.__dict__['post']``,
  ``importlib.import_module('pygame.event').post``, or ``getattr`` with a computed name.
- The handler scan also follows a fetch by a computed name (2026-12-18): ``getattr(scene,
  name)``, ``builtins.getattr``, a name bound to getattr (``fetch = getattr``) and
  ``scene.__getattribute__(name)``. ``ComputedNames`` reads the name from what the source writes
  (a loop over a literal, ``zip`` or ``enumerate``, a module constant or one imported by an
  absolute import from a repository module, a dict, a parametrize value, a class attribute, the
  field of a record built with that keyword when the owner traces to it, an f-string or ``+``, a
  helper's argument). A name it cannot read counts when the fetched attribute is called (at
  once, through ``.__call__``, or kept in a name, plainly, annotated or by ``:=``, that its
  function calls), unless the owner is a module: a chain of attributes from a name a plain
  ``import`` binds (``signal``, ``pytest.mark``) or what ``importlib.import_module(...)`` returns.
  A call on a module (``factories.make_scene()``) may make a scene, so its result counts. A
  mock's record (``getattr(mock, name).assert_called()``) is no call, by a constant name or a
  computed one. It still misses a handler reached by ``vars(scene)[name]``,
  ``type(scene).__dict__[name]``, ``operator.methodcaller(name)``, ``operator.attrgetter(name)``,
  ``functools.partial``, a getattr reached any other way (``fetch = builtins.getattr``,
  ``getattr(builtins, 'getattr')``), an unread name fetched and handed on
  (``callbacks.append(getattr(scene, name))``) or kept in an attribute, a list, or a name called
  in another function or through its ``.__call__``, and, when the fetch is not called, a name
  from a relative import, a member package, a fixture or a run-time list (``dir()``,
  ``__abstractmethods__``). Static scans' limit, accepted
  (2026-12-17): the scans guard against the usual forms, not a boundary.
"""

from __future__ import annotations

import ast
import enum
import operator
import re
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel, ConfigDict

from tests.ast_scanning import PROJECT_ROOT, SKIPPED_FOLDERS, import_bindings, qualified_name

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The modules whose bindings the scan follows, and the posters it reports
WATCHED_MODULES = frozenset({
    'glitchygames',
    'glitchygames.recording',
    'pygame',
    'pygame.event',
    'pygame.fastevent',
})
DIRECT_POSTS = frozenset({'pygame.event.post', 'pygame.fastevent.post'})
# The game's own poster: reported when what it posts is (or may be) a player's input
GAME_POST = 'glitchygames.recording.post_event'
# The pygame event constructor, whose first argument is the event's type
EVENT_CONSTRUCTOR = 'pygame.event.Event'
# The event types of a player's input (pygame's names)
INPUT_EVENT_TYPES = frozenset({
    f'pygame.{name}'
    for name in (
        'CONTROLLERAXISMOTION',
        'CONTROLLERBUTTONDOWN',
        'CONTROLLERBUTTONUP',
        'DROPBEGIN',
        'DROPCOMPLETE',
        'DROPFILE',
        'DROPTEXT',
        'FINGERDOWN',
        'FINGERMOTION',
        'FINGERUP',
        'JOYAXISMOTION',
        'JOYBALLMOTION',
        'JOYBUTTONDOWN',
        'JOYBUTTONUP',
        'JOYHATMOTION',
        'KEYDOWN',
        'KEYUP',
        'MOUSEBUTTONDOWN',
        'MOUSEBUTTONUP',
        'MOUSEMOTION',
        'MOUSEWHEEL',
        'TEXTEDITING',
        'TEXTINPUT',
    )
})

MESSAGE = (
    'post input with glitchygames.recording.post_input_event (the engine delivers it in its own '
    'frame), never pygame.event.post'
)

# File (from the repository root) -> (its posts when the rule was made, why it may). A post
# counts each use direct_post_lines reports: those of post_event (with a player's input, or a
# poster handed on) joined the count on 2026-12-17, so the recording tests' entries grew then
ALLOWED_DIRECT_POSTS: dict[str, tuple[int, str]] = {
    'tests/replay/playback_fixtures.py': (
        1,
        (
            'posts the events a playback-scope test hands it, as SDL gives them while the scope '
            'blocks the real input types'
        ),
    ),
    'tests/replay/test_instant_replay.py': (
        1,
        (
            'runs one test with each poster, post_event and post_input_event, to compare how a '
            'recording keeps what each posts'
        ),
    ),
    'tests/replay/test_playback_scope.py': (
        5,
        (
            'posts with the game poster post_event and, outside it, straight to pygame, to test '
            'what a playback scope holds, merges and redelivers'
        ),
    ),
    'tests/replay/tools/test_compare_trace.py': (
        1,
        (
            'the viewer keys of a replay, which blocks real input types (post_input_event cannot '
            'post them), as SDL gives them'
        ),
    ),
    'tests/stale_event_probe.py': (
        1,
        (
            'puts back the custom events it peeked at in pygame queue unchanged, so as not to '
            'give them an input mark'
        ),
    ),
    'tests/test_harness_empties_the_event_queue.py': (
        6,
        'tests what the harness does with events left in pygame queue, so they must be there',
    ),
    'tests/test_recording.py': (
        20,
        (
            'tests which origin a recording gives an event, so one SDL posted (not through the '
            'game poster) is the subject'
        ),
    ),
    'tests/world/test_frame_integration.py': (
        1,
        (
            'its step helper posts the events the playback-scope tests hand it, as SDL gives '
            'them while the scope blocks the real input types'
        ),
    ),
    'tests/world/test_gameplay_recording.py': (
        1,
        (
            'its scripted events include a custom game event the recording must keep as internal; '
            'post_input_event would mark it external'
        ),
    ),
    'tests/world/test_gameplay_replay.py': (
        36,
        (
            'the viewer keys of a watched replay, which blocks real input types and takes them '
            'only as SDL gives them; the window-system events (display, clipboard, locale, '
            "keymap), which are not player input and keep SDL's origin; the window close and "
            "the raw queue; and tests of the game's own poster post_event"
        ),
    ),
}


def files_under_the_test_trees(*, project_root: Path) -> list[Path]:
    """Return every Python file under the engine's tests and under each member's tests.

    Helper modules count as well as test modules and conftests: a helper is how most tests post.

    Args:
        project_root: The repository.

    Returns:
        The files, sorted.

    """
    roots = [project_root / 'tests']
    roots.extend(
        folder
        for folder in (project_root / 'src').rglob('tests')
        if folder.is_dir() and not SKIPPED_FOLDERS.intersection(folder.parts)
    )
    return sorted({
        path
        for root in roots
        for path in root.rglob('*.py')
        if not SKIPPED_FOLDERS.intersection(path.relative_to(project_root).parts)
    })


def direct_post_lines(*, source: str) -> list[int]:
    """Return the line of each use of a poster that skips the engine's proxy, in source.

    Every use of ``pygame.event.post`` (or ``pygame.fastevent.post``) counts, however it is
    imported, and so does each ``post_event`` of a player's input (the module docstring says
    which): one per call, per variable bound to the function, per function handed on, per
    ``getattr`` fetching it.

    Returns:
        The lines, sorted, one per use.

    """
    tree = ast.parse(source)
    bindings = import_bindings(tree=tree, watched_modules=WATCHED_MODULES)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name | ast.Attribute) and not isinstance(node.ctx, ast.Store):
            poster = _resolved_name(node=node, bindings=bindings)
            if poster in DIRECT_POSTS or (poster == GAME_POST and id(node) not in called):
                lines.append(node.lineno)
        elif isinstance(node, ast.Call) and (
            _fetches_a_poster(call=node, bindings=bindings)
            or _posts_input_as_the_game(call=node, bindings=bindings)
        ):
            lines.append(node.lineno)
    return sorted(lines)


def _is_getattr_by_name(node: ast.expr) -> bool:
    """Say whether a node is ``getattr(owner, 'name')``, the name a string constant.

    Returns:
        True for such a call.

    """
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'getattr'
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    )


def _resolved_name(*, node: ast.expr, bindings: dict[str, str]) -> str | None:
    """Resolve a name or attribute chain as ``qualified_name`` does, through ``getattr`` too.

    ``getattr(pygame, 'event').post`` resolves to ``pygame.event.post``, and
    ``getattr(pygame.event, 'post')`` to ``pygame.event.post``.

    Returns:
        The fully qualified name, or None if it is not from a watched module.

    """
    if isinstance(node, ast.Call) and _is_getattr_by_name(node):
        owner = _resolved_name(node=node.args[0], bindings=bindings)
        name = node.args[1]
        if owner is None or not isinstance(name, ast.Constant):
            return None
        return f'{owner}.{name.value}'
    if isinstance(node, ast.Attribute):
        owner = _resolved_name(node=node.value, bindings=bindings)
        return None if owner is None else f'{owner}.{node.attr}'
    return qualified_name(node=node, bindings=bindings, watched_modules=WATCHED_MODULES)


def _fetches_a_poster(*, call: ast.Call, bindings: dict[str, str]) -> bool:
    """Say whether a call is ``getattr`` fetching a reported poster by its name.

    Returns:
        True for ``getattr(pygame.event, 'post')``, ``getattr(getattr(pygame, 'event'), 'post')``
        and the like.

    """
    return _is_getattr_by_name(call) and _resolved_name(node=call, bindings=bindings) in (
        DIRECT_POSTS | {GAME_POST}
    )


def _posts_input_as_the_game(*, call: ast.Call, bindings: dict[str, str]) -> bool:
    """Say whether a call is ``post_event`` posting what is, or may be, a player's input.

    Returns:
        True unless the event is built in place with a type that is not a player's input.

    """
    # A poster fetched by getattr is reported as fetched (``_fetches_a_poster``), once
    if _is_getattr_by_name(call.func):
        return False
    poster = _resolved_name(node=call.func, bindings=bindings)
    if poster != GAME_POST:
        return False
    event = (
        call.args[0]
        if call.args
        else next((keyword.value for keyword in call.keywords if keyword.arg == 'event'), None)
    )
    built_in_place = (
        isinstance(event, ast.Call)
        and qualified_name(node=event.func, bindings=bindings, watched_modules=WATCHED_MODULES)
        == EVENT_CONSTRUCTOR
        and bool(event.args)
    )
    if not built_in_place:
        return True
    event_type = qualified_name(
        node=event.args[0], bindings=bindings, watched_modules=WATCHED_MODULES
    )
    return event_type in INPUT_EVENT_TYPES


def _direct_posts_by_file() -> dict[str, list[int]]:
    """Return the direct posts of every scanned file that has any, by file.

    Returns:
        File (from the repository root) -> the lines of its posts.

    """
    found: dict[str, list[int]] = {}
    for path in files_under_the_test_trees(project_root=PROJECT_ROOT):
        lines = direct_post_lines(source=path.read_text(encoding='utf-8'))
        if lines:
            found[path.relative_to(PROJECT_ROOT).as_posix()] = lines
    return found


def test_the_tests_and_helpers_of_the_engine_and_every_member_are_scanned():
    """An empty scan would pass for any code: the engine's tests, a member's and helpers are."""
    relative = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in files_under_the_test_trees(project_root=PROJECT_ROOT)
    }

    assert 'tests/test_tests_post_input_through_the_engine.py' in relative
    assert 'src/apps/bitmappy/tests/running_editor_support.py' in relative
    assert 'src/demos/mascot-demo-art/tests/conftest.py' in relative
    assert not any(SKIPPED_FOLDERS.intersection(name.split('/')) for name in relative)


def test_no_test_posts_straight_to_pygame():
    """Only the listed files post straight to pygame, each no more than it did when listed."""
    found = _direct_posts_by_file()

    unlisted = {name: lines for name, lines in found.items() if name not in ALLOWED_DIRECT_POSTS}
    grown = {
        name: lines
        for name, lines in found.items()
        if name in ALLOWED_DIRECT_POSTS and len(lines) > ALLOWED_DIRECT_POSTS[name][0]
    }

    assert unlisted == {}, f'{MESSAGE}: {unlisted}'
    assert grown == {}, f'{MESSAGE} (more posts than the file is allowed): {grown}'


def test_the_allowed_posts_only_shrink():
    """An entry that names more posts than its file has must be lowered, or removed at none."""
    found = _direct_posts_by_file()

    stale = {
        name: (allowed, len(found.get(name, [])))
        for name, (allowed, _reason) in ALLOWED_DIRECT_POSTS.items()
        if len(found.get(name, [])) < allowed
    }

    assert stale == {}, f'lower (or remove) these entries, (allowed, now): {stale}'


def test_no_bitmappy_test_is_allowed_to_post_straight_to_pygame():
    """Bitmappy's tests all moved to post_input_event (2026-12-17): none may be listed."""
    assert [name for name in ALLOWED_DIRECT_POSTS if name.startswith('src/apps/bitmappy/')] == []


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('import pygame\npygame.event.post(event)\n', [2]),
        ('import pygame as pg\npg.event.post(event)\n', [2]),
        ('from pygame import event\nevent.post(e)\n', [2]),
        ('from pygame import event as pygame_event\npygame_event.post(e)\n', [2]),
        ('from pygame.event import post\npost(e)\n', [2]),
        ('from pygame.event import post as put\n\n\ndef f(e):\n    put(e)\n', [5]),
        ('import pygame.event\npygame.event.post(a)\npygame.event.post(b)\n', [2, 3]),
        ('import pygame\npygame.fastevent.post(event)\n', [2]),
        ('from glitchygames.recording import post_input_event\npost_input_event(event)\n', []),
        ('import pygame\npygame.event.Event(pygame.KEYDOWN)\npygame.event.get()\n', []),
        ('def post(event):\n    pass\n\n\npost(1)\n', []),
        ('import pygame\nput = pygame.event.post\nput(event)\n', [2]),
        ('import pygame\nlist(map(pygame.event.post, events))\n', [2]),
        ('import pygame\nmocker.patch(target, side_effect=pygame.event.post)\n', [2]),
        ('import pygame\ngetattr(pygame.event, "post")(event)\n', [2]),
        ('from pygame import fastevent\ngetattr(fastevent, "post")(event)\n', [2]),
        (
            (
                'import pygame\nfrom glitchygames.recording import post_event\n'
                'post_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a))\n'
            ),
            [3],
        ),
        (
            (
                'import pygame\nfrom glitchygames import recording\n'
                'recording.post_event(event=pygame.event.Event(pygame.MOUSEBUTTONDOWN))\n'
            ),
            [3],
        ),
        ('from glitchygames.recording import post_event as put\nput(key_press)\n', [2]),
        ('import glitchygames.recording\nposter = glitchygames.recording.post_event\n', [2]),
        ('from glitchygames import recording\ngetattr(recording, "post_event")(event)\n', [2]),
        (
            (
                'import pygame\nfrom glitchygames.recording import post_event\n'
                'post_event(pygame.event.Event(pygame.USEREVENT, goal=True))\n'
            ),
            [],
        ),
        ('import pygame\ngetattr(pygame.event, "get")()\n', []),
        ('import pygame\ngetattr(pygame, "event").post(event)\n', [2]),
        ('import pygame\ngetattr(getattr(pygame, "event"), "post")(event)\n', [2]),
        (
            (
                'import pygame\nimport glitchygames\n'
                'getattr(glitchygames, "recording").post_event(key_press)\n'
            ),
            [3],
        ),
        ('import pygame\ngetattr(pygame, "event").get()\n', []),
    ],
    ids=[
        'attribute',
        'aliased-pygame',
        'imported-event-module',
        'aliased-event-module',
        'imported-post',
        'aliased-post-in-a-function',
        'two-posts',
        'fastevent',
        'post-input-event',
        'other-pygame-calls',
        'a-local-post',
        'a-variable-bound-to-post',
        'post-handed-to-map',
        'post-as-a-side-effect',
        'getattr-post',
        'getattr-fastevent-post',
        'post-event-with-a-key',
        'post-event-with-a-click-by-keyword',
        'post-event-with-an-event-it-cannot-read',
        'a-variable-bound-to-post-event',
        'getattr-post-event',
        'post-event-with-the-games-own-event',
        'getattr-of-another-function',
        'post-on-a-getattr-module',
        'getattr-of-a-getattr-module',
        'post-event-on-a-getattr-module',
        'get-on-a-getattr-module',
    ],
)
def test_the_scan_finds_every_direct_post(source, expected):
    """The guard can fail: each way to post straight to pygame is found, post_input_event not."""
    assert direct_post_lines(source=source) == expected


def test_a_planted_post_in_a_scanned_file_fails_the_guard(tmp_path):
    """A post planted in a test file of a scanned tree is found there (the guard's own walk)."""
    planted = tmp_path / 'src' / 'apps' / 'bitmappy' / 'tests' / 'test_bitmappy_planted.py'
    planted.parent.mkdir(parents=True)
    planted.write_text(
        'import pygame\n\n\ndef test_press():\n    pygame.event.post(pygame.event.Event(0))\n',
        encoding='utf-8',
    )
    (tmp_path / 'tests').mkdir()

    scanned = files_under_the_test_trees(project_root=tmp_path)

    assert scanned == [planted]
    assert direct_post_lines(source=planted.read_text(encoding='utf-8')) == [5]


# ──────────────────────────────────────────────────────────────────────────────
# The rule's second half: no test calls an input handler itself
# ──────────────────────────────────────────────────────────────────────────────

# A mouse, keyboard, controller, joystick, drop, text or touch handler (on_left_mouse_button_down_
# event, on_key_up_event, on_controller_axis_motion_event, on_drop_file_event, ...). The scene's
# own callbacks (on_menu_item_event, on_slider_event, on_text_submit_event, on_load_file_event,
# ...) are not input: a widget or a dialog calls them once the input reached it
INPUT_HANDLER_SIDES = ('left', 'right', 'middle')
INPUT_HANDLER_FAMILIES = (
    'mouse',
    'key',
    'controller',
    'joy',
    'drop',
    'text_input',
    'finger',
    'touch',
)
INPUT_HANDLER_PREFIX = 'on_'
INPUT_HANDLER_SUFFIX = '_event'
INPUT_HANDLER = re.compile(
    rf'{INPUT_HANDLER_PREFIX}(?:(?:{"|".join(INPUT_HANDLER_SIDES)})_)?'
    rf'(?:{"|".join(INPUT_HANDLER_FAMILIES)})\w*{INPUT_HANDLER_SUFFIX}'
)
# Each start an input handler's name has, up to its family: on_mouse, on_left_mouse, on_key, ...
INPUT_HANDLER_HEADS = tuple(
    f'{INPUT_HANDLER_PREFIX}{side}{family}'
    for side in ('', *(f'{side}_' for side in INPUT_HANDLER_SIDES))
    for family in INPUT_HANDLER_FAMILIES
)

# The handler's own contract, which the running editor never reaches: the editor hands a sprite
# only the clicks over it, so the sprite's own bounds check is reached no other way
BOUNDS_CHECK = "the sprite's own bounds check: the editor hands it only the clicks over it"
# The editor never places a BitmapPixelSprite: no posted click reaches one
NEVER_PLACED = 'a BitmapPixelSprite, which the editor never places'
# The engine drops a controller event from an instance that is not a device
NOT_A_DEVICE = 'an instance that is not a device: the engine drops its events'
# Each frame the editor sets up a selection again for every known controller
SELECTION_SET_UP_AGAIN = 'an unassigned controller with no selection: each frame makes one'
# The running editor does not meet the test's expectation: the owner's decision
NO_EDITOR_OR_A_STAND_IN_SCENE = (
    "the canvas's own stroke contract, including a canvas with no editor attached: a stand-in"
    ' scene records what a stroke submits, and a frame writer that does not end the stroke, which'
    ' the running editor has neither of (merged with the undo fix)'
)

EXPECTATION_TO_DECIDE = 'the running editor does not meet its expectation: the owner decides'

# The UI widgets' own contracts, in states the engine never delivers to a widget on a running
# scene (tests/ui/running_widgets_support.py drives the rest)
# A press away from the widget: the scene hands a press only to the sprites under it
PRESS_AWAY_FROM_THE_WIDGET = "a press away from the widget: the widget's own bounds check"
# A key to a widget without the focus: a scene hands presses only to its focused sprites
KEY_WITHOUT_THE_FOCUS = 'a key to a widget without the focus, which the scene never hands it'
# No dispatcher calls on_mouse_up_event: the widget's owner calls it
MOUSE_UP_FROM_THE_OWNER = "on_mouse_up_event, which only the widget's owner calls"
# A named item's label covers it, so motions go to the label; no dispatcher calls a menu's
# enter or exit handlers; the bar ignores the wheel
NEVER_HANDED_TO_A_MENU_ITEM = 'a menu input the engine never hands an item (or a bar, the wheel)'
# A sprite handler's default that no dispatch calls on any sprite: the joystick events, enter and
# exit, mouse and key chords and the scroll stubs (UNREACHED_HANDLERS in
# tests/test_sprite_input_handlers_are_reachable.py fails when one becomes reachable)
NEVER_HANDED_TO_A_SPRITE = (
    "a sprite handler's default that no dispatch calls: joystick, enter and exit, chords, scroll"
)
# A motion outside the widget, the pygame 1.9 wheel (a button press) or a wheel turned away: the
# mouse manager hands motion and the wheel only to the widget under the pointer
POINTER_ELSEWHERE = 'a motion or wheel turn away from the widget, or the pygame 1.9 wheel'
# Whether a handler marks a sprite that marks itself every frame (its update): no frame shows it
MARKED_EVERY_FRAME = 'whether the handler marks a sprite that marks itself every frame'
# A game scene handing the wheel to its sprites: game code, not a test standing in for a press
A_SCENES_OWN_DISPATCH = "a game scene's own dispatch, handing the wheel to its sprites"
# A button press handed to a wheel handler (its pygame 1.9 branch): the engine hands a wheel
# handler only MOUSEWHEEL events
BUTTON_PRESS_TO_THE_WHEEL_HANDLER = (
    'a button press handed to the wheel handler, which the engine hands only MOUSEWHEEL events'
)
# A defect planted in a widget wraps its handler: the code under test, not a stand-in for a press
A_PLANTED_DEFECT = "a planted defect wrapping the widget's handler, which the engine then calls"
# A release handed to a dialog scene already left: the engine hands input only to the active
# scene, and the click that closes a dialog ends while it still is (scenes change between frames)
A_SCENE_ALREADY_LEFT = 'a release handed to a scene already left, which the engine hands none'
# A game scene's own override of a handler (in its class, or set on the instance) handing the
# event the engine handed it on to the handler it overrides: game code, not a stand-in for input
# (the owner, 2026-12-18)
AN_OVERRIDE_HANDING_ON = (
    "a game scene's own override handing the event the engine handed it on to the handler it"
    ' overrides'
)

# A call to move onto the engine (post_input_event and the engine's frame), not yet given its own
# reason: every entry of ALLOWED_HANDLER_CALLS_BY_FILE, and the per-test entries of hand calls
# through a computed name the scan found once it read them (2026-12-18)
TO_MOVE = 'calls an input handler by hand: to move'

# (file from the repository root, test) -> (its handler calls, why it calls the handler itself)
ALLOWED_HANDLER_CALLS: dict[tuple[str, str], tuple[int, str]] = {
    (
        'src/apps/bitmappy/tests/test_bitmappy_animated_canvas_sprite.py',
        'TestAStrokeKeepsItsOwnFrame._stroke',
    ): (2, NO_EDITOR_OR_A_STAND_IN_SCENE),
    (
        'src/apps/bitmappy/tests/test_bitmappy_animated_canvas_sprite.py',
        'TestMouseEditing.test_click_outside_the_canvas_paints_nothing',
    ): (1, BOUNDS_CHECK),
    (
        'src/apps/bitmappy/tests/test_bitmappy_classes.py',
        'TestBitmapPixelSpriteOnLeftMouseButtonDownEvent.test_on_left_mouse_button_down_sets_dirty',
    ): (1, NEVER_PLACED),
    (
        'src/apps/bitmappy/tests/test_bitmappy_classes.py',
        (
            'TestBitmapPixelSpriteOnLeftMouseButtonDownEvent.'
            'test_on_left_mouse_button_down_calls_pixel_update'
        ),
    ): (1, NEVER_PLACED),
    (
        'src/apps/bitmappy/tests/test_bitmappy_classes.py',
        (
            'TestBitmapPixelSpriteOnLeftMouseButtonDownEvent.'
            'test_on_left_mouse_button_down_without_callbacks'
        ),
    ): (1, NEVER_PLACED),
    (
        'src/apps/bitmappy/tests/test_bitmappy_controller_event_handler.py',
        'TestPressesTheRunningEditorCannotArrange.test_an_unknown_instance_is_ignored',
    ): (1, NOT_A_DEVICE),
    (
        'src/apps/bitmappy/tests/test_bitmappy_controller_event_handler.py',
        'TestPressesTheRunningEditorCannotArrange.test_a_known_but_unassigned_controller_is_ignored',
    ): (1, SELECTION_SET_UP_AGAIN),
    (
        'src/apps/bitmappy/tests/test_bitmappy_editor_scene.py',
        'TestOnLeftMouseButtonDownEvent.test_clicked_slider_gets_the_click_and_drag_scroll_starts',
    ): (1, EXPECTATION_TO_DECIDE),
    (
        'src/apps/bitmappy/tests/test_bitmappy_event_handlers.py',
        'TestOnControllerButtonDownEvent.test_no_controller_info_returns',
    ): (1, NOT_A_DEVICE),
    (
        'src/apps/bitmappy/tests/test_bitmappy_film_strip_event_handling.py',
        'TestTheStripsOwnBoundsCheck.test_right_click_outside_bounds_returns_false',
    ): (1, BOUNDS_CHECK),
    (
        'src/apps/bitmappy/tests/test_bitmappy_film_strip_sprite.py',
        'TestFilmStripSprite.test_film_strip_sprite_mouse_click_outside_bounds',
    ): (1, BOUNDS_CHECK),
    (
        'src/apps/bitmappy/tests/test_bitmappy_film_strip_sprite.py',
        'TestFilmStripSprite.test_film_strip_sprite_click_with_parent_canvas',
    ): (1, EXPECTATION_TO_DECIDE),
    (
        'src/apps/bitmappy/tests/test_bitmappy_film_strip_sprite.py',
        'TestFilmStripSprite.test_film_strip_sprite_coordinate_conversion',
    ): (1, EXPECTATION_TO_DECIDE),
    (
        'src/apps/bitmappy/tests/test_bitmappy_shift_right_click_sampling.py',
        'TestShiftRightClickSampling.test_shift_right_click_outside_bounds_not_handled',
    ): (1, BOUNDS_CHECK),
    (
        'src/apps/bitmappy/tests/test_bitmappy_shift_right_click_sampling.py',
        'TestShiftRightClickSampling.test_regular_right_click_outside_bounds_not_handled',
    ): (1, BOUNDS_CHECK),
    ('tests/ui/test_widgets.py', 'TestMenuBarEventHandlers.test_menubar_mouse_wheel_event'): (
        1,
        NEVER_HANDED_TO_A_MENU_ITEM,
    ),
    ('tests/ui/test_widgets.py', 'TestMenuItemEventHandlers.test_menuitem_drag_events'): (
        9,
        NEVER_HANDED_TO_A_MENU_ITEM,
    ),
    ('tests/ui/test_widgets.py', 'TestMenuItemEventHandlers.test_menuitem_mouse_exit_sets_dirty'): (
        1,
        NEVER_HANDED_TO_A_MENU_ITEM,
    ),
    ('tests/ui/test_widgets.py', 'TestInputBoxCoverage.test_inputbox_on_mouse_up_activates'): (
        1,
        MOUSE_UP_FROM_THE_OWNER,
    ),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxKeyHandling.test_key_down_inactive_returns',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxMouseUpActivation.test_mouse_up_inside_activates',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxMouseUpActivation.test_mouse_up_outside_deactivates',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_widgets.py',
        'TestInputBoxCallbacks.test_a_box_without_the_focus_calls_nothing',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_widgets.py',
        'TestInputBoxKeyHandling.test_on_key_down_inactive_does_nothing',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    ('tests/ui/test_widgets.py', 'TestInputBoxKeyHandling.test_on_mouse_up_activates'): (
        1,
        MOUSE_UP_FROM_THE_OWNER,
    ),
    (
        'tests/ui/test_widgets.py',
        'TestTabControlSpriteEvents.test_tab_click_outside_does_nothing',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_widgets.py',
        'TestMenuItemMouseEventSubmenus.test_on_mouse_motion_event_propagates_to_submenus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_widgets.py',
        'TestMenuItemMouseEventSubmenus.test_on_mouse_enter_event_propagates_to_submenus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_widgets.py',
        'TestMenuItemMouseEventSubmenus.test_on_mouse_exit_event_propagates_to_submenus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_widgets.py',
        'TestSliderTextInputInactive.test_handle_text_input_when_inactive_returns_early',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_widgets.py',
        'TestSliderTextClickOutside.test_text_click_outside_returns_false',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_widgets.py',
        'TestSliderMouseDownWithOnChange.test_mouse_down_outside_slider_logs',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    ('tests/ui/test_widgets.py', 'TestMultiLineTextBoxHoverExit.test_mouse_exit_clears_hover'): (
        1,
        POINTER_ELSEWHERE,
    ),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxMouseWheel.test_mouse_wheel_pygame19_scroll_up',
    ): (1, POINTER_ELSEWHERE),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxMouseWheel.test_mouse_wheel_pygame19_scroll_down',
    ): (1, POINTER_ELSEWHERE),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxMouseWheel.test_mouse_wheel_away_from_the_box_does_not_scroll',
    ): (1, POINTER_ELSEWHERE),
    (
        'tests/ui/test_widgets.py',
        'TestSliderSpriteOnTheRealDisplay.test_click_off_the_slider_changes_nothing',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_widgets.py',
        'TestMultiLineTextBoxMouseEvents.test_mouse_down_outside_deactivates',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_widgets.py',
        'TestTextSpritePropertyAccessors.test_text_sprite_on_mouse_motion_event_does_not_mark_it',
    ): (1, MARKED_EVERY_FRAME),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxKeyDownEscape.test_escape_marks_the_box_to_redraw',
    ): (1, MARKED_EVERY_FRAME),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxKeyDownEscape.test_escape_does_nothing_when_inactive',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxKeyDownCtrlD.test_ctrl_d_marks_the_box_to_redraw',
    ): (1, MARKED_EVERY_FRAME),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxMouseWheel.test_wheel_does_nothing_when_mouse_outside',
    ): (1, POINTER_ELSEWHERE),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxMouseUpEvent.test_mouse_up_inside_activates',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxMouseUpEvent.test_mouse_up_outside_deactivates',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxRealEvents.test_motion_keeps_the_hover_state_it_already_has',
    ): (2, MARKED_EVERY_FRAME),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestMultiLineTextBoxRealEvents.test_a_middle_button_press_does_not_scroll',
    ): (1, BUTTON_PRESS_TO_THE_WHEEL_HANDLER),
    (
        'tests/ui/test_multiline_textbox.py',
        '_lose_focus_by_click_outside',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_multiline_textbox.py',
        '_lose_focus_by_mouse_up_outside',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestTheSelectionEndsAndIsReplaced.test_a_click_elsewhere_ends_the_selection',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_multiline_textbox.py',
        'TestTheSelectionEndsAndIsReplaced.test_a_mouse_up_elsewhere_ends_the_selection',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_multiline_textbox.py',
        '_plant_a_wheel_that_moves_the_cursor',
    ): (1, A_PLANTED_DEFECT),
    (
        'tests/ui/test_ui_tab_control.py',
        'TestTabControlSpriteFunctionality.test_tab_control_click_outside_bounds',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_ui_tab_control.py',
        'TestTabControlSpriteWithRealSurfaces.test_click_outside_the_tabs_changes_nothing',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_ui_sliders.py',
        'TestSliderSpriteFunctionality.test_slider_mouse_click_outside_the_slider_is_ignored',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxFunctionality.test_inputbox_ignores_typing_while_inactive',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxFunctionality.test_inputbox_focus_handling',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseEnterEvent.test_mouse_enter_sets_focus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseEnterEvent.test_mouse_enter_with_collided_menu_item',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseEnterEvent.test_mouse_enter_propagates_to_sub_menu_items',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseEnterEvent.test_mouse_enter_ignores_non_registered_sprites',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseExitEvent.test_mouse_exit_clears_focus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseExitEvent.test_mouse_exit_with_collided_menu_item',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarMouseExitEvent.test_mouse_exit_propagates_to_sub_menu_items',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuBarLeftMouseButtonDownEvent.test_button_down_no_collisions',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemMouseMotionEvent.test_motion_event_with_collided_sub_item',
    ): (1, POINTER_ELSEWHERE),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemMouseEnterEvent.test_enter_sets_focus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemMouseEnterEvent.test_enter_calls_enter_on_collided_sub_item',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemMouseExitEvent.test_exit_clears_focus',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemMouseExitEvent.test_exit_calls_exit_on_collided_sub_item',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemLeftMouseButtonDownEvent.test_button_down_propagates_to_collided_sub_items',
    ): (1, PRESS_AWAY_FROM_THE_WIDGET),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemNestedSubMenus.test_motion_reaches_nested_sub_items',
    ): (1, POINTER_ELSEWHERE),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemNestedSubMenus.test_enter_reaches_nested_sub_items',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuItemNestedSubMenus.test_exit_sends_exit_to_nested_sub_items',
    ): (1, NEVER_HANDED_TO_A_MENU_ITEM),
    (
        'tests/ui/test_dialogs.py',
        (
            'TestDialogSceneSetupCleanupDismiss.'
            'test_the_mouse_up_after_the_hand_back_does_not_focus_the_box_again'
        ),
    ): (1, A_SCENE_ALREADY_LEFT),
    ('tests/ui/test_dialogs.py', 'TestInputDialogKeyUpEvent.test_key_up_tab_activates_input_box'): (
        1,
        KEY_WITHOUT_THE_FOCUS,
    ),
    (
        'tests/ui/test_dialogs.py',
        'TestInputDialogKeyUpEvent.test_key_up_non_tab_when_inactive_calls_super',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_dialogs.py',
        'TestInputDialogKeyDownEvent.test_key_down_tab_activates_input_box',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    ('tests/ui/test_widgets.py', '_SceneHandingOverTheWheel.on_mouse_scroll_up_event'): (
        1,
        A_SCENES_OWN_DISPATCH,
    ),
    ('tests/ui/test_widgets.py', '_SceneHandingOverTheWheel.on_mouse_scroll_down_event'): (
        1,
        A_SCENES_OWN_DISPATCH,
    ),
    ('tests/ui/test_widgets.py', '_SceneHandingOverTheWheel.on_mouse_wheel_event'): (
        1,
        A_SCENES_OWN_DISPATCH,
    ),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuHandlersIgnoreOtherSprites.test_menubar_ignores_a_stranger',
    ): (1, TO_MOVE),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuHandlersIgnoreOtherSprites.test_menu_item_ignores_a_stranger',
    ): (1, TO_MOVE),
    (
        'tests/ui/test_menubar_events.py',
        'TestMenuHandlersIgnoreOtherSprites.test_a_sprite_with_no_handlers_over_a_menu_is_not_there',
    ): (1, TO_MOVE),
    (
        'tests/sprites/test_animated_sprite.py',
        'test_every_input_handler_of_an_animated_sprite_is_silent',
    ): (1, TO_MOVE),
    ('tests/scenes/test_scene_focus.py', 'FirstReleaseTakingStage.on_key_up_event'): (
        1,
        AN_OVERRIDE_HANDING_ON,
    ),
    ('tests/scenes/test_one_event_one_scene.py', 'CleanupCountingGame.on_key_up_event'): (
        1,
        AN_OVERRIDE_HANDING_ON,
    ),
    (
        'tests/scenes/test_one_event_one_scene.py',
        (
            'TestOneEventStaysWithOneScene.test_a_takeover_opened_at_once_inside_a_release.'
            'PausesAtOnceOnARelease.on_left_mouse_button_up_event'
        ),
    ): (1, AN_OVERRIDE_HANDING_ON),
    # The game's on_key_up_event set on the instance, calling the bound handler it replaced
    (
        'tests/scenes/test_one_event_one_scene.py',
        'TestUnpausingInAnEvent.test_a_switch_a_kept_release_asks_for_is_not_made',
    ): (1, AN_OVERRIDE_HANDING_ON),
    # The pause screen's stand-in games' own overrides: each hands the event the engine handed it
    # to its parent's handler (super()), and the two-call ones also to the base scene's (Scene's,
    # by name), as a game whose parent skips the base does
    ('tests/scenes/builtin_scenes/test_pause_screen.py', 'Game.on_key_up_event'): (
        1,
        AN_OVERRIDE_HANDING_ON,
    ),
    ('tests/scenes/builtin_scenes/test_pause_screen.py', 'HeldInputGame.on_key_down_event'): (
        1,
        AN_OVERRIDE_HANDING_ON,
    ),
    ('tests/scenes/builtin_scenes/test_pause_screen.py', 'HeldInputGame.on_key_up_event'): (
        1,
        AN_OVERRIDE_HANDING_ON,
    ),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        (
            'TestARideAroundAPause.test_a_game_that_pauses_on_the_rides_motion_is_not_given_it_again.'
            'StickPausedGame.on_joy_axis_motion_event'
        ),
    ): (1, AN_OVERRIDE_HANDING_ON),
    ('tests/scenes/builtin_scenes/test_pause_screen.py', 'PausesOnRightRelease.on_key_up_event'): (
        1,
        AN_OVERRIDE_HANDING_ON,
    ),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'ClickableGame.on_left_mouse_button_up_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'CapturingClickableGame.on_left_mouse_button_down_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    ('tests/scenes/builtin_scenes/test_pause_screen.py', 'FocusedSpriteGame.on_key_down_event'): (
        2,
        AN_OVERRIDE_HANDING_ON,
    ),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'EveryReleaseCapturingGame.on_mouse_button_down_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'EveryReleaseCapturingGame.on_left_mouse_button_down_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'EveryReleaseCapturingGame.on_mouse_button_up_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'EveryReleaseCapturingGame.on_left_mouse_button_up_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    (
        'tests/scenes/builtin_scenes/test_pause_screen.py',
        'AnyButtonClickableGame.on_mouse_button_up_event',
    ): (2, AN_OVERRIDE_HANDING_ON),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_joy_axis_motion_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_joy_button_down_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_joy_button_up_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_joy_hat_motion_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_joy_ball_motion_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_mouse_enter_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubs.test_on_mouse_exit_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubsExtended.test_on_mouse_scroll_down_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubsExtended.test_on_mouse_scroll_up_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubsExtended.test_on_mouse_chord_up_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubsExtended.test_on_mouse_chord_down_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubsExtended.test_on_key_chord_down_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestSpriteEventHandlerStubsExtended.test_on_key_chord_up_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestBitmappySpriteEventHandlers.test_bitmappy_on_mouse_chord_down_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
    (
        'tests/sprites/test_sprite_core.py',
        'TestBitmappySpriteEventHandlers.test_bitmappy_on_mouse_chord_up_event',
    ): (1, NEVER_HANDED_TO_A_SPRITE),
}

# Every file outside Bitmappy that calls input handlers by hand, with how many it uses today.
# Each is a call to move onto the engine (post_input_event and the engine's frame); an entry
# whose test is a handler's own contract moves to a per-test entry with its specific reason.

# file (from the repository root) -> (its handler uses, why it calls the handler itself)
ALLOWED_HANDLER_CALLS_BY_FILE: dict[str, tuple[int, str]] = {
    'src/demos/mascot-demo/tests/test_mascot_demo.py': (23, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_firefly.py': (4, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_floor_light.py': (2, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_forest.py': (1, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_lamps.py': (4, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_lighting_modes.py': (14, TO_MOVE),
    'tests/debug/test_manager_overlay.py': (9, TO_MOVE),
    'tests/engine/test_engine_event_system.py': (6, TO_MOVE),
    'tests/events/test_controller_events.py': (57, TO_MOVE),
    'tests/events/test_drop_events.py': (18, TO_MOVE),
    'tests/events/test_event_stubs.py': (52, TO_MOVE),
    'tests/events/test_joystick_events.py': (60, TO_MOVE),
    'tests/events/test_keyboard_events.py': (46, TO_MOVE),
    'tests/events/test_mouse_events.py': (125, TO_MOVE),
    'tests/events/test_text_events.py': (7, TO_MOVE),
    'tests/events/test_touch_events.py': (22, TO_MOVE),
    'tests/replay/playback_fixtures.py': (1, TO_MOVE),
    'tests/replay/test_instant_replay.py': (7, TO_MOVE),
    'tests/replay/test_playback_scope.py': (2, TO_MOVE),
    # The joystick calls moved (2026-12-18); the 2 left are test_a_dialogs_own_mouse_release_is_kept
    # reading on_mouse_button_up_event off two classes, never calling it: the scan counts a
    # fixed-name attribute read whether or not it is called
    'tests/scenes/test_builtin_scene.py': (2, TO_MOVE),
    'tests/scenes/test_scene.py': (70, TO_MOVE),
    'tests/stand_in_harness_games.py': (4, TO_MOVE),
    'tests/test_record_bundled_demos.py': (1, TO_MOVE),
    'tests/world/test_transition_input.py': (7, TO_MOVE),
}


# Attributes of a handler that call it, or reach the function to call
HANDLER_CALLING_ATTRIBUTES = frozenset({'__call__', '__func__', '__get__'})


def handler_calls(
    *, source: str, imported: dict[Path, ComputedNames] | None = None
) -> list[tuple[str, int]]:
    """Return each use of an input handler in source, with the function or class it is in.

    A use is the handler's attribute read anywhere but as a definition: a call
    (``scene.on_key_down_event(event)``), a bound method kept or handed on (``press =
    scene.on_key_down_event``), or a fetch by its name (``getattr(scene, 'on_key_down_event')``,
    ``builtins.getattr``, a name bound to getattr, ``scene.__getattribute__(...)``). A fetch by
    a computed name counts as well when ``ComputedNames`` shows the name may be a handler's, and
    when it cannot tell but the fetched attribute is called (at once, through ``.__call__``, or
    kept in a name its function calls) on an owner that is not a module (``ComputedNames.
    fetches_a_handler`` says which owners are). A mock's record of either is not a use.

    Args:
        source: The module's source.
        imported: The repository modules already read, shared across one scan; None to read
            them for this module alone.

    Returns:
        (where: ``Class.function`` or ``function``, or ``<module>``, line), in line order.

    """
    tree = ast.parse(source)
    # Every fetch the scan reads (getattr, a name bound to it, __getattribute__) spells getattr:
    # a module that never does needs no index
    computed_names = ComputedNames(tree=tree, imported=imported) if 'getattr' in source else None
    uses: list[tuple[str, int]] = []

    def visit(node: ast.AST, where: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                visit(child, [*where, child.name])
                continue
            is_read = (
                isinstance(child, ast.Attribute)
                and INPUT_HANDLER.fullmatch(child.attr) is not None
                and not isinstance(child.ctx, ast.Store)
                and not _only_looks_at_the_handler(parent=node)
            )
            fetched = (
                computed_names.fetch_parts(call=child)
                if computed_names is not None and isinstance(child, ast.Call)
                else None
            )
            is_fetched = (
                fetched is not None
                and isinstance(fetched[1], ast.Constant)
                and isinstance(fetched[1].value, str)
                and INPUT_HANDLER.fullmatch(fetched[1].value) is not None
                and not _only_looks_at_the_handler(parent=node)
            )
            is_fetched_by_a_computed_name = (
                computed_names is not None
                and isinstance(child, ast.Call)
                and computed_names.fetches_a_handler(call=child, parent=node)
                and not _only_looks_at_the_handler(parent=node)
            )
            if isinstance(child, ast.Attribute | ast.Call) and (
                is_read or is_fetched or is_fetched_by_a_computed_name
            ):
                uses.append(('.'.join(where) or '<module>', child.lineno))
            visit(child, where)

    visit(tree, [])
    return sorted(uses, key=operator.itemgetter(1))


def _only_looks_at_the_handler(*, parent: ast.AST) -> bool:
    """Say whether a handler read under this parent hands no input: it only looks at it.

    A mock's record of its calls (``sprite.on_key_down_event.assert_called_once()``) reads an
    attribute of the handler, and ``callable(sprite.on_key_down_event)`` asks whether it is one.
    The attributes that call it or reach its function (``__call__``, ``__func__``, ``__get__``)
    hand input on, so they count as uses.

    Returns:
        True for a mock's record and ``callable``.

    """
    return (
        isinstance(parent, ast.Attribute) and parent.attr not in HANDLER_CALLING_ATTRIBUTES
    ) or (
        isinstance(parent, ast.Call)
        and isinstance(parent.func, ast.Name)
        and parent.func.id == 'callable'
    )


class UnknownValue(enum.Enum):
    """What an expression holds when the scan cannot read it from the source."""

    UNKNOWN = 'unknown'


UNKNOWN = UnknownValue.UNKNOWN


class StringShape(BaseModel):
    """A string built from parts the scan cannot all read: its known start and end."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    prefix: str
    suffix: str


class SequenceValue(BaseModel):
    """A tuple, list or set written in the source: each item's possible values, in order."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    items: tuple[tuple[object, ...], ...]


class MappingValue(BaseModel):
    """A dict written in the source: its keys' and its values' possible values."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    keys: tuple[object, ...]
    values: tuple[object, ...]


class RecordValue(BaseModel):
    """What a call with keyword arguments built (``Run(press='on_key_down_event')``).

    Only the call is kept: a field read from it (``run.press``) reads that call's keyword of the
    field's name, when asked.
    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    call_identity: int


# How deep one name may lead to another before the scan stops following (a cycle, or a long chain)
MAXIMUM_RESOLVING_DEPTH = 12
# How many strings a concatenation or f-string may stand for before the scan keeps only its shape
MAXIMUM_SPELLED_STRINGS = 256
# Calls that hand back what they are given, as far as iterating it goes
PASSING_THROUGH_CALLS = frozenset({'frozenset', 'list', 'reversed', 'set', 'sorted', 'tuple'})
FUNCTION_DEFINITIONS = ast.FunctionDef | ast.AsyncFunctionDef
COMPREHENSIONS = ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp
# The nodes that open a scope of their own, whose bindings a walk of the enclosing one skips
SCOPES = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda | COMPREHENSIONS


class ComputedNames:
    """Read what name a ``getattr`` with a computed name may fetch, from one module's source.

    A name is followed through what the module itself writes: string constants; tuples, lists,
    sets and dicts written out (iterated by a ``for`` loop or a comprehension, ``.items()``,
    ``.keys()``, ``.values()``, indexed, unpacked); module constants and class attributes (``self.
    NAME``, ``Class.NAME``); assignments in the function and the ones around it;
    ``pytest.mark.parametrize`` values on the function or its classes (``pytest.param`` too);
    f-strings and ``+`` (spelled out when every part is known, else kept as their known start and
    end); ``zip`` and ``enumerate``; a record's field (``run.press``) when the owner traces to a
    call built with that keyword (``Run(press=...)``); a helper's parameter, through every call
    of it in the module (and its default, a staticmethod's and a call through the class handled);
    and constants imported by an absolute import from a module of the repository, read from its
    source.

    Anything else (a fixture's value, a relative import or a member package's constant, an
    attribute set at run time, a field of an owner that traces to no record, ``str.format``) is
    unknown.
    """

    def __init__(
        self, *, tree: ast.Module, imported: dict[Path, ComputedNames] | None = None
    ) -> None:
        """Index the module: each node's parent, the names its imports bind, getattr's aliases.

        Args:
            tree: The parsed module.
            imported: The repository modules already read, by file, shared between the modules
                one scan reads; None for a scan of its own.

        """
        self.tree = tree
        self.parents: dict[ast.AST, ast.AST] = {}
        # The names plain imports bind, and those of builtins in particular
        self.imported_modules: set[str] = set()
        self.builtins_modules: set[str] = set()
        # getattr, and the names bound to it: ``fetch = getattr``, ``from builtins import
        # getattr as fetch``
        self.getattr_names = {'getattr'}
        # importlib.import_module, as the module names it: its result is a module
        self.module_importers: set[str] = set()
        # Each call with keyword arguments, a record whose fields may be read
        self.records: dict[int, ast.Call] = {}
        # One walk of the tree indexes all of it: the scan builds one of these per file
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
            self._index(node)
        self.following: set[tuple[int, str]] = set()
        self.imported: dict[Path, ComputedNames] = {} if imported is None else imported

    def _index(self, node: ast.AST) -> None:
        """Note what one node binds or builds that the reading needs: imports, aliases, records."""
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split('.')[0]
                self.imported_modules.add(bound)
                if alias.name == 'builtins':
                    self.builtins_modules.add(bound)
                if alias.name == 'importlib':
                    self.module_importers.add(f'{bound}.import_module')
        elif isinstance(node, ast.ImportFrom) and node.module in {'builtins', 'importlib'}:
            wanted = 'getattr' if node.module == 'builtins' else 'import_module'
            names = self.getattr_names if node.module == 'builtins' else self.module_importers
            names.update(alias.asname or alias.name for alias in node.names if alias.name == wanted)
        elif (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Name)
            and node.value.id == 'getattr'
        ):
            self.getattr_names.update(
                target.id for target in node.targets if isinstance(target, ast.Name)
            )
        elif isinstance(node, ast.Call) and node.keywords:
            self.records[id(node)] = node

    def fetch_parts(self, *, call: ast.Call) -> tuple[ast.expr, ast.expr] | None:
        """Return the owner and the name a call fetches an attribute by, if it fetches one.

        ``getattr(owner, name)`` (``builtins.getattr`` and a name bound to getattr too) and
        ``owner.__getattribute__(name)``.

        Returns:
            (owner, name), or None for any other call.

        """
        function = call.func
        is_getattr = (isinstance(function, ast.Name) and function.id in self.getattr_names) or (
            isinstance(function, ast.Attribute)
            and function.attr == 'getattr'
            and _dotted_name(function.value) in self.builtins_modules
        )
        if is_getattr and len(call.args) > 1:
            return call.args[0], call.args[1]
        if (
            isinstance(function, ast.Attribute)
            and function.attr == '__getattribute__'
            and len(call.args) == 1
        ):
            return function.value, call.args[0]
        return None

    def fetches_a_handler(self, *, call: ast.Call, parent: ast.AST) -> bool:
        """Say whether a call is ``getattr`` with a computed name that may fetch an input handler.

        Returns:
            True when a name it may be is a handler's, or when no name can be read and the
            attribute fetched is called (at once, through ``.__call__``, or kept in a name its
            function calls) on an owner that is not a module (``_is_a_module``).

        """
        fetched = self.fetch_parts(call=call)
        if fetched is None or isinstance(fetched[1], ast.Constant):
            return False
        owner, name = fetched
        names = self.values(node=name, depth=0)
        if any(_may_be_an_input_handler(name) for name in names):
            return True
        if all(isinstance(name, str) or _is_a_known_shape(name) for name in names):
            return False
        called = self._called_at_once(call=call, parent=parent) or self._kept_and_called(
            parent=parent
        )
        return called and not self._is_a_module(owner=owner)

    def _called_at_once(self, *, call: ast.Call, parent: ast.AST) -> bool:
        """Say whether a fetched attribute is called where it is fetched.

        ``getattr(scene, name)(event)``, and ``getattr(scene, name).__call__(event)``.

        Returns:
            True for either call.

        """
        if isinstance(parent, ast.Call) and parent.func is call:
            return True
        grandparent = self.parents.get(parent)
        return (
            isinstance(parent, ast.Attribute)
            and parent.attr == '__call__'
            and isinstance(grandparent, ast.Call)
            and grandparent.func is parent
        )

    def _is_a_module(self, *, owner: ast.expr) -> bool:
        """Say whether an owner is a module: a chain of attributes from an imported module.

        ``signal``, ``pytest.mark`` and ``importlib.import_module(...)`` are; a call on a module
        (``factories.make_scene()``) hands back what may be a scene, so it is not.

        Returns:
            True for a module, or an attribute of one.

        """
        while isinstance(owner, ast.Attribute):
            owner = owner.value
        if isinstance(owner, ast.Call):
            return _dotted_name(owner.func) in self.module_importers
        return isinstance(owner, ast.Name) and owner.id in self.imported_modules

    def _kept_and_called(self, *, parent: ast.AST) -> bool:
        """Say whether a fetched attribute is kept in a name its function (or module) calls.

        ``handler = getattr(sprite, name)`` (annotated, or ``(handler := getattr(...))``)
        followed by ``handler(event)`` in the same function.

        Returns:
            True for an assignment to one name that is called in the same scope.

        """
        if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
            target: ast.expr = parent.targets[0]
        elif isinstance(parent, ast.AnnAssign | ast.NamedExpr):
            target = parent.target
        else:
            return False
        if not isinstance(target, ast.Name):
            return False
        kept_as = target.id
        scope = next(
            (
                scope
                for scope in self._scopes_around(node=parent)
                if isinstance(scope, FUNCTION_DEFINITIONS | ast.Module)
            ),
            self.tree,
        )
        return any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == kept_as
            for node in _walk_own_scope(scope)
        )

    def values(self, *, node: ast.AST, depth: int) -> tuple[object, ...]:
        """Return every value an expression may hold, as far as the source shows.

        Returns:
            The values: constants, ``SequenceValue``, ``MappingValue``, ``StringShape`` or
            ``UNKNOWN``.

        """
        if depth > MAXIMUM_RESOLVING_DEPTH:
            return (UNKNOWN,)
        written_out = self._written_out_values(node=node, depth=depth + 1)
        if written_out is not None:
            return written_out
        return self._followed_values(node=node, depth=depth + 1)

    def _written_out_values(self, *, node: ast.AST, depth: int) -> tuple[object, ...] | None:
        """Return the values of a constant, a tuple, list, set or dict written out, an f-string.

        Returns:
            The values, or None for any other expression.

        """
        if isinstance(node, ast.Constant):
            return (node.value,)
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            if any(isinstance(element, ast.Starred) for element in node.elts):
                return (UNKNOWN,)
            return (
                SequenceValue(
                    items=tuple(self.values(node=element, depth=depth) for element in node.elts)
                ),
            )
        if isinstance(node, ast.Dict):
            return self._mapping_values(node=node, depth=depth)
        if isinstance(node, ast.JoinedStr):
            return self._joined(parts=node.values, depth=depth)
        return None

    def _mapping_values(self, *, node: ast.Dict, depth: int) -> tuple[object, ...]:
        """Return the value of a dict written out: its keys' and its values' values.

        Returns:
            The dict's value, or ``UNKNOWN`` when it unpacks another (``**other``).

        """
        keys = [key for key in node.keys if key is not None]
        if len(keys) < len(node.keys):
            return (UNKNOWN,)
        return (
            MappingValue(
                keys=tuple(value for key in keys for value in self.values(node=key, depth=depth)),
                values=tuple(
                    value for item in node.values for value in self.values(node=item, depth=depth)
                ),
            ),
        )

    def _followed_values(self, *, node: ast.AST, depth: int) -> tuple[object, ...]:
        """Return the values of a concatenation, a call, a name, a class attribute or an index.

        Returns:
            The values, or ``UNKNOWN`` for any other expression.

        """
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return _concatenated(
                left=self.values(node=node.left, depth=depth),
                right=self.values(node=node.right, depth=depth),
            )
        if isinstance(node, ast.Call):
            return self._call_values(call=node, depth=depth)
        if isinstance(node, ast.Name):
            return self._name_values(node=node, depth=depth)
        if isinstance(node, ast.Attribute):
            return self._class_attribute_values(node=node, depth=depth)
        if isinstance(node, ast.Subscript):
            return tuple(
                item
                for container in self.values(node=node.value, depth=depth)
                for item in _subscripted(container=container, index=node.slice)
            )
        return (UNKNOWN,)

    def _joined(self, *, parts: list[ast.expr], depth: int) -> tuple[object, ...]:
        """Return what an f-string's parts make: each string, or its known shape.

        Returns:
            The strings or shapes.

        """
        made: tuple[object, ...] = ('',)
        for part in parts:
            if isinstance(part, ast.FormattedValue) and (
                part.format_spec is not None or part.conversion not in {-1, ord('s')}
            ):
                part_values: tuple[object, ...] = (UNKNOWN,)
            else:
                part_values = self.values(
                    node=part.value if isinstance(part, ast.FormattedValue) else part, depth=depth
                )
            made = _concatenated(left=made, right=part_values)
        return made

    def _call_values(self, *, call: ast.Call, depth: int) -> tuple[object, ...]:
        """Return what a call may hand back: ``pytest.param``'s values, a dict's views, ...

        Returns:
            The values, or ``UNKNOWN`` for any other call.

        """
        function = call.func
        if isinstance(function, ast.Attribute) and function.attr == 'param':
            return self._parametrize_case_values(call=call, depth=depth)
        if isinstance(function, ast.Attribute) and not call.args:
            views = {'items': _items_of, 'keys': _keys_of, 'values': _values_of}
            view = views.get(function.attr)
            if view is not None:
                return tuple(
                    view(container) for container in self.values(node=function.value, depth=depth)
                )
        if (
            isinstance(function, ast.Name)
            and function.id in PASSING_THROUGH_CALLS
            and len(call.args) == 1
        ):
            return self.values(node=call.args[0], depth=depth)
        if isinstance(function, ast.Name) and function.id in {'zip', 'enumerate'}:
            return self._zipped(call=call, depth=depth)
        if call.keywords:
            return (RecordValue(call_identity=id(call)),)
        return (UNKNOWN,)

    def _parametrize_case_values(self, *, call: ast.Call, depth: int) -> tuple[object, ...]:
        """Return a ``pytest.param``'s value: its one argument, or the tuple of its arguments.

        Returns:
            The values.

        """
        if len(call.args) == 1:
            return self.values(node=call.args[0], depth=depth)
        return (
            SequenceValue(
                items=tuple(self.values(node=argument, depth=depth) for argument in call.args)
            ),
        )

    def _zipped(self, *, call: ast.Call, depth: int) -> tuple[object, ...]:
        """Return what ``zip(...)`` or ``enumerate(...)`` iterates: tuples of their items.

        Returns:
            One sequence of tuples, each position holding what its argument iterates (an
            enumerate's count is unknown).

        """
        if any(isinstance(argument, ast.Starred) for argument in call.args):
            return (UNKNOWN,)
        positions = [
            tuple(
                item
                for iterated in self.values(node=argument, depth=depth)
                for item in _iterated(iterated)
            )
            for argument in call.args
        ]
        if isinstance(call.func, ast.Name) and call.func.id == 'enumerate':
            positions = [(UNKNOWN,), *positions[:1]]
        one_tuple = SequenceValue(items=tuple(positions))
        return (SequenceValue(items=((one_tuple,),)),)

    def _name_values(self, *, node: ast.Name, depth: int) -> tuple[object, ...]:
        """Return what a name may hold where it is read, from the scopes around it outward.

        Returns:
            Every value the nearest scope that binds the name gives it.

        """
        for scope in self._scopes_around(node=node):
            found = self._bindings(scope=scope, name=node.id, depth=depth)
            if found is not None:
                return found
        return (UNKNOWN,)

    def _scopes_around(self, *, node: ast.AST) -> list[ast.AST]:
        """Return the comprehensions and functions around a node, innermost first, then the module.

        Returns:
            The scopes a name read at the node is looked up in.

        """
        scopes: list[ast.AST] = []
        current = self.parents.get(node)
        while current is not None:
            if isinstance(current, COMPREHENSIONS | FUNCTION_DEFINITIONS | ast.Lambda):
                scopes.append(current)
            current = self.parents.get(current)
        scopes.append(self.tree)
        return scopes

    def _bindings(self, *, scope: ast.AST, name: str, depth: int) -> tuple[object, ...] | None:
        """Return every value a scope binds a name to, or None when the scope does not bind it.

        Returns:
            The values, or None.

        """
        if isinstance(scope, ast.Lambda):
            parameters = {argument.arg for argument in _parameters_of(scope)}
            return (UNKNOWN,) if name in parameters else None
        if isinstance(scope, COMPREHENSIONS):
            found = [
                value
                for generator in scope.generators
                for value in self._target_values(
                    target=generator.target, name=name, source=generator.iter, depth=depth
                )
            ]
            return tuple(found) if found else None
        found: list[object] = []
        bound = isinstance(scope, FUNCTION_DEFINITIONS) and name in {
            argument.arg for argument in _parameters_of(scope)
        }
        if bound and isinstance(scope, FUNCTION_DEFINITIONS):
            found.extend(self._parameter_values(function=scope, name=name, depth=depth))
        for node in _walk_own_scope(scope):
            bound_here = self._node_binding(node=node, name=name, depth=depth)
            if bound_here is not None:
                bound = True
                found.extend(bound_here)
        return tuple(found) if bound else None

    def _node_binding(self, *, node: ast.AST, name: str, depth: int) -> list[object] | None:
        """Return what one statement binds a name to, or None when it does not bind it.

        Returns:
            The values, or None.

        """
        if isinstance(node, ast.ImportFrom):
            return next(
                (
                    list(self._imported_values(module=node, name=alias.name, depth=depth))
                    for alias in node.names
                    if (alias.asname or alias.name) == name
                ),
                None,
            )
        found: list[object] | None = None
        for target, source, iterated in _binding_sites(node):
            if not _binds(target=target, name=name):
                continue
            found = found or []
            if source is None:
                found.append(UNKNOWN)
            elif iterated:
                found.extend(
                    self._target_values(target=target, name=name, source=source, depth=depth)
                )
            else:
                found.extend(self._unpacked(target=target, name=name, source=source, depth=depth))
        return found

    def _imported_values(
        self, *, module: ast.ImportFrom, name: str, depth: int
    ) -> tuple[object, ...]:
        """Return what a name imported from a module of the repository is bound to there.

        Only an absolute import of a module whose file is in the repository (``tests.*``,
        ``glitchygames.*`` under ``src/``) is followed; the module is read, not imported.

        Returns:
            The values, or ``UNKNOWN``.

        """
        if module.level or module.module is None:
            return (UNKNOWN,)
        parts = module.module.split('.')
        candidates = [
            root.joinpath(*parts).with_suffix('.py')
            for root in (PROJECT_ROOT, PROJECT_ROOT / 'src')
        ] + [root.joinpath(*parts, '__init__.py') for root in (PROJECT_ROOT, PROJECT_ROOT / 'src')]
        found = next((candidate for candidate in candidates if candidate.is_file()), None)
        if found is None:
            return (UNKNOWN,)
        if found not in self.imported:
            self.imported[found] = ComputedNames(tree=ast.parse(found.read_text(encoding='utf-8')))
        return self.imported[found].module_values(name=name, depth=depth)

    def module_values(self, *, name: str, depth: int) -> tuple[object, ...]:
        """Return what the module binds a name to at its top level.

        Returns:
            The values, or ``UNKNOWN`` when the module does not bind it.

        """
        return self._bindings(scope=self.tree, name=name, depth=depth) or (UNKNOWN,)

    def _target_values(
        self, *, target: ast.expr, name: str, source: ast.expr, depth: int
    ) -> list[object]:
        """Return what a loop's target gives a name, for each item of what it iterates.

        Returns:
            The values, empty when the target does not bind the name.

        """
        if not _binds(target=target, name=name):
            return []
        items = [
            item
            for iterated in self.values(node=source, depth=depth)
            for item in _iterated(iterated)
        ]
        return [value for item in items for value in _unpack(target=target, name=name, value=item)]

    def _unpacked(
        self, *, target: ast.expr, name: str, source: ast.expr, depth: int
    ) -> list[object]:
        """Return what an assignment gives a name: the value, or its item where unpacked.

        Returns:
            The values.

        """
        return [
            value
            for assigned in self.values(node=source, depth=depth)
            for value in _unpack(target=target, name=name, value=assigned)
        ]

    def _parameter_values(
        self, *, function: ast.FunctionDef | ast.AsyncFunctionDef, name: str, depth: int
    ) -> tuple[object, ...]:
        """Return what a parameter may hold: its parametrize values, or what each call hands it.

        Returns:
            The values; ``UNKNOWN`` for a parameter nothing in the module gives a value (a
            fixture's).

        """
        key = (id(function), name)
        if key in self.following:
            return (UNKNOWN,)
        self.following.add(key)
        try:
            parametrized = self._parametrized_values(function=function, name=name, depth=depth)
            if parametrized is not None:
                return parametrized
            return self._argument_values(function=function, name=name, depth=depth)
        finally:
            self.following.discard(key)

    def _parametrized_values(
        self, *, function: ast.FunctionDef | ast.AsyncFunctionDef, name: str, depth: int
    ) -> tuple[object, ...] | None:
        """Return a parameter's ``pytest.mark.parametrize`` values, on its function or classes.

        Returns:
            The values, or None when no parametrize mark names the parameter.

        """
        decorated: list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef] = [function]
        current = self.parents.get(function)
        while current is not None:
            if isinstance(current, ast.ClassDef):
                decorated.append(current)
            current = self.parents.get(current)
        for owner in decorated:
            for decorator in owner.decorator_list:
                if not (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == 'parametrize'
                    and len(decorator.args) > 1
                ):
                    continue
                names = _parametrized_names(decorator.args[0])
                if name not in names:
                    continue
                position = names.index(name)
                return tuple(
                    value
                    for argument_values in self.values(node=decorator.args[1], depth=depth)
                    for case in _iterated(argument_values)
                    for value in (
                        (case,)
                        if len(names) == 1
                        else _item_at(value=case, position=position, count=len(names))
                    )
                )
        return None

    def _argument_values(
        self, *, function: ast.FunctionDef | ast.AsyncFunctionDef, name: str, depth: int
    ) -> tuple[object, ...]:
        """Return what every call of a helper in the module hands a parameter (or its default).

        Returns:
            The values, ``UNKNOWN`` among them for a call whose argument cannot be matched, and
            alone when nothing in the module calls the function.

        """
        positional = [*function.args.posonlyargs, *function.args.args]
        names = [argument.arg for argument in positional]
        owning_class = self.parents.get(function)
        decorators = {_dotted_name(decorator) for decorator in function.decorator_list}
        # self or cls comes first and is not passed, except to a staticmethod, and to a method
        # reached through its class (``Class.helper(self, ...)``), which is handed self
        is_a_method = (
            isinstance(owning_class, ast.ClassDef)
            and bool(names)
            and 'staticmethod' not in decorators
        )
        class_name = owning_class.name if isinstance(owning_class, ast.ClassDef) else None
        is_a_class_method = 'classmethod' in decorators
        default = _default_of(function=function, name=name)
        found: list[object] = []
        for call in ast.walk(self.tree):
            if not isinstance(call, ast.Call):
                continue
            through_an_attribute = (
                isinstance(call.func, ast.Attribute) and call.func.attr == function.name
            )
            if not (
                through_an_attribute
                or (isinstance(call.func, ast.Name) and call.func.id == function.name)
            ):
                continue
            keyword = next((keyword for keyword in call.keywords if keyword.arg == name), None)
            through_the_class = (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == class_name
            )
            offset = (
                1
                if is_a_method
                and through_an_attribute
                and (is_a_class_method or not through_the_class)
                else 0
            )
            position = names.index(name) - offset if name in names else -1
            if keyword is not None:
                found.extend(self.values(node=keyword.value, depth=depth))
            elif any(isinstance(argument, ast.Starred) for argument in call.args) or any(
                keyword.arg is None for keyword in call.keywords
            ):
                found.append(UNKNOWN)
            elif 0 <= position < len(call.args):
                found.extend(self.values(node=call.args[position], depth=depth))
            elif default is not None:
                found.extend(self.values(node=default, depth=depth))
            else:
                found.append(UNKNOWN)
        return tuple(found) or (UNKNOWN,)

    def _class_attribute_values(self, *, node: ast.Attribute, depth: int) -> tuple[object, ...]:
        """Return what ``self.NAME``, ``cls.NAME`` or ``Class.NAME`` is set to in the class body.

        Returns:
            The values, or ``UNKNOWN`` when the class is not in the module or does not set it.

        """
        owner = node.value
        class_definition: ast.ClassDef | None = None
        if isinstance(owner, ast.Name) and owner.id in {'self', 'cls'}:
            current = self.parents.get(node)
            while current is not None and not isinstance(current, ast.ClassDef):
                current = self.parents.get(current)
            class_definition = current if isinstance(current, ast.ClassDef) else None
        elif isinstance(owner, ast.Name):
            class_definition = next(
                (
                    candidate
                    for candidate in ast.walk(self.tree)
                    if isinstance(candidate, ast.ClassDef) and candidate.name == owner.id
                ),
                None,
            )
        if class_definition is not None:
            return self._bindings(scope=class_definition, name=node.attr, depth=depth) or (UNKNOWN,)
        if isinstance(owner, ast.Name) and owner.id in {'self', 'cls'}:
            return (UNKNOWN,)
        return tuple(
            value
            for record in self.values(node=owner, depth=depth)
            for value in self._field_values(record=record, field=node.attr, depth=depth)
        )

    def _field_values(self, *, record: object, field: str, depth: int) -> tuple[object, ...]:
        """Return a field of a record the owner traces to: that call's keyword of its name.

        ``run.missing_handler``, where ``run`` is ``StandInRun(missing_handler=...)`` (through
        assignments, loops, ``zip``, parametrize values and helpers' arguments).

        Returns:
            The keyword's values; ``UNKNOWN`` for anything but such a record, or a record
            built without that keyword.

        """
        if not isinstance(record, RecordValue):
            return (UNKNOWN,)
        keyword = next(
            (
                keyword
                for keyword in self.records[record.call_identity].keywords
                if keyword.arg == field
            ),
            None,
        )
        return (UNKNOWN,) if keyword is None else self.values(node=keyword.value, depth=depth)


def _dotted_name(node: ast.AST) -> str:
    """Return a name or attribute chain as written (``importlib.import_module``).

    Returns:
        The dotted name, or an empty string for anything else.

    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        owner = _dotted_name(node.value)
        return f'{owner}.{node.attr}' if owner else ''
    return ''


def _walk_own_scope(scope: ast.AST) -> list[ast.AST]:
    """Return every node in a scope's body that is not inside a scope of its own.

    Returns:
        The nodes, the body's statements first.

    """
    found: list[ast.AST] = []
    pending = list(ast.iter_child_nodes(scope))
    while pending:
        node = pending.pop()
        found.append(node)
        if not isinstance(node, SCOPES):
            pending.extend(ast.iter_child_nodes(node))
    return found


def _binding_sites(node: ast.AST) -> list[tuple[ast.expr, ast.expr | None, bool]]:
    """Return what a statement binds: each target, what it is bound from, and whether iterated.

    An assignment binds its targets from its value, a ``for`` loop its target from each item of
    what it iterates; an augmented assignment, a ``with``'s ``as`` and an import bind from
    nothing the scan reads (None).

    Returns:
        (target, source or None, whether the target takes each item of the source).

    """
    sites: list[tuple[ast.expr, ast.expr | None, bool]] = []
    if isinstance(node, ast.Assign):
        sites = [(target, node.value, False) for target in node.targets]
    elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
        sites = [(node.target, node.value, False)]
    elif isinstance(node, ast.AugAssign):
        sites = [(node.target, None, False)]
    elif isinstance(node, ast.For | ast.AsyncFor):
        sites = [(node.target, node.iter, True)]
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        sites = [(node.optional_vars, None, False)]
    elif isinstance(node, ast.Import | ast.ImportFrom):
        sites = [
            (ast.Name(id=alias.asname or alias.name.split('.')[0]), None, False)
            for alias in node.names
        ]
    return sites


def _parameters_of(function: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> list[ast.arg]:
    """Return every parameter of a function.

    Returns:
        The parameters, ``*args`` and ``**kwargs`` included.

    """
    arguments = function.args
    return [
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        *([arguments.vararg] if arguments.vararg else []),
        *([arguments.kwarg] if arguments.kwarg else []),
    ]


def _default_of(*, function: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> ast.expr | None:
    """Return a parameter's default, or None when it has none.

    Returns:
        The default's expression, or None.

    """
    arguments = function.args
    positional = [*arguments.posonlyargs, *arguments.args]
    defaults = dict(
        zip(
            [argument.arg for argument in positional[len(positional) - len(arguments.defaults) :]],
            arguments.defaults,
            strict=True,
        )
    )
    defaults.update({
        argument.arg: default
        for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)
        if default is not None
    })
    return defaults.get(name)


def _binds(*, target: ast.AST, name: str) -> bool:
    """Say whether an assignment's or a loop's target binds a name.

    Returns:
        True when the name is the target or one of the names it unpacks into.

    """
    if isinstance(target, ast.Name):
        return target.id == name
    if isinstance(target, ast.Starred):
        return _binds(target=target.value, name=name)
    if isinstance(target, ast.Tuple | ast.List):
        return any(_binds(target=element, name=name) for element in target.elts)
    return False


def _unpack(*, target: ast.AST, name: str, value: object) -> list[object]:
    """Return what a target gives a name from one value: the value, or its item where unpacked.

    Returns:
        The values; ``UNKNOWN`` where the value cannot be unpacked as the target is.

    """
    if isinstance(target, ast.Name):
        return [value] if target.id == name else []
    if isinstance(target, ast.Tuple | ast.List):
        if any(isinstance(element, ast.Starred) for element in target.elts):
            return [UNKNOWN]
        for position, element in enumerate(target.elts):
            if _binds(target=element, name=name):
                return [
                    found
                    for item in _item_at(value=value, position=position, count=len(target.elts))
                    for found in _unpack(target=element, name=name, value=item)
                ]
    return [UNKNOWN]


def _item_at(*, value: object, position: int, count: int) -> tuple[object, ...]:
    """Return a sequence's item at a position, when it has the count of items unpacked.

    Returns:
        The item's values, or ``UNKNOWN``.

    """
    if isinstance(value, SequenceValue) and len(value.items) == count:
        return value.items[position]
    return (UNKNOWN,)


def _iterated(value: object) -> tuple[object, ...]:
    """Return every item iterating a value gives: a sequence's items, a dict's keys.

    Returns:
        The items' values, or ``UNKNOWN``.

    """
    if isinstance(value, SequenceValue):
        return tuple(item for values in value.items for item in values)
    if isinstance(value, MappingValue):
        return value.keys
    return (UNKNOWN,)


def _items_of(value: object) -> object:
    """Return ``.items()`` of a dict: one sequence of (key, value) pairs.

    Returns:
        The pairs, or ``UNKNOWN`` for anything but a dict.

    """
    if isinstance(value, MappingValue):
        return SequenceValue(
            items=(
                tuple(
                    SequenceValue(items=((key,), (item,)))
                    for key in value.keys
                    for item in value.values
                ),
            )
        )
    return UNKNOWN


def _keys_of(value: object) -> object:
    """Return ``.keys()`` of a dict, as a sequence.

    Returns:
        The keys, or ``UNKNOWN`` for anything but a dict.

    """
    return SequenceValue(items=(value.keys,)) if isinstance(value, MappingValue) else UNKNOWN


def _values_of(value: object) -> object:
    """Return ``.values()`` of a dict, as a sequence.

    Returns:
        The values, or ``UNKNOWN`` for anything but a dict.

    """
    return SequenceValue(items=(value.values,)) if isinstance(value, MappingValue) else UNKNOWN


def _subscripted(*, container: object, index: ast.expr) -> tuple[object, ...]:
    """Return what indexing a container may give: a dict's values, a sequence's item.

    Returns:
        The values, or ``UNKNOWN``.

    """
    if isinstance(container, MappingValue):
        return container.values
    if isinstance(container, SequenceValue):
        if (
            isinstance(index, ast.Constant)
            and isinstance(index.value, int)
            and -len(container.items) <= index.value < len(container.items)
        ):
            return container.items[index.value]
        return _iterated(container)
    return (UNKNOWN,)


def _parametrized_names(argument_names: ast.expr) -> list[str]:
    """Return the parameter names a parametrize mark gives values to.

    Returns:
        The names, in order; empty when they are not written out.

    """
    if isinstance(argument_names, ast.Constant) and isinstance(argument_names.value, str):
        return [name.strip() for name in argument_names.value.split(',') if name.strip()]
    if isinstance(argument_names, ast.Tuple | ast.List):
        return [
            element.value
            for element in argument_names.elts
            if isinstance(element, ast.Constant) and isinstance(element.value, str)
        ]
    return []


def _shape_of(value: object) -> tuple[str, str, bool]:
    """Return a value's known start and end as a string, and whether it is spelled out whole.

    Returns:
        (prefix, suffix, whole).

    """
    if isinstance(value, str):
        return value, value, True
    if isinstance(value, StringShape):
        return value.prefix, value.suffix, False
    return '', '', False


def _concatenated(*, left: tuple[object, ...], right: tuple[object, ...]) -> tuple[object, ...]:
    """Return what joining a string from the left values and one from the right may make.

    Spelled out when both are, while there are few enough; else the known start and end.

    Returns:
        The strings or shapes.

    """
    if (
        all(isinstance(value, str) for value in (*left, *right))
        and len(left) * len(right) <= MAXIMUM_SPELLED_STRINGS
    ):
        return tuple(f'{first}{second}' for first in left for second in right)
    made: list[object] = []
    for first in left:
        first_prefix, first_suffix, first_whole = _shape_of(first)
        for second in right:
            second_prefix, second_suffix, second_whole = _shape_of(second)
            made.append(
                StringShape(
                    prefix=first_prefix + second_prefix if first_whole else first_prefix,
                    suffix=first_suffix + second_suffix if second_whole else second_suffix,
                )
            )
    return tuple(dict.fromkeys(made)) if len(made) <= MAXIMUM_SPELLED_STRINGS else (UNKNOWN,)


def _is_a_known_shape(value: object) -> bool:
    """Say whether a value is a string shape with any known start or end.

    Returns:
        True for such a shape; a shape known nowhere is as good as unknown.

    """
    return isinstance(value, StringShape) and bool(value.prefix or value.suffix)


def _may_be_an_input_handler(value: object) -> bool:
    """Say whether a value may be an input handler's name.

    A string is when INPUT_HANDLER matches it; a string shape when its known start fits the
    start of a handler's name (``INPUT_HANDLER_HEADS``) and its known end fits ``_event``.

    Returns:
        True for a handler's name, or a shape one may have.

    """
    if isinstance(value, str):
        return INPUT_HANDLER.fullmatch(value) is not None
    if not _is_a_known_shape(value) or not isinstance(value, StringShape):
        return False
    fits_the_start = any(
        head.startswith(value.prefix) or value.prefix.startswith(head)
        for head in INPUT_HANDLER_HEADS
    )
    fits_the_end = INPUT_HANDLER_SUFFIX.endswith(value.suffix) or value.suffix.endswith(
        INPUT_HANDLER_SUFFIX
    )
    return fits_the_start and fits_the_end


def _handler_calls_by_test() -> dict[tuple[str, str], list[int]]:
    """Return every scanned file's input handler uses, by (file, where).

    Returns:
        (file from the repository root, where) -> the lines of its uses.

    """
    found: dict[tuple[str, str], list[int]] = {}
    # The repository modules the files import constants from are read once for the whole scan
    imported: dict[Path, ComputedNames] = {}
    for path in files_under_the_test_trees(project_root=PROJECT_ROOT):
        name = path.relative_to(PROJECT_ROOT).as_posix()
        for where, line in handler_calls(
            source=path.read_text(encoding='utf-8'), imported=imported
        ):
            found.setdefault((name, where), []).append(line)
    return found


@pytest.fixture(scope='module')
def handler_calls_found() -> dict[tuple[str, str], list[int]]:
    """Scan the test trees for handler uses once, for both tests that read the scan.

    Returns:
        (file from the repository root, where) -> the lines of its uses.

    """
    return _handler_calls_by_test()


def _handler_uses_by_file(*, found: dict[tuple[str, str], list[int]]) -> dict[str, int]:
    """Total the uses of each file.

    Returns:
        File -> how many handler uses it has.

    """
    totals: dict[str, int] = {}
    for (name, _where), lines in found.items():
        totals[name] = totals.get(name, 0) + len(lines)
    return totals


def _unlisted_and_grown_handler_calls(
    *,
    found: dict[tuple[str, str], list[int]],
    allowed_by_test: dict[tuple[str, str], tuple[int, str]],
    allowed_by_file: dict[str, tuple[int, str]],
) -> tuple[dict[object, object], dict[object, object]]:
    """Find the handler uses no entry covers, and those past their entry's count.

    A file with a per-file entry is held to its total; any other file, to its per-test entries.

    Returns:
        (the uses nothing lists, the uses beyond what an entry allows).

    """
    totals = _handler_uses_by_file(found=found)
    unlisted: dict[object, object] = {}
    grown: dict[object, object] = {}
    for name, total in totals.items():
        if name in allowed_by_file and total > allowed_by_file[name][0]:
            grown[name] = (allowed_by_file[name][0], total)
    for key, lines in found.items():
        if key[0] in allowed_by_file:
            continue
        if key not in allowed_by_test:
            unlisted[key] = lines
        elif len(lines) > allowed_by_test[key][0]:
            grown[key] = lines
    return unlisted, grown


def _stale_handler_entries(
    *,
    found: dict[tuple[str, str], list[int]],
    allowed_by_test: dict[tuple[str, str], tuple[int, str]],
    allowed_by_file: dict[str, tuple[int, str]],
) -> dict[object, object]:
    """Find the entries naming more uses than their file or test makes.

    Returns:
        Entry -> (allowed, now).

    """
    totals = _handler_uses_by_file(found=found)
    stale: dict[object, object] = {
        name: (allowed, totals.get(name, 0))
        for name, (allowed, _reason) in allowed_by_file.items()
        if totals.get(name, 0) < allowed
    }
    stale.update({
        key: (allowed, len(found.get(key, [])))
        for key, (allowed, _reason) in allowed_by_test.items()
        if len(found.get(key, [])) < allowed
    })
    return stale


def test_no_test_calls_an_input_handler_itself(handler_calls_found):
    """Only the listed tests and files call an input handler, each no more than listed."""
    unlisted, grown = _unlisted_and_grown_handler_calls(
        found=handler_calls_found,
        allowed_by_test=ALLOWED_HANDLER_CALLS,
        allowed_by_file=ALLOWED_HANDLER_CALLS_BY_FILE,
    )

    message = (
        'post the input to the running game, scene or widget with '
        "glitchygames.recording.post_input_event and run the engine's frame (Bitmappy: "
        'running_editor_support.py), never call an input handler by hand'
    )
    assert unlisted == {}, f'{message}: {unlisted}'
    assert grown == {}, f'{message} (more calls than the entry allows): {grown}'


def test_the_allowed_handler_calls_only_shrink(handler_calls_found):
    """An entry naming more calls than its test or file makes is lowered, or removed at none."""
    stale = _stale_handler_entries(
        found=handler_calls_found,
        allowed_by_test=ALLOWED_HANDLER_CALLS,
        allowed_by_file=ALLOWED_HANDLER_CALLS_BY_FILE,
    )

    assert stale == {}, f'lower (or remove) these entries, (allowed, now): {stale}'


def test_a_planted_handler_call_in_an_unlisted_file_fails_the_guard():
    """A new hand call in a file with no entry is reported."""
    found = {('tests/test_new.py', 'test_press'): [3]}

    unlisted, grown = _unlisted_and_grown_handler_calls(
        found=found, allowed_by_test={}, allowed_by_file={'tests/test_old.py': (1, TO_MOVE)}
    )

    assert unlisted == {('tests/test_new.py', 'test_press'): [3]}
    assert grown == {}


def test_a_planted_extra_handler_call_in_a_listed_file_fails_the_guard():
    """A hand call beyond a file's (or test's) allowed count is reported."""
    found = {('tests/test_old.py', 'test_a'): [3, 9], ('tests/test_old.py', 'test_b'): [20]}

    unlisted, grown = _unlisted_and_grown_handler_calls(
        found=found, allowed_by_test={}, allowed_by_file={'tests/test_old.py': (2, TO_MOVE)}
    )
    assert unlisted == {}
    assert grown == {'tests/test_old.py': (2, 3)}

    unlisted, grown = _unlisted_and_grown_handler_calls(
        found={('tests/test_x.py', 'test_a'): [3, 9]},
        allowed_by_test={('tests/test_x.py', 'test_a'): (1, TO_MOVE)},
        allowed_by_file={},
    )
    assert unlisted == {}
    assert grown == {('tests/test_x.py', 'test_a'): [3, 9]}


def test_a_stale_handler_entry_is_reported():
    """An entry allowing more than the file or test now makes is reported, one at none too."""
    stale = _stale_handler_entries(
        found={('tests/test_old.py', 'test_a'): [3]},
        allowed_by_test={('tests/test_x.py', 'test_a'): (1, TO_MOVE)},
        allowed_by_file={'tests/test_old.py': (2, TO_MOVE)},
    )

    assert stale == {'tests/test_old.py': (2, 1), ('tests/test_x.py', 'test_a'): (1, 0)}


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        (
            'def test_press(scene, event):\n    scene.on_key_down_event(event)\n',
            [('test_press', 2)],
        ),
        (
            (
                'class TestA:\n    def test_b(self, sprite, e):\n'
                '        sprite.on_left_mouse_button_down_event(e)\n'
            ),
            [('TestA.test_b', 3)],
        ),
        ('def helper(scene):\n    press = scene.on_mouse_motion_event\n', [('helper', 2)]),
        (
            'def helper(scene, e):\n    getattr(scene, "on_controller_button_up_event")(e)\n',
            [('helper', 2)],
        ),
        ('def test_drop(scene, e):\n    scene.on_drop_file_event(e)\n', [('test_drop', 2)]),
        ('def test_joy(scene, e):\n    scene.on_joy_hat_motion_event(e)\n', [('test_joy', 2)]),
        ('def test_menu(scene, e):\n    scene.on_menu_item_event(e)\n', []),
        ('def test_load(canvas, path):\n    canvas.on_load_file_event(path)\n', []),
        ('class Sprite:\n    def on_key_down_event(self, event):\n        pass\n', []),
        ('def test_a(sprite):\n    sprite.on_key_down_event.assert_called_once()\n', []),
        ('def test_a(sprite):\n    assert callable(sprite.on_key_down_event)\n', []),
        ('def setup(scene, handler):\n    scene.on_key_down_event = handler\n', []),
        ('def test_a(scene, e):\n    scene.on_key_down_event.__call__(e)\n', [('test_a', 2)]),
        (
            'def test_a(scene, e):\n    type(scene).on_key_up_event.__func__(scene, e)\n',
            [('test_a', 2)],
        ),
        ('def test_a(sprite):\n    assert sprite.on_key_down_event.call_count == 1\n', []),
        ("def test_a(mock):\n    getattr(mock, 'on_key_down_event').assert_called_once()\n", []),
        (
            (
                'def test_a(scene, e):\n'
                '    fetch = getattr\n'
                "    fetch(scene, 'on_key_down_event')(e)\n"
            ),
            [('test_a', 3)],
        ),
        (
            (
                'import builtins\n\n\ndef test_a(scene, e):\n'
                "    builtins.getattr(scene, 'on_key_up_event')(e)\n"
            ),
            [('test_a', 5)],
        ),
        (
            "def test_a(scene, e):\n    scene.__getattribute__('on_mouse_motion_event')(e)\n",
            [('test_a', 2)],
        ),
    ],
    ids=[
        'a-call',
        'a-call-in-a-method',
        'a-bound-method-kept',
        'getattr',
        'a-drop',
        'a-joystick-hat',
        'a-scene-callback',
        'a-load',
        'a-definition',
        'a-mocks-record',
        'callable',
        'an-assignment-to-it',
        'dunder-call',
        'dunder-func',
        'a-mocks-call-count',
        'a-mocks-record-by-getattr',
        'a-getattr-alias',
        'builtins-getattr',
        'dunder-getattribute',
    ],
)
def test_the_handler_scan_finds_every_use(source, expected):
    """The guard can fail: each way to hand input to a handler is found, callbacks not."""
    assert handler_calls(source=source) == expected


# Each way a test computes the name it hands getattr, as the test trees write it: a loop over a
# literal, a module constant, a dict, a parametrize value (pytest.param and a class's mark too), an
# unpacked parameter, an f-string or a concatenation, and a helper's argument
@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        pytest.param(
            (
                'def test_a(scene, e):\n'
                "    for name in ('on_key_down_event', 'on_key_up_event'):\n"
                '        getattr(scene, name)(e)\n'
            ),
            [('test_a', 3)],
            id='a-loop-over-a-literal',
        ),
        pytest.param(
            (
                "HANDLERS = ['on_mouse_motion_event']\n\n\n"
                'def test_a(scene, e):\n'
                '    for name in HANDLERS:\n'
                '        getattr(scene, name)(e)\n'
            ),
            [('test_a', 6)],
            id='a-module-constant',
        ),
        pytest.param(
            (
                "PRESS = 'on_key_down_event'\n\n\n"
                'def test_a(scene, e):\n'
                '    getattr(scene, PRESS)(e)\n'
            ),
            [('test_a', 5)],
            id='a-module-string-constant',
        ),
        pytest.param(
            (
                'def test_a(scene, e):\n'
                "    for name, kind in {'on_joy_button_down_event': 1}.items():\n"
                '        getattr(scene, name)(e)\n'
            ),
            [('test_a', 3)],
            id='a-dict-items-loop',
        ),
        pytest.param(
            (
                "HANDLER_BY_KIND = {'key': 'on_key_down_event', 'mouse': 'on_mouse_motion_event'}\n"
                '\n\n'
                'def test_a(scene, e, kind):\n'
                '    getattr(scene, HANDLER_BY_KIND[kind])(e)\n'
            ),
            [('test_a', 5)],
            id='a-dict-lookup',
        ),
        pytest.param(
            (
                'import pytest\n\n\n'
                "@pytest.mark.parametrize('name', ['on_drop_file_event', 'on_drop_text_event'])\n"
                'def test_a(scene, e, name):\n'
                '    getattr(scene, name)(e)\n'
            ),
            [('test_a', 6)],
            id='a-parametrize-value',
        ),
        pytest.param(
            (
                'import pytest\n\n\n'
                '@pytest.mark.parametrize(\n'
                "    ('handler_name', 'event_type'),\n"
                "    [pytest.param('on_controller_button_down_event', 1, id='press')],\n"
                ')\n'
                'class TestA:\n'
                '    def test_b(self, scene, handler_name, event_type):\n'
                '        getattr(scene, handler_name)(event_type)\n'
            ),
            [('TestA.test_b', 10)],
            id='a-class-parametrize-with-pytest-param',
        ),
        pytest.param(
            (
                'import pytest\n\n'
                "MOTIONS = [pytest.param((1, 'on_joy_hat_motion_event', '_hats'), id='hat')]\n\n\n"
                "@pytest.mark.parametrize('motion', MOTIONS)\n"
                'def test_a(proxy, motion):\n'
                '    event_type, handler_name, cache_name = motion\n'
                '    getattr(proxy, handler_name)(event_type)\n'
            ),
            [('test_a', 9)],
            id='an-unpacked-parametrize-value',
        ),
        pytest.param(
            'def test_a(scene, e, kind):\n    getattr(scene, f"on_{kind}_event")(e)\n',
            [('test_a', 2)],
            id='an-f-string-shaped-like-a-handler',
        ),
        pytest.param(
            (
                'def test_a(scene, e):\n'
                "    for kind in ('key_down', 'key_up'):\n"
                '        getattr(scene, f"on_{kind}_event")(e)\n'
            ),
            [('test_a', 3)],
            id='an-f-string-over-a-loop',
        ),
        pytest.param(
            "def test_a(scene, e, kind):\n    getattr(scene, 'on_' + kind + '_event')(e)\n",
            [('test_a', 2)],
            id='a-concatenation-shaped-like-a-handler',
        ),
        pytest.param(
            (
                'def _press(scene, handler_name, e):\n'
                '    getattr(scene, handler_name)(e)\n\n\n'
                'def test_a(scene, e):\n'
                "    _press(scene, 'on_key_down_event', e)\n"
            ),
            [('_press', 2)],
            id='a-helpers-positional-argument',
        ),
        pytest.param(
            (
                'class TestA:\n'
                '    def _press(self, scene, handler_name):\n'
                '        getattr(scene, handler_name)(1)\n\n'
                '    def test_b(self, scene):\n'
                "        self._press(scene, handler_name='on_mouse_wheel_event')\n"
            ),
            [('TestA._press', 3)],
            id='a-methods-keyword-argument',
        ),
        pytest.param(
            (
                'def _press(scene, handler_name):\n'
                '    getattr(scene, handler_name)(1)\n\n\n'
                'def test_a(scene):\n'
                "    _press(scene, 'on_quit_event')\n"
                "    _press(scene, 'on_key_down_event')\n"
            ),
            [('_press', 2)],
            id='a-helper-called-with-a-handler-once',
        ),
        pytest.param(
            (
                'class TestA:\n'
                "    PRESS = 'on_key_down_event'\n\n"
                '    def test_b(self, scene, e):\n'
                '        getattr(scene, self.PRESS)(e)\n'
            ),
            [('TestA.test_b', 5)],
            id='a-class-attribute',
        ),
        pytest.param(
            (
                'from tests.test_tests_post_input_through_the_engine import INPUT_HANDLER_PREFIX\n'
                '\n\n'
                'def test_a(scene, e, kind):\n'
                '    getattr(scene, f"{INPUT_HANDLER_PREFIX}{kind}_event")(e)\n'
            ),
            [('test_a', 5)],
            id='a-constant-imported-from-a-module-of-the-repository',
        ),
        pytest.param(
            'def test_a(scene, e, handler_name):\n    getattr(scene, handler_name)(e)\n',
            [('test_a', 2)],
            id='an-unknown-name-called',
        ),
        pytest.param(
            ('def test_a(sprite, e, name):\n    handler = getattr(sprite, name)\n    handler(e)\n'),
            [('test_a', 2)],
            id='an-unknown-name-kept-and-called',
        ),
        pytest.param(
            (
                'from elsewhere import PRESS\n\n\n'
                'def test_a(scene, e):\n'
                '    getattr(scene, PRESS)(e)\n'
            ),
            [('test_a', 5)],
            id='a-constant-imported-from-outside-the-repository-called',
        ),
        pytest.param(
            (
                'from tests.test_tests_post_input_through_the_engine import TO_MOVE\n\n\n'
                'def test_a(scene, e):\n'
                '    getattr(scene, TO_MOVE)(e)\n'
            ),
            [],
            id='an-imported-constant-that-is-no-handler',
        ),
        pytest.param(
            (
                'def play(engine, run):\n'
                '    getattr(engine, run.missing_handler)()\n\n\n'
                'def test_a(engine):\n'
                "    play(engine, Run(missing_handler='on_first_missing_event'))\n"
            ),
            [],
            id='a-records-field-set-by-keyword-to-no-handler',
        ),
        pytest.param(
            (
                'def play(scene, run):\n'
                '    getattr(scene, run.press)(1)\n\n\n'
                'def test_a(scene):\n'
                "    play(scene, Run(press='on_key_down_event'))\n"
            ),
            [('play', 2)],
            id='a-records-field-set-by-keyword-to-a-handler',
        ),
        pytest.param(
            'import pytest\n\n\ndef test_a(name):\n    getattr(pytest.mark, name)(1)\n',
            [],
            id='an-unknown-name-on-a-modules-attribute',
        ),
        pytest.param(
            (
                'import importlib\n\n\n'
                'def test_a(module_name, name):\n'
                '    getattr(importlib.import_module(module_name), name)()\n'
            ),
            [],
            id='an-unknown-name-on-an-imported-module',
        ),
        pytest.param(
            (
                'def test_a(sprite, e, name):\n'
                '    handler = getattr(sprite, name)\n'
                '    assert handler.__doc__\n'
            ),
            [],
            id='an-unknown-name-kept-and-not-called',
        ),
        pytest.param(
            (
                'def test_a(scene, e):\n'
                "    for name in ('on_quit_event', 'on_app_terminating_event'):\n"
                '        getattr(scene, name)(e)\n'
            ),
            [],
            id='names-that-are-not-input-handlers',
        ),
        pytest.param(
            "def test_a(editor, color):\n    getattr(editor, f'{color}_slider').value = 1\n",
            [],
            id='an-f-string-that-is-no-handler',
        ),
        pytest.param(
            'def test_a(sprite, name):\n    value = getattr(sprite, name)\n',
            [],
            id='an-unknown-name-not-called',
        ),
        pytest.param(
            'import signal\n\n\ndef test_a(name):\n    getattr(signal, name)(1)\n',
            [],
            id='an-unknown-name-on-a-module',
        ),
        pytest.param(
            (
                'def test_a(engine, e):\n'
                "    for name in ('on_key_down_event',):\n"
                '        getattr(engine, name).assert_called_once_with(e)\n'
            ),
            [],
            id='a-mocks-record-by-a-computed-name',
        ),
        pytest.param(
            (
                'def test_a(scene, event, case, mocker):\n'
                "    mocker.Mock(name='player')\n"
                '    getattr(scene, case.name)(event)\n'
            ),
            [('test_a', 3)],
            id='a-field-of-an-untraced-owner-whose-name-another-call-passes',
        ),
        pytest.param(
            (
                'def test_a(engine, other):\n'
                "    Thing(press='on_key_down_event')\n"
                '    value = getattr(engine, other.press)\n'
            ),
            [],
            id='a-keyword-of-an-unrelated-call-gives-no-field',
        ),
        pytest.param(
            (
                'def play(engine, run):\n'
                '    getattr(engine, run.missing_handler)()\n\n\n'
                'def run_all(runs, engines):\n'
                '    for run, engine in zip(runs, engines, strict=True):\n'
                '        play(engine=engine, run=run)\n\n\n'
                'def test_a(engines):\n'
                "    runs = [Run(missing_handler='on_quit_event')]\n"
                '    run_all(runs=runs, engines=engines)\n'
            ),
            [],
            id='a-records-field-traced-through-zip',
        ),
        pytest.param(
            (
                'class TestA:\n'
                '    @staticmethod\n'
                '    def _fire(kind, handler_name, scene):\n'
                '        getattr(scene, handler_name)(kind)\n\n'
                '    def test_b(self, scene):\n'
                "        self._fire('mouse', 'on_mouse_motion_event', scene)\n"
            ),
            [('TestA._fire', 4)],
            id='a-staticmethod-called-through-self',
        ),
        pytest.param(
            (
                'class TestA:\n'
                '    def _fire(self, kind, handler_name):\n'
                '        getattr(self.scene, handler_name)(kind)\n\n'
                '    def test_b(self):\n'
                "        TestA._fire(self, 'mouse', 'on_mouse_motion_event')\n"
            ),
            [('TestA._fire', 3)],
            id='a-method-called-through-its-class',
        ),
        pytest.param(
            ('def test_a(scene, e, name):\n    fetch = getattr\n    fetch(scene, name)(e)\n'),
            [('test_a', 3)],
            id='a-getattr-alias-with-an-unknown-name',
        ),
        pytest.param(
            (
                'from builtins import getattr as fetch\n\n\n'
                'def test_a(scene, e):\n'
                "    for name in ('on_key_down_event',):\n"
                '        fetch(scene, name)(e)\n'
            ),
            [('test_a', 6)],
            id='getattr-imported-from-builtins',
        ),
        pytest.param(
            'def test_a(scene, e, name):\n    scene.__getattribute__(name)(e)\n',
            [('test_a', 2)],
            id='dunder-getattribute-with-an-unknown-name',
        ),
        pytest.param(
            (
                'def test_a(scene, e, name):\n'
                '    handler: object = getattr(scene, name)\n'
                '    handler(e)\n'
            ),
            [('test_a', 2)],
            id='an-unknown-name-kept-with-an-annotation-and-called',
        ),
        pytest.param(
            (
                'def test_a(scene, e, name):\n'
                '    if handler := getattr(scene, name):\n'
                '        handler(e)\n'
            ),
            [('test_a', 2)],
            id='an-unknown-name-kept-by-a-walrus-and-called',
        ),
        pytest.param(
            'def test_a(scene, e, name):\n    getattr(scene, name).__call__(e)\n',
            [('test_a', 2)],
            id='an-unknown-name-called-through-dunder-call',
        ),
        pytest.param(
            (
                'import tests.scene_factories as factories\n\n\n'
                'def test_a(e, name):\n'
                '    getattr(factories.make_scene(), name)(e)\n'
            ),
            [('test_a', 5)],
            id='an-unknown-name-on-what-a-modules-factory-makes',
        ),
    ],
)
def test_the_handler_scan_finds_calls_through_a_computed_name(source, expected):
    """The guard can fail: a handler fetched by a computed name counts, as a constant one does."""
    assert handler_calls(source=source) == expected
