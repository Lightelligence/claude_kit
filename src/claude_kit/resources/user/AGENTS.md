# Global Engineering Preferences

## Search and Tooling

- Prefer `rg` (ripgrep) over `grep` / `egrep` / `fgrep` for shell text and regex searches when available.
- Read targeted file ranges rather than dumping large files wholesale.

## Verification and Integrity

- Only claim files, symbols, behavior, or check results that were directly observed in the current session.
- Never commit secrets, tokens, API keys, passwords, or machine-local credential paths into tracked repository files.
- Keep user edits and untracked working files intact unless explicitly asked to modify or remove them.
