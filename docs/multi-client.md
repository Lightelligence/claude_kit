# Multi-Client Unification (`claude`, `opencode`, `codex`, `agy`)

`claude_kit` acts as the single source of truth for **Claude Code**, **OpenCode**, **Codex**, and **Antigravity CLI (`agy`)** at both the project and user-global levels.

## 1. Project-Level Sync (`claude-kit clients sync`)

From any project that uses `.claude/`, `.mcp.json`, and `CLAUDE.md` as its canonical source:

```bash
python3 third_party/claude_kit/bin/claude-kit clients sync \
  --project-root . \
  --clients claude,opencode,codex,agy
```

What gets projected:

- **Shared Rules**: `AGENTS.md` (created as a concise bridge if absent; existing project-owned `AGENTS.md` is preserved untouched).
- **Shared Skills**: `.agents/skills/<name>` symlinked to `../../.claude/skills/<name>` (for OpenCode, Codex, and Antigravity).
- **Antigravity (`agy`)**: workspace plugin at `.agents/plugins/kit/` containing `plugin.json`, `mcp_config.json` (sanitizing `:` to `-` in server names and excluding legacy SSE servers with a diagnostic), `rules/AGENTS.md`, and converted `agents/*.md`.
- **OpenCode**: `.opencode/opencode.json` (`mcp` block generated with `:` sanitized to `-`, preserving existing top-level keys like `provider`/`model`; pass `--force` once to adopt an existing unmanaged `.opencode/opencode.json`) and `.opencode/agents/*.md`.
- **Codex**: `.codex/config.toml` (`[mcp_servers.<key>]` entries with `enabled = true|false`).

All project-relative stdio MCP scripts are automatically wrapped in a portable `git rev-parse --show-toplevel` launcher so they work regardless of client working directory.

### Manifest Integration (`.claude/kit-attachment.toml`)

Add `clients = ["claude", "opencode", "codex", "agy"]` to `.claude/kit-attachment.toml` so `claude-kit attach --manifest .claude/kit-attachment.toml` automatically keeps all selected clients synchronized.

### Drift Check & Status

```bash
python3 third_party/claude_kit/bin/claude-kit clients sync --project-root . --check
python3 third_party/claude_kit/bin/claude-kit clients status --project-root .
```

## 2. User-Global Unification (`claude-kit clients user-sync`)

Replaces a separate `ai-dotfiles` repository by synchronizing shared global rules, skills, and MCP servers across `$HOME` without clobbering existing tool settings:

```bash
python3 /path/to/claude_kit/bin/claude-kit clients user-sync --dry-run
python3 /path/to/claude_kit/bin/claude-kit clients user-sync
```

Optional overrides live under `~/.config/claude-kit/`:

- `user.toml`: see `src/claude_kit/resources/user/user.toml.example` (`clients`, `global_skills`, `extra_skill_dirs`, `adopt_existing_claude_md`).
- `AGENTS.local.md`: appended to the kit's default `AGENTS.md`.
- `mcp-master.json`: user-global MCP server definitions merged into `~/.claude.json`, `~/.config/opencode/opencode.json`, `~/.codex/config.toml`, and `~/.gemini/config/mcp_config.json`.

Existing unmanaged `~/.claude/CLAUDE.md` is preserved by default unless `--adopt` is passed (which creates a timestamped backup first). Existing personal skills under `~/.claude/skills/`, `~/.codex/skills/`, or `~/.agents/skills/` are automatically cross-linked to the other clients without overwriting real directories.
