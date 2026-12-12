"""A fresh mkdocs configuration for the tests of scripts/mkdocs_hooks.py, typed as mkdocs means it.

mkdocs annotates ``Config.__new__`` as returning ``Config`` (mkdocs/config/base.py), so to a type
checker ``MkDocsConfig()`` is a plain ``Config``; the object is an ``MkDocsConfig``, which this
checks.
"""

from mkdocs.config.defaults import MkDocsConfig


def fresh_mkdocs_config() -> MkDocsConfig:
    """Make an empty mkdocs configuration, as the hooks receive one.

    Returns:
        The configuration.

    Raises:
        TypeError: mkdocs made something other than an ``MkDocsConfig``.

    """
    config = MkDocsConfig()
    if not isinstance(config, MkDocsConfig):
        msg = f'MkDocsConfig() made a {type(config).__name__}'
        raise TypeError(msg)
    return config
