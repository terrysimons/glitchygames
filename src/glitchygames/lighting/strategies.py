"""A registry of named strategies, each with the parameter model it takes.

A stage looks a strategy up by name. `parameters.model_json_schema()` is how a later AI layer
reads what it may set on that strategy.
"""

from __future__ import annotations

import pydantic


class RegisteredStrategy[FunctionT](pydantic.BaseModel):
    """A named strategy: its parameter model and the function that runs it."""

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    name: str
    parameters: type[pydantic.BaseModel]
    function: FunctionT


class StrategyRegistry[FunctionT]:
    """Strategies by name, in registration order."""

    def __init__(self) -> None:
        """Start empty."""
        self._strategies: dict[str, RegisteredStrategy[FunctionT]] = {}

    def register(
        self, *, name: str, parameters: type[pydantic.BaseModel], function: FunctionT
    ) -> None:
        """Add a strategy.

        Args:
            name (str): The strategy's unique name.
            parameters (type[pydantic.BaseModel]): The model of what it takes.
            function (FunctionT): The function that runs it.

        Raises:
            ValueError: If the name is already registered.

        """
        if name in self._strategies:
            message = f'strategy {name!r} is already registered'
            raise ValueError(message)
        self._strategies[name] = RegisteredStrategy[FunctionT](
            name=name, parameters=parameters, function=function
        )

    def get(self, *, name: str) -> RegisteredStrategy[FunctionT]:
        """Find a strategy by name.

        Args:
            name (str): The strategy's name.

        Returns:
            RegisteredStrategy[FunctionT]: The strategy.

        Raises:
            KeyError: If the name is unknown; the message lists the known names.

        """
        try:
            return self._strategies[name]
        except KeyError:
            message = f'unknown strategy {name!r}; known strategies: {sorted(self._strategies)}'
            raise KeyError(message) from None

    def names(self) -> tuple[str, ...]:
        """List the names in registration order.

        Returns:
            tuple[str, ...]: The registered names.

        """
        return tuple(self._strategies)
