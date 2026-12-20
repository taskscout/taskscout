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

With a disposable database of 36 synthetic tasks, the median script runtime for each of the six reports was **0.065–0.089 seconds** over three runs, excluding sync. The JSON responses, including the rendered Markdown and task references, ranged from 877 to 2,807 bytes.

## Performance and accuracy

| Scenario | Swift-Qwen4 | Gemma 4 26B |
| --- | ---: | ---: |
| Agenda | 32.1 s · Pass | 25.9 s · Pass |
| Due today | 5.8 s · Pass | 5.9 s · Pass |
| Due today and overdue | 25.6 s · Pass | 6.0 s · Pass |
| Next tasks | 6.8 s · Pass | 5.0 s · Pass |
| In progress | 13.8 s · Pass | 5.3 s · Pass |
| Weekly review | 8.5 s · Pass | 9.6 s · Pass |
| Undated task | 36.5 s · Pass | 7.5 s · Pass |
| Timed deadline | 92.5 s · Pass | 11.6 s · Pass |
| Timed reminder | 40.5 s · Pass | 34.1 s · Pass |
| Rename | 20.1 s · Pass | 35.0 s · Pass |
| Dependency chain | 59.3 s · Pass | 54.8 s · Pass |
| Simulated sync failure | 58.4 s · Pass | 8.3 s · Pass |

Both models passed all 12 scenarios, including six exact rendered-report checks, timed writes, dependency creation, renaming and stopping on a simulated sync failure. The median elapsed time across the six report scenarios was **11.2 seconds for Swift-Qwen4** and **6.0 seconds for Gemma**. Across the eleven ordinary scenarios it was **25.6 seconds** and **9.6 seconds**, respectively.

The evaluator checks the selected tool, read-only report state, exact rendered replies (including sync failures), task references, saved task titles and dates, and replica consistency. Inferred titles may omit unnecessary articles, while explicitly supplied titles are checked exactly. The sync-failure case was retested after adding the explicit error response; Qwen’s timed deadline was rerun after clarifying inferred-title preferences. The displayed results are the latest single run for each scenario. Prompt-cache conditions were uncontrolled.

## Build-agent deadline follow-up

On 2026-12-19, Swift-Qwen4 passed the two-turn deadline regression in **11.8 seconds** using the Build agent and direct verified confirmations. The test rejects multiple project selections before writing, creates one undated task, and updates that same UUID with Monday’s local end-of-day deadline. The final reply matches the verified confirmation exactly. The earlier focused-agent benchmark results above are the latest measurements for those scenarios.

## Run your own evaluation

[Run the bundled model evaluation](https://github.com/gridscoutnet/taskscout/blob/main/taskscout/references/model-evaluation.md) with `--profile taskscout` to test the focused agent on your local configuration. Use the same profile, cases and repeats when comparing models or runtime settings.
