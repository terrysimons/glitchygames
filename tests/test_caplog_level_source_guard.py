"""A test that asserts a log message is absent sets caplog's level itself.

The suite runs at ``--log-cli-level=WARNING`` (pyproject.toml's addopts, as CI and the shuffled
pre-push run), and pytest lowers the root logger only to that level, so a record below WARNING
is never made unless the test asks for it. A test asserting such a message absent
(``'Auditing ' not in caplog.text``, ``caplog.records == []``) then passes whatever the code does:
four did, for INFO and DEBUG messages, and three more through a helper, until the review of the
WARNING default found them (2026-12-18). A positive assertion needs no guard: at WARNING it fails
at once.

So this scans every test file and conftest of the repository (``repository_test_files``) for an
``assert`` that reads caplog (``caplog.text``, ``.records``, ``.messages``, ``.record_tuples``,
``.get_records(...)``, a call given ``caplog`` itself, such as a helper filtering its records, or
a name assigned from one of them in the same function) and is negative
(``not ...``, ``... not in ...``, ``== []``, ``== ()``, ``== ''``, ``== 0``), in a function that
never calls ``caplog.at_level`` or ``caplog.set_level``, itself or through a helper of the same
file that it gives caplog to. Every such test names its level, even for a WARNING message, so
the level a check relies on is written beside it, not borrowed from the command line.

What it cannot see: a level too high for the message (``at_level('WARNING')`` around an INFO
check; the reader sees the level and the message side by side), a level set where the act is not
(after the act, or in a fixture: no fixture sets one today), the fixture under another name than
``caplog``, a negative check that is not an ``assert`` (``if ...: pytest.fail(...)``), a name
derived from caplog through an attribute or another object holding it, and a helper's level
when the helper is in another file (it is then taken to set none: the test names its own).

A same-file helper given caplog that sets a level anywhere is accepted as setting it for the
test's check, even when it sets it only on some paths, on another logger, or around its own
block rather than the test's act, and so is any function sharing its name (a method and a module
function alike). The helper must set the level around the act whose records the test checks;
the scan trusts that it does. ``KNOWN_GAPS_SOURCE`` holds one vacuous test of each kind, which
the scan does not flag.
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
    'a negative caplog assertion needs caplog.set_level(<the message level>, logger=<its '
    'logger>) for the test, or caplog.at_level(...) around the act: the suite runs at WARNING, '
    'so a lower record is never made and the check passes whatever happens'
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
        # A helper given caplog reads it: _tracebacks_shown(caplog)
        if isinstance(child, ast.Call) and _gives_caplog(child):
            return True
    return False


def _gives_caplog(call: ast.Call) -> bool:
    """Tell whether a call is given the caplog fixture itself, by position or keyword.

    Returns:
        True when it is.

    """
    return any(
        isinstance(argument, ast.Name) and argument.id == CAPLOG_NAME
        for argument in (*call.args, *(keyword.value for keyword in call.keywords))
    )


def _called_name(call: ast.Call) -> str | None:
    """Return the name a call is made through: ``helper(...)`` or ``self.helper(...)``.

    Returns:
        The name, or None for any other callee.

    """
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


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


def _sets_the_level(*, nodes: list[ast.AST], level_setting_helpers: frozenset[str]) -> bool:
    """Tell whether a function sets caplog's level, itself or through a helper of its file.

    Args:
        nodes: The function's own nodes.
        level_setting_helpers: The names of the file's functions that set the level.

    Returns:
        True when it calls caplog.at_level or caplog.set_level, or gives caplog to one of the
        helpers.

    """
    return any(
        (
            isinstance(node, ast.Attribute)
            and node.attr in CAPLOG_LEVEL_SETTERS
            and isinstance(node.value, ast.Name)
            and node.value.id == CAPLOG_NAME
        )
        or (
            isinstance(node, ast.Call)
            and _gives_caplog(node)
            and _called_name(node) in level_setting_helpers
        )
        for node in nodes
    )


def _level_setting_helpers(
    functions: list[ast.FunctionDef | ast.AsyncFunctionDef],
) -> frozenset[str]:
    """Return the names of a file's functions that set caplog's level, through helpers too.

    Returns:
        The names, followed through helpers calling helpers until nothing changes.

    """
    helpers: frozenset[str] = frozenset()
    while True:
        more = frozenset(
            function.name
            for function in functions
            if _sets_the_level(nodes=_own_nodes(function), level_setting_helpers=helpers)
        )
        if more <= helpers:
            return helpers
        helpers |= more


def negative_assertions_without_a_level(*, source: str) -> list[int]:
    """Return the line of each negative caplog assertion in a function that sets no level.

    Returns:
        The lines, sorted.

    """
    lines: list[int] = []
    functions = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    level_setting_helpers = _level_setting_helpers(functions)
    for function in functions:
        nodes = _own_nodes(function)
        if _sets_the_level(nodes=nodes, level_setting_helpers=level_setting_helpers):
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


def test_a_helper_given_caplog(caplog):
    act()
    assert not tracebacks_shown(caplog)
    assert warnings(records=caplog) == []


def logged_info(caplog):
    with caplog.at_level('INFO', logger='game.engine'):
        act()
    return [record.getMessage() for record in caplog.records]


def test_a_helper_that_sets_the_level(caplog):
    messages = logged_info(caplog)
    assert not any('x' in message for message in messages)


def test_a_level_set_only_in_a_nested_function(caplog):
    def helper():
        caplog.set_level('DEBUG')

    act()
    assert 'Auditing ' not in caplog.text
"""


