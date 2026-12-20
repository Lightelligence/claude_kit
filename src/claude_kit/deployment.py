"""Non-destructive project attachment to a shared, versioned kit installation."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from .core import SKILL_ALIASES, KitError, discover_profile, resource_root, role_catalog, skill_catalog


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _checked_target(root: Path, relative: str) -> Path:
    path = root / relative
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise KitError(f"Invalid attachment path: {relative}")
    for parent in path.parents:
        if parent == root:
            break
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)() or (parent.exists() and not parent.is_dir()):
            raise KitError(f"Attachment parent is not a real directory: {parent}")
    if not path.parent.resolve().is_relative_to(root):
        raise KitError(f"Attachment parent escapes project root: {relative}")
    return path


def _link_fingerprint(target: str) -> str:
    # Windows readlink adds a device prefix to absolute targets even when
    # symlink_to received a normal drive/UNC path. Ignore that OS spelling,
    # not actual target changes, when checking ownership and idempotence.
    if os.name == "nt":
        if target.startswith("\\\\?\\UNC\\"):
            target = "\\\\" + target[8:]
        elif target.startswith("\\\\?\\"):
            target = target[4:]
    return "link:" + target


def _fingerprint(path: Path) -> str | None:
    if path.is_symlink():
        return _link_fingerprint(os.readlink(path))
    if path.is_file():
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    return "directory" if path.exists() else None


def _profile(project_id: str) -> str:
    # Known facts only; permissions start read-only until the project configures them.
    return f'''schema_version = 1
packs = ["common"]

[project]
id = {json.dumps(project_id)}
root = "."
language = "systemverilog"
platform = "linux"

[build]
system = "project-configured"
[build.commands]

[permissions]
writable = []
deletable = []
read_only = ["hw/**", "rtl/**", "dv/**", "tb/**", "docs/**", ".claude/**"]
forbidden = [".git/**", "secrets/**"]

[policies]
require_evidence = true
auto_commit = false
auto_push = false
'''


def _manifest_path(root: Path, value: str | Path) -> Path:
    candidate = Path(value)
    path = candidate if candidate.is_absolute() else root / candidate
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise KitError(f"Attachment manifest does not exist: {value}") from exc
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise KitError(f"Attachment manifest must be a file inside the project root: {value}")
    return resolved


def _string_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise KitError(f"Attachment manifest {label} must be an array of non-empty strings")
    if len(value) != len(set(value)):
        raise KitError(f"Attachment manifest {label} contains duplicates")
    return value


_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def _portable_name(value: Any, label: str) -> str:
    if (
        not isinstance(value, str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value) is None
        or value.endswith((".", " "))
        or value.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES
    ):
        raise KitError(f"Invalid {label}: {value!r}")
    return value.casefold()


def _aliases(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise KitError(f"Attachment manifest aliases.{label} must be a table")
    aliases: dict[str, str] = {}
    normalized: set[str] = set()
    for name, resource_id in value.items():
        portable = _portable_name(name, "attachment alias name")
        if portable in normalized:
            raise KitError(f"Duplicate attachment alias name: {name}")
        if not isinstance(resource_id, str) or not resource_id:
            raise KitError(f"Attachment alias {name} must name a non-empty resource ID")
        aliases[name] = resource_id
        normalized.add(portable)
    return aliases


def _skill_aliases(value: Any) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Keep string aliases compatible; optionally narrow native discovery/scope."""
    if not isinstance(value, dict):
        raise KitError("Attachment manifest aliases.skills must be a table")
    resources: dict[str, str] = {}
    details: dict[str, dict[str, Any]] = {}
    for name, entry in value.items():
        if isinstance(entry, dict):
            if set(entry) - {"resource", "description", "scope", "hidden"} or "resource" not in entry:
                raise KitError(f"Skill alias {name} requires resource and accepts only description/scope/hidden")
            details[name] = {}
            for field in ("description", "scope"):
                if field in entry:
                    text = entry[field]
                    if not isinstance(text, str) or not text.strip() or len(text) > 2000 or "\x00" in text:
                        raise KitError(f"Skill alias {name} {field} must be non-empty text of at most 2000 characters")
                    details[name][field] = text.strip()
            if "hidden" in entry:
                if not isinstance(entry["hidden"], bool):
                    raise KitError(f"Skill alias {name} hidden must be a boolean")
                details[name]["hidden"] = entry["hidden"]
            resources[name] = entry["resource"]
        else:
            resources[name] = entry
    return _aliases(resources, "skills"), details


def _catalog_by_id(entries: list[dict[str, str]], kind: str) -> dict[str, dict[str, str]]:
    catalog: dict[str, dict[str, str]] = {}
    normalized: set[str] = set()
    for entry in entries:
        resource_id = entry["id"]
        portable = _portable_name(resource_id, f"{kind} ID in kit resources")
        if portable in normalized:
            raise KitError(f"Duplicate {kind} ID in kit resources: {resource_id}")
        catalog[resource_id] = entry
        normalized.add(portable)
    return catalog


def _reject_duplicate_targets(names: list[str], prefix: str) -> None:
    normalized: dict[str, str] = {}
    for name in names:
        portable = _portable_name(name, "attachment target name")
        if portable in normalized:
            raise KitError(f"Duplicate attachment target: {prefix}/{name}")
        normalized[portable] = name


def _validate_resource_tree(source: Path, boundary: Path, label: str) -> None:
    """Reject broken links and entries that resolve outside a resource boundary."""
    try:
        resolved_boundary = boundary.resolve(strict=True)
        entries = (source, *source.rglob("*"))
        for entry in entries:
            if not entry.resolve(strict=True).is_relative_to(resolved_boundary):
                raise KitError(f"{label} escapes kit resources")
    except (OSError, RuntimeError) as exc:
        raise KitError(f"Cannot validate {label.lower()} resources") from exc


_FRAMEWORK_CONFIG_SPECS: dict[str, tuple[str, str, str]] = {
    "settings": (
        "templates/settings.base.json",
        ".claude/settings.overlay.json",
        ".claude/settings.json",
    ),
    "mcp": (
        "templates/mcp.base.json",
        ".claude/mcp.overlay.json",
        ".mcp.json",
    ),
    "mcp-catalog": (
        "templates/mcp-catalog.base.json",
        ".claude/mcp-catalog.overlay.json",
        ".claude/mcp-catalog.json",
    ),
    "tool-profiles": (
        "templates/tool-profiles.base.json",
        ".claude/tool-profiles.overlay.json",
        ".claude/tool-profiles.json",
    ),
}
_LIST_DIRECTIVE_KEYS = frozenset({"$add", "$remove", "$replace"})


