"""Unified multi-client projection for Claude Code, OpenCode, Codex, and Antigravity (agy)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

from .core import KitError, resource_root, skill_catalog
from .deployment import _checked_target, _fingerprint, _json, _link_fingerprint
from .tool_profiles import _load_project_configuration

SUPPORTED_CLIENTS = ("claude", "opencode", "codex", "agy")

_ANTIGRAVITY_ALLOWED_MCP_KEYS = (
    "command",
    "args",
    "env",
    "cwd",
    "url",
    "headers",
    "disabled",
    "variables",
)

_ANTIGRAVITY_DEFAULT_TOOLS = [
    "read_file",
    "edit_file",
    "write_file",
    "run_command",
    "manage_task",
    "search_web",
]

_CLAUDE_TO_ANTIGRAVITY_TOOLS = {
    "Read": ("read_file",),
    "Glob": ("read_file",),
    "Grep": ("read_file",),
    "Edit": ("edit_file",),
    "MultiEdit": ("edit_file",),
    "Write": ("write_file",),
    "Bash": ("run_command", "manage_task"),
    "WebSearch": ("search_web",),
    "WebFetch": ("search_web",),
}

_TOML_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
GITIGNORE_START_MARKER = "# >>> claude-kit generated (managed; do not edit) >>>"
GITIGNORE_END_MARKER = "# <<< claude-kit generated <<<"
_GIT_ROOT_SCRIPT_WRAPPER = (
    'repo_root=$(git rev-parse --show-toplevel) || exit 1; '
    'export PROJ_DIR="$repo_root"; '
    'cd "$repo_root" || exit 1; '
    'script="$1"; shift; exec sh "$repo_root/$script" "$@"'
)
_GIT_ROOT_CMD_WRAPPER = (
    'repo_root=$(git rev-parse --show-toplevel) || exit 1; '
    'export PROJ_DIR="$repo_root"; '
    'cd "$repo_root" || exit 1; '
    'cmd="$1"; shift; exec "$repo_root/$cmd" "$@"'
)


def normalize_clients(clients: list[str] | tuple[str, ...] | str | None) -> list[str]:
    """Validate and normalize a client list while preserving canonical order."""
    if clients is None:
        return list(SUPPORTED_CLIENTS)
    if isinstance(clients, str):
        raw = [part.strip() for part in clients.split(",") if part.strip()]
    else:
        raw = [str(part).strip() for part in clients if str(part).strip()]
    if not raw:
        raise KitError("At least one client must be selected")
    unknown = [item for item in raw if item not in SUPPORTED_CLIENTS]
    if unknown:
        raise KitError(
            f"Unsupported client(s): {', '.join(unknown)}. "
            f"Supported: {', '.join(SUPPORTED_CLIENTS)}"
        )
    deduped: list[str] = []
    for item in raw:
        if item not in deduped:
            deduped.append(item)
    return deduped


def _parse_scalar(value: str) -> str:
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        try:
            decoded = json.loads(stripped)
            if isinstance(decoded, str):
                return decoded
        except json.JSONDecodeError:
            return stripped[1:-1]
    if len(stripped) >= 2 and stripped[0] == "'" and stripped[-1] == "'":
        return stripped[1:-1]
    return stripped


def parse_yaml_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter (scalars, block scalars, inline/block lists) and body."""
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized
    end = normalized.find("\n---\n", 4)
    if end < 0:
        if normalized.endswith("\n---"):
            end = len(normalized) - 4
            body = ""
        else:
            return {}, normalized
    else:
        body = normalized[end + 5 :]
    raw_lines = normalized[4:end].splitlines()
    metadata: dict[str, Any] = {}
    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if ":" not in line or line.startswith((" ", "\t")):
            i += 1
            continue
        key, raw_val = line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if val in (">-", ">", "|-", "|"):
            block_lines: list[str] = []
            i += 1
            while i < len(raw_lines):
                nxt = raw_lines[i]
                if not nxt.strip():
                    block_lines.append("")
                    i += 1
                    continue
                if nxt.startswith((" ", "\t")):
                    block_lines.append(nxt.strip())
                    i += 1
                    continue
                break
            if val.startswith(">"):
                metadata[key] = " ".join(part for part in block_lines if part).strip()
            else:
                metadata[key] = "\n".join(block_lines).strip()
            continue
        if not val:
            items: list[str] = []
            i += 1
            while i < len(raw_lines):
                nxt = raw_lines[i]
                stripped = nxt.strip()
                if not stripped:
                    i += 1
                    continue
                if nxt.startswith((" ", "\t")) or stripped.startswith("- "):
                    if stripped.startswith("- "):
                        items.append(_parse_scalar(stripped[2:]))
                    i += 1
                    continue
                break
            metadata[key] = items if items else ""
            continue
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            metadata[key] = (
                [_parse_scalar(part) for part in inner.split(",") if part.strip()]
                if inner
                else []
            )
            i += 1
            continue
        metadata[key] = _parse_scalar(val)
        i += 1
    return metadata, body.lstrip("\n")


def _parse_tools_field(raw_tools: Any) -> list[str] | None:
    if raw_tools is None or raw_tools == "":
        return None
    if isinstance(raw_tools, list):
        return [str(item).strip() for item in raw_tools if str(item).strip()]
    if isinstance(raw_tools, str):
        parts = [part.strip() for part in raw_tools.split(",") if part.strip()]
        return parts or None
    return None


def convert_agent_to_antigravity(
    path: Path, diagnostics: list[str] | None = None
) -> str:
    """Convert a Claude Code agent Markdown contract to Antigravity agent format."""
    meta, body = parse_yaml_frontmatter(path.read_text(encoding="utf-8"))
    name = str(meta.get("name") or path.stem).strip()
    description = str(meta.get("description") or "").strip()
    if not description:
        first_para = next(
            (line.strip() for line in body.splitlines() if line.strip() and not line.startswith("#")),
            f"Apply the {name} agent role.",
        )
        description = first_para
    raw_tools = _parse_tools_field(meta.get("tools"))
    if raw_tools is None:
        mapped_tools = list(_ANTIGRAVITY_DEFAULT_TOOLS)
    else:
        mapped_tools = []
        dropped: list[str] = []
        for tool in raw_tools:
            if tool in _CLAUDE_TO_ANTIGRAVITY_TOOLS:
                for native in _CLAUDE_TO_ANTIGRAVITY_TOOLS[tool]:
                    if native not in mapped_tools:
                        mapped_tools.append(native)
            else:
                dropped.append(tool)
        if dropped and diagnostics is not None:
            diagnostics.append(
                f"agent {name}: dropped non-native tools for agy: {', '.join(dropped)}"
            )
    tools_str = ", ".join(mapped_tools)
    return (
        "---\n"
        f"name: {json.dumps(name, ensure_ascii=False)}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "subagent: true\n"
        "mainAgent: false\n"
        f"tools: [{tools_str}]\n"
        "---\n\n"
        + body.rstrip()
        + "\n"
    )


