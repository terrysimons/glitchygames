"""No module in the engine or a member draws randomness a run's master seed does not control.

Gameplay randomness goes through ``random_stream``/``numpy_stream`` (glitchygames/randomness.py),
so a seed reproduces a run. The scan reads the engine's and every workspace member's source
(tests/workspace_sources.py reads the members from the workspace), so it is a test of this
repository; moved here unchanged from tests/test_randomness.py (Part 3, Stage D, Task D9 fix
round 1), which tests the engine's streams alone.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests.ast_scanning import (
    PROJECT_ROOT,
    dynamic_import_name,
    import_bindings,
    qualified_name,
    repository_test_files,
)
from tests.workspace_sources import scanned_source_files, write_project_with_member_module

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# Modules in the package allowed to use unseeded randomness, and why. randomness.py draws
# the master seed itself when no --random-seed is given; replay/tools/compare.py draws a token
# for security, not gameplay (each --compare-trace child proves itself with it).
UNSEEDED_RANDOMNESS_ALLOWED_MODULES: dict[str, str] = {
    'randomness.py': 'draws the master seed from secrets when no --random-seed is given',
    'testing/regressed_seeds.py': (
        "draws a seeded test's fresh case from the system in a plain run (a test's seed, never "
        'gameplay; a driver comparison derives it from its key instead)'
    ),
    'replay/tools/compare.py': (
        "draws each frame stream's token from secrets (a loopback connection proves it is "
        "OLD's child; never gameplay, never replayed)"
    ),
}

OFFENDING_RANDOMNESS_SOURCE = """\
import os
import random
import random as r
import secrets
import uuid
from random import Random, SystemRandom, uniform

import numpy as np
import numpy.random as npr
from numpy import random as nr
from numpy.random import default_rng

