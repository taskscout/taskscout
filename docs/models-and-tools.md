# Models and tools

## Working setups

| Where the model runs | Client and runtime | Model |
| --- | --- | --- |
| Hosted | Codex | [GPT-6.2 Sol](https://openai.com/index/introducing-gpt-6-2-astra-sol/) |
| Local | OpenCode with LM Studio | [Gemma 4 26B A4B QAT, 4-bit MLX](https://huggingface.co/lmstudio-community/gemma-4-26B-A4B-it-QAT-MLX-4bit) (15.6 GB) |

Both setups use Taskwarrior to store tasks. Use WingTask or another Taskwarrior backend for sync, or keep the database local.

## How TaskScout runs tasks

**Helpers** are scripts that run Taskwarrior, sync tasks, and verify changes. **Tools** are named actions an AI agent can call, such as “next tasks” or “rename task.” TaskScout’s **local MCP server** exposes those actions to compatible clients such as OpenCode, Codex, and Claude Code. Agents with shell access can also run the helpers directly. Using the tools from a web chat requires a separate remote connection.

## Local testing

TaskScout can work with a mid-sized model in a quantized build. In eight isolated OpenCode tests, the 15.6 GB Gemma build with dedicated TaskScout tools and the reply filter answered in **2.6–6.9 seconds**. The inference budget was 24 GB. Peak memory use was unmeasured.

The model has a focused job. It interprets the request, chooses a named tool, and summarizes the result. The helpers run Taskwarrior, synchronize changes, and verify the stored records. [Benchmark results](benchmarks.md) · [OpenCode tool setup](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/opencode-tools.md)

The test system had a 15-core ARM64 CPU, a 16-core integrated GPU, and 48 GB of shared RAM rated at 307 GB/s.

If raw tags appear in a reply, ask TaskScout to check your local model. It can offer a filter for a recognized marker. [Reply filter setup](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/local-model-replies.md)
