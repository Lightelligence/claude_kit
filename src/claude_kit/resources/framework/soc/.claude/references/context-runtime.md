# Claude Code context runtime observations

The former project guide recorded a user setting
`CLAUDE_CODE_AUTO_COMPACT_WINDOW=200000` and approximate thresholds of 147k
(warning), 167k (compaction) and 177k (hard block), based on a particular client
and output reserve. Those are historical observations, not verified behavior
for the current client. The project settings file does not define that variable;
user settings and the actual process environment can override project defaults.

Before changing a context setting, inspect the active client version, effective
settings and measured behavior. Preserve explicit user model/reasoning choices.
Do not transplant settings across clients (Claude Code, OpenCode, Antigravity)
or infer quota savings from context size. No tuning of these runtime values is
part of this update.

The existing PreCompact/PostCompact hooks record bounded metadata per event in
`out/logs/compact.log`. They are separate from transcript storage; retain them
unless measurements identify a problem. Existing xwiki hooks and their Stop-loop
guards remain unchanged.
