# RTL / SoC Design Kit Rules (`claude-kit`)

This plugin provides **RTL design, SoC integration, CRG/register/memory generators, 14 protocol packs, and the lightweight `soc-lsp` MCP server**.

## Companion Plugin Boundaries (Zero Overlap)
- **DV methodology, testplans, performance sign-off, coverage closure, GLS/CSR/reset/heartbeat checks**: provided by `dv-methodology-kit@lightelligence`.
- **FSDB waveform, VDB coverage, bit/entry, log & SVA MCP tools (`xverif`, `x-npi`, `xsimdebug`, `xwiki`)**: provided by `xverif@lightelligence`.
- Do not duplicate `dv-methodology-kit` rules or manually register duplicate `xverif` MCP servers here.

## Navigation & Coding Guardrails
- For SystemVerilog/Verilog (`.sv`, `.svh`, `.v`, `.vh`) navigation, prefer the default `soc-lsp` MCP server for symbol/definition/reference lookups and post-edit diagnostics; fall back to scoped `rg` for literal text or macro-heavy code.
- Apply lowRISC Verilog coding style (`src/claude_kit/resources/framework/soc/.claude/references/lowrisc-style-guides/VerilogCodingStyle.md`) strictly to **in-house RTL**; treat vendor IP/VIP and generated outputs as read-only unless explicitly authorized.
- Edit generator source inputs (Excel/YAML/memmap specs) rather than hand-patching generated RTL outside declared custom regions.

## On-Demand Generators
- Only lightweight `soc-lsp` is enabled by default to keep startup fast and context lean.
- Heavy `silicon-crew` generator MCP servers (`yml2reg`, `crg-gen`, `crg-req-to-design`, `cr-tree-diag-gen`, `excel-yml-gen`, `gen-asic-memmap`, `gen-memwrap`, `soc-build`, `soc-integrate`, `soc-integrate-bazel`, `soc-openroad`) are opt-in on demand via `python3 <plugin>/scripts/claude_kit_plugin.py serve <name>` or `opencode --with-generators`.
- Never auto-run synthesis, CDC, lint, or simulation jobs without explicit engineer authorization.
