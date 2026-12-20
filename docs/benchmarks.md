# Local benchmarks

TaskScout’s OpenCode evaluation runs synthetic requests against a disposable Taskwarrior database and checks results against a separate sync replica. Elapsed times include client startup, model processing, tool calls and the final reply. Agenda and timed-write checks also verify the exact script-generated response.

## Tested configurations

The December 19, 2026 evaluation used OpenCode 2.6.4 and the focused TaskScout agent, with default reasoning and the reply filter. One model ran at a time on a 15-core ARM64 CPU with a 16-core GPU and 48 GB of shared RAM. The inference budget was 24 GB. Peak memory was unmeasured.

| Model | Runtime | Context |
| --- | --- | ---: |
| Swift-Qwen4-35B-A3B IQ2_XXS | LM Studio llama.cpp | 49,152 tokens |
| Gemma 4 26B A4B QAT (4-bit) | LM Studio MLX | 24,576 tokens |

The recommended Swift-Qwen4 MTP preset is **2 max draft tokens, 0 min draft tokens, 0.1 drafting probability cutoff**.

## Report efficiency

The Python script generates complete Markdown for the agenda, deadlines, overdue list, next actions, in-progress tasks and weekly review. Each result carries verified task and blocker UUIDs for follow-ups. Weekly reviews also retain project closeout events. Models can request additional task metadata.

With a disposable database of 36 synthetic tasks, the median script runtime for each of the six reports was **0.065–0.094 seconds** over three runs, excluding sync. The JSON responses, including the rendered Markdown and task references, ranged from 877 to 2,807 bytes.

## Performance and accuracy

| Scenario | Swift-Qwen4 | Gemma 4 26B |
| --- | ---: | ---: |
| Agenda | 59.4 s · Pass | 24.9 s · Pass |
| Due today | 23.3 s · Pass | 30.2 s · Fail |
| Due today and overdue | 38.7 s · Pass | 8.0 s · Pass |
| Next tasks | 25.0 s · Pass | 10.7 s · Pass |
| In progress | 6.3 s · Pass | 28.3 s · Pass |
| Weekly review | 26.1 s · Pass | 10.8 s · Pass |
| Undated task | 40.3 s · Pass | 23.9 s · Pass |
| Timed deadline | 100.3 s · Fail | 10.3 s · Fail |
| Timed reminder | 61.3 s · Pass | 9.8 s · Fail |
| Rename | 31.5 s · Pass | 27.0 s · Pass |
| Dependency chain | 120.7 s · Pass | 8.1 s · Pass |
| Simulated sync failure | 28.1 s · Pass | 24.7 s · Pass |

Swift-Qwen4 passed all six rendered-report checks. Gemma passed five, reproducing the due-today report body but adding a follow-up with a malformed divider. The median elapsed times across the six report scenarios were **25.5 seconds for Swift-Qwen4** and **17.9 seconds for Gemma**.

In the latest write checks, Qwen saved the correct timed deadline but shortened the requested title. Gemma saved the correct timed tasks but appended unsolicited closing questions, failing the strict confirmation checks.

The report benchmark verifies the selected tool, read-only task state, exact rendered report text, and task references. Write and sync scenarios retain their latest checks from the preceding update. Each displayed timing is the latest single run for the scenario, including targeted retests after instruction changes. Prompt-cache conditions were uncontrolled.

## Run your own evaluation

[Run the bundled model evaluation](https://github.com/gridscoutnet/taskscout/blob/main/taskscout/references/model-evaluation.md) with `--profile taskscout` to test the focused agent on your local configuration. Use the same profile, cases and repeats when comparing models or runtime settings.
