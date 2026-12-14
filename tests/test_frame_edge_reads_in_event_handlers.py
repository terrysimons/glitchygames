"""No event handler in the repository acts on an ActionMap frame edge alone.

``ActionMap.just_pressed`` and ``just_released`` hold a frame's edges until the scene's next
``begin_frame()``, which games call in ``dt_tick``. An event handler that reads one alone acts on
an edge an earlier event left: a scene handed back from the pause screen gets the keys let go
there before its next frame, and PaddleSlap, reading ``just_released('pause')`` alone in its
key-up handler, paused again at every resume
(bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md). A handler may read an edge
only joined by ``and`` to the event itself being that action:
``actions.get_action(event) == 'pause' and actions.just_released('pause')`` (or
``'pause' in actions.get_actions(event)``, or a local name assigned one of those).

The rule is syntactic, and its limits are known (review round 1, R1-2; none occurs today):
- a local name counts wherever the handler assigns it, so one reassigned later
  (``is_key = True`` after the comparison) still passes;
- the action must be a constant: ``just_pressed(action)`` with a variable always fails;
- the event is the handler's first positional parameter: a keyword-only event always fails;
- an edge read in a helper the handler calls, or in a callback not named ``on_*_event``, is not
  seen.

A test of the repository itself: it reads the source of ``src/`` and ``scripts/`` (not their
tests) and imports nothing from them.
"""

from __future__ import annotations

import ast
from pathlib import Path, PurePath, PureWindowsPath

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


def _is_lookup_of_the_event(expression: ast.expr, *, method: str, event_name: str | None) -> bool:
    """Report whether an expression is ``x.<method>(event)`` on the handler's own event.

    Returns:
        True for such a call.

    """
    return (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Attribute)
        and expression.func.attr == method
        and len(expression.args) == 1
        and isinstance(expression.args[0], ast.Name)
        and expression.args[0].id == event_name
    )


def _names_the_events_action(node: ast.expr, *, action: object, event_name: str | None) -> bool:
    """Report whether an expression is the handler's event being ``action``.

    ``x.get_action(event) == action`` (either side) or ``action in x.get_actions(event)``,
    where ``event`` is the handler's own event parameter.

    Returns:
        True for such a comparison.

    """
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return False
    left, right, operator = node.left, node.comparators[0], node.ops[0]

    def is_the_action(expression: ast.expr) -> bool:
        return isinstance(expression, ast.Constant) and expression.value == action

    if isinstance(operator, ast.Eq):
        return any(
            _is_lookup_of_the_event(lookup, method='get_action', event_name=event_name)
            and is_the_action(constant)
            for lookup, constant in ((left, right), (right, left))
        )
    return (
        isinstance(operator, ast.In)
        and is_the_action(left)
        and _is_lookup_of_the_event(right, method='get_actions', event_name=event_name)
    )


def _reads_edges_only_with_the_events_action(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    """Report whether every edge read in a handler is joined by ``and`` to the event's action.

    Each ``just_pressed(action)`` or ``just_released(action)`` call must be an operand of an
    ``and`` whose other operands include the handler's event being that same action
    (``_names_the_events_action``), or a local name the handler assigned such a comparison to
    (``is_the_pause_key = actions.get_action(event) == 'pause'``). An ``or``, another action, or
    another event's lookup does not count.

    Returns:
        True when every edge read is so joined.

    """
    positional = [argument.arg for argument in function.args.args if argument.arg != 'self']
    event_name = positional[0] if positional else None
    edge_reads = _calls(function, names=FRAME_EDGE_READS)
    assignments = [node for node in ast.walk(function) if isinstance(node, ast.Assign)]
    guarded_reads: set[int] = set()
    for node in ast.walk(function):
        if not (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And)):
            continue
        for edge in (
            operand
            for operand in node.values
            if isinstance(operand, ast.Call) and operand in edge_reads
        ):
            argument = edge.args[0] if len(edge.args) == 1 else None
            if not isinstance(argument, ast.Constant):
                continue
            names_for_the_action = {
                target.id
                for assignment in assignments
                if _names_the_events_action(
                    assignment.value, action=argument.value, event_name=event_name
                )
                for target in assignment.targets
                if isinstance(target, ast.Name)
            }
            if any(
                _names_the_events_action(other, action=argument.value, event_name=event_name)
                or (isinstance(other, ast.Name) and other.id in names_for_the_action)
                for other in node.values
                if other is not edge
            ):
                guarded_reads.add(id(edge))
    return all(id(call) in guarded_reads for call in edge_reads)


def handler_name(*, relative_path: PurePath, class_name: str, method_name: str) -> str:
    """Return a handler's name as ``FILE:CLASS.METHOD``, the file with forward slashes.

    Returns:
        The name, the same on every platform.

    """
    return f'{relative_path.as_posix()}:{class_name}.{method_name}'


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
                            handler_name(
                                relative_path=relative_path,
                                class_name=class_definition.name,
                                method_name=method.name,
                            ),
                            _reads_edges_only_with_the_events_action(method),
                        ))
    return tuple(found)


def test_a_handlers_name_has_forward_slashes_on_windows_too():
    """CircleCI job 7707: a Windows path named the file with backslashes, matching no name."""
    name = handler_name(
        relative_path=PureWindowsPath(r'src\games\paddleslap\src\paddleslap\__init__.py'),
        class_name='Game',
        method_name='on_key_up_event',
    )

    assert name == 'src/games/paddleslap/src/paddleslap/__init__.py:Game.on_key_up_event'


# Handlers the rule judges, as their bodies: whether each passes
JUDGED_HANDLERS = [
    pytest.param(
        "is_key = self.actions.get_action(event) == 'pause'\n"
        "if is_key and self.actions.just_released('pause'):\n    pass",
        True,
        id='a-name-assigned-the-events-action',
    ),
    pytest.param(
        "if self.actions.get_action(event) == 'pause' and self.actions.just_released('pause'):\n"
        '    pass',
        True,
        id='the-events-action-and-the-edge',
    ),
    pytest.param(
        "if 'pause' in self.actions.get_actions(event) and self.actions.just_released('pause'):\n"
        '    pass',
        True,
        id='the-action-among-the-events-actions',
    ),
    pytest.param("if self.actions.just_released('pause'):\n    pass", False, id='the-edge-alone'),
    pytest.param(
        "if self.actions.get_action(event) is None or self.actions.just_released('pause'):\n"
        '    pass',
        False,
        id='an-or-as-the-review-wrote',
    ),
    pytest.param(
        "if self.actions.get_action(event) == 'jump' and self.actions.just_released('pause'):\n"
        '    pass',
        False,
        id='another-action',
    ),
    pytest.param(
        "if self.actions.get_action(other) == 'pause' and self.actions.just_released('pause'):\n"
        '    pass',
        False,
        id='another-events-action',
    ),
]


@pytest.mark.parametrize(('body', 'passes'), JUDGED_HANDLERS)
def test_the_rule_judges_a_handler(body, passes):
    """The rule, on handlers written for it: only the event's own action joined by ``and``."""
    indented = '\n'.join(f'        {line}' for line in body.splitlines())
    source = f'class Game:\n    def on_key_up_event(self, event):\n{indented}\n'
    class_definition = ast.parse(source).body[0]
    assert isinstance(class_definition, ast.ClassDef)
    method = class_definition.body[0]
    assert isinstance(method, ast.FunctionDef)

    assert _reads_edges_only_with_the_events_action(method) is passes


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
        f'{qualified_name} reads just_pressed or just_released not joined by `and` to '
        "get_action(event) == <that action>: compare the event's own action, or read edges in "
        'dt_tick'
    )
