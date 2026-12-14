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
import fnmatch
import hashlib
import hmac
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "2.4.0"
APK_VERSION_CODE = 16

# Ensure local directory is on sys.path for sibling imports
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import agent_runner
import bolt_bridge
import bot_registry
import model_registry
import thread_store

PUBLIC_DIR = BASE_DIR / "public"
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"

VAULT_BASE_URL = os.environ.get("ZOTH_VAULT_URL", "http://127.0.0.1:8161").rstrip("/")
X_CONNECTOR_URL = os.environ.get("ZOTH_X_CONNECTOR_URL", "http://127.0.0.1:8152").rstrip("/")
SIGNAL_BRIDGE_URL = os.environ.get("ZOTH_SIGNAL_BRIDGE_URL", "http://127.0.0.1:8768").rstrip("/")
AUTOBOT_BASE_URL = os.environ.get("ZOTH_AUTOBOT_URL", "http://127.0.0.1:8192").rstrip("/")
COMFY_FOUNDRY_SCRIPT = Path(
    os.environ.get(
        "ZOTH_COMFY_FOUNDRY_SCRIPT",
        str(Path.home() / "NullAITech" / "zoth-comfy-foundry" / "comfy_foundry.py"),
    )
)
TAILSCALE_URL = os.environ.get("ZOTH_BOT_TAILSCALE_URL", "https://zothos.tailb0828c.ts.net:8190")
TOKEN_FILE = Path.home() / ".config" / "zoth" / "bot-os-token"

MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MB for base64 image uploads

DAEMON_PROBES: list[dict[str, Any]] = [
    {"id": "zoth-autobot", "name": "Zoth AutoBot Governor", "port": 8192, "path": "/health", "tailscale_url": ""},
    {"id": "zoth-bolt", "name": "Zoth Bolt (bolt.diy)", "port": 5173, "path": "/api/health", "tailscale_url": "https://zothos.tailb0828c.ts.net:5173"},
    {"id": "zoth-studio", "name": "Zoth Studio v2", "port": 3000, "path": "/", "tailscale_url": ""},
    {"id": "hermes-gateway", "name": "Hermes / X-Connector", "port": 8152, "path": "/health", "tailscale_url": ""},
    {"id": "chronicle-vault", "name": "Chronicle Vault", "port": 8161, "path": "/health", "tailscale_url": ""},
    {"id": "zoth-agent-hub", "name": "Zoth Orchestrator / Comfy", "port": 8181, "path": "/", "tailscale_url": "https://zothos.tailb0828c.ts.net:8181"},
    {"id": "azoth-local-agent", "name": "aZoth Local Agent", "port": 8136, "path": "/", "tailscale_url": "https://zothos.tailb0828c.ts.net:8136"},
    {"id": "zoth-relay-mobile", "name": "Zoth Relay Mobile", "port": 8766, "path": "/", "tailscale_url": ""},
    {"id": "zoth-vault-daemon", "name": "Zoth Vault Daemon", "port": 8787, "path": "/", "tailscale_url": ""},
    {"id": "zoth-signal-bridge", "name": "Signal Bridge", "port": 8768, "path": "/health", "tailscale_url": ""},
    {"id": "agy-gateway", "name": "AGY Model Gateway", "port": 18000, "path": "/v1/models", "tailscale_url": ""},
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
        "tailscale_url": str(spec.get("tailscale_url") or ""),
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
        "version": VERSION,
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
            "social_scheduler": _load_optional_module("social_scheduler") is not None,
            "cove_bridge": _load_optional_module("cove_bridge") is not None,
            "bolt_bridge": True,
            "bot_registry": True,
            "thread_store": True,
        },
        "timestamp": time.time(),
    }


def _read_ram_telemetry() -> dict[str, Any]:
    mem_total_kb = 0
    mem_avail_kb = 0
    mem_free_kb = 0
    buffers_kb = 0
    cached_kb = 0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 2:
                    continue
                key = parts[0].rstrip(":")
                try:
                    val = int(parts[1])
                except ValueError:
                    continue
                if key == "MemTotal":
                    mem_total_kb = val
                elif key == "MemAvailable":
                    mem_avail_kb = val
                elif key == "MemFree":
                    mem_free_kb = val
                elif key == "Buffers":
                    buffers_kb = val
                elif key == "Cached":
                    cached_kb = val
    except OSError:
        return {"available": False, "total_mb": 0, "used_mb": 0, "available_mb": 0, "used_pct": 0.0}

    if mem_avail_kb <= 0 and mem_total_kb > 0:
        mem_avail_kb = mem_free_kb + buffers_kb + cached_kb
    used_kb = max(0, mem_total_kb - mem_avail_kb)
    total_mb = round(mem_total_kb / 1024.0, 1)
    used_mb = round(used_kb / 1024.0, 1)
    avail_mb = round(mem_avail_kb / 1024.0, 1)
    used_pct = round((used_kb / mem_total_kb) * 100.0, 1) if mem_total_kb > 0 else 0.0
    return {
        "available": mem_total_kb > 0,
        "total_mb": total_mb,
        "used_mb": used_mb,
        "available_mb": avail_mb,
        "used_pct": used_pct,
    }


def _read_disk_telemetry() -> dict[str, Any]:
    try:
        du = shutil.disk_usage("/")
        gb = 1024.0 ** 3
        total_gb = round(du.total / gb, 2)
        used_gb = round(du.used / gb, 2)
        free_gb = round(du.free / gb, 2)
        used_pct = round((du.used / du.total) * 100.0, 1) if du.total > 0 else 0.0
        return {
            "available": True,
            "mount": "/",
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": free_gb,
            "used_pct": used_pct,
        }
    except OSError as exc:
        return {"available": False, "mount": "/", "error": str(exc)}


def _read_cpu_temp_telemetry() -> dict[str, Any]:
    zones: list[dict[str, Any]] = []
    preferred: list[float] = []
    all_temps: list[float] = []
    thermal_root = Path("/sys/class/thermal")
    if thermal_root.is_dir():
        for zone_dir in sorted(thermal_root.glob("thermal_zone*")):
            temp_file = zone_dir / "temp"
            if not temp_file.is_file():
                continue
            try:
                raw_val = int(temp_file.read_text(encoding="utf-8", errors="replace").strip())
            except (OSError, ValueError):
                continue
            temp_c = round(raw_val / 1000.0 if abs(raw_val) > 200 else float(raw_val), 1)
            if not (0.0 < temp_c < 140.0):
                continue
            zone_type = ""
            type_file = zone_dir / "type"
            if type_file.is_file():
                try:
                    zone_type = type_file.read_text(encoding="utf-8", errors="replace").strip()
                except OSError:
                    zone_type = ""
            zones.append({"zone": zone_dir.name, "type": zone_type, "temp_c": temp_c})
            all_temps.append(temp_c)
            if any(k in zone_type.lower() for k in ("x86_pkg", "k10temp", "coretemp", "cpu", "tctl", "tdie")):
                preferred.append(temp_c)

    primary_c = max(preferred) if preferred else (max(all_temps) if all_temps else None)
    return {
        "available": primary_c is not None,
        "temp_c": primary_c,
        "zones": zones[:8],
    }


