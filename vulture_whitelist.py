"""Vulture whitelist for false positives.

This file is not imported anywhere. It exists solely to tell vulture
that certain names are used even though it cannot detect usage statically.

Each name is read as an attribute of a namespace that has every attribute, which vulture counts as
a use and ruff accepts: a bare name here was an undefined-name error and a useless expression, each
silenced with a noqa comment.
"""

from types import SimpleNamespace

whitelisted = SimpleNamespace()

WHITELISTED_NAMES = (
    # __deepcopy__ protocol requires a `memo` parameter even when unused.
    # Location: glitchygames/events/core.py HashableEvent.__deepcopy__
    whitelisted.memo,
    # Protocol method signatures define the interface contract for type checking.
    # The parameter names are structural and cannot be removed.
    # Location: glitchygames/fonts/font_manager.py GameFont Protocol
    whitelisted.fgcolor,
    whitelisted.bgcolor,
    whitelisted.surf,
    whitelisted.dest,
    # Location: glitchygames/user_files.py UserFiles Protocol (open_file)
    whitelisted.accepted_extensions,
    whitelisted.on_opened,
    whitelisted.on_failed,
)
