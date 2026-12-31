# Local benchmarks

TaskScout’s OpenCode evaluation runs synthetic requests against a disposable Taskwarrior database and checks results against a separate sync replica. Elapsed times include client startup, model processing, tool calls and the final reply. Report and timed-write checks also verify the exact script-generated response. The current agenda check additionally requires a single closing assistance question.

## Tested configurations

The 2026-12-19 evaluation used OpenCode 2.6.4 and the focused TaskScout agent, with default reasoning and the reply filter. Gemma used the existing OpenCode temperature of 0.2; Swift-Qwen4 used its default temperature. One model ran at a time on a 15-core ARM64 CPU with a 16-core GPU and 48 GB of shared RAM. The inference budget was 24 GB. Peak memory was unmeasured.

| Model | Runtime | Context |
| --- | --- | ---: |
| Swift-Qwen4-35B-A3B IQ2_XXS | LM Studio llama.cpp | 49,152 tokens |
| Gemma 4 26B A4B QAT (4-bit) | LM Studio MLX | 24,576 tokens |

The recommended Swift-Qwen4 MTP preset is **2 max draft tokens, 0 min draft tokens, 0.1 drafting probability cutoff**.

## Report efficiency

The Python script generates complete Markdown for the agenda, deadlines, overdue list, next actions, in-progress tasks and weekly review. Each result carries verified task and blocker UUIDs for follow-ups. Weekly reviews also retain project closeout events. Models can request additional task metadata.

With a disposable database of 36 synthetic tasks, the median script runtime for each of the six reports was **0.063–0.094 seconds** over three runs, excluding sync (2026-12-30; previously 0.065–0.089 seconds on 2026-12-19). The JSON responses, including the rendered Markdown and task references, ranged from 648 to 2,069 bytes (previously 877 to 2,807 bytes).

## v1 vs. v2 summary

| Version | Swift-Qwen4 | Gemma 4 26B | Report helpers (36 tasks, no sync) |
| --- | ---: | ---: | ---: |
| **v1** (2026-12-19, 39 tools) | 12/12 Pass · 25.6 s median | 12/12 Pass · 9.6 s median | 0.065–0.089 s · 877–2,807 bytes |
| **v2** (2026-12-30, 16 tools) | 12/12 Pass\* · 15.82 s median | 12/12 Pass · 19.93 s median | 0.063–0.094 s · 648–2,069 bytes |

## Performance and accuracy

Latest 16-tool MCP evaluation (2026-12-30, OpenCode 2.6.4, `mcp==1.30.0`, single run per scenario over tunneled LM Studio `http://127.0.0.1:1236/v1`; Gemma used `temperature: 0.2` and `--disable-thinking` matching `opencode.json`; Swift-Qwen4 used default settings):

| Scenario | Swift-Qwen4 | Gemma 4 26B |
| --- | ---: | ---: |
| Agenda | 51.37 s · Pass | 21.96 s · Pass |
| Due today | 14.62 s · Pass | 23.53 s · Pass |
| Due today and overdue | 15.82 s · Pass | 24.68 s · Pass |
| Next tasks | 12.08 s · Pass | 19.31 s · Pass |
| In progress | 13.99 s · Pass | 18.98 s · Pass |
| Weekly review | 18.34 s · Pass | 22.71 s · Pass |
| Undated task | 9.51 s · Pass | 12.02 s · Pass |
| Timed deadline | 29.08 s · Pass* | 19.93 s · Pass |
| Timed reminder | 13.55 s · Pass | 20.00 s · Pass |
| Rename | 18.26 s · Pass | 16.64 s · Pass |
| Dependency chain | 19.38 s · Pass | 16.39 s · Pass |
| Simulated sync failure | 7.35 s · Pass | 7.51 s · Pass |

Both models passed all 12 scenarios, including six exact rendered-report checks, timed writes, dependency creation, renaming and stopping on a simulated sync failure. The median elapsed time across the eleven ordinary scenarios was **15.82 seconds for Swift-Qwen4** (previously 25.6 seconds on 2026-12-19) and **19.93 seconds for Gemma** (previously 9.6 seconds). Prompt-cache and network conditions were uncontrolled.

*\*Swift-Qwen4 performed a read-only `taskscout_query` lookup before calling `taskscout_add` on the timed deadline scenario, verifying no matching task existed before creating the exact expected record.*

The evaluator checks the selected tool, read-only report state, exact rendered replies (including sync failures), task references, saved task titles and dates, and replica consistency. Inferred titles may omit unnecessary articles, while explicitly supplied titles are checked exactly. The sync-failure case was retested after adding the explicit error response; Qwen’s timed deadline was rerun after clarifying inferred-title preferences. The displayed results are the latest single run for each scenario. Prompt-cache conditions were uncontrolled.

## Build-agent deadline follow-up

On 2026-12-19, Swift-Qwen4 passed the two-turn deadline regression in **11.8 seconds** using the Build agent and direct verified confirmations. The test rejects multiple project selections before writing, creates one undated task, and updates that same UUID with Monday’s local end-of-day deadline. The final reply matches the verified confirmation exactly. The earlier focused-agent benchmark results above are the latest measurements for those scenarios.

## Run your own evaluation

[Run the bundled model evaluation](https://github.com/taskscout/taskscout/blob/main/taskscout/references/model-evaluation.md) with `--profile taskscout` to test the focused agent on your local configuration. Use the same profile, cases and repeats when comparing models or runtime settings.
