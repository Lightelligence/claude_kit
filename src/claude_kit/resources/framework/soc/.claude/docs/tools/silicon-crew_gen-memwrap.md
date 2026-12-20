# silicon-crew:gen-memwrap tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

2 tools in the historical schema snapshot.

### gen_memwrap

从 Excel 生成 memory wrap + lib/lef（catalog 命中或在线 OpenRAM/FakeRAM 生成）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `excel_file` | yes | string |
| `sheet_name` | yes | string |
| `output_dir` | yes | string |
| `platform` | no | string |
| `relaxed` | no | boolean |
| `generate` | no | boolean |

### gen_memwrap_status

查询 OpenRAM / bsg_fakeram / builtin FakeRAM 是否可用。
