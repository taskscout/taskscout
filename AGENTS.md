# TaskScout development

## Efficiency guidelines

Maintain these practices for the MCP server. They reflect the MCP-first direction and the improvements documented in [benchmarks](docs/benchmarks.md).

- Move synchronization, validation, writes, verification and report rendering into shared executable workflows. Reuse those workflows from MCP and CLI. Preserve required synchronization and verification even when optimizing latency.
- Expose intent-level MCP tools that handle a complete operation, such as a timed add or creating a task with its prerequisite. Avoid redundant tool calls, exports, syncs and model-driven reconstruction of results.
- Keep focused agent instructions, tool names, descriptions and schemas compact. Put specialized instructions in references loaded only when needed. Remove duplication while preserving behavioral requirements.
- Return concise verified Markdown replies and confirmations for direct presentation. Retain UUIDs and closeout events for follow-ups and expose extra task metadata on request. Avoid unnecessary payload fields, reasoning and follow-up turns.
- Measure the actual cost of changes. Track elapsed time, tool calls, response size and prompt/reasoning tokens when available. Record demonstrated improvements and their measurement conditions in `docs/benchmarks.md`; update these guidelines when evidence establishes a reusable practice.

## Size and complexity budgets

Target these budgets when evolving TaskScout and justify any deviations:

- **Initial context:** 700 tokens
- **Script code:** 10,000 lines
- **Reports:** 8 general-purpose reports, flexible through optional parameters (including `diagnostics`)
- **Task operations:** 7 flexible, bulk-capable operations (`add`, `modify`, `start`, `stop`, `delete`, `annotate`, `denotate`)
- **Total repo content:** 2,000 KiB

## Required test performance

- Time every TaskScout test run, including targeted runs. Use `python3 tests/run_tests.py` with either `--record FILE` to establish a known-good reference or `--baseline FILE` to evaluate a change. Select the same tests with `--pattern` in both runs. Use a supported Python version and a disposable database. On the local development machine, `uv run --no-project --python 3.12 python tests/run_tests.py --baseline ~/.cache/taskscout/test-baseline-2026-12-21.json` compares against the initial 76-test reference (25.781 seconds, Python 3.12, 2026-12-21).
- Keep the baseline from the unchanged revision on the same machine, with the same runtime, fixture, sync configuration and test selection. Repeat measurements under comparable load when timings are noisy. Establish budgets before evaluating a change.
- A passing change requires both functional correctness and acceptable performance. The runner reports individual and total wall-clock times and fails when they exceed the reference by more than 20%, with minimum allowances of 0.10 seconds per test and 1 second overall. Investigate slowdowns before accepting them. Update a baseline only when a deliberate tradeoff or environment change is documented.
- For changes affecting agent behavior or MCP workflows, time representative end-to-end model scenarios using `taskscout/scripts/evaluate_model.py`. Pass `--baseline` with the known-good evaluation JSON to compare per-scenario timings using the same model, context, agent profile, runtime, settings, cases and repeats. Track the median and individual slow cases. Check server/helper latency independently of model inference and sync when diagnosing regressions. The documented 36-task report benchmark achieved median helper times of 0.065–0.089 seconds and response sizes of 877–2,807 bytes; use comparable fixtures when assessing changes to report efficiency. An evaluation without a comparable performance reference is a baseline measurement, and functional passes alone do not establish release readiness.
- Report test counts, elapsed times, baseline comparison, functional and performance verdicts, and any missing or skipped coverage. Avoid claiming a performance pass when it was not measured.
