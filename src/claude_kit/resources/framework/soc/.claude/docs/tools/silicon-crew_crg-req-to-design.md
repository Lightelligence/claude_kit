# silicon-crew:crg-req-to-design tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

1 tools in the historical schema snapshot.

### crg_req_to_design

从 CRG 需求表生成时钟树设计表和复位树设计表，并推荐 PLL 架构。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `input_path` | yes | string |
| `output_dir` | no | string |
