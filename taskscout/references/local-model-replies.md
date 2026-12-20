# Check local model replies

Use this check when setting up a new model for TaskScout in OpenCode with LM Studio, or when you see stray control tags in a reply. It sends a short prompt and a fabricated tool result to LM Studio on the local loopback connection. It does not read or update your tasks.

Run `scripts/reply_filter.py` with Python 3.9 or later. Use the model ID without the `lmstudio/` prefix. Use the same LM Studio loopback URL for `--upstream` in both commands. The examples use port 1234 for LM Studio and port 1236 for the filter.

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

Before changing OpenCode, probe the listener at `http://127.0.0.1:1236/v1` and verify a clean reply. Back up the OpenCode configuration, then merge `"settings": {"baseURL": "http://127.0.0.1:1236/v1"}` into the matching `providers.lmstudio.models.MODEL_ID` entry. Keep the provider’s default URL and other model settings. Reload OpenCode and verify the selected model with a disposable TaskScout fixture. Restore the previous model URL if validation fails.

The listener must be running whenever the model uses that URL. Use your normal user-service manager if you want it to start at login. To revert, restore the previous model URL and reload OpenCode. The filter strips only the exact configured prefix in reply text and preserves tool calls and separate reasoning fields.

## Verified confirmations

For OpenCode models routed through the TaskScout loopback filter, append `--direct-taskscout-replies` to the `serve` command to display verified standalone TaskScout results directly. This applies to recognized single-task requests, timing-only follow-ups and standard reports with matching tool arguments and verified results. Successful agenda reports continue through the model so it can provide the assistance offer. The filter returns the tool's exact `reply_to_user` as an ordinary assistant response without calling the model again. Compound requests, custom details, unresolved project questions, unmatched dates, and other uncertain turns continue through the model normally. Enable the option only on a trusted loopback filter. The filter makes no task writes.
