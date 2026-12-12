"""Lighting for sprites, built as typed, cached stages driven by parameters.

Each stage reads layered parameters (`parameters.py`) and picks a named strategy
(`strategies.py`), so a later AI layer can read what a stage may set and steer it.
"""
