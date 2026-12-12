# Local benchmarks

End-to-end OpenCode times on a system with a 15-core ARM64 CPU, a 16-core integrated GPU, and 48 GB of shared RAM rated at 307 GB/s. The inference budget was 24 GB, one model ran at a time, and peak memory was unmeasured. Task writes were tested in disposable databases with a separate sync replica.

## Swift-Qwen4 with MTP

Swift-Qwen4-35B-A3B IQ2_XXS ran in LM Studio’s llama.cpp runtime with a 24,576-token context and MTP enabled at up to three draft tokens. OpenCode used the model’s default reasoning settings. The package was 23.4 GB on disk. Peak inference memory and MTP’s independent effect on speed were unmeasured.

Each scenario ran three times. All 24 replica checks passed, and the model stopped on all three simulated sync failures. Four of six timed confirmations named the wrong weekday even though Taskwarrior stored the correct date and time.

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

The median across the 21 ordinary requests was **12.8 seconds** (5.9–43.6 seconds). The earlier Gemma measurements below used a separate run. [Run the model evaluation](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/model-evaluation.md)

## Earlier runs

| Model and setup | Seconds per request | Result |
| --- | ---: | --- |
| **Gemma 4 26B A4B QAT, 4-bit MLX, packaged tools and filter** | **2.6–6.9** | Eight requests used the intended tools. Verified dates, rename, and chain on the replica. Stopped on failed sync. |
| Gemma, general shell and filter | 3.7–7.2 | Verified writes. Skipped the intended next-task helper. |
| GPT-OSS-20B, MXFP4 MLX | 8–9 | Two smoke tests. Tried unrelated automation and exposed internal syntax after a verified write. |
| Qwen3.5-9B, 8-bit MLX | 221, 327 | Two everyday requests after passing isolated correctness tests. |
| Qwen3-Coder-30B-A3B, 4-bit MLX | 6 | Agenda succeeded. Reminder repeatedly called an unavailable tool. |
| Qwen3.8-27B, 4-bit MLX | 150 | Agenda succeeded. |
| Qwen3.6-35B-A3B, 4-bit MLX | 12–62 | Thinking requested. Clean replies and verified writes. Its thinking-off request still produced reasoning tokens and missed an undated add. |
| Ministral 3 8B Instruct, 4-bit MLX | 2.8–13.6 | Clean replies. Added a midnight reminder to an undated task. |
| Nemotron 3 Nano 30B A3B, 4-bit MLX | 22.3–93.1 | Clean replies and verified writes. The runtime still generated reasoning tokens with thinking off requested. |
| Nemotron 3 Nano 4B, Q4_K_M GGUF | 10.5–56.6 | Changed a reminder title and used the agenda helper for next tasks. |
