# soc-integrate-bazel tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

7 tools in the historical schema snapshot.

### validate_workspace

验证 WORKSPACE 文件的语法和完整性

### validate_ip_defs

验证 hw/vendor/rtl/ip_defs.bzl 的 repository 定义

### check_module_deps

验证模块的所有依赖都能正确链接

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module` | yes | string |

### list_rtl_targets

列出所有 RTL 模块的 Bazel 目标

### check_build_graph

检查 Bazel 构建图的一致性

### check_vendor_ip_paths

检查 ip_defs.bzl 中定义的 Vendor IP 路径是否存在

### add_vendor_ip_entry

生成新的 Vendor IP 的 ip_defs.bzl 条目 (不自动写入)

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `ip_name` | yes | string |
| `ip_path` | yes | string |
| `build_file` | yes | string |
