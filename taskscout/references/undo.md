# Undo completion or deletion

When the user asks to undo a completion or deletion, restore the same ordinary task to Pending. Use the verified UUID and exact stored title from the preceding write if available. Otherwise call `find_closed` with the title or action phrase and status `completed` or `deleted`, then verify the match. If several records plausibly match, ask which to restore. The `end` field is the closing timestamp. Call `reopen` with that UUID, exact title as `expected_title`, and the closing status as `from_status`.

Without MCP tools, use the [undo CLI recipes](cli-recipes.md#undo-completion-or-deletion). Sync before looking up the record and after attempting the change. Verify the same UUID is Pending and its `end` timestamp has cleared. Use a targeted status update so other recent edits stay in place. For a recurring task, first inspect its template or iteration metadata and any successor before changing the series.
