# Local benchmarks

TaskScout includes a model evaluation script for OpenCode. It runs sample requests against a disposable Taskwarrior database and checks task changes against a separate sync replica. The results below cover Swift-Qwen4 and Gemma 4 26B.

Tests ran one model at a time on a 15-core ARM64 CPU with a 16-core GPU and 48 GB of shared RAM. The inference budget was 24 GB. Peak memory was unmeasured.

Measurements have ranged from roughly 10K to 16K input tokens for fresh sessions, depending on the enabled tools and instructions. An 8K context was too small for those setups.

## Swift-Qwen4 with MTP

Swift-Qwen4-35B-A3B IQ2_XXS used LM Studio’s llama.cpp runtime, a 24K token context, and up to three MTP draft tokens. OpenCode used default reasoning settings.

The 21 ordinary requests took a median of **12.8 seconds** (5.9–43.6 seconds). All 24 replica checks passed, and the model stopped on all three simulated sync failures. Four of six timed confirmations named the wrong weekday despite correct stored dates and times.

| Scenario | Median seconds |
| --- | ---: |
| Agenda | 18.8 |
| Next tasks | 6.5 |
| Undated task | 6.8 |
| Deadline | 23.5 |
| Reminder | 12.8 |
| Rename | 9.1 |
| Dependency chain | 28.7 |
| Sync failure | 20.0 |

### Recommended MTP preset

Use **2 max / 0 min / 0.1 probability** as the starting preset for Swift-Qwen4 TaskScout sessions. In a follow-up test with a two-token cap, the 0.1 cutoff averaged 31.84 seconds versus 35.83 seconds at a zero cutoff. Each preset ran the same two requests in both orders. One request combined a completion, an add, a dependency link, and a draft. The other created a three-task chain with a timed deadline. All eight runs passed the task-state checks. The timings include model generation and tool calls.

## Instruction footprint and follow-up checks

A December 19, 2026 follow-up reduced repeated TaskScout instructions. The previously installed skill entry point was 38.3 KB. Its revised entry point is about 17.8 KB, with specialized reporting and metadata procedures available as references when needed.

The following measurements were from one OpenCode 2.6.4 installation with Swift-Qwen4-35B-A3B IQ2_XXS in LM Studio, using a 49,152-token context and the recommended two-token MTP preset. A fresh archived session received the same short synthetic reply request at each stage while the local OpenCode routing file was shortened. The routing file is specific to this installation, and these figures include the client's other instructions and tool definitions.

| Local routing | Input tokens | Time to first token |
| --- | ---: | ---: |
| Original | 16,155 | 142.1 s |
| First trim | 14,269 | 58.1 s |
| Concise routing with on-demand reference | 13,098 | 76.3 s |

The final setup sent 19% fewer input tokens. Latency varied across runs, and prompt-cache conditions were not controlled. These measurements are not a direct comparison of model inference speeds or of the packaged skill alone.

The revised skill was also checked with the disposable-database evaluation at the same context and preset. The agenda, timed reminder and simulated sync failure passed. A dependency-chain check initially made an extra linking write, so the instructions were tightened: create a missing successor with its prerequisite in the same add call. A retest verified exactly two task writes and the expected dependency in the replica. The evaluation grader was corrected to exclude the read-only label lookup from the write count, and the stored retest was rescored successfully. These are single runs, not estimates of typical response latency.

## Gemma 4 26B

In a separate run, Gemma 4 26B A4B QAT (4-bit MLX) with the packaged tools and reply filter took **2.6–6.9 seconds** per request. All eight requests used the intended tools. Replica checks verified dates, a rename, and a dependency chain. Gemma stopped on simulated sync failure.

## Run your own evaluation

Use the evaluation script bundled with TaskScout to test a model of your choice in OpenCode. [Model evaluation guide](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/model-evaluation.md)
