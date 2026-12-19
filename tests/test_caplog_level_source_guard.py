"""A test that asserts a log message is absent sets caplog's level itself.

The suite runs at ``--log-cli-level=WARNING`` (pyproject.toml's addopts, as CI and the shuffled
pre-push run), and pytest lowers the root logger only to that level, so a record below WARNING
is never made unless the test asks for it. A test asserting such a message absent
(``'Auditing ' not in caplog.text``, ``caplog.records == []``) then passes whatever the code does:
four did, for INFO and DEBUG messages, until the review of the WARNING default found them
(.ledger review, 2026-12-18). A positive assertion needs no guard: at WARNING it fails at once.

So this scans every test file and conftest of the repository (``repository_test_files``) for an
``assert`` that reads caplog (``caplog.text``, ``.records``, ``.messages``, ``.record_tuples``,
``.get_records(...)``, or a name assigned from one of them in the same function) and is negative
(``not ...``, ``... not in ...``, ``== []``, ``== ()``, ``== ''``, ``== 0``), in a function that
never calls ``caplog.at_level`` or ``caplog.set_level``. Every such test names its level, even for
a WARNING message, so the level a check relies on is written beside it, not borrowed from the
command line.

What it cannot see: a level too high for the message (``at_level('WARNING')`` around an INFO
check; the reader sees the level and the message side by side), a level set where the act is not
(after the act, or in a fixture: no fixture sets one today), the fixture under another name than
``caplog``, a negative check that is not an ``assert`` (``if ...: pytest.fail(...)``), and a
name derived from caplog through another function's return or an attribute.
"""

from __future__ import annotations

import ast

import pytest

from tests.ast_scanning import PROJECT_ROOT, repository_test_files

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

CAPLOG_NAME = 'caplog'
# What a test reads its captured records through
CAPLOG_READS = frozenset({'text', 'records', 'messages', 'record_tuples', 'get_records'})
# What sets the level the records are captured at
CAPLOG_LEVEL_SETTERS = frozenset({'at_level', 'set_level'})
MESSAGE = (
    'a negative caplog assertion needs caplog.at_level(<the message level>, logger=<its logger>) '
    'around the act: the suite runs at WARNING, so a lower record is never made and the check '
    'passes whatever happens'
)

FUNCTION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.AST]:
    """Return the nodes of a function's body, without those of the functions defined in it.

    Returns:
        The nodes, outermost first.

    """
    nodes: list[ast.AST] = []
    pending: list[ast.AST] = [
        statement for statement in function.body if not isinstance(statement, FUNCTION_TYPES)
    ]
    while pending:
        node = pending.pop(0)
        nodes.append(node)
        pending.extend(
            child for child in ast.iter_child_nodes(node) if not isinstance(child, FUNCTION_TYPES)
        )
    return nodes


def _reads_caplog(*, node: ast.AST, derived_names: set[str]) -> bool:
    """Tell whether an expression reads caplog's records or text, directly or through a name.

    Returns:
        True when it does.

    """
    for child in ast.walk(node):
        if (
            isinstance(child, ast.Attribute)
            and child.attr in CAPLOG_READS
            and isinstance(child.value, ast.Name)
            and child.value.id == CAPLOG_NAME
        ):
            return True
        if isinstance(child, ast.Name) and child.id in derived_names:
            return True
    return False


def _is_empty(node: ast.expr) -> bool:
    """Tell whether a compared value is an empty list or tuple, an empty string or zero.

    Returns:
        True when it is.

    """
    if isinstance(node, (ast.List, ast.Tuple)):
        return not node.elts
    return isinstance(node, ast.Constant) and node.value in {'', 0} and node.value is not False


def _is_negative(test: ast.expr) -> bool:
    """Tell whether an assertion's test says something is absent.

    Returns:
        True for ``not ...``, ``... not in ...`` and an equality with an empty value.

    """
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return True
    if isinstance(test, ast.Compare):
        if any(isinstance(operator, ast.NotIn) for operator in test.ops):
            return True
        operands = [test.left, *test.comparators]
        return any(isinstance(operator, ast.Eq) for operator in test.ops) and any(
            _is_empty(operand) for operand in operands
        )
    return False


