#!/usr/bin/env python3
"""Standard 4-client plugin runtime & health helper for Lightelligence/claude_kit.

Provides:
  - doctor          : validate manifests, skills (zero companion overlap), rules, and MCP scripts
  - opencode        : emit OpenCode v2 JSON config (lightweight soc-lsp enabled by default)
  - serve-lsp       : launch the bundled soc-lsp stdio MCP server from any project directory
  - serve <name>    : launch an opt-in silicon-crew generator MCP server on demand

Python 3.11+ stdlib only.
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
FW_SKILLS_ROOT = REPO_ROOT / "src" / "claude_kit" / "resources" / "framework" / "soc" / ".claude" / "skills"
SOC_LSP_SCRIPT = FW_SKILLS_ROOT / "soc-lsp" / "mcp_server.py"

OPTIONAL_MCP_SERVERS: dict[str, Path] = {
    "yml2reg": FW_SKILLS_ROOT / "yml2reg" / "mcp_server.py",
    "crg-gen": FW_SKILLS_ROOT / "crg-gen" / "mcp_server.py",
    "crg-req-to-design": FW_SKILLS_ROOT / "crg-req-to-design" / "mcp_server.py",
    "cr-tree-diag-gen": FW_SKILLS_ROOT / "cr-tree-diag-gen" / "mcp_server.py",
    "excel-yml-gen": FW_SKILLS_ROOT / "excel-yml-gen" / "mcp_server.py",
    "gen-asic-memmap": FW_SKILLS_ROOT / "gen-asic-memmap" / "mcp_server.py",
    "gen-memwrap": FW_SKILLS_ROOT / "gen-memwrap" / "mcp_server.py",
    "soc-build": FW_SKILLS_ROOT / "soc-build" / "mcp_server.py",
    "soc-integrate": FW_SKILLS_ROOT / "soc-integrate" / "mcp_server.py",
    "soc-integrate-bazel": FW_SKILLS_ROOT / "soc-integrate-bazel" / "mcp_server.py",
    "soc-openroad": FW_SKILLS_ROOT / "soc-openroad" / "mcp_server.py",
}

# Skills owned exclusively by companion plugins in Lightelligence/dv-plugins.
COMPANION_OWNED_SKILLS: frozenset[str] = frozenset(
    {
        # xverif-plugin
        "xverif",
        "xverif-admin",
        "x-npi",
        "xsimdebug",
        "xwiki",
        # dv-methodology-kit
        "dv-spec-to-testplan",
        "dv-dev",
        "dv-review",
        "dv-triage-debug",
        "dv-regression-triage",
        "dv-coverage-closure",
        "dv-perf-plan",
        "dv-perf-implement",
        "dv-perf-review",
        "dv-perf-closure",
        "ral-csr-selfcheck",
        "netlist-structural-check",
        "reset-release-settle-check",
        "sim-heartbeat-monitor",
        "wave-inspector",
        "eda-env",
        "soc-build-bazel",
        "soc-lsp",
        "jira-ticket",
    }
)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _check_python_syntax(path: Path) -> str | None:
    if not path.is_file():
        return f"missing script: {path.relative_to(REPO_ROOT).as_posix()}"
    try:
        ast.parse(path.read_bytes(), filename=str(path))
    except SyntaxError as exc:
        return f"syntax error in {path.relative_to(REPO_ROOT).as_posix()}: {exc}"
    return None


def run_doctor(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    errors: list[str] = []

    pyproject_path = repo_root / "pyproject.toml"
    expected_version = ""
    if pyproject_path.is_file():
        try:
            with pyproject_path.open("rb") as fh:
                expected_version = str(tomllib.load(fh)["project"]["version"])
        except Exception as exc:
            errors.append(f"invalid pyproject.toml: {exc}")
    else:
        errors.append("missing pyproject.toml")

    manifest_paths = [
        repo_root / "plugin.json",
        repo_root / ".claude-plugin" / "plugin.json",
        repo_root / ".antigravity-plugin" / "plugin.json",
    ]
    manifest_name = ""
    manifest_version = ""
    for mp in manifest_paths:
        rel = mp.relative_to(repo_root).as_posix()
        if not mp.is_file():
            errors.append(f"missing manifest: {rel}")
            continue
        try:
            data = _load_json(mp)
        except Exception as exc:
            errors.append(f"invalid JSON in {rel}: {exc}")
            continue
        name = data.get("name", "")
        version = data.get("version", "")
        if not manifest_name:
            manifest_name = str(name)
        elif name != manifest_name:
            errors.append(f"manifest name mismatch in {rel}: {name!r} != {manifest_name!r}")
        if not manifest_version:
            manifest_version = str(version)
        elif version != manifest_version:
            errors.append(f"manifest version mismatch in {rel}: {version!r} != {manifest_version!r}")
        if expected_version and version != expected_version:
            errors.append(f"version mismatch in {rel}: {version!r} != pyproject {expected_version!r}")

    for mcp_rel in ("mcp.json", ".claude-plugin/mcp.json"):
        mcp_path = repo_root / mcp_rel
        if not mcp_path.is_file():
            errors.append(f"missing MCP config: {mcp_rel}")
            continue
        try:
            mcp_data = _load_json(mcp_path)
            servers = mcp_data.get("mcpServers", {})
            if "soc-lsp" not in servers:
                errors.append(f"{mcp_rel} must declare default 'soc-lsp' server")
            if "xverif" in servers:
                errors.append(f"{mcp_rel} must not declare 'xverif' (owned by xverif-plugin)")
        except Exception as exc:
            errors.append(f"invalid JSON in {mcp_rel}: {exc}")

    skills_dir = repo_root / "skills"
    skills: list[str] = []
    if not skills_dir.is_dir():
        errors.append("missing top-level skills/ directory")
    else:
        for child in sorted(skills_dir.iterdir()):
            if not child.is_dir():
                continue
            skill_md = child / "SKILL.md"
            if not skill_md.is_file():
                errors.append(f"skill directory missing SKILL.md: skills/{child.name}")
                continue
            skills.append(child.name)
            if child.name in COMPANION_OWNED_SKILLS:
                errors.append(f"skill '{child.name}' overlaps companion plugin; remove from claude-kit")
        if not skills:
            errors.append("skills/ directory contains no skills")

    rules_file = repo_root / "rules" / "RTL_SOC.md"
    if not rules_file.is_file():
        errors.append("missing rules/RTL_SOC.md")

    lsp_err = _check_python_syntax(SOC_LSP_SCRIPT if repo_root == REPO_ROOT else repo_root / SOC_LSP_SCRIPT.relative_to(REPO_ROOT))
    if lsp_err:
        errors.append(lsp_err)

    for srv_name, srv_path in OPTIONAL_MCP_SERVERS.items():
        target = srv_path if repo_root == REPO_ROOT else repo_root / srv_path.relative_to(REPO_ROOT)
        err = _check_python_syntax(target)
        if err:
            errors.append(f"optional server {srv_name}: {err}")

    return {
        "ok": not errors,
        "name": manifest_name or "claude-kit",
        "version": manifest_version or expected_version,
        "skill_count": len(skills),
        "skills": skills,
        "default_mcp_servers": ["soc-lsp"],
        "optional_mcp_servers": sorted(OPTIONAL_MCP_SERVERS),
        "errors": errors,
    }


def build_opencode_config(
    repo_root: Path = REPO_ROOT,
    *,
    python_exe: str | None = None,
    with_generators: bool = False,
) -> dict[str, Any]:
    root = repo_root.resolve()
    py = python_exe or sys.executable
    helper = str((root / "scripts" / "claude_kit_plugin.py").resolve())

    servers: dict[str, Any] = {
        "soc-lsp": {
            "type": "local",
            "command": [py, helper, "serve-lsp"],
        }
    }
    if with_generators:
        for srv_name in sorted(OPTIONAL_MCP_SERVERS):
            servers[srv_name] = {
                "type": "local",
                "command": [py, helper, "serve", srv_name],
            }

    return {
        "$schema": "https://opencode.ai/config.json",
        "skills": [str((root / "skills").resolve())],
        "instructions": [str((root / "rules" / "RTL_SOC.md").resolve())],
        "mcp": {
            "servers": servers,
        },
    }


def _run_server_script(script: Path, extra_args: list[str]) -> int:
    if not script.is_file():
        print(f"error: MCP server script not found: {script}", file=sys.stderr)
        return 2
    proc = subprocess.run([sys.executable, "-B", str(script), *extra_args], check=False)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="validate plugin manifests, skills, rules, and MCP servers")

    p_oc = sub.add_parser("opencode", help="emit OpenCode v2 JSON config")
    p_oc.add_argument(
        "--with-generators",
        action="store_true",
        help="also register opt-in silicon-crew generator MCP servers",
    )
    p_oc.add_argument("--python", default=None, help="override Python executable in emitted MCP commands")

    p_lsp = sub.add_parser("serve-lsp", help="launch the default lightweight soc-lsp stdio MCP server")
    p_lsp.add_argument("extra_args", nargs=argparse.REMAINDER)

    p_srv = sub.add_parser("serve", help="launch an opt-in silicon-crew generator MCP server")
    p_srv.add_argument("server", choices=sorted(OPTIONAL_MCP_SERVERS))
    p_srv.add_argument("extra_args", nargs=argparse.REMAINDER)

    args = parser.parse_args(argv)
    if args.command == "doctor":
        report = run_doctor()
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report["ok"] else 1
    if args.command == "opencode":
        cfg = build_opencode_config(python_exe=args.python, with_generators=args.with_generators)
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
        return 0
    if args.command == "serve-lsp":
        return _run_server_script(SOC_LSP_SCRIPT, list(args.extra_args))
    if args.command == "serve":
        return _run_server_script(OPTIONAL_MCP_SERVERS[args.server], list(args.extra_args))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
