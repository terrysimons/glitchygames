"""Tests for the named strategy registry."""

from __future__ import annotations

import pydantic
import pytest

from glitchygames.lighting.strategies import RegisteredStrategy, StrategyRegistry


class FlatParameters(pydantic.BaseModel):
    """A stand-in strategy parameter model."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    flatness: float = 0.0


def flat_function(value: float) -> float:
    """Return the value unchanged.

    Returns:
        float: The value.

    """
    return value


def test_a_strategy_is_found_by_name_with_its_parameter_schema():
    """A registered strategy is found by name and exposes its parameter schema."""
    registry = StrategyRegistry(
        strategies=(
            RegisteredStrategy(name='flat', parameters=FlatParameters, function=flat_function),
            RegisteredStrategy(name='other', parameters=FlatParameters, function=flat_function),
        )
    )

    strategy = registry.get(name='flat')

    assert strategy.name == 'flat'
    assert strategy.function is flat_function
    assert 'flatness' in strategy.parameters.model_json_schema()['properties']
    assert registry.names() == ('flat', 'other')


def test_an_unknown_strategy_names_the_known_ones():
    """The error for an unknown name lists the known names."""
    registry = StrategyRegistry().with_strategy(
        name='flat', parameters=FlatParameters, function=flat_function
    )

    with pytest.raises(KeyError, match=r"'missing'.*'flat'"):
        registry.get(name='missing')


def test_a_name_registers_once():
    """A repeated name is refused, whether added later or given at construction."""
    registry = StrategyRegistry().with_strategy(
        name='flat', parameters=FlatParameters, function=flat_function
    )

    with pytest.raises(ValueError, match='already registered'):
        registry.with_strategy(name='flat', parameters=FlatParameters, function=flat_function)
    strategy = registry.get(name='flat')
    with pytest.raises(pydantic.ValidationError, match='already registered'):
        StrategyRegistry(strategies=(strategy, strategy))


def test_a_registry_is_frozen_and_adding_returns_a_new_one():
    """A registry never changes: with_strategy returns a new registry, the original unchanged."""
    empty = StrategyRegistry()

    added = empty.with_strategy(name='flat', parameters=FlatParameters, function=flat_function)

    assert empty.names() == ()
    assert added.names() == ('flat',)
    with pytest.raises(pydantic.ValidationError, match='frozen'):
        empty.strategies = added.strategies
