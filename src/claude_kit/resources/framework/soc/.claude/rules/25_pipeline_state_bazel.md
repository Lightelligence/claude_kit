---
paths:
  - "**/pipeline_state.json"
---

# Bazel pipeline adaptation

Use [05_pipeline_state.md](05_pipeline_state.md) for stages, transitions,
fingerprints, invalidation and evidence requirements; do not repeat that contract.
For this checkout pass the actual `hw/rtl/<module>` workspace to the state CLI.
Generic `de/rtl` examples are not instructions to migrate this repository layout.
Only use actual artifact paths from the selected MCP result. If the state
validator cannot consume the project layout or evidence, leave the stage open
and report `needs-validation`; never invent a hash, path or PASS marker.
RTL fingerprints are computed by the state tool; do not pass `--fingerprint`.
`soc_unit_test` and `soc_syn_pr` do not supply pipeline closure evidence.
