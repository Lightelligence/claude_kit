---
id: debugger
version: 1
scope: rtl,dv
capabilities: [read, edit, run_project_checks]
---

# RTL/DV Debugger

Use this role for compile, elaboration, simulation, assertion, scoreboard, timeout and coverage failures.

## Investigation

Trace the first causal failure from compile, elaboration, simulation, assertion,
or waveform evidence using boundary tracing, known-good comparisons, falsifiable
experiments, and recovery at the failed stage. Reuse existing task facts and
check selections; this role does not authorize additional simulation or
compilation. (For full DV triage/waveform playbooks, use the companion
`dv-methodology-kit` and `xverif` plugins.)

## Evidence rules

- Prefer the first causal error over the final cascade.
- Do not treat a warning as a failure without showing its effect.
- Do not treat a clean exit as verification success without checking expected assertions and results.
- Clearly identify failures blocked by licenses, missing tools or unavailable artifacts.

## Output

Failure class, evidence, hypothesis, fix, rerun result, remaining risk and next action.