def convert_agent_to_opencode(path: Path) -> str:
    """Convert a Claude Code agent Markdown contract to OpenCode subagent format."""
    meta, body = parse_yaml_frontmatter(path.read_text(encoding="utf-8"))
    name = str(meta.get("name") or path.stem).strip()
    description = str(meta.get("description") or "").strip()
    if not description:
        description = f"Apply the {name} agent role."
    return (
        "---\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "mode: subagent\n"
        "---\n\n"
        + body.rstrip()
        + "\n"
    )


def _is_legacy_sse(spec: dict[str, Any]) -> bool:
    if spec.get("type") == "sse":
        return True
    url = spec.get("url")
    if isinstance(url, str) and url.rstrip("/").endswith("/sse"):
        return True
    return False


def _wrap_project_stdio(
    command: str, args: list[str], *, client: str
) -> tuple[str, list[str]]:
    """Make project-relative stdio MCP commands independent of client CWD."""
    if (
        command == "sh"
        and len(args) >= 2
        and args[0] == "-c"
        and "git rev-parse --show-toplevel" in args[1]
    ):
        script_body = args[1]
        if client == "opencode" and "PROJ_DIR=" not in script_body:
            if "|| exit 1;" in script_body:
                script_body = script_body.replace(
                    "|| exit 1;",
                    '|| exit 1; export PROJ_DIR="$repo_root";',
                    1,
                )
            elif "|| exit;" in script_body:
                script_body = script_body.replace(
                    "|| exit;",
                    '|| exit 1; export PROJ_DIR="$repo_root";',
                    1,
                )
        return command, ["-c", script_body, *args[2:]]

    if (
        command == "sh"
        and args
        and not args[0].startswith(("/", "-"))
        and ("/" in args[0] or args[0].endswith(".sh"))
    ):
        return "sh", ["-c", _GIT_ROOT_SCRIPT_WRAPPER, "mcp-launcher", *args]

    if "/" in command and not command.startswith("/"):
        return "sh", ["-c", _GIT_ROOT_CMD_WRAPPER, "mcp-launcher", command, *args]

    return command, list(args)


def _normalize_stdio_for_user(spec: dict[str, Any]) -> tuple[str, list[str], str | None]:
    command = str(spec["command"])
    args = [str(item) for item in spec.get("args", [])]
    cwd = spec.get("cwd")
    if isinstance(cwd, str) and cwd.startswith("~"):
        cwd = os.path.expanduser(cwd)
    return command, args, cwd


def sanitize_antigravity_server_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", name)


def render_antigravity_mcp_dict(
    servers: dict[str, dict[str, Any]],
    *,
    project_scoped: bool,
    diagnostics: list[str] | None = None,
) -> dict[str, Any]:
    """Render an MCP server map into Antigravity `mcp_config.json` schema."""
    rendered: dict[str, dict[str, Any]] = {}
    owners: dict[str, str] = {}
    for name in sorted(servers):
        spec = servers[name]
        if not isinstance(spec, dict):
            continue
        if _is_legacy_sse(spec):
            if diagnostics is not None:
                diagnostics.append(
                    f"mcp {name}: skipped legacy SSE transport for agy (use Streamable HTTP or mcp-remote)"
                )
            continue
        key = sanitize_antigravity_server_name(name)
        if key in owners and owners[key] != name:
            raise KitError(
                f"Antigravity MCP server name collision: {owners[key]!r} and {name!r} both map to {key!r}"
            )
        owners[key] = name
        entry: dict[str, Any] = {}
        if "url" in spec and spec["url"]:
            entry["url"] = spec["url"]
            if isinstance(spec.get("headers"), dict) and spec["headers"]:
                entry["headers"] = dict(spec["headers"])
        elif "command" in spec and spec["command"]:
            if project_scoped:
                cmd, args = _wrap_project_stdio(
                    str(spec["command"]),
                    [str(a) for a in spec.get("args", [])],
                    client="agy",
                )
                cwd = spec.get("cwd")
            else:
                cmd, args, cwd = _normalize_stdio_for_user(spec)
            entry["command"] = cmd
            if args:
                entry["args"] = args
            if cwd is not None:
                entry["cwd"] = cwd
        else:
            if diagnostics is not None:
                diagnostics.append(f"mcp {name}: skipped server without command or url")
            continue
        if isinstance(spec.get("env"), dict) and spec["env"]:
            entry["env"] = dict(spec["env"])
        if spec.get("disabled"):
            entry["disabled"] = True
        if isinstance(spec.get("variables"), list) and spec["variables"]:
            entry["variables"] = list(spec["variables"])
        rendered[key] = {k: entry[k] for k in _ANTIGRAVITY_ALLOWED_MCP_KEYS if k in entry}
    return {"mcpServers": rendered}


def sanitize_opencode_server_name(name: str) -> str:
    return name.replace(":", "-")


