# Team Atlassian MCP

Update the branch and start Claude Code from the XIN root. `atlassian-dc` is
enabled by the shared project settings and default profile. No setup,
registration, or migration command is required. Reopen an existing session
after updating.

## Repository-owned configuration

| Concern | Source of truth |
| --- | --- |
| Claude server registration | `.mcp.json` and the matching profile catalog entry |
| Automatic enablement | `.claude/settings.json`, `.claude/tool-profiles.json` |
| Jira/Confluence URLs and site TLS settings | `.claude/atlassian.env` |
| Python dependencies | `.claude/mcp-requirements.txt`, including `mcp-atlassian==0.23.1` |
| Startup and runtime preparation | `.claude/scripts/atlassian_mcp.sh`, `run_mcp_python.sh` |

The repository's existing Python runtime bootstrap creates dependencies
automatically under `.claude/.runtime/atlassian/`. This ignored directory is a
generated cache, not personal configuration. Startup uses these dependencies
and ignores personal executable/runtime overrides. A Python >=3.10 installation,
`flock`, and access to the configured package index are needed for the first
bootstrap; subsequent starts reuse the cache. The shared 600-second MCP startup
timeout allows initial preparation and does not change tool execution timeouts.

Existing private registrations pointing to `scripts/atlassian_mcp.sh` work
without editing `~/.claude.json`: that path links to the same shared launcher.

## Personal credentials only

Each engineer keeps their own personal access tokens in
`~/.ssh/mcp-atlassian.env` (mode `600`), using exported `JIRA_PERSONAL_TOKEN` and
`CONFLUENCE_PERSONAL_TOKEN`. These must not be committed. The launcher imports
only these two values from the file. Existing URLs, PATH changes, and executable
overrides in that file are ignored, so existing users need not rewrite it.

`/mcp` should show `atlassian-dc` connected. New users may need to approve the
project MCP; an explicitly disabled server must be enabled there. An optional
`claude mcp get atlassian-dc` checks the connection without changing registrations.

Shared [environment settings](https://code.claude.com/docs/en/settings) and the
[MCP startup timeout](https://code.claude.com/docs/en/mcp) follow Claude Code's
documented behavior. The team endpoints use certificate verification as configured in
`.claude/atlassian.env`. If an internal CA is required, install/trust it in the
approved runtime rather than disabling TLS verification. A connection check is
needed after changing this policy; static launcher tests do not verify the site
certificate chain.
