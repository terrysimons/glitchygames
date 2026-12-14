"""No event handler in the repository acts on an ActionMap frame edge alone.

``ActionMap.just_pressed`` and ``just_released`` hold a frame's edges until the scene's next
``begin_frame()``, which games call in ``dt_tick``. An event handler that reads one alone acts on
an edge an earlier event left: a scene handed back from the pause screen gets the keys let go
there before its next frame, and PaddleSlap, reading ``just_released('pause')`` alone in its
key-up handler, paused again at every resume
(bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md). A handler may read an edge
only together with what the event itself is (``get_action(event)`` or ``get_actions(event)`` in
the same condition).

A test of the repository itself: it reads the source of ``src/`` and ``scripts/`` (not their
tests) and imports nothing from them.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCANNED_FOLDERS = ('src', 'scripts')
FRAME_EDGE_READS = frozenset({'just_pressed', 'just_released'})
EVENT_LOOKUPS = frozenset({'get_action', 'get_actions'})
# Handlers known to read an edge with the event's own action, so the scan is shown to see them
KNOWN_EDGE_READING_HANDLERS = frozenset({'paddleslap/__init__.py:Game.on_key_up_event'})


def _calls(node: ast.AST, *, names: frozenset[str]) -> list[ast.Call]:
    """Return the calls ``x.name(...)`` under ``node`` whose method is one of ``names``.

    Returns:
        The calls.

    """
    return [
        call
        for call in ast.walk(node)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in names
    ]


def _reads_edges_only_with_the_events_action(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    """Report whether every edge read in a handler is a condition that names the event's action.

    Each ``just_pressed`` or ``just_released`` call must sit in an ``if`` (or conditional
    expression) whose test also calls ``get_action``/``get_actions``, or reads a local name
    assigned from such a call in the same handler (``is_the_pause_key = ...get_action(event)
    == 'pause'``).

    Returns:
        True when every edge read is so guarded.

    """
    looked_up_names = {
        target.id
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and _calls(node.value, names=EVENT_LOOKUPS)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    guarded_reads: set[int] = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.If | ast.IfExp | ast.While):
            continue
        test_names = {name.id for name in ast.walk(node.test) if isinstance(name, ast.Name)}
        if _calls(node.test, names=EVENT_LOOKUPS) or test_names & looked_up_names:
            guarded_reads.update(id(call) for call in _calls(node.test, names=FRAME_EDGE_READS))
    return all(id(call) in guarded_reads for call in _calls(function, names=FRAME_EDGE_READS))


def edge_reading_event_handlers(*, project_root: Path) -> tuple[tuple[str, bool], ...]:
    """Find every ``on_*_event`` method that reads an ActionMap frame edge.

    Args:
        project_root: The repository's root.

    Returns:
        Each handler as ``FILE:CLASS.METHOD``, with whether its every edge read is a condition
        that names the event's own action (``_reads_edges_only_with_the_events_action``).

    """
    found: list[tuple[str, bool]] = []
    for folder in SCANNED_FOLDERS:
        for path in sorted((project_root / folder).rglob('*.py')):
            relative_path = path.relative_to(project_root)
            if 'tests' in relative_path.parts:
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for class_definition in (
                node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
            ):
                for method in class_definition.body:
                    if not (
                        isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef)
                        and method.name.startswith('on_')
                        and method.name.endswith('_event')
                    ):
                        continue
                    if _calls(method, names=FRAME_EDGE_READS):
                        found.append((
                            f'{relative_path}:{class_definition.name}.{method.name}',
                            _reads_edges_only_with_the_events_action(method),
                        ))
    return tuple(found)


# Scanned once, at collection
EDGE_READING_EVENT_HANDLERS = edge_reading_event_handlers(project_root=PROJECT_ROOT)


def test_the_scan_finds_the_known_edge_reading_handlers():
    """The scan sees the handlers there are, so a pass below is not a scan that found nothing."""
    assert all(
        any(
            qualified_name.endswith(known)
            for qualified_name, _looks_up in EDGE_READING_EVENT_HANDLERS
        )
        for known in KNOWN_EDGE_READING_HANDLERS
    )


@pytest.mark.parametrize(
    ('qualified_name', 'looks_up_the_event'),
    EDGE_READING_EVENT_HANDLERS,
    ids=[qualified_name for qualified_name, _looks_up in EDGE_READING_EVENT_HANDLERS],
)
def test_a_handler_reads_an_edge_only_with_the_events_own_action(
    qualified_name, looks_up_the_event
):
    """An edge read alone in a handler can be one an earlier event left (a pause's release)."""
    assert looks_up_the_event, (
        f'{qualified_name} reads just_pressed or just_released without get_action(event): '
        "compare the event's own action, or read edges in dt_tick"
    )
