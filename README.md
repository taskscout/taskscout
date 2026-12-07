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
- **Local candidates.** In LM Studio, try `gpt-oss-20b` MXFP4-Q8 MLX at medium reasoning on a 24 GB Apple Silicon Mac. Start with an 8K context. Qwen3.5-9B 4-bit MLX with thinking disabled is a smaller candidate. These setups await Taskwarrior testing. [gpt-oss-20b](https://lmstudio.ai/models/openai/gpt-oss-20b) · [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B)
- **Gemma 4 E2B.** OpenCode trials produced mixed agendas and duplicate tasks. Supervise writes.
- **Execution.** Use an argument-list runner, such as Node’s `execFile`, with exit status, stdout, stderr, timeouts, and write approvals.

Test in a disposable database. Ask for today’s agenda, then request one undated task. Check that the agent lists the agenda and creates exactly one verified record.