def _merge_config_list(base: list[Any], overlay: Any, label: str) -> list[Any]:
    if isinstance(overlay, list):
        merged = copy.deepcopy(base)
        for item in overlay:
            if item not in merged:
                merged.append(copy.deepcopy(item))
        return merged
    if isinstance(overlay, dict) and overlay and set(overlay) <= _LIST_DIRECTIVE_KEYS:
        if "$replace" in overlay:
            if set(overlay) != {"$replace"} or not isinstance(overlay["$replace"], list):
                raise KitError(f"Invalid $replace list directive in {label}")
            return copy.deepcopy(overlay["$replace"])
        merged = copy.deepcopy(base)
        if "$remove" in overlay:
            if not isinstance(overlay["$remove"], list):
                raise KitError(f"Invalid $remove list directive in {label}")
            removals = overlay["$remove"]
            merged = [item for item in merged if item not in removals]
        if "$add" in overlay:
            if not isinstance(overlay["$add"], list):
                raise KitError(f"Invalid $add list directive in {label}")
            for item in overlay["$add"]:
                if item not in merged:
                    merged.append(copy.deepcopy(item))
        return merged
    return copy.deepcopy(overlay)


def _merge_config_dict(base: dict[str, Any], overlay: dict[str, Any], label: str) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in overlay.items():
        if value is None:
            merged.pop(key, None)
            continue
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = _merge_config_dict(existing, value, f"{label}.{key}")
        elif isinstance(existing, list):
            merged[key] = _merge_config_list(existing, value, f"{label}.{key}")
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _reconcile_settings_mcp_lists(merged: dict[str, Any], overlay: dict[str, Any]) -> None:
    """Keep enabledMcpjsonServers and disabledMcpjsonServers mutually exclusive on overlay edits."""
    enabled = merged.get("enabledMcpjsonServers")
    disabled = merged.get("disabledMcpjsonServers")
    if not isinstance(enabled, list) or not isinstance(disabled, list):
        return
    ov_enabled = overlay.get("enabledMcpjsonServers")
    ov_disabled = overlay.get("disabledMcpjsonServers")
    added_enabled: set[Any] = set()
    if isinstance(ov_enabled, list):
        added_enabled.update(ov_enabled)
    elif isinstance(ov_enabled, dict):
        for field in ("$add", "$replace"):
            if isinstance(ov_enabled.get(field), list):
                added_enabled.update(ov_enabled[field])
    added_disabled: set[Any] = set()
    if isinstance(ov_disabled, list):
        added_disabled.update(ov_disabled)
    elif isinstance(ov_disabled, dict):
        for field in ("$add", "$replace"):
            if isinstance(ov_disabled.get(field), list):
                added_disabled.update(ov_disabled[field])
    if added_enabled:
        merged["disabledMcpjsonServers"] = [s for s in disabled if s not in added_enabled]
    if added_disabled:
        only_disabled = added_disabled - added_enabled
        if only_disabled:
            merged["enabledMcpjsonServers"] = [s for s in enabled if s not in only_disabled]


