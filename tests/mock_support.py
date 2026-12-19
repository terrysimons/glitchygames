"""Reading the calls of a method a test fixture replaced with a mock."""

from unittest.mock import NonCallableMock


def recorded_mock(replaced: object) -> NonCallableMock:
    """Return an attribute a fixture replaced with a mock, so a test can read its calls.

    The type checker sees the attribute as the real method; this narrows it to the mock it
    really is, and refuses anything else.

    Args:
        replaced: The scene attribute (a method, or a sounds object) a fixture patched.

    Returns:
        The mock standing in for it.

    Raises:
        TypeError: If the attribute was not replaced by a mock.

    """
    if not isinstance(replaced, NonCallableMock):
        message = f'not replaced by a mock: {replaced!r}'
        raise TypeError(message)
    return replaced
