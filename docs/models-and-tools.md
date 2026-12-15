# Models and tools

## Working setups

| Where the model runs | Client and runtime | Model | Proven strengths |
| --- | --- | --- | --- |
| Hosted | ChatGPT Codex | [GPT-6.2 Sol](https://openai.com/index/introducing-gpt-6-2-astra-sol/) | <ul><li>TaskScout</li><li>Research</li><li>Coding</li></ul> |
| Local, preferred | OpenCode with LM Studio | [Swift-Qwen4-35B-A3B IQ2_XXS](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-GGUF/tree/main/IQ2_XXS) (23.4 GB), MTP=3 | <ul><li>TaskScout</li><li>Research</li></ul> |
| Local | OpenCode with LM Studio | [Gemma 4 26B A4B QAT, 4-bit MLX](https://huggingface.co/lmstudio-community/gemma-4-26B-A4B-it-QAT-MLX-4bit) (15.6 GB) | <ul><li>TaskScout (predefined queries)</li></ul> |

These setups use Taskwarrior to store tasks. Use WingTask or another Taskwarrior backend for sync, or keep the database local.

## How TaskScout runs tasks

**Helpers** are scripts that run Taskwarrior, sync tasks, and verify changes. **Tools** are named actions an AI agent can call, such as “next tasks” or “rename task.” TaskScout’s **local MCP server** exposes those actions to compatible clients such as OpenCode, Codex, and Claude Code. Agents with shell access can also run the helpers directly. Using the tools from a web chat requires a separate remote connection.

## Running TaskScout locally

Start with a **24K token context** in LM Studio and set the OpenCode model limit to match. One TaskScout session started with about **10K input tokens** after OpenCode included its instructions and tool definitions. An 8K token window was too small for that setup. Other clients and configurations have different prompt sizes. Leave room for conversation history, tool results, and the answer.

Swift-Qwen4 is the preferred setup for the project maintainer. The tested configuration used LM Studio’s llama.cpp runtime, IQ2_XXS GGUF, and MTP speculative decoding with up to three draft tokens. For a smaller download, Gemma remains an option. In eight isolated OpenCode tests, the 15.6 GB Gemma build with dedicated TaskScout tools and the reply filter answered in **2.6–6.9 seconds**. The inference budget was 24 GB. Peak memory use was unmeasured.

The model has a focused job. It interprets the request, chooses a named tool, and summarizes the result. The helpers run Taskwarrior, synchronize changes, and verify the stored records. [Benchmark results](benchmarks.md) · [Run your own evaluation](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/model-evaluation.md) · [OpenCode tool setup](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/opencode-tools.md)

The test system had a 15-core ARM64 CPU, a 16-core integrated GPU, and 48 GB of shared RAM rated at 307 GB/s.

If raw tags appear in a reply, ask TaskScout to check your local model. It can offer a filter for a recognized marker. If you reach LM Studio through an SSH tunnel, point the filter at the tunnel’s local port. [Reply filter setup](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/local-model-replies.md)

## Enhanced burndown charts

Ask for task history or a burndown to get activity totals and a chart. When TaskScout can establish the opening backlog, the chart shows completions and scope changes separately. Completing tasks lowers the top of the open-work portion of the bar. Adding tasks lowers the bottom below the opening baseline as scope grows, and deleting tasks raises it. The gap between those edges is the remaining backlog.

Daily or weekly bars distinguish pending, started, and completed tasks. When the backlog is shrinking and there’s enough history, the chart estimates when it will clear at the observed pace.
