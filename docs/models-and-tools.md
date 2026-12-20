# Models and tools

## Working setups

| Where the model runs | Client and runtime | Model | Proven strengths |
| --- | --- | --- | --- |
| Hosted | ChatGPT Codex | [GPT-6.2 Sol](https://openai.com/index/introducing-gpt-6-2-astra-sol/) | <ul><li>TaskScout</li><li>Research</li><li>Coding</li></ul> |
| Local, preferred | OpenCode + LM Studio | [Swift-Qwen4-35B-A3B IQ2_XXS](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-GGUF/tree/main/IQ2_XXS) (23.4 GB) | <ul><li>TaskScout</li><li>Research</li></ul> |
| Local | OpenCode + LM Studio | [Gemma 4 26B A4B QAT, 4-bit MLX](https://huggingface.co/lmstudio-community/gemma-4-26B-A4B-it-QAT-MLX-4bit) (15.6 GB) | <ul><li>TaskScout</li></ul> |

These setups use Taskwarrior to store tasks. Use WingTask or another Taskwarrior backend for sync, or keep the database local.

## How TaskScout runs tasks

**Helpers** are scripts that run Taskwarrior, sync tasks, and verify changes. **Tools** are named actions an AI agent can call, such as “next tasks” or “rename task.” TaskScout’s **local MCP server** exposes those actions to compatible clients such as OpenCode, Codex, and Claude Code. Agents with shell access can also run the helpers directly. Using the tools from a web chat requires a separate remote connection.

## Running TaskScout locally

Set a context limit of **24K–48K tokens** in LM Studio and set the OpenCode model limit to match. Start with 24K for everyday task management and increase to 48K for longer conversations, complex requests, or research, if available memory permits. Select the focused **TaskScout** agent in OpenCode 2 for routine task management. It uses a compact prompt and a restricted tool set, with detailed TaskScout references read on demand. The starting context varies with enabled tools and instructions.

**Swift-Qwen4** is the preferred local model. **Gemma 4 26B** is a smaller download and generally faster in the latest TaskScout evaluation, although its extra follow-up text caused several strict response checks to fail. [Tested configurations and benchmark results](benchmarks.md)

For Swift-Qwen4 in LM Studio, enable **Draft MTP** and start with **Max Draft Tokens 2**, **Min Draft Tokens 0**, and **Drafting Probability Cutoff 0.1**. This is the recommended preset for TaskScout’s multi-step requests.

If raw control markers appear in a reply, ask TaskScout to check your local model. It can offer a filter for a recognized marker. [Reply filter setup](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/local-model-replies.md)
