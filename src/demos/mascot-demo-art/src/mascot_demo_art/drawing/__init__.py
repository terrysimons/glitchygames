"""Drawing code the owls share: their canvas, geometry and wing geometry.

``canvas`` (``Canvas`` and the ``CanvasSettings`` each owl passes it), ``geometry`` (the camera,
the light, the vector helpers and ``Head``) and ``wings`` (where a spread wing's feathers fall).
Only code that was the same in two or more owls is here, and only where it was the same: each
owl's own glyphs and settings are passed in, never read from a module of the owl's, and each
owl's art (its shapes, poses and choreography) stays in its own package under ``owls/``.
"""
