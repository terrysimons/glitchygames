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

License rule: accept a license that allows free redistribution (commercial preferred); flag
restricted ones for the owner; reject a face with no license text or a fee.

See `docs/glitchygames/fonts/index.md` and the master plan `plans/2026-12-05-font-library.md`.
