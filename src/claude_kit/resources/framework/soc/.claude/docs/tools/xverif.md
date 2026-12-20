# xverif tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

36 tools in the historical schema snapshot.

### xverif_ping

Ping the xverif MCP server. Use this to check whether the server is alive.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_batch

Execute multiple MCP tool requests from an NDJSON batch file serially.      Each line is a JSON object with ``tool`` (tool name) and ``args``     (arguments dict passed to that tool).  Results are written to     ``output_file`` as NDJSON, one line per request (including parse errors).      For tools that have their own nested ``args`` parameter (e.g.     xverif_debug_query, xverif_cov_query), the inner args must be nested:     ``{"tool":"xverif_debug_query","args":{"session_id":"s0","action":"value.at","args":{"signal":"top.clk","time":"10ns","clock":"top.clk"}}}``      Returns ``{total, ok_count, failed_count, output_file}``.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `batch_file` | yes | string |
| `output_file` | yes | string |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_list_actions

Return the xdebug action catalog.      Call this before xverif_debug_query when you are unsure which action to use.     Default returns compact action names. Set verbose=true for descriptors,     schemas, examples, required args, and usage guidance. Optional category,     requires, purposes, and keyword filters are combined with AND semantics;     values within an array are combined with OR semantics.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verbose` | no | boolean |
| `category` | no | array / null |
| `requires` | no | array / null |
| `purposes` | no | array / null |
| `keyword` | no | string / null |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_get_schema

Return a self-explanatory action-specific xdebug schema.      Request projections include skill_guidance. Read the referenced $xverif     workflow before constructing a call, especially for APB/AXI/stream query     routing.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `action` | yes | string |
| `kind` | no | "request", "response" |
| `view` | no | "mcp", "response" |
| `include_examples` | no | boolean |
| `response_detail` | no | string / null |
| `child_action` | no | string / null |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_session_open

Open a loop-backed xdebug session, optionally verifying a published run manifest.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `name` | yes | string |
| `daidir` | no | string / null |
| `fsdb` | no | string / null |
| `run_manifest` | no | string / null |
| `queue` | no | string / null |
| `resource` | no | string / null |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_session_list

List xdebug sessions managed by this server.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `include_tombstones` | no | boolean |
| `verbose` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_session_doctor

Read-only health diagnosis for one managed xdebug session.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `session_id` | yes | string |
| `verbose` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_session_close

Close one managed xdebug session gracefully or forcibly.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `session_id` | yes | string |
| `mode` | no | "graceful", "force" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_session_gc

Remove confirmed terminal xdebug tombstones; report unresolved sessions.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verbose` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_debug_query

Run an xdebug action through a loop session.      Recommended workflow:     1. Call xverif_debug_list_actions if you don't know available actions.     2. Call xverif_debug_get_schema(action) if you need the exact request shape.     3. Call xverif_debug_session_open first for resource-backed variants.     4. Call xverif_debug_query with action + args.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `action` | yes | string |
| `session_id` | no | string / null |
| `args` | no | object / null |
| `limits` | no | object / null |
| `output_format` | no | "xout", "json", "envelope" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_list_actions

Return the xcov action catalog.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_get_schema

Return an xcov action schema.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `action` | yes | string |
| `kind` | no | "request", "response" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_session_open

Open a loop-backed xcov session, optionally verifying a published run manifest.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `name` | yes | string |
| `vdb` | yes | string |
| `run_manifest` | no | string / null |
| `queue` | no | string / null |
| `resource` | no | string / null |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_session_list

List xcov sessions managed by this server.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `include_tombstones` | no | boolean |
| `verbose` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_session_doctor

Read-only health diagnosis for one managed xcov session.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `session_id` | yes | string |
| `verbose` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_session_close

Close xcov; dirty reasons require explicit discard confirmation.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `session_id` | yes | string |
| `confirm_discard_reasons` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_session_kill

Terminate exactly one managed xcov loop session.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `session_id` | yes | string |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_session_gc

Remove confirmed terminal xcov tombstones; report unresolved sessions.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `verbose` | no | boolean |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_cov_query

Run an xcov action through a coverage session.      Action-specific limits and artifact output belong inside ``args`` exactly     where the xcov action schema declares them. ``output_format`` controls only     the MCP result representation.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `session_id` | yes | string |
| `action` | yes | string |
| `args` | no | object / null |
| `output_format` | no | "xout", "json", "envelope" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_bit_convert

Convert a value between radices and SV literal formats.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `value` | yes | string |
| `width` | no | integer |
| `signed` | no | boolean |
| `unsigned` | no | boolean |
| `state` | no | "2", "4" |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_bit_eval

