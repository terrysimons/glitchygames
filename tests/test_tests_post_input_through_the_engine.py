"""No test posts an event straight to pygame: input goes through the engine's proxy.

The owner's rule (2026-12-17): a test's mouse, keyboard, controller and joystick input is posted
with ``glitchygames.recording.post_input_event`` and delivered by the engine's own frame
(``GameEngine.process_events``, through ``HeldPresses`` in glitchygames/scenes/scene.py), as a
player's is. ``pygame.event.post`` skips that proxy: the event carries no external origin, so a
recording does not keep it and the held-press bookkeeping a real press goes through can be
missed, and a test that passes that way says nothing of what a player's press does.

So this scans every Python file under the engine's ``tests/`` and every member's ``tests/``
under ``src/`` (test modules, conftests and their helper modules alike: a helper is how most
tests post) for a call of ``pygame.event.post`` or ``pygame.fastevent.post``, however it is
imported, and fails naming the file and line.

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
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests.ast_scanning import PROJECT_ROOT, SKIPPED_FOLDERS, import_bindings, qualified_name

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The modules whose bindings the scan follows, and the calls it reports
WATCHED_MODULES = frozenset({'pygame', 'pygame.event', 'pygame.fastevent'})
DIRECT_POSTS = frozenset({'pygame.event.post', 'pygame.fastevent.post'})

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

# File (from the repository root) -> (its posts when the rule was made, why it may)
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
    'tests/replay/test_playback_scope.py': (2, ENGINE_EVENT_PATH),
    'tests/replay/tools/test_compare_trace.py': (1, ENGINE_EVENT_PATH),
    'tests/replay/tools/test_golden_trace_harness.py': (3, ENGINE_EVENT_PATH),
    'tests/scenes/test_one_event_one_scene.py': (14, ENGINE_EVENT_PATH),
    'tests/scenes/test_scene_manager.py': (2, ENGINE_EVENT_PATH),
    'tests/stale_event_probe.py': (1, ENGINE_EVENT_PATH),
    'tests/test_harness_empties_the_event_queue.py': (6, ENGINE_EVENT_PATH),
    'tests/test_harness_raises_on_unhandled_events.py': (1, ENGINE_EVENT_PATH),
    'tests/test_recording.py': (17, ENGINE_EVENT_PATH),
    'tests/test_workspace_config.py': (4, NOT_YET_MOVED),
    'tests/ui/mouse_capture_support.py': (1, NOT_YET_MOVED),
    'tests/ui/test_dialogs.py': (3, NOT_YET_MOVED),
    'tests/ui/test_menubar_events.py': (1, NOT_YET_MOVED),
    'tests/ui/test_multiline_textbox.py': (6, NOT_YET_MOVED),
    'tests/ui/test_ui_sliders.py': (2, NOT_YET_MOVED),
    'tests/ui/test_widgets.py': (1, NOT_YET_MOVED),
    'tests/world/test_frame_integration.py': (1, ENGINE_EVENT_PATH),
    'tests/world/test_gameplay_recording.py': (1, ENGINE_EVENT_PATH),
    'tests/world/test_gameplay_replay.py': (32, ENGINE_EVENT_PATH),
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
    """Return the line of each call of pygame.event.post (or pygame.fastevent.post) in source.

    The call is found however the module is imported: ``pygame.event.post``, ``import pygame as
    pg``, ``from pygame import event``, ``from pygame.event import post as p``.

    Returns:
        The lines, sorted, one per call.

    """
    tree = ast.parse(source)
    bindings = import_bindings(tree=tree, watched_modules=WATCHED_MODULES)
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and qualified_name(node=node.func, bindings=bindings, watched_modules=WATCHED_MODULES)
        in DIRECT_POSTS
    )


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
