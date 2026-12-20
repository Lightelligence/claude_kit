#!/bin/sh
# Start the kit for the selected project, independently of the checkout name.
set -eu
# This repo-local launcher must not follow PROJ_DIR inherited from another checkout.
PROJ_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd -- "$PROJ_DIR"
export PROJ_DIR
# This project's regression flow keys results by user and checkout directory.
REGRESSION_ROOT=${REGRESSION_ROOT:-/nfs/regression/${USER:?}/${PROJ_DIR##*/}}
export REGRESSION_ROOT
exec "${CLAUDE_KIT_PYTHON:-python3}" "$PROJ_DIR/.claude/scripts/kit_log_bridge.py" --project-root "$PROJ_DIR" --profile .claude/project.toml --tool-profile "${CLAUDE_KIT_TOOL_PROFILE:-compact}"
