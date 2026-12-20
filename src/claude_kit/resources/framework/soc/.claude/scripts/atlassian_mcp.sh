#!/usr/bin/env bash
# Launch the optional atlassian-dc MCP server (Confluence/Jira) without
# embedding site paths or personal credentials in the repository configuration.
#
# Mode 1 (repository-owned config): if the consumer checkout provides
#   <repo>/.claude/atlassian.env
# then personal input is restricted to JIRA_PERSONAL_TOKEN and
# CONFLUENCE_PERSONAL_TOKEN from ~/.ssh/mcp-atlassian.env, team URLs/TLS
# policy come from <repo>/.claude/atlassian.env, and the server runs inside
# <repo>/.claude/.runtime/atlassian via run_mcp_python.sh.
#
# Mode 2 (legacy standalone config): otherwise source MCP_ATLASSIAN_ENV_FILE
# (or ~/.ssh/mcp-atlassian.env / ~/.config/claude/mcp-atlassian.env) and exec
# MCP_ATLASSIAN_BIN / mcp-atlassian from PATH.
[ -n "${BASH_VERSION:-}" ] || exec bash "$0" "$@"
set +x
set -Eeuo pipefail

# Locate the consumer repository root from the logical invocation path without
# dereferencing the script symlink into third_party/claude_kit.
script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"
repo_root=""
for candidate in "${script_dir}/../.." "${script_dir}/.."; do
    if [[ -r "${candidate}/.claude/atlassian.env" ]]; then
        repo_root="$(CDPATH= cd -- "${candidate}" && pwd -P)"
        break
    fi
done

if [[ -n "${repo_root}" ]]; then
    env_file="$HOME/.ssh/mcp-atlassian.env"
    if [[ ! -r "${env_file}" ]]; then
        echo "atlassian-dc MCP: personal token file not readable: ${env_file}" >&2
        exit 2
    fi

    # Import only tokens. Old URLs, PATH changes and executable overrides in this
    # personal file cannot change the team's checked-in configuration.
    token_exports="$(
        # shellcheck disable=SC1090
        source "${env_file}" >/dev/null
        for name in JIRA_PERSONAL_TOKEN CONFLUENCE_PERSONAL_TOKEN; do
            printf 'export %s=%q\n' "$name" "${!name:-}"
        done
    )"
    # printf %q above emits shell-quoted values, never executable token contents.
    eval "${token_exports}"
    unset token_exports
    if [[ -z "${JIRA_PERSONAL_TOKEN}" && -z "${CONFLUENCE_PERSONAL_TOKEN}" ]]; then
        echo "atlassian-dc MCP: add your Jira or Confluence personal token to ${env_file}" >&2
        exit 2
    fi
    # shellcheck disable=SC1091
    source "${repo_root}/.claude/atlassian.env"

    unset MCP_ATLASSIAN_BIN MCP_ATLASSIAN_ENV_FILE
    unset SILICON_CREW_PYTHON SOC_MCP_PYTHON SILICON_CREW_BOOTSTRAP_PYTHON SOC_MCP_VENV
    export SILICON_CREW_MCP_VENV="${repo_root}/.claude/.runtime/atlassian"
    export PIP_NO_INPUT=1
    exec sh "${repo_root}/.claude/scripts/run_mcp_python.sh" \
        -c 'from mcp_atlassian import main; main()' "$@"
fi

env_file="${MCP_ATLASSIAN_ENV_FILE:-$HOME/.ssh/mcp-atlassian.env}"
if [[ ! -r "${env_file}" && -r "$HOME/.config/claude/mcp-atlassian.env" ]]; then
    # Fallback for engineers still using the historical location.
    env_file="$HOME/.config/claude/mcp-atlassian.env"
fi
if [[ ! -r "${env_file}" ]]; then
    echo "atlassian-dc MCP is disabled: credentials file not readable: ${env_file}" >&2
    exit 2
fi
# shellcheck disable=SC1090
source "${env_file}"

if [[ -z "${MCP_ATLASSIAN_BIN:-}" ]]; then
    MCP_ATLASSIAN_BIN="$(command -v mcp-atlassian || true)"
fi
if [[ -z "${MCP_ATLASSIAN_BIN}" ]]; then
    echo "atlassian-dc MCP cannot find the mcp-atlassian executable; install with: pip install mcp-atlassian" >&2
    exit 2
fi
exec "${MCP_ATLASSIAN_BIN}" "$@"
