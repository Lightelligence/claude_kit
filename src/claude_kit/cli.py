from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .artifact_search import search_artifact
from .core import (
    DEFAULT_ARTIFACT_MAX_BYTES,
    KitError,
    check_adapter,
    command_menu,
    doctor,
    discover_regression_artifacts,
    evidence_template,
    resolve_project_root,
    init_project,
    inspect_project,
    load_profile,
    pack_catalog,
    provider_catalog,
    read_artifact,
    read_regression_artifact,
    resolve_context,
    review_evidence_file,
    role_catalog,
    run_project_commands,
    run_project_command,
    skill_catalog,
    sync_project_skills,
    resolve_plan,
    workflow_catalog,
)


def _json_print(value: Any) -> None:
    rendered = json.dumps(value, indent=2, ensure_ascii=False)
    try:
        rendered.encode(getattr(sys.stdout, "encoding", None) or "utf-8")
    except UnicodeEncodeError:
        # JSON Unicode escapes preserve values on legacy Windows/ASCII pipes;
        # do not replace characters or override the caller's stream encoding.
        rendered = json.dumps(value, indent=2, ensure_ascii=True)
    print(rendered)


def _root(value: str | None) -> Path:
    return resolve_project_root(value)


def _project_output(root: Path, value: Path) -> Path:
    path = (value if value.is_absolute() else root / value).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as exc:
        raise KitError(f"Output path escapes project root: {value}") from exc
    return path


def _project_input(root: Path, value: Path, label: str) -> Path:
    path = (value if value.is_absolute() else root / value).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as exc:
        raise KitError(f"{label} escapes project root: {value}") from exc
    if not path.is_file():
        raise KitError(f"{label} does not exist: {value}")
    return path


