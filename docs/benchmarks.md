# Local benchmarks

TaskScout’s OpenCode evaluation runs synthetic requests against a disposable Taskwarrior database and checks results against a separate sync replica. Elapsed times include model processing, tool calls and the final reply.

## Swift-Qwen4 with the focused TaskScout agent

The December 19, 2026 evaluation used Swift-Qwen4-35B-A3B IQ2_XXS in LM Studio’s llama.cpp runtime, OpenCode 2.6.4, a 49,152-token context and default reasoning. The recommended MTP preset is **2 max draft tokens, 0 min draft tokens, 0.1 drafting probability cutoff**.

The focused TaskScout agent uses a compact system prompt, reads detailed references on demand and limits available tools to TaskScout and documentation reading. In an isolated agenda test the initial prompt dropped to **8,226 input tokens**, 49% fewer than the full-skill evaluation. A separate request inspection found 29 tool definitions in the focused profile compared with 44 in the full evaluation profile.

### Performance and accuracy

| Scenario | Focused agent | Time reduction vs. full profile | Result |
| --- | ---: | ---: | --- |
| Agenda | 56.3 s | 62% | Passed |
| Timed reminder | 11.0 s | 93% | Passed |
| Dependency chain | 67.7 s | 56% | Passed |
| Simulated sync failure | 59.5 s | 2% | Passed |

The median elapsed time for the three ordinary requests was **56.3 seconds**, an observed reduction of 63%. All replica checks passed, including correct dependency creation, the exact timed confirmation after retesting and stopping on sync failure. These are single-run results per scenario, including a reminder retest. The full-profile comparison comes from earlier runs with the same model and context. Prompt-cache conditions were uncontrolled, and differences in elapsed time can reflect cache reuse as well as the smaller prompt.

## Gemma 4 26B

Gemma 4 26B A4B QAT (4-bit MLX), with TaskScout’s tools and the reply filter, took **2.6–6.9 seconds** per request. All eight requests used the intended tools. Replica checks verified dates, a rename and a dependency chain. Gemma stopped on simulated sync failure.

This evaluation ran on a 15-core ARM64 CPU with a 16-core GPU, 48 GB of shared RAM and a 24 GB inference budget. Different model configurations, hardware and cache conditions affect performance.

## Run your own evaluation

[Run the bundled model evaluation](https://github.com/gridscoutnet/taskscout/blob/main/taskscout/references/model-evaluation.md) with `--profile taskscout` to test the focused agent on your local configuration. Use the same profile, cases and repeats when comparing runtime settings.
