"""A frozen pydantic model whose copies are rebuilt through validation.

pydantic's own `model_copy` copies the instance's `__dict__`, which is also where
`functools.cached_property` keeps its values, so a copy with changed fields would keep values
worked out from the old ones (a stale fingerprint or cache key, and so a wrong cache hit). Every
model that caches a property derived from its fields stands on `RevalidatingModel`: its copies are
built afresh from their fields, so they cache nothing until read, and an update is validated
(`tests/lighting/test_revalidating_model.py` checks every such model in the package).
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any, Self, override

import pydantic

if TYPE_CHECKING:
    from collections.abc import Mapping


class RevalidatingModel(pydantic.BaseModel):
    """Frozen, extra fields refused, and copied through validation (see the module docstring)."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    @override
    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        """Copy through validation, so no cached property outlives the fields it came from.

        Args:
            update (Mapping[str, Any] | None): Fields to change; validated like any other value.
            deep (bool): Deep-copy the field values (the update's included) first.

        Returns:
            Self: A new model built from this model's fields plus the update.

        """
        values = {name: getattr(self, name) for name in type(self).model_fields}
        values.update(update or {})
        return type(self).model_validate(copy.deepcopy(values) if deep else values)
