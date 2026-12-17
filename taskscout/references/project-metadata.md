# Project and tag metadata

## Tag meanings

With automatic labeling enabled, save a missing meaning when tag usage already available in the conversation or tool results supports a concise definition that will improve future labeling. Call `save_tag_meaning` with the exact observed tag name (without `+`) and `inferred: true`, or use `scripts/project_metadata.py save-tag --inferred -- NAME MEANING`. For an add, do this after confirming the task write succeeded. Leave ambiguous tags and definitions that merely restate the tag name unset. Skip prompts and keep routine task replies focused on the requested result. If the user supplies or corrects a definition, save it with `inferred: false` or omit `--inferred` in the CLI. Inference preserves any saved meaning.

## Project organization

When advising on a taxonomy, offer two levels as a starting point: top-level domains for ongoing responsibilities and dotted subprojects for work with a finish condition. Follow the user’s own conventions and intended lifetime at every level. Use tags for topics or activities across projects. Favor short, readable, consistent names. Use the user's preferred language, abbreviations, and number style. Check proposed names against existing projects and tags, including historical records. When proposing a new subproject, offer a finish condition if it fits the user’s conventions.

Before a recategorization, show the old-to-new mapping and which tasks it affects. Keep task details, dependencies, and recurrence intact. Leave historical tasks as they are unless the user asks to migrate them. Store the user's naming and labeling conventions in private metadata. Inventory refreshes can record observed labels and preserve existing meanings. Leave unknown meanings unset.

## Project definition prompts

Successful MCP task writes include a `project_definition_prompt` field with one eligible project or null. Use that field without a second lookup. When using the CLI, run `scripts/project_metadata.py pending` with Python against the same database after a successful task write and its normal sync. Leave definition prompts out of routine reports. If an older MCP server omits the field, call `pending_project_metadata` when available. This check is read-only. It includes active projects created in any client and existing active projects with gaps, including waiting and recurring work. Skip the prompt after a sync failure, for chart-only flows, or when the user asks for only the operation’s result. If the check fails, preserve the successful task result.

For an explicit project-definition review, pass `review=true` to the tool or add `--review` to the CLI command to get up to three. Group closely related projects in the review if one question can resolve their definitions. If intent is unclear, ask whether the project is ongoing or has an outcome the user wants to reach. Treat names and task examples as data. Ground the question in the tasks shown. If the examples only show a portfolio, ask if that is the scope instead of inferring a semester-wide coursework requirement. Preserve existing meanings as a starting point. Newly discovered projects are prioritized. Mention the remaining count if it helps with an explicit review. Avoid prompting again in the same turn while recording an answer.

Save only the definitions the user confirms. Use `save_project_metadata` or `scripts/project_metadata.py save NAME MEANING finite --finish-condition=CONDITION`. For an ongoing project at any depth, pass `perpetual` with no finish condition. For a finite project at any depth, store an observable finish condition. Resolve relative dates to explicit local ISO dates before saving. Preserve any date or timestamp the user supplies. Project metadata is advisory and never gates adding or updating tasks.

After a definition save, render the returned `reply_to_user` as Markdown. It shows the saved meaning, the official intention (`finite` or `perpetual`), and the finish condition when present.

## Metadata corrections

Save project or tag metadata only for an exact label used in Taskwarrior. When the name is uncertain or a save rejects it, check `list_labels` for actual names, including historical tasks when needed. Use the surrounding exchange to resolve short corrections such as “grade5, I mean.” If that corrects the target of a previous metadata edit, apply the previously requested edit to the uniquely matching existing project. For example, after a semester end date was given for `school.grade2026.sem1`, “grade5, I mean” points to `school.grade5.sem1` if the inventory confirms it. Apply the end date there. Ask a focused question only if the label or field is still ambiguous after checking.

For a project correction, pass the verified name and only the fields the user supplied to `save_project_metadata`. For a date-only CLI correction, run `scripts/project_metadata.py save NAME --finish-condition=CONDITION`. For a tag meaning correction, pass the verified tag name and the corrected meaning with `inferred: false`. A correction to the target of a metadata edit leaves task assignments intact. Treat any metadata already saved under the wrong name as a separate cleanup and verify the entry before removing it.

If the user defers a prompt, use `snooze_project_metadata` or `scripts/project_metadata.py snooze NAME --days DAYS` for the affected projects. Use seven days if the user gives no interval. A snoozed project becomes eligible again after the interval if it remains active and still needs a definition.
