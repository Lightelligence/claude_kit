# silicon-crew:cr-tree-diag-gen tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

3 tools in the historical schema snapshot.

### cr_tree_diag_gen

从 Excel 表格生成时钟/复位树图（同时输出 drawio + excalidraw）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `input_path` | yes | string |
| `output_dir` | no | string |

### cr_tree_diag_gen_drawio

从 Excel 表格生成 Draw.io 格式的时钟/复位树图。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `input_path` | yes | string |
| `output_path` | no | string |

### cr_tree_diag_gen_excalidraw

从 Excel 表格生成 Excalidraw 格式的时钟/复位树图。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `input_path` | yes | string |
| `output_path` | no | string |
