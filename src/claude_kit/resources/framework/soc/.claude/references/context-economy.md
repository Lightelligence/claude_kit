# Context loading and kit defaults

Global rules cover modes, orchestration, execution, context discipline and source navigation. Detailed design, verification, Bazel and review rules use `paths` frontmatter. Before a stage begins, explicitly read its role/router-selected rules even if no matching file has been opened. A path scope changes automatic loading, not the applicability of a gate.

Run `python3 .claude/scripts/loop_prompt_budget.py --check` when changing instructions. It checks selected bundles and all unconditional rule files, including nested rules. The latter limit is 10,000 UTF-8 bytes. This is a source-size guard, not a tokenizer or live-session measurement. Scoped rules still consume context when matched or explicitly read.

The project kit adapter requires a task for `resolve_context`. Omitted roles/packs/skills mean empty selections; pass only the needed identifiers. `get_project_profile` provides project facts without loading guidance. Raw artifact reads stream at most 12,000 bytes by default, preserve explicit limits up to the kit maximum, and report truncation and whether the file changed during reading. Prefer log summaries, then fingerprint-checked ranges. JSON tool results retain their fields without indentation. The kit submodule pin is unchanged.

## Audit baseline

Against MR !228 commit `2e2612d`, unconditional rule text decreases from 36,835 to 7,896 UTF-8 bytes. This does not predict a percentage reduction in total session tokens: messages, tool definitions/results, selected roles and matched rules also contribute. The root entry point and existing mode bundles are checked separately.

Remaining candidates for an explicit upstream kit change: avoid duplicated provider/artifact facts in `plan_task`, and expose selective project facts in resolved context. Do not remove fields used by consumers without a contract check. Server enablement is not proof of schema loading; inspect the actual client context before changing MCP activation or tool-search settings.

Repeated compact/session failure has not been reproduced or diagnosed by this audit. Preserve a short durable checkpoint before compaction and collect the specific client error plus bounded diagnostics if it recurs; do not reload full transcripts as recovery context.
