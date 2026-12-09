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

### Local setup

**Gemma 4 26B A4B QAT, 4-bit MLX (15.6 GB)** is the current local choice. The first six TaskScout requests took 2.9–10.8 seconds. An isolated follow-up with dedicated TaskScout tools and a reply filter took 2.3–3.8 seconds for six routine requests. Eight further tests took 2.8–6.8 seconds and verified local deadline and reminder times, combined dates, and a three-task dependency chain on the sync replica. The follow-up timings apply to the experimental tool setup. [Gemma model card](https://huggingface.co/google/gemma-4-26B-A4B-it) · [MLX build](https://huggingface.co/lmstudio-community/gemma-4-26B-A4B-it-QAT-MLX-4bit)

The benchmark host was an ARM64 system with a 15-core CPU, a 16-core integrated GPU, and 48 GB of shared RAM rated at 307 GB/s. The inference budget was 24 GB, with one model loaded at a time. Peak memory use was unmeasured.

Other trials exposed different tradeoffs. Qwen3.5-9B produced clean replies but two everyday requests took 221 and 327 seconds. Ministral 8B took 2.8–13.6 seconds but added an unrequested reminder date. Nemotron 30B verified the writes but took 22–93 seconds. Nano 4B took 10.5–56.6 seconds and changed a requested reminder title. Earlier trial details are in the [benchmark history](https://github.com/jeremyreeder/taskscout/blob/51e39da9cab6e55da796d81c46c0b6a7c46384ff/README.md#opencode-and-lm-studio-trials).

**Reply check.** When setting up an OpenCode model in LM Studio, TaskScout can test a synthetic post-tool reply and offer a model-specific filter if it finds a known empty marker. [Diagnostic and setup instructions](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/local-model-replies.md)

**Execution.** Use an argument-list runner where available. Test changes in a disposable Taskwarrior database with a sync replica. Check helper choice, stored UUIDs and fields, and the final reply. Include a failed-sync test and measure elapsed time from prompt submission through the final reply.
