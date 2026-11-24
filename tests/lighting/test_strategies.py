"""Tests for the named strategy registry."""

from __future__ import annotations

import pydantic
import pytest

from glitchygames.lighting.strategies import StrategyRegistry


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
    registry = StrategyRegistry()
    registry.register(name='flat', parameters=FlatParameters, function=flat_function)
    registry.register(name='other', parameters=FlatParameters, function=flat_function)

    strategy = registry.get(name='flat')

    assert strategy.name == 'flat'
    assert strategy.function is flat_function
    assert 'flatness' in strategy.parameters.model_json_schema()['properties']
    assert registry.names() == ('flat', 'other')


def test_an_unknown_strategy_names_the_known_ones():
    """The error for an unknown name lists the known names."""
    registry = StrategyRegistry()
    registry.register(name='flat', parameters=FlatParameters, function=flat_function)

    with pytest.raises(KeyError, match=r"'missing'.*'flat'"):
        registry.get(name='missing')


def test_a_name_registers_once():
    """A repeated name is refused."""
    registry = StrategyRegistry()
    registry.register(name='flat', parameters=FlatParameters, function=flat_function)

    with pytest.raises(ValueError, match='already registered'):
        registry.register(name='flat', parameters=FlatParameters, function=flat_function)
