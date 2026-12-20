#!/usr/bin/env python3
"""PreToolUse hook: block `glab mr create` that violates .claude/rules/gitlab-mr.md."""
import json
import re
import shlex
import sys

TITLE_RE = re.compile(r"^(DV|RTL|PD|DFT): \S")
CJK_RE = re.compile(r"[一-鿿]")
SECTIONS = ("摘要", "变更", "验证")


def violations(cmd):
    try:
        words = shlex.split(cmd, comments=False, posix=True)
    except ValueError:
        return []
    if "glab" not in words:
        return []
    i = words.index("glab")
    if words[i + 1:i + 3] != ["mr", "create"]:
        return []
    args = words[i + 3:]
    out = []
    if "--draft" not in args:
        out.append("missing --draft (MRs are drafts by default)")
    title = desc = None
    for n, a in enumerate(args):
        if a in ("--title", "-t") and n + 1 < len(args):
            title = args[n + 1]
        elif a.startswith("--title="):
            title = a.split("=", 1)[1]
        elif a in ("--description", "-d") and n + 1 < len(args):
            desc = args[n + 1]
        elif a.startswith("--description="):
            desc = a.split("=", 1)[1]
    if title is None:
        out.append("missing --title")
    elif not TITLE_RE.match(title) or CJK_RE.search(title):
        out.append("title must be English and start with 'DV: ', 'RTL: ', 'PD: ' or 'DFT: '")
    if desc is None:
        out.append("missing --description")
    elif "$(" not in desc and "`" not in desc: # literal text only
        if not CJK_RE.search(desc):
            out.append("description must be in Chinese")
        missing = [s for s in SECTIONS if s not in desc]
        if missing:
            out.append("description lacks sections: " + ", ".join(missing))
    return out


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    cmd = (data.get("tool_input") or {}).get("command", "")
    bad = violations(cmd)
    if bad:
        print("MR rules (.claude/rules/gitlab-mr.md) violated: " + "; ".join(bad), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
