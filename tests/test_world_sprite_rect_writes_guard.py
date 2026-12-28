"""No test writes the rect of a world sprite: its position is ``world_x``/``world_y``.

A sprite with ``COORDINATE_SPACE = CoordinateSpace.WORLD`` keeps its position as float
``world_x``/``world_y`` and the engine is the only writer of its ``rect`` (CLAUDE.md, World
Space): ``position_world_sprites`` rebuilds the rect from the world position before every
render. A test that writes ``ball.rect.x = ...`` to place or separate a ball therefore changes
nothing the ball moves from, and the test checks less than it claims: the multi-ball simulation
tests started every ball at its serve position, not at the position they drew, until they were
fixed (plans/future-work.md; bugs/2026-12-28-multi-ball-tests-wrote-the-rect-of-world-balls.md).

This scans every Python file under the engine's ``tests/`` and each member's ``tests/`` (test
modules, conftests and their helper modules) and fails naming the file and line of any write to
``<world sprite>.rect`` (an assignment or augmented assignment of the rect or any of its
attributes, or an in-place rect method such as ``move_ip``). Place a world sprite with
``world_x``/``world_y`` (``tests/game_objects/ball_helpers.py``: ``place_ball``,
``place_ball_center``, ``separate_balls``) and read it where it is drawn with ``drawn_position``.

What counts as a world sprite is read from the source, not guessed from a name:

- a class whose body sets ``COORDINATE_SPACE = CoordinateSpace.WORLD`` anywhere under ``src/``
  outside the tests, and every class that derives from one (by name);
- a name or attribute bound to a call of such a class, or of a function whose result is one (a
  function returning a name that holds one: ``make_ball``), or annotated with such a class;
- a list built from them (``balls = [BallSprite() ...]``, ``balls.append(ball)``), its elements
  (``balls[i]``) and the loop variable of a loop over it;
- a function's parameter, when a call to that function in the same file passes a world sprite
  there (``_handle_elastic_collision(balls[i], balls[j])``), and a name assigned from any of these.

Where the rule stops: the scan is static. It misses a world sprite reached only at run time
(``getattr`` with a computed name, a sprite a fixture hands in with no mention of its class in
the file, a list built from another module's helper), and a name bound in one file but written in
another. A test that must show what a stale rect does (a last frame's place the engine has not yet
repositioned) writes the rect of a sprite that is not a world sprite, or runs the engine's own
frame; there is no allow list here, so the list can not grow.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests.ast_scanning import PROJECT_ROOT, SKIPPED_FOLDERS

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# Rect methods that change the rect where it is
IN_PLACE_RECT_METHODS = frozenset({'move_ip', 'inflate_ip', 'clamp_ip', 'update', 'scale_by'})


def _tail(*, node: ast.expr) -> str | None:
    """Return the identifier an expression ends in: ``name`` or ``owner.attribute``'s attribute."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_world_class_body(*, node: ast.ClassDef) -> bool:
    """Return whether a class body sets COORDINATE_SPACE to the world space."""
    for statement in node.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == 'COORDINATE_SPACE'
            for target in statement.targets
        ):
            return 'WORLD' in ast.unparse(statement.value)
    return False


def _source_files(*, folder: Path) -> list[Path]:
    """Return every Python file under a folder, skipping tool caches and installed packages."""
    return sorted(
        path for path in folder.rglob('*.py') if not SKIPPED_FOLDERS.intersection(path.parts)
    )


def world_class_names() -> frozenset[str]:
    """Return the names of the world sprite classes under src/, outside the tests.

    A class counts when its body sets ``COORDINATE_SPACE`` to ``CoordinateSpace.WORLD`` or a base
    of it (by the base's last name) does, to a fixed point.
    """
    bases_by_class: dict[str, set[str]] = {}
    world: set[str] = set()
    for path in _source_files(folder=PROJECT_ROOT / 'src'):
        if 'tests' in path.relative_to(PROJECT_ROOT).parts:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if _is_world_class_body(node=node):
                world.add(node.name)
            bases_by_class.setdefault(node.name, set()).update(
                tail for base in node.bases if (tail := _tail(node=base)) is not None
            )
    grew = True
    while grew:
        grew = False
        for name, bases in bases_by_class.items():
            if name not in world and bases & world:
                world.add(name)
                grew = True
    return frozenset(world)


