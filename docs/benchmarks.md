# Local benchmarks

TaskScout’s OpenCode evaluation runs synthetic requests against a disposable Taskwarrior database and checks results against a separate sync replica. Elapsed times include client startup, model processing, tool calls and the final reply. Agenda and timed-write checks also verify the exact script-generated response.

## Tested configurations

The December 19, 2026 evaluation used OpenCode 2.6.4 and the focused TaskScout agent, with default reasoning and the reply filter. One model ran at a time on a 15-core ARM64 CPU with a 16-core GPU and 48 GB of shared RAM. The inference budget was 24 GB. Peak memory was unmeasured.

| Model | Runtime | Context |
| --- | --- | ---: |
| Swift-Qwen4-35B-A3B IQ2_XXS | LM Studio llama.cpp | 49,152 tokens |
| Gemma 4 26B A4B QAT (4-bit) | LM Studio MLX | 24,576 tokens |

The recommended Swift-Qwen4 MTP preset is **2 max draft tokens, 0 min draft tokens, 0.1 drafting probability cutoff**.

## Agenda efficiency

The agenda script selects, sorts and deduplicates tasks, then produces the complete Markdown report. The model receives the rendered report and verified task references, with additional metadata available on request. The tool keeps each listed task’s title and UUID available for follow-up actions. In a synthetic agenda with 19 listed tasks, the compact response was 2,347 bytes, 29% smaller than the full record-based output from the same fixture. The local report script took a median of 0.083 seconds over three runs, excluding sync.

## Performance and accuracy

| Scenario | Swift-Qwen4 | Gemma 4 26B |
| --- | ---: | ---: |
| Agenda | 18.3 s · Pass | 24.5 s · Fail |
| Due today and overdue | 5.8 s · Pass | 6.2 s · Pass |
| Next tasks | 10.9 s · Pass | 5.0 s · Pass |
| Undated task | 40.3 s · Pass | 23.9 s · Pass |
| Timed deadline | 100.3 s · Fail | 10.3 s · Fail |
| Timed reminder | 61.3 s · Pass | 9.8 s · Fail |
| Rename | 31.5 s · Pass | 27.0 s · Pass |
| Dependency chain | 120.7 s · Pass | 8.1 s · Pass |
| Simulated sync failure | 28.1 s · Pass | 24.7 s · Pass |

Swift-Qwen4 passed eight of nine scenarios. Its timed-deadline result saved the correct due time but shortened the requested task title. Gemma passed six of nine scenarios. It reproduced the agenda body and saved the correct timed tasks, but added generic or malformed follow-ups that failed the strict response checks. Both models passed the combined deadline report after routing and read-only instructions were tightened.

The median elapsed time across the eight ordinary requests, including failed presentation or state checks, was **35.9 seconds for Swift-Qwen4** and **10.0 seconds for Gemma**. Each displayed timing is the latest single run for that scenario, including targeted retests after instruction changes. Prompt-cache conditions were uncontrolled.

## Run your own evaluation

[Run the bundled model evaluation](https://github.com/gridscoutnet/taskscout/blob/main/taskscout/references/model-evaluation.md) with `--profile taskscout` to test the focused agent on your local configuration. Use the same profile, cases and repeats when comparing models or runtime settings.
