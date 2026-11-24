"""The demo's owls: each one's file stem and the name the demo shows, in the demo's Tab order."""

from typing import Final

# (file stem, name shown), in the demo's Tab order: the first five, then brief 3's roster
ROSTER: Final[tuple[tuple[str, str], ...]] = (
    ('nixie', 'Nixie'),
    ('grimwire', 'Grimwire'),
    ('triode', 'Triode'),
    ('ohm', 'Ohm'),
    ('hertz', 'Hertz'),
    ('kelvin', 'Kelvin'),
    ('henry', 'Henry'),
    ('watt', 'Watt'),
    ('farad', 'Farad'),
    ('joule', 'Joule'),
    ('diode', 'Diode'),
    ('relay', 'Relay'),
    ('fuse', 'Fuse'),
    ('patch', 'Patch'),
    ('hex', 'Hex'),
    ('qubit', 'Qubit'),
    ('ferro', 'Ferro'),
    ('byte', 'Byte'),
    ('retort', 'Retort'),
    ('argent', 'Argent'),
    ('athanor', 'Athanor'),
    ('augur', 'Augur'),
    ('nyx', 'Nyx'),
    ('cantrip', 'Cantrip'),
    ('wyrd', 'Wyrd'),
    ('cinder', 'Cinder'),
    ('bramble', 'Bramble'),
    ('tempest', 'Tempest'),
    ('lich', 'Lich'),
    ('strix', 'Strix'),
    ('glamour', 'Glamour'),
    ('puca', 'Púca'),
    ('ogham', 'Ogham'),
)


def display_name(*, stem: str) -> str:
    """Return the name the demo shows for an owl.

    Args:
        stem: The owl's file stem (``hertz``).

    Returns:
        Its display name (``Hertz``).

    Raises:
        KeyError: If the owl is not in the roster.

    """
    for listed_stem, shown in ROSTER:
        if listed_stem == stem:
            return shown
    message = f'{stem!r} is not in the roster'
    raise KeyError(message)