def _test_folders() -> list[Path]:
    """Return the engine's tests folder and every member's."""
    folders = [PROJECT_ROOT / 'tests']
    folders.extend(
        folder
        for folder in (PROJECT_ROOT / 'src').rglob('tests')
        if folder.is_dir() and not SKIPPED_FOLDERS.intersection(folder.parts)
    )
    return folders


def files_under_the_tests_folders() -> list[Path]:
    """Return every Python file of the engine's tests and of each member's."""
    return sorted({path for folder in _test_folders() for path in _source_files(folder=folder)})


Key = tuple[int, str] | str
Scope = ast.AST


def _scopes(*, tree: ast.Module) -> list[tuple[int, list[ast.AST]]]:
    """Split a module into scopes: each outermost function (with what nests in it), then the rest.

    Returns:
        (scope number, the nodes in it) for each scope; the module level (class bodies included)
        is scope 0.
    """
    scopes: list[tuple[int, list[ast.AST]]] = [(0, [])]

    def visit(*, node: ast.AST, scope_index: int) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and scope_index == 0:
                scopes.append((len(scopes), []))
                scopes[-1][1].append(child)
                visit(node=child, scope_index=scopes[-1][0])
            else:
                scopes[scope_index][1].append(child)
                visit(node=child, scope_index=scope_index)

    visit(node=tree, scope_index=0)
    return scopes


