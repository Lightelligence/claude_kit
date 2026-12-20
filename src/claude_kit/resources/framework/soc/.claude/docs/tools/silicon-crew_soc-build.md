# silicon-crew:soc-build tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

13 tools in the historical schema snapshot.

### soc_init

初始化标准化 SoC 项目目录结构。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_name` | yes | string |
| `output_dir` | no | string |
| `top_module` | no | string |

### soc_add_ip

在项目中新增 IP 模块。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `ip_name` | yes | string |
| `project_dir` | yes | string |
| `ip_type` | no | string |

### soc_add_chip

在 chip/ 目录下新增子模块。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_name` | yes | string |
| `project_dir` | yes | string |

### soc_flist

递归扫描目录生成 Verilog filelist（.f）。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `path` | yes | string |
| `output` | no | string |
| `recursive` | no | boolean |

### soc_lint

对指定模块执行 lint 检查。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `lint_tool` | no | string |
| `rtl_top` | no | string |
| `gui` | no | boolean |

### soc_cdc

对指定模块执行 CDC 检查。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `cdc_tool` | no | string |
| `rtl_top` | no | string |
| `gui` | no | boolean |

### soc_comp

编译仿真指定模块。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `simulator` | no | string |
| `top_module` | no | string |

### soc_sim

编译并运行一次仿真，返回含不可变日志路径的 LOOP_EVIDENCE。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `simulator` | no | string |
| `seed` | no | integer |
| `test` | no | string |
| `top_module` | no | string |
| `fsdb` | no | boolean |

### soc_regress

执行模块的多测试、多 seed 回归。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `simulator` | no | string |
| `tests` | no | string |
| `seeds` | no | string |
| `jobs` | no | integer |
| `top_module` | no | string |

### soc_coverage

采集覆盖率并生成模块覆盖率报告。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `simulator` | no | string |
| `mode` | no | string |
| `test` | no | string |
| `seed` | no | integer |
| `tests` | no | string |
| `seeds` | no | string |
| `jobs` | no | integer |
| `top_module` | no | string |

### soc_syn

综合指定 RTL 顶层，返回含不可变日志/网表路径的 LOOP_EVIDENCE。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `rtl_top` | no | string |
| `syn_tool` | no | string |

### soc_formal

对注册 DC 综合快照执行 Formality；快照可带 UPF，也可不带 UPF。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `syn_run_id` | yes | string |
| `syn_source_fingerprint` | yes | string |
| `rtl_top` | no | string |
| `timeout` | no | integer |

### soc_verdi

打开模块的 Verdi GUI。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `scope` | no | string |
| `simulator` | no | string |
| `top_module` | no | string |
| `test` | no | string |