Evaluate a deterministic bit/expression calculation.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `expr` | yes | string |
| `vars` | no | object / null |
| `width` | no | integer |
| `signed` | no | boolean |
| `unsigned` | no | boolean |
| `state` | no | "2", "4" |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

Claude prompt template:

```text
Use the registered xverif tool xverif_bit_eval with expr="8'h10 + 8'h01".
Report the actual result; the expected unsigned value is 17.
Do not use the advertised 0x10 + 0x1 expression: it returns PARSE_ERROR in the current backend.
Use the actual response and report errors and evidence. Do not run unrelated tools.
```

### xverif_bit_slice

Extract a bit slice from a value.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `value` | yes | string |
| `msb` | yes | integer |
| `lsb` | yes | integer |
| `state` | no | "2", "4" |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_bit_check

Evaluate a condition using variable bindings. `matched` is its truth value, not an automatic comparison to the `values` argument.

Verified through the registered MCP in run `34800365228`: `values` is a JSON variable-map file path and is mutually exclusive with `vars`. `ok=true, matched=false` means a successful evaluation of a false condition. The shared server description is still stale; source fix is https://github.com/Lightelligence/xverif/pull/3 (not deployed).

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `expr` | yes | string |
| `vars` | no | object / null |
| `values` | no | string / null |
| `state` | no | "2", "4" |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

Claude prompt template:

```text
Use the registered xverif tool xverif_bit_check with expr="actual == expected"
and vars={"actual":"8'h11","expected":"8'h12"}.
Report ok and matched. The expected result is ok=true, matched=false, not a tool error.
Use the actual response and report errors and evidence. Do not run unrelated tools.
```

### xverif_entry_decode

Decode multi-beat byte fragments into raw field slices per config.      Provide either (config_path + input_path) or (config + fragments).

Verification: Actual MCP call passed (ETX run 34765356809): documented two-beat example decoded to 0xab234; opcode=4, route=0x23, payload=0xab, with source provenance. Other layouts and negative cases are not covered by this result.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `config_path` | no | string / null |
| `input_path` | no | string / null |
| `config` | no | object / null |
| `fragments` | no | array / null |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_entry_explain

Explain the field layout defined by an entry config.

Verification: Actual MCP call passed (ETX run 34765356809): 20-bit example reports the expected 4/8/8-bit field layout.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `config_path` | yes | string |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_entry_validate

Validate an entry config (and optionally an input) without decoding.      Provide either (config_path + input_path) or (config + fragments).

Verification: Actual MCP call passed (ETX run 34765356809) for the documented config and fragments; invalid-input rejection is not covered by this positive case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `config_path` | no | string / null |
| `input_path` | no | string / null |
| `config` | no | object / null |
| `fragments` | no | array / null |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_loc_resolve

Resolve a compressed loc_id (L_XXXXXXXX) to a source file.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `loc_id` | yes | string |
| `map_path` | yes | string |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_loc_context

Resolve a loc_id and show source context at an explicit line.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `loc_id` | yes | string |
| `map_path` | yes | string |
| `line` | yes | integer |
| `before` | no | integer |
| `after` | no | integer |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_loc_stats

Count loc_id frequency in a simulation log (hotspot analysis).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `log_path` | yes | string |
| `map_path` | no | string / null |
| `top` | no | integer |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_loc_annotate

Insert source location hints into a simulation log.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `log_path` | yes | string |
| `map_path` | no | string / null |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_sva_list_properties

List all property/assertion names in a SVA source file.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file` | yes | string |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_sva_scan_constructs

Scan syntax constructs used in a SVA source file.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file` | yes | string |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_sva_parse_property

Parse a SVA property into IR.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file` | yes | string |
| `property` | yes | string |
| `emit` | no | "surface-ir", "sequence-ir", "timeline-ir" |
| `output_format` | no | "xout", "json" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_sva_explain_property

Generate a human-readable explanation of a SVA property.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `file` | yes | string |
| `property` | yes | string |
| `strict` | no | boolean |
| `output_format` | no | "xout", "json", "markdown" |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_tools

Return the complete xdebug action guide.      Call this once before choosing any xdebug action. The result contains every     runtime action name and concise purpose. Then call     xverif_debug_get_schema(action) for exact arguments and usage guidance.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |

### xverif_tool_help

Get detailed help for a specific xverif tool.

Verification: PASSED in a bounded fixture case.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `name` | yes | string |
| `xverif_output_path` | no | string / null |
| `xverif_output_append` | no | boolean |