class _WorldNames:
    """The world sprites and lists of them a module's source names, found to a fixed point.

    A plain name belongs to the function it is in (a ``ball`` in one test says nothing of a
    ``ball`` in another); an attribute (``self.balls``) is shared by the whole module.
    """

    def __init__(
        self, *, tree: ast.Module, world_classes: frozenset[str], factories: frozenset[str]
    ):
        self.constructors = world_classes | factories
        self.world_classes = world_classes
        self.sprites: set[Key] = set()
        self.collections: set[Key] = set()
        self.scope_of: dict[int, int] = {}
        self.nodes: list[ast.AST] = []
        self.functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self.function_scope: dict[str, int] = {}
        for scope_index, members in _scopes(tree=tree):
            for node in members:
                self.scope_of[id(node)] = scope_index
                self.nodes.append(node)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.functions.setdefault(node.name, node)
                    self.function_scope.setdefault(node.name, scope_index)
        self._scope_by_node = self._scope_of_every_node(tree=tree)
        grew = True
        while grew:
            before = (len(self.sprites), len(self.collections))
            for node in self.nodes:
                self._collect(node=node)
            grew = before != (len(self.sprites), len(self.collections))

    def _collect(self, *, node: ast.AST) -> None:
        match node:
            case ast.Assign():
                self._collect_assign(node)
            case ast.AnnAssign():
                self._collect_annotated_assign(node)
            case ast.NamedExpr():
                self._collect_named_expression(node)
            case ast.For() | ast.AsyncFor() | ast.comprehension():
                self._collect_loop(node)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self._collect_function(node)
            case ast.Call():
                self._collect_call(node)
            case _:
                return

    @staticmethod
    def _scope_of_every_node(*, tree: ast.Module) -> dict[int, int]:
        scope_by_node: dict[int, int] = {}
        for scope_index, members in _scopes(tree=tree):
            for member in members:
                for node in ast.walk(member):
                    # Scope 0 comes first and holds the classes: a method's own scope overwrites it
                    scope_by_node[id(node)] = scope_index
        return scope_by_node

    def _key(self, *, node: ast.expr, scope: int) -> Key | None:
        if isinstance(node, ast.Name):
            return (scope, node.id)
        if isinstance(node, ast.Attribute):
            return node.attr
        return None

    def _scope(self, *, node: ast.AST) -> int:
        return self._scope_by_node.get(id(node), 0)

    def is_sprite(self, *, node: ast.expr, scope: int | None = None) -> bool:
        """Return whether an expression is a world sprite."""
        scope = self._scope(node=node) if scope is None else scope
        if isinstance(node, ast.Call):
            return _tail(node=node.func) in self.constructors
        if isinstance(node, ast.Subscript):
            return self.is_collection(node=node.value, scope=scope)
        return self._key(node=node, scope=scope) in self.sprites

    def is_collection(self, *, node: ast.expr, scope: int | None = None) -> bool:
        """Return whether an expression is a list of world sprites."""
        scope = self._scope(node=node) if scope is None else scope
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return bool(node.elts) and all(
                self.is_sprite(node=item, scope=scope) for item in node.elts
            )
        if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return self.is_sprite(node=node.elt, scope=scope)
        return self._key(node=node, scope=scope) in self.collections

    def _bind(self, *, target: ast.expr, value: ast.expr, scope: int) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts):
                for sub_target, sub_value in zip(target.elts, value.elts, strict=True):
                    self._bind(target=sub_target, value=sub_value, scope=scope)
            return
        key = self._key(node=target, scope=scope)
        if key is None:
            return
        if self.is_sprite(node=value, scope=scope):
            self.sprites.add(key)
        elif self.is_collection(node=value, scope=scope):
            self.collections.add(key)

    def _annotated_as_world(self, *, annotation: ast.expr | None) -> bool:
        if annotation is None:
            return False
        return any(
            (isinstance(part, ast.Name) and part.id in self.world_classes)
            or (
                isinstance(part, ast.Constant)
                and isinstance(part.value, str)
                and any(name in part.value for name in self.world_classes)
            )
            for part in ast.walk(annotation)
        )

    def _collect_assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._bind(target=target, value=node.value, scope=self._scope(node=node))

    def _collect_annotated_assign(self, node: ast.AnnAssign) -> None:
        scope = self._scope(node=node)
        key = self._key(node=node.target, scope=scope)
        if key is not None and self._annotated_as_world(annotation=node.annotation):
            self.sprites.add(key)
        elif node.value is not None:
            self._bind(target=node.target, value=node.value, scope=scope)

    def _collect_named_expression(self, node: ast.NamedExpr) -> None:
        self._bind(target=node.target, value=node.value, scope=self._scope(node=node))

    def _collect_loop(self, node: ast.For | ast.AsyncFor | ast.comprehension) -> None:
        scope = self._scope(node=node)
        key = self._key(node=node.target, scope=scope)
        if key is not None and self.is_collection(node=node.iter, scope=scope):
            self.sprites.add(key)

    def _collect_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        scope = self.function_scope.get(node.name, self._scope(node=node))
        for argument in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            if self._annotated_as_world(annotation=argument.annotation):
                self.sprites.add((scope, argument.arg))

    def _collect_call(self, node: ast.Call) -> None:
        scope = self._scope(node=node)
        function = node.func
        if isinstance(function, ast.Attribute) and node.args:
            # Appending a world sprite makes the list one; extending it with a list does too
            owner = self._key(node=function.value, scope=scope)
            adds = function.attr in {'append', 'add', 'insert'} and self.is_sprite(
                node=node.args[-1], scope=scope
            )
            extends = function.attr == 'extend' and self.is_collection(
                node=node.args[0], scope=scope
            )
            if owner is not None and (adds or extends):
                self.collections.add(owner)
        called = _tail(node=function)
        definition = self.functions.get(called) if called is not None else None
        if definition is not None:
            self._pass_arguments(node=node, definition=definition, scope=scope)

    def _pass_arguments(
        self,
        *,
        node: ast.Call,
        definition: ast.FunctionDef | ast.AsyncFunctionDef,
        scope: int,
    ) -> None:
        """Make the parameters of a function defined in this file hold what a call passes."""
        callee_scope = self.function_scope[definition.name]
        parameters = [*definition.args.posonlyargs, *definition.args.args]
        if (
            parameters
            and parameters[0].arg in {'self', 'cls'}
            and isinstance(node.func, ast.Attribute)
        ):
            parameters = parameters[1:]
        passed = list(zip((parameter.arg for parameter in parameters), node.args, strict=False))
        accepted = {parameter.arg for parameter in (*parameters, *definition.args.kwonlyargs)}
        passed.extend(
            (keyword.arg, keyword.value) for keyword in node.keywords if keyword.arg in accepted
        )
        for name, argument in passed:
            if self.is_sprite(node=argument, scope=scope):
                self.sprites.add((callee_scope, name))
            elif self.is_collection(node=argument, scope=scope):
                self.collections.add((callee_scope, name))


