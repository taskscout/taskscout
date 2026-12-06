# Taskwarrior skill

Use Taskwarrior from an agent to manage tasks, reminders, dependencies, recurrence, and daily agendas. Common reports return compact JSON. The skill also documents direct use of the Taskwarrior CLI and includes optional linter and auto-completion hooks.

Start with the [setup guide](taskwarrior/references/setup.md). It covers Taskwarrior 3.6+, WingTask, alternative sync backends, and local-only operation. Install the entire [skill directory](taskwarrior/) so the references, scripts, and hooks stay with it.

The [skill instructions](taskwarrior/SKILL.md) describe the supported workflows. Keep your own Taskwarrior configuration, database, and credentials outside the repository.

## Apps by role

- **Task management.** Taskwarrior stores tasks and runs reports and hooks.
- **Sync and web access.** WingTask is the primary suggestion. Other Taskwarrior sync backends and local-only operation also work. Use the [setup guide](taskwarrior/references/setup.md) to choose.
- **Agent apps.** Codex has worked well in everyday use. OpenCode was used in our local trials.
- **Model runtimes.** Codex provides hosted models. LM Studio runs the local candidates below.
- **Command execution.** Choose an agent with a runner that accepts an executable and argument array and exposes command results.

Use [private label metadata](taskwarrior/references/setup.md#private-label-metadata) for personal names, meanings, and naming conventions.

## Model and tool recommendations

These recommendations come from a small set of Taskwarrior trials. Results depend on the model, quantization, runtime, and execution tool together.

### Models

- **GPT-6.2 Sol in Codex is our first hosted recommendation.** The skill maintainer reports excellent results in everyday Taskwarrior use. Use this setup as a practical baseline when evaluating a local model. [GPT-6.2 Sol](https://openai.com/index/introducing-gpt-6-2-astra-sol/)
- **`gpt-oss-20b` at medium reasoning as the first local candidate.** For an Apple Silicon Mac with 24 GB of unified memory, try the MXFP4-Q8 MLX build in LM Studio, with one model loaded and an 8K context to start. This setup is planned for Taskwarrior testing. [LM Studio model listing](https://lmstudio.ai/models/openai/gpt-oss-20b)
- **Qwen3.5-9B 4-bit MLX as a smaller local candidate.** Start with thinking disabled if the runtime supports it, then measure responsiveness and completion. This build is untested in our Taskwarrior workflow. [Qwen model card](https://huggingface.co/Qwen/Qwen3.5-9B) · [MLX build](https://huggingface.co/lmstudio-community/Qwen3.5-9B-MLX-4bit)
- **Gemma 4 E2B for supervised reads.** It produced a correct agenda with compact output in one OpenCode trial and timed out after retrieving the data in another. A write trial created duplicate tasks and skipped sync. Keep approval on for writes until the specific setup passes repeated tests.

### Execution tools

- **Use ordinary `task` commands through a direct argument-list runner.** Pass the executable and each argument separately. Node's `execFile` is one option. Look for explicit working-directory, timeout, exit-status, stdout, and stderr support, plus approval controls for writes.
- **Use the bundled compact report script for routine reads.** It keeps report order, deduplicates agenda entries, and gives the model only the descriptions. Use full task records to verify writes. [Report recipes](taskwarrior/SKILL.md#filters-and-reports)
- **For local inference, pair a skill-aware agent with LM Studio.** OpenCode with LM Studio retrieved compact Taskwarrior reports in our trials. Check that your agent exposes direct argument-list execution before relying on the skill for live writes.

Look for reliable skill loading, exact tool arguments, and the ability to finish after reading tool output. In a disposable database, repeat two checks: ask for today's agenda and confirm the actual list, then request one undated task and verify exactly one record after sync. Compare time to a correct, verified result.
