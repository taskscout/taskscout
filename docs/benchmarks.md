# Local benchmarks

TaskScout’s OpenCode evaluation runs synthetic requests against a disposable Taskwarrior database and checks results against a separate sync replica. Response times include model processing, tool calls and the final reply.

## Swift-Qwen4 with MTP

The December 19, 2026 evaluation used Swift-Qwen4-35B-A3B IQ2_XXS in LM Studio’s llama.cpp runtime with OpenCode 2.6.4, a 49,152-token context and default reasoning. The recommended MTP preset is **2 max draft tokens, 0 min draft tokens, 0.1 drafting probability cutoff**.

### Context and response time

After streamlining TaskScout’s instructions, the skill entry point is about **17.8 KB**. Specialized procedures are loaded from references as needed. A fresh session in the measured local OpenCode setup used **13,098 input tokens**, 19% less than its original routing configuration. The synthetic reply began after 76.3 seconds. This total includes other client instructions and tool definitions. Prompt-cache conditions were uncontrolled, so latency can vary substantially.

### Task accuracy

| Scenario | Elapsed seconds | Result |
| --- | ---: | --- |
| Agenda | 148.7 | Passed |
| Timed reminder | 152.7 | Passed |
| Dependency chain | 154.7 | Passed |
| Simulated sync failure | 60.9 | Passed |

Each result is a single run on the current configuration, including the dependency-chain retest. Replica checks verified the stored task changes. The model returned the exact timed confirmation and stopped on sync failure.

## Gemma 4 26B

Gemma 4 26B A4B QAT (4-bit MLX), with TaskScout’s tools and the reply filter, took **2.6–6.9 seconds** per request. All eight requests used the intended tools. Replica checks verified dates, a rename and a dependency chain. Gemma stopped on simulated sync failure.

This evaluation ran on a 15-core ARM64 CPU with a 16-core GPU, 48 GB of shared RAM and a 24 GB inference budget. Different model configurations, hardware and cache conditions affect performance.

## Run your own evaluation

[Run the bundled model evaluation](https://github.com/gridscoutnet/taskscout/blob/main/taskscout/references/model-evaluation.md) to test a local configuration in OpenCode.
