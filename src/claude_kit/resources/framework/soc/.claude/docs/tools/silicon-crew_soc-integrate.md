# silicon-crew:soc-integrate tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

10 tools in the historical schema snapshot.

### soc_extract

提取 Verilog 模块的端口信息（方向、位宽、参数）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verilog_file` | yes | string |
| `module_name` | no | string |

### soc_instantiate

生成 Verilog 模块的实例化代码（.port(signal) 格式）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verilog_file` | yes | string |
| `instance_name` | no | string |

### soc_integrate

将多个 Verilog 模块集成到一个顶层模块中。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_files` | yes | array |
| `top_name` | yes | string |
| `output_file` | yes | string |
| `port_map` | no | string |

### soc_wrap

生成 Verilog 模块的 wrapper（信号透传 + 可选逻辑注入点）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verilog_file` | yes | string |
| `module_name` | no | string |
| `wrapper_name` | no | string |
| `output` | no | string |

### soc_csv

将 Verilog 模块端口导出为 CSV（便于 review 和文档化）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verilog_file` | yes | string |
| `module_name` | no | string |
| `output` | no | string |

### soc_snapshot

保存 Verilog 模块端口快照（JSON + CSV），用于后续变更追踪。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verilog_file` | yes | string |
| `module_name` | no | string |
| `output` | no | string |
| `format_type` | no | string |
| `version` | no | string |
| `changelog` | no | string |

### soc_diff

对比当前 Verilog 模块与历史快照的差异（检测新增/删除/修改端口）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verilog_file` | yes | string |
| `snapshot_file` | yes | string |
| `module_name` | no | string |

### soc_extract_map

从顶层 Verilog 文件提取所有实例化的连接关系，生成 port map JSON。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `top_file` | yes | string |
| `output` | no | string |
| `verify_modules` | no | array |

### soc_update

根据 .integrate.json 配置文件一键刷新顶层（子模块端口变更后使用）。      执行流程：提取当前 mapping → 对比端口快照 → 重新生成顶层 → 更新配置。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `config_file` | yes | string |
| `output` | no | string |
| `port_map` | no | string |
| `top_name` | no | string |

### soc_remove

从集成配置中删除指定模块，并自动刷新顶层。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `config_file` | yes | string |
| `module_name` | yes | string |
