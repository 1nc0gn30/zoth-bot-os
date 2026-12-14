#!/usr/bin/env python3
"""
Comprehensive end-to-end tests for Zoth Bot OS (server.py + sibling modules).
Runs an isolated ThreadingHTTPServer on an ephemeral port with ZOTH_BOT_TEST_MODE=1.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import server as bot_server  # noqa: E402


def _http_json(
    base_url: str,
    path: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    url = f"{base_url}{path}"
    data = None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw


@pytest.fixture(scope="module")
def live_server(tmp_path_factory: pytest.TempPathFactory) -> str:
    prev_test_mode = os.environ.get("ZOTH_BOT_TEST_MODE")
    prev_reg = os.environ.get("ZOTH_BOT_REGISTRY_FILE")
    os.environ["ZOTH_BOT_TEST_MODE"] = "1"
    os.environ["ZOTH_BOT_REGISTRY_FILE"] = str(tmp_path_factory.mktemp("bots") / "project_bots.json")
    bot_server.ensure_dirs()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), bot_server.ZothBotHandler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2.0)
        if prev_test_mode is None:
            os.environ.pop("ZOTH_BOT_TEST_MODE", None)
        else:
            os.environ["ZOTH_BOT_TEST_MODE"] = prev_test_mode
        if prev_reg is None:
            os.environ.pop("ZOTH_BOT_REGISTRY_FILE", None)
        else:
            os.environ["ZOTH_BOT_REGISTRY_FILE"] = prev_reg


def test_health_endpoint(live_server: str) -> None:
    status, data = _http_json(live_server, "/health")
    assert status == 200
    assert data["ok"] is True
    assert data["service"] == "zoth-bot-os"
    assert data["version"] == "2.4.0"
    assert "tailscale_url" in data


def test_models_endpoint(live_server: str) -> None:
    status, data = _http_json(live_server, "/api/models")
    assert status == 200
    assert isinstance(data.get("hermes"), list) and len(data["hermes"]) > 0
    assert isinstance(data.get("agy"), list) and len(data["agy"]) > 0
    assert isinstance(data.get("cove"), list) and len(data["cove"]) > 0
    assert isinstance(data.get("providers"), dict)
    assert data.get("default_hermes")
    assert data.get("default_agy")
    assert data.get("default_cove")


@pytest.mark.parametrize("endpoint", ["/api/chat/run", "/api/chat"])
def test_chat_run_and_sse_stream_in_test_mode(live_server: str, endpoint: str) -> None:
    status, data = _http_json(
        live_server,
        endpoint,
        method="POST",
        body={
            "engine": "hermes",
            "model": "gemini-3.8-flash-high",
            "prompt": "Ping Zoth Bot OS test mode",
        },
    )
    assert status == 202
    assert data["ok"] is True
    job_id = data["job_id"]
    assert job_id
    assert data["stream_url"] == f"/api/chat/stream/{job_id}"

    # Read SSE stream to completion
    stream_url = f"{live_server}{data['stream_url']}"
    events: list[tuple[str, dict[str, Any]]] = []
    with urllib.request.urlopen(stream_url, timeout=10.0) as resp:
        assert resp.status == 200
        assert "text/event-stream" in resp.headers.get("Content-Type", "")
        current_event = "message"
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = json.loads(line.split(":", 1)[1].strip())
                events.append((current_event, payload))

    event_types = [ev for ev, _ in events]
    assert "chunk" in event_types
    assert "done" in event_types
    combined_text = "".join(p.get("text", "") for ev, p in events if ev == "chunk")
    assert "[TEST MODE | hermes]" in combined_text
    assert "Ping Zoth Bot OS test mode" in combined_text

    # Verify job appears in /api/chat/jobs
    j_status, j_data = _http_json(live_server, "/api/chat/jobs")
    assert j_status == 200
    assert any(j["job_id"] == job_id for j in j_data["jobs"])


def test_uploads_json_and_multipart(live_server: str) -> None:
    # 1. JSON base64 upload
    sample_bytes = b"zoth-bot-os-json-upload"
    status, data = _http_json(
        live_server,
        "/api/uploads",
        method="POST",
        body={
            "filename": "hello.txt",
            "data_base64": base64.b64encode(sample_bytes).decode("ascii"),
        },
    )
    assert status == 201
    assert data["ok"] is True
    assert data["size"] == len(sample_bytes)
    uploaded_path = Path(data["path"])
    assert uploaded_path.is_file()
    try:
        # Fetch back via /uploads/<filename>
        with urllib.request.urlopen(f"{live_server}{data['url']}", timeout=5.0) as resp:
            assert resp.status == 200
            assert resp.read() == sample_bytes
    finally:
        uploaded_path.unlink(missing_ok=True)

    # 2. Multipart/form-data upload (as sent by browser FormData)
    boundary = "----ZothBotTestBoundary7MA4YWxkTrZu0gW"
    mp_bytes = b"zoth-bot-os-multipart-upload"
    mp_body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="photo.bin"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8") + mp_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    req = urllib.request.Request(
        f"{live_server}/api/uploads",
        data=mp_body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        assert resp.status == 201
        mp_data = json.loads(resp.read().decode("utf-8"))
    assert mp_data["ok"] is True
    assert mp_data["size"] == len(mp_bytes)
    mp_path = Path(mp_data["path"])
    assert mp_path.is_file()
    mp_path.unlink(missing_ok=True)


def test_social_endpoints(live_server: str) -> None:
    p_status, p_data = _http_json(live_server, "/api/social/profiles")
    assert p_status == 200
    assert p_data["ok"] is True
    assert "profiles" in p_data
    for plat in ("instagram", "youtube", "x"):
        assert plat in p_data["profiles"]

    pb_status, pb_data = _http_json(live_server, "/api/social/playbooks")
    assert pb_status == 200
    assert pb_data["ok"] is True
    assert isinstance(pb_data.get("playbooks"), list)

    # Save -> Get -> Delete ephemeral test playbook
    slug = f"pytest-ephemeral-{int(time.time())}"
    save_status, save_data = _http_json(
        live_server,
        "/api/social/playbooks",
        method="POST",
        body={
            "slug": slug,
            "name": "Pytest Ephemeral Flow",
            "platform": "x",
            "start_url": "https://x.com",
            "steps": [{"action": "navigate", "url": "https://x.com"}],
        },
    )
    assert save_status == 200
    assert save_data["ok"] is True

    try:
        get_status, get_data = _http_json(live_server, f"/api/social/playbooks/{slug}")
        assert get_status == 200
        assert get_data["ok"] is True
        assert get_data["playbook"]["slug"] == slug
    finally:
        del_status, del_data = _http_json(live_server, f"/api/social/playbooks/{slug}", method="DELETE")
        assert del_status == 200
        assert del_data["ok"] is True


def test_cove_endpoints(live_server: str) -> None:
    st_code, st_data = _http_json(live_server, "/api/cove/status?sites=0")
    assert st_code == 200
    assert st_data["ok"] is True
    assert st_data["agent"] == "Cove"
    assert "knowledge" in st_data

    s_code, s_data = _http_json(live_server, "/api/cove/search?q=netlify&limit=3")
    assert s_code == 200
    assert s_data["ok"] is True
    assert isinstance(s_data.get("results"), list)

    d_code, d_data = _http_json(live_server, "/api/cove/docs")
    assert d_code == 200
    assert d_data["ok"] is True
    assert isinstance(d_data.get("docs"), list)


def test_system_status_endpoint(live_server: str) -> None:
    status, data = _http_json(live_server, "/api/system/status")
    assert status == 200
    assert data["ok"] is True
    assert data["service"] == "zoth-bot-os"
    assert data["version"] == "2.4.0"
    assert isinstance(data.get("services"), list) and len(data["services"]) >= 5
    assert isinstance(data.get("modules"), dict)
    assert data["modules"]["social_engine"] is True
    assert data["modules"]["social_scheduler"] is True
    assert data["modules"]["cove_bridge"] is True
    assert data["modules"]["thread_store"] is True
    assert "zoth_comfy" in data


def test_head_health_and_manifest(live_server: str) -> None:
    # HEAD /health -> 200 OK with Content-Length and empty body
    req_health = urllib.request.Request(f"{live_server}/health", method="HEAD")
    with urllib.request.urlopen(req_health, timeout=5.0) as resp:
        assert resp.status == 200
        assert "application/json" in resp.headers.get("Content-Type", "")
        assert int(resp.headers.get("Content-Length", "0")) > 0
        assert resp.read() == b""

    # HEAD /manifest.json -> 200 OK with exact file Content-Length and empty body
    manifest_file = REPO_ROOT / "public" / "manifest.json"
    assert manifest_file.is_file()
    req_manifest = urllib.request.Request(f"{live_server}/manifest.json", method="HEAD")
    with urllib.request.urlopen(req_manifest, timeout=5.0) as resp:
        assert resp.status == 200
        assert int(resp.headers.get("Content-Length", "0")) == manifest_file.stat().st_size
        assert resp.read() == b""


def test_comfy_status_and_dry_run_render(live_server: str) -> None:
    st_code, st_data = _http_json(live_server, "/api/comfy/status")
    assert st_code == 200
    assert st_data["ok"] is True
    assert st_data["available"] is True
    assert isinstance(st_data.get("presets"), dict)
    assert "hero-specimen" in st_data["presets"]
    assert isinstance(st_data.get("preset_names"), list)

    r_code, r_data = _http_json(
        live_server,
        "/api/comfy/render",
        method="POST",
        body={
            "workflow": "hero-specimen",
            "prompt": "Obsidian glass monolith with warm gold rim lighting",
            "seed": 42,
            "width": 1024,
            "height": 1024,
            "dry_run": True,
        },
    )
    assert r_code == 200
    assert r_data["ok"] is True
    assert r_data["dry_run"] is True
    assert r_data["workflow"] == "hero-specimen"
    assert isinstance(r_data.get("result"), dict)
    assert r_data["result"].get("dry_run") is True
    assert isinstance(r_data["result"].get("prompt_graph"), dict)


def test_social_runs_endpoint(live_server: str) -> None:
    status, data = _http_json(live_server, "/api/social/runs")
    assert status == 200
    assert data["ok"] is True
    assert isinstance(data.get("runs"), list)


def test_social_x_direct_defaults_to_dry_run(live_server: str) -> None:
    # Using an invalid handle guarantees no live tweet can ever be sent while verifying proxy + dry_run default
    status, data = _http_json(
        live_server,
        "/api/social/x-direct",
        method="POST",
        body={"handle": "invalid handle!", "text": "Pytest dry-run safety check"},
    )
    assert status in (400, 502)
    assert isinstance(data, dict)
    assert data.get("dry_run") is True


def test_social_schedule_crud_isolated(
    live_server: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import social_scheduler

    isolated_file = tmp_path / "scheduled_jobs.json"
    monkeypatch.setattr(social_scheduler, "SCHEDULE_FILE", isolated_file)

    # 1. Initially empty
    st0, d0 = _http_json(live_server, "/api/social/schedule")
    assert st0 == 200
    assert d0["ok"] is True
    assert d0["count"] == 0
    assert d0["jobs"] == []

    # 2. Create scheduled playbook job
    st1, d1 = _http_json(
        live_server,
        "/api/social/schedule",
        method="POST",
        body={
            "slug": "x-post-launch",
            "platform": "x",
            "run_at_iso": "2099-01-01T12:00:00Z",
            "vars": {"caption": "Scheduled test drop"},
            "mode": "playbook",
        },
    )
    assert st1 == 201
    assert d1["ok"] is True
    job_id = d1["id"]
    assert job_id.startswith("sched_")
    assert d1["job"]["status"] == "scheduled"
    assert d1["job"]["slug"] == "x-post-launch"
    assert d1["job"]["mode"] == "playbook"
    assert isolated_file.is_file()

    # 3. Validation error for invalid mode
    st_bad, d_bad = _http_json(
        live_server,
        "/api/social/schedule",
        method="POST",
        body={"slug": "x", "run_at_iso": "2099-01-01T12:00:00Z", "mode": "shell"},
    )
    assert st_bad == 400
    assert d_bad["ok"] is False

    # 4. List shows created job
    st2, d2 = _http_json(live_server, "/api/social/schedule")
    assert st2 == 200
    assert d2["count"] == 1
    assert d2["jobs"][0]["id"] == job_id

    # 5. Cancel via DELETE
    st3, d3 = _http_json(live_server, f"/api/social/schedule/{job_id}", method="DELETE")
    assert st3 == 200
    assert d3["ok"] is True
    assert d3["status"] == "cancelled"
    assert d3["job"]["status"] == "cancelled"

    # 6. Deleting missing id -> 404
    st4, d4 = _http_json(live_server, "/api/social/schedule/sched_does_not_exist", method="DELETE")
    assert st4 == 404
    assert d4["ok"] is False


def test_system_telemetry_endpoint(live_server: str) -> None:
    status, data = _http_json(live_server, "/api/system/telemetry")
    assert status == 200
    assert data["ok"] is True
    assert data["version"] == "2.4.0"
    assert isinstance(data.get("ram"), dict)
    assert data["ram"]["available"] is True
    assert data["ram"]["total_mb"] > 0
    assert isinstance(data.get("disk"), dict)
    assert data["disk"]["available"] is True
    assert data["disk"]["total_gb"] > 0
    assert isinstance(data.get("cpu"), dict)
    assert "available" in data["cpu"]
    assert isinstance(data.get("gpu"), dict)
    assert "available" in data["gpu"]


def test_system_action_rejects_unknown(live_server: str) -> None:
    st1, d1 = _http_json(
        live_server,
        "/api/system/action",
        method="POST",
        body={"action": "rm -rf /"},
    )
    assert st1 == 400
    assert d1["ok"] is False
    assert d1["error"] == "unknown_action"
    assert set(d1["allowed_actions"]) == {
        "sync-vault",
        "restart-autobot",
        "restart-bolt",
        "restart-orchestrator",
        "restart-studio",
        "stop-grok-bot",
    }

    st2, d2 = _http_json(
        live_server,
        "/api/system/action",
        method="POST",
        body={},
    )
    assert st2 == 400
    assert d2["ok"] is False


def test_threads_crud_isolated(
    live_server: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    isolated_threads = tmp_path / "threads.json"
    monkeypatch.setenv("ZOTH_BOT_THREADS_FILE", str(isolated_threads))

    # 1. Initially empty
    st0, d0 = _http_json(live_server, "/api/threads")
    assert st0 == 200
    assert d0["ok"] is True
    assert d0["count"] == 0
    assert d0["threads"] == []

    # 2. Create a synced thread
    st1, d1 = _http_json(
        live_server,
        "/api/threads",
        method="POST",
        body={
            "title": "Desktop to Phone Sync Test",
            "engine": "hermes",
            "model": "gemini-3.8-flash-high",
            "messages": [
                {"id": "u-1", "role": "user", "engine": "hermes", "text": "Check fleet health"},
                {"id": "a-1", "role": "assistant", "engine": "hermes", "text": "All daemons operational."},
            ],
        },
    )
    assert st1 == 201
    assert d1["ok"] is True
    assert d1["created"] is True
    tid = d1["id"]
    assert tid.startswith("thr_")
    assert d1["thread"]["message_count"] == 2
    assert isolated_threads.is_file()

    # 3. List returns summary metadata
    st2, d2 = _http_json(live_server, "/api/threads")
    assert st2 == 200
    assert d2["count"] == 1
    row = d2["threads"][0]
    assert row["id"] == tid
    assert row["title"] == "Desktop to Phone Sync Test"
    assert row["engine"] == "hermes"
    assert row["model"] == "gemini-3.8-flash-high"
    assert row["message_count"] == 2
    assert row["updated_at"]

    # 4. Get full thread with messages
    st3, d3 = _http_json(live_server, f"/api/threads/{tid}")
    assert st3 == 200
    assert d3["ok"] is True
    assert len(d3["thread"]["messages"]) == 2
    assert d3["thread"]["messages"][0]["text"] == "Check fleet health"

    # 5. Upsert existing thread with new message
    st4, d4 = _http_json(
        live_server,
        "/api/threads",
        method="POST",
        body={
            "id": tid,
            "title": "Updated Sync Thread",
            "engine": "agy",
            "model": "claude-opus-4-6-thinking",
            "messages": [
                {"id": "u-1", "role": "user", "engine": "hermes", "text": "Check fleet health"},
                {"id": "a-1", "role": "assistant", "engine": "hermes", "text": "All daemons operational."},
                {"id": "u-2", "role": "user", "engine": "agy", "text": "Summarize Cove sites"},
            ],
        },
    )
    assert st4 == 200
    assert d4["created"] is False
    assert d4["thread"]["title"] == "Updated Sync Thread"
    assert d4["thread"]["engine"] == "agy"
    assert d4["thread"]["message_count"] == 3

    # 6. Delete thread
    st5, d5 = _http_json(live_server, f"/api/threads/{tid}", method="DELETE")
    assert st5 == 200
    assert d5["ok"] is True
    assert d5["deleted"] is True

    # 7. Subsequent GET & DELETE return 404
    st6, _ = _http_json(live_server, f"/api/threads/{tid}")
    assert st6 == 404
    st7, _ = _http_json(live_server, f"/api/threads/{tid}", method="DELETE")
    assert st7 == 404


def test_macros_list_endpoint(live_server: str) -> None:
    st, data = _http_json(live_server, "/api/macros")
    assert st == 200
    assert data["ok"] is True
    assert data["version"] == "2.4.0"
    ids = {m["id"] for m in data["macros"]}
    assert ids == {"fleet-health", "cove-summary", "social-queue", "comfy-status", "bolt-status", "bots-summary", "autobot-governor"}


def test_macros_run_fleet_health_and_comfy(live_server: str) -> None:
    st1, d1 = _http_json(live_server, "/api/macros/run", method="POST", body={"id": "fleet-health"})
    assert st1 == 200
    assert d1["ok"] is True
    assert d1["macro_id"] == "fleet-health"
    service_ids = {s["id"] for s in d1["data"]["services"]}
    assert {"zoth-bot-os", "chronicle-vault", "zoth-studio"}.issubset(service_ids)
    assert "telemetry" in d1["data"]
    assert isinstance(d1.get("metrics"), list) and len(d1["metrics"]) >= 4

    st2, d2 = _http_json(live_server, "/api/macros/run", method="POST", body={"id": "comfy-status"})
    assert st2 == 200
    assert d2["ok"] is True
    assert d2["macro_id"] == "comfy-status"
    assert d2["data"]["available"] is True
    assert isinstance(d2["data"].get("presets"), list)


def test_macros_run_cove_and_social_queue(
    live_server: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import social_scheduler

    isolated_file = tmp_path / "macro_sched.json"
    monkeypatch.setattr(social_scheduler, "SCHEDULE_FILE", isolated_file)

    social_scheduler.add_scheduled(
        slug="x-release-drop",
        platform="x",
        run_at_iso="2099-05-01T15:30:00Z",
        vars_dict={"caption": "v1.4.0 live"},
        mode="playbook",
    )

    st1, d1 = _http_json(live_server, "/api/macros/run", method="POST", body={"id": "social-queue"})
    assert st1 == 200
    assert d1["ok"] is True
    assert d1["macro_id"] == "social-queue"
    assert d1["data"]["scheduled_count"] == 1
    assert d1["data"]["next_due"]["slug"] == "x-release-drop"

    st2, d2 = _http_json(live_server, "/api/macros/run", method="POST", body={"id": "cove-summary"})
    assert st2 == 200
    assert d2["ok"] is True
    assert d2["macro_id"] == "cove-summary"
    assert isinstance(d2["data"]["kb_doc_count"], int)
    assert isinstance(d2["data"]["netlify_site_count"], int)


def test_macros_run_rejects_unknown(live_server: str) -> None:
    st1, d1 = _http_json(live_server, "/api/macros/run", method="POST", body={"id": "drop-tables"})
    assert st1 == 400
    assert d1["ok"] is False
    assert d1["error"] == "unknown_macro"
    assert set(d1["allowed_macros"]) == {
        "fleet-health",
        "cove-summary",
        "social-queue",
        "comfy-status",
        "bolt-status",
        "bots-summary",
        "autobot-governor",
    }

    st2, d2 = _http_json(live_server, "/api/macros/run", method="POST", body={})
    assert st2 == 400
    assert d2["ok"] is False


def test_project_bots_crud_and_tagged_memories(live_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOTH_BOT_REGISTRY_FILE", str(tmp_path / "project_bots.json"))

    # Create a dedicated Project Bot
    st, data = _http_json(
        live_server,
        "/api/bots",
        method="POST",
        body={
            "name": "Coastal Curb",
            "domain": "coastalcurb.com",
            "tagline": "Virginia Beach bin valet",
            "initial_memory": "Canonical phone is (757) 295-8829.",
        },
    )
    assert st == 201
    bot = data["bot"]
    assert bot["id"] == "coastal-curb"
    assert bot["memory_tag"] == "bot:coastal-curb"
    assert bot["memory_count"] == 1

    # Add a tagged decision memory and search it
    mst, mdata = _http_json(
        live_server,
        "/api/bots/coastal-curb/memories",
        method="POST",
        body={"content": "Keep pure curb. wordmark logo untouched.", "kind": "decision", "pinned": True},
    )
    assert mst == 201
    mem_id = mdata["memory"]["id"]
    assert mdata["memory"]["tag"] == "bot:coastal-curb"

    sst, sdata = _http_json(live_server, "/api/bots/coastal-curb/memories?q=wordmark")
    assert sst == 200
    assert any(m["id"] == mem_id for m in sdata["memories"])

    # Pin toggle + vault sync + delete memory + delete bot
    pst, pdata = _http_json(live_server, f"/api/bots/coastal-curb/memories/{mem_id}/pin", method="POST", body={})
    assert pst == 200
    assert pdata["memory"]["pinned"] is False

    vst, vdata = _http_json(live_server, "/api/bots/coastal-curb/sync-vault", method="POST", body={})
    assert vst == 200
    assert vdata["ok"] is True
    assert vdata["memory_tag"] == "bot:coastal-curb"
    assert Path(vdata["note_path"]).is_file()

    dst, ddata = _http_json(live_server, f"/api/bots/coastal-curb/memories/{mem_id}", method="DELETE")
    assert dst == 200 and ddata["deleted"] is True

    bdst, bddata = _http_json(live_server, "/api/bots/coastal-curb", method="DELETE")
    assert bdst == 200 and bddata["deleted"] is True


def test_auto_bot_creation_and_memory_injection_on_chat(
    live_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ZOTH_BOT_REGISTRY_FILE", str(tmp_path / "autobot.json"))

    st, data = _http_json(
        live_server,
        "/api/chat/run",
        method="POST",
        body={
            "engine": "hermes",
            "prompt": "Build a Netlify website landing page and SEO schema for domain harborlineautospa.com",
            "auto_bot": True,
        },
    )
    assert st == 202
    assert data["auto_bot_event"] is not None
    assert data["auto_bot_event"]["event"] == "auto_created"
    created_bot = data["bot"]
    assert created_bot["memory_tag"].startswith("bot:")
    assert data["bot_context"]["memories_injected"] >= 1

    # Wait briefly for test-mode job completion and confirm auto-tagged memory persisted
    time.sleep(0.6)
    bst, bdata = _http_json(live_server, f"/api/bots/{created_bot['id']}/memories")
    assert bst == 200
    assert any(m["kind"] == "auto" and m["tag"] == created_bot["memory_tag"] for m in bdata["memories"])


def test_bolt_local_business_oneshot_factory_and_preview(
    live_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ZOTH_BOT_REGISTRY_FILE", str(tmp_path / "bolt_bots.json"))
    monkeypatch.setenv("ZOTH_BOLT_SITES_DIR", str(tmp_path / "bolt-sites"))

    st, data = _http_json(
        live_server,
        "/api/bolt/local-business",
        method="POST",
        body={
            "companyName": "Atlantic Breeze HVAC",
            "tagline": "Same-day coastal heating & cooling repair in Virginia Beach.",
            "primaryColor": "#123A6F",
            "accentColor": "#E85D3F",
            "category": "trades",
            "city": "Virginia Beach, VA",
            "zip": "23451",
            "phone": "7572958829",
            "deploy": True,
            "auto_create_bot": True,
        },
    )
    assert st == 201
    assert data["ok"] is True
    assert data["slug"] == "atlantic-breeze-hvac"
    assert "index.html" in data["files"]
    assert "netlify.toml" in data["files"]
    assert data["live_url"].startswith("https://")
    assert data["bot"]["id"] == "atlantic-breeze-hvac"
    assert data["bot"]["memory_tag"] == "bot:atlantic-breeze-hvac"
    if data.get("has_flyer"):
        assert "flyer.html" in data["files"]
        with urllib.request.urlopen(f"{live_server}{data['flyer_url']}", timeout=5.0) as fresp:
            assert fresp.status == 200
            assert "Atlantic Breeze HVAC" in fresp.read().decode("utf-8", errors="replace")

    bst, bstatus = _http_json(live_server, "/api/bolt/status")
    assert bst == 200 and bstatus["ok"] is True
    assert bstatus["bolt"]["tailscale_url"].startswith("https://")

    # Verify live local preview route serves the generated HTML
    with urllib.request.urlopen(f"{live_server}{data['preview_url']}", timeout=5.0) as resp:
        assert resp.status == 200
        html = resp.read().decode("utf-8", errors="replace")
        assert "Atlantic Breeze HVAC" in html

    # Verify quick macros for bolt-status & bots-summary
    for mid in ("bolt-status", "bots-summary"):
        mst, mdata = _http_json(live_server, "/api/macros/run", method="POST", body={"id": mid})
        assert mst == 200 and mdata["ok"] is True


def test_agy_full_model_catalog_and_conflict_free_effort(live_server: str) -> None:
    import agent_runner

    st, data = _http_json(live_server, "/api/models")
    assert st == 200
    assert len(data["agy"]) >= 25
    assert isinstance(data.get("agy_families"), dict)
    assert "Gemini 4 Neon" in data["agy_families"]
    assert isinstance(data.get("agy_options"), dict)

    # Suffixed model + conflicting effort swaps to matching sibling variant with NO --effort flag
    m1, e1 = agent_runner.resolve_agy_model_and_effort("claude-sonnet-5-5-high", "medium")
    assert m1 == "claude-sonnet-5-5-medium"
    assert e1 == ""

    # Auto effort keeps exact model and omits --effort
    m2, e2 = agent_runner.resolve_agy_model_and_effort("gemini-4-neon-high", "auto")
    assert m2 == "gemini-4-neon-high"
    assert e2 == ""

    # Unsuffixed model passes --effort cleanly
    m3, e3 = agent_runner.resolve_agy_model_and_effort("gemini-pro-orchestrator", "high")
    assert m3 == "gemini-pro-orchestrator"
    assert e3 == "high"

    # Verify AGY step_update streaming + non-duplicated result + Hermes dedupe
    runner = agent_runner.AgentRunner()
    job_agy = agent_runner.AgentJob(job_id="t1", engine="agy", model="gemini-4-neon-high")
    runner._handle_stream_line(
        job_agy,
        json.dumps({"event": "step_update", "step_update": {"conversation_id": "conv-123", "step_type": "agent_response", "text_delta": "Hello "}}),
    )
    runner._handle_stream_line(
        job_agy,
        json.dumps({"event": "step_update", "step_update": {"conversation_id": "conv-123", "step_type": "agent_response", "text_delta": "AGY"}}),
    )
    runner._handle_stream_line(
        job_agy,
        json.dumps({"event": "result", "result": {"conversation_id": "conv-123", "status": "SUCCESS", "response": "Hello AGY", "usage": {"total_tokens": 99}}}),
    )
    agy_chunks = "".join(ev["text"] for ev in job_agy.events if ev["type"] == "chunk")
    assert agy_chunks == "Hello AGY"
    assert job_agy.resolved_session_id == "conv-123"
    assert job_agy.usage.get("total_tokens") == 99

    job_h = agent_runner.AgentJob(job_id="t2", engine="hermes", model="gemini-3.8-flash-high")
    runner._handle_stream_line(job_h, "Session: local-abc123")
    runner._handle_stream_line(job_h, json.dumps({"type": "text", "text": "Ready."}))
    runner._handle_stream_line(job_h, json.dumps({"type": "result", "session_id": "local-abc123", "text": "Ready."}))
    h_chunks = "".join(ev["text"] for ev in job_h.events if ev["type"] == "chunk")
    assert h_chunks == "Ready."
    assert job_h.resolved_session_id == "local-abc123"


def _raw_request(port: int, method: str, path: str, headers: dict) -> tuple[int, dict]:
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest(method, path, skip_host=True)
    for k, v in headers.items():
        conn.putheader(k, v)
    conn.endheaders()
    resp = conn.getresponse()
    body = resp.read()
    out = (resp.status, dict(resp.getheaders()))
    conn.close()
    return out


def test_host_allowlist_blocks_evil_host(live_server: str) -> None:
    port = int(live_server.rsplit(":", 1)[1])
    code, _ = _raw_request(port, "GET", "/health", {"Host": "evil.example.com"})
    assert code == 403
    code, _ = _raw_request(port, "GET", "/api/threads", {"Host": "169.254.169.254"})
    assert code == 403
    code, _ = _raw_request(port, "GET", "/health", {"Host": "zothos.tailb0828c.ts.net:8190"})
    assert code == 200
    # Tailnet CGNAT range explicitly allowed; other private ranges are not.
    code, _ = _raw_request(port, "GET", "/health", {"Host": "100.99.99.99:8190"})
    assert code == 200
    code, _ = _raw_request(port, "GET", "/health", {"Host": "192.168.1.10:8190"})
    assert code == 403


def test_cors_echoes_loopback_only(live_server: str) -> None:
    st, _ = _http_json(live_server, "/health", headers={"Origin": "http://127.0.0.1:3000"})
    assert st == 200
    port = int(live_server.rsplit(":", 1)[1])
    _, headers = _raw_request(port, "GET", "/health", {"Host": "127.0.0.1", "Origin": "http://127.0.0.1:3000"})
    assert headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:3000"
    assert headers.get("Vary") == "Origin"
    _, headers = _raw_request(port, "GET", "/health", {"Host": "127.0.0.1", "Origin": "https://evil.example.com"})
    assert "Access-Control-Allow-Origin" not in headers


def test_security_headers_and_neutral_banner(live_server: str) -> None:
    port = int(live_server.rsplit(":", 1)[1])
    _, headers = _raw_request(port, "GET", "/health", {"Host": "127.0.0.1"})
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("Referrer-Policy") == "no-referrer"
    assert "Python" not in headers.get("Server", "")
    assert "BaseHTTP" not in headers.get("Server", "")


def test_app_version_update_signal_and_cove_ping(live_server: str) -> None:
    st, ver = _http_json(live_server, "/api/app/version")
    assert st == 200
    assert ver["ok"] is True
    assert ver["server_version"] == "2.4.0"
    assert ver["apk_version"] == "2.4.0"
    assert ver["apk_version_code"] == 16
    assert ver["apk_url"].endswith(".apk")

    ust, ures = _http_json(live_server, "/api/app/update", method="POST", body={"action": "rebuild-apk"})
    assert ust == 200 and ures["ok"] is True

    sst, sres = _http_json(live_server, "/api/signal/notify", method="POST", body={"text": "Pytest Signal check"})
    assert sst == 200 and sres["ok"] is True

    pst, pres = _http_json(live_server, "/api/cove/ping", method="POST", body={"url": "https://coastalcurb.com"})
    assert pst == 200 and pres["ok"] is True and pres["http_status"] == 200


def test_thread_search_pin_rename_and_fork(live_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOTH_BOT_THREADS_FILE", str(tmp_path / "threads_v190.json"))

    st1, t1 = _http_json(
        live_server,
        "/api/threads",
        method="POST",
        body={
            "title": "Android Build Notes",
            "engine": "agy",
            "messages": [{"role": "user", "text": "Check Gradle cache and Tailscale VPN"}],
        },
    )
    assert st1 == 201
    id1 = t1["id"]

    st2, t2 = _http_json(
        live_server,
        "/api/threads",
        method="POST",
        body={
            "title": "Netlify Deploy Checklist",
            "engine": "cove",
            "messages": [{"role": "user", "text": "Audit redirects and headers"}],
        },
    )
    assert st2 == 201
    id2 = t2["id"]

    # Search filter by message body
    sst, sdata = _http_json(live_server, "/api/threads?q=Tailscale")
    assert sst == 200 and sdata["count"] == 1 and sdata["threads"][0]["id"] == id1

    # PATCH rename + pin thread 1 so it sorts ahead of newer thread 2
    pst, pdata = _http_json(
        live_server,
        f"/api/threads/{id1}",
        method="PATCH",
        body={"title": "Android v1.9.0 Master", "pinned": True},
    )
    assert pst == 200 and pdata["thread"]["pinned"] is True and pdata["thread"]["title"] == "Android v1.9.0 Master"

    lst, ldata = _http_json(live_server, "/api/threads")
    assert lst == 200 and ldata["threads"][0]["id"] == id1 and ldata["threads"][0]["pinned"] is True

    # POST fork creates independent branch
    fst, fdata = _http_json(live_server, f"/api/threads/{id1}/fork", method="POST", body={"title": "Android Fork"})
    assert fst == 201 and fdata["thread"]["id"] != id1 and fdata["thread"]["title"] == "Android Fork"
    assert fdata["thread"]["message_count"] == 1


def test_chat_job_snapshot_endpoint(live_server: str) -> None:
    st, run = _http_json(
        live_server,
        "/api/chat/run",
        method="POST",
        body={"engine": "hermes", "prompt": "Snapshot recovery check"},
    )
    assert st in (200, 202) and run["ok"] is True
    job_id = run["job_id"]

    # Wait briefly for simulated test-mode job completion
    snap = None
    for _ in range(25):
        gst, gdata = _http_json(live_server, f"/api/chat/jobs/{job_id}")
        assert gst == 200 and gdata["ok"] is True
        snap = gdata["job"]
        if snap["status"] in ("completed", "error", "stopped"):
            break
        time.sleep(0.08)

    assert snap is not None
    assert snap["job_id"] == job_id
    assert snap["status"] == "completed"
    assert isinstance(snap["text"], str) and len(snap["text"]) > 0
    assert "duration_sec" in snap

    mst, mdata = _http_json(live_server, "/api/chat/jobs/nonexistent_job_999")
    assert mst == 404 and mdata["error"] == "job_not_found"


def test_system_logs_allowlist_and_filter(live_server: str) -> None:
    st, data = _http_json(live_server, "/api/system/logs?unit=zoth-bot-os&lines=40")
    assert st == 200 and data["ok"] is True
    assert data["unit"] == "zoth-bot-os"
    assert data["line_count"] >= 1
    assert "zoth-bolt" in data["allowed_units"]

    fst, fdata = _http_json(live_server, "/api/system/logs?unit=zoth-bot-os&q=health")
    assert fst == 200 and fdata["ok"] is True and all("health" in ln.lower() for ln in fdata["lines"])

    bad_st, bad_data = _http_json(live_server, "/api/system/logs?unit=../../etc/passwd")
    assert bad_st == 400 and bad_data["ok"] is False and bad_data["error"] == "unknown_log_unit"


def test_system_telemetry_history_ring_buffer(live_server: str) -> None:
    st, tel = _http_json(live_server, "/api/system/telemetry")
    assert st == 200 and tel["ok"] is True
    assert tel["version"] == "2.4.0"
    assert isinstance(tel.get("history"), list) and len(tel["history"]) >= 1
    first = tel["history"][0]
    assert "ts" in first and "ram_pct" in first

    hst, hdata = _http_json(live_server, "/api/system/telemetry/history")
    assert hst == 200 and hdata["ok"] is True
    assert hdata["count"] == len(hdata["history"]) and hdata["count"] >= 1


def test_android_v210_native_shell_contract_and_web_hooks() -> None:
    root = Path(__file__).resolve().parent.parent
    gradle = (root / "android/app/build.gradle").read_text(encoding="utf-8")
    manifest = (root / "android/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    main_java = (root / "android/app/src/main/java/tech/nullai/zothbotos/MainActivity.java").read_text(encoding="utf-8")
    app_js = (root / "public/app.js").read_text(encoding="utf-8")
    index_html = (root / "public/index.html").read_text(encoding="utf-8")

    assert 'versionName "2.4.0"' in gradle
    assert "versionCode 16" in gradle

    # Manifest declares v2.1.0 native components, foreground keep-alive, PROCESS_TEXT & Android 11+ <queries>
    for token in (
        "POST_NOTIFICATIONS",
        "FOREGROUND_SERVICE_DATA_SYNC",
        "android.intent.action.SEND_MULTIPLE",
        "android.intent.action.PROCESS_TEXT",
        "ZothBotWidgetProvider",
        "ZothQuickTileService",
        "ZothKeepAliveService",
        "ZothActionReceiver",
        "com.tailscale.ipn",
        "RECOGNIZE_SPEECH",
    ):
        assert token in manifest, f"Missing manifest token: {token}"

    # Native bridge exposes v2.0.0 voice, AudioFocus, TextZoom, downloads, clipboard, keep-alive & verified OTA
    for bridge_fn in (
        "hasNativeVoice",
        "startVoiceInput",
        "stopVoiceInput",
        "copyToClipboard",
        "getClipboardText",
        "saveTextFile",
        "notifyAgentComplete",
        "setActiveJobNotificationWithId",
        "setPullToRefreshEnabled",
        "installApkUpdateVerified",
        "capturePhotoAndAttach",
        "syncBotShortcuts",
        "updateWidgetStatus",
        "onRenderProcessGone",
        "requestTtsAudioFocus",
        "setTextZoom",
        "cacheOfflineSnapshot",
        "onKeyLongPress",
        "getNativeCapabilitiesJson",
        "getNativePreferencesJson",
    ):
        assert bridge_fn in main_java, f"Missing ZothNativeBridge method: {bridge_fn}"

    # Web deck registers matching Android native callbacks & v2.1.0 UI surfaces
    for hook in (
        "__zothHandleAndroidBack",
        "__zothVoiceState",
        "__zothVoiceResult",
        "__zothVoiceRms",
        "__zothReceiveShare",
        "__zothReceiveShortcut",
        "__zothFlushOfflineDrafts",
        "__zothPullRefresh",
        "__zothTtsState",
        "__zothKeyboardAction",
        "__zothChromeHidden",
        "__zothStopActiveRun",
        "__zothReadLastReply",
        "openVoiceHud",
        "openArtifactPreview",
        "loadHostLogs",
        "renderTelemetrySparklines",
        "openCompareModal",
        "syncOfflineBriefingToNative",
    ):
        assert hook in app_js, f"Missing JS native callback hook: {hook}"

    for rel in (
        "android/app/src/main/java/tech/nullai/zothbotos/DynamicShortcutHelper.java",
        "android/app/src/main/java/tech/nullai/zothbotos/ZothKeepAliveService.java",
        "android/app/src/main/java/tech/nullai/zothbotos/ZothActionReceiver.java",
        "android/app/src/main/res/drawable/ic_launcher_monochrome.xml",
    ):
        assert (root / rel).is_file(), f"Missing native file: {rel}"

    assert 'id="native-shell-card"' in index_html
    assert 'id="voice-live-bar"' in index_html
    assert 'id="voice-hud-backdrop"' in index_html
    assert 'id="artifact-preview-backdrop"' in index_html
    assert 'id="compare-backdrop"' in index_html
    assert 'id="telemetry-sparklines-card"' in index_html
    assert 'id="chat-find-bar"' in index_html
    assert 'id="host-logs-card"' in index_html
    assert 'id="chat-camera-btn"' in index_html
    assert 'id="threads-sheet-backdrop"' in index_html
    assert 'id="media-lightbox-backdrop"' in index_html
    assert 'id="active-jobs-bar"' in index_html
    assert 'id="autobot-governor-card"' in index_html
    assert "loadAutoBotGovernor" in app_js
    assert "DECK · v2.4.0" in index_html
    assert "zoth-bot-os-v2.4.0.apk" in index_html


def test_autobot_governor_bridge_endpoints_macro_logs_and_offline_fallback(
    live_server: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. System status probes zoth-autobot (:8192) and allowlisted logs include zoth-autobot
    st_sys, sys_data = _http_json(live_server, "/api/system/status")
    assert st_sys == 200
    assert any(s["id"] == "zoth-autobot" and s["port"] == 8192 for s in sys_data["services"])

    st_log, log_data = _http_json(live_server, "/api/system/logs?unit=zoth-autobot&lines=20")
    assert st_log == 200 and log_data["ok"] is True and log_data["unit"] == "zoth-autobot"

    # 2. Test-mode /api/autobot/overview + top_sessions + Muse/handoff visibility
    st_ov, ov = _http_json(live_server, "/api/autobot/overview?refresh=1")
    assert st_ov == 200 and ov["ok"] is True and ov["online"] is True
    assert ov["summary"]["muse_sessions"] >= 1
    assert ov["summary"]["cross_agent_handoffs"] >= 1
    assert isinstance(ov.get("top_sessions"), list) and len(ov["top_sessions"]) >= 1

    # 3. Mode switching (/api/autobot/policy) + validation
    st_pol, pol = _http_json(live_server, "/api/autobot/policy", method="POST", body={"mode": "autonomous"})
    assert st_pol == 200 and pol["ok"] is True and pol["policy"]["mode"] == "autonomous"
    st_bad_pol, bad_pol = _http_json(live_server, "/api/autobot/policy", method="POST", body={"mode": "turbo"})
    assert st_bad_pol == 400 and bad_pol["error"] == "invalid_mode"
    _http_json(live_server, "/api/autobot/policy", method="POST", body={"mode": "copilot"})

    # 4. Forge & calibration feedback endpoints
    st_fg, fg = _http_json(live_server, "/api/autobot/forge", method="POST", body={"session_id": "muse:test-emberfall"})
    assert st_fg == 200 and fg["ok"] is True and fg["bot"]["id"] == "emberfall-vr"
    st_fg_bad, _ = _http_json(live_server, "/api/autobot/forge", method="POST", body={})
    assert st_fg_bad == 400

    st_fb, fb = _http_json(live_server, "/api/autobot/feedback", method="POST", body={"feedback_type": "dismiss_overbot", "entity": "emberfall-vr"})
    assert st_fb == 200 and fb["ok"] is True

    # 5. Quick macro autobot-governor
    st_m, mdata = _http_json(live_server, "/api/macros/run", method="POST", body={"id": "autobot-governor"})
    assert st_m == 200 and mdata["ok"] is True and mdata["macro_id"] == "autobot-governor"
    assert "Muse" in mdata["summary"]

    # 6. Offline fallback when pointing ZOTH_AUTOBOT_URL at an unused local port
    monkeypatch.setenv("ZOTH_AUTOBOT_URL", "http://127.0.0.1:1")
    st_off, off = _http_json(live_server, "/api/autobot/overview")
    assert st_off == 200 and off["ok"] is False and off["online"] is False
    assert off["error"] == "autobot_unreachable"


def test_autobot_cross_agent_handoff_eta_timeline_and_unify_action(
    live_server: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOTH_BOT_REGISTRY_FILE", str(tmp_path / "handoff_bots.json"))

    # 1. Overview exposes enriched Cross-Agent Handoffs with ETA pills & per-runtime telemetry
    st_ov, ov = _http_json(live_server, "/api/autobot/overview?refresh=1")
    assert st_ov == 200 and ov["ok"] is True and ov["version"] == "2.3.0"
    assert isinstance(ov.get("handoffs"), list) and len(ov["handoffs"]) >= 1
    ho = ov["handoffs"][0]
    assert ho["entity"] == "emberfall-vr"
    assert set(ho["runtimes"]) == {"agy", "hermes", "muse"}
    assert ho["min_eta_minutes"] == 14.5
    assert ho["urgency"] == "WARNING"
    assert ho["unify_action"] == "FORGE_BOT"
    assert isinstance(ho.get("sessions"), list) and len(ho["sessions"]) == 3

    # 2. Timeline proxy returns per-runtime burn & ETA data
    st_tl, tl = _http_json(live_server, "/api/autobot/timeline")
    assert st_tl == 200 and tl["ok"] is True and tl["fleet_burn_tok_per_min"] > 0
    assert len(tl["runtimes"]) == 3

    # 3. Unify rejects empty payload cleanly
    st_bad, bad = _http_json(live_server, "/api/autobot/handoffs/unify", method="POST", body={})
    assert st_bad == 400 and bad["ok"] is False and bad["error"] == "handoff_target_required"

    # 4. 1-click Unify into Shared Project Bot creates/evolves bot + pins cross-agent handoff memory
    st_u, unified = _http_json(
        live_server,
        "/api/autobot/handoffs/unify",
        method="POST",
        body={
            "entity": ho["entity"],
            "name": ho["name"],
            "top_session_id": ho["top_session_id"],
            "runtimes": ho["runtimes"],
            "action": ho["unify_action"],
            "min_eta_minutes": ho["min_eta_minutes"],
            "max_context_fill_pct": ho["max_context_fill_pct"],
        },
    )
    assert st_u == 200 and unified["ok"] is True and unified["unified"] is True
    assert unified["bot"]["id"] == "emberfall-vr"
    assert unified["bot"]["memory_tag"] == "bot:emberfall-vr"
    assert unified["handoff_memory"]["pinned"] is True
    assert "AGY ↔ HERMES ↔ MUSE" in unified["handoff_memory"]["content"]

    # Confirm persisted in Project Bots registry with pinned memory
    st_m, mems = _http_json(live_server, "/api/bots/emberfall-vr/memories")
    assert st_m == 200 and any(m["source"] == "autobot-handoff" and m["pinned"] is True for m in mems["memories"])


def test_fleet_hud_api_classification_scrubbing_and_ui_elements(live_server: str) -> None:
    import fleet_hud

    # 1. Secret scrubbing and runtime/status classification
    scrubbed = fleet_hud._scrub("Authorization: Bearer supersecrettoken123 api_key=abc12345")
    assert "supersecrettoken123" not in scrubbed
    assert "abc12345" not in scrubbed

    st_work, _, bg = fleet_hud._classify_agent_status("agy", "esc to cancel   auto · 2 task(s)", {"comm": "agy"})
    assert st_work == "working" and bg == 2
    st_attn, _, _ = fleet_hud._classify_agent_status("agy", "Do you trust the contents of this project?\n> Yes, I trust this folder", {"comm": "agy"})
    assert st_attn == "attention"
    st_muse, _, _ = fleet_hud._classify_agent_status("muse", "◇ Thinking (11s · esc to interrupt)", {"comm": "python"})
    assert st_muse == "working"
    st_herm, _, _ = fleet_hud._classify_agent_status("hermes", "── ⠇ Working… · 4s ──", {"comm": "hermes"})
    assert st_herm == "working"

    # 2. Live HTTP endpoints + strict target validation
    st_ov, ov = _http_json(live_server, "/api/fleet/overview?refresh=1")
    assert st_ov == 200 and ov["ok"] is True
    assert isinstance(ov.get("agents"), list)
    assert isinstance(ov.get("hardware", {}).get("serial_boards"), list)
    assert isinstance(ov.get("live_surfaces"), list) and len(ov["live_surfaces"]) >= 5

    st_bad, bad = _http_json(live_server, "/api/fleet/screen?service=bad.svc&session=1")
    assert st_bad == 400 and bad["error"] == "invalid_target"

    st_bad_send, bad_send = _http_json(
        live_server,
        "/api/fleet/send",
        method="POST",
        body={"service": "org.kde.konsole-999999", "session": "1", "text": ""},
    )
    assert st_bad_send == 400 and bad_send["error"] == "empty_prompt"

    st_bad_act, bad_act = _http_json(
        live_server,
        "/api/fleet/action",
        method="POST",
        body={"service": "org.kde.konsole-999999", "session": "1", "action": "rm_rf"},
    )
    assert st_bad_act == 400 and bad_act["error"] == "unsupported_action"

    st_bad_sp, bad_sp = _http_json(
        live_server,
        "/api/fleet/spawn",
        method="POST",
        body={"runtime": "unknown-runtime"},
    )
    assert st_bad_sp == 400 and bad_sp["error"] == "invalid_runtime"

    # 3. Frontend HUD markup & JS hooks present
    root = Path(__file__).resolve().parent.parent
    index_html = (root / "public" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "public" / "app.js").read_text(encoding="utf-8")
    assert 'id="view-hud"' in index_html
    assert 'data-tab="hud"' in index_html
    assert 'id="hud-agent-list"' in index_html
    assert 'id="hud-terminal-pre"' in index_html
    assert 'id="hud-hardware-list"' in index_html
    assert 'id="hud-storage-grid"' in index_html
    assert "loadFleetHud" in app_js

    # 4. Storage endpoint returns mounted drives
    st_st, stor = _http_json(live_server, "/api/fleet/storage")
    assert st_st == 200 and stor["ok"] is True and isinstance(stor.get("storage"), list) and len(stor["storage"]) >= 1

    # 5. Session ID sanitization prevents cross-engine conversation-not-found crashes
    import agent_runner
    assert agent_runner.sanitize_session_id_for_engine("agy", "local-8d3d37d80d33c55b275b11437357ef89") == ""
    assert agent_runner.sanitize_session_id_for_engine("agy", "00000000-0000-0000-0000-000000000000") == ""
    assert agent_runner.sanitize_session_id_for_engine("hermes", "88b2b52c-da38-43a1-addf-f07a6fb549c5") == ""
    assert agent_runner.sanitize_session_id_for_engine("hermes", "local-abc123") == "local-abc123"
    # Hermes resume omits -m/--provider overrides to avoid gateway policy errors
    h_cmd, _ = agent_runner.RUNNER._build_command(
        engine="hermes", model="gemini-4-neon", provider="google-ai-ultra",
        effort="", mode="", sandbox=False, auto_approve=True,
        add_dirs=[], session_id="local-abc123", image_path="", prompt="hi",
    )
    assert "--resume" in h_cmd and "-m" not in h_cmd and "--provider" not in h_cmd

    # 6. Muse engine command builder, NDJSON parsing, Broadcast validation & Drive Browser guards
    m_cmd, m_stdin = agent_runner.RUNNER._build_command(
        engine="muse", model="muse-spark-1.3", provider="meta",
        effort="high", mode="", sandbox=False, auto_approve=True,
        add_dirs=[], session_id="", image_path="", prompt="hello",
    )
    assert "exec" in m_cmd and "--json" in m_cmd and "--yolo" in m_cmd and m_stdin is None
    m_job = agent_runner.AgentJob(job_id="mtest", engine="muse", model="muse-spark-1.3")
    agent_runner.RUNNER._handle_stream_line(
        m_job,
        '{"stream":{"kind":"session","id":"01a2-muse-test"},"payload_type":"run.output.delta","payload":{"text":"HELLO_MUSE"}}',
    )
    assert m_job.resolved_session_id == "01a2-muse-test"
    assert m_job.to_snapshot()["text"] == "HELLO_MUSE"

    st_hw_attn, _, _ = fleet_hud._classify_agent_status(
        "agy", "Please hold BOOT, tap RESET, and release BOOT on the devboard", {"comm": "agy"}
    )
    assert st_hw_attn == "attention"

    st_bc, bc = _http_json(live_server, "/api/fleet/broadcast", method="POST", body={"scope": "bad", "text": "hi"})
    assert st_bc == 400 and bc["error"] == "invalid_scope"

    st_ls_bad, ls_bad = _http_json(live_server, "/api/fleet/storage/ls?drive=passport&path=../../etc")
    assert st_ls_bad == 400 and ls_bad["error"] == "invalid_path"

    st_ls_dev, ls_dev = _http_json(live_server, "/api/fleet/storage/ls?drive=zoth-dev&path=")
    assert st_ls_dev in {200, 503}




    # 5. UI surface hooks exist in 02 Project Bots tab
    index_html = (REPO_ROOT / "public/index.html").read_text(encoding="utf-8")
    app_js = (REPO_ROOT / "public/app.js").read_text(encoding="utf-8")
    assert 'id="autobot-handoffs-list"' in index_html
    assert "renderAutoBotHandoffs" in app_js
    assert "unifyCrossAgentHandoff" in app_js
    assert "/api/autobot/handoffs/unify" in app_js
