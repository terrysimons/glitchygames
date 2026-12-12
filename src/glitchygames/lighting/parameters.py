"""Layered parameters that record which layer set each value.

A stage's parameters are a pydantic model of defaults. Layers (engine, game, AI) each set some
fields; the highest layer wins a field, and `sources()` says which layer that was, so an AI layer
can see what it may override and what it already did. `fingerprint()` is a stable cache key over
the resolved values.
"""

from __future__ import annotations

import copy
import enum
import hashlib
import json
from typing import TYPE_CHECKING

import pydantic
from pydantic import ValidationError
from pydantic_core import InitErrorDetails

if TYPE_CHECKING:
    from collections.abc import Mapping


class ParameterLayer(enum.IntEnum):
    """Who set a parameter; a higher layer wins."""

    ENGINE = 0
    GAME = 1
    AI = 2


class ResolvedValue[T](pydantic.BaseModel):
    """A resolved parameter value with the layer that set it."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    value: T
    source: ParameterLayer


class LayeredParameters[ModelT: pydantic.BaseModel]:
    """Defaults plus layers of overrides; every change returns a new object."""

    def __init__(
        self,
        *,
        defaults: ModelT,
        layers: Mapping[ParameterLayer, Mapping[str, object]] | None = None,
    ) -> None:
        """Hold the defaults and the (already validated) layers.

        Args:
            defaults (ModelT): The model holding every field's default value.
            layers (Mapping | None): Values each layer set, by layer.

        """
        self._defaults = defaults
        self._layers: dict[ParameterLayer, dict[str, object]] = {
            layer: copy.deepcopy(dict(values)) for layer, values in (layers or {}).items()
        }

    def with_layer(
        self, *, layer: ParameterLayer, values: Mapping[str, object]
    ) -> LayeredParameters[ModelT]:
        """Return a new object with the values set on a layer (later calls overwrite).

        Args:
            layer (ParameterLayer): The layer setting the values.
            values (Mapping[str, object]): Field names and their values.

        Returns:
            LayeredParameters[ModelT]: The new object; this one is unchanged. A key that is
                not a field, or an invalid value, raises a pydantic ValidationError.

        """
        model_type = type(self._defaults)
        unknown_names = [name for name in values if name not in model_type.model_fields]
        if unknown_names:
            errors = [
                InitErrorDetails(type='extra_forbidden', loc=(name,), input=values[name])
                for name in unknown_names
            ]
            error = ValidationError.from_exception_data(model_type.__name__, errors)
            raise error
        layers = {
            existing: dict(existing_values) for existing, existing_values in self._layers.items()
        }
        layers.setdefault(layer, {}).update(values)
        layered = LayeredParameters(defaults=self._defaults, layers=layers)
        # Resolving the combination of every layer refuses a set that is only invalid together
        # (a cross-field validator), at set time rather than at the first read.
        layered.resolve()
        return layered

    def resolve(self) -> ModelT:
        """Apply the layers, lowest first, over the defaults.

        Returns:
            ModelT: The resolved parameter model.

        """
        merged: dict[str, object] = {}
        for layer in sorted(self._layers):
            merged.update(self._layers[layer])
        return type(self._defaults).model_validate({**self._defaults.model_dump(), **merged})

    def sources(self) -> dict[str, ParameterLayer]:
        """Say which layer set each field a layer set (fields left at default are absent).

        Returns:
            dict[str, ParameterLayer]: The highest layer that set each field.

        """
        sources: dict[str, ParameterLayer] = {}
        for layer in sorted(self._layers):
            sources.update(dict.fromkeys(self._layers[layer], layer))
        return sources

    def fingerprint(self) -> str:
        """Hash the resolved values, so equal values give equal cache keys.

        Returns:
            str: A SHA-256 hex digest of the resolved model's JSON with sorted keys.

        """
        canonical = json.dumps(
            json.loads(self.resolve().model_dump_json()), sort_keys=True, separators=(',', ':')
        )
        return hashlib.sha256(canonical.encode()).hexdigest()
