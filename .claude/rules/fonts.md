---
paths:
  - "src/glitchygames/fonts/**"
  - "scripts/font_catalog.py"
  - "plans/2026-12-05-font-library*.md"
---

# Fonts (the engine's font library)

Fonts come from the catalog (`src/glitchygames/fonts/catalog.toml`), written only by
`uv run python -m scripts.font_catalog add`; every face needs its license text and SHA-256; a
Reserved Font Name face is never subset.

`GLITCHYGAMES_FONT_CACHE_ROOT` names the font cache folder: unset is the platform cache folder,
a path is that folder, empty is no disk cache (bundled files read in place; the test harness sets
it empty).

License rule: accept a license that allows free redistribution (commercial preferred); flag
restricted ones for the owner; reject a face with no license text or a fee.

Text in a shaping script (Arabic, Devanagari, Thai; Hebrew for direction) is drawn through
`fonts/shaping.py`, never by a site's own render.

See `docs/glitchygames/fonts/index.md` and the master plan `plans/2026-12-05-font-library.md`.