token = secrets.token_hex(8)
system_random = random.SystemRandom()
unseeded_random = random.Random()
global_draw = random.uniform(-1.0, 1.0)
unseeded_generator = np.random.default_rng()
legacy_draw = np.random.random()
aliased_draw = r.uniform(0, 1)
aliased_system_random = r.SystemRandom()
aliased_module_generator = npr.default_rng()
from_imported_module_generator = nr.default_rng()
bare_generator = default_rng()
bare_unseeded_random = Random()
none_seeded_generator = default_rng(None)
none_seeded_random = Random(x=None)
entropy_bytes = os.urandom(4)
random_identifier = uuid.uuid4()
host_time_identifier = uuid.uuid1()
dynamic_draw = __import__('random').random()
bare_uniform = uniform(0, 1)
seeded_random = random.Random(4)
seeded_generator = np.random.default_rng(4)
seeded_bare_random = Random(5)
seeded_bare_generator = default_rng(seed=6)
seeded_aliased_generator = npr.default_rng(7)
name_based_identifier = uuid.uuid5(uuid.NAMESPACE_DNS, 'example')
working_directory = os.getcwd()
"""

# Modules whose import bindings the scan follows (aliases, from-imports, __import__)
WATCHED_MODULES = frozenset({'numpy', 'numpy.random', 'os', 'random', 'secrets', 'uuid'})

# Fully qualified names that are unseeded wherever they are used (called or passed around)
UNSEEDED_NAMES = frozenset({'os.urandom', 'uuid.uuid1', 'uuid.uuid4'})

# Seedable constructors: unseeded when the seed is missing or a literal None
SEEDABLE_CONSTRUCTORS = {'random.Random': 'x', 'numpy.random.default_rng': 'seed'}


def _is_unseeded_name(reference_name: str) -> bool:
    # random.Random is the seedable generator; every other random.<name> is the global
    # generator or system entropy
    if reference_name.startswith('random.') and reference_name != 'random.Random':
        return True
    return reference_name in UNSEEDED_NAMES or reference_name.endswith('.SystemRandom')


def _has_seed(node: ast.Call, *, seed_keyword: str) -> bool:
    """Report whether a call passes a seed that is not a literal None."""
    seed_arguments = [*node.args[:1], *(k.value for k in node.keywords if k.arg == seed_keyword)]
    return any(
        not (isinstance(argument, ast.Constant) and argument.value is None)
        for argument in seed_arguments
    )


def _unseeded_randomness_in_import(node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.Import):
        return [f'import {alias.name}' for alias in node.names if alias.name == 'secrets']
    if node.module == 'secrets':
        return ['from secrets import']
    if node.module not in WATCHED_MODULES:
        return []
    return [
        f'from {node.module} import {alias.name}'
        for alias in node.names
        if _is_unseeded_name(f'{node.module}.{alias.name}')
    ]


def _unseeded_randomness_in_call(node: ast.Call, bindings: dict[str, str]) -> str | None:
    imported_module_name = dynamic_import_name(node=node, watched_modules=WATCHED_MODULES)
    if imported_module_name is not None:
        return f"__import__('{imported_module_name}')"
    function_name = qualified_name(
        node=node.func, bindings=bindings, watched_modules=WATCHED_MODULES
    )
    if function_name is None:
        return None
    seed_keyword = SEEDABLE_CONSTRUCTORS.get(function_name)
    if seed_keyword is not None:
        if _has_seed(node, seed_keyword=seed_keyword):
            return None
        return f'{function_name}() without a seed'
    if function_name.startswith('numpy.random.'):
        return f'{function_name}()'
    return None


def _unseeded_randomness_in_reference(
    node: ast.Name | ast.Attribute, bindings: dict[str, str]
) -> str | None:
    reference_name = qualified_name(node=node, bindings=bindings, watched_modules=WATCHED_MODULES)
    if reference_name is not None:
        return reference_name if _is_unseeded_name(reference_name) else None
    if isinstance(node, ast.Attribute) and node.attr == 'SystemRandom':
        return ast.unparse(node)
    return None


def _unseeded_randomness_in_node(node: ast.AST, bindings: dict[str, str]) -> list[str]:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return _unseeded_randomness_in_import(node)
    offender = None
    if isinstance(node, ast.Call):
        offender = _unseeded_randomness_in_call(node, bindings)
    elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
        offender = _unseeded_randomness_in_reference(node, bindings)
    return [] if offender is None else [offender]


def unseeded_randomness(source_path: Path) -> list[str]:
    """List each use of randomness that a run's master seed does not control.

    Names are resolved through the module's imports (``import random as r``, ``from
    numpy.random import default_rng``, ``__import__('random')``), so aliases are caught.
    Reports: any ``secrets`` import; any ``random.<name>`` other than ``random.Random``
    (the global generator's functions, ``SystemRandom``), used or imported; any
    ``SystemRandom`` attribute; ``os.urandom``, ``uuid.uuid1`` and ``uuid.uuid4``;
    ``random.Random()`` and ``numpy.random.default_rng()`` with no seed or a literal None
    seed; any other ``numpy.random`` call; and ``__import__`` of a watched module.

    Not detected: generators seeded from something that is not reproducible, such as
    ``random.Random(time.time())`` or ``default_rng(os.getpid())`` (the scan only checks
    that a seed is given), and imports through ``importlib.import_module``.

    Args:
        source_path: The Python file to scan.

    Returns:
        ``<path>:<line> <what>`` for every use found, in source order.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    return [f'{source_path}:{line} {what}' for line, what in _positioned_unseeded_randomness(tree)]


def _positioned_unseeded_randomness(tree: ast.Module) -> list[tuple[int, str]]:
    """Return each use ``unseeded_randomness`` reports, as its line and what it is, in order."""
    bindings = import_bindings(tree=tree, watched_modules=WATCHED_MODULES)
    positioned_offenders = sorted(
        (node.lineno, node.col_offset, what)
        for node in ast.walk(tree)
        if isinstance(node, (ast.stmt, ast.expr))
        for what in _unseeded_randomness_in_node(node, bindings)
    )
    return [(line, what) for line, _column, what in positioned_offenders]


@pytest.fixture
def offending_randomness_file(tmp_path) -> Path:
    """A module using every kind of randomness the guard rejects, plus seeded and harmless uses.

    Returns:
        The path of the written file.

    """
    source_path = tmp_path / 'offending_randomness.py'
    source_path.write_text(OFFENDING_RANDOMNESS_SOURCE, encoding='utf-8')
    return source_path


def test_package_draws_randomness_only_from_seeded_streams():
    """No module in glitchygames/ or a member package uses randomness the seed does not control.

    Gameplay randomness goes through random_stream / numpy_stream, so a seed reproduces a
    run (replay, golden traces). The allowed modules are listed with their reasons.
    """
    offenders = [
        offender
        for allowlist_key, source_path in scanned_source_files(project_root=PROJECT_ROOT)
        if allowlist_key not in UNSEEDED_RANDOMNESS_ALLOWED_MODULES
        for offender in unseeded_randomness(source_path)
    ]

    assert offenders == []


def test_unseeded_randomness_in_a_member_package_is_reported_under_its_repository_path(tmp_path):
    """The guard's walk reads a member's file: random.random() there is an offender."""
    member_key = write_project_with_member_module(
        project_root=tmp_path, source='import random\n\nroll = random.random()\n'
    )

    offenders = {
        allowlist_key: file_offenders
        for allowlist_key, source_path in scanned_source_files(project_root=tmp_path)
        if allowlist_key not in UNSEEDED_RANDOMNESS_ALLOWED_MODULES
        and (file_offenders := unseeded_randomness(source_path))
    }

    assert list(offenders) == [member_key]
    assert offenders[member_key][0].endswith(':3 random.random')


def test_unseeded_randomness_scan_finds_every_kind(offending_randomness_file):
    """The scan reports each unseeded use, aliased or not, and no seeded one (not vacuous)."""
    path = offending_randomness_file

    unseeded = 'without a seed'
    assert unseeded_randomness(path) == [
        f'{path}:4 import secrets',
        f'{path}:6 from random import SystemRandom',
        f'{path}:6 from random import uniform',
        f'{path}:14 random.SystemRandom',
        f'{path}:15 random.Random() {unseeded}',
        f'{path}:16 random.uniform',
        f'{path}:17 numpy.random.default_rng() {unseeded}',
        f'{path}:18 numpy.random.random()',
        f'{path}:19 random.uniform',
        f'{path}:20 random.SystemRandom',
        f'{path}:21 numpy.random.default_rng() {unseeded}',
        f'{path}:22 numpy.random.default_rng() {unseeded}',
        f'{path}:23 numpy.random.default_rng() {unseeded}',
        f'{path}:24 random.Random() {unseeded}',
        f'{path}:25 numpy.random.default_rng() {unseeded}',
        f'{path}:26 random.Random() {unseeded}',
        f'{path}:27 os.urandom',
        f'{path}:28 uuid.uuid4',
        f'{path}:29 uuid.uuid1',
        f"{path}:30 __import__('random')",
        f'{path}:30 random.random',
        f'{path}:31 random.uniform',
    ]


# The second guard: no drawing test draws its own seed. Beside the first, not in a file of its own:
# it is the same rule (no randomness the run does not control) for the drawing tests, and it
# finds the uses through the first guard's scan, so the two cannot drift apart

# What a drawing test's module may use of what the scan finds: reading or restoring the global
# generator's state draws nothing (a test that saves it and puts it back)
STATE_ONLY_USES = frozenset({'random.getstate', 'random.setstate'})
# A drawing test's module that draws its own seed, and one that takes it from the helper
OWN_SEED_DRAWING_TEST_SOURCE = """\
import os
import random
import secrets

import pytest


def chosen_seed():
    return random.SystemRandom().randrange(2**31)


@pytest.mark.draws_frames
@pytest.mark.parametrize('seed_case', ['random', 7])
def test_plays(seed_case):
    seed = secrets.randbits(32) if seed_case == 'random' else seed_case
    salt = os.urandom(4)
    saved_state = random.getstate()
    random.setstate(saved_state)
    random.Random(seed)
    random.Random()
"""
HELPER_SEED_DRAWING_TEST_SOURCE = """\
import random

import pytest

from glitchygames.testing import regressed_seeds


@pytest.mark.parametrize(
    'seed_case', [pytest.param(case, marks=pytest.mark.draws_frames) for case in [7]]
)
def test_plays(seed_case, request):
    seed = regressed_seeds.resolve_seed(seed_case, node=request.node, saved_in='here')
    random.Random(seed)
"""


def marks_drawing_tests(tree: ast.Module) -> bool:
    """Tell whether a test module marks any test ``draws_frames``.

    A decorator, a class's or the module's ``pytestmark``, or ``pytest.param(..., marks=...)``:
    each spells the marker as an attribute named ``draws_frames``.

    Returns:
        True when the module marks one.

    """
    return any(
        isinstance(node, ast.Attribute) and node.attr == 'draws_frames' for node in ast.walk(tree)
    )


def own_seed_draws_in_drawing_tests(source_path: Path) -> list[str]:
    """List each seed a drawing test's module draws itself instead of through the helper.

    A drawing test (``draws_frames``) runs once per driver in a driver comparison, each run in a
    process of its own: a seed it draws itself is another in each run, so the runs play different
    games and the comparison fails with every test passing
    (bugs/2026-12-16-driver-comparison-compared-two-different-games.md). Its fresh seed comes
    from glitchygames/testing/regressed_seeds.py, the same in every run of a comparison.

    The whole module counts, not only the marked test's body: a test draws its seed in a helper,
    a fixture or a parametrize as often as in its body, and the module's other seeded tests take
    their seeds from the helper too (the owner's rule: every seeded test). What counts is what
    ``unseeded_randomness`` reports (``SystemRandom``, ``secrets``, ``os.urandom``, an unseeded
    ``random.Random()`` or ``default_rng()``, the global generator's draws), less reading or
    restoring the global generator's state, which draws nothing.

    Not detected: a seed drawn in another module the test imports (only test modules and
    conftests are scanned), and a module that marks its tests only through a name holding the
    mark (``drawing = pytest.mark.draws_frames`` counts; ``mark = getattr(...)`` does not).

    Args:
        source_path: A test module or conftest.

    Returns:
        ``<path>:<line> <what>`` for each draw, in source order; none for a module that marks no
        test ``draws_frames``.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    if not marks_drawing_tests(tree):
        return []
    return [
        f'{source_path}:{line} {what}'
        for line, what in _positioned_unseeded_randomness(tree)
        if what not in STATE_ONLY_USES
    ]


def test_no_drawing_test_draws_its_own_seed():
    """Every drawing test's module, the engine's and each member's, takes seeds from the helper."""
    offenders = [
        offender
        for source_path in repository_test_files(project_root=PROJECT_ROOT)
        for offender in own_seed_draws_in_drawing_tests(source_path)
    ]

    assert offenders == [], (
        'a drawing test draws its own seed: take it from glitchygames.testing.regressed_seeds '
        '(seed_cases, resolve_seed), which gives every run of a driver comparison the same seed'
    )


def test_the_drawing_test_scan_reads_the_drawing_tests():
    """Not vacuous: it reads the engine's and the members' tests, and finds marked modules."""
    scanned = repository_test_files(project_root=PROJECT_ROOT)
    marked = [
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in scanned
        if marks_drawing_tests(ast.parse(path.read_text(encoding='utf-8')))
    ]

    assert 'tests/scenes/builtin_scenes/test_pause_screen.py' in marked
    assert 'src/apps/bitmappy/tests/test_bitmappy_undo_redo_expected_behavior.py' in marked


def test_a_planted_drawing_test_that_draws_its_own_seed_is_found(tmp_path):
    """Each own draw is named, in a helper too; reading and restoring the state is not."""
    path = tmp_path / 'test_planted.py'
    path.write_text(OWN_SEED_DRAWING_TEST_SOURCE, encoding='utf-8')

    # secrets is named at its import: every use of it is the module's own draw
    assert own_seed_draws_in_drawing_tests(path) == [
        f'{path}:3 import secrets',
        f'{path}:9 random.SystemRandom',
        f'{path}:16 os.urandom',
        f'{path}:20 random.Random() without a seed',
    ]


def test_the_same_draws_in_a_module_that_draws_nothing_are_left_to_the_first_guard(tmp_path):
    """A module that marks no drawing test is not this guard's (it runs once per run)."""
    path = tmp_path / 'test_planted.py'
    path.write_text(
        OWN_SEED_DRAWING_TEST_SOURCE.replace('@pytest.mark.draws_frames\n', ''), encoding='utf-8'
    )

    assert own_seed_draws_in_drawing_tests(path) == []


def test_a_drawing_test_taking_its_seed_from_the_helper_passes(tmp_path):
    """A case marked on its pytest.param counts as drawing; the helper and a seeded Random pass."""
    path = tmp_path / 'test_helper.py'
    path.write_text(HELPER_SEED_DRAWING_TEST_SOURCE, encoding='utf-8')

    assert marks_drawing_tests(ast.parse(HELPER_SEED_DRAWING_TEST_SOURCE))
    assert own_seed_draws_in_drawing_tests(path) == []
