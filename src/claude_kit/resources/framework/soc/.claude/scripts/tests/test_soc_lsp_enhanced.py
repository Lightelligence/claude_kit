"""License-free regressions for CompileManifest, WorkspaceSymbolIndex, UVM
pattern search, and optional scoped pyslang backend in soc-lsp."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


def load():
    local_candidate = Path(__file__).resolve().parent / 'mcp_server.py'
    default_source = local_candidate if local_candidate.is_file() else (
        Path(__file__).resolve().parents[2] / 'skills/soc-lsp/mcp_server.py'
    )
    source = Path(os.environ.get('SOC_LSP_SOURCE', str(default_source)))
    module = types.ModuleType('mcp.server.fastmcp')

    class FakeMCP:
        def __init__(self, *args):
            pass

        def tool(self):
            return lambda function: function

    module.FastMCP = FakeMCP
    spec = importlib.util.spec_from_file_location('enhanced_bridge', source)
    loaded = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'mcp.server.fastmcp': module}):
        spec.loader.exec_module(loaded)
    return loaded


class EnhancedSocLspTests(unittest.TestCase):
    def setUp(self):
        self.mod = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / '.claude').mkdir()
        (self.root / '.claude/soc-lsp.json').write_text(
            json.dumps({'bazel_target': '//hw/dv/project_benches/sys/tb:sys_tb'}),
            encoding='utf-8',
        )
        self.bridge = self.mod.VeribleLSPBridge(root=self.root, timeout=0.05)

    def test_compile_args_parsing_and_runfiles_mapping(self):
        inc_ext = self.root / 'ext_inc'
        inc_ext.mkdir()
        args = (
            '-sverilog // inline comment\n'
            '+incdir+hw/rtl/inc+external/inc # trailing\n'
            '-I hw/dv/inc -Ihw/dv/inc2\n'
            '+define+FOO=1+BAR\n'
            '-D BAZ=abc -DQUX\n'
            '-y hw/lib +libext+.sv+.v\n'
            '-v hw/cell.v\n'
            '-top sys_tb_top\n'
            '-f nested/sub.f\n'
        )
        parsed = self.mod.parse_compile_args(
            args,
            base_dir=self.root,
            root=self.root,
            runfiles={'__main__/external/inc': str(inc_ext)},
        )
        self.assertIn(str(inc_ext.resolve()), parsed['include_dirs'])
        self.assertEqual(parsed['defines']['FOO'], '1')
        self.assertIsNone(parsed['defines']['BAR'])
        self.assertEqual(parsed['defines']['BAZ'], 'abc')
        self.assertIsNone(parsed['defines']['QUX'])
        self.assertEqual(parsed['lib_exts'], ['.sv', '.v'])
        self.assertEqual(parsed['top_modules'], ['sys_tb_top'])
        self.assertEqual(len(parsed['lib_dirs']), 1)
        self.assertEqual(len(parsed['lib_files']), 1)
        self.assertEqual(len(parsed['nested_filelists']), 1)
        self.assertIn('-sverilog', parsed['unsupported_flags'])

    def test_workspace_symbol_index_incremental_and_encrypted_skip(self):
        rtl = self.root / 'hw/rtl/foo.sv'
        rtl.parent.mkdir(parents=True)
        rtl.write_text(
            'module foo_mod;\n'
            '  /* module ignored_comment; */\n'
            '  // module ignored_line;\n'
            'endmodule\n'
            'package foo_pkg;\n'
            '  typedef logic [7:0] byte_t;\n'
            '  class my_drv extends uvm_driver #(int);\n'
            '    task run_phase(uvm_phase phase);\n'
            '    endtask\n'
            '    function void build_phase(uvm_phase phase);\n'
            '    endfunction\n'
            '  endclass\n'
            'endpackage\n',
            encoding='utf-8',
        )
        enc = self.root / 'hw/rtl/secret.vp'
        enc.write_text('`pragma protect begin\nmodule hidden; endmodule\n', encoding='utf-8')
        idx = self.mod.WorkspaceSymbolIndex(self.root)
        self.addCleanup(lambda: idx.cache_file.unlink(missing_ok=True))

        hits = idx.query([rtl, enc], query='')
        names = {h['name'] for h in hits}
        self.assertIn('foo_mod', names)
        self.assertIn('foo_pkg', names)
        self.assertIn('byte_t', names)
        self.assertIn('my_drv', names)
        self.assertIn('run_phase', names)
        self.assertIn('build_phase', names)
        self.assertNotIn('ignored_comment', names)
        self.assertNotIn('ignored_line', names)
        self.assertNotIn('hidden', names)
        drv = next(h for h in hits if h['name'] == 'my_drv')
        self.assertEqual(drv['extends'], 'uvm_driver')
        self.assertEqual(drv['parent'], 'foo_pkg')

        # Incremental invalidation: second query without change updates 0 files
        self.assertEqual(idx.refresh_files([rtl, enc]), 0)
        # Updating only rtl triggers 1 file refresh
        rtl.write_text('module foo_mod_v2; endmodule\n', encoding='utf-8')
        stat = rtl.stat()
        os.utime(rtl, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000))
        self.assertEqual(idx.refresh_files([rtl, enc]), 1)
        names_v2 = {h['name'] for h in idx.query([rtl, enc], query='')}
        self.assertIn('foo_mod_v2', names_v2)
        self.assertNotIn('foo_mod', names_v2)

    def test_scan_uvm_patterns(self):
        dv = self.root / 'hw/dv/env.svh'
        dv.parent.mkdir(parents=True)
        dv.write_text(
            'class sys_env extends uvm_env;\n'
            '  `uvm_component_utils(sys_env)\n'
            '  virtual axi_if vif;\n'
            '  function void build_phase(uvm_phase phase);\n'
            '    uvm_config_db#(virtual axi_if)::set(this, "*", "vif", vif);\n'
            '    uvm_config_db#(int)::get(this, "", "cfg_mode", mode);\n'
            '    set_type_override_by_type(base_seq::get_type(), fast_seq::get_type());\n'
            '    reg_blk.get_reg_by_name("CTRL_REG");\n'
            '  endfunction\n'
            'endclass\n',
            encoding='utf-8',
        )
        self.assertEqual(
            self.mod.scan_uvm_patterns([dv], self.root, 'class_hierarchy', 'sys_env')[0]['extends'],
            'uvm_env',
        )
        cfg_hits = self.mod.scan_uvm_patterns([dv], self.root, 'config_db', 'vif')
        self.assertEqual(len(cfg_hits), 1)
        self.assertEqual(cfg_hits[0]['op'], 'set')
        self.assertGreaterEqual(
            len(self.mod.scan_uvm_patterns([dv], self.root, 'factory_override')),
            2,
        )
        vif_hits = self.mod.scan_uvm_patterns([dv], self.root, 'virtual_interface', 'axi_if')
        self.assertEqual(vif_hits[0]['instance_name'], 'vif')
        ral_hits = self.mod.scan_uvm_patterns([dv], self.root, 'ral_path', 'CTRL_REG')
        self.assertEqual(ral_hits[0]['symbol'], 'CTRL_REG')
        with self.assertRaises(ValueError):
            self.mod.scan_uvm_patterns([dv], self.root, 'unknown_pattern')

    def test_bazel_manifest_summary_and_extra_hdl_detection(self):
        top = self.root / 'top.sv'
        top.write_text('module top; endmodule\n', encoding='utf-8')
        ext_dir = tempfile.TemporaryDirectory()
        self.addCleanup(ext_dir.cleanup)
        ext_sv = Path(ext_dir.name) / 'ext.sv'
        ext_sv.write_text('module ext_mod; endmodule\n', encoding='utf-8')
        ext_inc = Path(ext_dir.name) / 'inc'
        ext_inc.mkdir()

        base = self.root / 'bazel-bin/hw/dv/project_benches/sys/tb'
        base.mkdir(parents=True)
        (base / 'sys_tb_compile_inputs.txt').write_text(
            'source\ttop.sv\n'
            'source\texternal/pkg/ext.sv\n'
            'source\tvendor/defs.svi\n'
            'runfile\tlib.so\n',
            encoding='utf-8',
        )
        (base / 'sys_tb.runfiles_manifest').write_text(
            f'__main__/top.sv {top}\n'
            f'__main__/external/pkg/ext.sv {ext_sv}\n'
            f'__main__/external/inc {ext_inc}\n',
            encoding='utf-8',
        )
        (base / 'sys_tb_compile_args.f').write_text(
            '-sverilog\n+incdir+external/inc\n+define+SIM=1\n-top top\n',
            encoding='utf-8',
        )
        (base / 'sys_tb_compile_inputs.sha256').write_text('a' * 64 + '\n', encoding='utf-8')

        with patch.object(self.bridge, 'start'):
            status = self.bridge.configure_sys_tb_index()
        self.addCleanup(self.bridge._index_temp.cleanup)

        cm = status['compile_manifest']
        self.assertEqual(cm['include_dirs'], 1)
        self.assertEqual(cm['defines'], 1)
        self.assertEqual(cm['top_modules'], ['top'])
        self.assertEqual(cm['extra_hdl_candidates'], {'.svi': 1})
        self.assertIn('workspace_index', status)
        self.assertIn('pyslang_backend', status)

        # Tier-1 workspace_symbols works with mapped external Bazel sources
        with patch.object(self.mod, 'get_lsp_bridge', return_value=self.bridge):
            ws = json.loads(self.mod.workspace_symbols(query='ext_mod'))
        self.assertEqual(ws['total'], 1)
        self.assertEqual(ws['symbols'][0]['name'], 'ext_mod')

    def test_pyslang_unavailable_degrades_gracefully(self):
        top = self.root / 'top.sv'
        top.write_text('module top; endmodule\n', encoding='utf-8')
        self.bridge._ordered_sources = [top]
        with patch.object(self.mod, '_probe_pyslang', return_value=(None, None)), \
             patch.object(self.mod, 'get_lsp_bridge', return_value=self.bridge):
            st = json.loads(self.mod.index_status())
            self.assertFalse(st['pyslang_backend']['available'])
            hier = json.loads(self.mod.rtl_hierarchy())
            self.assertFalse(hier['available'])
            conn = json.loads(self.mod.instance_connections('top'))
            self.assertFalse(conn['available'])
            trace = json.loads(self.mod.trace_connectivity('sig'))
            self.assertFalse(trace['available'])
            diag = json.loads(self.mod.diagnostics_summary())
            self.assertFalse(diag['available'])

    def test_pyslang_rejects_unauthorized_outside_source(self):
        with tempfile.TemporaryDirectory() as outside:
            foreign = Path(outside) / 'foreign.sv'
            foreign.write_text('module foreign; endmodule\n', encoding='utf-8')
            fake_mod = types.ModuleType('pyslang')
            with patch.object(self.mod, '_probe_pyslang', return_value=(fake_mod, 'test')):
                with self.assertRaisesRegex(ValueError, 'outside allowed scope'):
                    self.bridge.pyslang.get_hierarchy([foreign], [], {}, [])


if __name__ == '__main__':
    unittest.main()
