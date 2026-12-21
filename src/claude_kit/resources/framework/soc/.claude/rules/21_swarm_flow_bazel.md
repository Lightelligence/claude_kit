---
paths:
  - "hw/**"
---

# Focused RTL/DV development

Use the existing project context and only the affected source/rules. One owner
handles a bounded change; do not spawn a full delivery team for routine edits.
RTL owners edit RTL; DV owners edit `hw/dv/**`; route BUILD/vendor dependency
changes to integration. Keep generated logic in its reviewed generator flow.

The check-selection and execution contract is the **DV check menu** in
`.claude/CLAUDE.md` and `.claude/references/project-workflow.md`. Reuse the engineer's explicit choices;
do not ask twice. RTL `soc_lint` does not validate DV; `soc_comp` compiles an
actual DV bench/test without simulation. A selected `soc_sim` includes compilation.
Discover targets from the task and BUILD metadata, never assume one test or top.
Use bounded MCP evidence, not ad-hoc shell EDA. Report each selected check,
including blocked/not-run items, actual run IDs and artifact paths. Synthesis
is not timing closure; only real STA reports justify timing claims.

For material RTL edits follow `10_rtl_change_gate.md`; do not waive its risk gates.
When a task enters a pipeline/delivery workflow, read `00_loop_modes.md`,
`01_swarm_flow.md`, `03_exceptions.md` and the selected state/review rules once.
Use the state CLI, never handwritten state. Fresh validated artifacts are
required for closure; missing or unselected checks leave `needs-validation`.
Delivery/recovery/agent routing does not grant permission to run EDA.
