"""A removed name's signpost: reading or setting the old name fails, naming what replaced it.

A class that renames or removes a public attribute keeps the old name as a ``RemovedName``, so a
caller still using it learns the new name at once instead of silently reading nothing or writing
an attribute nothing reads::

    class AnimatedSprite(RootSprite):
        hitbox_flip_x = RemovedName(new_name='mirrored', message='... is now ... mirrored ...')

Reading or deleting the old name raises ``AttributeError(message)``; setting it raises the
message with the value given. The type checkers flag both before anything runs: a read is
deprecated and never returns, and a write takes no value (``Never``). On the class, the old name
is the signpost itself, so tools can recognize it: the AI's introspection
(``glitchygames.ai_introspection``) leaves every signpost out, as a signpost is not state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Never, NoReturn, Self, overload

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from typing import Any
    from warnings import deprecated


class RemovedName(BaseModel):
    """A removed attribute's signpost: a descriptor that raises, naming the new name."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # The name that replaced it, on the same class (checked by the sprites' tests)
    new_name: str
    # What reading it says: the new name, and what changed if the meaning did
    message: str

    # The type checkers see a read on an instance as deprecated and never returning, and a write
    # as a type error (value: Never), so old code is flagged before it runs. Typing only: the
    # stubs never run, so they stay out of the measured code
    if TYPE_CHECKING:

        @overload
        def __get__(self, instance: None, owner: type[Any]) -> Self: ...
        @overload
        @deprecated('A removed name: reading it raises AttributeError, naming the new name')
        def __get__(self, instance: object, owner: type[Any]) -> NoReturn: ...

    def __get__(self, instance: object, owner: type[Any]) -> Self:
        """Return the signpost on the class; refuse the read on an instance.

        Args:
            instance: The object the old name was read on, or None when read on the class.
            owner: The class.

        Returns:
            The signpost, when read on the class.

        Raises:
            AttributeError: On an instance, with the message.

        """
        if instance is None:
            return self
        raise AttributeError(self.message)

    def __set__(self, instance: object, value: Never) -> NoReturn:
        """Refuse a write, so a caller setting the old name never silently changes nothing.

        Args:
            instance: The object the old name was set on.
            value: The value given.

        Raises:
            AttributeError: Always, with the message and the value given.

        """
        message = f'{self.message} (it was set to {value!r})'
        raise AttributeError(message)

    def __delete__(self, instance: object) -> NoReturn:
        """Refuse a delete, which is old code too.

        Args:
            instance: The object the old name was deleted on.

        Raises:
            AttributeError: Always, with the message.

        """
        raise AttributeError(self.message)
