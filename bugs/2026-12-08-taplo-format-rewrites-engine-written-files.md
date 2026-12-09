# `nox -s format` (taplo) Rewrote the TOML Files the Engine Writes Itself

- **Description**: `nox -s format` (part of a bare `nox`) runs `taplo format`, which rewrote 151 files the engine writes itself: it stripped the trailing blank line from 150 sprite files (`scripts/`, Bitmappy's resources, the mascot demo and its forest, the games, the engine's assets, `tests/fixtures/sprites/`) and expanded `tests/audio/fixtures/engine_sound_renders.toml` by about 2760 lines. About 212 tests then failed, because those files must keep the engine writer's exact bytes
- **Status**: Fixed (2026-12-08, branch `feature/mascot-demo`)
- **Priority**: Medium (a bare `nox` dirtied the tree and failed hundreds of tests until the files were restored)
- **Reporter**: Claude, 2026-12-08
- **Date Reported**: 2026-12-08
- **Root Cause**: `.taplo.toml` excluded QuickLook's fixtures and nested worktrees but not the engine-written files; the engine is their one writer
- **Solution**: `.taplo.toml` excludes `**/sprites/**` (a new sprites folder is covered), `scripts/animated.toml`, `scripts/animation.toml`, `src/glitchygames/assets/*.toml` and the sound render fixture. Checked without writing: `taplo format --check` reports no file
- **Test gap**: Nothing checked that formatting leaves engine-written files alone; only the tests of those files' bytes noticed, after the damage. `test_taplo_leaves_the_files_the_engine_writes_alone` (`tests/test_ci_config.py`) requires every actual sprite file (the discovery `tests/test_workspace_sprite_files.py` uses) and the render fixture to match an exclude pattern; it failed with the new patterns removed
- **Not covered**: other engine-written TOML that is not a sprite file or the render fixture would still be formatted; the test does not run taplo itself
- **Files**: `.taplo.toml`, `tests/test_ci_config.py`
