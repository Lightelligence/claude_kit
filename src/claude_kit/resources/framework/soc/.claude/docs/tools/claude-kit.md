# claude-kit tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

9 read-only tools in compact mode; 14 in the historical full-mode catalog below. Execution tools require separate explicit enablement.

### list_catalog

List one kit catalog without loading all categories. This replaces the six historical `list_*` entries in compact mode; it does not run checks or register subagents.

Schema checked against claude_kit `7e153d0`; this is not a claim that every catalog category has been exercised end to end in the current project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `category` | yes | `roles`, `packs`, `providers`, `skills`, `workflows`, `checks` |

Claude prompt template:

```text
Call the registered claude-kit list_catalog tool with category="skills".
Show only the skills relevant to my task. Do not run checks or enable servers.
```

The individual `list_roles`, `list_packs`, `list_providers`, `list_skills`, `list_workflows`, and `list_checks` entries below apply to full mode only. In compact mode, use `list_catalog` with the matching category.

### get_project_profile

Return the validated project profile.

### list_roles

List reusable RTL/DV roles.

### list_packs

List reusable protocol/VIP packs.

### list_providers

List bundled external provider contracts, their skills and MCP requirements.

### list_skills

List reusable Claude Code RTL/DV skills.

### list_workflows

List reusable RTL/DV workflow plans and their routing hints.

### plan_task

Resolve a task into roles, skills, packs, project checks and evidence gates without executing commands.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `task` | yes | string |
| `workflow` | no | string |
| `roles` | no | array |
| `packs` | no | array |

### list_checks

List all profile-declared checks as an engineer-selectable menu with categories and approval requirements.

### resolve_context

Resolve a task context from the project profile, roles and packs.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `task` | no | string |
| `roles` | no | array |
| `packs` | no | array |
| `skills` | no | array |

### inspect_design

Return a read-only file and extension summary for configured project roots.

### read_artifact

Read a bounded UTF-8 project artifact without leaving the project root.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `path` | yes | string |
| `max_bytes` | no | integer |

### discover_regression_artifacts

Find compile and simulation artifacts only below the profile's configured regression root; never selects a latest run or scans other projects.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `kind` | no | "compile", "simulation", "all" |
| `target` | no | string |
| `test` | no | string |
| `run_id` | no | string |
| `limit` | no | integer |

### read_regression_artifact

Read a bounded UTF-8 compile or simulation log below the configured regression root.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `path` | yes | string |
| `max_bytes` | no | integer |

### review_evidence

Validate a project-relative evidence JSON file.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `path` | yes | string |
| `strict` | no | boolean |
