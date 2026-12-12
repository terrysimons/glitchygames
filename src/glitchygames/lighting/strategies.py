"""A registry of named strategies, each with the parameter model it takes.

A stage looks a strategy up by name. `parameters.model_json_schema()` is how a later AI layer
reads what it may set on that strategy.

A registry is a frozen model, built whole in one call (`StrategyRegistry(strategies=(...))`), so
a stage's module-level registry is evidently immutable process state (the process-state guard,
tests/test_process_state_guard.py) and no running game can change what another sees.
`with_strategy` returns a new registry with one more strategy; the original is unchanged.
"""

from __future__ import annotations

from typing import Self

import pydantic


class RegisteredStrategy[FunctionT](pydantic.BaseModel):
    """A named strategy: its parameter model and the function that runs it."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    name: str
    parameters: type[pydantic.BaseModel]
    function: FunctionT


class StrategyRegistry[FunctionT](pydantic.BaseModel):
    """Strategies by name, in registration order; never changes once built."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    strategies: tuple[RegisteredStrategy[FunctionT], ...] = ()

    @pydantic.model_validator(mode='after')
    def _check_names_are_unique(self) -> Self:
        """Refuse a name given twice.

        Returns:
            Self: This registry.

        Raises:
            ValueError: If two strategies share a name.

        """
        seen: set[str] = set()
        for strategy in self.strategies:
            if strategy.name in seen:
                message = f'strategy {strategy.name!r} is already registered'
                raise ValueError(message)
            seen.add(strategy.name)
        return self

    def with_strategy(
        self, *, name: str, parameters: type[pydantic.BaseModel], function: FunctionT
    ) -> StrategyRegistry[FunctionT]:
        """Return a new registry with one more strategy, after the existing ones.

        Args:
            name (str): The strategy's unique name.
            parameters (type[pydantic.BaseModel]): The model of what it takes.
            function (FunctionT): The function that runs it.

        Returns:
            StrategyRegistry[FunctionT]: The new registry; this one is unchanged.

        Raises:
            ValueError: If the name is already registered.

        """
        added = RegisteredStrategy[FunctionT](name=name, parameters=parameters, function=function)
        try:
            return type(self)(strategies=(*self.strategies, added))
        except pydantic.ValidationError as error:
            message = f'strategy {name!r} is already registered'
            raise ValueError(message) from error

    def get(self, *, name: str) -> RegisteredStrategy[FunctionT]:
        """Find a strategy by name.

        Args:
            name (str): The strategy's name.

        Returns:
            RegisteredStrategy[FunctionT]: The strategy.

        Raises:
            KeyError: If the name is unknown; the message lists the known names.

        """
        for strategy in self.strategies:
            if strategy.name == name:
                return strategy
        message = f'unknown strategy {name!r}; known strategies: {sorted(self.names())}'
        raise KeyError(message)

    def names(self) -> tuple[str, ...]:
        """List the names in registration order.

        Returns:
            tuple[str, ...]: The registered names.

        """
        return tuple(strategy.name for strategy in self.strategies)