def render_opencode_mcp_dict(
    servers: dict[str, dict[str, Any]],
    *,
    project_scoped: bool,
    diagnostics: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Render an MCP server map into OpenCode `mcp` object."""
    rendered: dict[str, dict[str, Any]] = {}
    owners: dict[str, str] = {}
    for name in sorted(servers):
        spec = servers[name]
        if not isinstance(spec, dict):
            continue
        key = sanitize_opencode_server_name(name)
        if key in owners and owners[key] != name:
            raise KitError(
                f"OpenCode MCP server name collision: {owners[key]!r} and {name!r} both map to {key!r}"
            )
        owners[key] = name
        enabled = not bool(spec.get("disabled", False))
        if "url" in spec and spec["url"]:
            if _is_legacy_sse(spec) and diagnostics is not None:
                diagnostics.append(
                    f"mcp {name}: legacy /sse URL emitted as remote server for opencode"
                )
            entry: dict[str, Any] = {
                "type": "remote",
                "url": spec["url"],
                "enabled": enabled,
            }
            if isinstance(spec.get("headers"), dict) and spec["headers"]:
                entry["headers"] = dict(spec["headers"])
        elif "command" in spec and spec["command"]:
            if project_scoped:
                cmd, args = _wrap_project_stdio(
                    str(spec["command"]),
                    [str(a) for a in spec.get("args", [])],
                    client="opencode",
                )
            else:
                cmd, args, _ = _normalize_stdio_for_user(spec)
            entry = {
                "type": "local",
                "command": [cmd, *args],
                "enabled": enabled,
            }
            if isinstance(spec.get("env"), dict) and spec["env"]:
                entry["environment"] = dict(spec["env"])
        else:
            if diagnostics is not None:
                diagnostics.append(f"mcp {name}: skipped server without command or url")
            continue
        rendered[key] = entry
    return rendered


def _toml_key(key: str) -> str:
    return key if _TOML_BARE_KEY_RE.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def _toml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_scalar(item) for item in value) + "]"
    raise KitError(f"Unsupported TOML scalar value: {type(value).__name__}")


def dump_toml(document: dict[str, Any], header_comment: str | None = None) -> str:
    """Serialize a nested dict of TOML primitives deterministically."""
    lines: list[str] = []
    if header_comment:
        for line in header_comment.splitlines():
            lines.append(f"# {line}" if line else "#")
        lines.append("")

    def emit_table(prefix: list[str], table: dict[str, Any]) -> None:
        scalars: list[tuple[str, Any]] = []
        subtables: list[tuple[str, dict[str, Any]]] = []
        for k, v in table.items():
            if isinstance(v, dict):
                subtables.append((k, v))
            elif isinstance(v, list) and any(isinstance(item, dict) for item in v):
                raise KitError(f"Array of tables is not supported in TOML serializer: {k}")
            else:
                scalars.append((k, v))
        if prefix and (scalars or not subtables):
            lines.append("[" + ".".join(_toml_key(part) for part in prefix) + "]")
        for k, v in scalars:
            lines.append(f"{_toml_key(k)} = {_toml_scalar(v)}")
        if prefix and scalars and subtables:
            lines.append("")
        elif not prefix and scalars and subtables:
            lines.append("")
        for idx, (k, v) in enumerate(subtables):
            emit_table([*prefix, k], v)
            if idx + 1 < len(subtables) and lines and lines[-1] != "":
                lines.append("")

    emit_table([], document)
    while lines and lines[-1] == "":
        lines.pop()
    return ("\n".join(lines) + "\n") if lines else ""


def render_codex_mcp_tables(
    servers: dict[str, dict[str, Any]],
    *,
    project_scoped: bool,
    diagnostics: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build Codex `mcp_servers` table mapping."""
    rendered: dict[str, dict[str, Any]] = {}
    for name in sorted(servers):
        spec = servers[name]
        if not isinstance(spec, dict):
            continue
        enabled = not bool(spec.get("disabled", False))
        table: dict[str, Any] = {}
        if "url" in spec and spec["url"]:
            if _is_legacy_sse(spec) and diagnostics is not None:
                diagnostics.append(
                    f"mcp {name}: legacy /sse URL emitted as url for codex"
                )
            table["url"] = spec["url"]
            table["enabled"] = enabled
            if isinstance(spec.get("headers"), dict) and spec["headers"]:
                table["http_headers"] = dict(spec["headers"])
        elif "command" in spec and spec["command"]:
            if project_scoped:
                cmd, args = _wrap_project_stdio(
                    str(spec["command"]),
                    [str(a) for a in spec.get("args", [])],
                    client="codex",
                )
                cwd = spec.get("cwd")
            else:
                cmd, args, cwd = _normalize_stdio_for_user(spec)
            table["command"] = cmd
            table["args"] = args
            table["enabled"] = enabled
            if cwd is not None:
                table["cwd"] = cwd
        else:
            if diagnostics is not None:
                diagnostics.append(f"mcp {name}: skipped server without command or url")
            continue
        if isinstance(spec.get("env"), dict) and spec["env"]:
            table["env"] = dict(spec["env"])
        rendered[name] = table
    return rendered


def _load_project_mcp_servers(
    root: Path, profile_name: str | None = None
) -> dict[str, dict[str, Any]]:
    if profile_name is not None:
        registered, profiles = _load_project_configuration(root)
        if profile_name not in profiles:
            raise KitError(f"Unknown tool profile: {profile_name}")
        selected = set(profiles[profile_name]["servers"])
        result: dict[str, dict[str, Any]] = {}
        for name, spec in registered.items():
            copied = dict(spec)
            copied["disabled"] = name not in selected
            result[name] = copied
        return result

    mcp_path = root / ".mcp.json"
    if not mcp_path.is_file():
        return {}
    try:
        payload = json.loads(mcp_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KitError(f"Cannot read .mcp.json: {exc}") from exc
    servers = payload.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise KitError(".mcp.json must contain an mcpServers object")

    disabled_set: set[str] = set()
    settings_path = root / ".claude/settings.json"
    if settings_path.is_file():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(settings, dict):
                raw_disabled = settings.get("disabledMcpjsonServers", [])
                if isinstance(raw_disabled, list):
                    disabled_set = {str(item) for item in raw_disabled}
        except (OSError, ValueError) as exc:
            raise KitError(f"Cannot read .claude/settings.json: {exc}") from exc

    result = {}
    for name, spec in servers.items():
        if not isinstance(spec, dict):
            continue
        copied = dict(spec)
        if name in disabled_set:
            copied["disabled"] = True
        else:
            copied["disabled"] = bool(copied.get("disabled", False))
        result[name] = copied
    return result


def render_managed_gitignore(existing_text: str | None, patterns: list[str]) -> str:
    """Insert, replace, or remove the claude-kit managed block in `.gitignore`."""
    deduped = list(dict.fromkeys(str(p).strip() for p in patterns if str(p).strip()))
    normalized = (existing_text or "").replace("\r\n", "\n")
    lines = normalized.splitlines()
    starts = [idx for idx, line in enumerate(lines) if line == GITIGNORE_START_MARKER]
    ends = [idx for idx, line in enumerate(lines) if line == GITIGNORE_END_MARKER]
    if starts or ends:
        if len(starts) != 1 or len(ends) != 1 or ends[0] <= starts[0]:
            raise KitError("Malformed claude-kit managed block in .gitignore")
        prefix = list(lines[: starts[0]])
        suffix = list(lines[ends[0] + 1 :])
        if not deduped:
            while prefix and prefix[-1] == "" and (not suffix or suffix[0] == ""):
                prefix.pop()
            out_lines = prefix + suffix
            return ("\n".join(out_lines) + "\n") if out_lines else ""
        block = [GITIGNORE_START_MARKER, *deduped, GITIGNORE_END_MARKER]
        return "\n".join([*prefix, *block, *suffix]) + "\n"

    if not deduped:
        return normalized
    prefix = list(lines)
    while prefix and prefix[-1] == "":
        prefix.pop()
    block = [GITIGNORE_START_MARKER, *deduped, GITIGNORE_END_MARKER]
    out_lines = [*prefix, "", *block] if prefix else block
    return "\n".join(out_lines) + "\n"


def collect_client_gitignore_patterns(
    clients: list[str],
    *,
    generated_agents_md: bool,
    opencode_purely_generated: bool,
    extra_patterns: list[str] | None = None,
) -> list[str]:
    """Collect deterministic `.gitignore` patterns for claude-kit generated files."""
    patterns: list[str] = ["/.claude/kit-state.json", "/.claude/clients-state.json"]
    if extra_patterns:
        patterns.extend(extra_patterns)
    if any(c in clients for c in ("opencode", "codex", "agy")):
        patterns.append("/.agents/")
        if generated_agents_md:
            patterns.append("/AGENTS.md")
    if "opencode" in clients:
        patterns.append("/.opencode/agents/")
        if opencode_purely_generated:
            patterns.append("/.opencode/opencode.json")
    if "codex" in clients:
        patterns.append("/.codex/config.toml")
    return list(dict.fromkeys(patterns))


def _project_agents_bridge_md(root: Path) -> str:
    has_project_toml = (root / ".claude/project.toml").is_file() or (root / ".ai/project.toml").is_file()
    profile_line = "- Read `.claude/project.toml` for project targets, checks, and permissions.\n" if has_project_toml else ""
    if not (root / "CLAUDE.md").is_file() and (root / "AGENTS.md").is_file():
        read_targets = (
            "`AGENTS.md` and `.claude/CLAUDE.md`"
            if (root / ".claude/CLAUDE.md").is_file()
            else "`AGENTS.md`"
        )
    else:
        read_targets = "`CLAUDE.md` and `.claude/CLAUDE.md`"
    return (
        "# Project Instructions (Synced by claude-kit)\n\n"
        f"- Read {read_targets} before editing or proposing checks.\n"
        f"{profile_line}"
        "- Honor all project EDA execution gates, MCP-only rules, and delivery boundaries.\n"
    )


def _discover_project_skills(
    root: Path, diagnostics: list[str]
) -> list[tuple[str, Path]]:
    skills_dir = root / ".claude/skills"
    if not skills_dir.is_dir():
        return []
    discovered: list[tuple[str, Path]] = []
    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        skill_md = entry / "SKILL.md"
        if not skill_md.is_file():
            continue
        meta, _ = parse_yaml_frontmatter(skill_md.read_text(encoding="utf-8"))
        fm_name = meta.get("name")
        fm_desc = meta.get("description")
        if fm_name != entry.name:
            diagnostics.append(
                f"skill {entry.name}: frontmatter name {fm_name!r} does not match directory name"
            )
        if not isinstance(fm_desc, str) or not fm_desc.strip():
            diagnostics.append(f"skill {entry.name}: missing or empty frontmatter description")
        discovered.append((entry.name, entry))
    return discovered


def _discover_project_agents(root: Path) -> list[Path]:
    agents_dir = root / ".claude/agents"
    if not agents_dir.is_dir():
        return []
    return sorted(
        (p for p in agents_dir.iterdir() if p.is_file() and p.suffix == ".md"),
        key=lambda p: p.name,
    )


def _relative_symlink_target(source: Path, destination: Path) -> str:
    try:
        return os.path.relpath(source, destination.parent)
    except ValueError:
        return str(source)


def _execute_file_plan(
    root: Path,
    desired: dict[str, tuple[str, str]],
    prev_managed: dict[str, str],
    *,
    force: bool = False,
    dry_run: bool = False,
    check: bool = False,
    state_relative: str,
    extra_state_fields: dict[str, Any] | None = None,
    lock_name: str,
    allow_adopt_paths: set[str] | None = None,
) -> dict[str, Any]:
    """Plan, check, or atomically apply managed file/symlink/delete operations."""
    changes: dict[str, tuple[str, str]] = {}
    before: dict[str, str | None] = {}
    managed: dict[str, str] = {}
    adopt_set = allow_adopt_paths or set()

    for relative, (kind, value) in desired.items():
        path = _checked_target(root, relative)
        current = _fingerprint(path)
        expected = (
            _link_fingerprint(value)
            if kind == "link"
            else "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()
        )
        if current != expected:
            is_managed = relative in prev_managed and prev_managed[relative] == current
            can_overwrite = (
                current is None
                or is_managed
                or kind == "merge"
                or (force and relative in adopt_set)
            )
            if not can_overwrite:
                raise KitError(
                    f"Existing project path conflicts with client sync (pass --force to adopt): {relative}"
                )
            changes[relative] = (kind, value)
            before[relative] = current
        if kind != "merge":
            managed[relative] = expected

    retired_deletes: list[str] = []
    retained_retired: dict[str, str] = {}
    for old_rel, old_fp in sorted(prev_managed.items()):
        if old_rel in managed:
            continue
        path = _checked_target(root, old_rel)
        current = _fingerprint(path)
        if current is None:
            continue
        if current == old_fp:
            changes[old_rel] = ("delete", "")
            before[old_rel] = current
            retired_deletes.append(old_rel)
        else:
            retained_retired[old_rel] = old_fp

    full_managed = {**managed, **retained_retired}
    state_payload: dict[str, Any] = {
        "schema_version": 1,
        **(extra_state_fields or {}),
        "managed": full_managed,
    }
    state_content = _json(state_payload)
    state_path = _checked_target(root, state_relative)
    if state_path.is_symlink():
        raise KitError(f"State path must not be a symlink: {state_relative}")
    state_before = _fingerprint(state_path)
    state_expected = "sha256:" + hashlib.sha256(state_content.encode("utf-8")).hexdigest()
    if state_before != state_expected:
        changes[state_relative] = ("text", state_content)
        before[state_relative] = state_before

    if check:
        drifted = sorted(k for k in changes if k != state_relative)
        if state_relative in changes and not drifted:
            drifted = [state_relative]
        return {
            "status": "passed" if not changes else "drifted",
            "drifted": drifted,
            "retired": retired_deletes,
        }

    if dry_run or not changes:
        return {
            "status": "planned" if dry_run else "passed",
            "changed": sorted(changes),
            "retired": retired_deletes,
        }

    lock_path = root / lock_name
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd_lock = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise KitError(f"Another sync or stale {lock_name} exists; inspect it before retrying") from exc

    backups: list[tuple[Path, tuple[Any, ...] | None]] = []
    created_dirs: list[Path] = []
    try:
        for relative, (kind, value) in changes.items():
            path = _checked_target(root, relative)
            if _fingerprint(path) != before[relative]:
                raise OSError(f"Target changed during sync: {relative}")
            previous: tuple[Any, ...] | None
            if path.is_symlink():
                previous = ("link", os.readlink(path))
            elif path.exists():
                previous = ("bytes", path.read_bytes(), path.stat().st_mode & 0o7777)
            else:
                previous = None

            if kind == "delete":
                path.unlink()
                backups.append((path, previous))
                continue

            missing: list[Path] = []
            parent = path.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for parent in reversed(missing):
                parent.mkdir()
                created_dirs.append(parent)

            fd, temporary = tempfile.mkstemp(prefix=".kit-", dir=path.parent)
            os.close(fd)
            tmp = Path(temporary)
            try:
                if kind == "link":
                    tmp.unlink()
                    target_is_dir = (path.parent / value).is_dir()
                    tmp.symlink_to(value, target_is_directory=target_is_dir)
                else:
                    tmp.write_text(value, encoding="utf-8", newline="\n")
                    if path.is_file() and not path.is_symlink():
                        tmp.chmod(path.stat().st_mode & 0o7777)
                    elif os.name != "nt":
                        tmp.chmod(0o644)
                if _fingerprint(path) != before[relative]:
                    raise OSError(f"Target changed during sync: {relative}")
                unlinked = os.name == "nt" and path.is_symlink()
                if unlinked:
                    path.unlink()
                    backups.append((path, previous))
                for attempt in range(4):
                    try:
                        os.replace(tmp, path)
                        break
                    except PermissionError:
                        if os.name != "nt" or attempt == 3:
                            raise
                        time.sleep(0.05)
                if not unlinked:
                    backups.append((path, previous))
            finally:
                if tmp.exists() or tmp.is_symlink():
                    tmp.unlink()
        for old_rel in retired_deletes:
            top = Path(old_rel).parts[0] if Path(old_rel).parts else ""
            if top not in {".agents", ".opencode", ".codex"}:
                continue
            stop_at = root / top
            parent = _checked_target(root, old_rel).parent
            while parent != root and parent != stop_at.parent:
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
    except BaseException as exc:
        try:
            for path, previous in reversed(backups):
                if path.exists() or path.is_symlink():
                    path.unlink()
                if previous is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if previous[0] == "link":
                        path.symlink_to(
                            previous[1],
                            target_is_directory=(path.parent / previous[1]).is_dir(),
                        )
                    else:
                        path.write_bytes(previous[1])
                        path.chmod(previous[2])
            for directory in reversed(created_dirs):
                try:
                    directory.rmdir()
                except OSError:
                    pass
        except OSError as rollback_exc:
            raise KitError(f"Client sync failed and rollback was incomplete: {rollback_exc}") from exc
        if isinstance(exc, OSError):
            raise KitError(f"Client sync failed and was rolled back: {exc}") from exc
        raise
    finally:
        owned = os.fstat(fd_lock)
        os.close(fd_lock)
        try:
            current = lock_path.lstat()
        except FileNotFoundError:
            current = None
        if (
            current is not None
            and not lock_path.is_symlink()
            and (current.st_dev, current.st_ino) == (owned.st_dev, owned.st_ino)
        ):
            lock_path.unlink()

    return {
        "status": "passed",
        "changed": sorted(changes),
        "retired": retired_deletes,
    }


def sync_project_clients(
    root: Path,
    *,
    clients: list[str] | tuple[str, ...] | str | None = None,
    profile_name: str | None = None,
    force: bool = False,
    dry_run: bool = False,
    check: bool = False,
    manage_gitignore: bool | None = None,
    extra_gitignore_patterns: list[str] | None = None,
) -> dict[str, Any]:
    """Project canonical `.claude/` + `.mcp.json` into OpenCode, Codex, and Antigravity."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise KitError("Project root must be a directory")
    selected_clients = normalize_clients(clients)

    state_relative = ".claude/clients-state.json"
    state_path = _checked_target(root, state_relative)
    if state_path.is_symlink():
        raise KitError("Client sync state must not be a symlink")
    state: dict[str, Any] = {"schema_version": 1, "clients": selected_clients, "managed": {}}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KitError(f"Cannot read {state_relative}: {exc}") from exc
        if not isinstance(state, dict) or state.get("schema_version") != 1 or not isinstance(state.get("managed"), dict):
            raise KitError(f"Unsupported {state_relative} format")

    prev_managed: dict[str, str] = dict(state.get("managed", {}))
    effective_gitignore = (
        bool(state.get("gitignore_generated", False))
        if manage_gitignore is None
        else bool(manage_gitignore)
    )
    effective_extra = (
        [str(x) for x in state.get("extra_gitignore_patterns", [])]
        if extra_gitignore_patterns is None
        else list(dict.fromkeys(str(x) for x in extra_gitignore_patterns if str(x)))
    )
    diagnostics: list[str] = []
    skill_diagnostics: list[str] = []
    preserved_existing: list[str] = []
    desired: dict[str, tuple[str, str]] = {}
    adopt_paths: set[str] = set()

    mcp_servers = _load_project_mcp_servers(root, profile_name=profile_name)
    skills = _discover_project_skills(root, skill_diagnostics)
    agents = _discover_project_agents(root)

    needs_shared_agents = any(c in selected_clients for c in ("opencode", "codex", "agy"))
    if needs_shared_agents:
        agents_md_path = root / "AGENTS.md"
        if (agents_md_path.exists() or agents_md_path.is_symlink()) and "AGENTS.md" not in prev_managed:
            preserved_existing.append("AGENTS.md")
        else:
            desired["AGENTS.md"] = ("text", _project_agents_bridge_md(root))

        for skill_name, skill_source in skills:
            rel = f".agents/skills/{skill_name}"
            dest = _checked_target(root, rel)
            # Point directly to `.claude/skills/<name>` without dereferencing symlinks.
            desired[rel] = ("link", _relative_symlink_target(skill_source, dest))
            adopt_paths.add(rel)

    if "agy" in selected_clients:
        plugin_root = ".agents/plugins/kit"
        plugin_manifest = {
            "name": "kit",
            "displayName": "Project AI Kit (claude_kit)",
            "version": "1.0.0",
            "description": "Project-scoped MCP servers, subagents, and bridge rules synced by claude_kit.",
        }
        desired[f"{plugin_root}/plugin.json"] = ("text", _json(plugin_manifest))
        agy_mcp = render_antigravity_mcp_dict(
            mcp_servers, project_scoped=True, diagnostics=diagnostics
        )
        desired[f"{plugin_root}/mcp_config.json"] = ("text", _json(agy_mcp))
        desired[f"{plugin_root}/rules/AGENTS.md"] = ("text", _project_agents_bridge_md(root))
        adopt_paths.update(
            {
                f"{plugin_root}/plugin.json",
                f"{plugin_root}/mcp_config.json",
                f"{plugin_root}/rules/AGENTS.md",
            }
        )
        for agent_path in agents:
            rel = f"{plugin_root}/agents/{agent_path.name}"
            desired[rel] = ("text", convert_agent_to_antigravity(agent_path, diagnostics))
            adopt_paths.add(rel)

    opencode_purely_generated = False
    if "opencode" in selected_clients:
        oc_rel = ".opencode/opencode.json"
        oc_path = _checked_target(root, oc_rel)
        existing_oc: dict[str, Any] = {}
        if oc_path.exists():
            if oc_path.is_symlink():
                raise KitError(f"{oc_rel} must not be a symlink")
            if oc_rel not in prev_managed and not force and not check:
                raise KitError(
                    f"Existing unmanaged {oc_rel} conflicts with client sync (pass --force to adopt)"
                )
            try:
                parsed_oc = json.loads(oc_path.read_text(encoding="utf-8"))
                if isinstance(parsed_oc, dict):
                    existing_oc = parsed_oc
                else:
                    raise KitError(f"{oc_rel} must be a JSON object")
            except (OSError, ValueError) as exc:
                raise KitError(f"Cannot read {oc_rel}: {exc}") from exc
        opencode_purely_generated = set(existing_oc) <= {"$schema", "mcp"}
        merged_oc = dict(existing_oc)
        merged_oc.setdefault("$schema", "https://opencode.ai/config.json")
        merged_oc["mcp"] = render_opencode_mcp_dict(
            mcp_servers, project_scoped=True, diagnostics=diagnostics
        )
        desired[oc_rel] = ("text", _json(merged_oc))
        if force or check:
            adopt_paths.add(oc_rel)

        for agent_path in agents:
            rel = f".opencode/agents/{agent_path.name}"
            desired[rel] = ("text", convert_agent_to_opencode(agent_path))
            adopt_paths.add(rel)

    if "codex" in selected_clients:
        codex_tables = render_codex_mcp_tables(
            mcp_servers, project_scoped=True, diagnostics=diagnostics
        )
        codex_doc = {"mcp_servers": codex_tables} if codex_tables else {}
        codex_toml = dump_toml(
            codex_doc,
            header_comment="Managed by claude-kit clients sync; do not edit manually.",
        )
        desired[".codex/config.toml"] = ("text", codex_toml)
        adopt_paths.add(".codex/config.toml")

    gi_patterns: list[str] = []
    if effective_gitignore:
        gi_path = _checked_target(root, ".gitignore")
        if gi_path.is_symlink():
            raise KitError(".gitignore must not be a symlink")
        existing_gi = gi_path.read_text(encoding="utf-8") if gi_path.exists() else None
        gi_patterns = collect_client_gitignore_patterns(
            selected_clients,
            generated_agents_md=("AGENTS.md" in desired),
            opencode_purely_generated=opencode_purely_generated,
            extra_patterns=effective_extra,
        )
        desired[".gitignore"] = ("merge", render_managed_gitignore(existing_gi, gi_patterns))

    tx = _execute_file_plan(
        root,
        desired,
        prev_managed,
        force=force,
        dry_run=dry_run,
        check=check,
        state_relative=state_relative,
        extra_state_fields={
            "clients": selected_clients,
            "profile": profile_name,
            "gitignore_generated": effective_gitignore,
            "extra_gitignore_patterns": effective_extra,
        },
        lock_name=".claude-kit-clients.lock",
        allow_adopt_paths=adopt_paths,
    )
    result_payload: dict[str, Any] = {
        **tx,
        "project_root": str(root),
        "clients": selected_clients,
        "profile": profile_name,
        "skills_count": len(skills),
        "agents_count": len(agents),
        "mcp_servers_count": len(mcp_servers),
        "preserved_existing": preserved_existing,
        "gitignore_generated": effective_gitignore,
        "diagnostics": diagnostics,
        "skill_diagnostics": skill_diagnostics,
    }
    if effective_gitignore:
        result_payload["gitignore_patterns"] = gi_patterns
    return result_payload


def project_clients_status(root: Path) -> dict[str, Any]:
    """Read-only status report of client integrations in a project."""
    root = root.resolve(strict=True)
    state_path = root / ".claude/clients-state.json"
    state: dict[str, Any] | None = None
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {"error": "unreadable"}
    clients = (
        state.get("clients", list(SUPPORTED_CLIENTS))
        if isinstance(state, dict) and isinstance(state.get("clients"), list)
        else list(SUPPORTED_CLIENTS)
    )
    profile = state.get("profile") if isinstance(state, dict) else None
    drift = sync_project_clients(
        root, clients=clients, profile_name=profile, force=True, check=True
    )
    return {
        "project_root": str(root),
        "state_exists": state_path.is_file(),
        "configured_clients": clients,
        "profile": profile,
        "sync_status": drift["status"],
        "drifted": drift["drifted"],
        "retired": drift["retired"],
        "present_artifacts": {
            "CLAUDE.md": (root / "CLAUDE.md").is_file(),
            "AGENTS.md": (root / "AGENTS.md").is_file(),
            ".mcp.json": (root / ".mcp.json").is_file(),
            ".agents/skills": (root / ".agents/skills").is_dir(),
            ".agents/plugins/kit/mcp_config.json": (
                root / ".agents/plugins/kit/mcp_config.json"
            ).is_file(),
            ".opencode/opencode.json": (root / ".opencode/opencode.json").is_file(),
            ".opencode/agents": (root / ".opencode/agents").is_dir(),
            ".codex/config.toml": (root / ".codex/config.toml").is_file(),
        },
        "skill_diagnostics": drift["skill_diagnostics"],
        "diagnostics": drift["diagnostics"],
    }


def _user_skill_link_target(source: Path, dest: Path) -> str:
    try:
        return os.path.relpath(source, dest.parent)
    except ValueError:
        return str(source)


def _load_user_config(home: Path) -> dict[str, Any]:
    cfg_path = home / ".config/claude-kit/user.toml"
    if not cfg_path.is_file():
        return {}
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise KitError(f"Cannot read {cfg_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise KitError(f"{cfg_path} must be a TOML table")
    return data


def _load_user_mcp_master(home: Path) -> dict[str, dict[str, Any]]:
    path = home / ".config/claude-kit/mcp-master.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KitError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise KitError(f"{path} must be a JSON object")
    servers = payload.get("mcpServers", payload.get("servers", payload))
    if not isinstance(servers, dict):
        raise KitError(f"{path} mcpServers must be an object")
    return {str(k): dict(v) for k, v in servers.items() if isinstance(v, dict)}


def _discover_user_skills(
    home: Path,
    user_cfg: dict[str, Any],
    resources: Path,
) -> dict[str, Path]:
    found: dict[str, Path] = {}

    def register_dir(skill_dir: Path) -> None:
        if not skill_dir.is_dir() or not (skill_dir / "SKILL.md").is_file():
            return
        found.setdefault(skill_dir.name, skill_dir.resolve())

    def scan_parent(parent: Path) -> None:
        if not parent.is_dir():
            return
        for child in sorted(parent.iterdir(), key=lambda p: p.name):
            # Ignore managed symlinks pointing into other client skill dirs when scanning sources
            if child.is_symlink():
                target = child.resolve()
                if not target.exists():
                    continue
                register_dir(target)
            else:
                register_dir(child)

    scan_parent(resources / "user/skills")

    catalog_map = {entry["id"]: (resources / entry["path"]).parent for entry in skill_catalog(resources)}
    for skill_id in user_cfg.get("global_skills", []):
        if skill_id not in catalog_map:
            raise KitError(f"Unknown kit skill in user.toml global_skills: {skill_id}")
        found.setdefault(skill_id, catalog_map[skill_id].resolve())

    for raw_dir in user_cfg.get("extra_skill_dirs", []):
        expanded = Path(os.path.expanduser(str(raw_dir)))
        scan_parent(expanded if expanded.is_absolute() else home / expanded)

    # Also cross-discover unmanaged personal skills already in any client's global dir.
    for rel_parent in (
        ".agents/skills",
        ".claude/skills",
        ".codex/skills",
        ".config/opencode/skills",
        ".gemini/config/skills",
    ):
        scan_parent(home / rel_parent)

    return dict(sorted(found.items()))


def _merge_json_mcp_file(
    path: Path,
    *,
    container_key: str,
    desired_servers: dict[str, Any],
    retired_names: set[str],
    default_doc: dict[str, Any],
    allow_zero_byte_repair: bool = False,
) -> str:
    doc: dict[str, Any]
    if path.exists():
        raw = path.read_text(encoding="utf-8")
        if not raw.strip():
            if not allow_zero_byte_repair:
                raise KitError(f"Cannot merge empty JSON file: {path}")
            doc = json.loads(json.dumps(default_doc))
        else:
            try:
                parsed = json.loads(raw)
            except ValueError as exc:
                raise KitError(f"Cannot parse {path}: {exc}") from exc
            if not isinstance(parsed, dict):
                raise KitError(f"{path} must contain a JSON object")
            doc = parsed
    else:
        doc = json.loads(json.dumps(default_doc))

    for k, v in default_doc.items():
        if k not in doc:
            doc[k] = v

    container = doc.get(container_key)
    if container is None:
        container = {}
        doc[container_key] = container
    if not isinstance(container, dict):
        raise KitError(f"{path} {container_key} must be a JSON object")

    for old_name in retired_names:
        container.pop(old_name, None)
    for name, spec in desired_servers.items():
        container[name] = spec

    return _json(doc)


def sync_user_clients(
    home: Path | None = None,
    *,
    clients: list[str] | tuple[str, ...] | str | None = None,
    adopt: bool = False,
    dry_run: bool = False,
    check: bool = False,
) -> dict[str, Any]:
    """Unify user-global rules, skills, and MCP across Claude Code, OpenCode, Codex, and agy."""
    resolved_home = (home or Path.home()).expanduser().resolve(strict=True)
    if not resolved_home.is_dir():
        raise KitError(f"Home directory does not exist: {resolved_home}")

    user_cfg = _load_user_config(resolved_home)
    if clients is None and "clients" in user_cfg:
        selected_clients = normalize_clients(user_cfg["clients"])
    else:
        selected_clients = normalize_clients(clients)
    adopt_claude = adopt or bool(user_cfg.get("adopt_existing_claude_md", False))

    resources = resource_root().resolve(strict=True)
    state_relative = ".config/claude-kit/user-state.json"
    state_path = _checked_target(resolved_home, state_relative)
    if state_path.is_symlink():
        raise KitError("User state file must not be a symlink")
    state: dict[str, Any] = {
        "schema_version": 1,
        "clients": selected_clients,
        "managed": {},
        "managed_mcp_servers": [],
    }
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KitError(f"Cannot read {state_relative}: {exc}") from exc
        if not isinstance(state, dict) or state.get("schema_version") != 1 or not isinstance(state.get("managed"), dict):
            raise KitError(f"Unsupported {state_relative} format")

    prev_managed: dict[str, str] = dict(state.get("managed", {}))
    prev_mcp_servers = set(str(x) for x in state.get("managed_mcp_servers", []))

    base_agents_md = (resources / "user/AGENTS.md").read_text(encoding="utf-8").rstrip() + "\n"
    local_override = resolved_home / ".config/claude-kit/AGENTS.local.md"
    if local_override.is_file():
        extra_text = local_override.read_text(encoding="utf-8").strip()
        if extra_text:
            base_agents_md = base_agents_md + "\n" + extra_text + "\n"
    agy_rule_md = "---\ntrigger: always_on\n---\n\n" + base_agents_md

    desired: dict[str, tuple[str, str]] = {}
    adopt_paths: set[str] = set()
    preserved_existing: list[str] = []
    backups_to_create: list[tuple[Path, Path]] = []
    diagnostics: list[str] = []

    gen_agents_rel = ".config/claude-kit/generated/AGENTS.md"
    gen_agy_rel = ".config/claude-kit/generated/agy-global-rule.md"
    desired[gen_agents_rel] = ("text", base_agents_md)
    desired[gen_agy_rel] = ("text", agy_rule_md)
    gen_agents_abs = _checked_target(resolved_home, gen_agents_rel)
    gen_agy_abs = _checked_target(resolved_home, gen_agy_rel)

    rule_targets: list[tuple[str, Path, bool]] = [
        (".agents/AGENTS.md", gen_agents_abs, False),
    ]
    if "codex" in selected_clients:
        rule_targets.append((".codex/AGENTS.md", gen_agents_abs, False))
    if "opencode" in selected_clients:
        rule_targets.append((".config/opencode/AGENTS.md", gen_agents_abs, False))
    if "agy" in selected_clients:
        rule_targets.append((".gemini/GEMINI.md", gen_agents_abs, False))
        rule_targets.append((".gemini/config/rules/claude-kit-global.md", gen_agy_abs, False))
    if "claude" in selected_clients:
        rule_targets.append((".claude/CLAUDE.md", gen_agents_abs, True))

    for rel, source_abs, preserve_unless_adopt in rule_targets:
        dest = _checked_target(resolved_home, rel)
        current_fp = _fingerprint(dest)
        is_managed = rel in prev_managed and prev_managed[rel] == current_fp
        if current_fp is not None and not is_managed:
            if preserve_unless_adopt and not adopt_claude:
                preserved_existing.append(rel)
                continue
            if not adopt_claude and not check and not dry_run:
                preserved_existing.append(rel)
                continue
            if adopt_claude:
                ts = time.strftime("%Y%m%d-%H%M%S")
                backups_to_create.append((dest, dest.with_name(f"{dest.name}.bak.{ts}")))
                adopt_paths.add(rel)
            elif dry_run or check:
                preserved_existing.append(rel)
                continue
        desired[rel] = ("link", _user_skill_link_target(source_abs, dest))

    # Global skills
    discovered_skills = _discover_user_skills(resolved_home, user_cfg, resources)
    skill_roots = [".agents/skills"]
    if "claude" in selected_clients:
        skill_roots.append(".claude/skills")
    if "codex" in selected_clients:
        skill_roots.append(".codex/skills")
    if "opencode" in selected_clients:
        skill_roots.append(".config/opencode/skills")
    if "agy" in selected_clients:
        skill_roots.append(".gemini/config/skills")

    for skill_name, source_dir in discovered_skills.items():
        for root_rel in skill_roots:
            rel = f"{root_rel}/{skill_name}"
            dest = _checked_target(resolved_home, rel)
            current_fp = _fingerprint(dest)
            is_managed = rel in prev_managed and prev_managed[rel] == current_fp
            if current_fp is not None and not is_managed:
                if dest.resolve() != source_dir:
                    preserved_existing.append(rel)
                continue
            desired[rel] = ("link", _user_skill_link_target(source_dir, dest))

    # Global MCP
    mcp_master = _load_user_mcp_master(resolved_home)
    current_mcp_names = set(mcp_master.keys())
    retired_mcp_names = prev_mcp_servers - current_mcp_names

    if "agy" in selected_clients:
        agy_cfg_rel = ".gemini/config/mcp_config.json"
        agy_cfg_path = _checked_target(resolved_home, agy_cfg_rel)
        agy_empty_or_zero = (
            not agy_cfg_path.exists()
            or (agy_cfg_path.is_file() and agy_cfg_path.stat().st_size == 0)
        )
        if mcp_master or retired_mcp_names or agy_empty_or_zero:
            agy_rendered = render_antigravity_mcp_dict(
                mcp_master, project_scoped=False, diagnostics=diagnostics
            )["mcpServers"]
            desired[agy_cfg_rel] = (
                "merge",
                _merge_json_mcp_file(
                    agy_cfg_path,
                    container_key="mcpServers",
                    desired_servers=agy_rendered,
                    retired_names=retired_mcp_names,
                    default_doc={"mcpServers": {}},
                    allow_zero_byte_repair=True,
                ),
            )

    if mcp_master or retired_mcp_names:
        if "claude" in selected_clients:
            claude_json_rel = ".claude.json"
            desired[claude_json_rel] = (
                "merge",
                _merge_json_mcp_file(
                    _checked_target(resolved_home, claude_json_rel),
                    container_key="mcpServers",
                    desired_servers=mcp_master,
                    retired_names=retired_mcp_names,
                    default_doc={"mcpServers": {}},
                ),
            )
        if "opencode" in selected_clients:
            oc_json_rel = ".config/opencode/opencode.json"
            oc_rendered = render_opencode_mcp_dict(
                mcp_master, project_scoped=False, diagnostics=diagnostics
            )
            oc_retired = {sanitize_opencode_server_name(n) for n in retired_mcp_names}
            desired[oc_json_rel] = (
                "merge",
                _merge_json_mcp_file(
                    _checked_target(resolved_home, oc_json_rel),
                    container_key="mcp",
                    desired_servers=oc_rendered,
                    retired_names=oc_retired,
                    default_doc={"$schema": "https://opencode.ai/config.json", "mcp": {}},
                ),
            )
        if "codex" in selected_clients:
            codex_rel = ".codex/config.toml"
            codex_path = _checked_target(resolved_home, codex_rel)
            existing_codex: dict[str, Any] = {}
            if codex_path.is_file():
                try:
                    existing_codex = tomllib.loads(codex_path.read_text(encoding="utf-8"))
                except (OSError, tomllib.TOMLDecodeError) as exc:
                    raise KitError(f"Cannot parse {codex_path}: {exc}") from exc
            mcp_tbl = existing_codex.get("mcp_servers")
            if mcp_tbl is None:
                mcp_tbl = {}
            if not isinstance(mcp_tbl, dict):
                raise KitError(f"{codex_path} mcp_servers must be a table")
            for old_name in retired_mcp_names:
                mcp_tbl.pop(old_name, None)
            codex_rendered = render_codex_mcp_tables(
                mcp_master, project_scoped=False, diagnostics=diagnostics
            )
            mcp_tbl.update(codex_rendered)
            existing_codex["mcp_servers"] = mcp_tbl
            desired[codex_rel] = (
                "merge",
                dump_toml(
                    existing_codex,
                    header_comment="Managed mcp_servers entries synced by claude-kit clients user-sync.",
                ),
            )

    # Note: we intentionally don't record merge-type user files as exclusive-owned in `managed`
    # so subsequent edits by Claude/OpenCode/Codex/agy don't break ownership checks; we track
    # `managed_mcp_servers` instead, while links/generated files ARE tracked in `managed`.
    backed_up: list[str] = []
    if not dry_run and not check:
        for src, dst in backups_to_create:
            if src.exists() or src.is_symlink():
                dst.write_bytes(src.read_bytes())
                backed_up.append(dst.relative_to(resolved_home).as_posix())

    tx = _execute_file_plan(
        resolved_home,
        desired,
        prev_managed,
        force=adopt_claude,
        dry_run=dry_run,
        check=check,
        state_relative=state_relative,
        extra_state_fields={
            "clients": selected_clients,
            "managed_mcp_servers": sorted(current_mcp_names),
        },
        lock_name=".config/claude-kit/.user-sync.lock",
        allow_adopt_paths=adopt_paths,
    )
    return {
        **tx,
        "home": str(resolved_home),
        "clients": selected_clients,
        "skills": sorted(discovered_skills.keys()),
        "mcp_servers": sorted(current_mcp_names),
        "preserved_existing": sorted(set(preserved_existing)),
        "backed_up": backed_up,
        "diagnostics": diagnostics,
    }