def _factory_names(*, trees: list[ast.Module], world_classes: frozenset[str]) -> frozenset[str]:
    """Return the names of the test helper functions that return a world sprite.

    A function is a factory when it returns a world class's call, or a name bound to one in it,
    to a fixed point across every file (so a factory built on a factory counts).
    """
    factories: set[str] = set()
    grew = True
    while grew:
        grew = False
        for tree in trees:
            names = _WorldNames(
                tree=tree, world_classes=world_classes, factories=frozenset(factories)
            )
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if node.name not in factories and any(
                    isinstance(statement, ast.Return)
                    and statement.value is not None
                    and names.is_sprite(node=statement.value)
                    for statement in ast.walk(node)
                ):
                    factories.add(node.name)
                    grew = True
    return frozenset(factories)


def _rect_of(*, node: ast.expr) -> ast.expr | None:
    """Return the owner of the ``rect`` a target or receiver names, else None.

    ``ball.rect`` and ``ball.rect.x`` both name ``ball``'s rect.
    """
    if isinstance(node, ast.Attribute):
        if node.attr == 'rect':
            return node.value
        if isinstance(node.value, ast.Attribute) and node.value.attr == 'rect':
            return node.value.value
    return None


def _flattened(*, targets: list[ast.expr]) -> list[ast.expr]:
    """Return the targets with each tuple or list target replaced by what it unpacks into."""
    flat: list[ast.expr] = []
    for target in targets:
        if isinstance(target, (ast.Tuple, ast.List)):
            flat.extend(_flattened(targets=list(target.elts)))
        else:
            flat.append(target)
    return flat


def rect_writes(
    *, source: str, world_classes: frozenset[str], factories: frozenset[str]
) -> list[tuple[int, str]]:
    """Return the (line, source text) of each write to a world sprite's rect in a module."""
    tree = ast.parse(source)
    names = _WorldNames(tree=tree, world_classes=world_classes, factories=factories)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Call)):
            continue
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        elif isinstance(node.func, ast.Attribute) and node.func.attr in IN_PLACE_RECT_METHODS:
            targets = [node.func.value]
        for part in _flattened(targets=targets):
            owner = _rect_of(node=part)
            if owner is not None and names.is_sprite(node=owner):
                found.append((node.lineno, ast.unparse(node)))
    return found


def world_sprite_rect_writes() -> list[str]:
    """Return one line for each write to a world sprite's rect under the tests folders."""
    world_classes = world_class_names()
    sources = {path: path.read_text() for path in files_under_the_tests_folders()}
    # Only a file that names a world class (or a helper that returns one) can hold such a write
    relevant = {
        path: source
        for path, source in sources.items()
        if any(name in source for name in world_classes)
    }
    factories = _factory_names(
        trees=[ast.parse(source) for source in relevant.values()], world_classes=world_classes
    )
    candidates = {
        path: source
        for path, source in sources.items()
        if any(name in source for name in world_classes | factories)
    }
    return [
        f'{path.relative_to(PROJECT_ROOT)}:{line}: {text}'
        for path, source in candidates.items()
        for line, text in rect_writes(
            source=source, world_classes=world_classes, factories=factories
        )
    ]


