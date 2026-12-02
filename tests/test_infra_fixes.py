"""Infrastructure/security regressions from the QA deep-dive (I-series)."""

from __future__ import annotations

import io
import json
import stat
from pathlib import Path

import pytest

import app as app_module
from mtg import images, mcp_control
from mtg.blueprints import decks as decks_module

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_entrypoint_owns_and_refreshes_mcp_pid_files():
    script = (REPO_ROOT / "docker-entrypoint.sh").read_text()
    assert "MCP_SUPERVISED=1" in script
    assert 'MCP_PID_FILE="$SCRIPT_DIR/.mcp_server.pid"' in script
    assert 'MCPO_PID_FILE="$SCRIPT_DIR/.mcpo.pid"' in script
    # Both initial start and the respawn loop must use the helpers that write
    # the PID files.
    assert script.count("start_mcp\n") >= 2
    assert script.count("start_mcpo\n") >= 2
    assert '> "$MCP_PID_FILE"' in script
    assert '> "$MCPO_PID_FILE"' in script


def test_supervised_restart_waits_instead_of_spawning(monkeypatch):
    monkeypatch.setenv("MCP_SUPERVISED", "1")
    monkeypatch.setattr(mcp_control, "stop_pid", lambda pid_file: 111)
    monkeypatch.setattr(
        mcp_control, "wait_for_pid_restart", lambda *a, **k: 222
    )
    monkeypatch.setattr(
        mcp_control.subprocess,
        "Popen",
        lambda *a, **k: pytest.fail("supervised restart must not spawn"),
    )

    assert mcp_control.restart_mcp(
        "sse", 8765, "/tmp/none.pid", "/tmp/none.log"
    ) == 222


def test_supervised_restart_reports_supervisor_failure(monkeypatch):
    monkeypatch.setenv("MCP_SUPERVISED", "1")
    monkeypatch.setattr(mcp_control, "stop_pid", lambda pid_file: 111)
    monkeypatch.setattr(mcp_control, "wait_for_pid_restart", lambda *a, **k: None)

    with pytest.raises(RuntimeError, match="supervisor"):
        mcp_control.restart_mcp(
            "sse", 8765, "/tmp/none.pid", "/tmp/none.log"
        )


def test_secret_key_is_owner_only():
    key_path = REPO_ROOT / ".secret_key"
    assert key_path.is_file(), "importing app should create/persist a key"
    mode = stat.S_IMODE(key_path.stat().st_mode)
    assert mode == 0o600


def test_image_cache_write_is_atomic(tmp_path, monkeypatch):
    class Response:
        def __init__(self, data):
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return self._data

    monkeypatch.setattr(
        images, "urlopen", lambda request, timeout: Response(b"image-bytes")
    )
    scryfall_id = "00000000-0000-0000-0000-000000000001"
    path = images.fetch_scryfall_image(
        str(tmp_path), scryfall_id, "small", "front"
    )
    assert path is not None
    assert Path(path).read_bytes() == b"image-bytes"
    assert not list(tmp_path.rglob("*.tmp"))


def test_ingest_error_does_not_leak_traceback(monkeypatch):
    from mtg import ingest
    from mtg.blueprints import config as config_module

    monkeypatch.setattr(config_module, "_same_origin_request", lambda: True)
    monkeypatch.setattr(config_module, "_csrf_ok", lambda: True)

    def boom(*args, **kwargs):
        raise RuntimeError("secret internal path /app/mtg/ingest.py")

    monkeypatch.setattr(ingest, "process_upload", boom)
    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()
    response = client.post(
        "/config/ingest",
        data={"database": (io.BytesIO(b"not a db"), "dump.sqlite")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == (
        "Database ingest failed. Check the server log for details."
    )
    assert "traceback" not in payload
    assert "secret internal path" not in json.dumps(payload)


def test_mutating_request_rejects_cross_origin(tmp_path, monkeypatch):
    monkeypatch.setattr(decks_module, "DECKS_DIR", str(tmp_path))
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as client:
        denied = client.post(
            "/api/deck/save",
            json={"name": "Origin Test", "cards": []},
            headers={"Origin": "https://evil.example"},
        )
        assert denied.status_code == 403

        allowed = client.post(
            "/api/deck/save",
            json={"name": "Origin Test", "cards": []},
            headers={"Origin": "http://localhost"},
        )
        assert allowed.status_code == 200


def test_pricing_fetch_uses_bounded_worker_pool(monkeypatch):
    from mtg.blueprints import pricing

    seen_workers = []

    class FakePool:
        def __init__(self, max_workers=None):
            seen_workers.append(max_workers)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def map(self, fn, items):
            return [fn(item) for item in items]

    monkeypatch.setattr(pricing, "ThreadPoolExecutor", FakePool)
    monkeypatch.setattr(
        pricing, "_get_prices", lambda sid: ({"usd": "1.00"}, False)
    )
    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()
    ids = [
        f"00000000-0000-0000-0000-{index:012d}" for index in range(20)
    ]
    response = client.post(
        "/api/pricing/fetch", json={"scryfallIds": ids}
    )
    assert response.status_code == 200
    assert len(response.get_json()["prices"]) == 20
    assert seen_workers == [min(pricing.MAX_FETCH_WORKERS, len(ids))]
    assert seen_workers[0] > 1


def test_http_transport_keeps_rebinding_protection(monkeypatch):
    from mtg import mcp_server

    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("MCP_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("MCP_CORS_ORIGINS", raising=False)
    settings = mcp_server._http_transport_security("127.0.0.1")
    assert settings.enable_dns_rebinding_protection is True
    assert any(host.startswith("127.0.0.1:") for host in settings.allowed_hosts)
    assert any(origin.startswith("http://localhost:") for origin in settings.allowed_origins)

    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "192.168.1.20:8765")
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "http://192.168.1.20:3000")
    lan = mcp_server._http_transport_security("0.0.0.0")
    assert lan.allowed_hosts == ["192.168.1.20:8765"]
    assert lan.allowed_origins == ["http://192.168.1.20:3000"]
    assert lan.enable_dns_rebinding_protection is True