def _add_project_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-root", help="Project root; defaults to PROJ_DIR, then nearest project root")
    parser.add_argument("--profile", help="Profile path relative to project root")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="claude-kit",
        description="Reusable RTL/DV context, roles, packs and project checks for Claude Code",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    version = subparsers.add_parser("version", help="Show kit version")
    version.set_defaults(handler=lambda args: {"version": __version__})

    memory = subparsers.add_parser("memory", help="Bounded project task checkpoints and native auto-memory setup")
    memory_commands = memory.add_subparsers(dest="memory_action", required=True)
    for action in ("status", "enable-auto", "init", "read", "checkpoint"):
        command = memory_commands.add_parser(action)
        command.add_argument("--project-root", help="Project root")
        if action in ("init", "read", "checkpoint"):
            command.add_argument("--task", required=True, help="Explicit task slug; no automatic latest-task selection")
        if action == "checkpoint":
            command.add_argument("--input", required=True, help="Project-relative UTF-8 input file, or - for stdin")
            command.add_argument("--expected-sha256", required=True, help="SHA256 from the preceding state read")
        command.set_defaults(handler=handle_memory)

    tool_profiles = subparsers.add_parser(
        "tool-profiles", help="List project MCP tool profiles without exposing server credentials"
    )
    tool_profiles.add_argument("--project-root", help="Project root")
    tool_profiles.set_defaults(handler=handle_tool_profiles)

    tool_audit = subparsers.add_parser("tool-audit", help="Read-only project MCP, skill and plugin declaration audit")
    tool_audit.add_argument("--project-root", help="Project root")
    tool_audit.add_argument("--tools", help="Compare a configured task profile with the default MCP set")
    tool_audit.add_argument("--format", choices=("json", "markdown"), default="json")
    tool_audit.set_defaults(handler=handle_tool_audit)

    session = subparsers.add_parser("session", help="Launch native Claude with a selected project MCP profile")
    session.add_argument("--project-root", help="Project root")
    session.add_argument("--tools", required=True, help="Name from tool-profiles")
    session.add_argument("claude_args", nargs=argparse.REMAINDER, help="Native Claude arguments after --")
    session.set_defaults(handler=handle_session)

    upstream = subparsers.add_parser("upstream", help="Stage and review pinned vibe_soc updates (maintainer only)")
    upstream_commands = upstream.add_subparsers(dest="upstream_command", required=True)
    stage = upstream_commands.add_parser("stage", help="Fetch an isolated candidate without activating it")
    stage.add_argument("--source", type=Path, help="Optional read-only local upstream Git repository")
    stage.add_argument("--ref", default="main", help="Upstream ref or commit to pin")
    stage.add_argument("--output", required=True, type=Path, help="New candidate directory")
    stage.set_defaults(handler=handle_upstream)
    upstream_check = upstream_commands.add_parser("check", help="Check snapshot integrity and static inventory; does not run MCPs")
    upstream_check.add_argument("--candidate", type=Path, help="Defaults to this kit's bundled snapshot")
    upstream_check.set_defaults(handler=handle_upstream)
    upstream_diff = upstream_commands.add_parser("diff", help="Compare candidate files and capability contracts against this kit")
    upstream_diff.add_argument("--candidate", required=True, type=Path)
    upstream_diff.set_defaults(handler=handle_upstream)
    upstream_apply = upstream_commands.add_parser("apply", help="Replace this kit checkout's pristine snapshot; does not roll out a release")
    upstream_apply.add_argument("--candidate", required=True, type=Path)
    upstream_apply.set_defaults(handler=handle_upstream)
    export = upstream_commands.add_parser("export-adapted", help="Export revision-locked compatibility fixes to a NEW directory; no activation")
    export.add_argument("--output", required=True, type=Path)
    export.set_defaults(handler=handle_upstream)

    attach = subparsers.add_parser("attach", help="Link shared kit resources without overwriting project configuration")
    attach.add_argument("--project-root", help="Project root")
    attach.add_argument("--manifest", help="Optional attachment manifest path relative to the project root")
    attach.add_argument("--force-clients", action="store_true", help="Adopt existing unmanaged client configs during manifest client sync")
    attach.add_argument("--dry-run", action="store_true", help="Check conflicts and report planned changes without writing")
    attach.set_defaults(handler=handle_attach)

    bootstrap = subparsers.add_parser(
        "bootstrap",
        help="Onboard a project with a minimal declarative manifest and auto-ignored client files",
    )
    bootstrap.add_argument("--project-root", help="Project root (defaults to PROJ_DIR or current working directory)")
    bootstrap.add_argument("--kit-path", help="Optional vendored submodule path (omit for shared install)")
    bootstrap.add_argument("--framework", choices=("soc",), help="Optional shared framework (e.g. soc)")
    bootstrap.add_argument(
        "--framework-bundles",
        help="Optional comma-separated framework bundles (e.g. core,bazel,xwiki)",
    )
    bootstrap.add_argument(
        "--clients",
        default="claude,opencode,agy",
        help="Comma-separated clients (default: claude,opencode,agy)",
    )
    bootstrap.add_argument("--skills", help="Comma-separated skill IDs, 'all', or 'none'")
    bootstrap.add_argument("--roles", help="Comma-separated role IDs, 'all', or 'none'")
    bootstrap.add_argument(
        "--no-gitignore",
        action="store_true",
        help="Do not add managed generated/attached ignore patterns to .gitignore",
    )
    bootstrap.add_argument("--force", action="store_true", help="Overwrite existing manifest or unmanaged client configs")
    bootstrap.add_argument("--dry-run", action="store_true", help="Preview changes without writing files")
    bootstrap.set_defaults(handler=handle_bootstrap)

    modulefile = subparsers.add_parser("modulefile", help="Print a Tcl modulefile for an installed kit release")
    modulefile.add_argument("--kit-root", type=Path, required=True, help="Installed source release containing bin/claude-kit")
    modulefile.add_argument("--python", type=Path, required=True, help="Tested Python executable for this release")
    modulefile.set_defaults(handler=handle_modulefile)

    init = subparsers.add_parser("init", help="Create minimal project integration files")
    init.add_argument("--project-root", help="Project root")
    init.add_argument("--kit-path", default="third_party/claude_kit", help="Pinned kit path written into project files")
    init.add_argument("--force", action="store_true", help="Overwrite existing generated integration files")
    init.add_argument("--with-adapter", action="store_true", help="Also create an optional project adapter template")
    init.add_argument("--with-mcp", action="store_true", help="Add or refresh only the claude-kit entry in .mcp.json")
    skill_mode = init.add_mutually_exclusive_group()
    skill_mode.add_argument("--minimal", action="store_true", help="Only materialize the integration skill; use sync for all skills")
    skill_mode.add_argument("--no-skills", action="store_true", help="Do not write any project-side Claude Code skill files")
    init.set_defaults(handler=handle_init)

    sync = subparsers.add_parser("sync", help="Materialize the kit's Claude Code skills into a project")
    sync.add_argument("--project-root", help="Project root")
    sync.add_argument("--force", action="store_true", help="Overwrite generated skill files")
    sync.set_defaults(handler=handle_sync)

    doctor_parser = subparsers.add_parser("doctor", help="Validate the project profile and permissions")
    _add_project_options(doctor_parser)
    doctor_parser.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    doctor_parser.add_argument("--json", action="store_true", help="Print JSON")
    doctor_parser.set_defaults(handler=handle_doctor)

    listing = subparsers.add_parser("list", help="List roles, packs, skills, providers or workflows")
    listing.add_argument("kind", choices=("roles", "packs", "skills", "providers", "workflows"))
    listing.add_argument("--json", action="store_true", help="Print JSON")
    listing.set_defaults(handler=handle_list)

    checks = subparsers.add_parser("checks", help="Show the project check selection menu")
    _add_project_options(checks)
    checks.add_argument("--json", action="store_true", help="Print JSON")
    checks.set_defaults(handler=handle_checks)

    plan = subparsers.add_parser("plan", help="Resolve a reusable RTL/DV workflow plan")
    _add_project_options(plan)
    plan.add_argument("--workflow", default="auto", help="Workflow id or auto task routing")
    plan.add_argument("--role", action="append", dest="roles", help="Override role id; repeat for multiple roles")
    plan.add_argument("--pack", action="append", dest="packs", help="Select pack id; repeat for multiple packs")
    plan.add_argument("--task", default="", help="Task text")
    plan.add_argument("--task-file", type=Path, help="Read task text from a file")
    plan.add_argument("--json", action="store_true", help="Print JSON")
    plan.set_defaults(handler=handle_plan)

    context = subparsers.add_parser("context", help="Resolve profile, roles and packs into Claude context")
    _add_project_options(context)
    context.add_argument("--role", action="append", dest="roles", help="Role id; repeat for multiple roles")
    context.add_argument("--pack", action="append", dest="packs", help="Pack id; repeat for multiple packs")
    context.add_argument("--skill", action="append", dest="skills", help="Skill id; repeat for multiple skills")
    context.add_argument("--task", default="", help="Task text")
    context.add_argument("--task-file", type=Path, help="Read task text from a file")
    context.add_argument("--output", type=Path, help="Write Markdown context to this path")
    context.add_argument("--manifest", type=Path, help="Write JSON manifest to this path")
    context.set_defaults(handler=handle_context)

    manifest = subparsers.add_parser("manifest", help="Resolve and print the context manifest")
    _add_project_options(manifest)
    manifest.add_argument("--role", action="append", dest="roles")
    manifest.add_argument("--pack", action="append", dest="packs")
    manifest.add_argument("--skill", action="append", dest="skills")
    manifest.add_argument("--task", default="")
    manifest.set_defaults(handler=handle_manifest)

    inspect = subparsers.add_parser("inspect", help="Read-only project file summary")
    _add_project_options(inspect)
    inspect.add_argument("--json", action="store_true", help="Print JSON")
    inspect.set_defaults(handler=handle_inspect)

    artifact = subparsers.add_parser("artifact", help="Read a bounded project artifact")
    artifact_subparsers = artifact.add_subparsers(dest="artifact_command", required=True)
    artifact_read = artifact_subparsers.add_parser("read", help="Read a project-relative text artifact")
    _add_project_options(artifact_read)
    artifact_read.add_argument("--file", required=True, type=Path, help="Project-relative artifact path")
    artifact_read.add_argument("--max-bytes", type=int, default=DEFAULT_ARTIFACT_MAX_BYTES)
    artifact_read.add_argument("--json", action="store_true", help="Print JSON")
    artifact_read.set_defaults(handler=handle_artifact_read)
    artifact_search = artifact_subparsers.add_parser("search", help="Batch literal queries over a project artifact with bounded snippets")
    _add_project_options(artifact_search)
    artifact_search.add_argument("--file", required=True, type=Path)
    artifact_search.add_argument("--query", required=True, action="append", help="Literal query; repeat for up to eight queries")
    artifact_search.add_argument("--max-output-bytes", type=int, default=16384)
    artifact_search.add_argument("--max-matches", type=int, default=40)
    artifact_search.add_argument("--max-scan-bytes", type=int, default=64 * 1024 * 1024)
    artifact_search.set_defaults(handler=handle_artifact_search)
    artifact_discover = artifact_subparsers.add_parser(
        "discover",
        help="Find compile/simulation artifacts below the profile's configured regression root",
    )
    _add_project_options(artifact_discover)
    artifact_discover.add_argument("--kind", choices=("compile", "simulation", "all"), default="all")
    artifact_discover.add_argument("--target")
    artifact_discover.add_argument("--test")
    artifact_discover.add_argument("--run-id")
    artifact_discover.add_argument("--limit", type=int, default=50)
    artifact_discover.add_argument("--json", action="store_true", help="Print JSON")
    artifact_discover.set_defaults(handler=handle_artifact_discover)
    artifact_read_regression = artifact_subparsers.add_parser(
        "read-regression",
        help="Read a bounded log below the configured regression root",
    )
    _add_project_options(artifact_read_regression)
    artifact_read_regression.add_argument("--file", required=True, help="Absolute or regression-root-relative artifact path")
    artifact_read_regression.add_argument("--max-bytes", type=int, default=DEFAULT_ARTIFACT_MAX_BYTES)
    artifact_read_regression.add_argument("--json", action="store_true", help="Print JSON")
    artifact_read_regression.set_defaults(handler=handle_artifact_read_regression)

    check = subparsers.add_parser("check", help="Run an allowlisted project command")
    _add_project_options(check)
    check.add_argument("name", help="Name under build.commands")
    check.add_argument("--confirm", action="store_true", help="Confirm commands marked confirmation=required")
    check.add_argument("--timeout", type=int, default=3600)
    check.set_defaults(handler=handle_check)

    check_batch = subparsers.add_parser(
        "check-batch",
        help="Run an engineer-selected list of allowlisted project checks",
    )
    _add_project_options(check_batch)
    check_batch.add_argument("names", nargs="*", help="Check names under build.commands")
    check_batch.add_argument("--check", dest="selected", action="append", help="Additional check name; repeat for multi-select")
    check_batch.add_argument("--confirm", action="store_true", help="Confirm the selected check list")
    check_batch.add_argument("--timeout", type=int, default=3600)
    check_batch.add_argument("--stop-on-error", action="store_true")
    check_batch.add_argument("--report", type=Path, help="Optional project-relative JSON report path")
    check_batch.set_defaults(handler=handle_check_batch)

    adapter = subparsers.add_parser("adapter", help="Validate the optional project adapter")
    adapter_subparsers = adapter.add_subparsers(dest="adapter_command", required=True)
    adapter_check = adapter_subparsers.add_parser("check", help="Import and inspect the adapter contract")
    _add_project_options(adapter_check)
    adapter_check.add_argument("--json", action="store_true", help="Print JSON")
    adapter_check.set_defaults(handler=handle_adapter_check)

    mcp = subparsers.add_parser("mcp", help="Optional thin MCP bridge")
    mcp_subparsers = mcp.add_subparsers(dest="mcp_command", required=True)
    serve = mcp_subparsers.add_parser("serve", help="Serve MCP over stdio")
    _add_project_options(serve)
    serve.add_argument(
        "--tool-profile",
        choices=("compact", "full"),
        default="full",
        help="Advertised MCP tool profile (default: full)",
    )
    serve.add_argument("--allow-exec", action="store_true", help="Expose run_check and run_checks to the bridge")
    serve.set_defaults(handler=handle_mcp)

    evidence = subparsers.add_parser("evidence", help="Create or validate task evidence")
    evidence_subparsers = evidence.add_subparsers(dest="evidence_command", required=True)
    evidence_check = evidence_subparsers.add_parser("check", help="Validate an evidence JSON file")
    _add_project_options(evidence_check)
    evidence_check.add_argument("--file", required=True, type=Path, help="Project-relative evidence JSON")
    evidence_check.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    evidence_check.add_argument("--json", action="store_true", help="Print JSON")
    evidence_check.set_defaults(handler=handle_evidence_check)
    evidence_template_parser = evidence_subparsers.add_parser("template", help="Print an evidence JSON template")
    evidence_template_parser.add_argument("--output", type=Path)
    evidence_template_parser.add_argument("--project-root")
    evidence_template_parser.set_defaults(handler=handle_evidence_template)

    dv = subparsers.add_parser("dv", help="Read-only requirement evidence readiness (not signoff)")
    dv_commands = dv.add_subparsers(dest="dv_command", required=True)
    dv_template = dv_commands.add_parser("template", help="Print a project-owned DV plan or run template")
    dv_template.add_argument("kind", choices=("plan", "run"))
    dv_template.set_defaults(handler=handle_dv)
    dv_snapshot = dv_commands.add_parser("snapshot", help="Hash declared inputs before an existing runner executes")
    _add_project_options(dv_snapshot)
    dv_snapshot.add_argument("--plan", required=True, help="Project-relative DV plan JSON")
    dv_snapshot.set_defaults(handler=handle_dv)
    dv_report = dv_commands.add_parser("report", help="Join requirements, configurations and supplied run evidence")
    _add_project_options(dv_report)
    dv_report.add_argument("--plan", required=True, help="Project-relative DV plan JSON")
    dv_report.add_argument("--run", action="append", default=[], help="Run JSON; repeat for the full review set")
    dv_report.add_argument("--format", choices=("json", "markdown"), default="json")
    dv_report.set_defaults(handler=handle_dv)

    clients = subparsers.add_parser(
        "clients",
        help="Unify Claude Code, OpenCode, and Antigravity (agy) configurations",
    )
    clients_commands = clients.add_subparsers(dest="clients_command", required=True)
    clients_sync = clients_commands.add_parser(
        "sync",
        help="Project .claude/ and .mcp.json into OpenCode and Antigravity",
    )
    clients_sync.add_argument("--project-root", help="Project root")
    clients_sync.add_argument(
        "--clients",
        help="Comma-separated clients (claude,opencode,agy); default manifest or all",
    )
    clients_sync.add_argument("--profile", help="Optional tool profile name from .claude/tool-profiles.json")
    clients_sync.add_argument("--force", action="store_true", help="Adopt existing unmanaged client configs")
    clients_mode = clients_sync.add_mutually_exclusive_group()
    clients_mode.add_argument("--dry-run", action="store_true", help="Report planned changes without writing")
    clients_mode.add_argument("--check", action="store_true", help="Exit 2 if projected files are out of sync")
    gi_mode = clients_sync.add_mutually_exclusive_group()
    gi_mode.add_argument(
        "--gitignore",
        dest="gitignore",
        action="store_true",
        default=None,
        help="Manage generated client ignore rules in .gitignore",
    )
    gi_mode.add_argument(
        "--no-gitignore",
        dest="gitignore",
        action="store_false",
        help="Stop managing .gitignore rules",
    )
    clients_sync.set_defaults(handler=handle_clients)

    clients_status = clients_commands.add_parser(
        "status",
        help="Inspect multi-client integration status for a project",
    )
    clients_status.add_argument("--project-root", help="Project root")
    clients_status.set_defaults(handler=handle_clients)

    clients_user = clients_commands.add_parser(
        "user-sync",
        help="Unify user-global rules, skills, and MCP across all three clients",
    )
    clients_user.add_argument("--home", type=Path, help="Override home directory (defaults to ~)")
    clients_user.add_argument(
        "--clients",
        help="Comma-separated clients (claude,opencode,agy); default from user.toml or all",
    )
    clients_user.add_argument("--adopt", action="store_true", help="Back up and adopt existing unmanaged ~/.claude/CLAUDE.md")
    user_mode = clients_user.add_mutually_exclusive_group()
    user_mode.add_argument("--dry-run", action="store_true", help="Report planned changes without writing")
    user_mode.add_argument("--check", action="store_true", help="Exit 2 if user configs are out of sync")
    clients_user.set_defaults(handler=handle_clients)

    return parser