def _render_framework_config(
    root: Path,
    framework_dir: Path,
    config_name: str,
    *,
    allowed_mcp_servers: set[str] | None = None,
) -> tuple[str, str]:
    template_rel, overlay_rel, dest_rel = _FRAMEWORK_CONFIG_SPECS[config_name]
    template_path = (framework_dir / template_rel).resolve(strict=True)
    if not template_path.is_file() or not template_path.is_relative_to(framework_dir):
        raise KitError(f"Framework config template is missing or invalid: {template_rel}")
    try:
        base = json.loads(template_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KitError(f"Cannot read framework config template {template_rel}: {exc}") from exc
    if not isinstance(base, dict):
        raise KitError(f"Framework config template must be a JSON object: {template_rel}")

    if allowed_mcp_servers is not None:
        if config_name == "mcp" and isinstance(base.get("mcpServers"), dict):
            base = copy.deepcopy(base)
            base["mcpServers"] = {
                name: spec
                for name, spec in base["mcpServers"].items()
                if name in allowed_mcp_servers
            }
        elif config_name == "settings":
            base = copy.deepcopy(base)
            for key in ("enabledMcpjsonServers", "disabledMcpjsonServers"):
                if isinstance(base.get(key), list):
                    base[key] = [s for s in base[key] if s in allowed_mcp_servers]

    overlay_path = _checked_target(root, overlay_rel)
    if overlay_path.is_symlink():
        raise KitError(f"Project config overlay must not be a symlink: {overlay_rel}")
    overlay: dict[str, Any] = {}
    if overlay_path.exists():
        try:
            parsed = json.loads(overlay_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KitError(f"Cannot read project config overlay {overlay_rel}: {exc}") from exc
        if not isinstance(parsed, dict):
            raise KitError(f"Project config overlay must be a JSON object: {overlay_rel}")
        overlay = parsed

    merged = _merge_config_dict(base, overlay, overlay_rel)
    if config_name == "settings":
        _reconcile_settings_mcp_lists(merged, overlay)
    return dest_rel, _json(merged)


def _load_manifest(root: Path, value: str | Path | None) -> dict[str, Any] | None:
    if value is None:
        return None
    path = _manifest_path(root, value)
    try:
        manifest = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise KitError(f"Cannot read attachment manifest: {path.relative_to(root)}") from exc
    allowed = {
        "schema_version",
        "manage_profile",
        "manage_mcp",
        "kit_path",
        "roles",
        "skills",
        "aliases",
        "framework",
        "framework_bundles",
        "framework_exclude",
        "framework_configs",
        "clients",
        "gitignore_generated",
        "gitignore_attached",
    }
    unknown = sorted(set(manifest) - allowed)
    if unknown:
        raise KitError(f"Unknown attachment manifest keys: {', '.join(unknown)}")
    if manifest.get("schema_version") != 1:
        raise KitError("Unsupported attachment manifest schema")
    for key in ("manage_profile", "manage_mcp", "gitignore_generated", "gitignore_attached"):
        if key in manifest and not isinstance(manifest[key], bool):
            raise KitError(f"Attachment manifest {key} must be a boolean")
    manifest["roles"] = _string_list(manifest.get("roles", []), "roles")
    manifest["skills"] = _string_list(manifest.get("skills", []), "skills")
    aliases = manifest.get("aliases", {})
    if not isinstance(aliases, dict) or set(aliases) - {"roles", "skills"}:
        raise KitError("Attachment manifest aliases may contain only roles and skills tables")
    skill_aliases, skill_alias_details = _skill_aliases(aliases.get("skills", {}))
    manifest["skill_alias_details"] = skill_alias_details
    manifest["aliases"] = {
        "roles": _aliases(aliases.get("roles", {}), "roles"),
        "skills": skill_aliases,
    }
    if manifest.get("framework") not in (None, "soc"):
        raise KitError("Unknown framework; supported value is soc")
    if "framework_bundles" in manifest:
        manifest["framework_bundles"] = _string_list(manifest["framework_bundles"], "framework_bundles")
        if not manifest.get("framework"):
            raise KitError("framework_bundles requires a framework")
        if not manifest["framework_bundles"]:
            raise KitError("framework_bundles must not be empty")
    else:
        manifest["framework_bundles"] = None
    manifest["framework_exclude"] = _string_list(manifest.get("framework_exclude", []), "framework_exclude")
    if manifest["framework_exclude"] and not manifest.get("framework"):
        raise KitError("framework_exclude requires a framework")
    manifest["framework_configs"] = _string_list(manifest.get("framework_configs", []), "framework_configs")
    if manifest["framework_configs"]:
        if not manifest.get("framework"):
            raise KitError("framework_configs requires a framework")
        unknown_configs = [item for item in manifest["framework_configs"] if item not in _FRAMEWORK_CONFIG_SPECS]
        if unknown_configs:
            raise KitError(
                f"Unknown framework_configs entries: {', '.join(unknown_configs)}; "
                f"supported: {', '.join(_FRAMEWORK_CONFIG_SPECS)}"
            )
        if "mcp" in manifest["framework_configs"] and manifest.get("manage_mcp", True):
            raise KitError("Cannot combine manage_mcp = true with framework_configs including 'mcp'")
    kit_path = manifest.get("kit_path")
    if kit_path is not None:
        if not isinstance(kit_path, str) or not kit_path:
            raise KitError("Attachment manifest kit_path must be a non-empty project-relative path")
        kit_root = _checked_target(root, kit_path)
        try:
            kit_root = kit_root.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise KitError(f"Vendored kit path does not exist: {kit_path}") from exc
        if not kit_root.is_relative_to(root) or not kit_root.is_dir():
            raise KitError(f"Vendored kit path must be a directory inside the project root: {kit_path}")
        resources = kit_root / "src/claude_kit/resources"
        try:
            resources = resources.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise KitError(f"Vendored kit resources do not exist: {kit_path}") from exc
        if not resources.is_relative_to(kit_root) or not resources.is_dir():
            raise KitError(f"Vendored kit resources escape the kit path: {kit_path}")
        manifest["resource_root"] = resources
    if "clients" in manifest:
        from .clients import normalize_clients

        manifest["clients"] = normalize_clients(_string_list(manifest["clients"], "clients"))
    manifest["path"] = path.relative_to(root).as_posix()
    return manifest


_PROJECT_OWNED_ATTACHMENT_PATHS = frozenset(
    {
        ".claude/project.toml",
        ".claude/kit-attachment.toml",
        ".claude/CLAUDE.md",
        ".claude/settings.json",
        ".mcp.json",
    }
)


_CLAUDE_GITIGNORE_HEADER = "# Generated by claude-kit attach (managed; do not edit).\n"


def _all_disk_items_managed(root: Path, subdir_path: Path, managed_all: set[str]) -> bool:
    """Return True if every existing item under subdir_path belongs to managed_all."""
    if subdir_path.is_symlink():
        return subdir_path.relative_to(root).as_posix() in managed_all
    if not subdir_path.is_dir():
        return True
    for child in subdir_path.iterdir():
        if child.name == "__pycache__" and child.is_dir() and not child.is_symlink():
            continue
        rel = child.relative_to(root).as_posix()
        if rel in managed_all:
            continue
        if child.is_symlink() or not child.is_dir():
            return False
        if not _all_disk_items_managed(root, child, managed_all):
            return False
    return True


def _compact_claude_subdir_patterns(
    root: Path,
    dir_rel: str,
    rels: list[str],
    managed_all: set[str],
    framework_exclude: list[str],
) -> list[str]:
    """Recursively collapse fully kit-managed subdirectories under `.claude/`."""
    prefix = f"{dir_rel}/"
    has_excluded = any(exc == dir_rel or exc.startswith(prefix) for exc in framework_exclude)
    dir_path = root / dir_rel
    if dir_rel not in managed_all and not has_excluded and _all_disk_items_managed(root, dir_path, managed_all):
        return [f"/{dir_rel[len('.claude/'):]}/"]

    patterns: list[str] = []
    child_dirs: dict[str, list[str]] = {}
    for rel in sorted(rels):
        if rel == dir_rel:
            patterns.append(f"/{rel[len('.claude/'):]}")
            continue
        remainder = rel[len(prefix):]
        if "/" not in remainder:
            patterns.append(f"/{rel[len('.claude/'):]}")
        else:
            first_seg = remainder.split("/", 1)[0]
            child_dir = f"{dir_rel}/{first_seg}"
            child_dirs.setdefault(child_dir, []).append(rel)
    for child_dir, child_rels in sorted(child_dirs.items()):
        patterns.extend(
            _compact_claude_subdir_patterns(
                root, child_dir, child_rels, managed_all, framework_exclude
            )
        )
    return patterns


def _collect_attached_gitignore_patterns(
    root: Path,
    managed_paths: set[str],
    prev_managed: set[str],
    framework_exclude: list[str],
    managed_framework_configs: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Build compact gitignore patterns split into (root_patterns, claude_local_patterns).

    Patterns for files under `.claude/` are emitted relative to `.claude/` so they can
    live in a generated, gitignored `.claude/.gitignore` instead of churning the
    project's tracked root `.gitignore` whenever `claude_kit` updates.
    """
    root_patterns: list[str] = []
    claude_patterns: list[str] = []
    by_subdir: dict[str, list[str]] = {}
    fw_configs = managed_framework_configs or set()
    for rel in sorted(managed_paths):
        if rel == ".claude/.gitignore":
            continue
        if rel in fw_configs:
            if rel.startswith(".claude/"):
                claude_patterns.append(f"/{rel[len('.claude/'):]}")
            else:
                root_patterns.append(f"/{rel}")
            continue
        if rel in _PROJECT_OWNED_ATTACHMENT_PATHS:
            continue
        parts = Path(rel).parts
        if len(parts) == 2 and parts[0] == ".claude":
            claude_patterns.append(f"/{parts[1]}")
        elif len(parts) >= 3 and parts[0] == ".claude":
            by_subdir.setdefault(f".claude/{parts[1]}", []).append(rel)
        elif parts and parts[0] != ".claude":
            root_patterns.append(f"/{rel}")
    managed_all = (managed_paths | prev_managed) - {".claude/.gitignore"}
    for subdir, rels in sorted(by_subdir.items()):
        claude_patterns.extend(
            _compact_claude_subdir_patterns(
                root, subdir, rels, managed_all, framework_exclude
            )
        )
    deduped_claude = list(dict.fromkeys(claude_patterns))
    if deduped_claude:
        root_patterns.insert(0, "/.claude/.gitignore")
    return list(dict.fromkeys(root_patterns)), deduped_claude


def attach_project(
    root: Path,
    *,
    dry_run: bool = False,
    manifest: str | Path | None = None,
    force_clients: bool = False,
    manifest_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize attachments; dry-run remains entirely read-only."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise KitError("Project root must be a directory")
    extra_kwargs: dict[str, Any] = {}
    if force_clients:
        extra_kwargs["force_clients"] = True
    if manifest_override is not None:
        extra_kwargs["manifest_override"] = manifest_override
    if dry_run:
        return _attach_project(root, dry_run=True, manifest=manifest, **extra_kwargs)
    lock = root / ".claude-kit-attach.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise KitError("Another attachment or stale .claude-kit-attach.lock exists; inspect it before retrying") from exc
    try:
        return _attach_project(root, manifest=manifest, **extra_kwargs)
    finally:
        owned = os.fstat(descriptor)
        os.close(descriptor)
        try:
            current = lock.lstat()
        except FileNotFoundError:
            current = None
        if (
            current is not None
            and not lock.is_symlink()
            and (current.st_dev, current.st_ino) == (owned.st_dev, owned.st_ino)
        ):
            lock.unlink()


def _attach_project(
    root: Path,
    *,
    dry_run: bool = False,
    manifest: str | Path | None = None,
    force_clients: bool = False,
    manifest_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Link selected kit resources without replacing project-owned configuration.

    All conflicts are checked before writing. Reattachment updates only managed
    links/wrappers whose fingerprints still match. Project-specific files and
    MCP definitions are never force-overwritten.
    """
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise KitError("Project root must be a directory")
    state_relative = ".claude/kit-state.json"
    state_path = _checked_target(root, state_relative)
    if state_path.is_symlink():
        raise KitError("Attachment state must not be a symlink")
    state: dict[str, Any] = {"schema_version": 1, "managed": {}}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KitError("Cannot read attachment state") from exc
        if not isinstance(state, dict) or state.get("schema_version") != 1 or not isinstance(state.get("managed"), dict):
            raise KitError("Unsupported attachment state")

    attachment = manifest_override if manifest_override is not None else _load_manifest(root, manifest)
    resources = (
        attachment["resource_root"].resolve(strict=True)
        if attachment and "resource_root" in attachment
        else resource_root().resolve(strict=True)
    )
    if not resources.is_dir():
        raise KitError(f"Kit resource root does not exist: {resources}")
    role_entries = _catalog_by_id(role_catalog(resources), "role")
    skill_entries = _catalog_by_id(skill_catalog(resources), "skill")
    selected_roles = list(role_entries) if attachment is None else attachment["roles"]
    selected_skills = list(skill_entries) if attachment is None else attachment["skills"]
    role_aliases = {} if attachment is None else attachment["aliases"]["roles"]
    skill_aliases = {} if attachment is None else attachment["aliases"]["skills"]
    # Explicit legacy manifests keep their destination names. Fresh installs
    # advertise only canonical skills; do not introduce a duplicate by default.
    for old, canonical in SKILL_ALIASES.items():
        if canonical in skill_entries and old not in skill_entries:
            if old in selected_skills or old in skill_aliases.values():
                skill_entries[old] = skill_entries[canonical]
    alias_markers = {
        **{
            f".claude/agents/{name}.md": (
                f"<!-- claude-kit role-alias: {resource_id} -->"
            )
            for name, resource_id in role_aliases.items()
        },
        **{
            f".claude/skills/{name}/SKILL.md": (
                f"<!-- claude-kit skill-alias: {resource_id} -->"
            )
            for name, resource_id in skill_aliases.items()
        },
    }
    for resource_id in selected_roles + list(role_aliases.values()):
        if resource_id not in role_entries:
            raise KitError(f"Unknown role in attachment manifest: {resource_id}")
    for resource_id in selected_skills + list(skill_aliases.values()):
        if resource_id not in skill_entries:
            raise KitError(f"Unknown skill in attachment manifest: {resource_id}")

    desired: dict[str, tuple[str, str]] = {}
    inactive_exclusions: list[str] = []
    managed_framework_configs: set[str] = set()

    def add_desired(relative: str, kind: str, value: str) -> None:
        _checked_target(root, relative)
        if relative in desired:
            raise KitError(f"Duplicate attachment target: {relative}")
        candidate = Path(relative.casefold())
        for existing in desired:
            other = Path(existing.casefold())
            if candidate == other or candidate in other.parents or other in candidate.parents:
                raise KitError(
                    f"Overlapping attachment targets: {existing} and {relative}; "
                    "select one owner or exclude the framework paths explicitly"
                )
        desired[relative] = (kind, value)

    if attachment and attachment.get("framework"):
        framework = (resources / "framework" / attachment["framework"]).resolve(strict=True)
        if not framework.is_relative_to(resources):
            raise KitError("Framework escapes kit resources")
        catalog = json.loads((framework / "manifest.json").read_text(encoding="utf-8"))
        if catalog.get("schema_version") != 1:
            raise KitError("Invalid framework manifest")
        bundles_map = catalog.get("bundles")
        selected_bundles = attachment.get("framework_bundles")
        allowed_mcp_servers: set[str] | None = None
        if selected_bundles is not None:
            if not isinstance(bundles_map, dict):
                raise KitError("Framework manifest does not define bundles")
            unknown_bundles = [b for b in selected_bundles if b not in bundles_map]
            if unknown_bundles:
                raise KitError(
                    f"Unknown framework_bundles entries: {', '.join(unknown_bundles)}; "
                    f"supported: {', '.join(sorted(bundles_map))}"
                )
            files = sorted({rel for b in selected_bundles for rel in _string_list(bundles_map[b], f"bundle {b}")})
            bundle_mcp = catalog.get("bundle_mcp_servers")
            if isinstance(bundle_mcp, dict):
                allowed_mcp_servers = {
                    str(srv)
                    for b in selected_bundles
                    for srv in bundle_mcp.get(b, [])
                }
        else:
            files = _string_list(catalog.get("files"), "framework files")
            if len(files) != len(set(files)):
                raise KitError("Invalid framework manifest")
        excluded = set(attachment["framework_exclude"])
        for relative in sorted(excluded - set(files)):
            # Consumer-owned files may stay excluded across dependency versions
            # which do not ship them. Preserve that ownership declaration.
            if not relative.startswith(".claude/") or ".." in Path(relative).parts:
                raise KitError(f"Invalid framework exclusion: {relative}")
            local = _checked_target(root, relative)
            if not local.is_file() or local.is_symlink():
                raise KitError(f"Unknown framework exclusion: {relative}")
            inactive_exclusions.append(relative)
        for relative in files:
            if not relative.startswith(".claude/") or Path(relative).is_absolute() or ".." in Path(relative).parts:
                raise KitError("Invalid framework attachment path")
            if relative in excluded:
                continue
            source = (framework / relative).resolve(strict=True)
            if not source.is_file() or not source.is_relative_to(framework):
                raise KitError("Framework file escapes resources or is missing")
            destination = _checked_target(root, relative)
            try:
                link_target = os.path.relpath(source, destination.parent)
            except ValueError:
                # Match catalog attachment behavior for Windows cross-drive installs.
                link_target = str(source)
            add_desired(relative, "link", link_target)
        for config_name in attachment.get("framework_configs", []):
            dest_rel, rendered_json = _render_framework_config(
                root, framework, config_name, allowed_mcp_servers=allowed_mcp_servers
            )
            dest_path = _checked_target(root, dest_rel)
            if dest_path.is_symlink():
                raise KitError(f"Framework config target must not be a symlink: {dest_rel}")
            add_desired(dest_rel, "text", rendered_json)
            managed_framework_configs.add(dest_rel)

    skill_targets = [(item, item) for item in selected_skills] + list(skill_aliases.items())
    for old, canonical in SKILL_ALIASES.items():
        if old in selected_skills and canonical in skill_entries:
            canonical_prefix = f".claude/skills/{canonical}"
            if canonical in selected_skills or any(
                path == canonical_prefix or path.startswith(canonical_prefix + "/")
                for path in desired
            ):
                raise KitError(
                    f"Duplicate skill selection: {old} resolves to {canonical}; "
                    "select only the canonical skill or its framework owner"
                )
    _reject_duplicate_targets(
        [name for name, _ in skill_targets], ".claude/skills"
    )
    for name, resource_id in skill_targets:
        entry = skill_entries[resource_id]
        alias_details = attachment["skill_alias_details"].get(name, {}) if attachment else {}
        source = (resources / entry["path"]).parent.resolve(strict=True)
        skills_root = (resources / "skills").resolve(strict=True)
        if not source.is_dir() or not source.is_relative_to(skills_root):
            raise KitError(f"Skill escapes kit resources: {entry['id']}")
        _validate_resource_tree(source, skills_root, f"Skill {entry['id']}")
        if name == resource_id and not alias_details:
            relative = f".claude/skills/{name}"
            destination = _checked_target(root, relative)
            try:
                link_target = os.path.relpath(source, destination.parent)
            except ValueError:
                # Windows installations and projects may live on different drives.
                link_target = str(source)
            add_desired(relative, "link", link_target)
            continue
        relative = f".claude/skills/{name}/SKILL.md"
        alias_directory = _checked_target(root, f".claude/skills/{name}")
        if alias_directory.exists() and not alias_directory.is_symlink():
            if not alias_directory.is_dir():
                raise KitError(
                    "Existing project path conflicts with kit attachment: "
                    f".claude/skills/{name}"
                )
            entries = list(alias_directory.iterdir())
            if any(entry.name != "SKILL.md" for entry in entries):
                raise KitError(
                    "Existing project directory conflicts with kit attachment: "
                    f".claude/skills/{name}"
                )
        source_reference = (
            source.relative_to(root).as_posix()
            if source.is_relative_to(root)
            else source.as_posix()
        )
        description = alias_details.get("description") or entry.get("description") or (
            f"Apply the {resource_id} reusable skill under the {name} compatibility name."
        )
        scope = alias_details.get("scope")
        scope_text = (
            f"\nTask scope: {scope}\n"
            "This narrows task selection; it grants no additional permissions and "
            "does not override project execution gates or the source skill's safety rules.\n"
            if scope else ""
        )
        body = f'''---
name: {json.dumps(name)}
description: {json.dumps(description)}
---

{alias_markers[relative]}
{scope_text}
Read `{source_reference}/SKILL.md` and follow that skill's instructions.
Resolve any relative support-file references from `{source_reference}`.
'''
        add_desired(relative, "text", body)

    role_targets = [(f"kit-{item}", item) for item in selected_roles] + list(role_aliases.items())
    _reject_duplicate_targets(
        [name for name, _ in role_targets], ".claude/agents"
    )
    for name, resource_id in role_targets:
        entry = role_entries[resource_id]
        source = (resources / entry["path"]).resolve(strict=True)
        if not source.is_file() or not source.is_relative_to(resources / "roles"):
            raise KitError(f"Role escapes kit resources: {entry['id']}")
        relative = f".claude/agents/{name}.md"
        description = entry.get("summary") or f"Apply the {entry['id']} RTL/DV role to a project task."
        tools_line = "tools: Read, Glob, Grep\n" if entry["id"] in {"reviewer", "evidence-reviewer"} else ""
        source_reference = source.relative_to(root).as_posix() if source.is_relative_to(root) else source.as_posix()
        body = f'''---
name: {json.dumps(name)}
description: {json.dumps(description)}
{tools_line}\
---

{alias_markers.get(relative, "")}
Read `{source_reference}` for this role's process and completion criteria.
Read the project's CLAUDE.md and discovered project profile for scope,
permissions, tool routing and target/test facts. Shared kit resources are
read-only; keep project-specific changes in the project. Use registered MCP
tools for configured checks and report missing prerequisites as unverified.
'''
        add_desired(relative, "text", body)

    manage_profile = attachment is None or attachment.get("manage_profile", True)
    manage_mcp = attachment is None or attachment.get("manage_mcp", True)
    profile_path = discover_profile(root)
    if profile_path is None and manage_profile:
        profile_path = root / ".claude/project.toml"
        add_desired(".claude/project.toml", "text", _profile(root.name))
    profile_relative = profile_path.relative_to(root).as_posix() if profile_path else None

    merge_originals: dict[str, bytes | None] = {}
    if manage_mcp:
        if profile_relative is None:
            raise KitError("MCP management requires an existing or managed project profile")
        config_path = _checked_target(root, ".mcp.json")
        if config_path.is_symlink():
            raise KitError("MCP configuration must not be a symlink")
        try:
            original_config = config_path.read_bytes() if config_path.exists() else None
            merge_originals[".mcp.json"] = original_config
            config = json.loads(original_config.decode("utf-8")) if original_config is not None else {}
        except (OSError, ValueError) as exc:
            raise KitError("Cannot read project MCP configuration") from exc
        if not isinstance(config, dict) or not isinstance(config.get("mcpServers", {}), dict):
            raise KitError("Project MCP configuration must contain an mcpServers object")
        servers = config.setdefault("mcpServers", {})
        if attachment is not None and "resource_root" in attachment:
            kit_root = attachment["resource_root"].parents[2]
            launcher = kit_root / "bin/claude-kit"
            try:
                resolved_launcher = launcher.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise KitError("Vendored MCP management requires bin/claude-kit") from exc
            if not resolved_launcher.is_file() or not resolved_launcher.is_relative_to(kit_root):
                raise KitError("Vendored MCP launcher escapes the kit path")
            expected_server = {
                "type": "stdio",
                "command": launcher.relative_to(root).as_posix(),
                "args": ["mcp", "serve", "--profile", profile_relative],
            }
            compatible_servers = (expected_server,)
        else:
            expected_server = {
                "type": "stdio",
                "command": "claude-kit",
                "args": ["mcp", "serve", "--profile", profile_relative],
            }
            legacy_server = {
                "type": "stdio",
                "command": "claude-kit",
                "args": [
                    "mcp",
                    "serve",
                    "--project-root",
                    ".",
                    "--profile",
                    profile_relative,
                ],
            }
            compatible_servers = (expected_server, legacy_server)
        existing_server = servers.get("claude-kit")
        if existing_server is not None and existing_server not in compatible_servers:
            raise KitError("Existing claude-kit MCP definition differs; review and migrate that entry explicitly")
        if existing_server is None:
            servers["claude-kit"] = expected_server
            add_desired(".mcp.json", "merge", _json(config))

    want_gitignore = bool(
        attachment
        and (attachment.get("gitignore_generated", False) or attachment.get("gitignore_attached", False))
    )
    want_gitignore_attached = bool(attachment and attachment.get("gitignore_attached", False))
    attached_managed_keys = {
        rel
        for rel, (kind, _) in desired.items()
        if kind != "merge" and rel != ".claude/project.toml"
    }
    root_attached_ignore_patterns, claude_attached_ignore_patterns = (
        _collect_attached_gitignore_patterns(
            root,
            attached_managed_keys,
            set(state["managed"]),
            attachment.get("framework_exclude", []) if attachment else [],
            managed_framework_configs=managed_framework_configs,
        )
        if want_gitignore_attached
        else ([], [])
    )
    if claude_attached_ignore_patterns:
        claude_gi_content = (
            _CLAUDE_GITIGNORE_HEADER
            + "\n".join(claude_attached_ignore_patterns)
            + "\n"
        )
        add_desired(".claude/.gitignore", "text", claude_gi_content)
    if want_gitignore and not (attachment and "clients" in attachment):
        from .clients import render_managed_gitignore

        gi_path = _checked_target(root, ".gitignore")
        if gi_path.is_symlink():
            raise KitError(".gitignore must not be a symlink")
        orig_gi = gi_path.read_bytes() if gi_path.exists() else None
        merge_originals[".gitignore"] = orig_gi
        existing_gi = orig_gi.decode("utf-8") if orig_gi is not None else None
        gi_patterns = ["/.claude/kit-state.json", *root_attached_ignore_patterns]
        add_desired(".gitignore", "merge", render_managed_gitignore(existing_gi, gi_patterns))

    changes: dict[str, tuple[str, str]] = {}
    managed: dict[str, str] = {}
    before: dict[str, str | None] = {}
    for relative, (kind, value) in desired.items():
        path = _checked_target(root, relative)
        current = _fingerprint(path)
        if kind == "merge":
            orig_bytes = merge_originals.get(relative)
            parsed_fingerprint = "sha256:" + hashlib.sha256(orig_bytes).hexdigest() if orig_bytes is not None else None
            if current != parsed_fingerprint:
                raise KitError(f"{relative} changed during attachment planning")
        expected = _link_fingerprint(value) if kind == "link" else "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()
        if current != expected:
            marker = alias_markers.get(relative)
            marker_matches = False
            if marker is not None and path.is_file() and not path.is_symlink():
                try:
                    marker_matches = marker in path.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    marker_matches = False
            can_refresh = (
                kind != "merge"
                and state["managed"].get(relative) == current
                and current is not None
                and (marker is None or marker_matches)
            )
            if current is not None and kind != "merge" and not can_refresh:
                raise KitError(f"Existing project file conflicts with kit attachment: {relative}")
            changes[relative] = (kind, value)
            before[relative] = current
        if kind != "merge" and relative != ".claude/project.toml":
            managed[relative] = expected
    retired = sorted(set(state["managed"]) - set(managed))
    # Retain ownership evidence for retired resources until an explicit migration.
    managed.update({name: state["managed"][name] for name in retired})
    state_content = _json({"schema_version": 1, "managed": managed})
    if not state_path.exists() or state_path.read_text(encoding="utf-8") != state_content:
        changes[state_relative] = ("text", state_content)
        before[state_relative] = _fingerprint(state_path)
    result = {
        "status": "planned" if dry_run else "passed",
        "project_root": str(root),
        "profile": profile_relative,
        "manifest": attachment["path"] if attachment else None,
        "changed": sorted(changes),
        "skills": selected_skills,
        "roles": selected_roles,
        "retired_managed_paths": retired,
        "inactive_framework_exclusions": inactive_exclusions,
        "functional_validation": "not_run",
    }
    if dry_run:
        if attachment and "clients" in attachment:
            from .clients import sync_project_clients

            result["clients_sync"] = sync_project_clients(
                root,
                clients=attachment["clients"],
                force=force_clients,
                dry_run=True,
                manage_gitignore=want_gitignore,
                extra_gitignore_patterns=root_attached_ignore_patterns,
            )
        return result

    backups: list[tuple[Path, tuple[Any, ...] | None]] = []
    created_dirs: list[Path] = []
    try:
        for relative, (kind, value) in changes.items():
            path = _checked_target(root, relative)
            if _fingerprint(path) != before[relative]:
                raise OSError(f"Project changed during attachment: {relative}")
            missing = []
            parent = path.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for parent in reversed(missing):
                parent.mkdir()
                created_dirs.append(parent)
            previous = (
                ("link", os.readlink(path))
                if path.is_symlink()
                else (("bytes", path.read_bytes(), path.stat().st_mode & 0o7777) if path.exists() else None)
            )
            fd, temporary = tempfile.mkstemp(prefix=".kit-", dir=path.parent)
            os.close(fd)
            tmp = Path(temporary)
            try:
                if kind == "link":
                    tmp.unlink()
                    tmp.symlink_to(value, target_is_directory=(path.parent / value).is_dir())
                else:
                    tmp.write_text(value, encoding="utf-8", newline="\n")
                    if path.is_file() and not path.is_symlink():
                        tmp.chmod(path.stat().st_mode & 0o7777)
                    elif os.name != "nt":
                        tmp.chmod(0o644)
                if _fingerprint(path) != before[relative]:
                    raise OSError(f"Project changed during attachment: {relative}")
                # Windows cannot replace an existing directory symlink with
                # another symlink using os.replace. Back up that exact link
                # before unlinking it; never unlink the directory it targets.
                unlinked = os.name == "nt" and path.is_symlink()
                if unlinked:
                    path.unlink()
                    backups.append((path, previous))
                os.replace(tmp, path)
                if not unlinked:
                    backups.append((path, previous))
            finally:
                if tmp.exists() or tmp.is_symlink():
                    tmp.unlink()
    except BaseException as exc:
        try:
            for path, previous in reversed(backups):
                if path.exists() or path.is_symlink():
                    path.unlink()
                if previous is not None:
                    if previous[0] == "link":
                        path.symlink_to(previous[1], target_is_directory=(path.parent / previous[1]).is_dir())
                    else:
                        path.write_bytes(previous[1])
                        path.chmod(previous[2])
            for directory in reversed(created_dirs):
                directory.rmdir()
        except OSError as rollback_exc:
            raise KitError(f"Attachment failed and rollback was incomplete: {rollback_exc}") from exc
        if isinstance(exc, OSError):
            raise KitError(f"Attachment failed and was rolled back: {exc}") from exc
        raise
    if attachment and "clients" in attachment:
        from .clients import sync_project_clients

        result["clients_sync"] = sync_project_clients(
            root,
            clients=attachment["clients"],
            force=force_clients,
            manage_gitignore=want_gitignore,
            extra_gitignore_patterns=root_attached_ignore_patterns,
        )
    return result


def _parse_selector_list(
    value: str | list[str] | tuple[str, ...] | None,
    *,
    all_ids: list[str],
    default_ids: list[str],
    valid_ids: set[str],
    kind: str,
) -> list[str]:
    if value is None:
        return list(default_ids)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped == "none":
            return []
        if stripped == "all":
            return list(all_ids)
        items = [part.strip() for part in stripped.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in value if str(part).strip()]
    deduped = list(dict.fromkeys(items))
    unknown = [item for item in deduped if item not in valid_ids]
    if unknown:
        raise KitError(f"Unknown {kind} in bootstrap selection: {', '.join(unknown)}")
    return deduped


def _render_bootstrap_manifest(
    *,
    kit_path: str | None,
    framework: str | None,
    framework_bundles: list[str] | None,
    framework_configs: list[str],
    roles: list[str],
    skills: list[str],
    clients: list[str],
    gitignore: bool,
) -> str:
    manage_mcp = "mcp" not in framework_configs
    lines = [
        "schema_version = 1",
        "manage_profile = true",
        f"manage_mcp = {'true' if manage_mcp else 'false'}",
    ]
    if kit_path is not None:
        lines.append(f"kit_path = {json.dumps(kit_path)}")
    if framework is not None:
        lines.append(f"framework = {json.dumps(framework)}")
    if framework_bundles:
        lines.append(f"framework_bundles = {json.dumps(framework_bundles)}")
    if framework_configs:
        lines.append(f"framework_configs = {json.dumps(framework_configs)}")
    lines.append(f"roles = {json.dumps(roles)}")
    lines.append(f"skills = {json.dumps(skills)}")
    lines.append(f"clients = {json.dumps(clients)}")
    lines.append(f"gitignore_generated = {'true' if gitignore else 'false'}")
    lines.append(f"gitignore_attached = {'true' if gitignore else 'false'}")
    return "\n".join(lines) + "\n"


def bootstrap_project(
    root: Path,
    *,
    kit_path: str | None = None,
    framework: str | None = None,
    framework_bundles: str | list[str] | None = None,
    clients: list[str] | tuple[str, ...] | str | None = None,
    skills: str | list[str] | None = None,
    roles: str | list[str] | None = None,
    gitignore: bool = True,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Onboard a project with a minimal declarative manifest and auto-ignored projections."""
    from .clients import normalize_clients

    root = root.resolve(strict=True)
    if not root.is_dir():
        raise KitError("Project root must be a directory")
    if framework not in (None, "soc"):
        raise KitError("Unknown framework; supported value is soc")

    selected_clients = normalize_clients(clients)
    vendored_resources: Path | None = None
    if kit_path is not None:
        if not isinstance(kit_path, str) or not kit_path:
            raise KitError("Bootstrap kit_path must be a non-empty project-relative path")
        kit_root = _checked_target(root, kit_path)
        try:
            kit_root = kit_root.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise KitError(f"Vendored kit path does not exist: {kit_path}") from exc
        if not kit_root.is_relative_to(root) or not kit_root.is_dir():
            raise KitError(f"Vendored kit path must be a directory inside the project root: {kit_path}")
        resources = kit_root / "src/claude_kit/resources"
        try:
            resources = resources.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise KitError(f"Vendored kit resources do not exist: {kit_path}") from exc
        if not resources.is_relative_to(kit_root) or not resources.is_dir():
            raise KitError(f"Vendored kit resources escape the kit path: {kit_path}")
        vendored_resources = resources
    else:
        resources = resource_root().resolve(strict=True)

    role_entries = _catalog_by_id(role_catalog(resources), "role")
    skill_entries = _catalog_by_id(skill_catalog(resources), "skill")
    all_roles = sorted(role_entries)
    all_skills = sorted(skill_entries)
    default_roles = [] if framework else all_roles
    default_skills = [] if framework else all_skills

    selected_roles = _parse_selector_list(
        roles, all_ids=all_roles, default_ids=default_roles, valid_ids=set(role_entries), kind="role"
    )
    selected_skills = _parse_selector_list(
        skills, all_ids=all_skills, default_ids=default_skills, valid_ids=set(skill_entries), kind="skill"
    )

    manifest_relative = ".claude/kit-attachment.toml"
    manifest_path = _checked_target(root, manifest_relative)
    if manifest_path.is_symlink():
        raise KitError(f"Attachment manifest must not be a symlink: {manifest_relative}")
    if manifest_path.exists() and not force:
        raise KitError(
            f"Attachment manifest already exists (pass --force to overwrite): {manifest_relative}"
        )

    selected_bundles: list[str] | None = None
    if framework_bundles is not None:
        if not framework:
            raise KitError("framework_bundles requires a framework")
        if isinstance(framework_bundles, str):
            selected_bundles = [p.strip() for p in framework_bundles.split(",") if p.strip()]
        else:
            selected_bundles = [str(p).strip() for p in framework_bundles if str(p).strip()]
        selected_bundles = list(dict.fromkeys(selected_bundles))
        if not selected_bundles:
            raise KitError("framework_bundles must not be empty")

    framework_configs = list(_FRAMEWORK_CONFIG_SPECS) if framework == "soc" else []
    manifest_text = _render_bootstrap_manifest(
        kit_path=kit_path,
        framework=framework,
        framework_bundles=selected_bundles,
        framework_configs=framework_configs,
        roles=selected_roles,
        skills=selected_skills,
        clients=selected_clients,
        gitignore=gitignore,
    )

    if dry_run:
        manifest_override: dict[str, Any] = {
            "schema_version": 1,
            "manage_profile": True,
            "manage_mcp": "mcp" not in framework_configs,
            "roles": selected_roles,
            "skills": selected_skills,
            "aliases": {"roles": {}, "skills": {}},
            "skill_alias_details": {},
            "framework": framework,
            "framework_bundles": selected_bundles,
            "framework_exclude": [],
            "framework_configs": framework_configs,
            "clients": selected_clients,
            "gitignore_generated": gitignore,
            "gitignore_attached": gitignore,
            "path": manifest_relative,
        }
        if kit_path is not None:
            manifest_override["kit_path"] = kit_path
            manifest_override["resource_root"] = vendored_resources
        attach_res = attach_project(
            root, dry_run=True, force_clients=force, manifest_override=manifest_override
        )
    else:
        prev_exists = manifest_path.exists()
        prev_bytes = manifest_path.read_bytes() if prev_exists else None
        prev_mode = (manifest_path.stat().st_mode & 0o7777) if prev_exists else None
        claude_dir_existed = manifest_path.parent.exists()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".kit-manifest-", dir=manifest_path.parent)
        os.close(fd)
        tmp = Path(temporary)
        try:
            tmp.write_text(manifest_text, encoding="utf-8", newline="\n")
            if prev_mode is not None:
                tmp.chmod(prev_mode)
            elif os.name != "nt":
                tmp.chmod(0o644)
            os.replace(tmp, manifest_path)
        finally:
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink()

        try:
            attach_res = attach_project(
                root, manifest=manifest_relative, force_clients=force
            )
        except BaseException:
            if prev_exists and prev_bytes is not None:
                manifest_path.write_bytes(prev_bytes)
                if prev_mode is not None:
                    manifest_path.chmod(prev_mode)
            else:
                if manifest_path.exists():
                    manifest_path.unlink()
                if not claude_dir_existed:
                    try:
                        manifest_path.parent.rmdir()
                    except OSError:
                        pass
            raise

    candidate_committed = [
        manifest_relative,
        attach_res.get("profile") or ".claude/project.toml",
    ]
    if not (gitignore and "mcp" in framework_configs):
        candidate_committed.append(".mcp.json")
    if gitignore:
        candidate_committed.append(".gitignore")
    planned_or_changed = set(attach_res.get("changed", []))
    clients_changed = set((attach_res.get("clients_sync") or {}).get("changed", []))
    all_planned = planned_or_changed | clients_changed | {manifest_relative}
    committed_files = sorted(
        {
            p
            for p in candidate_committed
            if p and ((root / p).exists() or p in all_planned)
        }
    )

    return {
        "status": "planned" if dry_run else "passed",
        "project_root": str(root),
        "manifest": manifest_relative,
        "mode": "vendored" if kit_path is not None else "shared",
        "clients": selected_clients,
        "gitignore_generated": gitignore,
        "gitignore_attached": gitignore,
        "committed_files": committed_files,
        "attach": attach_res,
    }
