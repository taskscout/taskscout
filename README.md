# TaskScout

Task management in chat, built on Taskwarrior. No Taskwarrior experience needed.

[Documentation](https://taskscout.gridscout.net/) · [Install](docs/install.md) · [Update](docs/install.md#update-taskscout) · [Skill](taskscout/SKILL.md)

## Documentation site

The **Documentation** workflow builds pull requests and deploys `main` to GitHub Pages.

To preview, install `docs/requirements.txt` in a virtual environment, run `python docs/build.py`, and serve `.pages-site`.

The example conversation’s portrait adapts [Mudflap girl](https://commons.wikimedia.org/wiki/File:Mudflap_girl.svg) by Szczepan1990. The portrait is mirrored, cropped, and recolored under [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/).

## Apps by role

- **Tasks.** Taskwarrior stores and reports on tasks.
- **Sync.** WingTask is the suggested service. Other Taskwarrior backends and local-only use work too.

## Models and execution

- **Hosted.** GPT-6.2 Sol in Codex has worked well in daily use. [GPT-6.2 Sol](https://openai.com/index/introducing-gpt-6-2-astra-sol/)

### What the model does

TaskScout asks the model to identify the user’s intent, choose a helper, pass the requested fields, and summarize the result. The helpers run Taskwarrior, synchronize with the configured backend, and verify the stored record. For example, an undated add checks for an existing matching task, syncs after a write, and verifies the resulting record by UUID. The model can then confirm the exact title and whether it was created or already existed.

This division makes a lightweight model worth testing. The model still has to select the correct helper, preserve the requested fields, stop on sync failure, and report only what the helper verified. Evaluate those behaviors directly, along with elapsed time. Model size alone says little about end-to-end OpenCode latency.

### OpenCode and LM Studio trials

These are end-to-end session times from a small set of TaskScout trials on an ARM64 system with a 15-core CPU and a 16-core integrated GPU. The CPU and GPU share 48 GB of RAM with a rated memory bandwidth of 307 GB/s. The inference budget was 24 GB. Each model ran on its own. Listed weight sizes exclude the context cache and runtime overhead. Peak memory use was unmeasured.

| Model | Observed result |
| --- | --- |
| Gemma 4 26B A4B QAT, 4-bit MLX (15.6 GB) | Current default on the test host. Six isolated requests took 2.9–10.8 seconds. The replica confirmed both reminders and the same-UUID rename. It reported the simulated sync failure, retried malformed commands on rename and next tasks, and printed raw thinking markers. A fresh default-model agenda took 9.3 seconds and still showed the markers with thinking disabled in the request. |
| Qwen3.5-9B, 8-bit MLX (10.5 GB) | Passed isolated agenda, next-task, reminder, rename, and sync-failure checks after prompt tuning. Two subsequent everyday requests took 221 and 327 seconds. |
| GPT-OSS-20B, MXFP4 MLX (12.1 GB) | Completed two smoke tests in 8–9 seconds. After a successful synced write, it attempted an unrelated automation call and exposed internal syntax in the confirmation. |
| Qwen3-Coder-30B-A3B Instruct, 4-bit MLX (17.2 GB) | Returned an agenda in 6 seconds, then repeatedly called an unavailable tool on a reminder request. |
| Qwen3.8-27B, 4-bit MLX (16.1 GB) | Returned an agenda in 150 seconds. |
| Qwen3.6-35B-A3B, 4-bit MLX (20.4 GB) | With thinking requested, verified both reminders and the same-UUID rename, handled the sync failure, and gave clean replies. Requests took 12–62 seconds. With thinking disabled in the request, it still generated reasoning tokens and asked for a date on an undated reminder. |
| Ministral 3 8B Instruct, 4-bit MLX (5.6 GB) | Six requests took 2.8–13.6 seconds with clean replies. It verified the dated reminder and same-UUID rename and stopped on failed sync. For an undated request, it chose the dated helper and added an unrequested midnight wait date, confirmed on the replica. |
| Nemotron 3 Nano 30B A3B, 4-bit MLX (17.8 GB) | Six requests took 22.3–93.1 seconds at 12K context. Replies were clean, and the sync replica confirmed both reminders and the same-UUID rename. It stopped on failed sync and ran an extra sync after the verified undated add. Gemma remains the faster default. The six sessions recorded 943–3,877 reasoning tokens each despite requesting thinking off, so the trial did not isolate the cost of inference with reasoning disabled. |
| Nemotron 3 Nano 4B, Q4_K_M GGUF (2.84 GB) | Six requests took 10.5–56.6 seconds at 16K context. The replica confirmed an undated add and a same-UUID rename. The dated reminder had the right time but changed the requested title. The model used the agenda helper for next tasks and made an extra skill call after a failed sync before reporting the error. Replies contained no raw thinking markers. |

**Nano 4B references.** [NVIDIA model card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16) · [Q4_K_M build](https://huggingface.co/lmstudio-community/NVIDIA-Nemotron-3-Nano-4B-GGUF/blob/main/NVIDIA-Nemotron-3-Nano-4B-Q4_K_M.gguf)

**30B reasoning-off follow-up.** In a synthetic tool-call probe on the same 4-bit MLX build, all three OpenAI-compatible settings tested (`chat_template_kwargs.enable_thinking: false`, `reasoning_effort: "none"`, and top-level `enable_thinking: false`) still produced reasoning tokens. LM Studio’s native endpoint rejected `reasoning: "off"` because the loaded build did not expose a reasoning control. End-to-end TaskScout latency with reasoning disabled remains unmeasured.

**Nemotron references.** [NVIDIA model card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16) · [MLX build](https://huggingface.co/lmstudio-community/NVIDIA-Nemotron-3-Nano-30B-A3B-MLX-4bit)

**Gemma references.** [Google model card](https://huggingface.co/google/gemma-4-26B-A4B-it) · [LM Studio build](https://huggingface.co/lmstudio-community/gemma-4-26B-A4B-it-QAT-MLX-4bit)

- **Gemma 4 E2B.** OpenCode trials produced mixed agendas and duplicate tasks. Supervise writes.
- **Execution.** Use an argument-list runner, such as Node’s `execFile`, with exit status, stdout, stderr, timeouts, and write approvals.

Test in a disposable database with a separate sync replica. Check the agenda and next-task list, add an undated task and a dated reminder, and rename an existing task. Verify the fields and UUIDs on the replica. Simulate a sync failure and check that the reply reports it without showing a stale agenda. Measure elapsed time from prompt submission through the final reply on both fresh and repeat requests.
