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
- **Status**: Fixed (2026-12-14, branch `fix/clear-published-keeps-unreadable-lines`, stacked on
  `feature/performance-data-in-s3-3-store`).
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
- **Fix**: `clear_published` now filters the file's own lines. Only a line whose parsed row's key
  is in the published ledger is dropped; every other line (other rows and unreadable lines) is
  kept in order, line for line (in plain text mode; a CRLF reads as a newline). The file is read
  once (`read_pending_text`, shared with `read_pending_ledger`), and lines end at a newline only
  (a form feed or U+2028 inside an unreadable line does not split it). Decided treatment of the
  edges: blank lines are dropped (they hold no data) and the final line always gets its line
  break. A ledger of only unreadable lines is left untouched and the tool says so. The file is
  removed only when no line is left. The summary names the unreadable lines kept (", 2 unreadable
  lines kept"). Lines are read by the new `recording_metrics.parse_ledger_line`, which
  `parse_ledger` now also uses (one parsing path). The rewrite goes through `write_text_whole`,
  as `write_ledger_file` did. Exit behavior is unchanged. Regression tests (failed first) in
  `tests/replay/tools/test_measure.py`, `TestClearingPublishedRows`, including a Hypothesis
  conservation property: lines after = lines before minus exactly the published rows' lines.
- **Sweep**: every writer that starts from `parse_ledger`, `read_ledger_file`,
  `read_pending_ledger` or `LedgerParse.rows` in `src/` and `scripts/`: only `clear_published`
  rewrote a file from a lenient parse. `scripts/performance_store.py` (upload) was fixed earlier
  (refuses a file with unreadable lines). `scripts/import_published_ledger.py:47-55` and
  `write_row_files` write new row files from the published text and never rewrite their source.
  `performance_pages.py` (873, 937-946) only reads. `measure.py` `append_ledger_rows` appends and
  keeps existing bytes. No other uncovered sibling.
- **Files**: `src/glitchygames/replay/tools/measure.py` (`clear_published`),
  `src/glitchygames/recording_metrics.py` (`parse_ledger`)
