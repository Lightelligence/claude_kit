#!/usr/bin/env python3
"""Quiet, session-scoped adapter for the unchanged xwiki validator."""
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys


def beneath(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def relevant(data, wiki, project):
    tool = data.get('tool_name', '')
    inp = data.get('tool_input', {})
    if not isinstance(inp, dict):
        return False
    if tool in ('Write', 'Edit'):
        raw = inp.get('file_path', '')
        if not raw:
            return False
        target = Path(os.path.abspath(os.path.join(project, os.path.expanduser(raw))))
        return beneath(target, wiki)
    if tool == 'Bash':
        command = inp.get('command', '')
        cwd = Path(os.path.abspath(data.get('cwd') or str(project)))
        if not isinstance(command, str):
            return False
        named_env = re.search(r'(?<![A-Za-z0-9_])XWIKI_DIR(?![A-Za-z0-9_])', command)
        named_path = re.search(r'(?<![A-Za-z0-9_./\\~-])' + re.escape(str(wiki)) + r'''(?=$|[/\\\s'";|&<>])''', command)
        return bool(named_env or named_path or beneath(cwd, wiki))
    return False


def main():
    raw = os.environ.get('XWIKI_DIR', '')
    if not raw:
        return 0
    data = json.load(sys.stdin)
    project = Path(os.environ['CLAUDE_PROJECT_DIR']).resolve()
    wiki = Path(os.path.abspath(os.path.join(project, os.path.expanduser(raw))))
    stop = data.get('hook_event_name') == 'Stop'
    if not stop and not relevant(data, wiki, project):
        return 0 # No wiki filesystem access, output or context for ordinary edits.
    session = data.get('session_id')
    if not isinstance(session, str) or not session:
        raise ValueError('wiki validation requires a session id')
    key = hashlib.sha256((session + '\0' + str(wiki)).encode()).hexdigest()
    state = project / '.git/claude-hook-state'
    if not (project / '.git').is_dir() or (project / '.git').is_symlink():
        raise ValueError('unsupported project git directory')
    if state.is_symlink():
        raise ValueError('hook state must not be a symlink')
    marker = state / (key + '.pending')
    if marker.is_symlink():
        raise ValueError('hook marker must not be a symlink')
    if stop:
        if not marker.exists():
            return 0
        if data.get('stop_hook_active'):
            print('xwiki validation remains unresolved; no repeated Stop loop.', file=sys.stderr)
            return 0
    else:
        state.mkdir(mode=0o700, exist_ok=True)
        marker.touch(mode=0o600)
    validator = project / '.claude/skills/xwiki/scripts/validate_xwiki.py'
    args = [sys.executable, '-B', str(validator), '--root', str(project), '--format', 'json']
    # Full original validator, no bypass: only its trigger is narrowed.
    result = subprocess.run(args, capture_output=True, text=True, timeout=45)
    payload = json.loads(result.stdout)
    if result.returncode == 0 and payload.get('ok') is True:
        marker.unlink(missing_ok=True)
        return 0
    errors = payload.get('errors', [])
    reason = '; '.join(str(e.get('code', 'error')) + ': ' + str(e.get('path', '')) for e in errors[:8])
    if stop:
        print(json.dumps({'decision': 'block', 'reason': 'xwiki validation failed: ' + reason}))
    else:
        print(
            json.dumps({
                'hookSpecificOutput': {
                    'hookEventName':
                    'PostToolUse',
                    'additionalContext':
                    'xwiki validation failed: ' + reason + '. Fix or explicitly report unresolved findings.'
                }
            }))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print('xwiki validation could not complete: ' + type(error).__name__, file=sys.stderr)
        raise SystemExit(2)