def test_the_scan_finds_every_negative_assertion_without_a_level():
    """The guard can fail: each negative form is found, a set level or a positive check is not."""
    assert negative_assertions_without_a_level(source=PLANTED_SOURCE) == [
        3,
        8,
        13,
        20,
        25,
        47,
        48,
        67,
    ]


# Known gaps (re-review 2): a same-file helper given caplog is trusted to set the level for the
# test's check, whatever it really does. Each test below is vacuous at WARNING (its INFO message
# is never captured), and the scan accepts it. Written down so the limit is seen; the guard was
# deliberately not tightened (review of the WARNING default, 2026-12-18).
KNOWN_GAPS_SOURCE = """\
import logging

LOG = logging.getLogger('game.engine')


def level_on_one_path(caplog, *, quiet):
    if not quiet:
        caplog.set_level('INFO', logger='game.engine')


def test_a_helper_that_sets_the_level_only_on_another_path(caplog):
    level_on_one_path(caplog, quiet=True)
    LOG.info('Auditing x')
    assert 'Auditing ' not in caplog.text


def level_on_another_logger(caplog):
    caplog.set_level('INFO', logger='game.replay')


def test_a_helper_that_sets_the_level_on_another_logger(caplog):
    level_on_another_logger(caplog)
    LOG.info('Auditing x')
    assert 'Auditing ' not in caplog.text


def level_around_its_own_block(caplog):
    with caplog.at_level('INFO', logger='game.engine'):
        pass


def test_a_helper_whose_level_covers_only_its_own_block(caplog):
    level_around_its_own_block(caplog)
    LOG.info('Auditing x')
    assert 'Auditing ' not in caplog.text


class Quiet:
    def quiet(self, caplog):
        caplog.set_level('INFO', logger='game.engine')


def quiet(caplog):
    return caplog


def test_a_helper_named_like_one_that_sets_the_level(caplog):
    quiet(caplog)
    LOG.info('Auditing x')
    assert 'Auditing ' not in caplog.text
"""


def test_the_scan_accepts_a_helpers_level_on_any_path_logger_or_block():
    """Documented misses: a helper's level is trusted on every path, logger and scope, by name."""
    assert negative_assertions_without_a_level(source=KNOWN_GAPS_SOURCE) == []
