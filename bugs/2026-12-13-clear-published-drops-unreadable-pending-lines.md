# clear-published Drops the Pending Ledger's Unreadable Lines

- **Description**: `clear_published` (`src/glitchygames/replay/tools/measure.py`, lines 955-964)
  rewrites the pending ledger from its parsed rows only. The ledger is read through
  `read_pending_ledger`, which uses `parse_ledger` (`src/glitchygames/recording_metrics.py`).
  `parse_ledger` skips a line it cannot read (not JSON, or not a row) and only counts it. So when
  any row is published and others remain, `write_ledger_file(path=pending_path, rows=remaining)`
  writes back only the parsed rows, and every unreadable line is deleted without a word. When no
  row remains, `pending_path.unlink()` deletes them too. A cut-short or hand-edited line, or a row
  written by a newer schema this version cannot read, is lost the first time `clear-published`
  (or `docs-deploy`, which runs it) touches the file.
- **Status**: Open. To be fixed on its own branch, not on
  `feature/performance-data-in-s3-3-store`.
- **Priority**: Medium. It loses local data that cannot be measured again (a pending row holds a
  run of that moment); the pending ledger is local only, so the loss is one machine's.
- **Reporter**: Claude, in the sibling sweep of sub-plan 3's Task 3 (the store's upload deleting
  a file with an unreadable line, fixed there). Found by reading the code.
- **Date Reported**: 2026-12-13
- **Reproduction**: confirmed on 2026-12-13 with an in-process probe, which was not committed. The
  probe wrote a pending ledger of two rows and two unreadable lines (`{"not": "a row"}` and
  `not json at all`), then called `clear_published` with a published ledger holding the first row.
  It reproduced: the file went from 4 lines to 1 (the remaining row), and both unreadable lines
  were gone. The tool printed only "1 published row removed, 1 still pending".
- **Root Cause**: the rewrite is built from `LedgerParse.rows` and ignores
  `LedgerParse.unreadable_lines`. The lenient reader is right for showing rows, but wrong as the
  input of a rewrite.
- **Test gap**: no test of `clear_published` gives it a pending ledger with an unreadable line.
- **Defect class**: a file rewritten from a lenient parse (one that skips what it cannot read)
  loses what was skipped.
- **Fix (proposed)**: keep the unreadable lines. Either rewrite the file by filtering its lines
  (drop only the lines whose parsed row is published), or refuse to rewrite a ledger with
  unreadable lines and name them. Add a regression test that fails first, and sweep other
  rewrites that start from `parse_ledger` or `read_ledger_file`.
- **Files**: `src/glitchygames/replay/tools/measure.py` (`clear_published`),
  `src/glitchygames/recording_metrics.py` (`parse_ledger`)
