# silicon-crew:yml2reg tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

13 tools in the historical schema snapshot.

### yml2reg

生成 APB/AHB/DAB regfile RTL（含中断 bank、lock、完整总线时序）。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `protocol` | no | string |

### yml2xml

生成 Spirit/IP-XACT XML。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2excel

生成 Excel 寄存器表。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2reg_c

生成软件 C 头（含 sparse reserved MMIO struct）。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |
| `guard` | no | string |
| `no_fill_gaps` | no | boolean |

### yml2sysmap

生成模块 sysmap 片段。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2uvm_ral

生成 UVM regmodel NAME_ral.svh（含 GET/SET、maps、backdoor、coverage 选项）。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |
| `coverage` | no | boolean |

### yml2uvm_ral_top

从 top YAML（blocks:[]）生成 multi-block top RAL。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |
| `emit_children` | no | boolean |

### yml2sv_define

生成 DV 地址 define（.h/.svh）。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2regs_init

生成寄存器 init：*_regs_init.sv/.c/.h。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2ral_lib

生成 regs_*_ral_lib.svh（extends block + config/mirror helpers）。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2bus_adapters

生成 APB/AHB/DAB UVM adapter 模板 yml2reg_bus_adapters.svh。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | no | string |
| `output_dir` | no | string |

### yml2regmap_export

导出 regmap JSON + CSV。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |

### yml2docs

一键生成文档+验证全套（模块 YAML 或 top blocks YAML）。不生成 RTL。

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `yaml_file` | yes | string |
| `output_dir` | no | string |
| `targets` | no | string |
| `guard` | no | string |
| `no_fill_gaps` | no | boolean |
