#!/bin/bash
set -e

# ponytail: start MCP SSE server + MCPO proxy alongside Flask app.
# Docker runs all three in one container — no systemd, no run.sh.
#
# The entrypoint owns the MCP/MCPO children and writes their PID files. The
# Flask /config/mcp-restart endpoint uses those files (and MCP_SUPERVISED) to
# ask us to restart them instead of spawning duplicates.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MCP_PID_FILE="$SCRIPT_DIR/.mcp_server.pid"
MCPO_PID_FILE="$SCRIPT_DIR/.mcpo.pid"
export MCP_SUPERVISED=1

cleanup() {
    echo "Shutting down…"
    kill $mcp_pid $mcpo_pid $flask_pid 2>/dev/null
    rm -f "$MCP_PID_FILE" "$MCPO_PID_FILE"
    wait 2>/dev/null
    exit 0
}
trap cleanup TERM INT

start_mcp() {
    echo "Starting MCP SSE server on :${MCP_SSE_PORT:-8765}…"
    python -m mtg.mcp_server --transport sse --port "${MCP_SSE_PORT:-8765}" --host "${MCP_HOST:-127.0.0.1}" &
    mcp_pid=$!
    printf '%s\n' "$mcp_pid" > "$MCP_PID_FILE"
}

start_mcpo() {
    echo "Starting MCPO proxy on :${MCPO_PORT:-8000}…"
    mcpo --type sse --port "${MCPO_PORT:-8000}" --name mtg-search -- "http://127.0.0.1:${MCP_SSE_PORT:-8765}/sse" &
    mcpo_pid=$!
    printf '%s\n' "$mcpo_pid" > "$MCPO_PID_FILE"
}

start_mcp
start_mcpo

echo "Starting Flask app on :${PORT:-5000}…"
python app.py &
flask_pid=$!

# ponytail: wait for all three; restart any that die.
# Flask is the primary — if it exits, shut everything down.
while true; do
    # A child exiting nonzero is expected (that is why we are here). Without
    # `|| true`, `set -e` would terminate the script before the restart checks.
    wait -n $mcp_pid $mcpo_pid $flask_pid || true
    if ! kill -0 $flask_pid 2>/dev/null; then
        echo "Flask died — shutting down."
        cleanup
    fi
    if ! kill -0 $mcp_pid 2>/dev/null; then
        echo "MCP SSE died — restarting…"
        start_mcp
    fi
    if ! kill -0 $mcpo_pid 2>/dev/null; then
        echo "MCPO proxy died — restarting…"
        start_mcpo
    fi
done
