#!/usr/bin/env python3
"""
Zoth Bot OS — Core HTTP/SSE Server (Port 8190)
Zero-dependency Python 3 stdlib ThreadingHTTPServer serving:
  - Static UI from public/
  - Uploaded files from data/uploads/ (/uploads/*)
  - Screenshots from data/screenshots/ (/screenshots/*)
  - Model registry (/api/models)
  - Streaming agent execution (/api/chat/run, /api/chat/stream/<id>, /api/chat/stop/<id>, /api/chat/jobs)
  - File uploads (/api/uploads)
  - Chronicle Vault proxy (/api/convos, /api/convos/<id>, /api/continuity, /api/continuity/resolve)
  - Optional delegates for social_engine (/api/social/*) and cove_bridge (/api/cove/*)
  - Local daemon & Tailscale status (/api/system/status)
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import email.parser
import email.policy
import hmac
import json
import mimetypes
import os
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# Ensure local directory is on sys.path for sibling imports
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import agent_runner
import model_registry

PUBLIC_DIR = BASE_DIR / "public"
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"

VAULT_BASE_URL = os.environ.get("ZOTH_VAULT_URL", "http://127.0.0.1:8161").rstrip("/")
TAILSCALE_URL = os.environ.get("ZOTH_BOT_TAILSCALE_URL", "https://zothos.tailb0828c.ts.net:8190")
TOKEN_FILE = Path.home() / ".config" / "zoth" / "bot-os-token"

MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MB for base64 image uploads

DAEMON_PROBES: list[dict[str, Any]] = [
    {"id": "zoth-studio", "name": "Zoth Studio v2", "port": 3000, "path": "/"},
    {"id": "vite-dev", "name": "Vite Dev Server", "port": 5173, "path": "/"},
    {"id": "hermes-gateway", "name": "Hermes Gateway", "port": 8152, "path": "/health"},
    {"id": "chronicle-vault", "name": "Chronicle Vault", "port": 8161, "path": "/health"},
    {"id": "zoth-agent-hub", "name": "Zoth Hub / Comfy Bridge", "port": 8181, "path": "/"},
    {"id": "agy-gateway", "name": "AGY Model Gateway", "port": 18000, "path": "/v1/models"},
]


def _load_optional_module(name: str) -> Any | None:
    try:
        return __import__(name)
    except Exception:
        return None


def _get_configured_token() -> str:
    env_tok = os.environ.get("ZOTH_BOT_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if TOKEN_FILE.is_file():
        try:
            return TOKEN_FILE.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""
    return ""


def _sanitize_filename(filename: str) -> str:
    base = Path(filename or "upload.bin").name
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not base:
        base = "upload.bin"
    if len(base) > 120:
        stem = Path(base).stem[:90]
        suffix = Path(base).suffix[:20]
        base = f"{stem}{suffix}"
    return base


def _probe_port(spec: dict[str, Any]) -> dict[str, Any]:
    port = int(spec["port"])
    path = str(spec.get("path") or "/")
    t0 = time.monotonic()
    online = False
    http_status: int | None = None
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            online = True
    except OSError:
        online = False

    if online:
        url = f"http://127.0.0.1:{port}{path}"
        req = urllib.request.Request(url, headers={"User-Agent": "zoth-bot-os/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=0.8) as resp:
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            http_status = exc.code
        except Exception:
            http_status = None

    latency_ms = round((time.monotonic() - t0) * 1000.0, 1)
    return {
        "id": spec["id"],
        "name": spec["name"],
        "port": port,
        "url": f"http://127.0.0.1:{port}",
        "online": online,
        "http_status": http_status,
        "latency_ms": latency_ms,
    }


def _build_system_status() -> dict[str, Any]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(DAEMON_PROBES)) as pool:
        services = list(pool.map(_probe_port, DAEMON_PROBES))

    comfy_path = shutil.which("zoth-comfy") or (
        "/home/zoth/.local/bin/zoth-comfy" if Path("/home/zoth/.local/bin/zoth-comfy").exists() else ""
    )
    hermes_path = shutil.which("hermes") or (
        "/home/zoth/.local/bin/hermes" if Path("/home/zoth/.local/bin/hermes").exists() else ""
    )
    agy_path = shutil.which("agy") or (
        "/home/zoth/.local/bin/agy" if Path("/home/zoth/.local/bin/agy").exists() else ""
    )

    comfy_bridge = next((s for s in services if s["id"] == "zoth-agent-hub"), None)
    return {
        "ok": True,
        "service": "zoth-bot-os",
        "tailscale_url": TAILSCALE_URL,
        "auth_enabled": bool(_get_configured_token()),
        "services": services,
        "zoth_comfy": {
            "available": bool(comfy_path),
            "path": comfy_path,
            "online": bool(comfy_path or (comfy_bridge and comfy_bridge["online"])),
            "detail": (
                f"CLI ready ({comfy_path})"
                + (f" · Bridge :{comfy_bridge['port']} live" if comfy_bridge and comfy_bridge["online"] else "")
                if comfy_path
                else "zoth-comfy CLI not found in PATH"
            ),
        },
        "binaries": {
            "zoth_comfy": {"available": bool(comfy_path), "path": comfy_path},
            "hermes": {"available": bool(hermes_path), "path": hermes_path},
            "agy": {"available": bool(agy_path), "path": agy_path},
        },
        "modules": {
            "social_engine": _load_optional_module("social_engine") is not None,
            "cove_bridge": _load_optional_module("cove_bridge") is not None,
        },
        "timestamp": time.time(),
    }


class ZothBotHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        ts = time.strftime("%H:%M:%S")
        sys.stderr.write(f"[{ts}] {self.client_address[0]} {format % args}\n")

    # ---- Auth & Helpers ----

    def _is_localhost(self) -> bool:
        addr = (self.client_address[0] or "").strip()
        xff = (self.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            first_ip = xff.split(",")[0].strip()
            if first_ip not in {"127.0.0.1", "::1", "localhost"}:
                return False
        return addr in {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}

    def _check_auth(self, parsed: urllib.parse.ParseResult) -> bool:
        token = _get_configured_token()
        if not token:
            return True
        if self._is_localhost():
            return True
        # Allow /health and static UI shell so remote clients can load login prompt
        if parsed.path == "/health" or not parsed.path.startswith(("/api/", "/uploads/", "/screenshots/")):
            return True

        auth_header = self.headers.get("Authorization", "")
        provided = ""
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()
        else:
            qs = urllib.parse.parse_qs(parsed.query)
            if "token" in qs and qs["token"]:
                provided = qs["token"][0].strip()

        if provided and hmac.compare_digest(provided, token):
            return True

        self._send_json({"ok": False, "error": "unauthorized", "message": "Valid Bearer token or ?token= required"}, HTTPStatus.UNAUTHORIZED)
        return False

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_body_bytes(self) -> bytes:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return b""
        try:
            length = int(raw_len)
        except ValueError:
            return b""
        if length <= 0:
            return b""
        if length > MAX_BODY_BYTES:
            raise ValueError(f"Request body exceeds limit ({MAX_BODY_BYTES} bytes)")
        return self.rfile.read(length)

    def _read_json_body(self) -> dict[str, Any]:
        raw = self._read_body_bytes()
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _serve_file(self, base_dir: Path, rel_path: str, fallback_index: bool = False) -> None:
        clean_rel = urllib.parse.unquote(rel_path).lstrip("/")
        if not clean_rel and fallback_index:
            clean_rel = "index.html"

        try:
            target = (base_dir / clean_rel).resolve()
            base_resolved = base_dir.resolve()
            if not str(target).startswith(str(base_resolved)):
                self._send_json({"ok": False, "error": "forbidden"}, HTTPStatus.FORBIDDEN)
                return
        except Exception:
            self._send_json({"ok": False, "error": "bad_path"}, HTTPStatus.BAD_REQUEST)
            return

        if target.is_dir():
            target = target / "index.html"

        if not target.is_file():
            if fallback_index:
                idx = base_dir / "index.html"
                if idx.is_file():
                    target = idx
                else:
                    self._send_json({"ok": False, "error": "not_found", "message": "Frontend public/index.html not built yet"}, HTTPStatus.NOT_FOUND)
                    return
            else:
                self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)
                return

        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- Chronicle Vault Proxy ----

    def _proxy_vault(self, method: str, target_path: str, query: str = "", body: bytes | None = None) -> None:
        url = f"{VAULT_BASE_URL}{target_path}"
        if query:
            url = f"{url}?{query}"

        headers = {"Accept": "application/json", "User-Agent": "zoth-bot-os/1.0"}
        if body is not None:
            headers["Content-Type"] = self.headers.get("Content-Type", "application/json")

        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                resp_body = resp.read()
                ctype = resp.headers.get("Content-Type", "application/json; charset=utf-8")
                self.send_response(resp.status)
                self._send_cors_headers()
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(resp_body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(resp_body)
        except urllib.error.HTTPError as exc:
            err_body = exc.read()
            self.send_response(exc.code)
            self._send_cors_headers()
            self.send_header("Content-Type", exc.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(err_body)))
            self.end_headers()
            self.wfile.write(err_body)
        except Exception as exc:
            self._send_json(
                {"ok": False, "error": "vault_unreachable", "vault_url": VAULT_BASE_URL, "detail": str(exc)},
                HTTPStatus.BAD_GATEWAY,
            )

    # ---- Optional Module Delegation ----

    def _delegate_module(self, module_name: str, method: str, parsed: urllib.parse.ParseResult) -> None:
        mod = _load_optional_module(module_name)
        if mod is None:
            self._send_json(
                {
                    "ok": False,
                    "error": "module_not_loaded",
                    "module": module_name,
                    "message": f"{module_name}.py is not installed yet",
                },
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
            return

        body_bytes = b""
        body_json: Any = None
        if method in {"POST", "PUT", "PATCH"}:
            try:
                body_bytes = self._read_body_bytes()
                if body_bytes:
                    body_json = json.loads(body_bytes.decode("utf-8", errors="replace"))
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

        query_dict = {k: v[0] if len(v) == 1 else v for k, v in urllib.parse.parse_qs(parsed.query).items()}

        try:
            # Support exact sibling module dispatchers plus generic fallbacks
            if hasattr(mod, "handle_social_api"):
                result = mod.handle_social_api(method=method, path=parsed.path, body=body_json)
            elif hasattr(mod, "handle_cove_api"):
                result = mod.handle_cove_api(method=method, path=parsed.path, query_params=query_dict, body=body_json)
            elif hasattr(mod, "handle_api"):
                result = mod.handle_api(method=method, path=parsed.path, query=query_dict, body=body_json, raw_body=body_bytes)
            elif hasattr(mod, "handle_request"):
                result = mod.handle_request(method, parsed.path, query_dict, body_json)
            else:
                self._send_json(
                    {"ok": False, "error": "no_handler", "message": f"{module_name} has no supported API handler"},
                    HTTPStatus.NOT_IMPLEMENTED,
                )
                return

            if isinstance(result, tuple) and len(result) == 2:
                status_code, payload = result
                self._send_json(payload, int(status_code))
            else:
                self._send_json(result, HTTPStatus.OK)
        except Exception as exc:
            self._send_json({"ok": False, "error": "delegate_error", "module": module_name, "detail": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    # ---- SSE Streaming ----

    def _handle_sse_stream(self, job_id: str) -> None:
        job = agent_runner.get_job(job_id)
        if not job:
            self._send_json({"ok": False, "error": "job_not_found", "job_id": job_id}, HTTPStatus.NOT_FOUND)
            return

        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        try:
            for chunk in agent_runner.iter_sse(job_id):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # ---- HTTP Verbs ----

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_auth(parsed):
            return

        path = parsed.path

        if path == "/health":
            self._send_json({
                "ok": True,
                "status": "ok",
                "service": "zoth-bot-os",
                "port": self.server.server_address[1],
                "tailscale_url": TAILSCALE_URL,
                "active_jobs": sum(1 for j in agent_runner.list_jobs() if j["status"] in {"queued", "running"}),
                "timestamp": time.time(),
            })
            return

        if path == "/api/models":
            self._send_json(model_registry.get_models_payload())
            return

        if path == "/api/chat/jobs":
            self._send_json({"ok": True, "jobs": agent_runner.list_jobs()})
            return

        if path.startswith("/api/chat/stream/"):
            job_id = urllib.parse.unquote(path[len("/api/chat/stream/"):]).strip("/")
            self._handle_sse_stream(job_id)
            return

        if path == "/api/system/status":
            self._send_json(_build_system_status())
            return

        # Chronicle Vault proxy
        if path == "/api/convos":
            self._proxy_vault("GET", "/api/conversations", parsed.query)
            return
        if path.startswith("/api/convos/"):
            cid = path[len("/api/convos/"):].strip("/")
            self._proxy_vault("GET", f"/api/conversations/{cid}", parsed.query)
            return
        if path == "/api/continuity":
            self._proxy_vault("GET", "/api/continuity/overview", parsed.query)
            return
        if path.startswith("/api/continuity/"):
            sub = path[len("/api/continuity/"):].strip("/")
            self._proxy_vault("GET", f"/api/continuity/{sub}", parsed.query)
            return

        # Optional delegated engines
        if path == "/api/social" or path.startswith("/api/social/"):
            self._delegate_module("social_engine", "GET", parsed)
            return
        if path == "/api/cove" or path.startswith("/api/cove/"):
            self._delegate_module("cove_bridge", "GET", parsed)
            return

        # Media static mounts
        if path.startswith("/uploads/"):
            self._serve_file(UPLOADS_DIR, path[len("/uploads/"):], fallback_index=False)
            return
        if path.startswith("/screenshots/"):
            self._serve_file(SCREENSHOTS_DIR, path[len("/screenshots/"):], fallback_index=False)
            return

        # Public static SPA
        self._serve_file(PUBLIC_DIR, path, fallback_index=True)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_auth(parsed):
            return

        path = parsed.path

        if path in {"/api/chat/run", "/api/chat"}:
            try:
                body = self._read_json_body()
                attachments = body.get("attachments")
                first_attachment = ""
                if isinstance(attachments, list) and attachments:
                    first_attachment = str(attachments[0] or "")
                job = agent_runner.start_job(
                    engine=str(body.get("engine") or "hermes"),
                    prompt=str(body.get("prompt") or body.get("message") or ""),
                    model=str(body.get("model") or ""),
                    provider=str(body.get("provider") or ""),
                    effort=str(body.get("effort") or body.get("reasoning_effort") or ""),
                    session_id=str(body.get("session_id") or ""),
                    image_path=str(body.get("image_path") or first_attachment or ""),
                    cwd=str(body.get("cwd")) if body.get("cwd") else None,
                )
                self._send_json(
                    {
                        "ok": True,
                        "job_id": job.job_id,
                        "stream_url": f"/api/chat/stream/{job.job_id}",
                        "job": job.to_summary(),
                    },
                    HTTPStatus.ACCEPTED,
                )
            except ValueError as exc:
                self._send_json({"ok": False, "error": "bad_request", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"ok": False, "error": "run_failed", "message": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path.startswith("/api/chat/stop/"):
            job_id = urllib.parse.unquote(path[len("/api/chat/stop/"):]).strip("/")
            res = agent_runner.stop_job(job_id)
            code = HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND
            self._send_json(res, code)
            return

        if path == "/api/uploads":
            try:
                ctype = (self.headers.get("Content-Type") or "").lower()
                raw_name = "upload.bin"
                raw_bytes = b""

                if "multipart/form-data" in ctype:
                    raw_body = self._read_body_bytes()
                    header_blob = f"Content-Type: {self.headers.get('Content-Type')}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
                    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_blob + raw_body)
                    if msg.is_multipart():
                        for part in msg.iter_parts():
                            fname = part.get_filename()
                            if fname:
                                raw_name = fname
                                payload_bytes = part.get_payload(decode=True)
                                if payload_bytes is not None:
                                    raw_bytes = payload_bytes
                                break
                    if not raw_bytes:
                        self._send_json({"ok": False, "error": "missing_multipart_file"}, HTTPStatus.BAD_REQUEST)
                        return
                else:
                    body = self._read_json_body()
                    raw_name = str(body.get("filename") or "upload.bin")
                    b64_data = str(body.get("data_base64") or "")
                    if not b64_data:
                        self._send_json({"ok": False, "error": "missing_data_base64"}, HTTPStatus.BAD_REQUEST)
                        return

                    # Strip data URI prefix if supplied (e.g. data:image/png;base64,...)
                    if "," in b64_data and b64_data.lstrip().startswith("data:"):
                        b64_data = b64_data.split(",", 1)[1]

                    raw_bytes = base64.b64decode(b64_data, validate=False)

                safe_name = _sanitize_filename(raw_name)
                stamped_name = f"{int(time.time() * 1000)}_{safe_name}"
                UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
                dest = UPLOADS_DIR / stamped_name
                dest.write_bytes(raw_bytes)
                self._send_json(
                    {
                        "ok": True,
                        "filename": stamped_name,
                        "path": str(dest),
                        "url": f"/uploads/{stamped_name}",
                        "size": len(raw_bytes),
                    },
                    HTTPStatus.CREATED,
                )
            except Exception as exc:
                self._send_json({"ok": False, "error": "upload_failed", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        # Chronicle Vault proxy POST
        if path == "/api/continuity/resolve":
            raw = self._read_body_bytes()
            self._proxy_vault("POST", "/api/continuity/resolve", parsed.query, body=raw)
            return

        # Optional delegated engines
        if path == "/api/social" or path.startswith("/api/social/"):
            self._delegate_module("social_engine", "POST", parsed)
            return
        if path == "/api/cove" or path.startswith("/api/cove/"):
            self._delegate_module("cove_bridge", "POST", parsed)
            return

        self._send_json({"ok": False, "error": "not_found", "path": path}, HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_auth(parsed):
            return
        if parsed.path.startswith("/api/social/"):
            self._delegate_module("social_engine", "DELETE", parsed)
            return
        if parsed.path.startswith("/api/cove/"):
            self._delegate_module("cove_bridge", "DELETE", parsed)
            return
        self._send_json({"ok": False, "error": "not_found", "path": parsed.path}, HTTPStatus.NOT_FOUND)


def ensure_dirs() -> None:
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)


def run_server(host: str = "127.0.0.1", port: int = 8190) -> None:
    ensure_dirs()
    server = ThreadingHTTPServer((host, port), ZothBotHandler)
    server.daemon_threads = True
    print(f"Zoth Bot OS listening on http://{host}:{port} (Tailscale: {TAILSCALE_URL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Zoth Bot OS Core Backend Server")
    parser.add_argument("--host", default=os.environ.get("ZOTH_BOT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ZOTH_BOT_PORT", "8190")))
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