def _parse_numeric_token(raw: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", (raw or "").strip())
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _read_gpu_telemetry() -> dict[str, Any]:
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return {"available": False, "reason": "nvidia-smi not found"}
    cmd = [
        nvsmi,
        "--query-gpu=name,memory.used,memory.total,temperature.gpu",
        "--format=csv,noheader",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=2.0, check=False)
        if proc.returncode != 0:
            return {"available": False, "reason": (proc.stderr or "nvidia-smi failed").strip()}
        lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        if not lines:
            return {"available": False, "reason": "no GPU reported"}
        gpus: list[dict[str, Any]] = []
        for line in lines:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 4:
                continue
            name = parts[0]
            vram_used_mb = _parse_numeric_token(parts[1])
            vram_total_mb = _parse_numeric_token(parts[2])
            temp_c = _parse_numeric_token(parts[3])
            vram_pct = (
                round((vram_used_mb / vram_total_mb) * 100.0, 1)
                if vram_used_mb is not None and vram_total_mb and vram_total_mb > 0
                else None
            )
            gpus.append(
                {
                    "name": name,
                    "vram_used_mb": vram_used_mb,
                    "vram_total_mb": vram_total_mb,
                    "vram_used_pct": vram_pct,
                    "temp_c": temp_c,
                }
            )
        if not gpus:
            return {"available": False, "reason": "unparseable nvidia-smi output"}
        primary = gpus[0]
        return {
            "available": True,
            **primary,
            "gpus": gpus,
        }
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": "nvidia-smi timeout"}
    except Exception as exc:
        return {"available": False, "reason": str(exc)}


def _parse_android_gradle_version() -> tuple[str, int]:
    gradle = BASE_DIR / "android" / "app" / "build.gradle"
    ver_name = VERSION
    ver_code = APK_VERSION_CODE
    if gradle.is_file():
        try:
            text = gradle.read_text(encoding="utf-8", errors="replace")
            m_name = re.search(r'versionName\s+"([^"]+)"', text)
            m_code = re.search(r"versionCode\s+(\d+)", text)
            if m_name:
                ver_name = m_name.group(1).strip()
            if m_code:
                ver_code = int(m_code.group(1))
        except Exception:
            pass
    return ver_name, ver_code


def _build_app_version_info() -> dict[str, Any]:
    apk_ver, apk_code = _parse_android_gradle_version()
    expected_name = f"zoth-bot-os-v{apk_ver}.apk"
    apk_path: Path | None = None
    for cand in (PUBLIC_DIR / expected_name, BASE_DIR / "dist" / expected_name):
        if cand.is_file():
            apk_path = cand
            break
    if apk_path is None:
        apks = sorted(PUBLIC_DIR.glob("zoth-bot-os-v*.apk"), key=lambda p: p.stat().st_mtime, reverse=True)
        if apks:
            apk_path = apks[0]

    apk_filename = apk_path.name if apk_path else expected_name
    apk_size = apk_path.stat().st_size if apk_path and apk_path.is_file() else 0
    apk_sha256 = ""
    if apk_path and apk_path.is_file():
        try:
            h = hashlib.sha256()
            with apk_path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            apk_sha256 = h.hexdigest()[:16]
        except OSError:
            pass

    git_commit = ""
    git_subject = ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(BASE_DIR), "log", "-1", "--format=%h|%s"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0 and "|" in (proc.stdout or ""):
            git_commit, git_subject = proc.stdout.strip().split("|", 1)
    except Exception:
        pass

    return {
        "ok": True,
        "service": "zoth-bot-os",
        "server_version": VERSION,
        "apk_version": apk_ver,
        "apk_version_code": apk_code,
        "apk_available": bool(apk_path and apk_path.is_file()),
        "apk_filename": apk_filename,
        "apk_url": f"/{apk_filename}",
        "apk_size_bytes": apk_size,
        "apk_sha256_short": apk_sha256,
        "git_commit": git_commit,
        "git_subject": git_subject,
        "changelog": [
            "4-Engine Self-Healing Chat (Hermes, AGY, Meta Muse Code & Cove): native Muse streaming, per-engine session isolation, Hermes google-ai-ultra default priority, and automatic recovery from stale session/provider errors",
            "02 Fleet HUD Mission Control: live Konsole agent roster, real-time terminal viewport, Attention Queue Banner, multi-agent Fleet Broadcast, and 1-click Konsole spawn/resume",
            "Hardware & Cloud Storage Browser: live USB serial boards (LAFVIN v3.2, NeoWardrive), ADB/XR detection, WD My Passport (1 TB) & Google Drive (gdrive20tb:) interactive browser and backup sync",
            "Android Native v2.4.0: Home Screen Widget Fleet button & Ctrl+2 shortcut jump straight into Live Fleet HUD over Tailnet",
        ],
        "timestamp": time.time(),
    }


def _execute_app_update(action: str) -> tuple[int, dict[str, Any]]:
    clean = (action or "check").strip().lower()
    if clean == "check":
        return int(HTTPStatus.OK), _build_app_version_info()

    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1":
        if clean in {"rebuild-apk", "pull-and-restart", "restart-service"}:
            return int(HTTPStatus.OK), {
                "ok": True,
                "action": clean,
                "simulated": True,
                "message": f"Simulated {clean} in test mode",
                "version_info": _build_app_version_info(),
            }
        return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "unknown_update_action", "action": clean}

    t0 = time.monotonic()
    if clean == "rebuild-apk":
        android_dir = BASE_DIR / "android"
        gradlew = android_dir / "gradlew"
        if not gradlew.is_file():
            return int(HTTPStatus.SERVICE_UNAVAILABLE), {"ok": False, "error": "gradlew_missing"}
        proc = subprocess.run(
            [str(gradlew), "assembleDebug"],
            cwd=str(android_dir),
            capture_output=True,
            text=True,
            timeout=180.0,
            check=False,
        )
        duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
        if proc.returncode != 0:
            return int(HTTPStatus.INTERNAL_SERVER_ERROR), {
                "ok": False,
                "action": clean,
                "returncode": proc.returncode,
                "duration_ms": duration_ms,
                "error": (proc.stderr or proc.stdout or "Gradle build failed").strip()[-500:],
            }
        built = android_dir / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
        apk_ver, _ = _parse_android_gradle_version()
        out_name = f"zoth-bot-os-v{apk_ver}.apk"
        (BASE_DIR / "dist").mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, BASE_DIR / "dist" / out_name)
        shutil.copy2(built, PUBLIC_DIR / out_name)
        return int(HTTPStatus.OK), {
            "ok": True,
            "action": clean,
            "duration_ms": duration_ms,
            "message": f"Built & published {out_name}",
            "version_info": _build_app_version_info(),
        }

    if clean in {"pull-and-restart", "restart-service"}:
        pull_out = ""
        if clean == "pull-and-restart":
            rem = subprocess.run(
                ["git", "-C", str(BASE_DIR), "remote"],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if rem.returncode == 0 and (rem.stdout or "").strip():
                p = subprocess.run(
                    ["git", "-C", str(BASE_DIR), "pull", "--ff-only"],
                    capture_output=True,
                    text=True,
                    timeout=30.0,
                    check=False,
                )
                pull_out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            else:
                pull_out = "Local workspace up to date (no git remote configured)."

        # Trigger clean systemd restart asynchronously so HTTP response completes first
        def _delayed_restart() -> None:
            time.sleep(1.2)
            subprocess.run(["systemctl", "--user", "restart", "zoth-bot-os.service"], check=False)

        import threading as _thr
        _thr.Thread(target=_delayed_restart, daemon=True).start()
        return int(HTTPStatus.OK), {
            "ok": True,
            "action": clean,
            "message": "Restarting Zoth Bot OS service cleanly in 1s…",
            "git_output": pull_out,
            "version_info": _build_app_version_info(),
        }

    return int(HTTPStatus.BAD_REQUEST), {
        "ok": False,
        "error": "unknown_update_action",
        "allowed": ["check", "rebuild-apk", "pull-and-restart", "restart-service"],
    }


def _send_signal_notify(text: str, recipient: str = "") -> tuple[int, dict[str, Any]]:
    msg = (text or "").strip()
    if not msg:
        return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "missing_text"}
    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1":
        return int(HTTPStatus.OK), {
            "ok": True,
            "simulated": True,
            "channel": "signal",
            "status": "DELIVERED",
            "length": len(msg),
        }
    body: dict[str, Any] = {"text": msg}
    if recipient:
        body["recipient"] = recipient
    req = urllib.request.Request(
        f"{SIGNAL_BRIDGE_URL}/api/signal/send",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw else {}
            ok = resp.status < 400 and data.get("status") != "FAILED"
            return (int(HTTPStatus.OK if ok else HTTPStatus.BAD_GATEWAY), {"ok": ok, **data})
    except Exception as exc:
        return int(HTTPStatus.BAD_GATEWAY), {"ok": False, "error": "signal_bridge_unreachable", "detail": str(exc)}


def _ping_live_url(raw_url: str) -> tuple[int, dict[str, Any]]:
    target = (raw_url or "").strip()
    if not target:
        return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "missing_url"}
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "invalid_url"}
    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1":
        return int(HTTPStatus.OK), {"ok": True, "url": target, "http_status": 200, "latency_ms": 12.0, "simulated": True}
    t0 = time.monotonic()
    req = urllib.request.Request(target, headers={"User-Agent": f"zoth-bot-os/{VERSION}"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(HTTPStatus.OK), {
                "ok": resp.status < 400,
                "url": target,
                "http_status": resp.status,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
                "server": resp.headers.get("Server", ""),
            }
    except urllib.error.HTTPError as exc:
        return int(HTTPStatus.OK), {
            "ok": False,
            "url": target,
            "http_status": exc.code,
            "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
            "error": str(exc),
        }
    except Exception as exc:
        return int(HTTPStatus.OK), {
            "ok": False,
            "url": target,
            "http_status": None,
            "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
            "error": str(exc),
        }


ALLOWED_LOG_UNITS: dict[str, str] = {
    "zoth-bot-os": "zoth-bot-os.service",
    "zoth-autobot": "zoth-autobot.service",
    "zoth-bolt": "zoth-bolt.service",
    "chronicle-vault": "chronicle-vault.service",
    "hermes-gateway": "hermes-gateway.service",
    "agy-hermes-proxy": "agy-hermes-proxy.service",
    "zoth-orchestrator": "zoth-orchestrator.service",
    "azoth-local-agent": "azoth-local-agent.service",
    "zoth-relay-mobile": "zoth-relay-mobile.service",
    "sovereign-agent-bridge": "sovereign-agent-bridge.service",
}


def _read_service_logs(unit_key: str, lines: int = 80, query: str = "") -> tuple[int, dict[str, Any]]:
    clean_key = (unit_key or "zoth-bot-os").strip().lower()
    if clean_key.endswith(".service"):
        clean_key = clean_key[:-len(".service")]
    unit_name = ALLOWED_LOG_UNITS.get(clean_key)
    if not unit_name:
        return int(HTTPStatus.BAD_REQUEST), {
            "ok": False,
            "error": "unknown_log_unit",
            "unit": clean_key,
            "allowed_units": list(ALLOWED_LOG_UNITS.keys()),
        }

    clamped_lines = max(10, min(250, int(lines or 80)))
    q = (query or "").strip().lower()

    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1":
        sample_lines = [
            f"Dec 09 21:25:01 zothos {clean_key}[1000]: service active (v{VERSION})",
            f"Dec 09 21:25:05 zothos {clean_key}[1000]: GET /health 200 OK",
            f"Dec 09 21:25:09 zothos {clean_key}[1000]: simulated test-mode journal tail",
        ]
        filtered = [ln for ln in sample_lines if not q or q in ln.lower()]
        return int(HTTPStatus.OK), {
            "ok": True,
            "unit": clean_key,
            "systemd_unit": unit_name,
            "allowed_units": list(ALLOWED_LOG_UNITS.keys()),
            "lines": filtered,
            "line_count": len(filtered),
            "simulated": True,
        }

    try:
        proc = subprocess.run(
            ["journalctl", "--user", "-u", unit_name, "-n", str(clamped_lines), "--no-pager", "-o", "short"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        raw_lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
        if q:
            raw_lines = [ln for ln in raw_lines if q in ln.lower()]
        return int(HTTPStatus.OK), {
            "ok": True,
            "unit": clean_key,
            "systemd_unit": unit_name,
            "allowed_units": list(ALLOWED_LOG_UNITS.keys()),
            "lines": raw_lines[-clamped_lines:],
            "line_count": len(raw_lines[-clamped_lines:]),
            "returncode": proc.returncode,
        }
    except Exception as exc:
        return int(HTTPStatus.INTERNAL_SERVER_ERROR), {
            "ok": False,
            "unit": clean_key,
            "error": "journalctl_failed",
            "detail": str(exc),
        }


TELEMETRY_HISTORY_LOCK = threading.Lock()
TELEMETRY_HISTORY: deque[dict[str, Any]] = deque(maxlen=36)


def _record_telemetry_sample(
    ram: dict[str, Any],
    cpu: dict[str, Any],
    gpu: dict[str, Any],
    now: float,
) -> list[dict[str, Any]]:
    vram_used = gpu.get("vram_used_mb")
    vram_total = gpu.get("vram_total_mb")
    gpu_vram_pct = None
    if isinstance(vram_used, (int, float)) and isinstance(vram_total, (int, float)) and vram_total > 0:
        gpu_vram_pct = round((vram_used / vram_total) * 100.0, 1)

    sample = {
        "ts": round(now, 1),
        "cpu_temp_c": cpu.get("temp_c"),
        "ram_pct": ram.get("used_pct"),
        "gpu_temp_c": gpu.get("temp_c"),
        "gpu_vram_pct": gpu_vram_pct,
    }
    with TELEMETRY_HISTORY_LOCK:
        if not TELEMETRY_HISTORY or (now - float(TELEMETRY_HISTORY[-1].get("ts", 0))) >= 3.0:
            TELEMETRY_HISTORY.append(sample)
        return list(TELEMETRY_HISTORY)


def _get_telemetry_history() -> list[dict[str, Any]]:
    with TELEMETRY_HISTORY_LOCK:
        if not TELEMETRY_HISTORY:
            pass
        else:
            return list(TELEMETRY_HISTORY)
    # Seed initial point if history is empty
    _build_system_telemetry()
    with TELEMETRY_HISTORY_LOCK:
        return list(TELEMETRY_HISTORY)


def _build_system_telemetry() -> dict[str, Any]:
    now = time.time()
    ram = _read_ram_telemetry()
    disk = _read_disk_telemetry()
    cpu = _read_cpu_temp_telemetry()
    gpu = _read_gpu_telemetry()
    history = _record_telemetry_sample(ram, cpu, gpu, now)
    return {
        "ok": True,
        "service": "zoth-bot-os",
        "version": VERSION,
        "ram": ram,
        "disk": disk,
        "cpu": cpu,
        "gpu": gpu,
        "history": history,
        "timestamp": now,
    }


ALLOWED_SYSTEM_ACTIONS: tuple[str, ...] = (
    "sync-vault",
    "restart-autobot",
    "restart-bolt",
    "restart-orchestrator",
    "restart-studio",
    "stop-grok-bot",
)


def _execute_allowlisted_action(action: str) -> tuple[int, dict[str, Any]]:
    clean = (action or "").strip()
    if clean not in ALLOWED_SYSTEM_ACTIONS:
        return (
            int(HTTPStatus.BAD_REQUEST),
            {
                "ok": False,
                "error": "unknown_action",
                "action": clean,
                "allowed_actions": list(ALLOWED_SYSTEM_ACTIONS),
                "message": f"Action '{clean}' is not allowlisted",
            },
        )

    t0 = time.monotonic()

    if clean == "stop-grok-bot":
        try:
            list_proc = subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "list-units",
                    "--type=service,scope",
                    "--state=active",
                    "--no-legend",
                    "--plain",
                ],
                capture_output=True,
                text=True,
                timeout=8.0,
                check=False,
            )
            matched_units: list[str] = []
            for line in (list_proc.stdout or "").splitlines():
                parts = line.split()
                if not parts:
                    continue
                unit = parts[0].strip()
                low = unit.lower()
                if fnmatch.fnmatch(low, "app-zoth*grok*") or fnmatch.fnmatch(low, "app-grok*"):
                    matched_units.append(unit)

            stopped: list[str] = []
            errors: list[str] = []
            for unit in matched_units:
                stop_proc = subprocess.run(
                    ["systemctl", "--user", "stop", unit],
                    capture_output=True,
                    text=True,
                    timeout=10.0,
                    check=False,
                )
                if stop_proc.returncode == 0:
                    stopped.append(unit)
                else:
                    errors.append(f"{unit}: {(stop_proc.stderr or stop_proc.stdout or '').strip()}")

            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            ok = len(errors) == 0
            return (
                int(HTTPStatus.OK if ok else HTTPStatus.INTERNAL_SERVER_ERROR),
                {
                    "ok": ok,
                    "action": clean,
                    "matched": matched_units,
                    "stopped": stopped,
                    "errors": errors,
                    "duration_ms": duration_ms,
                    "message": (
                        f"Stopped {len(stopped)} grok-bot unit(s)"
                        if stopped
                        else "No active grok-bot user units found"
                    ),
                    "timestamp": time.time(),
                },
            )
        except Exception as exc:
            return (
                int(HTTPStatus.INTERNAL_SERVER_ERROR),
                {"ok": False, "action": clean, "error": "action_failed", "detail": str(exc)},
            )

    if clean == "sync-vault":
        vault_bin = shutil.which("zoth-memory-vault") or (
            "/home/zoth/.local/bin/zoth-memory-vault"
            if Path("/home/zoth/.local/bin/zoth-memory-vault").exists()
            else ""
        )
        if not vault_bin:
            return (
                int(HTTPStatus.SERVICE_UNAVAILABLE),
                {
                    "ok": False,
                    "action": clean,
                    "error": "vault_cli_not_found",
                    "message": "zoth-memory-vault CLI not found in PATH",
                },
            )
        cmd = [vault_bin, "sync-recent"]
        timeout = 45.0
    elif clean == "restart-autobot":
        cmd = ["systemctl", "--user", "restart", "zoth-autobot.service"]
        timeout = 20.0
    elif clean == "restart-bolt":
        cmd = ["systemctl", "--user", "restart", "zoth-bolt.service"]
        timeout = 20.0
    elif clean == "restart-orchestrator":
        cmd = ["systemctl", "--user", "restart", "zoth-orchestrator.service"]
        timeout = 20.0
    else:  # restart-studio
        cmd = ["systemctl", "--user", "restart", "zoth-studio.service"]
        timeout = 20.0

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
        stdout_clean = (proc.stdout or "").strip()
        stderr_clean = (proc.stderr or "").strip()
        ok = proc.returncode == 0
        return (
            int(HTTPStatus.OK if ok else HTTPStatus.INTERNAL_SERVER_ERROR),
            {
                "ok": ok,
                "action": clean,
                "returncode": proc.returncode,
                "duration_ms": duration_ms,
                "stdout": stdout_clean,
                "stderr": stderr_clean,
                "timestamp": time.time(),
            },
        )
    except subprocess.TimeoutExpired:
        return (
            int(HTTPStatus.GATEWAY_TIMEOUT),
            {"ok": False, "action": clean, "error": "action_timeout", "timeout_sec": timeout},
        )
    except Exception as exc:
        return (
            int(HTTPStatus.INTERNAL_SERVER_ERROR),
            {"ok": False, "action": clean, "error": "action_failed", "detail": str(exc)},
        )


QUICK_MACROS: tuple[dict[str, str], ...] = (
    {
        "id": "fleet-health",
        "name": "Fleet Health",
        "description": "Live status of Zoth Bot OS, Chronicle Vault (:8161), Zoth Studio (:3000), and host telemetry.",
        "category": "system",
    },
    {
        "id": "cove-summary",
        "name": "Cove Summary",
        "description": "Cove knowledge base doc count and live Netlify site count from cove_bridge.",
        "category": "cove",
    },
    {
        "id": "social-queue",
        "name": "Social Queue",
        "description": "Scheduled social automation jobs count and next due job from social_scheduler.",
        "category": "social",
    },
    {
        "id": "comfy-status",
        "name": "Comfy Status",
        "description": "Live zoth-comfy status --json readiness, key source, and available presets.",
        "category": "media",
    },
    {
        "id": "bolt-status",
        "name": "Zoth Bolt Status",
        "description": "Live real bolt.diy (:5173) daemon health, Netlify CLI readiness, and Local Business Factory site count.",
        "category": "bolt",
    },
    {
        "id": "bots-summary",
        "name": "Project Bots Summary",
        "description": "Active dedicated Project Bots, auto-bot status, and total bot-tagged memories.",
        "category": "bots",
    },
    {
        "id": "autobot-governor",
        "name": "AutoBot Governor",
        "description": "Live AGY, Hermes & Meta Muse Code context windows, cross-agent handoffs, and bot forge queue (:8192).",
        "category": "bots",
    },
)

QUICK_MACRO_IDS: tuple[str, ...] = tuple(m["id"] for m in QUICK_MACROS)


_TEST_AUTOBOT_POLICY: dict[str, Any] = {
    "mode": "copilot",
    "spawn_threshold": 0.70,
    "incubate_threshold": 0.46,
    "release_threshold": 0.38,
}


def _vault_base_url() -> str:
    return os.environ.get("ZOTH_VAULT_URL", VAULT_BASE_URL).rstrip("/")


def _autobot_base_url() -> str:
    return os.environ.get("ZOTH_AUTOBOT_URL", AUTOBOT_BASE_URL).rstrip("/")


def _vault_recall_json(
    query: str = "",
    *,
    project: str = "",
    timeout: float = 1.5,
) -> tuple[int, dict[str, Any]]:
    """Query Chronicle Vault (:8161) continuity recall with graceful offline fallback and test-mode support."""
    q = (query or "").strip()
    proj = (project or "").strip()
    base = _vault_base_url()

    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_VAULT_URL"):
        mock_warnings = [
            {
                "id": 101,
                "conversation_id": "muse:test-emberfall-prev",
                "family": "muse",
                "project": "emberfall-vr",
                "title": "Quest OpenXR haptics null-reference on trigger release",
                "snippet": "Still failing when releasing left grip trigger after scene reload; guard OVRInput handle before shipping APK.",
                "severity": "high",
                "status": "open",
                "timestamp_iso": "2026-12-11T05:45:00Z",
                "match_score": 9,
            },
            {
                "id": 102,
                "conversation_id": "agy:test-botos-loop",
                "family": "agy",
                "project": "zoth-bot-os",
                "title": "Verify mobile 390px Project Bots continuity card spacing",
                "snippet": "Remaining check: confirm zero horizontal overflow when AutoBot Handoffs and Vault Recall both expand.",
                "severity": "medium",
                "status": "open",
                "timestamp_iso": "2026-12-11T04:15:00Z",
                "match_score": 6,
            },
        ]
        mock_alerts = [
            {
                "type": "recurring_topic",
                "title": "Recurring Topic Detected (3+ related past threads)",
                "detail": "emberfall-vr & zoth-bot-os continuity loops appeared across AGY, Hermes & Muse.",
            }
        ]
        mock_memories = [
            {
                "id": "muse:test-emberfall-prev",
                "family": "muse",
                "profile": "muse-code",
                "project": "emberfall-vr",
                "title": "Emberfall VR Quest OpenXR combat haptics build",
                "outcome_status": "High-Friction / Stalled",
                "friction_score": 64.0,
                "started_iso": "2026-12-11T05:45:00Z",
                "relevance": 11.0,
            },
            {
                "id": "agy:test-botos-loop",
                "family": "agy",
                "profile": "agy-cli",
                "project": "zoth-bot-os",
                "title": "Zoth Bot OS Project Bots cross-agent handoff UI",
                "outcome_status": "Shipped",
                "friction_score": 18.0,
                "started_iso": "2026-12-11T04:15:00Z",
                "relevance": 8.5,
            },
        ]
        needle = (q or proj).lower()
        if needle:
            tokens = [t for t in re.split(r"[\s,:/]+", needle) if len(t) >= 2]
            warnings = [
                w for w in mock_warnings
                if needle in f"{w['project']} {w['title']} {w['snippet']} {w['family']}".lower()
                or any(tok in f"{w['project']} {w['title']} {w['snippet']} {w['family']}".lower() for tok in tokens)
            ]
            memories = [
                m for m in mock_memories
                if needle in f"{m['project']} {m['title']} {m['family']}".lower()
                or any(tok in f"{m['project']} {m['title']} {m['family']}".lower() for tok in tokens)
            ]
            alerts = [a for a in mock_alerts if warnings or memories]
        else:
            warnings = mock_warnings
            memories = mock_memories
            alerts = mock_alerts

        return int(HTTPStatus.OK), {
            "ok": True,
            "vault_online": True,
            "simulated": True,
            "vault_url": base,
            "query": q,
            "project": proj,
            "open_loops_count": len(warnings),
            "high_severity_count": sum(1 for w in warnings if w["severity"] == "high"),
            "breakage_warnings": warnings,
            "repetition_alerts": alerts,
            "related_memories": memories,
            "innovation_ideas": [],
            "injectable_brief": "<CHRONICLE_CONTINUITY_BRIEF>Simulated Vault recall</CHRONICLE_CONTINUITY_BRIEF>",
        }

    from_overview = not q and not proj
    if from_overview:
        target = f"{base}/api/continuity/overview?type=unfinished&status=open"
    else:
        params: dict[str, str] = {"q": q or proj}
        if proj:
            params["project"] = proj
        target = f"{base}/api/continuity/recall?{urllib.parse.urlencode(params)}"

    req = urllib.request.Request(
        target,
        headers={"Accept": "application/json", "User-Agent": f"zoth-bot-os/{VERSION}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(0.2, min(3.0, float(timeout)))) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data: Any = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                data = {}
            raw_warns = data.get("items") if from_overview else data.get("breakage_warnings")
            warns_src: list[Any] = raw_warns if isinstance(raw_warns, list) else []
            warnings: list[dict[str, Any]] = []
            for item in warns_src[:6]:
                if not isinstance(item, dict):
                    continue
                if from_overview and str(item.get("item_type") or "unfinished") != "unfinished":
                    continue
                warnings.append({
                    "id": item.get("id"),
                    "conversation_id": str(item.get("conversation_id") or ""),
                    "family": str(item.get("family") or ""),
                    "project": str(item.get("project") or ""),
                    "title": str(item.get("title") or "")[:140],
                    "snippet": str(item.get("snippet") or "")[:240],
                    "severity": str(item.get("severity") or "medium").lower(),
                    "status": str(item.get("status") or "open").lower(),
                    "timestamp_iso": str(item.get("timestamp_iso") or ""),
                    "match_score": int(item.get("match_score") or 0),
                })

            raw_alerts = data.get("repetition_alerts")
            alerts_src: list[Any] = raw_alerts if isinstance(raw_alerts, list) else []
            alerts = [
                {
                    "type": str(a.get("type") or "alert"),
                    "title": str(a.get("title") or "")[:120],
                    "detail": str(a.get("detail") or "")[:220],
                }
                for a in alerts_src[:3]
                if isinstance(a, dict)
            ]

            raw_mems = data.get("related_memories")
            mems_src: list[Any] = raw_mems if isinstance(raw_mems, list) else []
            memories = [
                {
                    "id": str(m.get("id") or ""),
                    "family": str(m.get("family") or ""),
                    "profile": str(m.get("profile") or ""),
                    "project": str(m.get("project") or ""),
                    "title": str(m.get("title") or "")[:120],
                    "outcome_status": str(m.get("outcome_status") or ""),
                    "friction_score": float(m.get("friction_score") or 0.0),
                    "started_iso": str(m.get("started_iso") or ""),
                    "relevance": float(m.get("relevance") or 0.0),
                }
                for m in mems_src[:4]
                if isinstance(m, dict)
            ]

            raw_ideas = data.get("innovation_ideas")
            ideas_src: list[Any] = raw_ideas if isinstance(raw_ideas, list) else []
            ideas = [
                {
                    "id": i.get("id"),
                    "project": str(i.get("project") or ""),
                    "title": str(i.get("title") or "")[:120],
                    "snippet": str(i.get("snippet") or "")[:200],
                }
                for i in ideas_src[:3]
                if isinstance(i, dict)
            ]

            return int(HTTPStatus.OK), {
                "ok": True,
                "vault_online": True,
                "vault_url": base,
                "query": q,
                "project": proj,
                "open_loops_count": len(warnings),
                "high_severity_count": sum(1 for w in warnings if w["severity"] == "high"),
                "breakage_warnings": warnings,
                "repetition_alerts": alerts,
                "related_memories": memories,
                "innovation_ideas": ideas,
                "injectable_brief": str(data.get("injectable_brief") or "")[:1200],
            }
    except Exception as exc:
        return int(HTTPStatus.OK), {
            "ok": False,
            "vault_online": False,
            "error": "vault_unreachable",
            "vault_url": base,
            "query": q,
            "project": proj,
            "open_loops_count": 0,
            "high_severity_count": 0,
            "breakage_warnings": [],
            "repetition_alerts": [],
            "related_memories": [],
            "innovation_ideas": [],
            "injectable_brief": "",
            "detail": str(exc),
        }


def _autobot_proxy_json(
    method: str,
    subpath: str,
    *,
    body: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    """Proxy a JSON request to the local Zoth AutoBot Governor (:8192) with safe test-mode support."""
    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_AUTOBOT_URL"):
        if subpath.startswith("/api/overview"):
            return int(HTTPStatus.OK), {
                "ok": True,
                "online": True,
                "simulated": True,
                "service": "zoth-autobot",
                "version": "2.3.0",
                "autobot_url": _autobot_base_url(),
                "policy": dict(_TEST_AUTOBOT_POLICY),
                "summary": {
                    "total_sessions": 4,
                    "active_sessions": 3,
                    "agy_sessions": 1,
                    "hermes_sessions": 1,
                    "muse_sessions": 2,
                    "runtime_counts": {"agy": 1, "hermes": 1, "muse": 2},
                    "cross_agent_handoffs": 1,
                    "pre_compaction_rescues": 0,
                    "forge_ready": 1,
                    "evolve_ready": 0,
                    "incubating": 1,
                    "route_existing": 1,
                    "hold_observe": 1,
                    "fleet_health_score": 98,
                    "vault_online": True,
                },
                "handoffs": [
                    {
                        "entity": "emberfall-vr",
                        "name": "Emberfall Vr",
                        "runtimes": ["agy", "hermes", "muse"],
                        "session_ids": ["agy:test-emberfall-shader", "hermes:test-emberfall-ops", "muse:test-emberfall"],
                        "session_count": 3,
                        "top_session_id": "muse:test-emberfall",
                        "top_decision": "FORGE_BOT",
                        "max_context_fill_pct": 60.1,
                        "min_eta_minutes": 14.5,
                        "min_turns_to_compaction": 4.2,
                        "max_burn_tok_per_min": 8800.0,
                        "pre_compaction_rescue": False,
                        "urgency": "WARNING",
                        "matched_bot": None,
                        "recommended_action": "FORGE_SHARED_BOT",
                        "unify_action": "FORGE_BOT",
                        "already_unified": False,
                        "vault_continuity": {
                            "vault_online": True,
                            "cached": False,
                            "open_loops_count": 1,
                            "high_severity_count": 1,
                            "warning_lines": [
                                "[HIGH|muse:emberfall-vr] Quest OpenXR haptics null-reference on trigger release — guard OVRInput handle"
                            ],
                        },
                        "sessions": [
                            {"session_id": "agy:test-emberfall-shader", "runtime": "agy", "fill_pct": 44.0, "est_minutes_to_compaction": 28.0, "velocity_per_min": 4200.0, "decision": "INCUBATING"},
                            {"session_id": "hermes:test-emberfall-ops", "runtime": "hermes", "fill_pct": 38.5, "est_minutes_to_compaction": 34.0, "velocity_per_min": 3100.0, "decision": "HOLD_OBSERVE"},
                            {"session_id": "muse:test-emberfall", "runtime": "muse", "fill_pct": 60.1, "est_minutes_to_compaction": 14.5, "velocity_per_min": 8800.0, "decision": "FORGE_BOT"},
                        ],
                        "summary": "AGY ↔ HERMES ↔ MUSE active on 'emberfall-vr' — unify context under shared Project Bot memory.",
                    }
                ],
                "sessions": [
                    {
                        "session_id": "muse:test-emberfall",
                        "runtime": "muse",
                        "title": "Meta Quest OpenXR VR combat haptics in emberfall-vr",
                        "model": "muse-spark-1.3",
                        "is_active": True,
                        "is_subagent": False,
                        "decision": "FORGE_BOT",
                        "verdict_summary": "Optimal window reached — forge 'Emberfall Vr' as Game & Simulation Engineer.",
                        "composite_score": 0.89,
                        "timing_phase": "OPTIMAL_WINDOW",
                        "pre_compaction_rescue": False,
                        "already_forged": False,
                        "handoff": {"cross_agent": True, "runtimes": ["agy", "hermes", "muse"], "recommended_action": "FORGE_SHARED_BOT"},
                        "context_window": {
                            "fill_pct": 60.1,
                            "current_tokens": 192458,
                            "compaction_ceiling": 320000,
                            "velocity_per_min": 8800.0,
                            "est_minutes_to_compaction": 14.5,
                            "est_turns_to_compaction": 4.2,
                        },
                        "focus": {"dominant_entity": "emberfall-vr", "dominant_share": 0.78},
                        "telemetry": {"turn_count": 7, "mutation_count": 6, "subagent_count": 4},
                        "blueprint": {
                            "id": "emberfall-vr",
                            "name": "Emberfall Vr",
                            "tagline": "Meta Quest OpenXR VR combat haptics & shaders",
                            "project_path": "/home/zoth/NullAITech/emberfall-vr",
                            "default_engine": "agy",
                            "archetype_label": "Game & Simulation Engineer",
                        },
                    }
                ],
                "monitor_metrics": {"last_scan_ms": 0.4, "cache_hit_ratio": 0.99},
                "fleet_hygiene": {"health_score": 98, "duplicate_count": 0, "dormant_count": 0},
            }
        if subpath.startswith("/api/timeline"):
            return int(HTTPStatus.OK), {
                "ok": True,
                "online": True,
                "simulated": True,
                "service": "zoth-autobot",
                "version": "2.2.0",
                "autobot_url": _autobot_base_url(),
                "rescue_threshold_pct": 68.0,
                "fleet_burn_tok_per_min": 16100.0,
                "runtimes": [
                    {"runtime": "agy", "status": "ELEVATED", "session_count": 1, "max_fill_pct": 44.0, "burn_tok_per_min": 4200.0, "soonest_eta_min": 28.0},
                    {"runtime": "hermes", "status": "NOMINAL", "session_count": 1, "max_fill_pct": 38.5, "burn_tok_per_min": 3100.0, "soonest_eta_min": 34.0},
                    {"runtime": "muse", "status": "ELEVATED", "session_count": 2, "max_fill_pct": 60.1, "burn_tok_per_min": 8800.0, "soonest_eta_min": 14.5},
                ],
                "horizons": [
                    {
                        "session_id": "muse:test-emberfall",
                        "runtime": "muse",
                        "title": "Meta Quest OpenXR VR combat haptics in emberfall-vr",
                        "fill_pct": 60.1,
                        "velocity_per_min": 8800.0,
                        "est_minutes_to_compaction": 14.5,
                        "urgency": "WARNING",
                    }
                ],
            }
        if subpath == "/api/policy" and method == "POST":
            mode = str((body or {}).get("mode") or _TEST_AUTOBOT_POLICY["mode"]).strip().lower()
            if mode not in {"observe", "copilot", "autonomous"}:
                return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "invalid_mode", "allowed": ["observe", "copilot", "autonomous"]}
            _TEST_AUTOBOT_POLICY["mode"] = mode
            return int(HTTPStatus.OK), {"ok": True, "simulated": True, "policy": dict(_TEST_AUTOBOT_POLICY)}
        if subpath == "/api/forge" and method == "POST":
            sid = str((body or {}).get("session_id") or "").strip()
            if not sid:
                return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "session_id_required"}
            return int(HTTPStatus.OK), {"ok": True, "simulated": True, "session_id": sid, "action": "FORGE_BOT", "bot": {"id": "emberfall-vr", "name": "Emberfall Vr"}}
        if subpath == "/api/feedback" and method == "POST":
            ftype = str((body or {}).get("feedback_type") or "").strip()
            if ftype not in {"dismiss_overbot", "force_underbot", "approve", "unsnooze", "reset_calibration"}:
                return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "invalid_feedback_type"}
            return int(HTTPStatus.OK), {"ok": True, "simulated": True, "feedback_type": ftype, "policy": dict(_TEST_AUTOBOT_POLICY)}

    base = _autobot_base_url()
    target = f"{base}{subpath}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json", "User-Agent": f"zoth-bot-os/{VERSION}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(target, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed: Any = json.loads(raw) if raw.strip() else {"ok": True}
            if isinstance(parsed, dict):
                out: dict[str, Any] = dict(parsed)
                out.setdefault("online", True)
                out.setdefault("autobot_url", base)
                return resp.status, out
            return resp.status, {"ok": True, "online": True, "autobot_url": base, "data": parsed}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            err_raw: Any = json.loads(raw)
        except Exception:
            err_raw = {"ok": False, "error": "autobot_http_error", "detail": raw[:300]}
        if isinstance(err_raw, dict):
            err_out: dict[str, Any] = dict(err_raw)
            err_out.setdefault("online", True)
            err_out.setdefault("autobot_url", base)
            return exc.code, err_out
        return exc.code, {"ok": False, "online": True, "autobot_url": base, "error": "autobot_http_error"}
    except Exception as exc:
        return int(HTTPStatus.OK if method == "GET" else HTTPStatus.BAD_GATEWAY), {
            "ok": False,
            "online": False,
            "error": "autobot_unreachable",
            "autobot_url": base,
            "detail": str(exc),
        }


def _extract_json_blob(text: str) -> Any:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        idx = raw.find("{")
        if idx != -1:
            return json.loads(raw[idx:])
        idx_arr = raw.find("[")
        if idx_arr != -1:
            return json.loads(raw[idx_arr:])
        raise


def _run_quick_macro(macro_id: str, server_port: int = 8190) -> tuple[int, dict[str, Any]]:
    clean = (macro_id or "").strip().lower()
    meta = next((m for m in QUICK_MACROS if m["id"] == clean), None)
    if meta is None:
        return (
            int(HTTPStatus.BAD_REQUEST),
            {
                "ok": False,
                "error": "unknown_macro",
                "macro_id": clean,
                "allowed_macros": list(QUICK_MACRO_IDS),
                "message": f"Macro '{clean}' is not registered",
            },
        )

    t0 = time.monotonic()

    try:
        if clean == "fleet-health":
            targets = [
                {"id": "chronicle-vault", "name": "Chronicle Vault", "port": 8161, "path": "/health"},
                {"id": "zoth-studio", "name": "Zoth Studio v2", "port": 3000, "path": "/"},
            ]
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(targets)) as pool:
                probed = list(pool.map(_probe_port, targets))

            bot_os_entry = {
                "id": "zoth-bot-os",
                "name": "Zoth Bot OS",
                "port": int(server_port),
                "url": f"http://127.0.0.1:{server_port}",
                "online": True,
                "http_status": 200,
                "version": VERSION,
                "latency_ms": 0.0,
            }
            services = [bot_os_entry, *probed]
            telemetry = _build_system_telemetry()

            online_count = sum(1 for s in services if s["online"])
            ram = telemetry.get("ram") or {}
            disk = telemetry.get("disk") or {}
            cpu = telemetry.get("cpu") or {}
            gpu = telemetry.get("gpu") or {}

            ram_str = (
                f"{ram['used_mb'] / 1024:.1f}/{ram['total_mb'] / 1024:.0f} GB ({ram['used_pct']}%)"
                if ram.get("available")
                else "N/A"
            )
            disk_str = f"{disk['free_gb']:.1f} GB free" if disk.get("available") else "N/A"
            cpu_str = f"{cpu['temp_c']:.1f}°C" if cpu.get("available") and cpu.get("temp_c") is not None else "N/A"
            gpu_str = (
                f"{gpu['vram_used_mb']:.0f}/{gpu['vram_total_mb']:.0f} MB · {gpu['temp_c']:.0f}°C"
                if gpu.get("available") and gpu.get("vram_used_mb") is not None
                else "Standby"
            )

            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": f"{online_count}/{len(services)} core services online · RAM {ram_str} · Disk {disk_str}",
                    "metrics": [
                        {"label": "Core Services", "value": f"{online_count}/{len(services)} LIVE"},
                        {"label": "RAM", "value": ram_str},
                        {"label": "Disk Free", "value": disk_str},
                        {"label": "CPU Temp", "value": cpu_str},
                        {"label": "GPU", "value": gpu_str},
                    ],
                    "data": {
                        "version": VERSION,
                        "services": services,
                        "telemetry": telemetry,
                    },
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        if clean == "cove-summary":
            cove_mod = _load_optional_module("cove_bridge")
            if cove_mod is None:
                return (
                    int(HTTPStatus.SERVICE_UNAVAILABLE),
                    {"ok": False, "macro_id": clean, "error": "cove_bridge_unavailable"},
                )
            include_sites = os.environ.get("ZOTH_BOT_TEST_MODE") != "1"
            status_data = cove_mod.get_cove_status(include_sites=include_sites)
            kb = status_data.get("knowledge") or {}
            sites_summary = status_data.get("sites_summary") or {}
            cli = status_data.get("netlify_cli") or {}
            doc_count = int(kb.get("doc_count", 0))
            section_count = int(kb.get("section_count", 0))
            site_count = int(sites_summary.get("count", 0))
            logged_in = bool(cli.get("logged_in", False))
            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": f"{doc_count} Cove KB docs ({section_count} sections) · {site_count} Netlify sites",
                    "metrics": [
                        {"label": "KB Docs", "value": str(doc_count)},
                        {"label": "KB Sections", "value": str(section_count)},
                        {"label": "Netlify Sites", "value": str(site_count)},
                        {"label": "Netlify CLI", "value": "LOGGED IN" if logged_in else "OFFLINE"},
                    ],
                    "data": {
                        "kb_doc_count": doc_count,
                        "kb_section_count": section_count,
                        "netlify_site_count": site_count,
                        "netlify_cli_logged_in": logged_in,
                        "recent_sites": sites_summary.get("recent_sites") or [],
                        "sites_error": sites_summary.get("error"),
                    },
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        if clean == "social-queue":
            sched_mod = _load_optional_module("social_scheduler")
            if sched_mod is None:
                return (
                    int(HTTPStatus.SERVICE_UNAVAILABLE),
                    {"ok": False, "macro_id": clean, "error": "social_scheduler_unavailable"},
                )
            listing = sched_mod.list_scheduled()
            all_jobs = listing.get("jobs") or []
            active_jobs = [j for j in all_jobs if j.get("status") == "scheduled"]
            next_due = active_jobs[0] if active_jobs else None
            scheduler_running = bool(listing.get("scheduler_running", False))
            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            next_label = (
                f"{next_due.get('platform', '').upper()} · {next_due.get('slug', '')} @ {next_due.get('run_at_iso', '')}"
                if next_due
                else "None queued"
            )
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": (
                        f"{len(active_jobs)} scheduled job(s) active ({len(all_jobs)} total) · Next: {next_label}"
                    ),
                    "metrics": [
                        {"label": "Active Queue", "value": str(len(active_jobs))},
                        {"label": "Total Logged", "value": str(len(all_jobs))},
                        {"label": "Ticker", "value": "RUNNING" if scheduler_running else "STANDBY"},
                        {"label": "Next Due", "value": next_due.get("run_at_iso", "—") if next_due else "None"},
                    ],
                    "data": {
                        "scheduled_count": len(active_jobs),
                        "total_count": len(all_jobs),
                        "scheduler_running": scheduler_running,
                        "next_due": next_due,
                    },
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        if clean == "bolt-status":
            health = bolt_bridge.check_bolt_health()
            sites = bolt_bridge.list_generated_sites()
            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": (
                        f"Zoth Bolt ({health.get('engine') or 'offline'}) "
                        f"{'LIVE on :5173' if health.get('online') else 'OFFLINE'} · {len(sites)} local business site(s)"
                    ),
                    "metrics": [
                        {"label": "Engine", "value": str(health.get("engine") or "OFFLINE")},
                        {"label": "Status", "value": "LIVE" if health.get("online") else "DOWN"},
                        {"label": "Generated Sites", "value": str(len(sites))},
                        {"label": "Latency", "value": f"{health.get('latency_ms', 0)} ms"},
                    ],
                    "data": {"bolt": health, "sites_count": len(sites)},
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        if clean == "bots-summary":
            listing = bot_registry.list_bots()
            bots = listing.get("bots") or []
            total_mems = sum(int(b.get("memory_count") or 0) for b in bots)
            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": (
                        f"{len(bots)} Project Bot(s) · {total_mems} tagged memories · "
                        f"Auto-Bot {'ON' if listing.get('auto_bot_enabled') else 'OFF'}"
                    ),
                    "metrics": [
                        {"label": "Project Bots", "value": str(len(bots))},
                        {"label": "Tagged Memories", "value": str(total_mems)},
                        {"label": "Auto-Bot", "value": "ON" if listing.get("auto_bot_enabled") else "OFF"},
                    ],
                    "data": listing,
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        if clean == "autobot-governor":
            _code, ov = _autobot_proxy_json("GET", "/api/overview")
            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            if not ov.get("online"):
                return (
                    int(HTTPStatus.OK),
                    {
                        "ok": False,
                        "macro_id": clean,
                        "name": meta["name"],
                        "summary": f"Zoth AutoBot Governor offline ({ov.get('autobot_url', AUTOBOT_BASE_URL)})",
                        "metrics": [
                            {"label": "Status", "value": "OFFLINE"},
                            {"label": "Port", "value": ":8192"},
                        ],
                        "data": ov,
                        "duration_ms": duration_ms,
                        "timestamp": time.time(),
                    },
                )
            summ = ov.get("summary") or {}
            pol = ov.get("policy") or {}
            rt = summ.get("runtime_counts") or {}
            actionable = int(summ.get("forge_ready") or 0) + int(summ.get("evolve_ready") or 0) + int(summ.get("incubating") or 0)
            handoff_n = int(summ.get("cross_agent_handoffs") or 0)
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": (
                        f"AutoBot v{ov.get('version', '?')} ({str(pol.get('mode', 'copilot')).upper()}) · "
                        f"{summ.get('total_sessions', 0)} windows ({rt.get('agy', 0)} AGY · {rt.get('hermes', 0)} Hermes · {rt.get('muse', 0)} Muse) · "
                        f"{handoff_n} handoff(s) · {actionable} actionable"
                    ),
                    "metrics": [
                        {"label": "Mode", "value": str(pol.get("mode", "copilot")).upper()},
                        {"label": "Windows", "value": f"{summ.get('total_sessions', 0)} ({rt.get('muse', 0)} Muse)"},
                        {"label": "Handoffs", "value": str(handoff_n)},
                        {"label": "Actionable", "value": str(actionable)},
                    ],
                    "data": {
                        "version": ov.get("version"),
                        "policy": pol,
                        "summary": summ,
                        "handoffs": ov.get("handoffs") or [],
                    },
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        # comfy-status
        comfy_bin = shutil.which("zoth-comfy") or (
            "/home/zoth/.local/bin/zoth-comfy" if Path("/home/zoth/.local/bin/zoth-comfy").exists() else ""
        )
        if comfy_bin:
            cmd = [comfy_bin, "status", "--json"]
        elif COMFY_FOUNDRY_SCRIPT.is_file():
            cmd = [sys.executable, str(COMFY_FOUNDRY_SCRIPT), "status", "--json"]
        else:
            duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return (
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "macro_id": clean,
                    "name": meta["name"],
                    "summary": "zoth-comfy CLI not installed on this host",
                    "metrics": [
                        {"label": "CLI", "value": "MISSING"},
                        {"label": "Configured", "value": "NO"},
                    ],
                    "data": {"available": False, "configured": False, "presets": []},
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10.0, check=False)
        duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
        if proc.returncode != 0:
            return (
                int(HTTPStatus.OK),
                {
                    "ok": False,
                    "macro_id": clean,
                    "name": meta["name"],
                    "error": "comfy_status_failed",
                    "summary": (proc.stderr or proc.stdout or "zoth-comfy status failed").strip(),
                    "metrics": [{"label": "CLI", "value": "ERROR"}],
                    "data": {"available": True, "returncode": proc.returncode, "stderr": (proc.stderr or "").strip()},
                    "duration_ms": duration_ms,
                    "timestamp": time.time(),
                },
            )

        parsed = _extract_json_blob(proc.stdout) or {}
        configured = bool(parsed.get("configured", False))
        key_source = str(parsed.get("key_source") or "none")
        base_url = str(parsed.get("base_url") or "https://cloud.comfy.org")
        presets = parsed.get("presets") if isinstance(parsed.get("presets"), list) else []
        return (
            int(HTTPStatus.OK),
            {
                "ok": True,
                "macro_id": clean,
                "name": meta["name"],
                "summary": (
                    f"Comfy Cloud {'API key active' if configured else 'dry-run mode'} "
                    f"({key_source}) · {len(presets)} presets ready"
                ),
                "metrics": [
                    {"label": "Status", "value": "CONFIGURED" if configured else "DRY-RUN"},
                    {"label": "Key Source", "value": key_source},
                    {"label": "Presets", "value": str(len(presets))},
                    {"label": "Endpoint", "value": base_url.replace("https://", "")},
                ],
                "data": {
                    "available": True,
                    "configured": configured,
                    "key_source": key_source,
                    "base_url": base_url,
                    "presets": presets,
                },
                "duration_ms": duration_ms,
                "timestamp": time.time(),
            },
        )
    except Exception as exc:
        duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
        return (
            int(HTTPStatus.INTERNAL_SERVER_ERROR),
            {
                "ok": False,
                "macro_id": clean,
                "name": meta["name"],
                "error": "macro_execution_failed",
                "detail": str(exc),
                "duration_ms": duration_ms,
                "timestamp": time.time(),
            },
        )


class ZothBotHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Neutral banner (no interpreter fingerprint).
    server_version = "ZothBotOS"
    sys_version = ""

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

    def _is_loopback_origin(self, origin: str) -> bool:
        """Loopback-only CORS echo (no wildcard anywhere). Same-origin
        tailnet fetches need no CORS headers; cross-origin callers must be
        loopback (studio iframe)."""
        if not origin:
            return False
        try:
            host = urllib.parse.urlparse(origin).hostname or ""
        except Exception:
            return False
        return host in {"127.0.0.1", "localhost", "::1"} or host.endswith(".zoth")

    def _send_cors_headers(self) -> None:
        origin = self.headers.get("Origin") or ""
        if self._is_loopback_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def _is_allowed_host(self) -> bool:
        """Host allowlist: loopback + .zoth + tailnet (.ts.net / 100.64/10).
        The daemon intentionally also serves the Tailnet interface, so the
        tailnet identity space is allowed explicitly — never a bare wildcard."""
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        if not host:
            return False
        if host in {"127.0.0.1", "localhost", "::1"} or host.endswith((".zoth", ".ts.net")):
            return True
        try:
            import ipaddress
            # NOTE: ip.is_private is False for CGNAT on some stdlib versions,
            # so test 100.64/10 membership directly — it is the whole rule.
            return ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10")
        except ValueError:
            return False

    def _guard_host(self) -> bool:
        if self._is_allowed_host():
            return True
        self._send_json({"ok": False, "error": "forbidden"}, HTTPStatus.FORBIDDEN)
        return False

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        if self.command != "HEAD":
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
        if target.suffix.lower() == ".apk":
            ctype = "application/vnd.android.package-archive"
        if not ctype:
            ctype = "application/octet-stream"
        if self.command == "HEAD":
            size = target.stat().st_size
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Accept-Ranges", "bytes")
            self._security_headers()
            self.end_headers()
            return
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self._security_headers()
        self.end_headers()
        self.wfile.write(data)

    # ---- Chronicle Vault Proxy ----

    def _proxy_vault(self, method: str, target_path: str, query: str = "", body: bytes | None = None) -> None:
        base = _vault_base_url()
        url = f"{base}{target_path}"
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
                self._security_headers()
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(resp_body)
        except urllib.error.HTTPError as exc:
            err_body = exc.read()
            self.send_response(exc.code)
            self._send_cors_headers()
            self.send_header("Content-Type", exc.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(err_body)))
            self._security_headers()
            self.end_headers()
            if self.command != "HEAD":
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
            if hasattr(mod, "handle_schedule_api"):
                result = mod.handle_schedule_api(method=method, path=parsed.path, body=body_json)
            elif hasattr(mod, "handle_social_api"):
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
        if self.command == "HEAD":
            return

        try:
            for chunk in agent_runner.iter_sse(job_id):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # ---- Comfy Cloud Foundry Bridge ----

    def _run_comfy_cli(self, cli_args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
        if not COMFY_FOUNDRY_SCRIPT.is_file():
            raise FileNotFoundError(f"Comfy Foundry script not found: {COMFY_FOUNDRY_SCRIPT}")
        cmd = [sys.executable, str(COMFY_FOUNDRY_SCRIPT), *cli_args]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)

    @staticmethod
    def _extract_json_from_stdout(text: str) -> Any:
        raw = (text or "").strip()
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            idx = raw.find("{")
            if idx != -1:
                return json.loads(raw[idx:])
            idx_arr = raw.find("[")
            if idx_arr != -1:
                return json.loads(raw[idx_arr:])
            raise

    def _handle_comfy_status(self) -> None:
        if not COMFY_FOUNDRY_SCRIPT.is_file():
            self._send_json(
                {
                    "ok": False,
                    "available": False,
                    "error": "comfy_foundry_not_found",
                    "script": str(COMFY_FOUNDRY_SCRIPT),
                },
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
            return
        try:
            st_proc = self._run_comfy_cli(["status", "--json"], timeout=10.0)
            pr_proc = self._run_comfy_cli(["presets", "--json"], timeout=10.0)
            if st_proc.returncode != 0:
                self._send_json(
                    {
                        "ok": False,
                        "available": True,
                        "error": "comfy_status_failed",
                        "stderr": st_proc.stderr.strip(),
                    },
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                )
                return
            status_data = self._extract_json_from_stdout(st_proc.stdout) or {}
            presets_data = self._extract_json_from_stdout(pr_proc.stdout) if pr_proc.returncode == 0 else {}
            self._send_json(
                {
                    "ok": True,
                    "available": True,
                    "script": str(COMFY_FOUNDRY_SCRIPT),
                    "configured": bool(status_data.get("configured", False)),
                    "key_source": status_data.get("key_source", "none"),
                    "base_url": status_data.get("base_url", "https://cloud.comfy.org"),
                    "api_keys_url": status_data.get("api_keys_url", "https://platform.comfy.org/profile/api-keys"),
                    "presets": presets_data,
                    "preset_names": status_data.get("presets", list(presets_data.keys()) if isinstance(presets_data, dict) else []),
                    "timestamp": time.time(),
                }
            )
        except Exception as exc:
            self._send_json(
                {"ok": False, "error": "comfy_status_error", "detail": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def _handle_comfy_render(self) -> None:
        if not COMFY_FOUNDRY_SCRIPT.is_file():
            self._send_json(
                {
                    "ok": False,
                    "error": "comfy_foundry_not_found",
                    "script": str(COMFY_FOUNDRY_SCRIPT),
                },
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
            return
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        workflow = str(body.get("workflow") or body.get("preset") or "hero-specimen").strip()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            self._send_json(
                {"ok": False, "error": "missing_prompt", "message": "Field 'prompt' is required"},
                HTTPStatus.BAD_REQUEST,
            )
            return

        dry_run = bool(body.get("dry_run", False))
        out_path = str(body.get("out") or "").strip()
        if not out_path:
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            out_path = str(UPLOADS_DIR / f"comfy_{int(time.time() * 1000)}.png")

        cli_args = ["render", workflow, "--prompt", prompt, "--out", out_path]
        if body.get("negative") is not None:
            cli_args.extend(["--negative", str(body["negative"])])
        if body.get("seed") is not None:
            cli_args.extend(["--seed", str(int(body["seed"]))])
        if body.get("width") is not None:
            cli_args.extend(["--width", str(int(body["width"]))])
        if body.get("height") is not None:
            cli_args.extend(["--height", str(int(body["height"]))])
        if body.get("image_url"):
            cli_args.extend(["--image-url", str(body["image_url"])])
        if dry_run:
            cli_args.append("--dry-run")

        timeout = 20.0 if dry_run else float(body.get("max_wait", 300.0)) + 15.0
        t0 = time.monotonic()
        try:
            proc = self._run_comfy_cli(cli_args, timeout=timeout)
        except subprocess.TimeoutExpired:
            self._send_json(
                {"ok": False, "error": "comfy_render_timeout", "workflow": workflow},
                HTTPStatus.GATEWAY_TIMEOUT,
            )
            return
        except Exception as exc:
            self._send_json(
                {"ok": False, "error": "comfy_render_error", "detail": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )
            return

        duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or "").strip()
            status_code = HTTPStatus.PRECONDITION_FAILED if proc.returncode == 2 else HTTPStatus.BAD_REQUEST
            self._send_json(
                {
                    "ok": False,
                    "error": "comfy_api_key_missing" if proc.returncode == 2 else "comfy_render_failed",
                    "returncode": proc.returncode,
                    "message": err_msg,
                    "workflow": workflow,
                    "duration_ms": duration_ms,
                },
                status_code,
            )
            return

        try:
            parsed_out = self._extract_json_from_stdout(proc.stdout)
        except Exception:
            parsed_out = {"raw_stdout": proc.stdout.strip()}

        urls: list[str] = []
        if isinstance(parsed_out, dict) and isinstance(parsed_out.get("saved"), list):
            uploads_resolved = UPLOADS_DIR.resolve()
            for p_str in parsed_out["saved"]:
                try:
                    p_res = Path(p_str).resolve()
                    if str(p_res).startswith(str(uploads_resolved)):
                        urls.append(f"/uploads/{p_res.name}")
                except Exception:
                    pass

        self._send_json(
            {
                "ok": True,
                "dry_run": dry_run,
                "workflow": workflow,
                "duration_ms": duration_ms,
                "result": parsed_out,
                "urls": urls,
                "timestamp": time.time(),
            }
        )

    # ---- Vault Sync & Direct X Proxy ----

    def _handle_sync_vault(self) -> None:
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        vault_bin = shutil.which("zoth-memory-vault") or (
            "/home/zoth/.local/bin/zoth-memory-vault" if Path("/home/zoth/.local/bin/zoth-memory-vault").exists() else ""
        )
        if not vault_bin:
            self._send_json(
                {
                    "ok": False,
                    "error": "vault_cli_not_found",
                    "message": "zoth-memory-vault CLI not found in PATH",
                },
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
            return

        cmd = [vault_bin, "sync-recent"]
        if body.get("hours") is not None:
            try:
                hours_val = float(body["hours"])
                if hours_val > 0:
                    cmd.extend(["--hours", str(hours_val)])
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "invalid_hours"}, HTTPStatus.BAD_REQUEST)
                return

        timeout = float(body.get("timeout", 45.0))
        t0 = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            self._send_json(
                {
                    "ok": False,
                    "error": "sync_timeout",
                    "command": " ".join(cmd),
                    "timeout_sec": timeout,
                    "stdout": (exc.stdout or "").strip() if isinstance(exc.stdout, str) else "",
                    "stderr": (exc.stderr or "").strip() if isinstance(exc.stderr, str) else "",
                },
                HTTPStatus.GATEWAY_TIMEOUT,
            )
            return
        except Exception as exc:
            self._send_json(
                {"ok": False, "error": "sync_failed", "detail": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )
            return

        duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
        stdout_clean = (proc.stdout or "").strip()
        stderr_clean = (proc.stderr or "").strip()
        summary_lines = [ln for ln in stdout_clean.splitlines() if ln.strip()]
        summary = summary_lines[-1] if summary_lines else ("Vault sync completed" if proc.returncode == 0 else "Vault sync failed")
        self._send_json(
            {
                "ok": proc.returncode == 0,
                "command": " ".join(cmd),
                "returncode": proc.returncode,
                "duration_ms": duration_ms,
                "summary": summary,
                "stdout": stdout_clean,
                "stderr": stderr_clean,
                "timestamp": time.time(),
            },
            HTTPStatus.OK if proc.returncode == 0 else HTTPStatus.INTERNAL_SERVER_ERROR,
        )

    def _handle_social_x_direct(self) -> None:
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        # Default to dry_run=True so accidental live posts never happen unless explicitly toggled off
        if "dry_run" in body:
            dry_run = bool(body["dry_run"])
        elif "dryRun" in body:
            dry_run = bool(body["dryRun"])
        else:
            dry_run = True

        forward_payload = dict(body)
        if "handle" not in forward_payload and forward_payload.get("account"):
            forward_payload["handle"] = str(forward_payload["account"]).strip().lstrip("@")
        elif isinstance(forward_payload.get("handle"), str):
            forward_payload["handle"] = forward_payload["handle"].strip().lstrip("@")
        forward_payload["dryRun"] = dry_run
        forward_payload["dry_run"] = dry_run
        raw_payload = json.dumps(forward_payload, ensure_ascii=False).encode("utf-8")

        url = f"{X_CONNECTOR_URL}/api/post-now"
        req = urllib.request.Request(
            url,
            data=raw_payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": f"zoth-bot-os/{VERSION}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                resp_raw = resp.read().decode("utf-8", errors="replace")
                try:
                    data = json.loads(resp_raw)
                except Exception:
                    data = {"ok": True, "raw": resp_raw}
                if isinstance(data, dict):
                    data.setdefault("dry_run", dry_run)
                self._send_json(data, resp.status)
        except urllib.error.HTTPError as exc:
            err_raw = exc.read().decode("utf-8", errors="replace")
            try:
                err_data = json.loads(err_raw)
            except Exception:
                err_data = {"ok": False, "error": "x_connector_error", "detail": err_raw}
            if isinstance(err_data, dict):
                err_data.setdefault("dry_run", dry_run)
            self._send_json(err_data, exc.code)
        except Exception as exc:
            self._send_json(
                {
                    "ok": False,
                    "error": "x_connector_unreachable",
                    "connector_url": url,
                    "dry_run": dry_run,
                    "detail": str(exc),
                },
                HTTPStatus.BAD_GATEWAY,
            )

    # ---- HTTP Verbs ----

    def do_OPTIONS(self) -> None:
        if not self._guard_host():
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self._security_headers()
        self.end_headers()

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._guard_host():
            return
        if not self._check_auth(parsed):
            return

        path = parsed.path

        if path == "/health":
            self._send_json({
                "ok": True,
                "status": "ok",
                "service": "zoth-bot-os",
                "version": VERSION,
                "port": self.server.server_address[1],
                "tailscale_url": TAILSCALE_URL,
                "active_jobs": sum(1 for j in agent_runner.list_jobs() if j["status"] in {"queued", "running"}),
                "timestamp": time.time(),
            })
            return

        if path == "/api/models":
            qs = urllib.parse.parse_qs(parsed.query)
            force_ref = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
            self._send_json(model_registry.get_models_payload(force_refresh=force_ref))
            return

        if path == "/api/app/version":
            self._send_json(_build_app_version_info())
            return

        if path == "/api/threads":
            qs = urllib.parse.parse_qs(parsed.query)
            filter_bot = qs.get("bot_id", [""])[0].strip() if qs.get("bot_id") else None
            filter_q = qs.get("q", [""])[0].strip() if qs.get("q") else None
            threads = thread_store.list_threads(bot_id=filter_bot, query=filter_q)
            self._send_json({"ok": True, "count": len(threads), "threads": threads})
            return

        if path.startswith("/api/threads/"):
            thread_id = urllib.parse.unquote(path[len("/api/threads/"):]).strip("/")
            found = thread_store.get_thread(thread_id)
            if found is None:
                self._send_json({"ok": False, "error": "thread_not_found", "id": thread_id}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "thread": found})
            return

        if path == "/api/macros":
            self._send_json({"ok": True, "version": VERSION, "macros": list(QUICK_MACROS)})
            return

        if path == "/api/chat/jobs":
            self._send_json({"ok": True, "jobs": agent_runner.list_jobs()})
            return

        if path.startswith("/api/chat/jobs/"):
            job_id = urllib.parse.unquote(path[len("/api/chat/jobs/"):]).strip("/")
            snap = agent_runner.get_job_snapshot(job_id)
            if snap is None:
                self._send_json({"ok": False, "error": "job_not_found", "job_id": job_id}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "job": snap})
            return

        if path.startswith("/api/chat/stream/"):
            job_id = urllib.parse.unquote(path[len("/api/chat/stream/"):]).strip("/")
            self._handle_sse_stream(job_id)
            return

        if path == "/api/system/status":
            self._send_json(_build_system_status())
            return

        if path == "/api/system/telemetry":
            self._send_json(_build_system_telemetry())
            return

        if path == "/api/system/telemetry/history":
            hist = _get_telemetry_history()
            self._send_json({"ok": True, "service": "zoth-bot-os", "version": VERSION, "count": len(hist), "history": hist})
            return

        if path == "/api/system/logs":
            qs = urllib.parse.parse_qs(parsed.query)
            unit = qs.get("unit", ["zoth-bot-os"])[0]
            raw_lines = qs.get("lines", ["80"])[0]
            try:
                line_count = int(raw_lines)
            except ValueError:
                line_count = 80
            q = qs.get("q", [""])[0]
            code, payload = _read_service_logs(unit, lines=line_count, query=q)
            self._send_json(payload, code)
            return

        if path == "/api/comfy/status":
            self._handle_comfy_status()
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
        if path == "/api/vault/recall":
            qs = urllib.parse.parse_qs(parsed.query)
            q_val = (qs.get("q", [""])[0] or "").strip()
            proj_val = (qs.get("project", [""])[0] or "").strip()
            code, payload = _vault_recall_json(q_val, project=proj_val)
            self._send_json(payload, code)
            return

        # Zoth AutoBot Governor bridge (:8192)
        if path == "/api/autobot/overview":
            qs = urllib.parse.parse_qs(parsed.query)
            refresh_q = "?refresh=1" if qs.get("refresh", ["0"])[0] in {"1", "true", "yes"} else ""
            code, payload = _autobot_proxy_json("GET", f"/api/overview{refresh_q}")
            if isinstance(payload, dict) and isinstance(payload.get("sessions"), list):
                sessions_all = payload["sessions"]
                by_sid = {str(s.get("session_id") or ""): s for s in sessions_all if isinstance(s, dict)}
                # Enrich handoffs with ETA / urgency fallbacks for seamless compatibility across v2.1 & v2.2 daemons
                if isinstance(payload.get("handoffs"), list):
                    for h in payload["handoffs"]:
                        if not isinstance(h, dict):
                            continue
                        member_ids = h.get("session_ids") if isinstance(h.get("session_ids"), list) else []
                        members = [by_sid[sid] for sid in member_ids if sid in by_sid]
                        if h.get("min_eta_minutes") is None and members:
                            etas: list[float] = []
                            for m in members:
                                eta_val = (m.get("context_window") or {}).get("est_minutes_to_compaction")
                                if eta_val is not None:
                                    etas.append(float(eta_val))
                            if etas:
                                h["min_eta_minutes"] = round(min(etas), 1)
                        if not h.get("urgency"):
                            fill_v = float(h.get("max_context_fill_pct") or 0.0)
                            eta_v = h.get("min_eta_minutes")
                            if h.get("pre_compaction_rescue") or fill_v >= 68.0 or (eta_v is not None and float(eta_v) <= 10.0):
                                h["urgency"] = "CRITICAL"
                            elif fill_v >= 45.0 or (eta_v is not None and float(eta_v) <= 30.0):
                                h["urgency"] = "WARNING"
                            else:
                                h["urgency"] = "NOMINAL"
                        h.setdefault("unify_action", "EVOLVE_BOT" if h.get("matched_bot") else "FORGE_BOT")
                # Keep payload compact for mobile WebView while preserving top actionable + active windows
                order = {"FORGE_BOT": 0, "EVOLVE_BOT": 1, "INCUBATING": 2, "ROUTE_EXISTING": 3, "HOLD_OBSERVE": 4}
                ranked = sorted(
                    sessions_all,
                    key=lambda s: (
                        0 if (s.get("handoff") or {}).get("cross_agent") else 1,
                        order.get(str(s.get("decision") or ""), 5),
                        0 if s.get("is_active") else 1,
                        -float(s.get("composite_score") or 0.0),
                    ),
                )
                payload["top_sessions"] = ranked[:8]
            self._send_json(payload, code)
            return

        if path == "/api/autobot/timeline":
            q_str = f"?{parsed.query}" if parsed.query else ""
            code, payload = _autobot_proxy_json("GET", f"/api/timeline{q_str}")
            self._send_json(payload, code)
            return

        # Live Agent Fleet, Konsole Control & Hardware Telemetry HUD
        if path == "/api/fleet" or path.startswith("/api/fleet/"):
            self._delegate_module("fleet_hud", "GET", parsed)
            return

        # Project Bots & Zoth Bolt (bolt.diy) bridges
        if path == "/api/bots" or path.startswith("/api/bots/"):
            self._delegate_module("bot_registry", "GET", parsed)
            return
        if path == "/api/bolt" or path.startswith("/api/bolt/"):
            self._delegate_module("bolt_bridge", "GET", parsed)
            return

        # Optional delegated engines
        if path == "/api/social/schedule" or path.startswith("/api/social/schedule/"):
            self._delegate_module("social_scheduler", "GET", parsed)
            return
        if path == "/api/social" or path.startswith("/api/social/"):
            self._delegate_module("social_engine", "GET", parsed)
            return
        if path == "/api/cove" or path.startswith("/api/cove/"):
            self._delegate_module("cove_bridge", "GET", parsed)
            return

        # Media & Bolt Local Business Live Preview static mounts
        if path.startswith("/bolt-preview/"):
            rel = path[len("/bolt-preview/"):].lstrip("/")
            parts = rel.split("/", 1)
            slug = parts[0] if parts else ""
            sub = parts[1] if len(parts) > 1 and parts[1] else "index.html"
            site_root = bolt_bridge.get_sites_dir() / slug
            if slug and site_root.is_dir():
                self._serve_file(site_root, sub, fallback_index=True)
                return
            self._send_json({"ok": False, "error": "preview_site_not_found", "slug": slug}, HTTPStatus.NOT_FOUND)
            return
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
        if not self._guard_host():
            return
        if not self._check_auth(parsed):
            return

        path = parsed.path

        if path == "/api/threads":
            try:
                body = self._read_json_body()
                created, record = thread_store.upsert_thread(body)
                self._send_json(
                    {"ok": True, "created": created, "id": record["id"], "thread": record},
                    HTTPStatus.CREATED if created else HTTPStatus.OK,
                )
            except ValueError as exc:
                self._send_json({"ok": False, "error": "bad_request", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"ok": False, "error": "thread_save_failed", "message": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path.startswith("/api/threads/") and path.endswith("/fork"):
            thread_id = urllib.parse.unquote(path[len("/api/threads/"):-len("/fork")]).strip("/")
            try:
                body = self._read_json_body()
            except Exception:
                body = {}
            up_to = body.get("up_to_index")
            up_to_int = int(up_to) if isinstance(up_to, int) else None
            forked = thread_store.fork_thread(thread_id, title=str(body.get("title") or "") or None, up_to_index=up_to_int)
            if forked is None:
                self._send_json({"ok": False, "error": "thread_not_found", "id": thread_id}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "id": forked["id"], "thread": forked}, HTTPStatus.CREATED)
            return

        if path == "/api/macros/run":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            macro_id = str(body.get("id") or body.get("macro") or body.get("macro_id") or "")
            code, payload = _run_quick_macro(macro_id, server_port=self.server.server_address[1])
            self._send_json(payload, code)
            return

        if path in {"/api/chat/run", "/api/chat"}:
            try:
                body = self._read_json_body()
                raw_prompt = str(body.get("prompt") or body.get("message") or "")
                attachments = body.get("attachments")
                first_attachment = ""
                if isinstance(attachments, list) and attachments:
                    first_attachment = str(attachments[0] or "")

                requested_bot_id = str(body.get("bot_id") or "").strip()
                auto_bot_flag = body.get("auto_bot")
                auto_bot_event: dict[str, Any] | None = None
                active_bot: dict[str, Any] | None = None

                if requested_bot_id:
                    active_bot = bot_registry.get_bot(requested_bot_id, include_memories=False)
                else:
                    reg_state = bot_registry.list_bots()
                    should_auto = (
                        bool(auto_bot_flag)
                        if auto_bot_flag is not None
                        else bool(reg_state.get("auto_bot_enabled", True))
                    )
                    if should_auto and raw_prompt.strip():
                        analysis = bot_registry.analyze_for_project_bot(
                            raw_prompt,
                            messages=body.get("history") if isinstance(body.get("history"), list) else None,
                        )
                        if analysis.get("matched_bot"):
                            active_bot = analysis["matched_bot"]
                            auto_bot_event = {
                                "event": "routed",
                                "bot": active_bot,
                                "reasons": analysis.get("reasons") or [],
                                "score": analysis.get("score", 0),
                            }
                        elif analysis.get("should_create") and analysis.get("proposed_bot"):
                            proposal = dict(analysis["proposed_bot"])
                            proposal["initial_memory"] = (
                                f"Auto-created Project Bot ({'; '.join(analysis.get('reasons') or [])}). "
                                f"Trigger: {raw_prompt.strip()[:140]}"
                            )
                            _, active_bot = bot_registry.upsert_bot(proposal)
                            auto_bot_event = {
                                "event": "auto_created",
                                "bot": active_bot,
                                "reasons": analysis.get("reasons") or [],
                                "score": analysis.get("score", 0),
                            }

                effective_prompt = raw_prompt
                effective_cwd = str(body.get("cwd")) if body.get("cwd") else None
                bot_context_meta: dict[str, Any] = {}
                on_complete_cb = None

                if active_bot:
                    effective_prompt, bot_cwd, bot_context_meta = bot_registry.build_prompt_with_bot_context(
                        active_bot["id"], raw_prompt
                    )
                    if not effective_cwd and bot_cwd:
                        effective_cwd = bot_cwd
                    bot_id_captured = active_bot["id"]
                    raw_prompt_captured = raw_prompt

                    def _save_bot_mem(completed_job: Any, assistant_text: str) -> None:
                        bot_registry.record_turn_memory(
                            bot_id_captured,
                            raw_prompt_captured,
                            assistant_text,
                            engine=completed_job.engine,
                            model=completed_job.model,
                        )

                    on_complete_cb = _save_bot_mem

                raw_add_dirs = body.get("add_dirs")
                add_dirs = [str(d).strip() for d in raw_add_dirs if str(d).strip()] if isinstance(raw_add_dirs, list) else []

                job = agent_runner.start_job(
                    engine=str(body.get("engine") or (active_bot.get("default_engine") if active_bot else "") or "hermes"),
                    prompt=effective_prompt,
                    model=str(body.get("model") or (active_bot.get("default_model") if active_bot else "") or ""),
                    provider=str(body.get("provider") or ""),
                    effort=str(body.get("effort") or body.get("reasoning_effort") or ""),
                    mode=str(body.get("mode") or body.get("agy_mode") or ""),
                    sandbox=bool(body.get("sandbox", False)),
                    auto_approve=bool(body.get("auto_approve", True)),
                    add_dirs=add_dirs,
                    session_id=str(body.get("session_id") or ""),
                    image_path=str(body.get("image_path") or first_attachment or ""),
                    cwd=effective_cwd,
                    on_complete=on_complete_cb,
                )
                self._send_json(
                    {
                        "ok": True,
                        "job_id": job.job_id,
                        "stream_url": f"/api/chat/stream/{job.job_id}",
                        "job": job.to_summary(),
                        "bot": active_bot,
                        "bot_context": bot_context_meta,
                        "auto_bot_event": auto_bot_event,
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

        # System, App Update, Signal & Comfy Foundry POST endpoints
        if path == "/api/app/update":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            code, payload = _execute_app_update(str(body.get("action") or "check"))
            self._send_json(payload, code)
            return
        if path == "/api/signal/notify":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            code, payload = _send_signal_notify(str(body.get("text") or body.get("message") or ""), str(body.get("recipient") or ""))
            self._send_json(payload, code)
            return
        if path == "/api/cove/ping":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            code, payload = _ping_live_url(str(body.get("url") or ""))
            self._send_json(payload, code)
            return
        if path == "/api/system/sync-vault":
            self._handle_sync_vault()
            return
        if path == "/api/system/action":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            code, payload = _execute_allowlisted_action(str(body.get("action") or ""))
            self._send_json(payload, code)
            return
        if path == "/api/comfy/render":
            self._handle_comfy_render()
            return

        # Direct X Connector proxy & Playbook Scheduler (must precede generic /api/social/* delegate)
        if path == "/api/social/x-direct":
            self._handle_social_x_direct()
            return
        if path == "/api/social/schedule" or path.startswith("/api/social/schedule/"):
            self._delegate_module("social_scheduler", "POST", parsed)
            return

        # Chronicle Vault proxy POST
        if path == "/api/continuity/resolve":
            raw = self._read_body_bytes()
            self._proxy_vault("POST", "/api/continuity/resolve", parsed.query, body=raw)
            return

        # Zoth AutoBot Governor proxy actions (:8192)
        if path == "/api/autobot/handoffs/unify":
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            top_sid = str(body.get("top_session_id") or body.get("session_id") or "").strip()
            entity = str(body.get("entity") or "").strip()
            name = str(body.get("name") or "").strip()
            if not top_sid and not entity and not name:
                self._send_json(
                    {"ok": False, "error": "handoff_target_required", "message": "Provide top_session_id or entity"},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            raw_rts_val = body.get("runtimes")
            raw_rts: list[Any] = list(raw_rts_val) if isinstance(raw_rts_val, list) else []
            runtimes = sorted({str(r).strip().lower() for r in raw_rts if str(r).strip()})
            action = str(body.get("action") or "FORGE_BOT").strip().upper()
            if action not in {"FORGE_BOT", "EVOLVE_BOT"}:
                action = "FORGE_BOT"

            autobot_synced = False
            forged_bot_meta: dict[str, Any] = {}
            autobot_resp: dict[str, Any] = {}
            if top_sid:
                ab_code, ab_payload = _autobot_proxy_json(
                    "POST",
                    "/api/forge",
                    body={"session_id": top_sid, "action": action, "sync_to_bot_os": True},
                    timeout=10.0,
                )
                autobot_resp = ab_payload if isinstance(ab_payload, dict) else {}
                if 200 <= ab_code < 300 and autobot_resp.get("ok"):
                    autobot_synced = True
                    if isinstance(autobot_resp.get("bot"), dict):
                        forged_bot_meta = dict(autobot_resp["bot"])

            bot_slug = bot_registry.slugify(str(forged_bot_meta.get("id") or entity or name or top_sid))
            bot_name = str(forged_bot_meta.get("name") or name or bot_slug.replace("-", " ").title()).strip()
            rt_chain = " ↔ ".join(r.upper() for r in runtimes) if runtimes else "MULTI-RUNTIME"
            eta_val = body.get("min_eta_minutes")
            fill_val = body.get("max_context_fill_pct")
            eta_parts: list[str] = []
            if fill_val is not None:
                eta_parts.append(f"peak {round(float(fill_val))}% CTX")
            if eta_val is not None:
                eta_parts.append(f"ETA ~{round(float(eta_val), 1)}m")
            eta_suffix = f" ({', '.join(eta_parts)})" if eta_parts else ""

            upsert_payload: dict[str, Any] = {
                "id": bot_slug,
                "name": bot_name,
                "tagline": str(
                    forged_bot_meta.get("tagline")
                    or f"Unified Shared Project Bot ({rt_chain}) for {bot_name}"
                ),
                "project_path": str(forged_bot_meta.get("project_path") or body.get("project_path") or ""),
                "domain": str(forged_bot_meta.get("domain") or body.get("domain") or ""),
                "default_engine": str(forged_bot_meta.get("default_engine") or ("agy" if "agy" in runtimes else "hermes")),
                "default_model": str(forged_bot_meta.get("default_model") or ""),
                "keywords": list({*(forged_bot_meta.get("keywords") or []), bot_slug, *runtimes}),
                "auto_created": True,
            }
            if forged_bot_meta.get("system_prompt"):
                upsert_payload["system_prompt"] = str(forged_bot_meta["system_prompt"])

            created, bot_summary = bot_registry.upsert_bot(upsert_payload)
            mem_text = (
                f"Unified Cross-Agent Handoff ({rt_chain}) for {bot_name}{eta_suffix} — "
                f"shared bot:{bot_slug} memory active across runtimes."
            )
            handoff_mem = bot_registry.add_memory(
                bot_summary["id"],
                mem_text,
                kind="decision",
                pinned=True,
                source="autobot-handoff",
            )
            refreshed_bot = bot_registry.get_bot(bot_summary["id"], include_memories=False) or bot_summary
            self._send_json(
                {
                    "ok": True,
                    "unified": True,
                    "created": created,
                    "action": action,
                    "entity": entity or bot_slug,
                    "runtimes": runtimes,
                    "bot": refreshed_bot,
                    "handoff_memory": handoff_mem,
                    "autobot_synced": autobot_synced,
                    "autobot_response": autobot_resp,
                },
                HTTPStatus.OK,
            )
            return

        if path in {"/api/autobot/policy", "/api/autobot/forge", "/api/autobot/feedback"}:
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            sub = path.replace("/api/autobot/", "/api/", 1)
            code, payload = _autobot_proxy_json("POST", sub, body=body, timeout=10.0)
            self._send_json(payload, code)
            return

        # Live Agent Fleet, Konsole Control & Hardware Telemetry HUD
        if path == "/api/fleet" or path.startswith("/api/fleet/"):
            self._delegate_module("fleet_hud", "POST", parsed)
            return

        # Project Bots & Zoth Bolt (bolt.diy) POST endpoints
        if path == "/api/bots" or path.startswith("/api/bots/"):
            self._delegate_module("bot_registry", "POST", parsed)
            return
        if path == "/api/bolt" or path.startswith("/api/bolt/"):
            self._delegate_module("bolt_bridge", "POST", parsed)
            return

        # Optional delegated engines
        if path == "/api/social" or path.startswith("/api/social/"):
            self._delegate_module("social_engine", "POST", parsed)
            return
        if path == "/api/cove" or path.startswith("/api/cove/"):
            self._delegate_module("cove_bridge", "POST", parsed)
            return

        self._send_json({"ok": False, "error": "not_found", "path": path}, HTTPStatus.NOT_FOUND)

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._guard_host():
            return
        if not self._check_auth(parsed):
            return
        if parsed.path.startswith("/api/threads/"):
            thread_id = urllib.parse.unquote(parsed.path[len("/api/threads/"):]).strip("/")
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "error": "invalid_json", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            updated = thread_store.patch_thread(thread_id, body)
            if updated is None:
                self._send_json({"ok": False, "error": "thread_not_found", "id": thread_id}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "id": updated["id"], "thread": updated})
            return
        self._send_json({"ok": False, "error": "not_found", "path": parsed.path}, HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._guard_host():
            return
        if not self._check_auth(parsed):
            return
        if parsed.path.startswith("/api/threads/"):
            thread_id = urllib.parse.unquote(parsed.path[len("/api/threads/"):]).strip("/")
            deleted = thread_store.delete_thread(thread_id)
            if not deleted:
                self._send_json({"ok": False, "error": "thread_not_found", "id": thread_id}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "deleted": True, "id": thread_id})
            return
        if parsed.path.startswith("/api/bots/"):
            self._delegate_module("bot_registry", "DELETE", parsed)
            return
        if parsed.path.startswith("/api/bolt/"):
            self._delegate_module("bolt_bridge", "DELETE", parsed)
            return
        if parsed.path == "/api/social/schedule" or parsed.path.startswith("/api/social/schedule/"):
            self._delegate_module("social_scheduler", "DELETE", parsed)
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


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that suppresses noisy BrokenPipeError tracebacks from mobile disconnect aborts."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def run_server(host: str = "127.0.0.1", port: int = 8190) -> None:
    ensure_dirs()
    sched_mod = _load_optional_module("social_scheduler")
    if sched_mod is not None and hasattr(sched_mod, "start_scheduler"):
        sched_mod.start_scheduler()
    server = QuietThreadingHTTPServer((host, port), ZothBotHandler)
    server.daemon_threads = True
    print(f"Zoth Bot OS v{VERSION} listening on http://{host}:{port} (Tailscale: {TAILSCALE_URL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if sched_mod is not None and hasattr(sched_mod, "stop_scheduler"):
            sched_mod.stop_scheduler()
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Zoth Bot OS Core Backend Server")
    parser.add_argument("--host", default=os.environ.get("ZOTH_BOT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ZOTH_BOT_PORT", "8190")))
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
