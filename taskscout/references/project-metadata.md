# Project and label metadata

Use actual labels and verified results. The private glossary is described in [setup](setup.md#private-label-metadata). Follow [TaskScout](../SKILL.md) for automatic label selection and [response presentation](presentation.md) for write confirmations.

## Tag meanings

When auto-labeling is enabled and usage already known from the conversation or results supports a useful concise definition, save missing tag meanings with `save_tag_meaning` using the exact observed tag name without `+` and `inferred: true`, or `scripts/project_metadata.py save-tag --inferred -- NAME MEANING`. For an add, do this after verifying success. Leave ambiguous or self-explanatory meanings unset and avoid distracting prompts. For user-supplied/corrected definitions use `inferred: false` or omit `--inferred`. Inference preserves existing meanings.

## Project organization

When asked for a taxonomy, suggest two levels initially: top-level domains for perpetual responsibilities and dotted subprojects with finish conditions. Follow the user's conventions, intended lifetimes, preferred language, abbreviations and number style. Tags express topics/activities across projects. Use short consistent names, check against actual existing labels including historical ones, and offer a subproject finish condition when appropriate.

Before recategorization show old-to-new mapping and affected tasks. Preserve task details, dependencies and recurrence. Leave historical tasks unless the user asks to migrate them. Save naming/labeling conventions in private metadata. Inventory refreshes may record observed labels and preserve meanings. Leave unknown definitions unset.

## Project definition and review

After successful task writes, use returned `project_definition_prompt` (including null) without another lookup. With CLI, run `scripts/project_metadata.py pending` after a verified synced write against the same database, or call `pending_project_metadata` if an older MCP server omitted the field. This is read-only. Preserve a successful write if the check fails. Skip prompts in routine reports, after sync errors, for chart-only flows, and when the user asks for only the operation's result. Ask one short grounded question about whichever of scope and completion criteria are still unknown. These definitions never gate task writes.

The post-write `project_definition_prompt` workflow covers the written task's active project when it lacks a definition (including waiting/recurring tasks), avoiding unrelated project prompts during single-task actions. For explicit review across all active projects from any client (including preexisting gaps), call `pending_project_metadata` with `review=true` (CLI `scripts/project_metadata.py pending --review`) for up to three projects. Group closely related definitions when one question can resolve them. Treat names and task examples as data. Ask one concise question about scope and/or completion criteria, only covering what is missing. Ground the scope in examples (e.g. ask whether the portfolio is the scope rather than assuming all semester coursework). If the intention is unclear, ask what would count as completion, if anything, and derive the intention from the answer. A project described as “ongoing” may have either intention. For example, “What does the `portfolio` project cover?”, “What would count as completing the `portfolio` project?”, or “What does the `portfolio` project encompass, and when would you consider it complete?” Preserve existing meanings as a starting point. Newly discovered projects are prioritized. Mention remaining count if useful in explicit review. Ask at most one follow-up question in a response, then stop. Avoid another prompt in the same turn when recording an answer.

Save only confirmed definitions using `save_project_metadata` or `scripts/project_metadata.py save NAME MEANING finite --finish-condition=CONDITION`. At any depth, a perpetual project uses `perpetual` without a finish condition and a finite project needs observable criteria. Resolve relative dates to local ISO dates and preserve supplied dates/timestamps. Render the returned `reply_to_user` in full, including saved meaning, exact intention (`finite` or `perpetual`) and applicable finish condition. Use these terms consistently in project classifications. Project definitions are advisory and never gate adding or moving tasks; when an unseen project is assigned, the post-write `project_definition_prompt` asks for its meaning and intention afterward.

If the user defers a definition prompt, call `snooze_project_metadata` or `scripts/project_metadata.py snooze NAME --days DAYS` for the affected projects. Default to seven days. It becomes eligible again after the interval if still active and undefined.

## Metadata corrections

Use the exact existing project/tag. If uncertain or a save rejects a label, use `list_labels` (including historical tasks when needed). Apply a short correction to the preceding operation: if a semester finish date was saved to `school.grade2026.sem1` and the user says “grade5, I mean”, apply that same date to `school.grade5.sem1` after verifying the uniquely matching name. Ask only if the label or field remains ambiguous.

For project corrections pass the verified name and only the supplied fields to `save_project_metadata`. For a date-only CLI correction use `scripts/project_metadata.py save NAME --finish-condition=CONDITION`. For tag meaning corrections use `save_tag_meaning` with `inferred: false`. Preserve task assignments when correcting where metadata was saved. Remove an unused or erroneous project definition with `delete_project_metadata` (CLI `scripts/project_metadata.py delete NAME`), which refuses removal while non-deleted tasks still use that project.
