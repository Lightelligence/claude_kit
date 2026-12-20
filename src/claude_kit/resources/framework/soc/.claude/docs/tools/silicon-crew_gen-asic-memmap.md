# silicon-crew:gen-asic-memmap tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

1 tools in the historical schema snapshot.

### gen_asic_memmap

从 Excel memory map 生成地址映射 YML + C/SV header。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `excel_file` | yes | string |
| `project_name` | yes | string |
| `output_dir` | no | string |