def handle_dv(args: argparse.Namespace) -> int:
    from .core import resource_root
    from .dv import load_json, markdown_report, report, snapshot

    if args.dv_command == "template":
        print((resource_root() / "templates" / f"dv-{args.kind}.json").read_text(encoding="utf-8"), end="")
        return 0
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    if args.dv_command == "snapshot":
        _json_print(snapshot(root, profile, load_json(root, profile, args.plan)))
        return 0
    result = report(root, profile, args.plan, args.run)
    if args.format == "markdown":
        print(markdown_report(result), end="")
    else:
        _json_print(result)
    return 0 if result["status"] == "ready_for_review" else 1


def handle_init(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    created = init_project(root, args.kit_path, args.force, args.with_adapter, args.with_mcp, args.minimal, args.no_skills)
    _json_print({"project_root": str(root), "created": created, "status": "passed"})
    return 0


def handle_upstream(args: argparse.Namespace) -> dict[str, Any]:
    from .upstream import apply_snapshot, bundled_snapshot, diff_snapshots, inspect_snapshot, stage_snapshot

    current = bundled_snapshot()
    if args.upstream_command == "export-adapted":
        from .adaptations import export_adapted
        return export_adapted(args.output)
    if args.upstream_command == "stage":
        return stage_snapshot(args.output, source=args.source, ref=args.ref)
    if args.upstream_command == "check":
        manifest = inspect_snapshot(args.candidate or current)
        return {"status": "checked", "commit": manifest["commit"], "file_count": len(manifest["files"]),
                "capabilities": manifest["capabilities"], "functional_validation": "not_run"}
    if args.upstream_command == "diff":
        return diff_snapshots(current if current.exists() else None, args.candidate)
    return apply_snapshot(args.candidate, current)


def handle_attach(args: argparse.Namespace) -> int:
    from .deployment import attach_project

    _json_print(
        attach_project(
            _root(args.project_root),
            dry_run=args.dry_run,
            manifest=args.manifest,
            force_clients=args.force_clients,
        )
    )
    return 0


def handle_bootstrap(args: argparse.Namespace) -> int:
    from .deployment import bootstrap_project

    if args.project_root is not None or os.environ.get("PROJ_DIR") is not None:
        root = _root(args.project_root)
    else:
        root = Path.cwd().resolve(strict=True)
    _json_print(
        bootstrap_project(
            root,
            kit_path=args.kit_path,
            framework=args.framework,
            framework_bundles=args.framework_bundles,
            clients=args.clients,
            skills=args.skills,
            roles=args.roles,
            gitignore=not args.no_gitignore,
            force=args.force,
            dry_run=args.dry_run,
        )
    )
    return 0


def handle_modulefile(args: argparse.Namespace) -> int:
    from .modulefile import render_modulefile

    print(render_modulefile(args.kit_root, args.python), end="")
    return 0


def handle_sync(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    created = sync_project_skills(root, args.force)
    _json_print({"project_root": str(root), "synced": created, "status": "passed"})
    return 0


def handle_doctor(args: argparse.Namespace) -> int:
    result = doctor(_root(args.project_root), args.profile, args.strict)
    if args.json:
        _json_print(result)
    else:
        print(f"status: {result['status']}")
        print(f"profile: {result.get('profile') or '<none>'}")
        for issue in result["issues"]:
            print(f"{issue['level']}: {issue['message']}")
    return 0 if result["status"] == "passed" else 1


def handle_list(args: argparse.Namespace) -> int:
    if args.kind == "roles":
        result = role_catalog()
    elif args.kind == "packs":
        result = pack_catalog()
    elif args.kind == "providers":
        result = provider_catalog()
    elif args.kind == "workflows":
        result = workflow_catalog()
    else:
        result = skill_catalog()
    if args.json:
        _json_print(result)
    else:
        for item in result:
            summary = item.get("summary") or item.get("description") or item.get("title") or ""
            print(f"{item['id']}\t{summary}")
    return 0


def handle_checks(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    result = command_menu(profile)
    if args.json:
        _json_print(result)
    else:
        for item in result:
            selection = item["selection"]
            if item["requires_confirmation"]:
                selection += ";approval-required"
            print(f"{item['name']}\t{item['category']}\t{item['status']}\t{selection}")
    return 0


def handle_plan(args: argparse.Namespace) -> int:
    root, profile_path, profile, task = _context_inputs(args)
    result = resolve_plan(root, profile_path, profile, args.workflow, args.roles, args.packs, task)
    if args.json:
        _json_print(result)
    else:
        workflow = result["workflow"]
        print(f"workflow: {workflow['id']} ({result['selection']['reason']})")
        print(f"roles: {', '.join(result['roles']) or '<none>'}")
        print(f"packs: {', '.join(result['packs']) or '<none>'}")
        print(f"recommended_packs: {', '.join(result['recommended_packs']) or '<none>'}")
        print(f"skills: {', '.join(result['skills']) or '<none>'}")
        print(f"available_commands: {', '.join(item['name'] for item in result['available_commands']) or '<none>'}")
        checks = ", ".join(f"{item['name']}({item['status']})" for item in result["check_plan"]) or "<none>"
        print(f"checks: {checks}")
        menu = ", ".join(
            f"{item['name']}[{item['category']},{item['selection']}]"
            for item in result["check_plan"]
        ) or "<none>"
        print(f"check_menu: {menu}")
        print("check_selection: engineer_selects; multi_select=true; execution=sequential_reports")
        print(f"missing_facts: {', '.join(result['missing_facts']) or '<none>'}")
        for warning in result["warnings"]:
            print(f"warning: {warning}")
    return 0


def _context_inputs(args: argparse.Namespace) -> tuple[Path, Path, dict[str, Any], str]:
    root = _root(args.project_root)
    profile_path, profile = load_profile(root, args.profile)
    task = args.task
    if getattr(args, "task_file", None):
        task = _project_input(root, args.task_file, "Task file").read_text(encoding="utf-8")
    return root, profile_path, profile, task


def handle_context(args: argparse.Namespace) -> int:
    root, profile_path, profile, task = _context_inputs(args)
    context, manifest = resolve_context(root, profile_path, profile, args.roles, args.packs, task, args.skills)
    if args.output:
        path = _project_output(root, args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(context, encoding="utf-8", newline="\n")
    else:
        print(context)
    if args.manifest:
        path = _project_output(root, args.manifest)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 0


def handle_manifest(args: argparse.Namespace) -> int:
    root, profile_path, profile, task = _context_inputs(args)
    _, manifest = resolve_context(root, profile_path, profile, args.roles, args.packs, task, args.skills)
    _json_print(manifest)
    return 0


def handle_inspect(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    profile = None
    try:
        _, profile = load_profile(root, args.profile)
    except KitError:
        pass
    result = inspect_project(root, profile)
    if args.json:
        _json_print(result)
    else:
        print(f"root: {result['root']}")
        print(f"scanned_files: {result['scanned_files']}")
        for name, group in result["groups"].items():
            print(f"{name}: {group['files']} files ({group['path']})")
    return 0


def handle_artifact_read(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    result = read_artifact(root, args.file.as_posix(), args.max_bytes)
    if args.json:
        _json_print(result)
    else:
        print(f"path: {result['path']}")
        print(f"bytes: {result['bytes']}")
        print(f"truncated: {str(result['truncated']).lower()}")
        print("---")
        print(result["text"], end="" if result["text"].endswith("\n") else "\n")
    return 0


def handle_artifact_search(args: argparse.Namespace) -> int:
    result = search_artifact(_root(args.project_root), args.file.as_posix(), args.query,
        max_output_bytes=args.max_output_bytes, max_matches=args.max_matches,
        max_scan_bytes=args.max_scan_bytes)
    _json_print(result)
    return 0


def handle_artifact_discover(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    result = discover_regression_artifacts(
        profile,
        kind=args.kind,
        target=args.target,
        test=args.test,
        run_id=args.run_id,
        limit=args.limit,
    )
    if args.json:
        _json_print(result)
    else:
        print(f"status: {result['status']}")
        print(f"regression_root: {result['regression_root']}")
        print(f"matches: {result.get('match_count', 0)}")
        print(f"selection_required: {str(result.get('selection_required', False)).lower()}")
        for item in result["artifacts"]:
            print(f"{item['kind']}\t{item['directory']}\tlocked={str(item['locked']).lower()}\tlog={item['primary_log'] or '<none>'}")
    return 0 if result["status"] in {"passed", "not_found"} else 1


def handle_artifact_read_regression(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    result = read_regression_artifact(profile, args.file, args.max_bytes)
    if args.json:
        _json_print(result)
    else:
        print(f"path: {result['path']}")
        print(f"bytes: {result['bytes']}")
        print(f"truncated: {str(result['truncated']).lower()}")
        print("---")
        print(result["text"], end="" if result["text"].endswith("\n") else "\n")
    return 0


def handle_check(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    result = run_project_command(root, profile, args.name, args.confirm, args.timeout)
    _json_print(result)
    return 0 if result["status"] == "passed" else 1


def handle_check_batch(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    names = [*args.names, *(args.selected or [])]
    result = run_project_commands(
        root,
        profile,
        names,
        confirm=args.confirm,
        timeout=args.timeout,
        stop_on_error=args.stop_on_error,
    )
    if args.report:
        path = _project_output(root, args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    _json_print(result)
    return 0 if result["status"] == "passed" else 1


def handle_adapter_check(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    result = check_adapter(root, profile)
    if args.json:
        _json_print(result)
    else:
        print(f"status: {result['status']}")
        print(f"adapter: {result.get('adapter') or '<none>'}")
        print(f"functions: {', '.join(result['functions']) or '<none>'}")
        for issue in result["issues"]:
            print(f"{issue['level']}: {issue['message']}")
    return 0 if result["status"] in ("passed", "skipped") else 1


def handle_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import serve

    root = _root(args.project_root)
    serve(root, args.profile, args.allow_exec, args.tool_profile)
    return 0


def handle_evidence_check(args: argparse.Namespace) -> int:
    root = _root(args.project_root)
    _, profile = load_profile(root, args.profile)
    path = args.file
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(root.resolve())
        except ValueError as exc:
            raise KitError(f"Evidence path escapes project root: {args.file}") from exc
    result = review_evidence_file(root, profile, path.as_posix(), args.strict)
    if args.json:
        _json_print(result)
    else:
        print(f"status: {result['status']}")
        print(f"file: {result['path']}")
        for issue in result["issues"]:
            print(f"{issue['level']}: {issue['message']}")
    return 0 if result["status"] == "passed" else 1


def handle_evidence_template(args: argparse.Namespace) -> int:
    content = evidence_template()
    if args.output:
        root = _root(args.project_root)
        path = _project_output(root, args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    else:
        print(content, end="")
    return 0


def handle_tool_profiles(args: argparse.Namespace) -> dict[str, Any]:
    from .tool_profiles import profile_catalog

    return {"profiles": profile_catalog(_root(args.project_root))}


def handle_tool_audit(args: argparse.Namespace) -> int:
    from .tool_audit import audit_project, render_audit

    result = audit_project(_root(args.project_root), args.tools)
    if args.format == "markdown":
        print(render_audit(result), end="")
    else:
        _json_print(result)
    return 0


def handle_session(args: argparse.Namespace) -> int:
    from .session import launch_session

    arguments = args.claude_args
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    return launch_session(_root(args.project_root), args.tools, arguments)


def handle_memory(args: argparse.Namespace) -> dict:
    from . import memory

    root = _root(args.project_root)
    if args.memory_action == "status":
        return memory.memory_status(root)
    if args.memory_action == "enable-auto":
        return memory.enable_auto_memory(root)
    if args.memory_action == "init":
        return memory.init_state(root, args.task)
    if args.memory_action == "read":
        return memory.read_state(root, args.task)
    data = sys.stdin.buffer.read(memory.MAX_STATE_BYTES + 1) if args.input == '-' else memory.read_input(root, args.input)
    return memory.checkpoint(root, args.task, data, args.expected_sha256)


def handle_clients(args: argparse.Namespace) -> int:
    from .clients import project_clients_status, sync_project_clients, sync_user_clients

    if args.clients_command == "user-sync":
        result = sync_user_clients(
            home=args.home,
            clients=args.clients,
            adopt=args.adopt,
            dry_run=args.dry_run,
            check=args.check,
        )
        _json_print(result)
        return 2 if args.check and result["status"] != "passed" else 0

    root = _root(args.project_root)
    if args.clients_command == "status":
        _json_print(project_clients_status(root))
        return 0

    result = sync_project_clients(
        root,
        clients=args.clients,
        profile_name=args.profile,
        force=args.force,
        dry_run=args.dry_run,
        check=args.check,
        manage_gitignore=args.gitignore,
    )
    _json_print(result)
    return 2 if args.check and result["status"] != "passed" else 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.handler(args)
        if isinstance(result, dict):
            _json_print(result)
            return 0
        return int(result)
    except (KitError, OSError, ValueError) as exc:
        print(f"claude-kit: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
