# Multi-Client Unification (`claude`, `opencode`, `agy`)

`claude_kit` acts as the single source of truth for **Claude Code**, **OpenCode**, and **Antigravity CLI (`agy`)** at both the project and user-global levels.

## 1. Project-Level Sync (`claude-kit clients sync`)

From any project that uses `.claude/`, `.mcp.json`, and `AGENTS.md` / `CLAUDE.md` as its canonical source:

```bash
python3 third_party/claude_kit/bin/claude-kit clients sync \
  --project-root . \
  --clients claude,opencode,agy
```

When `--clients` is omitted, `clients sync` uses `clients` from `.claude/kit-attachment.toml` when present, or defaults to `claude,opencode,agy`.

What gets projected:

- **Shared Rules**: `AGENTS.md` (created as a concise bridge if absent; existing project-owned `AGENTS.md` is preserved untouched and loaded directly by OpenCode and Antigravity).
- **Shared Skills**: `.agents/skills/<name>` symlinked to `../../.claude/skills/<name>` (for OpenCode and Antigravity), skipping skills explicitly marked `"off"` in `.claude/settings.json` `skillOverrides` or `hidden = true` in `.claude/kit-attachment.toml` `[aliases.skills.<name>]`.
- **Antigravity (`agy`)**: workspace plugin at `.agents/plugins/kit/` containing `plugin.json`, `mcp_config.json` (stripping the long `silicon-crew:` prefix and sanitizing `:` to `-` so tool names stay under Antigravity's 64-character limit, while excluding legacy SSE servers with a diagnostic), and converted `agents/*.md` (mapping Claude `mcp__*` tools to `call_mcp_tool` and `Skill` to `read_file`).
- **OpenCode**: `.opencode/opencode.json` (`mcp` block generated with `:` sanitized to `-`, preserving existing top-level keys like `provider`/`model`; pass `--force` once to adopt an existing unmanaged `.opencode/opencode.json`) and `.opencode/agents/*.md`.

All project-relative stdio MCP scripts are automatically wrapped in a portable `git rev-parse --show-toplevel` launcher with `PROJ_DIR` exported so they work regardless of client working directory.

### Manifest Integration (`.claude/kit-attachment.toml`)

Add `clients = ["claude", "opencode", "agy"]` to `.claude/kit-attachment.toml` so `claude-kit attach --manifest .claude/kit-attachment.toml` automatically keeps all selected clients synchronized.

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
- `mcp-master.json`: user-global MCP server definitions merged into `~/.claude.json`, `~/.config/opencode/opencode.json`, and `~/.gemini/config/mcp_config.json`.

Existing unmanaged `~/.claude/CLAUDE.md` is preserved by default unless `--adopt` is passed (which creates a timestamped backup first). Existing personal skills under `~/.claude/skills/`, `~/.config/opencode/skills/`, `~/.gemini/config/skills/`, or `~/.agents/skills/` are automatically cross-linked to the other clients without overwriting real directories.

## 3. Minimal Project Footprint (`claude-kit bootstrap` & Managed `.gitignore`)

To keep consuming repositories free of redundant client projections, enable managed `.gitignore` rules so only declarative project facts need to be committed (typically 4 files: `.claude/kit-attachment.toml`, `.claude/project.toml`, `.mcp.json`, and `.gitignore`).

### Onboarding a New Project (No Submodule Required)

When `claude_kit` is loaded from a shared installation (`module add claude_kit/...` or installed CLI):

```bash
claude-kit bootstrap --project-root . --framework soc --dry-run
claude-kit bootstrap --project-root . --framework soc
```

Pass `--kit-path third_party/claude_kit` if the repository vendors `claude_kit` as a submodule.

### Fresh-Checkout Materialization

On a clean clone of any bootstrapped repository, restore all attached resources and all three client projections (`.agents/`, `.opencode/`, `.claude/skills/`, `.claude/agents/`) without leaving untracked Git files:

```bash
claude-kit attach --manifest .claude/kit-attachment.toml
```

### Manifest Keys

- `framework_configs = ["settings", "mcp", "mcp-catalog", "tool-profiles"]`: synthesizes `.claude/settings.json`, `.mcp.json`, `.claude/mcp-catalog.json`, and `.claude/tool-profiles.json` as regular files by deep-merging the shared `framework/<name>/templates/*.base.json` defaults with optional project-local `*.overlay.json` deltas under `.claude/` (`settings.overlay.json`, `mcp.overlay.json`, `mcp-catalog.overlay.json`, `tool-profiles.overlay.json`). Objects deep-merge (`null` removes a key), lists append/dedupe (or support `{"$add": [...], "$remove": [...]}` / `{"$replace": [...]}`), and `enabledMcpjsonServers`/`disabledMcpjsonServers` stay mutually exclusive automatically.
- `gitignore_generated = true`: maintains the `# >>> claude-kit generated (managed; do not edit) >>>` block in `.gitignore` for `clients sync` outputs (`/.agents/`, `/.opencode/agents/`, state files, plus generated `/AGENTS.md` and `/.opencode/opencode.json` when no custom keys exist).
- `gitignore_attached = true`: generates a gitignored `.claude/.gitignore` with recursively compacted patterns for attached `.claude/*` links/wrappers and synthesized configs (while keeping project-owned files and `*.overlay.json` deltas tracked) and adds only the fixed top-level entries (`/.claude/.gitignore`, plus `/.mcp.json` when synthesized) to root `.gitignore` so kit upgrades never churn tracked `.gitignore` files.
