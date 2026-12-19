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
  imports, aliases and ``getattr`` chains with a constant name. They cannot find one reached
  only at run time: ``vars(pygame.event)['post']``, ``pygame.event.__dict__['post']``,
  ``importlib.import_module('pygame.event').post``, or ``getattr(scene, name)`` with a computed
  name. That is a limit of a static scan, accepted (2026-12-17): the scan is a guard against
  the usual forms, not a boundary.
"""

from __future__ import annotations

import ast
import operator
import re
from typing import TYPE_CHECKING

import pytest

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
INPUT_HANDLER = re.compile(
    r'on_(?:(?:left|right|middle)_)?(?:mouse|key|controller|joy|drop|text_input|finger|touch)\w*'
    r'_event'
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
# A key to a widget without the focus: a scene hands keys only to its focused sprites
KEY_WITHOUT_THE_FOCUS = 'a key to a widget without the focus, which the scene never hands it'
# A plain scene hands a focused widget its key presses, never its releases; its owner does
KEY_RELEASE_FROM_THE_OWNER = "a key release, which only the widget's owner hands it"
# No dispatcher calls on_mouse_up_event: the widget's owner calls it
MOUSE_UP_FROM_THE_OWNER = "on_mouse_up_event, which only the widget's owner calls"
# A named item's label covers it, so motions go to the label; no dispatcher calls a menu's
# enter or exit handlers; the bar ignores the wheel
NEVER_HANDED_TO_A_MENU_ITEM = 'a menu input the engine never hands an item (or a bar, the wheel)'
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
    ('tests/ui/test_widgets.py', 'TestInputBoxCoverage.test_inputbox_key_up_tab_deactivates'): (
        1,
        KEY_RELEASE_FROM_THE_OWNER,
    ),
    ('tests/ui/test_widgets.py', 'TestInputBoxCoverage.test_inputbox_key_up_escape_deactivates'): (
        1,
        KEY_RELEASE_FROM_THE_OWNER,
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
        'TestInputBoxCallbacks.test_return_confirms_once_and_calls_nothing_else',
    ): (2, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_widgets.py',
        'TestInputBoxCallbacks.test_escape_cancels_once_and_calls_nothing_else',
    ): (2, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_widgets.py',
        'TestInputBoxCallbacks.test_a_box_without_the_focus_calls_nothing',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    (
        'tests/ui/test_widgets.py',
        'TestInputBoxKeyHandling.test_on_key_down_inactive_does_nothing',
    ): (1, KEY_WITHOUT_THE_FOCUS),
    ('tests/ui/test_widgets.py', 'TestInputBoxKeyHandling.test_on_key_up_tab_deactivates'): (
        1,
        KEY_RELEASE_FROM_THE_OWNER,
    ),
    ('tests/ui/test_widgets.py', 'TestInputBoxKeyHandling.test_on_key_up_escape_deactivates'): (
        1,
        KEY_RELEASE_FROM_THE_OWNER,
    ),
    (
        'tests/ui/test_widgets.py',
        'TestInputBoxKeyHandling.test_on_key_up_other_key_keeps_it_active',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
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
        'TestInputBoxFunctionality.test_inputbox_escape_key_cancellation',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxFunctionality.test_inputbox_focus_handling',
    ): (1, MOUSE_UP_FROM_THE_OWNER),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxKeyHandling.test_key_up_while_inactive_changes_nothing',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxKeyHandling.test_key_up_of_an_ordinary_key_keeps_the_box_active',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxKeyHandling.test_key_up_of_tab_deactivates_the_box',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxHandsBackTheGamesInputSettings.test_deactivate_after_a_key_was_let_go',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
    (
        'tests/ui/test_ui_input.py',
        'TestInputBoxHandsBackTheGamesInputSettings.test_key_up_that_deactivates_the_box',
    ): (1, KEY_RELEASE_FROM_THE_OWNER),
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
}

# Every file outside Bitmappy that calls input handlers by hand, with how many it uses today.
# Each is a call to move onto the engine (post_input_event and the engine's frame); an entry
# whose test is a handler's own contract moves to a per-test entry with its specific reason.
TO_MOVE = 'calls an input handler by hand: to move'

# file (from the repository root) -> (its handler uses, why it calls the handler itself)
ALLOWED_HANDLER_CALLS_BY_FILE: dict[str, tuple[int, str]] = {
    'src/demos/dt-demo/tests/test_dt_demo.py': (4, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo.py': (23, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_firefly.py': (4, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_floor_light.py': (2, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_forest.py': (1, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_lamps.py': (4, TO_MOVE),
    'src/demos/mascot-demo/tests/test_mascot_demo_lighting_modes.py': (14, TO_MOVE),
    'src/demos/sound-board-demo/tests/test_sound_board_demo.py': (16, TO_MOVE),
    'src/demos/text-input-demo/tests/test_text_input_demo.py': (12, TO_MOVE),
    'src/games/brave-adventurer/tests/classic/test_brave_adventurer_classic.py': (8, TO_MOVE),
    'src/games/brave-adventurer/tests/core/test_brave_adventurer_both_editions.py': (11, TO_MOVE),
    'src/games/brave-adventurer/tests/test_brave_adventurer_modes.py': (8, TO_MOVE),
    'src/games/clockwork-keep/tests/test_clockwork_keep.py': (9, TO_MOVE),
    'src/games/drawing-fire/tests/test_drawing_fire_game.py': (2, TO_MOVE),
    'src/games/mr-muncher/tests/test_mr_muncher.py': (11, TO_MOVE),
    'src/games/paddleslap/tests/test_paddleslap.py': (7, TO_MOVE),
    'src/games/zombies-aint-my-neighbors/tests/screen_support.py': (3, TO_MOVE),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_attract.py': (
        11,
        TO_MOVE,
    ),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_feature_card.py': (
        2,
        TO_MOVE,
    ),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_intro.py': (
        14,
        TO_MOVE,
    ),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_neighborhood.py': (
        4,
        TO_MOVE,
    ),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_title.py': (
        14,
        TO_MOVE,
    ),
    'tests/debug/test_manager_overlay.py': (9, TO_MOVE),
    'tests/engine/test_engine_event_system.py': (6, TO_MOVE),
    'tests/events/test_controller_events.py': (57, TO_MOVE),
    'tests/events/test_drop_events.py': (18, TO_MOVE),
    'tests/events/test_event_stubs.py': (52, TO_MOVE),
    'tests/events/test_joystick_events.py': (58, TO_MOVE),
    'tests/events/test_keyboard_events.py': (46, TO_MOVE),
    'tests/events/test_mouse_events.py': (125, TO_MOVE),
    'tests/events/test_text_events.py': (7, TO_MOVE),
    'tests/events/test_touch_events.py': (22, TO_MOVE),
    'tests/game_objects/test_game_over_scene.py': (10, TO_MOVE),
    'tests/replay/playback_fixtures.py': (1, TO_MOVE),
    'tests/replay/test_instant_replay.py': (7, TO_MOVE),
    'tests/replay/test_playback_scope.py': (2, TO_MOVE),
    'tests/scenes/builtin_scenes/test_pause_screen.py': (30, TO_MOVE),
    'tests/scenes/test_builtin_scene.py': (4, TO_MOVE),
    'tests/scenes/test_one_event_one_scene.py': (3, TO_MOVE),
    'tests/scenes/test_scene.py': (69, TO_MOVE),
    'tests/scenes/test_scene_events.py': (9, TO_MOVE),
    'tests/scenes/test_scene_focus.py': (10, TO_MOVE),
    'tests/scenes/test_scene_mouse_events.py': (62, TO_MOVE),
    'tests/sprites/test_sprite_core.py': (51, TO_MOVE),
    'tests/sprites/test_sprite_events.py': (6, TO_MOVE),
    'tests/stand_in_harness_games.py': (4, TO_MOVE),
    'tests/test_record_bundled_demos.py': (1, TO_MOVE),
    'tests/world/test_transition_input.py': (7, TO_MOVE),
}


# Attributes of a handler that call it, or reach the function to call
HANDLER_CALLING_ATTRIBUTES = frozenset({'__call__', '__func__', '__get__'})


def handler_calls(*, source: str) -> list[tuple[str, int]]:
    """Return each use of an input handler in source, with the function or class it is in.

    A use is the handler's attribute read anywhere but as a definition: a call
    (``scene.on_key_down_event(event)``), a bound method kept or handed on (``press =
    scene.on_key_down_event``), or ``getattr(scene, 'on_key_down_event')``.

    Returns:
        (where: ``Class.function`` or ``function``, or ``<module>``, line), in line order.

    """
    tree = ast.parse(source)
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
            is_fetched = (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == 'getattr'
                and len(child.args) > 1
                and isinstance(child.args[1], ast.Constant)
                and isinstance(child.args[1].value, str)
                and INPUT_HANDLER.fullmatch(child.args[1].value)
            )
            if is_read or is_fetched:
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


def _handler_calls_by_test() -> dict[tuple[str, str], list[int]]:
    """Return every scanned file's input handler uses, by (file, where).

    Returns:
        (file from the repository root, where) -> the lines of its uses.

    """
    found: dict[tuple[str, str], list[int]] = {}
    for path in files_under_the_test_trees(project_root=PROJECT_ROOT):
        name = path.relative_to(PROJECT_ROOT).as_posix()
        for where, line in handler_calls(source=path.read_text(encoding='utf-8')):
            found.setdefault((name, where), []).append(line)
    return found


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


def test_no_test_calls_an_input_handler_itself():
    """Only the listed tests and files call an input handler, each no more than listed."""
    unlisted, grown = _unlisted_and_grown_handler_calls(
        found=_handler_calls_by_test(),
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


def test_the_allowed_handler_calls_only_shrink():
    """An entry naming more calls than its test or file makes is lowered, or removed at none."""
    stale = _stale_handler_entries(
        found=_handler_calls_by_test(),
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
    ],
)
def test_the_handler_scan_finds_every_use(source, expected):
    """The guard can fail: each way to hand input to a handler is found, callbacks not."""
    assert handler_calls(source=source) == expected
