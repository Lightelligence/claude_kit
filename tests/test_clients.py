from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from claude_kit.cli import main as cli_main
from claude_kit.clients import (
    convert_agent_to_antigravity,
    convert_agent_to_opencode,
    normalize_clients,
    parse_yaml_frontmatter,
    project_clients_status,
    GITIGNORE_END_MARKER,
    GITIGNORE_START_MARKER,
    render_antigravity_mcp_dict,
    render_managed_gitignore,
    render_opencode_mcp_dict,
    sync_project_clients,
    sync_user_clients,
)
from claude_kit.core import KitError
from claude_kit.deployment import attach_project


class ClientConversionTests(unittest.TestCase):
    def test_mcp_renderers_handle_stdio_wrappers_http_sse_and_disabled(self):
        servers = {
            "atlassian-dc": {
                "type": "stdio",
                "command": "sh",
                "args": [".claude/scripts/atlassian_mcp.sh"],
                "disabled": False,
            },
            "silicon-crew:crg-gen": {
                "type": "stdio",
                "command": "sh",
                "args": [
                    "-c",
                    'repo_root=$(git rev-parse --show-toplevel) || exit; exec "$repo_root/.claude/scripts/run_mcp_python.sh" "$repo_root/$1"',
                    "mcp-launcher",
                    ".claude/skills/crg-gen/mcp_server.py",
                ],
                "disabled": True,
            },
            "drawio": {
                "type": "http",
                "url": "https://mcp.draw.io/mcp",
                "headers": {"Authorization": "Bearer ${DRAWIO_TOKEN}"},
                "disabled": False,
            },
            "legacy-sse": {
                "type": "sse",
                "url": "https://legacy.example.invalid/sse",
                "disabled": False,
            },
            "xverif": {
                "type": "stdio",
                "command": "sh",
                "args": [".claude/scripts/xverif_mcp.sh"],
                "env": {"XVERIF_MCP_BACKEND": "fsdb"},
                "disabled": False,
            },
        }

        agy_diag: list[str] = []
        agy = render_antigravity_mcp_dict(servers, project_scoped=True, diagnostics=agy_diag)["mcpServers"]
        self.assertNotIn("legacy-sse", agy)
        self.assertTrue(any("legacy SSE" in d for d in agy_diag))
        self.assertEqual(agy["atlassian-dc"]["command"], "sh")
        self.assertEqual(agy["atlassian-dc"]["args"][0], "-c")
        self.assertIn("git rev-parse --show-toplevel", agy["atlassian-dc"]["args"][1])
        self.assertEqual(agy["atlassian-dc"]["args"][3], ".claude/scripts/atlassian_mcp.sh")
        self.assertTrue(agy["crg-gen"]["disabled"])
        self.assertNotIn("silicon-crew:crg-gen", agy)
        self.assertNotIn("silicon-crew-crg-gen", agy)
        self.assertEqual(agy["drawio"]["url"], "https://mcp.draw.io/mcp")
        self.assertEqual(agy["xverif"]["env"], {"XVERIF_MCP_BACKEND": "fsdb"})
        self.assertNotIn("type", agy["atlassian-dc"])
        self.assertIn('export PROJ_DIR="$repo_root";', agy["crg-gen"]["args"][1])

        oc = render_opencode_mcp_dict(servers, project_scoped=True)
        self.assertIn("silicon-crew-crg-gen", oc)
        self.assertNotIn("silicon-crew:crg-gen", oc)
        self.assertFalse(oc["silicon-crew-crg-gen"]["enabled"])
        self.assertIn('export PROJ_DIR="$repo_root";', oc["silicon-crew-crg-gen"]["command"][2])
        self.assertEqual(oc["drawio"]["type"], "remote")
        self.assertEqual(oc["xverif"]["environment"], {"XVERIF_MCP_BACKEND": "fsdb"})

        self.assertEqual(normalize_clients(None), ["claude", "opencode", "agy"])
        with self.assertRaisesRegex(KitError, "Unsupported client"):
            normalize_clients("codex")

    def test_opencode_and_antigravity_name_collision_raises(self):
        servers = {
            "a:b": {"command": "tool1"},
            "a-b": {"command": "tool2"},
        }
        with self.assertRaisesRegex(KitError, "collision"):
            render_opencode_mcp_dict(servers, project_scoped=True)
        with self.assertRaisesRegex(KitError, "collision"):
            render_antigravity_mcp_dict(servers, project_scoped=True)
        with self.assertRaisesRegex(KitError, "collision"):
            render_antigravity_mcp_dict(
                {
                    "silicon-crew:crg-gen": {"command": "tool1"},
                    "crg-gen": {"command": "tool2"},
                },
                project_scoped=True,
            )

    def test_agent_converters_support_yaml_block_and_inline_tools(self):
        with tempfile.TemporaryDirectory() as td:
            agent_file = Path(td) / "soc-reviewer.md"
            agent_file.write_text(
                "---\n"
                "name: soc-reviewer\n"
                "description: >-\n"
                "  Independently audit SoC evidence\n"
                "  without modifying files.\n"
                "model: sonnet\n"
                "color: blue\n"
                "tools:\n"
                "  - Read\n"
                "  - mcp__soc-lsp__*\n"
                "  - mcp__claude-kit__*\n"
                "  - Skill\n"
                "  - Bash\n"
                "  - Glob\n"
                "  - Grep\n"
                "  - UnknownCustomTool\n"
                "---\n\n"
                "# SoC Reviewer\n\nAudit carefully.\n",
                encoding="utf-8",
            )
            diag: list[str] = []
            agy_text = convert_agent_to_antigravity(agent_file, diag)
            meta, body = parse_yaml_frontmatter(agy_text)
            self.assertEqual(meta["name"], "soc-reviewer")
            self.assertEqual(meta["subagent"], "true")
            self.assertEqual(meta["mainAgent"], "false")
            self.assertEqual(meta["tools"], ["read_file", "call_mcp_tool", "run_command", "manage_task"])
            self.assertNotIn("model", meta)
            self.assertNotIn("color", meta)
            self.assertEqual(len(diag), 1)
            self.assertIn("UnknownCustomTool", diag[0])
            self.assertNotIn("mcp__", diag[0])
            self.assertNotIn("Skill", diag[0])
            self.assertIn("# SoC Reviewer", body)

            oc_text = convert_agent_to_opencode(agent_file)
            oc_meta, oc_body = parse_yaml_frontmatter(oc_text)
            self.assertEqual(oc_meta["mode"], "subagent")
            self.assertIn("Independently audit SoC evidence", oc_meta["description"])
            self.assertIn("# SoC Reviewer", oc_body)


class ProjectClientsSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = (Path(self.temp.name) / "proj").resolve()
        self.root.mkdir()
        (self.root / ".claude/skills/my-skill").mkdir(parents=True)
        (self.root / ".claude/skills/my-skill/SKILL.md").write_text(
            "---\nname: my-skill\ndescription: Test skill\n---\n\nDo work.\n",
            encoding="utf-8",
        )
        (self.root / ".claude/skills/disabled-skill").mkdir(parents=True)
        (self.root / ".claude/skills/disabled-skill/SKILL.md").write_text(
            "---\nname: disabled-skill\ndescription: Off skill\n---\n\nHidden.\n",
            encoding="utf-8",
        )
        (self.root / ".claude/agents").mkdir(parents=True)
        (self.root / ".claude/agents/soc-test.md").write_text(
            "---\nname: soc-test\ndescription: Test agent\ntools: Read, Edit, Bash\n---\n\n# Agent\n",
            encoding="utf-8",
        )
        (self.root / ".mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "claude-kit": {"type": "stdio", "command": "sh", "args": [".claude/kit-mcp.sh"]},
                        "silicon-crew:yml2reg": {
                            "type": "stdio",
                            "command": "sh",
                            "args": [".claude/skills/yml2reg/mcp_server.py"],
                        },
                    }
                }
            ),
            encoding="utf-8",
        )
        (self.root / ".claude/settings.json").write_text(
            json.dumps(
                {
                    "disabledMcpjsonServers": ["silicon-crew:yml2reg"],
                    "skillOverrides": {"disabled-skill": "off"},
                }
            ),
            encoding="utf-8",
        )
        (self.root / "CLAUDE.md").write_text("# Project\n", encoding="utf-8")

    def test_sync_check_idempotence_and_retired_skill_cleanup(self):
        dry = sync_project_clients(self.root, dry_run=True)
        self.assertEqual(dry["status"], "planned")
        self.assertFalse((self.root / ".opencode").exists())

        res = sync_project_clients(self.root)
        self.assertEqual(res["status"], "passed")
        self.assertTrue((self.root / "AGENTS.md").is_file())
        skill_link = self.root / ".agents/skills/my-skill"
        self.assertTrue(skill_link.is_symlink())
        self.assertTrue((skill_link / "SKILL.md").is_file())

        plugin_dir = self.root / ".agents/plugins/kit"
        self.assertTrue((plugin_dir / "plugin.json").is_file())
        self.assertFalse((plugin_dir / "rules/AGENTS.md").exists())
        self.assertTrue((plugin_dir / "agents/soc-test.md").is_file())
        self.assertFalse((self.root / ".agents/skills/disabled-skill").exists())
        agy_mcp = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertTrue(agy_mcp["mcpServers"]["yml2reg"]["disabled"])
        self.assertNotIn("disabled", agy_mcp["mcpServers"]["claude-kit"])

        oc = json.loads((self.root / ".opencode/opencode.json").read_text(encoding="utf-8"))
        self.assertTrue(oc["mcp"]["claude-kit"]["enabled"])
        self.assertFalse(oc["mcp"]["silicon-crew-yml2reg"]["enabled"])
        self.assertTrue((self.root / ".opencode/agents/soc-test.md").is_file())
        self.assertFalse((self.root / ".codex").exists())

        # Check passes with exit 0
        self.assertEqual(cli_main(["clients", "sync", "--project-root", str(self.root), "--check"]), 0)
        status = project_clients_status(self.root)
        self.assertEqual(status["sync_status"], "passed")

        # Drift detection
        (plugin_dir / "plugin.json").write_text("{\"drifted\": true}\n", encoding="utf-8")
        self.assertEqual(cli_main(["clients", "sync", "--project-root", str(self.root), "--check"]), 2)
        with self.assertRaisesRegex(KitError, "--force"):
            sync_project_clients(self.root)

        # Re-sync with force=True repairs drift and cleans up retired skills
        (self.root / ".claude/skills/my-skill/SKILL.md").unlink()
        (self.root / ".claude/skills/my-skill").rmdir()
        res2 = sync_project_clients(self.root, force=True)
        self.assertIn(".agents/skills/my-skill", res2["retired"])
        self.assertFalse((self.root / ".agents/skills/my-skill").exists())

    def test_preserves_unmanaged_agents_md_and_adopts_opencode_with_force(self):
        (self.root / "AGENTS.md").write_text("# Custom Project AGENTS\n", encoding="utf-8")
        (self.root / ".opencode").mkdir()
        (self.root / ".opencode/opencode.json").write_text(
            json.dumps({"provider": {"anthropic": {}}, "mcp": {"old": {"type": "local", "command": ["x"]}}}),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(KitError, "--force"):
            sync_project_clients(self.root)

        res = sync_project_clients(self.root, force=True)
        self.assertEqual(res["preserved_existing"], ["AGENTS.md"])
        self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), "# Custom Project AGENTS\n")
        oc = json.loads((self.root / ".opencode/opencode.json").read_text(encoding="utf-8"))
        self.assertEqual(oc["provider"], {"anthropic": {}})
        self.assertIn("claude-kit", oc["mcp"])

    def test_profile_selection_marks_only_profile_servers_enabled(self):
        (self.root / ".claude/mcp-catalog.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "claude-kit": {"command": "sh", "args": [".claude/kit-mcp.sh"]},
                        "xverif": {"command": "sh", "args": [".claude/scripts/xverif_mcp.sh"]},
                    }
                }
            ),
            encoding="utf-8",
        )
        (self.root / ".claude/tool-profiles.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "mcp_config": ".claude/mcp-catalog.json",
                    "profiles": {
                        "debug": {"description": "debug", "servers": ["xverif"]},
                    },
                }
            ),
            encoding="utf-8",
        )
        sync_project_clients(self.root, profile_name="debug")
        oc = json.loads((self.root / ".opencode/opencode.json").read_text(encoding="utf-8"))
        self.assertFalse(oc["mcp"]["claude-kit"]["enabled"])
        self.assertTrue(oc["mcp"]["xverif"]["enabled"])

    def test_attach_manifest_with_clients_runs_projection(self):
        manifest = self.root / ".claude/kit-attachment.toml"
        manifest.write_text(
            'schema_version = 1\nmanage_profile = false\nmanage_mcp = false\n'
            'roles = ["reviewer"]\nskills = ["rtl-design"]\n'
            'clients = ["claude", "opencode", "agy"]\n',
            encoding="utf-8",
        )
        res = attach_project(self.root, manifest=manifest)
        self.assertIn("clients_sync", res)
        self.assertEqual(res["clients_sync"]["status"], "passed")
        self.assertTrue((self.root / ".agents/skills/rtl-design").is_symlink())
        self.assertTrue((self.root / ".agents/plugins/kit/agents/kit-reviewer.md").is_file())

    def test_managed_gitignore_creation_idempotence_and_custom_preservation(self):
        # Fresh render + idempotent update + surrounding content preserved + removal on empty
        rendered = render_managed_gitignore("# base ignore\n*.log\n", ["/.agents/", "/.agents/", "/.codex/config.toml"])
        self.assertIn("# base ignore\n*.log\n\n" + GITIGNORE_START_MARKER, rendered)
        replaced = render_managed_gitignore(rendered + "\n# keep tail\nbuild/\n", ["/.agents/"])
        self.assertIn("# base ignore", replaced)
        self.assertIn("# keep tail\nbuild/", replaced)
        self.assertNotIn("/.codex/config.toml", replaced)
        removed = render_managed_gitignore(replaced, [])
        self.assertNotIn(GITIGNORE_START_MARKER, removed)
        self.assertIn("# base ignore", removed)
        self.assertIn("build/", removed)

        with self.assertRaisesRegex(KitError, "Malformed"):
            render_managed_gitignore(GITIGNORE_START_MARKER + "\n/.agents/\n", ["/.agents/"])

        # Symlinked .gitignore must be rejected
        with tempfile.TemporaryDirectory() as td:
            p = (Path(td) / "symproj").resolve()
            p.mkdir()
            (p / ".mcp.json").write_text('{"mcpServers":{}}', encoding="utf-8")
            (p / "outside").write_text("x", encoding="utf-8")
            (p / ".gitignore").symlink_to("outside")
            with self.assertRaisesRegex(KitError, "symlink"):
                sync_project_clients(p, manage_gitignore=True)

        # Custom AGENTS.md & custom opencode.json keys stay tracked (excluded from .gitignore)
        (self.root / "AGENTS.md").write_text("# Custom Project AGENTS\n", encoding="utf-8")
        (self.root / ".opencode").mkdir()
        (self.root / ".opencode/opencode.json").write_text(
            json.dumps({"provider": {"anthropic": {}}}), encoding="utf-8"
        )
        res = sync_project_clients(self.root, force=True, manage_gitignore=True)
        gi_text = (self.root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("/.agents/", gi_text)
        self.assertIn("/.opencode/agents/", gi_text)
        self.assertNotIn("/.codex/config.toml", gi_text)
        self.assertNotIn("/AGENTS.md", gi_text)
        self.assertNotIn("/.opencode/opencode.json", gi_text)
        self.assertEqual(cli_main(["clients", "sync", "--project-root", str(self.root), "--check"]), 0)

        # Tampering .gitignore is detected by --check
        (self.root / ".gitignore").write_text("# tampered\n", encoding="utf-8")
        self.assertEqual(cli_main(["clients", "sync", "--project-root", str(self.root), "--check"]), 2)
        self.assertTrue(res["gitignore_generated"])

    def test_sync_gitignore_ignores_purely_generated_agents_and_opencode(self):
        (self.root / ".gitignore").write_text("*.vcd\n", encoding="utf-8")
        res = sync_project_clients(self.root, manage_gitignore=True)
        self.assertTrue(res["gitignore_generated"])
        gi_text = (self.root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("*.vcd", gi_text)
        self.assertIn("/AGENTS.md", gi_text)
        self.assertIn("/.opencode/opencode.json", gi_text)
        self.assertIn("/.agents/", gi_text)
        self.assertNotIn("/.codex/config.toml", gi_text)
        # Idempotent re-sync succeeds
        self.assertEqual(cli_main(["clients", "sync", "--project-root", str(self.root), "--check"]), 0)
        res2 = sync_project_clients(self.root)
        self.assertEqual(res2["changed"], [])

    def test_agents_md_only_project_preserves_root_without_duplicate_plugin_rule(self):
        (self.root / "CLAUDE.md").unlink()
        (self.root / "AGENTS.md").write_text("# Consolidated AGENTS\n", encoding="utf-8")
        (self.root / ".claude/CLAUDE.md").write_text("# Contract\n", encoding="utf-8")
        res = sync_project_clients(self.root)
        self.assertEqual(res["preserved_existing"], ["AGENTS.md"])
        self.assertFalse((self.root / ".agents/plugins/kit/rules").exists())

    def test_legacy_codex_and_plugin_rule_retire_cleanly(self):
        (self.root / ".codex").mkdir(parents=True)
        codex_cfg = self.root / ".codex/config.toml"
        codex_cfg.write_text("# legacy\n", encoding="utf-8")
        legacy_rule = self.root / ".agents/plugins/kit/rules/AGENTS.md"
        legacy_rule.parent.mkdir(parents=True)
        legacy_rule.write_text("# legacy rule\n", encoding="utf-8")
        state = {
            "schema_version": 1,
            "clients": ["claude", "opencode", "codex", "agy"],
            "managed": {
                ".codex/config.toml": "sha256:" + hashlib.sha256(codex_cfg.read_bytes()).hexdigest(),
                ".agents/plugins/kit/rules/AGENTS.md": "sha256:" + hashlib.sha256(legacy_rule.read_bytes()).hexdigest(),
            },
        }
        (self.root / ".claude/clients-state.json").write_text(json.dumps(state), encoding="utf-8")
        res = sync_project_clients(self.root)
        self.assertIn(".codex/config.toml", res["retired"])
        self.assertIn(".agents/plugins/kit/rules/AGENTS.md", res["retired"])
        self.assertFalse((self.root / ".codex").exists())
        self.assertFalse((self.root / ".agents/plugins/kit/rules").exists())

    def test_retired_plugin_dir_is_pruned_when_agy_client_removed(self):
        sync_project_clients(self.root, clients=["claude", "opencode", "agy"])
        self.assertTrue((self.root / ".agents/plugins/kit/plugin.json").is_file())
        res = sync_project_clients(self.root, clients=["claude", "opencode"])
        self.assertIn(".agents/plugins/kit/plugin.json", res["retired"])
        self.assertFalse((self.root / ".agents/plugins/kit").exists())


class UserClientsSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = (Path(self.temp.name) / "home").resolve()
        self.home.mkdir()
        (self.home / ".claude/skills/darwin-skill").mkdir(parents=True)
        (self.home / ".claude/skills/darwin-skill/SKILL.md").write_text(
            "---\nname: darwin-skill\ndescription: Personal skill\n---\n",
            encoding="utf-8",
        )
        (self.home / ".claude/CLAUDE.md").write_text("# My existing CLAUDE.md\n", encoding="utf-8")
        (self.home / ".claude.json").write_text(
            json.dumps({"numStartups": 12, "mcpServers": {"keep-me": {"command": "echo"}}}),
            encoding="utf-8",
        )
        (self.home / ".config/opencode/skills/x-npi").mkdir(parents=True)
        (self.home / ".config/opencode/skills/x-npi/SKILL.md").write_text(
            "---\nname: x-npi\ndescription: OpenCode skill\n---\n",
            encoding="utf-8",
        )
        (self.home / ".config/opencode").mkdir(parents=True, exist_ok=True)
        (self.home / ".config/opencode/opencode.json").write_text(
            json.dumps({"$schema": "https://opencode.ai/config.json", "provider": {"litellm": {}}}),
            encoding="utf-8",
        )
        (self.home / ".gemini/config").mkdir(parents=True)
        (self.home / ".gemini/config/mcp_config.json").write_bytes(b"")  # 0-byte broken file

    def test_user_sync_preserves_existing_skills_providers_and_repairs_zero_byte_mcp(self):
        cfg_dir = self.home / ".config/claude-kit"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "AGENTS.local.md").write_text("- Always check git status.\n", encoding="utf-8")
        (cfg_dir / "mcp-master.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "context7": {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
                    }
                }
            ),
            encoding="utf-8",
        )

        res = sync_user_clients(home=self.home)
        self.assertEqual(res["status"], "passed")
        self.assertIn(".claude/CLAUDE.md", res["preserved_existing"])
        self.assertEqual(
            (self.home / ".claude/CLAUDE.md").read_text(encoding="utf-8"),
            "# My existing CLAUDE.md\n",
        )
        self.assertIn("Always check git status", (self.home / ".agents/AGENTS.md").read_text(encoding="utf-8"))
        self.assertFalse((self.home / ".codex").exists())
        self.assertTrue((self.home / ".config/opencode/AGENTS.md").is_symlink())
        self.assertTrue((self.home / ".gemini/GEMINI.md").is_symlink())
        agy_rule = (self.home / ".gemini/config/rules/claude-kit-global.md").read_text(encoding="utf-8")
        self.assertTrue(agy_rule.startswith("---\ntrigger: always_on\n---"))

        # Personal skills cross-linked across all 3 clients without overwriting originals
        for skill in ("darwin-skill", "x-npi"):
            for target in (
                ".agents/skills",
                ".claude/skills",
                ".config/opencode/skills",
                ".gemini/config/skills",
            ):
                self.assertTrue((self.home / target / skill / "SKILL.md").is_file())

        # Zero-byte mcp_config.json repaired and merged
        agy_mcp = json.loads((self.home / ".gemini/config/mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("context7", agy_mcp["mcpServers"])

        # Existing ~/.claude.json and ~/.config/opencode/opencode.json keys preserved
        cj = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        self.assertEqual(cj["numStartups"], 12)
        self.assertIn("keep-me", cj["mcpServers"])
        self.assertIn("context7", cj["mcpServers"])

        oc = json.loads((self.home / ".config/opencode/opencode.json").read_text(encoding="utf-8"))
        self.assertEqual(oc["provider"], {"litellm": {}})
        self.assertIn("context7", oc["mcp"])

        # --check passes
        self.assertEqual(cli_main(["clients", "user-sync", "--home", str(self.home), "--check"]), 0)

        # Removing context7 from mcp-master retires it from all clients while keeping unmanaged ones
        (cfg_dir / "mcp-master.json").write_text('{"mcpServers":{}}', encoding="utf-8")
        sync_user_clients(home=self.home)
        cj2 = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        self.assertIn("keep-me", cj2["mcpServers"])
        self.assertNotIn("context7", cj2["mcpServers"])

    def test_user_sync_adopt_backs_up_claude_md(self):
        res = sync_user_clients(home=self.home, adopt=True)
        self.assertEqual(res["status"], "passed")
        self.assertTrue(res["backed_up"])
        self.assertTrue((self.home / ".claude/CLAUDE.md").is_symlink())
        backup = self.home / res["backed_up"][0]
        self.assertEqual(backup.read_text(encoding="utf-8"), "# My existing CLAUDE.md\n")


if __name__ == "__main__":
    unittest.main()
