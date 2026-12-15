# Check local model replies

Use this check when setting up a new model for TaskScout in OpenCode with LM Studio, or when you see stray control tags in a reply. It sends a short prompt and a fabricated tool result to LM Studio on the local loopback connection. It does not read or update your tasks.

Run `scripts/reply_filter.py` with Python 3.9 or later. Use the model ID without the `lmstudio/` prefix. Set `--upstream` to the loopback URL that reaches LM Studio directly, before routing through the filter. If LM Studio runs on another machine, use the local port of its SSH tunnel. The examples use port 1234 for a direct local connection.

```sh
python3 scripts/reply_filter.py probe --upstream http://127.0.0.1:1234/v1 --model MODEL_ID
```

- `known_marker` means the server streamed a recognized empty marker as reply text. Offer to apply the returned literal prefix for this model. Wait for the user’s approval before starting a filter or changing their routing.
- `clean` means the synthetic reply had the expected content without a recognized stray marker. No filter is needed based on this check.
- `unrecognized_marker` or `inconclusive` calls for review. Keep the original reply intact and diagnose the runtime or tool call separately.

## Apply a confirmed rule

Reuse an existing local filter for this upstream if one is already running. Otherwise, save the model-to-prefix map in a local JSON file and start the listener on a free loopback port. Use the exact prefix returned by the probe. For example:

```json
{
  "MODEL_ID": "<|channel>thought\n<channel|>"
}
```

```sh
python3 scripts/reply_filter.py serve --upstream http://127.0.0.1:1234/v1 --port 1236 --rules /path/to/reply-filter-rules.json
```

Use the same upstream URL for `probe` and `serve`. For example, if your SSH tunnel listens on port 1235, pass `--upstream http://127.0.0.1:1235/v1` to both commands and keep the filter listener on port 1236. If an existing filter returns HTTP 502, check its configured upstream and restart the filter service after correcting it.

Before changing OpenCode, probe the listener at `http://127.0.0.1:1236/v1` and verify a clean reply. Back up the OpenCode configuration, then merge `"settings": {"baseURL": "http://127.0.0.1:1236/v1"}` into the matching `providers.lmstudio.models.MODEL_ID` entry. Keep the provider’s default URL and other model settings. Reload OpenCode and verify the selected model with a disposable TaskScout fixture. Restore the previous model URL if validation fails.

The listener must be running whenever the model uses that URL. Use your normal user-service manager if you want it to start at login. To revert, restore the previous model URL and reload OpenCode. The filter strips only the exact configured prefix in reply text and preserves tool calls and separate reasoning fields.
