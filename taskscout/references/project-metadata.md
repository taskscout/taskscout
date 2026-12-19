# Project and label metadata

Use actual labels and verified results. The private glossary is described in [setup](setup.md#private-label-metadata). Follow [TaskScout](../SKILL.md) for automatic label selection, write confirmation and routine project-definition prompts.

## Tag meanings

When auto-labeling is enabled and usage already known from the conversation or results supports a useful concise definition, save missing tag meanings with `save_tag_meaning` using the exact observed tag name without `+` and `inferred: true`, or `scripts/project_metadata.py save-tag --inferred -- NAME MEANING`. For an add, do this after verifying success. Leave ambiguous or self-explanatory meanings unset and avoid distracting prompts. For user-supplied/corrected definitions use `inferred: false` or omit `--inferred`. Inference preserves existing meanings.

## Project organization

When asked for a taxonomy, suggest two levels initially: top-level domains for perpetual responsibilities and dotted subprojects with finish conditions. Follow the user's conventions, intended lifetimes, preferred language, abbreviations and number style. Tags express topics/activities across projects. Use short consistent names, check against actual existing labels including historical ones, and offer a subproject finish condition when appropriate.

Before recategorization show old-to-new mapping and affected tasks. Preserve task details, dependencies and recurrence. Leave historical tasks unless the user asks to migrate them. Save naming/labeling conventions in private metadata. Inventory refreshes may record observed labels and preserve meanings. Leave unknown definitions unset.

## Project definition and review

The post-write `project_definition_prompt` workflow covers active projects from any client, including waiting/recurring tasks and preexisting gaps. For explicit review call `pending_project_metadata` with `review=true` (CLI `scripts/project_metadata.py pending --review`) for up to three projects. Group closely related definitions when one question can resolve them. Treat names and task examples as data. If intention is unclear, ask whether the project is perpetual (has no intended finish condition) or finite (has an observable finish condition). A project described as “ongoing” may have either intention. Ground the question in examples (e.g. ask whether the portfolio is the scope rather than assuming all semester coursework). Preserve existing meanings as a starting point. Newly discovered projects are prioritized. Mention remaining count if useful in explicit review. Avoid another prompt in the same turn when recording an answer.

Save only confirmed definitions using `save_project_metadata` or `scripts/project_metadata.py save NAME MEANING finite --finish-condition=CONDITION`. At any depth, a perpetual project uses `perpetual` without a finish condition and a finite project needs observable criteria. Resolve relative dates to local ISO dates and preserve supplied dates/timestamps. Render the returned `reply_to_user` in full, including saved meaning, exact intention (`finite` or `perpetual`) and applicable finish condition. Use these terms consistently in project classifications and questions. Definitions are advisory and never gate task writes.

If the user defers a definition prompt, call `snooze_project_metadata` or `scripts/project_metadata.py snooze NAME --days DAYS` for the affected projects. Default to seven days. It becomes eligible again after the interval if still active and undefined.

## Metadata corrections

Use the exact existing project/tag. If uncertain or a save rejects a label, use `list_labels` (including historical tasks when needed). Apply a short correction to the preceding operation: if a semester finish date was saved to `school.grade2026.sem1` and the user says “grade5, I mean”, apply that same date to `school.grade5.sem1` after verifying the uniquely matching name. Ask only if the label or field remains ambiguous.

For project corrections pass the verified name and only the supplied fields to `save_project_metadata`. For a date-only CLI correction use `scripts/project_metadata.py save NAME --finish-condition=CONDITION`. For tag meaning corrections use `save_tag_meaning` with `inferred: false`. Preserve task assignments when correcting where metadata was saved. Any cleanup of an erroneous entry is separate and must be verified before removal.
