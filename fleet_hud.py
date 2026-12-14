#!/usr/bin/env python3
"""Zoth Bot OS — Live Agent Fleet, Konsole Control & Hardware Telemetry HUD.

Provides loopback/Tailscale-safe inspection and control of active Konsole
agent sessions (AGY, Meta Muse Code, Hermes Agent, and helper daemons),
attached USB serial / ADB hardware boards, live companion web surfaces, and
one-click spawn/resume into Konsole tabs.

Python stdlib only. Communicates with KDE Konsole over session D-Bus via
qdbus6/qdbus and reads local /proc + session metadata read-only.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import glob
import http.client
import json
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.parse
from http import HTTPStatus
from pathlib import Path
from typing import Any

QDBUS = shutil.which("qdbus6") or shutil.which("qdbus") or "qdbus6"
SVC_RE = re.compile(r"^org\.kde\.konsole-\d+$")
SESSION_ID_RE = re.compile(r"^\d+$")
CONV_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{4,128}$")

_OVERVIEW_LOCK = threading.Lock()
_OVERVIEW_CACHE: dict[str, Any] = {"ts": 0.0, "payload": None}
_OVERVIEW_TTL_S = 1.8

_GDRIVE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_GDRIVE_LS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_GDRIVE_TTL_S = 60.0
PASSPORT_UUID = "f2fdda77-178b-4603-ae80-c7aa4cd97908"
GDRIVE_REMOTE = "gdrive20tb:"

_SECRET_PATTERNS = [
    (re.compile(r"(?i)(Bearer\s+)[^\s\"']+"), r"\1[REDACTED]"),
    (
        re.compile(
            r"\b(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}"
            r"|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{20,})\b"
        ),
        "[REDACTED]",
    ),
    (
        re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token)(\s*[:=]\s*)([^\s&;,\"']+)"),
        r"\1\2[REDACTED]",
    ),
]

SPINNER_CHARS = set("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⣾⣽⣻⢿⡿⣟⣯⣷")

LIVE_SURFACES: list[dict[str, Any]] = [
    {"id": "zoth-studio", "name": "Zoth Studio v2", "host": "127.0.0.1", "port": 3000, "path": "/", "url": "http://127.0.0.1:3000", "category": "studio"},
    {"id": "zoth-autobot", "name": "Zoth AutoBot", "host": "127.0.0.1", "port": 8192, "path": "/health", "url": "http://127.0.0.1:8192", "category": "fleet"},
    {"id": "lafvin-hud", "name": "LAFVIN Lattice HUD", "host": "127.0.0.1", "port": 8000, "path": "/", "url": "http://127.0.0.1:8000", "category": "hardware"},
    {"id": "redblue-arena", "name": "Red/Blue Arena", "host": "127.0.0.1", "port": 8162, "path": "/health", "url": "http://127.0.0.1:8162", "category": "security"},
    {"id": "agent-bridge", "name": "Sovereign Bridge", "host": "127.0.0.1", "port": 8102, "path": "/health", "url": "http://127.0.0.1:8102", "category": "fleet"},
    {"id": "neuro-memory", "name": "Neuro-Memory", "host": "127.0.0.1", "port": 8094, "path": "/health", "url": "http://127.0.0.1:8094", "category": "memory"},
    {"id": "neon-heist", "name": "Neon Heist WebXR", "host": "127.0.0.1", "port": 18091, "path": "/", "url": "http://127.0.0.1:18091", "category": "vr"},
    {"id": "konsole-relay", "name": "Konsole Relay", "host": "127.0.0.1", "port": 8797, "path": "/health", "url": "http://127.0.0.1:8797", "category": "fleet"},
    {"id": "vps-stream", "name": "VPS Stream Studio", "host": None, "port": None, "path": None, "url": "https://zothos.tailb0828c.ts.net:8799/studio", "category": "stream", "external": True},
]


def _scrub(text: str) -> str:
    out = text
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def _dbus_env() -> dict[str, str]:
    env = os.environ.copy()
    uid = os.getuid()
    runtime_dir = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    env.setdefault("XDG_RUNTIME_DIR", runtime_dir)
    bus_path = Path(runtime_dir) / "bus"
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and bus_path.exists():
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus_path}"
    return env


def _run_qdbus(args: list[str], timeout: float = 3.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            [QDBUS, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_dbus_env(),
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _list_konsole_services() -> list[str]:
    rc, out, _ = _run_qdbus([], timeout=2.5)
    if rc != 0:
        return []
    services = [line.strip() for line in out.splitlines() if SVC_RE.match(line.strip())]
    services.sort()
    return services


def _read_proc_info(pid: int) -> dict[str, Any]:
    info: dict[str, Any] = {
        "pid": pid,
        "comm": "",
        "cmdline": "",
        "cwd": "",
        "rss_mb": None,
    }
    if pid <= 0:
        return info
    pdir = Path(f"/proc/{pid}")
    if not pdir.exists():
        return info
    try:
        info["comm"] = (pdir / "comm").read_text(errors="ignore").strip()
    except Exception:
        pass
    try:
        raw_cmd = (pdir / "cmdline").read_bytes()
        info["cmdline"] = raw_cmd.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
    except Exception:
        pass
    try:
        info["cwd"] = os.readlink(str(pdir / "cwd"))
    except Exception:
        pass
    try:
        for line in (pdir / "status").read_text(errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                info["rss_mb"] = round(kb / 1024.0, 1)
                break
    except Exception:
        pass
    return info


def _detect_runtime_and_conv(title: str, proc: dict[str, Any], screen_text: str) -> tuple[str, str]:
    cmd = proc.get("cmdline", "")
    comm = (proc.get("comm") or "").lower()
    tl = title.lower()
    tail = screen_text[-1200:]

    conv_id = ""
    if comm == "agy" or " agy " in f" {cmd} " or cmd.startswith("agy ") or tl.startswith("agy"):
        m = re.search(r"(?:--resume|--conversation|-r)\s+([0-9a-f-]{8,64})", cmd)
        if m:
            conv_id = m.group(1)
        return "agy", conv_id

    if "muse" in cmd.lower() or "muse-spark" in tail.lower() or tl.startswith("muse"):
        m = re.search(r"\bresume\s+([0-9a-f-]{8,64})", cmd)
        if m:
            conv_id = m.group(1)
        return "muse", conv_id

    if comm == "hermes" or "hermes chat" in cmd.lower() or ("☤" in tail and "yolo" in tail.lower()) or tl.startswith("hermes · missions"):
        m = re.search(r"--resume\s+([A-Za-z0-9._:-]{6,100})", cmd)
        if m:
            conv_id = m.group(1)
        return "hermes", conv_id

    if "hermes_everchanging_stage" in cmd or "stage.py" in cmd or tl.startswith("hermes · eco"):
        return "daemon", ""

    if comm in {"bash", "zsh", "fish", "sh"}:
        return "shell", ""

    return "other", ""


def _classify_agent_status(runtime: str, screen_text: str, proc: dict[str, Any]) -> tuple[str, str, int]:
    """Return (status, status_detail, background_tasks)."""
    lines = [l.strip() for l in screen_text.splitlines() if l.strip()]
    tail_lines = lines[-14:]
    tail_blob = "\n".join(tail_lines)
    tail_low = tail_blob.lower()

    bg_tasks = 0
    m_tasks = re.search(r"(\d+)\s+task\(s\)", tail_low)
    if m_tasks:
        bg_tasks = int(m_tasks.group(1))

    if runtime == "daemon":
        return "daemon", "Live visual daemon", bg_tasks

    if runtime == "shell":
        return "idle", "Shell prompt", bg_tasks

    # Attention / confirmation / hardware prompts take priority
    if "do you trust the contents of this project" in tail_low or "yes, i trust this folder" in tail_low:
        return "attention", "Awaiting folder trust confirmation", bg_tasks
    if "run /billing topup" in tail_low or "out of credits" in tail_low or "rate limit" in tail_low:
        return "error", "Provider quota or billing error", bg_tasks
    if "allow this" in tail_low and ("approve" in tail_low or "deny" in tail_low):
        return "attention", "Awaiting tool approval", bg_tasks
    if ("hold boot" in tail_low and "reset" in tail_low) or "please replug" in tail_low:
        return "attention", "Awaiting physical board action (BOOT/RESET)", bg_tasks

    if runtime == "agy":
        if "esc to cancel" in tail_low or "generating..." in tail_low or "running command" in tail_low:
            return "working", "Executing turn", bg_tasks
        if any(ch in tail_blob for ch in SPINNER_CHARS):
            return "working", "Active tool / reasoning", bg_tasks
        if bg_tasks > 0 and "? for shortcuts" in tail_low:
            return "idle", f"Ready ({bg_tasks} background task live)", bg_tasks
        if "? for shortcuts" in tail_low or any(l.startswith(">") for l in tail_lines[-5:]):
            return "idle", "Ready for next instruction", bg_tasks
        return "idle", "Standby", bg_tasks

    if runtime == "muse":
        if "esc to interrupt" in tail_low or "thinking (" in tail_low or "running ·" in tail_low or "restoring conversation" in tail_low:
            return "working", "Muse actively executing", bg_tasks
        if "queued input" in tail_low and "esc to send now" in tail_low:
            return "attention", "Queued input ready to trigger", bg_tasks
        if "interrupted" in tail_low and "thinking (" not in tail_low:
            return "attention", "Last turn interrupted", bg_tasks
        return "idle", "Ready at Muse prompt", bg_tasks

    if runtime == "hermes":
        if "working…" in tail_low or "preparing " in tail_low or "type to redirect this turn" in tail_low:
            return "working", "Hermes actively executing", bg_tasks
        if any(ch in tail_blob for ch in SPINNER_CHARS):
            return "working", "Hermes running tool", bg_tasks
        if "error:" in tail_low and "❯" not in tail_blob:
            return "error", "Hermes exited with error", bg_tasks
        return "idle", "Ready at Hermes prompt", bg_tasks

    return ("working" if proc.get("comm") else "idle"), proc.get("comm") or "Idle", bg_tasks


def _extract_preview(screen_text: str) -> str:
    """Extract 2-3 clean, high-signal preview lines from the Konsole viewport."""
    ignored_prefixes = (
        "───",
        "? for shortcuts",
        "esc to cancel",
        "> Auto mode:",
        "☤ ❯ type to redirect",
        "❯ /goal pins",
        "❯ Turn these notes",
        "muse-spark-",
        "☤ gemini-",
        "☤ deepseek-",
        "└ Tip:",
        "auto · ",
    )
    cleaned: list[str] = []
    for raw in screen_text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if set(s) <= {"─", "━", "═", "-", "_", " "}:
            continue
        if s in {">", "❯", "⚠ ❯"}:
            continue
        if any(s.startswith(p) for p in ignored_prefixes):
            continue
        if "auto · Gemini" in s or "shift+tab to cycle" in s:
            continue
        cleaned.append(s)
    if not cleaned:
        return "No terminal output yet."
    snippet = " · ".join(cleaned[-3:])
    return _scrub(snippet)[:280]


def _scan_konsole_agents(include_tail_lines: int = 35) -> list[dict[str, Any]]:
    services = _list_konsole_services()
    agents: list[dict[str, Any]] = []

    for svc in services:
        rc, paths_out, _ = _run_qdbus([svc], timeout=2.5)
        if rc != 0:
            continue
        lines = [l.strip() for l in paths_out.splitlines() if l.strip()]
        session_paths = sorted(
            [l for l in lines if re.match(r"^/Sessions/\d+$", l)],
            key=lambda p: int(p.rsplit("/", 1)[1]),
        )
        window_paths = [l for l in lines if re.match(r"^/Windows/\d+$", l)]
        win_path = window_paths[0] if window_paths else "/Windows/1"
        _, cur_sess_out, _ = _run_qdbus([svc, win_path, "currentSession"], timeout=1.5)
        active_sid = cur_sess_out.strip()

        def _inspect_session(sp: str) -> dict[str, Any]:
            sid = sp.rsplit("/", 1)[1]
            _, title1, _ = _run_qdbus([svc, sp, "title", "1"], timeout=1.5)
            _, title0, _ = _run_qdbus([svc, sp, "title", "0"], timeout=1.5)
            title = title1 or title0 or f"Tab {sid}"
            _, fg_str, _ = _run_qdbus([svc, sp, "foregroundProcessId"], timeout=1.5)
            _, shell_str, _ = _run_qdbus([svc, sp, "processId"], timeout=1.5)
            fg_pid = int(fg_str) if fg_str.isdigit() else 0
            shell_pid = int(shell_str) if shell_str.isdigit() else 0
            proc = _read_proc_info(fg_pid or shell_pid)
            _, raw_screen, _ = _run_qdbus([svc, sp, "getAllDisplayedText", "true"], timeout=2.5)
            scrubbed = _scrub(raw_screen)
            runtime, conv_id = _detect_runtime_and_conv(title, proc, scrubbed)
            status, detail, bg_tasks = _classify_agent_status(runtime, scrubbed, proc)
            preview = _extract_preview(scrubbed)
            screen_lines = scrubbed.splitlines()
            tail = "\n".join(screen_lines[-include_tail_lines:]) if screen_lines else ""
            return {
                "uid": f"{svc}:{sp}",
                "service": svc,
                "window": win_path,
                "session_id": int(sid),
                "session_path": sp,
                "title": title,
                "runtime": runtime,
                "conversation_id": conv_id,
                "status": status,
                "status_detail": detail,
                "background_tasks": bg_tasks,
                "is_focused": (sid == active_sid),
                "pid": fg_pid or shell_pid,
                "process_name": proc.get("comm") or "",
                "cwd": proc.get("cwd") or "",
                "rss_mb": proc.get("rss_mb"),
                "preview": preview,
                "screen_tail": tail,
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(1, len(session_paths)))) as pool:
            futs = [pool.submit(_inspect_session, sp) for sp in session_paths]
            for fut in futs:
                try:
                    agents.append(fut.result())
                except Exception:
                    continue

    # Order: working/attention/error first, then main konsole window tabs in order, daemons last
    rank = {"attention": 0, "error": 1, "working": 2, "idle": 3, "daemon": 4}
    agents.sort(key=lambda a: (rank.get(a["status"], 5), a["service"], a["session_id"]))
    return agents


def _find_serial_holders(dev_path: str) -> list[dict[str, Any]]:
    """Best-effort inspect /proc/<pid>/fd for user processes holding a serial device."""
    holders: list[dict[str, Any]] = []
    real_dev = os.path.realpath(dev_path)
    for pid_dir in glob.glob("/proc/[0-9]*"):
        fd_dir = os.path.join(pid_dir, "fd")
        try:
            for fd in os.listdir(fd_dir):
                target = os.readlink(os.path.join(fd_dir, fd))
                if target == real_dev or target == dev_path:
                    pid = int(os.path.basename(pid_dir))
                    pinfo = _read_proc_info(pid)
                    holders.append({"pid": pid, "comm": pinfo["comm"], "cmdline": pinfo["cmdline"][:140]})
                    break
        except Exception:
            continue
    return holders


def _scan_hardware_boards() -> dict[str, Any]:
    by_id_map: dict[str, str] = {}
    by_id_dir = Path("/dev/serial/by-id")
    if by_id_dir.is_dir():
        for entry in by_id_dir.iterdir():
            try:
                resolved = os.path.realpath(str(entry))
                by_id_map[resolved] = entry.name
            except Exception:
                continue

    serial_boards: list[dict[str, Any]] = []
    dev_paths = sorted(set(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")))
    for dp in dev_paths:
        real = os.path.realpath(dp)
        by_id_name = by_id_map.get(real, "")
        low = by_id_name.lower()
        if "cp210" in low or "silicon_labs" in low:
            board_name = "LAFVIN ESP32-S3 N16R8 AI Shield"
            project = "zoth-lattice-bot"
            app_url = "http://127.0.0.1:8000"
        elif "esp32-s2" in low or "espressif" in low:
            board_name = "ESP32-S2 NeoWardrive / Flipper Devboard"
            project = "neowardrive"
            app_url = ""
        elif "ch340" in low or "qinheng" in low:
            board_name = "ESP32 CH340 USB-Serial Board"
            project = ""
            app_url = ""
        else:
            board_name = by_id_name or f"USB Serial Device ({os.path.basename(dp)})"
            project = ""
            app_url = ""

        holders = _find_serial_holders(dp)
        live_meta: dict[str, Any] = {}
        if project == "zoth-lattice-bot":
            try:
                conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=0.8)
                conn.request("GET", "/health")
                resp = conn.getresponse()
                if resp.status == 200:
                    raw = json.loads(resp.read(2048).decode("utf-8", errors="replace"))
                    if isinstance(raw, dict):
                        live_meta = {
                            "deck_version": raw.get("deck_version") or raw.get("version"),
                            "connected": raw.get("connected"),
                        }
                conn.close()
            except Exception:
                pass
        serial_boards.append({
            "device": dp,
            "by_id": by_id_name,
            "by_id_path": f"/dev/serial/by-id/{by_id_name}" if by_id_name else dp,
            "name": board_name,
            "project": project,
            "app_url": app_url,
            "in_use": len(holders) > 0,
            "holders": holders,
            "live_meta": live_meta,
        })

    # Also detect Espressif boards briefly in USB DFU/bootloader mode via lsusb
    if shutil.which("lsusb") and not any("esp32-s2" in (b.get("by_id") or "").lower() or "espressif" in (b.get("by_id") or "").lower() for b in serial_boards):
        try:
            ls_out = subprocess.run(["lsusb"], capture_output=True, text=True, timeout=1.5).stdout
            for line in ls_out.splitlines():
                if "303a:" in line.lower():
                    serial_boards.append({
                        "device": "USB-DFU/Reset",
                        "by_id": line.strip(),
                        "by_id_path": "",
                        "name": "ESP32-S2/S3 (Bootloader / Flashing)",
                        "project": "neowardrive",
                        "app_url": "",
                        "in_use": True,
                        "holders": [],
                    })
        except Exception:
            pass

    # ADB devices (Meta Quest 3S / Android)
    adb_devices: list[dict[str, Any]] = []
    if shutil.which("adb"):
        try:
            proc = subprocess.run(["adb", "devices", "-l"], capture_output=True, text=True, timeout=2.0)
            for line in proc.stdout.splitlines()[1:]:
                line = line.strip()
                if not line or line.startswith("*"):
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    serial = parts[0]
                    state = parts[1]
                    meta = " ".join(parts[2:])
                    m_model = re.search(r"model:(\S+)", meta)
                    adb_devices.append({
                        "serial": serial,
                        "state": state,
                        "model": m_model.group(1) if m_model else meta or "Android/XR Device",
                        "detail": meta,
                    })
        except Exception:
            pass

    return {
        "serial_boards": serial_boards,
        "adb_devices": adb_devices,
    }


def _probe_surface(surf: dict[str, Any]) -> dict[str, Any]:
    out = dict(surf)
    if surf.get("external") or not surf.get("host") or not surf.get("port"):
        out["online"] = True
        out["latency_ms"] = None
        out["status_code"] = None
        return out

    t0 = time.monotonic()
    online = False
    code: int | None = None
    try:
        conn = http.client.HTTPConnection(surf["host"], int(surf["port"]), timeout=1.0)
        conn.request("GET", surf.get("path") or "/")
        resp = conn.getresponse()
        code = resp.status
        resp.read(256)
        conn.close()
        online = 200 <= code < 500
    except Exception:
        # fallback plain TCP connect check
        try:
            with socket.create_connection((surf["host"], int(surf["port"])), timeout=0.6):
                online = True
        except Exception:
            online = False
    out["online"] = online
    out["status_code"] = code
    out["latency_ms"] = round((time.monotonic() - t0) * 1000.0, 1) if online else None
    return out


def _scan_live_surfaces() -> list[dict[str, Any]]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(LIVE_SURFACES)) as pool:
        return list(pool.map(_probe_surface, LIVE_SURFACES))


def _fmt_bytes(num: int | float | None) -> str:
    if num is None or num < 0:
        return "—"
    val = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit in {"GB", "TB"} else f"{int(val)} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


def _disk_entry(drive_id: str, name: str, path: str, kind: str = "local", device: str = "") -> dict[str, Any]:
    if not path or not os.path.ismount(path) and path != "/":
        return {
            "id": drive_id,
            "name": name,
            "kind": kind,
            "device": device,
            "mount": path,
            "mounted": False,
            "total_human": "—",
            "used_human": "—",
            "free_human": "—",
            "used_pct": 0.0,
        }
    try:
        st = shutil.disk_usage(path)
        pct = round((st.used / st.total) * 100.0, 1) if st.total else 0.0
        return {
            "id": drive_id,
            "name": name,
            "kind": kind,
            "device": device,
            "mount": path,
            "mounted": True,
            "total_bytes": st.total,
            "used_bytes": st.used,
            "free_bytes": st.free,
            "total_human": _fmt_bytes(st.total),
            "used_human": _fmt_bytes(st.used),
            "free_human": _fmt_bytes(st.free),
            "used_pct": pct,
        }
    except Exception as exc:
        return {"id": drive_id, "name": name, "kind": kind, "device": device, "mount": path, "mounted": False, "error": str(exc), "used_pct": 0.0}


def _find_passport_mount() -> tuple[str, str]:
    """Locate My Passport external drive device & mount point (by UUID or /media/zoth/*)."""
    dev_by_uuid = f"/dev/disk/by-uuid/{PASSPORT_UUID}"
    dev_path = os.path.realpath(dev_by_uuid) if os.path.exists(dev_by_uuid) else ""
    mount_path = ""
    try:
        for line in Path("/proc/mounts").read_text(errors="ignore").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                mdev, mp = parts[0], parts[1].replace("\\040", " ")
                if (dev_path and os.path.realpath(mdev) == dev_path) or PASSPORT_UUID in mp:
                    dev_path = dev_path or mdev
                    mount_path = mp
                    break
    except Exception:
        pass
    if not dev_path and os.path.exists("/dev/sdb1"):
        dev_path = "/dev/sdb1"
    return dev_path, mount_path


def _scan_storage_drives(force_cloud: bool = False) -> list[dict[str, Any]]:
    drives: list[dict[str, Any]] = [
        _disk_entry("root-nvme", "System NVMe (/)", "/", kind="internal", device="/dev/nvme0n1p1"),
        _disk_entry("zoth-dev", "ZOTH_DEV Dual-Boot", "/mnt/zoth-dev", kind="internal", device="/dev/sda3"),
    ]

    p_dev, p_mount = _find_passport_mount()
    if p_mount:
        drives.append(_disk_entry("my-passport", "WD My Passport (1 TB)", p_mount, kind="external", device=p_dev))
    elif p_dev:
        drives.append({
            "id": "my-passport",
            "name": "WD My Passport (1 TB)",
            "kind": "external",
            "device": p_dev,
            "mount": "",
            "mounted": False,
            "can_mount": True,
            "total_human": "931.5 GB",
            "used_human": "—",
            "free_human": "Unmounted",
            "used_pct": 0.0,
        })

    # Google Drive (gdrive20tb:) via 60s-cached rclone about
    now = time.time()
    gd = _GDRIVE_CACHE["data"]
    if (force_cloud or gd is None or (now - _GDRIVE_CACHE["ts"]) > _GDRIVE_TTL_S) and shutil.which("rclone"):
        try:
            proc = subprocess.run(
                ["rclone", "about", GDRIVE_REMOTE, "--json"],
                capture_output=True,
                text=True,
                timeout=4.0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                info = json.loads(proc.stdout)
                tot = int(info.get("total") or 0)
                used = int(info.get("used") or 0)
                free = int(info.get("free") or max(0, tot - used))
                pct = round((used / tot) * 100.0, 1) if tot else 0.0
                gd = {
                    "id": "gdrive20tb",
                    "name": "Google Drive (gdrive20tb:)",
                    "kind": "cloud",
                    "device": GDRIVE_REMOTE,
                    "mount": GDRIVE_REMOTE,
                    "mounted": True,
                    "total_bytes": tot,
                    "used_bytes": used,
                    "free_bytes": free,
                    "total_human": _fmt_bytes(tot),
                    "used_human": _fmt_bytes(used),
                    "free_human": _fmt_bytes(free),
                    "used_pct": pct,
                }
                _GDRIVE_CACHE["ts"] = now
                _GDRIVE_CACHE["data"] = gd
        except Exception:
            pass
    if gd:
        drives.append(gd)
    return drives


def mount_passport() -> tuple[int, dict[str, Any]]:
    dev, mnt = _find_passport_mount()
    if mnt:
        return HTTPStatus.OK, {"ok": True, "already_mounted": True, "device": dev, "mount": mnt}
    if not dev:
        return HTTPStatus.NOT_FOUND, {"ok": False, "error": "passport_not_connected"}
    proc = subprocess.run(["udisksctl", "mount", "-b", dev], capture_output=True, text=True, timeout=10.0)
    if proc.returncode != 0:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "mount_failed", "detail": (proc.stderr or proc.stdout).strip()}
    _, new_mnt = _find_passport_mount()
    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE["ts"] = 0.0
    return HTTPStatus.OK, {"ok": True, "device": dev, "mount": new_mnt, "message": proc.stdout.strip()}


def backup_bot_os_to_storage(target: str = "both") -> tuple[int, dict[str, Any]]:
    """Mirror latest Zoth Bot OS APK + bot registry/threads safely to My Passport and/or Google Drive."""
    base_dir = Path(__file__).resolve().parent
    results: dict[str, Any] = {"ok": True, "targets": {}}
    tgt = (target or "both").strip().lower()

    files_to_copy: list[Path] = []
    for p in sorted((base_dir / "public").glob("zoth-bot-os-v*.apk"), key=lambda x: x.stat().st_mtime, reverse=True)[:2]:
        files_to_copy.append(p)
    data_dir = base_dir / "data"
    for fname in ("bots.json", "threads.json"):
        fp = data_dir / fname
        if fp.is_file():
            files_to_copy.append(fp)

    if tgt in {"passport", "both"}:
        _, p_mount = _find_passport_mount()
        if p_mount:
            dest = Path(p_mount) / "05_COLD_ARCHIVE" / "zoth-bot-os-backups"
            dest.mkdir(parents=True, exist_ok=True)
            copied: list[str] = []
            for src in files_to_copy:
                shutil.copy2(src, dest / src.name)
                copied.append(src.name)
            results["targets"]["passport"] = {"ok": True, "dest": str(dest), "files": copied}
        else:
            results["targets"]["passport"] = {"ok": False, "error": "passport_not_mounted"}

    if tgt in {"gdrive", "both"}:
        if shutil.which("rclone"):
            remote_dest = f"{GDRIVE_REMOTE}Neal Frazier Tech/zoth-bot-os-backups"
            copied_gd: list[str] = []
            gd_errs: list[str] = []
            for src in files_to_copy:
                proc = subprocess.run(
                    ["rclone", "copyto", str(src), f"{remote_dest}/{src.name}"],
                    capture_output=True,
                    text=True,
                    timeout=35.0,
                )
                if proc.returncode == 0:
                    copied_gd.append(src.name)
                else:
                    gd_errs.append(f"{src.name}: {(proc.stderr or proc.stdout).strip()[:120]}")
            results["targets"]["gdrive"] = {
                "ok": len(gd_errs) == 0,
                "dest": remote_dest,
                "files": copied_gd,
                "errors": gd_errs,
            }
        else:
            results["targets"]["gdrive"] = {"ok": False, "error": "rclone_not_installed"}

    results["ok"] = any(v.get("ok") for v in results["targets"].values())
    return (HTTPStatus.OK if results["ok"] else HTTPStatus.BAD_GATEWAY), results


def browse_storage(drive: str, rel_path: str = "") -> tuple[int, dict[str, Any]]:
    """Safely browse directories on WD My Passport, ZOTH_DEV, or Google Drive (gdrive20tb:)."""
    drv = (drive or "passport").strip().lower()
    clean_rel = (rel_path or "").strip().strip("/")
    if ".." in clean_rel.split("/"):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_path"}

    if drv in {"passport", "zoth-dev"}:
        if drv == "passport":
            _, root_str = _find_passport_mount()
            if not root_str:
                return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "passport_not_mounted"}
        else:
            root_str = "/mnt/zoth-dev"
            if not os.path.isdir(root_str):
                return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "zoth_dev_not_mounted"}

        root_p = Path(root_str).resolve()
        target_p = (root_p / clean_rel).resolve() if clean_rel else root_p
        try:
            target_p.relative_to(root_p)
        except ValueError:
            return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "path_outside_drive"}
        if not target_p.is_dir():
            return HTTPStatus.NOT_FOUND, {"ok": False, "error": "directory_not_found"}

        entries: list[dict[str, Any]] = []
        try:
            for item in sorted(target_p.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:120]:
                if item.name in {"lost+found", ".Trash-1000"}:
                    continue
                try:
                    st = item.stat()
                    entries.append({
                        "name": item.name,
                        "is_dir": item.is_dir(),
                        "size_bytes": 0 if item.is_dir() else st.st_size,
                        "size_human": "dir" if item.is_dir() else _fmt_bytes(st.st_size),
                        "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "rel_path": f"{clean_rel}/{item.name}".strip("/"),
                        "full_path": str(item),
                    })
                except Exception:
                    continue
        except PermissionError:
            return HTTPStatus.FORBIDDEN, {"ok": False, "error": "permission_denied"}

        return HTTPStatus.OK, {
            "ok": True,
            "drive": drv,
            "path": clean_rel,
            "full_path": str(target_p),
            "entries": entries,
        }

    if drv == "gdrive":
        if not shutil.which("rclone"):
            return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "rclone_not_installed"}
        remote_target = f"{GDRIVE_REMOTE}{clean_rel}" if clean_rel else GDRIVE_REMOTE
        cached = _GDRIVE_LS_CACHE.get(remote_target)
        if cached and (time.time() - cached[0]) < 30.0:
            return HTTPStatus.OK, cached[1]
        try:
            proc = subprocess.run(
                ["rclone", "lsjson", "--no-mimetype", "--max-depth", "1", remote_target],
                capture_output=True,
                text=True,
                timeout=25.0,
            )
            if proc.returncode != 0:
                return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "rclone_ls_failed", "detail": (proc.stderr or proc.stdout).strip()[:200]}
            raw = json.loads(proc.stdout or "[]")
            entries = []
            for row in sorted(raw, key=lambda r: (not bool(r.get("IsDir")), str(r.get("Name", "")).lower()))[:120]:
                name = str(row.get("Name") or "")
                is_dir = bool(row.get("IsDir"))
                sz = int(row.get("Size") or 0)
                rel = f"{clean_rel}/{name}".strip("/")
                entries.append({
                    "name": name,
                    "is_dir": is_dir,
                    "size_bytes": 0 if is_dir else max(0, sz),
                    "size_human": "dir" if is_dir else _fmt_bytes(max(0, sz)),
                    "mtime": str(row.get("ModTime") or "")[:16].replace("T", " "),
                    "rel_path": rel,
                    "full_path": f"{GDRIVE_REMOTE}{rel}",
                })
            res_payload = {
                "ok": True,
                "drive": "gdrive",
                "path": clean_rel,
                "full_path": remote_target,
                "entries": entries,
            }
            _GDRIVE_LS_CACHE[remote_target] = (time.time(), res_payload)
            return HTTPStatus.OK, res_payload
        except Exception as exc:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "rclone_error", "detail": str(exc)}

    return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_drive", "allowed": ["passport", "zoth-dev", "gdrive"]}


def broadcast_prompt(text: str, scope: str = "idle", exclude_tab1: bool = True) -> tuple[int, dict[str, Any]]:
    """Send a prompt to all matching live AI agent tabs (excluding shells/daemons and optionally Tab #1)."""
    clean = (text or "").strip()
    if not clean:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "empty_prompt"}
    sc = (scope or "idle").strip().lower()
    if sc not in {"idle", "all", "agy", "muse", "hermes"}:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_scope", "allowed": ["idle", "all", "agy", "muse", "hermes"]}

    ov = build_overview(force_refresh=True)
    targets = []
    for ag in ov.get("agents") or []:
        rt = ag.get("runtime")
        if rt not in {"agy", "muse", "hermes"}:
            continue
        if exclude_tab1 and int(ag.get("session_id") or 0) == 1:
            continue
        if sc == "idle" and ag.get("status") != "idle":
            continue
        if sc in {"agy", "muse", "hermes"} and rt != sc:
            continue
        targets.append(ag)

    receipts = []
    for ag in targets:
        code, res = send_prompt(ag["service"], str(ag["session_id"]), clean, submit=True, runtime_hint=ag["runtime"])
        receipts.append({
            "service": ag["service"],
            "session_id": ag["session_id"],
            "title": ag["title"],
            "runtime": ag["runtime"],
            "ok": code == HTTPStatus.OK and bool(res.get("ok")),
        })
        time.sleep(0.25)

    return HTTPStatus.OK, {
        "ok": True,
        "scope": sc,
        "sent_count": sum(1 for r in receipts if r["ok"]),
        "total_matched": len(targets),
        "receipts": receipts,
    }


def _scan_resumable_sessions(open_conv_ids: set[str], limit: int = 12) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    # Recent AGY interactive brains
    brain_dir = Path.home() / ".gemini" / "antigravity-cli" / "brain"
    if brain_dir.is_dir():
        candidates: list[tuple[float, str, Path]] = []
        for entry in brain_dir.iterdir():
            if not entry.is_dir():
                continue
            tp = entry / ".system_generated" / "logs" / "transcript.jsonl"
            if tp.is_file():
                try:
                    candidates.append((tp.stat().st_mtime, entry.name, tp))
                except Exception:
                    continue
        candidates.sort(reverse=True)
        for mt, sid, tp in candidates[:25]:
            title = ""
            try:
                with tp.open("r", errors="ignore") as f:
                    for _ in range(18):
                        line = f.readline()
                        if not line:
                            break
                        if "<USER_REQUEST>" in line:
                            part = line.split("<USER_REQUEST>", 1)[1].split("</USER_REQUEST>", 1)[0]
                            title = re.sub(r"\s+", " ", part.replace("\\n", " ")).strip()[:110]
                            break
            except Exception:
                pass
            if not title:
                continue  # skip child subagents without user request
            items.append({
                "runtime": "agy",
                "id": sid,
                "title": title,
                "updated_at": datetime.datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M"),
                "mtime": mt,
                "is_open": sid in open_conv_ids,
            })
            if len(items) >= 9:
                break

    # Latest Muse top-level session
    muse_base = Path.home() / ".local" / "share" / "muse" / "sessions"
    if muse_base.is_dir():
        muse_cands: list[tuple[float, str]] = []
        for root, _, files in os.walk(muse_base):
            if "/subagent" in root or "/tool-outputs" in root or ".msp-view" in root:
                continue
            if "session.jsonl" in files:
                fp = os.path.join(root, "session.jsonl")
                try:
                    muse_cands.append((os.path.getmtime(fp), os.path.basename(root)))
                except Exception:
                    continue
        muse_cands.sort(reverse=True)
        for mt, sid in muse_cands[:2]:
            items.append({
                "runtime": "muse",
                "id": sid,
                "title": f"Muse Session ({sid[:8]})",
                "updated_at": datetime.datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M"),
                "mtime": mt,
                "is_open": sid in open_conv_ids,
            })

    # Latest Hermes interactive session
    hdb = Path.home() / ".hermes" / "state.db"
    if hdb.is_file():
        try:
            con = sqlite3.connect(str(hdb), timeout=1.5)
            cur = con.cursor()
            rows = cur.execute(
                """
                SELECT id, title, COALESCE(ended_at, started_at)
                FROM sessions
                WHERE source NOT IN ('subagent', 'oneshot') AND message_count > 0
                ORDER BY COALESCE(ended_at, started_at) DESC
                LIMIT 2
                """
            ).fetchall()
            con.close()
            for sid, title, ts in rows:
                tval = float(ts) if isinstance(ts, (int, float)) else 0.0
                tstr = datetime.datetime.fromtimestamp(tval).strftime("%Y-%m-%d %H:%M") if tval > 1e9 else ""
                items.append({
                    "runtime": "hermes",
                    "id": str(sid),
                    "title": str(title or f"Hermes ({str(sid)[:12]})"),
                    "updated_at": tstr,
                    "mtime": tval,
                    "is_open": str(sid) in open_conv_ids,
                })
        except Exception:
            pass

    items.sort(key=lambda x: x.get("mtime", 0.0), reverse=True)
    return items[:limit]


def build_overview(force_refresh: bool = False) -> dict[str, Any]:
    now = time.time()
    with _OVERVIEW_LOCK:
        if not force_refresh and _OVERVIEW_CACHE["payload"] is not None and (now - _OVERVIEW_CACHE["ts"]) < _OVERVIEW_TTL_S:
            return _OVERVIEW_CACHE["payload"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        f_agents = pool.submit(_scan_konsole_agents, 35)
        f_hw = pool.submit(_scan_hardware_boards)
        f_surf = pool.submit(_scan_live_surfaces)
        f_stor = pool.submit(_scan_storage_drives, False)
        agents = f_agents.result()
        hardware = f_hw.result()
        live_surfaces = f_surf.result()
        storage = f_stor.result()

    open_conv_ids = {a["conversation_id"] for a in agents if a.get("conversation_id")}
    resumable = _scan_resumable_sessions(open_conv_ids, limit=12)

    by_runtime: dict[str, int] = {"agy": 0, "muse": 0, "hermes": 0, "daemon": 0, "other": 0}
    counts = {"working": 0, "idle": 0, "attention": 0, "error": 0, "daemon": 0}
    for a in agents:
        rt = a.get("runtime", "other")
        by_runtime[rt if rt in by_runtime else "other"] += 1
        st = a.get("status", "idle")
        counts[st if st in counts else "idle"] += 1

    payload = {
        "ok": True,
        "timestamp": now,
        "summary": {
            "total_tabs": len(agents),
            "working": counts["working"],
            "idle": counts["idle"],
            "attention": counts["attention"],
            "error": counts["error"],
            "daemon": counts["daemon"],
            "by_runtime": by_runtime,
            "serial_boards": len(hardware["serial_boards"]),
            "adb_devices": len(hardware["adb_devices"]),
            "surfaces_online": sum(1 for s in live_surfaces if s.get("online")),
            "surfaces_total": len(live_surfaces),
        },
        "agents": agents,
        "hardware": hardware,
        "live_surfaces": live_surfaces,
        "storage": storage,
        "resumable_sessions": resumable,
    }
    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE["ts"] = now
        _OVERVIEW_CACHE["payload"] = payload
    return payload


def _validate_target(service: str, session: str) -> tuple[bool, str]:
    if not SVC_RE.match(service):
        return False, "Invalid Konsole D-Bus service name"
    if not SESSION_ID_RE.match(session):
        return False, "Invalid Konsole session ID"
    return True, ""


def get_screen(service: str, session: str, lines: int = 120) -> tuple[int, dict[str, Any]]:
    ok, err = _validate_target(service, session)
    if not ok:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_target", "message": err}
    lines = max(10, min(500, int(lines)))
    sp = f"/Sessions/{session}"
    rc, raw, stderr = _run_qdbus([service, sp, "getAllDisplayedText", "true"], timeout=3.0)
    if rc != 0:
        return HTTPStatus.NOT_FOUND, {"ok": False, "error": "session_unreachable", "detail": stderr}
    scrubbed = _scrub(raw)
    split_lines = scrubbed.splitlines()
    clipped = "\n".join(split_lines[-lines:])
    _, title1, _ = _run_qdbus([service, sp, "title", "1"], timeout=1.5)
    _, fg_str, _ = _run_qdbus([service, sp, "foregroundProcessId"], timeout=1.5)
    proc = _read_proc_info(int(fg_str) if fg_str.isdigit() else 0)
    runtime, conv_id = _detect_runtime_and_conv(title1 or f"Tab {session}", proc, scrubbed)
    status, detail, bg_tasks = _classify_agent_status(runtime, scrubbed, proc)
    return HTTPStatus.OK, {
        "ok": True,
        "service": service,
        "session_id": int(session),
        "title": title1 or f"Tab {session}",
        "runtime": runtime,
        "conversation_id": conv_id,
        "status": status,
        "status_detail": detail,
        "background_tasks": bg_tasks,
        "pid": proc["pid"],
        "process_name": proc["comm"],
        "cwd": proc["cwd"],
        "total_lines": len(split_lines),
        "text": clipped,
    }


def send_prompt(service: str, session: str, text: str, submit: bool = True, runtime_hint: str = "") -> tuple[int, dict[str, Any]]:
    ok, err = _validate_target(service, session)
    if not ok:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_target", "message": err}
    clean = text.replace("\r\n", "\n").strip()
    if not clean:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "empty_prompt", "message": "Prompt text is required"}
    if len(clean) > 12000:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "prompt_too_large", "message": "Max 12000 characters"}

    sp = f"/Sessions/{session}"
    # Replace embedded newlines with spaces so single-line TUI composers (AGY/Muse/Hermes) submit cleanly
    flat = re.sub(r"\s*\n+\s*", " ", clean)
    rc, _, stderr = _run_qdbus([service, sp, "sendText", flat], timeout=3.0)
    if rc != 0:
        return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "send_failed", "detail": stderr}
    if submit:
        time.sleep(0.35)
        _run_qdbus([service, sp, "sendText", "\r"], timeout=2.0)

    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE["ts"] = 0.0
    return HTTPStatus.OK, {
        "ok": True,
        "service": service,
        "session_id": int(session),
        "submitted": bool(submit),
        "chars": len(flat),
        "runtime_hint": runtime_hint,
    }


def perform_action(service: str, session: str, action: str) -> tuple[int, dict[str, Any]]:
    ok, err = _validate_target(service, session)
    if not ok:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_target", "message": err}

    act = action.strip().lower()
    sp = f"/Sessions/{session}"
    if act == "focus":
        rc, _, stderr = _run_qdbus([service, "/Windows/1", "setCurrentSession", session], timeout=2.0)
        if rc != 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "focus_failed", "detail": stderr}
    elif act == "enter":
        rc, _, stderr = _run_qdbus([service, sp, "sendText", "\r"], timeout=2.0)
        if rc != 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "enter_failed", "detail": stderr}
    elif act == "escape":
        rc, _, stderr = _run_qdbus([service, sp, "sendText", "\x1b"], timeout=2.0)
        if rc != 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "escape_failed", "detail": stderr}
    elif act == "ctrl_c":
        rc, _, stderr = _run_qdbus([service, sp, "sendText", "\x03"], timeout=2.0)
        if rc != 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "ctrl_c_failed", "detail": stderr}
    else:
        return HTTPStatus.BAD_REQUEST, {
            "ok": False,
            "error": "unsupported_action",
            "allowed": ["focus", "enter", "escape", "ctrl_c"],
        }

    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE["ts"] = 0.0
    return HTTPStatus.OK, {"ok": True, "service": service, "session_id": int(session), "action": act}


def _choose_primary_konsole_service() -> str | None:
    services = _list_konsole_services()
    if not services:
        return None
    # Prefer the Konsole window with the most tabs (the main agent deck)
    best = services[0]
    best_count = -1
    for svc in services:
        rc, out, _ = _run_qdbus([svc, "/Windows/1", "sessionCount"], timeout=1.5)
        cnt = int(out) if rc == 0 and out.isdigit() else 0
        if cnt > best_count:
            best_count = cnt
            best = svc
    return best


def spawn_agent(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    runtime = str(body.get("runtime") or "agy").strip().lower()
    if runtime not in {"agy", "muse", "hermes"}:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_runtime", "allowed": ["agy", "muse", "hermes"]}

    cwd = str(body.get("cwd") or str(Path.home())).strip()
    if not os.path.isdir(cwd):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_cwd", "message": f"Directory not found: {cwd}"}

    resume_id = str(body.get("resume_id") or "").strip()
    if resume_id and not CONV_ID_RE.match(resume_id):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_resume_id"}

    prompt = str(body.get("prompt") or "").strip()
    tab_title = str(body.get("title") or "").strip()
    if not tab_title:
        base_name = os.path.basename(cwd.rstrip("/")) or "Home"
        tab_title = f"{runtime.upper()} · {base_name}"
    tab_title = tab_title[:48]

    svc = str(body.get("service") or "").strip()
    if svc:
        if not SVC_RE.match(svc):
            return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_service"}
    else:
        svc = _choose_primary_konsole_service() or ""
    if not svc:
        return HTTPStatus.SERVICE_UNAVAILABLE, {
            "ok": False,
            "error": "no_konsole_window",
            "message": "No running KDE Konsole window detected over D-Bus",
        }

    # Remember current active session so spawning doesn't jarringly steal focus unless requested
    _, prev_active, _ = _run_qdbus([svc, "/Windows/1", "currentSession"], timeout=1.5)
    rc, sid, stderr = _run_qdbus([svc, "/Windows/1", "newSession", "", cwd], timeout=3.0)
    if rc != 0 or not sid.isdigit():
        return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "new_tab_failed", "detail": stderr or sid}

    sp = f"/Sessions/{sid}"
    for ctx in ("0", "1"):
        _run_qdbus([svc, sp, "setTabTitleFormat", ctx, tab_title], timeout=1.5)
        _run_qdbus([svc, sp, "setTitle", ctx, tab_title], timeout=1.5)

    # Persist prompt to temp file to avoid any shell escaping issues
    prompt_dir = Path("/tmp/zoth-bot-os-fleet-prompts")
    prompt_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = ""
    if prompt:
        pfile = prompt_dir / f"prompt_{int(time.time() * 1000)}_{sid}.txt"
        pfile.write_text(prompt + "\n", encoding="utf-8")
        prompt_file = str(pfile)

    if runtime == "agy":
        parts = ["agy"]
        if resume_id:
            parts.extend(["--resume", shlex.quote(resume_id)])
        if prompt_file:
            parts.extend(["-i", f'"$(cat {shlex.quote(prompt_file)})"'])
        cmd = " ".join(parts)
    elif runtime == "hermes":
        parts = ["hermes", "chat", "--yolo"]
        if resume_id:
            parts.extend(["--resume", shlex.quote(resume_id)])
        if prompt_file:
            parts.extend(["--query-file", shlex.quote(prompt_file)])
        cmd = " ".join(parts)
    else:  # muse
        if resume_id:
            cmd = f"muse --yolo resume {shlex.quote(resume_id)}"
        elif prompt_file:
            cmd = f'muse --yolo "$(cat {shlex.quote(prompt_file)})"'
        else:
            cmd = "muse --yolo"

    time.sleep(0.35)
    _run_qdbus([svc, sp, "runCommand", cmd], timeout=2.5)
    if not bool(body.get("focus", False)) and prev_active.isdigit():
        _run_qdbus([svc, "/Windows/1", "setCurrentSession", prev_active], timeout=1.5)

    # For Muse resume with prompt, schedule non-blocking delayed sendText once TUI loads
    if runtime == "muse" and resume_id and prompt:
        def _delayed_muse_send() -> None:
            time.sleep(8.0)
            send_prompt(svc, sid, prompt, submit=True, runtime_hint="muse")
        threading.Thread(target=_delayed_muse_send, daemon=True).start()

    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE["ts"] = 0.0

    return HTTPStatus.CREATED, {
        "ok": True,
        "service": svc,
        "session_id": int(sid),
        "title": tab_title,
        "runtime": runtime,
        "cwd": cwd,
        "resume_id": resume_id,
        "command": cmd,
    }


def handle_request(
    method: str,
    path: str,
    query: dict[str, Any] | None = None,
    body: Any = None,
) -> tuple[int, dict[str, Any]]:
    """Dispatcher compatible with ZothBotHandler._delegate_module."""
    q = query or {}
    m = method.upper()
    norm = path.rstrip("/")

    if m == "GET":
        if norm in {"/api/fleet", "/api/fleet/overview"}:
            force = str(q.get("refresh", "0")).lower() in {"1", "true", "yes"}
            return HTTPStatus.OK, build_overview(force_refresh=force)
        if norm == "/api/fleet/screen":
            svc = str(q.get("service", "")).strip()
            sess = str(q.get("session", "")).strip()
            try:
                lines = int(q.get("lines", 120))
            except Exception:
                lines = 120
            return get_screen(svc, sess, lines=lines)
        if norm == "/api/fleet/hardware":
            return HTTPStatus.OK, {"ok": True, "hardware": _scan_hardware_boards()}
        if norm == "/api/fleet/storage":
            force = str(q.get("refresh", "0")).lower() in {"1", "true", "yes"}
            return HTTPStatus.OK, {"ok": True, "storage": _scan_storage_drives(force_cloud=force)}
        if norm == "/api/fleet/storage/ls":
            return browse_storage(str(q.get("drive") or "passport"), str(q.get("path") or ""))
        return HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found", "path": path}

    if m == "POST":
        payload = body if isinstance(body, dict) else {}
        if norm == "/api/fleet/send":
            return send_prompt(
                service=str(payload.get("service") or "").strip(),
                session=str(payload.get("session") or "").strip(),
                text=str(payload.get("text") or payload.get("prompt") or ""),
                submit=bool(payload.get("submit", True)),
                runtime_hint=str(payload.get("runtime") or ""),
            )
        if norm == "/api/fleet/broadcast":
            return broadcast_prompt(
                text=str(payload.get("text") or payload.get("prompt") or ""),
                scope=str(payload.get("scope") or "idle"),
                exclude_tab1=bool(payload.get("exclude_tab1", True)),
            )
        if norm == "/api/fleet/action":
            return perform_action(
                service=str(payload.get("service") or "").strip(),
                session=str(payload.get("session") or "").strip(),
                action=str(payload.get("action") or ""),
            )
        if norm == "/api/fleet/spawn":
            return spawn_agent(payload)
        if norm == "/api/fleet/storage/mount":
            return mount_passport()
        if norm == "/api/fleet/storage/backup":
            return backup_bot_os_to_storage(str(payload.get("target") or "both"))
        return HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found", "path": path}

    return HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "method_not_allowed"}
