# soc-lsp tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

4 callable tools. The historical fifth tool, workspace_symbols, was removed; use file navigation or Claude's source search.

### go_to_definition

Jump to definition of symbol at cursor.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file_path` | yes | string |
| `line` | yes | integer |
| `column` | yes | integer |

### find_references

Find all references to a symbol.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file_path` | yes | string |
| `line` | yes | integer |
| `column` | yes | integer |
| `include_declaration` | no | boolean |

### hover

Get hover documentation for symbol at cursor.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file_path` | yes | string |
| `line` | yes | integer |
| `column` | yes | integer |

### document_symbols

List all symbols (modules, signals, tasks, etc.) in a document.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file_path` | yes | string |

### workspace_symbols

Historical entry only: not callable in the deployed surface. Use `document_symbols` for a known file, or Claude's built-in source search across files. Do not attempt this removed MCP tool.
