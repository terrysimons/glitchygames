"""Tests for RevalidatingModel: copies never carry cached values, for every model in the package."""

from __future__ import annotations

import functools
import importlib
import inspect
from pathlib import Path

import pydantic
import pytest

import glitchygames
from glitchygames.lighting.revalidating_model import RevalidatingModel


class _Doubled(RevalidatingModel):
    """A model caching a property worked out from its field."""

    value: int = pydantic.Field(ge=0)

    @functools.cached_property
    def doubled(self) -> int:
        """Twice the value.

        Returns:
            int: The doubled value.

        """
        return self.value * 2


@pytest.mark.parametrize('copy_depth', ['shallow', 'deep'])
def test_a_copy_with_an_update_works_its_cached_values_out_afresh(copy_depth: str) -> None:
    """The copy's cached property follows its own fields, not the original's."""
    original = _Doubled(value=1)
    assert original.doubled == 2

    copied = original.model_copy(update={'value': 5}, deep=copy_depth == 'deep')

    assert 'doubled' not in vars(copied)
    assert copied.doubled == 10
    assert original.doubled == 2


@pytest.mark.parametrize('copy_depth', ['shallow', 'deep'])
def test_a_plain_copy_is_equal_and_caches_nothing_yet(copy_depth: str) -> None:
    """A copy without an update equals the original and starts with no cached values."""
    original = _Doubled(value=3)
    assert original.doubled == 6

    copied = original.model_copy(deep=copy_depth == 'deep')

    assert copied == original
    assert copied is not original
    assert 'doubled' not in vars(copied)


def test_an_update_is_validated() -> None:
    """An update goes through validation, unlike pydantic's own copy."""
    with pytest.raises(pydantic.ValidationError):
        _Doubled(value=1).model_copy(update={'value': -1})


def _models_with_cached_properties() -> dict[str, type[pydantic.BaseModel]]:
    """Find every glitchygames pydantic model that has a functools.cached_property.

    Every engine module whose source mentions `cached_property` is imported first, so each class
    defining one is loaded; the walk then covers every loaded glitchygames model, subclasses
    defined elsewhere included.

    Returns:
        dict[str, type[pydantic.BaseModel]]: The models, by qualified name.

    """
    package_root = Path(glitchygames.__file__).parent
    for path in sorted(package_root.rglob('*.py')):
        if 'cached_property' in path.read_text(encoding='utf-8'):
            parts = path.relative_to(package_root.parent).with_suffix('').parts
            module_name = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
            importlib.import_module(module_name)
    found: dict[str, type[pydantic.BaseModel]] = {}
    pending: list[type[pydantic.BaseModel]] = [pydantic.BaseModel]
    seen: set[type[pydantic.BaseModel]] = set()
    while pending:
        model = pending.pop()
        for subclass in model.__subclasses__():
            if subclass in seen:
                continue
            seen.add(subclass)
            pending.append(subclass)
            if not subclass.__module__.startswith('glitchygames.'):
                continue
            if any(
                isinstance(member, functools.cached_property)
                for klass in inspect.getmro(subclass)
                for member in vars(klass).values()
            ):
                found[f'{subclass.__module__}.{subclass.__qualname__}'] = subclass
    return found


def test_every_model_with_a_cached_property_is_copied_through_validation() -> None:
    """The defect class: a pydantic copy keeps cached properties, giving stale keys.

    Every glitchygames pydantic model caching a property must stand on RevalidatingModel and keep
    its model_copy.
    """
    models = _models_with_cached_properties()

    unsafe = sorted(
        name
        for name, model in models.items()
        if not issubclass(model, RevalidatingModel)
        or model.model_copy is not RevalidatingModel.model_copy
    )

    assert models, 'the walk found no model at all: it is not looking'
    assert 'glitchygames.lighting.pipeline.LightingSettings' in models
    assert unsafe == []


def test_only_lighting_models_cache_properties_so_far() -> None:
    """The models the invariant covers today all live in lighting/ (report any other)."""
    outside = sorted(
        name
        for name in _models_with_cached_properties()
        if not name.startswith('glitchygames.lighting.')
    )

    assert outside == []
