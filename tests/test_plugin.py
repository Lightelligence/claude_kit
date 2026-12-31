"""Tests for the clean 4-client RTL/SoC plugin surface of claude-kit."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HELPER_PATH = REPO_ROOT / "scripts" / "claude_kit_plugin.py"


def _load_helper():
    spec = importlib.util.spec_from_file_location("claude_kit_plugin", HELPER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PluginSurfaceTests(unittest.TestCase):
    def test_doctor_passes_with_zero_companion_overlap(self) -> None:
        helper = _load_helper()
        report = helper.run_doctor(REPO_ROOT)
        self.assertTrue(report["ok"], f"doctor errors: {report['errors']}")
        self.assertEqual(report["name"], "claude-kit")
        self.assertEqual(report["skill_count"], 16)
        self.assertEqual(report["default_mcp_servers"], ["soc-lsp"])
        self.assertIn("rtl-design", report["skills"])
        self.assertIn("protocol-vip", report["skills"])
        self.assertIn("yml2reg", report["skills"])
        self.assertIn("crg-gen", report["skills"])
        # Ensure zero overlap with xverif-plugin & dv-methodology-kit
        self.assertTrue(set(report["skills"]).isdisjoint(helper.COMPANION_OWNED_SKILLS))

    def test_doctor_cli_exit_zero(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", str(HELPER_PATH), "doctor"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])

    def test_opencode_defaults_to_lightweight_soc_lsp_only(self) -> None:
        helper = _load_helper()
        cfg = helper.build_opencode_config(REPO_ROOT)
        self.assertEqual(cfg["$schema"], "https://opencode.ai/config.json")
        self.assertEqual(cfg["skills"], [str((REPO_ROOT / "skills").resolve())])
        self.assertEqual(cfg["instructions"], [str((REPO_ROOT / "rules" / "RTL_SOC.md").resolve())])
        servers = cfg["mcp"]["servers"]
        self.assertEqual(list(servers.keys()), ["soc-lsp"])
        self.assertEqual(servers["soc-lsp"]["command"][-1], "serve-lsp")

    def test_opencode_with_generators_registers_optional_servers(self) -> None:
        helper = _load_helper()
        cfg = helper.build_opencode_config(REPO_ROOT, with_generators=True)
        servers = cfg["mcp"]["servers"]
        self.assertIn("soc-lsp", servers)
        self.assertIn("yml2reg", servers)
        self.assertIn("crg-gen", servers)
        self.assertNotIn("xverif", servers)


if __name__ == "__main__":
    unittest.main()