def _assignment(node: ast.AST) -> tuple[set[str], ast.expr | None]:
    """Return the names an assignment binds (tuple and starred targets included) and its value.

    Returns:
        The names and the assigned value; no names and None for anything else.

    """
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
        targets, value = [node.target], node.value
    else:
        return set(), None
    names = {
        child.id for target in targets for child in ast.walk(target) if isinstance(child, ast.Name)
    }
    return names, value


def _sets_the_level(nodes: list[ast.AST]) -> bool:
    """Tell whether a function calls caplog.at_level or caplog.set_level.

    Returns:
        True when it does.

    """
    return any(
        isinstance(node, ast.Attribute)
        and node.attr in CAPLOG_LEVEL_SETTERS
        and isinstance(node.value, ast.Name)
        and node.value.id == CAPLOG_NAME
        for node in nodes
    )


def negative_assertions_without_a_level(*, source: str) -> list[int]:
    """Return the line of each negative caplog assertion in a function that sets no level.

    Returns:
        The lines, sorted.

    """
    lines: list[int] = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        nodes = _own_nodes(function)
        if _sets_the_level(nodes):
            continue
        # Names assigned from caplog's records, followed through chains until nothing changes
        derived_names: set[str] = set()
        assignments = [_assignment(node) for node in nodes]
        while True:
            more = {
                name
                for names, value in assignments
                if value is not None and _reads_caplog(node=value, derived_names=derived_names)
                for name in names
            }
            if more <= derived_names:
                break
            derived_names |= more
        lines.extend(
            node.lineno
            for node in nodes
            if isinstance(node, ast.Assert)
            and _is_negative(node.test)
            and _reads_caplog(node=node.test, derived_names=derived_names)
        )
    return sorted(lines)


@pytest.mark.parametrize(
    'path',
    repository_test_files(project_root=PROJECT_ROOT),
    ids=lambda path: path.relative_to(PROJECT_ROOT).as_posix(),
)
def test_every_negative_caplog_assertion_sets_its_level(path):
    """A test asserting a message absent captures at a level it names itself."""
    found = [
        f'{path.relative_to(PROJECT_ROOT).as_posix()}:{line}'
        for line in negative_assertions_without_a_level(source=path.read_text(encoding='utf-8'))
    ]

    assert found == [], f'{MESSAGE}: {found}'


PLANTED_SOURCE = """\
def test_absent_text(caplog):
    act()
    assert 'Auditing ' not in caplog.text


def test_no_records(caplog):
    act()
    assert caplog.records == []


def test_not_any(caplog):
    act()
    assert not any('x' in record.getMessage() for record in caplog.records)


def test_through_a_name(caplog):
    act()
    messages = [record.getMessage() for record in caplog.records]
    warnings = [message for message in messages if 'x' in message]
    assert warnings == []


def test_no_messages(caplog):
    act()
    assert len(caplog.messages) == 0


def test_a_level_is_set(caplog):
    with caplog.at_level('INFO', logger='game.engine'):
        act()
    assert 'Auditing ' not in caplog.text


def test_a_level_is_set_for_the_whole_test(caplog):
    caplog.set_level('DEBUG')
    act()
    assert caplog.records == []


def test_a_positive_assertion(caplog):
    act()
    assert 'Cannot audit' in caplog.text


def test_a_level_set_only_in_a_nested_function(caplog):
    def helper():
        caplog.set_level('DEBUG')

    act()
    assert 'Auditing ' not in caplog.text
"""


def test_the_scan_finds_every_negative_assertion_without_a_level():
    """The guard can fail: each negative form is found, a set level or a positive check is not."""
    assert negative_assertions_without_a_level(source=PLANTED_SOURCE) == [3, 8, 13, 20, 25, 50]
