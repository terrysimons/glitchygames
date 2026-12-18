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

The rule's second half, no handler called by hand, is the second scan here: no Bitmappy test
calls a mouse, keyboard, controller, joystick or drop handler (``on_*_event``) itself, unless it
is listed in ALLOWED_HANDLER_CALLS, which only shrinks too.

Where the rule stops:

- The engine's own recording and replay tools post to pygame by design (glitchygames/replay/
  tools/golden_traces.py, for one). They live in the engine's source, not under a ``tests/``
  folder, so the scan does not read them; tests/test_engine_doors.py guards the engine's own
  posts.
- The files in ALLOWED_DIRECT_POSTS posted straight to pygame when the rule was made. Each keeps
  the exact number of posts it had: one more fails, and so does one fewer, until its entry is
  lowered (or removed), so the list only shrinks. Their reasons fall in two groups, assigned from
  each file's subject and a look at its posts, not a full audit: tests of the engine's event path
  itself (what the engine does with an event in pygame's own queue that did not come through
  ``post_input_event``), and tests that drive a game or a widget and are still to move.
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

# The test is about the engine's event path itself: what it does with an event that sits in
# pygame's own queue without the external origin post_input_event gives
ENGINE_EVENT_PATH = 'tests the engine event path with an event in pygame queue (not reviewed)'
# The test drives a game or a widget with input posted straight to pygame, and is to move to
# post_input_event: plans/future-work.md has the row
NOT_YET_MOVED = 'drives a game or widget with input posted straight to pygame: to move'

# File (from the repository root) -> (its posts when the rule was made, why it may). A post
# counts each use direct_post_lines reports: those of post_event (with a player's input, or a
# poster handed on) joined the count on 2026-12-17, so the recording tests' entries grew then
ALLOWED_DIRECT_POSTS: dict[str, tuple[int, str]] = {
    'src/games/brave-adventurer/tests/core/test_brave_adventurer_both_editions.py': (
        3,
        NOT_YET_MOVED,
    ),
    'src/games/clockwork-keep/tests/test_clockwork_keep.py': (3, NOT_YET_MOVED),
    'src/games/drawing-fire/tests/test_drawing_fire_game.py': (1, NOT_YET_MOVED),
    'src/games/mr-muncher/tests/test_mr_muncher.py': (11, NOT_YET_MOVED),
    'src/games/paddleslap/tests/test_paddleslap_game_over.py': (1, NOT_YET_MOVED),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_attract.py': (
        1,
        NOT_YET_MOVED,
    ),
    'src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_title.py': (
        2,
        NOT_YET_MOVED,
    ),
    'tests/engine/test_engine_event_system.py': (2, ENGINE_EVENT_PATH),
    'tests/engine/test_game_engine.py': (2, ENGINE_EVENT_PATH),
    'tests/engine/test_inner_game.py': (1, ENGINE_EVENT_PATH),
    'tests/fonts/test_font_loader.py': (11, NOT_YET_MOVED),
    'tests/input/test_input_devices.py': (1, ENGINE_EVENT_PATH),
    'tests/replay/playback_fixtures.py': (1, ENGINE_EVENT_PATH),
    'tests/replay/test_instant_replay.py': (1, ENGINE_EVENT_PATH),
    'tests/replay/test_playback_scope.py': (5, ENGINE_EVENT_PATH),
    'tests/replay/tools/test_compare_trace.py': (1, ENGINE_EVENT_PATH),
    'tests/replay/tools/test_golden_trace_harness.py': (3, ENGINE_EVENT_PATH),
    'tests/scenes/test_one_event_one_scene.py': (14, ENGINE_EVENT_PATH),
    'tests/scenes/test_scene_manager.py': (2, ENGINE_EVENT_PATH),
    'tests/stale_event_probe.py': (1, ENGINE_EVENT_PATH),
    'tests/test_harness_empties_the_event_queue.py': (6, ENGINE_EVENT_PATH),
    'tests/test_harness_raises_on_unhandled_events.py': (1, ENGINE_EVENT_PATH),
    'tests/test_recording.py': (20, ENGINE_EVENT_PATH),
    'tests/test_workspace_config.py': (4, NOT_YET_MOVED),
    'tests/ui/mouse_capture_support.py': (1, NOT_YET_MOVED),
    'tests/ui/test_dialogs.py': (3, NOT_YET_MOVED),
    'tests/ui/test_menubar_events.py': (1, NOT_YET_MOVED),
    'tests/ui/test_multiline_textbox.py': (6, NOT_YET_MOVED),
    'tests/ui/test_ui_sliders.py': (2, NOT_YET_MOVED),
    'tests/ui/test_widgets.py': (1, NOT_YET_MOVED),
    'tests/world/test_frame_integration.py': (1, ENGINE_EVENT_PATH),
    'tests/world/test_gameplay_recording.py': (1, ENGINE_EVENT_PATH),
    'tests/world/test_gameplay_replay.py': (36, ENGINE_EVENT_PATH),
    'tests/world/test_transition_input.py': (2, ENGINE_EVENT_PATH),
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
# The rule's second half: no Bitmappy test calls an input handler itself
# ──────────────────────────────────────────────────────────────────────────────

# Bitmappy's tests, all of which are scanned for hand-called input handlers
BITMAPPY_TESTS = 'src/apps/bitmappy/tests'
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

