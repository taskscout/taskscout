# Evaluate a local model

Use OpenCode 2, Taskwarrior 3, LM Studio with an already-loaded model, and Python 3.10 or later. Run from the installed skill or MCP directory with the MCP component installed. Set `--context` to the context configured in LM Studio and `--timezone` to an IANA time zone. The model ID is the one reported by LM Studio’s `/v1/models` endpoint.

```sh
uv run --no-project --with mcp==1.30.0 python scripts/evaluate_model.py \
  --model swift-qwen4-35b-a3b --context 24576 --timezone America/Boise \
  --profile taskscout --repeats 3 > evaluation.json
```

OpenCode uses a temporary profile. Each request gets a fresh synthetic Taskwarrior database and a separate replica on the local filesystem. The script verifies stored fields and dependencies against the replica and simulates one sync failure per repeat. It times each request from client launch through the final reply. The JSON report includes tool calls, replies, verified synthetic records, elapsed seconds, and reasoning-token counts if the client reports them. For rendered reports and timed writes, the evaluator checks whether OpenCode displays the script’s exact Markdown report or confirmation. It checks that displayed tasks have verified UUIDs in the tool response and that no UUID leaks into the reply. Routine report and timed-write checks require the visible report or confirmation to match the script response exactly. A successful agenda with listed tasks must end with one short assistance question without alternatives or multiple named tasks. Review paraphrased task references and practicality separately. Inferred task titles accept clear variants with or without unnecessary articles; explicit rename titles must match the requested wording. Review other reply wording separately for accuracy and internal planning.

Use `--base-url` if LM Studio is reachable at a different loopback URL. Use `--case agenda` for a quick check. `--profile taskscout` runs the focused OpenCode 2 agent. `--profile full` uses the full skill as in earlier evaluations. Keep the same profile, context, cases, timeout, and repeats when comparing models or runtime settings. Record the LM Studio runtime, quantization, speculative decoding settings, and any reasoning override. Pass `--temperature` when the OpenCode model configuration specifies a temperature, so the evaluation uses the same setting. The script does not change which model LM Studio loads, measure peak memory, or change live Taskwarrior data.

For the dated follow-up regression use `--profile build --case dated_followup`. This enables synthetic project labels, checks invalid multi-project selections before writing, creates a task in one turn and adds its Monday deadline in the next. It verifies the original UUID, replica state, local due date and exact confirmation. Point `--base-url` at the loopback filter with `--direct-taskscout-replies` to exercise the deterministic rendering path.

## Performance verdict

Retain a functionally passing evaluation JSON from the unchanged revision as a baseline. Repeat the same timed evaluation with `--baseline evaluation.json` and save the new JSON separately. Use identical hardware, model/runtime settings, profile, cases, repeats and comparable cache conditions. The result includes separate functional and performance verdicts. Each scenario's median and slowest elapsed time must stay within 20% of the baseline or 2 seconds of it, whichever permits more variation. Functional or performance failures produce a nonzero exit status. A run without `--baseline` collects measurements and reports `baseline required`; it does not establish a performance pass.
