"""Tests for layered lighting parameters."""

from __future__ import annotations

import pydantic
import pytest

from glitchygames.lighting.parameters import (
    LayeredParameters,
    ParameterLayer,
    ResolvedValue,
)


class ShadingParameters(pydantic.BaseModel):
    """A stand-in stage parameter model."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    flatness: float = pydantic.Field(default=0.0, ge=0.0, le=1.0)
    label: str = 'plain'


def test_a_higher_layer_wins_and_records_its_source():
    """The highest layer sets the value and is named as its source."""
    game_layer = LayeredParameters(defaults=ShadingParameters()).with_layer(
        layer=ParameterLayer.GAME, values={'flatness': 0.5}
    )
    both = game_layer.with_layer(layer=ParameterLayer.AI, values={'flatness': 0.8})

    assert both.resolve().flatness == pytest.approx(0.8)
    assert both.sources() == {'flatness': ParameterLayer.AI}
    assert game_layer.resolve().flatness == pytest.approx(0.5)
    assert game_layer.sources() == {'flatness': ParameterLayer.GAME}


def test_layers_apply_by_rank_not_by_the_order_they_were_added():
    """Rank decides the winner, whichever layer was added first."""
    parameters = (
        LayeredParameters(defaults=ShadingParameters())
        .with_layer(layer=ParameterLayer.AI, values={'flatness': 0.8})
        .with_layer(layer=ParameterLayer.GAME, values={'flatness': 0.5, 'label': 'game'})
    )

    assert parameters.resolve() == ShadingParameters(flatness=0.8, label='game')
    assert parameters.sources() == {
        'flatness': ParameterLayer.AI,
        'label': ParameterLayer.GAME,
    }


def test_with_layer_returns_a_new_object_and_leaves_the_original():
    """Adding a layer never changes the object it was added to."""
    original = LayeredParameters(defaults=ShadingParameters())
    changed = original.with_layer(layer=ParameterLayer.ENGINE, values={'flatness': 0.2})

    assert original.resolve().flatness == pytest.approx(0.0)
    assert original.sources() == {}
    assert changed is not original


def test_a_layer_refuses_an_unknown_or_invalid_value():
    """Unknown names and invalid values are refused."""
    parameters = LayeredParameters(defaults=ShadingParameters())

    with pytest.raises(pydantic.ValidationError):
        parameters.with_layer(layer=ParameterLayer.GAME, values={'nonexistent': 1})
    with pytest.raises(pydantic.ValidationError):
        parameters.with_layer(layer=ParameterLayer.GAME, values={'flatness': 2.0})
    with pytest.raises(pydantic.ValidationError):
        parameters.with_layer(layer=ParameterLayer.GAME, values={'flatness': 'high'})


def test_the_fingerprint_follows_the_resolved_values():
    """Equal resolved values give equal fingerprints, whatever layer set them."""
    defaults = LayeredParameters(defaults=ShadingParameters())
    same_values = LayeredParameters(defaults=ShadingParameters())
    changed = defaults.with_layer(layer=ParameterLayer.GAME, values={'flatness': 0.5})
    equal_to_default = defaults.with_layer(layer=ParameterLayer.AI, values={'flatness': 0.0})

    assert defaults.fingerprint() == same_values.fingerprint()
    assert changed.fingerprint() != defaults.fingerprint()
    assert equal_to_default.fingerprint() == defaults.fingerprint()
    assert len(defaults.fingerprint()) == 64


def test_a_resolved_value_pairs_a_value_with_its_source():
    """A resolved value carries its layer, and higher layers rank higher."""
    resolved = ResolvedValue[float](value=0.5, source=ParameterLayer.GAME)

    assert resolved.value == pytest.approx(0.5)
    assert resolved.source is ParameterLayer.GAME
    assert ParameterLayer.ENGINE < ParameterLayer.GAME < ParameterLayer.AI


class RangeParameters(pydantic.BaseModel):
    """A stand-in model with a cross-field rule and a list field."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    low: float = 0.0
    high: float = 1.0
    tags: list[str] = pydantic.Field(default_factory=list)

    @pydantic.model_validator(mode='after')
    def _low_is_not_above_high(self) -> RangeParameters:
        if self.low > self.high:
            message = 'low must not exceed high'
            raise ValueError(message)
        return self


def test_a_combination_invalid_across_layers_is_refused_when_set():
    """Each layer valid against the defaults, but invalid together, is refused at set time."""
    game_layer = LayeredParameters(defaults=RangeParameters()).with_layer(
        layer=ParameterLayer.GAME, values={'low': 0.8}
    )

    with pytest.raises(pydantic.ValidationError, match='low must not exceed high'):
        game_layer.with_layer(layer=ParameterLayer.AI, values={'high': 0.5})
    assert game_layer.resolve().low == pytest.approx(0.8)


def test_stored_values_are_copied_so_later_mutation_does_not_leak_in():
    """A caller mutating a value it passed in changes neither resolve() nor the fingerprint."""
    tags = ['a']
    parameters = LayeredParameters(defaults=RangeParameters()).with_layer(
        layer=ParameterLayer.GAME, values={'tags': tags}
    )
    fingerprint = parameters.fingerprint()
    tags.append('b')
    extended = parameters.with_layer(layer=ParameterLayer.AI, values={'low': 0.1})
    tags.append('c')

    assert parameters.resolve().tags == ['a']
    assert parameters.fingerprint() == fingerprint
    assert extended.resolve().tags == ['a']