# (file under BITMAPPY_TESTS, test) -> (its handler calls, why it calls the handler itself)
ALLOWED_HANDLER_CALLS: dict[tuple[str, str], tuple[int, str]] = {
    (
        'test_bitmappy_animated_canvas_sprite.py',
        'TestAStrokeKeepsItsOwnFrame._stroke',
    ): (2, NO_EDITOR_OR_A_STAND_IN_SCENE),
    (
        'test_bitmappy_animated_canvas_sprite.py',
        'TestMouseEditing.test_click_outside_the_canvas_paints_nothing',
    ): (1, BOUNDS_CHECK),
    (
        'test_bitmappy_classes.py',
        'TestBitmapPixelSpriteOnLeftMouseButtonDownEvent.test_on_left_mouse_button_down_sets_dirty',
    ): (1, NEVER_PLACED),
    (
        'test_bitmappy_classes.py',
        (
            'TestBitmapPixelSpriteOnLeftMouseButtonDownEvent.'
            'test_on_left_mouse_button_down_calls_pixel_update'
        ),
    ): (1, NEVER_PLACED),
    (
        'test_bitmappy_classes.py',
        (
            'TestBitmapPixelSpriteOnLeftMouseButtonDownEvent.'
            'test_on_left_mouse_button_down_without_callbacks'
        ),
    ): (1, NEVER_PLACED),
    (
        'test_bitmappy_controller_event_handler.py',
        'TestPressesTheRunningEditorCannotArrange.test_an_unknown_instance_is_ignored',
    ): (1, NOT_A_DEVICE),
    (
        'test_bitmappy_controller_event_handler.py',
        'TestPressesTheRunningEditorCannotArrange.test_a_known_but_unassigned_controller_is_ignored',
    ): (1, SELECTION_SET_UP_AGAIN),
    (
        'test_bitmappy_editor_scene.py',
        'TestOnLeftMouseButtonDownEvent.test_clicked_slider_gets_the_click_and_drag_scroll_starts',
    ): (1, EXPECTATION_TO_DECIDE),
    (
        'test_bitmappy_event_handlers.py',
        'TestOnControllerButtonDownEvent.test_no_controller_info_returns',
    ): (1, NOT_A_DEVICE),
    (
        'test_bitmappy_film_strip_event_handling.py',
        'TestTheStripsOwnBoundsCheck.test_right_click_outside_bounds_returns_false',
    ): (1, BOUNDS_CHECK),
    (
        'test_bitmappy_film_strip_sprite.py',
        'TestFilmStripSprite.test_film_strip_sprite_mouse_click_outside_bounds',
    ): (1, BOUNDS_CHECK),
    (
        'test_bitmappy_film_strip_sprite.py',
        'TestFilmStripSprite.test_film_strip_sprite_click_with_parent_canvas',
    ): (1, EXPECTATION_TO_DECIDE),
    (
        'test_bitmappy_film_strip_sprite.py',
        'TestFilmStripSprite.test_film_strip_sprite_coordinate_conversion',
    ): (1, EXPECTATION_TO_DECIDE),
    (
        'test_bitmappy_shift_right_click_sampling.py',
        'TestShiftRightClickSampling.test_shift_right_click_outside_bounds_not_handled',
    ): (1, BOUNDS_CHECK),
    (
        'test_bitmappy_shift_right_click_sampling.py',
        'TestShiftRightClickSampling.test_regular_right_click_outside_bounds_not_handled',
    ): (1, BOUNDS_CHECK),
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
    """Return every Bitmappy test file's input handler uses, by (file, where).

    Returns:
        (file under BITMAPPY_TESTS, where) -> the lines of its uses.

    """
    found: dict[tuple[str, str], list[int]] = {}
    for path in sorted((PROJECT_ROOT / BITMAPPY_TESTS).rglob('*.py')):
        if SKIPPED_FOLDERS.intersection(path.relative_to(PROJECT_ROOT).parts):
            continue
        name = path.relative_to(PROJECT_ROOT / BITMAPPY_TESTS).as_posix()
        for where, line in handler_calls(source=path.read_text(encoding='utf-8')):
            found.setdefault((name, where), []).append(line)
    return found


def test_no_bitmappy_test_calls_an_input_handler_itself():
    """Only the listed handler-contract tests call an input handler, each no more than listed."""
    found = _handler_calls_by_test()

    unlisted = {key: lines for key, lines in found.items() if key not in ALLOWED_HANDLER_CALLS}
    grown = {
        key: lines
        for key, lines in found.items()
        if key in ALLOWED_HANDLER_CALLS and len(lines) > ALLOWED_HANDLER_CALLS[key][0]
    }

    message = (
        'post the input to the running editor (running_editor_support.py: '
        'running_editor_with_posted_input), never call an input handler by hand'
    )
    assert unlisted == {}, f'{message}: {unlisted}'
    assert grown == {}, f'{message} (more calls than the test is allowed): {grown}'


def test_the_allowed_handler_calls_only_shrink():
    """An entry naming more calls than its test makes must be lowered, or removed at none."""
    found = _handler_calls_by_test()

    stale = {
        key: (allowed, len(found.get(key, [])))
        for key, (allowed, _reason) in ALLOWED_HANDLER_CALLS.items()
        if len(found.get(key, [])) < allowed
    }

    assert stale == {}, f'lower (or remove) these entries, (allowed, now): {stale}'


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
