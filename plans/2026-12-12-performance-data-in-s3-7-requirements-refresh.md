# Performance data in S3, sub-plan 7: requirements refresh: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A small generator refreshes the measured values in the committed
`docs/data/requirements.json` from the bucket for a chosen window, leaving every hand-written
field as it is, so the change goes through a pull request.

**Architecture:** `scripts/refresh_requirements.py` reads the synced mirror (sub-plan 3's
`sync_down` with `include_placements=True`, as `performance_store sync --include-placements`
runs it: placing rows needs the manifest), takes the shown rows (sub-plan 5's `bucket_placed_rows`) measured within
`--from`/`--to`, groups them by platform (`cpu_model`) and recording, and rewrites only each
measurement's computed fields and the file's `source`, `measured_from`, `measured_to`.

**Tech Stack:** Python 3.15, pydantic (the file's schema), the store, pytest.

**Spec:** `plans/2026-12-12-performance-data-in-s3-design.md` (decision 9). Master plan:
`plans/2026-12-12-performance-data-in-s3.md`. Needs sub-plans 3 and 5.

## Global Constraints

- Hand-written fields never change: each platform's `slug`, `name`, `os`, `specs` (cooling notes
  included), `cpu_model`, and each measurement's `recording` and `name`; platform and measurement
  order is kept.
- Computed fields per measurement: `runs`, `median_ms` (`typical`, `lowest`, `highest`), `p99_ms`
  (same), `worst_frame_ms` (`lowest`, `highest`), `frames_over_60_fps_budget_percent` (`lowest`,
  `highest`), with today's rounding (two decimals for milliseconds, one for percent). Task 1 pins
  which statistic each is (from the file's current values and the rows of its window
  2026-11-05 to 2026-11-09).
- `source` becomes `the performance bucket, replay-rows/v1/` (no bucket name or account: master
  plan, decision 11).
- A platform or recording with no rows in the window keeps its old values and is listed in the
  output; nothing is added or removed silently.
- JSON written with the file's current formatting (two-space indent, trailing newline), native
  line endings, through `output_files.write_text_whole`.

## Review Focus

1. A window with no rows at all (a typo in the dates): exits non-zero and leaves the file
   untouched (Task 2).
2. A platform whose `cpu_model` no row has (the 8 GB Raspberry Pi OS Pi before it measures):
   unchanged and named (Task 2).
3. Rows of uncommitted or branch code inside the window: never counted (only shown rows) (Task 2).
4. Running with no synced mirror: refuses naming `performance_store sync --include-placements`
   (Task 2).
5. A rerun with the same window: byte-identical output (Task 2).

---

### Task 1: Pin today's statistics

**Files:**
- Create: `tests/test_refresh_requirements.py`

- [ ] **Step 1:** From the current file and git's rows for its window, determine for one platform
  and recording which statistic each computed field is (for example `typical` as the median of the
  runs' p50s); write `test_the_current_file_is_what_its_window_computes` as a characterization over
  a small fixture of real-shaped rows with the expected numbers written out.
- [ ] **Step 2: Run.** Expected: FAIL (no generator).
- [ ] **Step 3: Commit.**

### Task 2: The generator

**Files:**
- Create: `scripts/refresh_requirements.py`
- Modify: `docs/requirements.md` (how the numbers are refreshed), `docs/quality/performance.md`
- Test: `tests/test_refresh_requirements.py`

**Interfaces:**
- Produces: `refresh_requirements(*, document: Mapping[str, object], rows: Sequence[LedgerRow],
  measured_from: date, measured_to: date) -> RefreshResult` (`document`,
  `unchanged_platforms`, `unchanged_measurements`); `main(arguments: list[str] | None = None) ->
  int` with `--from YYYY-MM-DD --to YYYY-MM-DD [--mirror PATH]`.

- [ ] **Step 1: Write the failing tests:** `test_hand_written_fields_are_kept`;
  `test_measured_values_are_recomputed_for_the_window`; `test_a_platform_without_rows_keeps_its_values_and_is_named`;
  `test_an_empty_window_changes_nothing_and_fails`; `test_no_mirror_is_refused_naming_the_sync`;
  `test_a_rerun_is_byte_identical`; `test_only_shown_rows_count`.
- [ ] **Step 2: Run** `uv run pytest tests/test_refresh_requirements.py -q --no-cov`. Expected:
  FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the file, `tests/test_ansible_raspberry_pis.py -k requirements` (it reads
  the file), `ruff check`, `nox -s static-analysis`. Expected: PASS.
- [ ] **Step 5: Commit.** Open the pull request.