def test_no_test_writes_the_rect_of_a_world_sprite():
    """Every test places a world sprite by world_x/world_y, never by its rect."""
    writes = world_sprite_rect_writes()
    assert not writes, (
        "a world sprite's rect is written only by the engine (position_world_sprites): set "
        'world_x/world_y (tests/game_objects/ball_helpers.py: place_ball, place_ball_center, '
        'separate_balls) and read the drawn rect through drawn_position:\n' + '\n'.join(writes)
    )


def test_the_world_sprite_classes_are_found():
    """The scan knows the ball and a subclass of a world class, or it would find nothing."""
    world_classes = world_class_names()
    assert {'BallSprite', 'GhostSprite', 'SpawnedSprite'} <= world_classes


@pytest.mark.parametrize(
    ('source', 'expected_lines'),
    [
        pytest.param(
            'ball = BallSprite()\nball.rect.x = 5\n', [2], id='attribute-of-a-constructed-ball'
        ),
        pytest.param('ball = BallSprite()\nball.rect = None\n', [2], id='the-rect-itself'),
        pytest.param('ball = BallSprite()\nball.rect.x += 5\n', [2], id='augmented'),
        pytest.param('ball = BallSprite()\nball.rect.move_ip(1, 2)\n', [2], id='in-place-method'),
        pytest.param(
            'balls = []\nballs.append(BallSprite())\nfor ball in balls:\n    ball.rect.y = 1\n',
            [4],
            id='loop-over-a-list-built-by-append',
        ),
        pytest.param(
            'balls = [BallSprite() for _ in range(3)]\nballs[1].rect.centerx = 3\n',
            [2],
            id='element-of-a-list-comprehension',
        ),
        pytest.param(
            'def push(ball1, ball2):\n    ball1.rect.x -= 1\n\n'
            'first = BallSprite()\npush(first, BallSprite())\n',
            [2],
            id='parameter-a-call-in-the-file-passes-a-ball-to',
        ),
        pytest.param(
            'def push(*, ball):\n    ball.rect.x = 1\n\npush(ball=BallSprite())\n',
            [2],
            id='keyword-parameter',
        ),
        pytest.param(
            'def make():\n    ball = BallSprite()\n    return ball\n\nmade = make()\n'
            'made.rect.x = 1\n',
            [6],
            id='result-of-a-factory-in-the-file',
        ),
        pytest.param(
            'def one():\n    ball = BallSprite()\n\ndef two():\n'
            '    ball = Marker()\n    ball.rect.x = 1\n',
            [],
            id='a-name-in-another-function-is-not-this-one',
        ),
        pytest.param(
            'def place(ball: BallSprite):\n    ball.rect.x = 1\n', [2], id='annotated-parameter'
        ),
        pytest.param(
            'ball = BallSprite()\nball.rect.x, ball.rect.y = 1, 2\n', [2, 2], id='tuple-target'
        ),
        pytest.param('ball = BallSprite()\nball.world_x = 5\n', [], id='world-position-is-right'),
        pytest.param('marker = PlainSprite()\nmarker.rect.x = 5\n', [], id='not-a-world-sprite'),
        pytest.param('ball = BallSprite()\nx = ball.rect.x\n', [], id='reading-is-fine'),
    ],
)
def test_rect_writes_names_each_write_to_a_world_sprites_rect(source, expected_lines):
    """The scan reports exactly the lines that write a world sprite's rect."""
    world_classes = frozenset({'BallSprite'})
    factories = _factory_names(trees=[ast.parse(source)], world_classes=world_classes)
    found = rect_writes(source=source, world_classes=world_classes, factories=factories)
    assert [line for line, _text in found] == expected_lines


def test_factories_found_across_files():
    """A helper that returns a world sprite makes the name it is assigned to a world sprite."""
    trees = [
        ast.parse('def make_ball():\n    ball = BallSprite()\n    return ball\n'),
        ast.parse('def make_two():\n    return make_ball()\n'),
    ]
    assert _factory_names(trees=trees, world_classes=frozenset({'BallSprite'})) == {
        'make_ball',
        'make_two',
    }
