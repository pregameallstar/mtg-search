"""MCP server process management helpers.

ponytail: subprocess + socket checks, no Flask dependency.
"""

import os
import socket
import signal
import time
import subprocess
import sys

# Config
MCP_SSE_PORT = int(os.environ.get("MCP_SSE_PORT", "8765"))
MCPO_PORT = int(os.environ.get("MCPO_PORT", "8000"))
# Bind to loopback unless the operator explicitly opts into LAN exposure.
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# ponytail: 0.0.0.0 is a bind address — users connect to 127.0.0.1 (local)
# or the machine's actual IP (remote). Display the loopback when unconfigured.
MCP_DISPLAY_HOST = "127.0.0.1" if MCP_HOST == "0.0.0.0" else MCP_HOST


def port_alive(port):
    """Check if a TCP port is accepting connections on localhost."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def read_pid(pid_file):
    """Return the integer PID stored in ``pid_file``, or None."""
    try:
        with open(pid_file) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError, OSError):
        return None


def pid_alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def stop_pid(pid_file):
    """SIGTERM the process named by ``pid_file``; return its old PID."""
    pid = read_pid(pid_file)
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass
    return pid


def wait_for_pid_restart(pid_file, old_pid, port=None, timeout=15.0):
    """Wait for a supervisor (docker-entrypoint) to write a new live PID."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = read_pid(pid_file)
        if pid and pid != old_pid and pid_alive(pid):
            if port is None or port_alive(port):
                return pid
        time.sleep(0.2)
    return None


def restart_mcp(transport, port, pid_file, log_file, host=MCP_HOST):
    """Kill existing MCP process by PID file, then re-launch.

    The child is launched as ``python -m mtg.mcp_server`` from the project root.
    Running ``mtg/mcp_server.py`` directly (the old behavior) put ``mtg/`` on
    sys.path and made ``import mtg`` fail; running from ``mtg/`` also made the
    relative database/deck paths point at the wrong directory.

    When ``MCP_SUPERVISED=1`` (set by docker-entrypoint.sh) the entrypoint owns
    the children and writes/refreshes their PID files. This function only asks
    the supervisor to restart them; spawning a second process here would race
    the supervisor and duplicate the listener.

    Returns the new process PID. Raises RuntimeError if the child exits
    immediately, so the config route does not report a false success.
    """
    old_pid = stop_pid(pid_file)
    if old_pid:
        time.sleep(0.5)

    if os.environ.get("MCP_SUPERVISED") == "1":
        pid = wait_for_pid_restart(pid_file, old_pid, port)
        if not pid:
            raise RuntimeError(
                "The container supervisor did not restart the MCP server. "
                "Check the container logs and .mcp_server.pid."
            )
        return pid

    with open(log_file, "a") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "mtg.mcp_server", "--transport", transport,
             "--port", str(port), "--host", host],
            cwd=PROJECT_ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    # Give an import/config failure a moment to surface before claiming success.
    time.sleep(0.5)
    exit_code = proc.poll()
    if exit_code is not None:
        tail = ""
        try:
            with open(log_file, "r", errors="replace") as f:
                tail = "".join(f.readlines()[-8:]).strip()
        except OSError:
            pass
        raise RuntimeError(
            f"MCP process exited immediately (code {exit_code})."
            + (f" Log tail: {tail}" if tail else "")
        )

    with open(pid_file, "w") as f:
        f.write(str(proc.pid))
    return proc.pid
