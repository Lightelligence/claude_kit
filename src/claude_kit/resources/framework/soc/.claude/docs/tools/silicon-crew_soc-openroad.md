# silicon-crew:soc-openroad tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

3 tools in the historical schema snapshot.

### soc_openroad_init

Generate ORFS config/SDC under <project>/pd/openroad/<platform>/<design>.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_dir` | yes | string |
| `module_dir` | no | string |
| `design_name` | no | string |
| `top_module` | no | string |
| `platform` | no | string |
| `clock_port` | no | string |
| `reset_port` | no | string |
| `clock_period_ns` | no | number |
| `core_utilization` | no | integer |
| `place_density` | no | string |
| `output_dir` | no | string |

### soc_openroad_run

Run an OpenROAD-flow-scripts stage through the registered MCP process.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_dir` | yes | string |
| `orfs_dir` | no | string |
| `design_config` | no | string |
| `stage` | no | string |
| `platform` | no | string |
| `design_name` | no | string |
| `flow_variant` | no | string |
| `work_home` | no | string |
| `jobs` | no | integer |
| `timeout` | no | integer |
| `backend` | no | string |
| `docker_image` | no | string |

### soc_openroad_status

Summarize ORFS outputs under <project>/pd/openroad/work_local by default.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_dir` | yes | string |
| `design_name` | no | string |
| `platform` | no | string |
| `flow_variant` | no | string |
| `work_home` | no | string |
