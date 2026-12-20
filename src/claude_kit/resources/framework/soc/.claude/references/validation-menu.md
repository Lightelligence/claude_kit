## DV check menu

For a DV environment or test change, first show the engineer a proposed list.
Default lightweight checks:

- `soc_flist` — dependency query; bounded output, not a generated filelist.
- `soc_lint` — VCS-only RTL lint of an affected RTL module; does not check DV.
- `soc_comp` — DV bench/test compile-only (`--no-run`), including DV syntax.

Explicit engineer choices; never run automatically after creating or editing a
DV test:

- `soc_sim` — one selected test.
- `soc_unit_test` — one concrete `//hw/rtl/...:<target>` with `VCS` (another
  simulator only if the registered tool and target support it).
- `soc_regress` — selected regression matrix: one `soc_regress` submission with
  explicit test selectors, iterations (`test@N`), simulator and `jobs`. It runs
  the same simmer flow as `soc_sim` and reuses the bench's shared VCOMP
  database; do not fan out several `soc_sim` calls instead.
- `soc_coverage` — coverage collection.
- `soc_syn` — synthesis.
- `soc_cdc` — CDC analysis.

For several selected checks, show the full selection first, run each through its
registered MCP tool, and report per check: status, server/tool, target/test
facts, run ID, artifact/report paths, failure context. A new DV test or RTL edit
does not imply simulation or unit-test approval, and `soc_unit_test` does not
replace `soc_lint`, `soc_comp` or `soc_sim` evidence.

This policy also governs subagents, recovery and all delivery modes. A stale
stage, risk escalation or proposed plan is not approval. Reuse selections
already made. If a required check is unselected or its evidence is incompatible
with the state validator, leave the stage open as `needs-validation`; never
manufacture closure evidence.

Never invent a target or test alias; ask for the real module, top, test
selector, simulator and seed. Keep `resolve_target()`/`resolve_test()`
pass-through unless a reviewed, reusable mapping is introduced.

## Useful prompts

~~~
Plan a DV change for <module/test>. Inspect the target rules and show the
check menu, but do not run simulation yet.
~~~

~~~
I select soc_flist, soc_lint, and soc_comp for target <target>. Execute them
through the registered MCP tools and return one report per check.
~~~

~~~
I select soc_sim for test <test> with simulator <simulator> and seed <seed>.
Run only that selected MCP check and record the evidence.
~~~
