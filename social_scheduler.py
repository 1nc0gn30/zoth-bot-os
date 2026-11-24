#!/opt/zothos-ai-env/bin/python3
"""
Thread-safe JSON-backed Playbook & X-Direct Scheduler for Zoth Bot OS.

Stores scheduled social jobs in data/scheduled_jobs.json and runs a background
ticker thread every 15 seconds to dispatch due jobs via social_engine.start_replay()
or the local zoth-x-connector (/api/post-now).
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SCHEDULE_FILE = Path(
    os.environ.get("ZOTH_BOT_SCHEDULE_FILE", str(DATA_DIR / "scheduled_jobs.json"))
)
X_CONNECTOR_URL = os.environ.get("ZOTH_X_CONNECTOR_URL", "http://127.0.0.1:8152").rstrip("/")

VALID_MODES = {"playbook", "x_direct"}
VALID_STATUSES = {"scheduled", "running", "completed", "failed", "cancelled"}

_LOCK = threading.RLock()
_STOP_EVENT = threading.Event()
_TICKER_THREAD: Optional[threading.Thread] = None
_DEFAULT_INTERVAL_SEC = 15.0


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat().replace("+00:00", "Z")


def _parse_iso_utc(value: str) -> datetime:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("Field 'run_at_iso' is required")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt


def _normalize_iso_utc(value: str) -> str:
    return _parse_iso_utc(value).isoformat().replace("+00:00", "Z")


def _load_jobs_unlocked() -> List[Dict[str, Any]]:
    path = Path(SCHEDULE_FILE)
    if not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if isinstance(data, list):
            return [j for j in data if isinstance(j, dict)]
        if isinstance(data, dict) and isinstance(data.get("jobs"), list):
            return [j for j in data["jobs"] if isinstance(j, dict)]
    except Exception:
        return []
    return []


def _save_jobs_unlocked(jobs: List[Dict[str, Any]]) -> None:
    path = Path(SCHEDULE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp_path.write_text(json.dumps(jobs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


# ---------------------------------------------------------------------------
# CRUD Operations
# ---------------------------------------------------------------------------


def list_scheduled() -> Dict[str, Any]:
    """Return all scheduled social jobs sorted chronologically by run_at_iso."""
    with _LOCK:
        jobs = _load_jobs_unlocked()
    jobs_sorted = sorted(jobs, key=lambda j: str(j.get("run_at_iso") or ""))
    return {
        "ok": True,
        "count": len(jobs_sorted),
        "jobs": jobs_sorted,
        "scheduler_running": bool(_TICKER_THREAD and _TICKER_THREAD.is_alive()),
        "checked_at": _now_iso(),
    }


def add_scheduled(
    slug: str = "",
    platform: str = "x",
    run_at_iso: str = "",
    vars_dict: Optional[Dict[str, Any]] = None,
    mode: str = "playbook",
) -> Dict[str, Any]:
    """Create and persist a new scheduled social job."""
    clean_mode = (mode or "playbook").strip().lower()
    if clean_mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode '{mode}'. Choose from: {', '.join(sorted(VALID_MODES))}")

    clean_slug = (slug or "").strip()
    if clean_mode == "playbook" and not clean_slug:
        raise ValueError("Field 'slug' is required when mode is 'playbook'")
    if clean_mode == "x_direct" and not clean_slug:
        clean_slug = "x-direct"

    clean_platform = (platform or "x").strip().lower() or "x"
    normalized_run_at = _normalize_iso_utc(run_at_iso)
    clean_vars = dict(vars_dict) if isinstance(vars_dict, dict) else {}

    job: Dict[str, Any] = {
        "id": f"sched_{uuid.uuid4().hex[:10]}",
        "slug": clean_slug,
        "platform": clean_platform,
        "run_at_iso": normalized_run_at,
        "vars": clean_vars,
        "mode": clean_mode,
        "status": "scheduled",
        "created_at": _now_iso(),
        "result": None,
    }

    with _LOCK:
        jobs = _load_jobs_unlocked()
        jobs.append(job)
        _save_jobs_unlocked(jobs)

    return {
        "ok": True,
        "id": job["id"],
        "job": job,
    }


def cancel_scheduled(job_id: str) -> Dict[str, Any]:
    """Cancel a scheduled job by id (marks status='cancelled')."""
    target_id = (job_id or "").strip()
    if not target_id:
        raise ValueError("Scheduled job id is required")

    with _LOCK:
        jobs = _load_jobs_unlocked()
        found: Optional[Dict[str, Any]] = None
        for job in jobs:
            if job.get("id") == target_id:
                found = job
                break
        if found is None:
            raise KeyError(f"Scheduled job '{target_id}' not found")

        if found.get("status") == "scheduled":
            found["status"] = "cancelled"
            found["result"] = {"cancelled_at": _now_iso()}
            _save_jobs_unlocked(jobs)
        cancelled_copy = dict(found)

    return {
        "ok": True,
        "id": target_id,
        "status": cancelled_copy.get("status"),
        "job": cancelled_copy,
    }


# ---------------------------------------------------------------------------
# Dispatcher & Background Ticker
# ---------------------------------------------------------------------------


def _dispatch_x_direct(job: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    vars_dict = dict(job.get("vars") or {})
    if "dry_run" in vars_dict:
        dry_run = bool(vars_dict["dry_run"])
    elif "dryRun" in vars_dict:
        dry_run = bool(vars_dict["dryRun"])
    else:
        dry_run = True

    payload = dict(vars_dict)
    if "handle" not in payload and payload.get("account"):
        payload["handle"] = str(payload["account"]).strip().lstrip("@")
    elif isinstance(payload.get("handle"), str):
        payload["handle"] = payload["handle"].strip().lstrip("@")
    payload["dryRun"] = dry_run
    payload["dry_run"] = dry_run

    url = f"{X_CONNECTOR_URL}/api/post-now"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "zoth-bot-os-scheduler/1.3.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
            except Exception:
                data = {"ok": True, "raw": raw}
            if isinstance(data, dict):
                data.setdefault("dry_run", dry_run)
            return 200 <= resp.status < 300, data if isinstance(data, dict) else {"ok": True, "data": data}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            err_data = json.loads(raw)
        except Exception:
            err_data = {"ok": False, "error": f"HTTP {exc.code}", "detail": raw}
        return False, err_data if isinstance(err_data, dict) else {"ok": False, "detail": str(err_data)}
    except Exception as exc:
        return False, {"ok": False, "error": "x_connector_unreachable", "detail": str(exc), "dry_run": dry_run}


def _dispatch_job(job: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    mode = str(job.get("mode") or "playbook").strip().lower()
    vars_dict = dict(job.get("vars") or {})

    if mode == "x_direct":
        ok, res = _dispatch_x_direct(job)
        return ("completed" if ok else "failed"), res

    # Default: playbook replay via social_engine
    try:
        import social_engine

        headless = bool(vars_dict.get("headless", True))
        replay_res = social_engine.start_replay(
            slug=str(job.get("slug") or ""),
            vars_dict=vars_dict,
            headless=headless,
        )
        return "completed", {
            "ok": True,
            "dispatched_at": _now_iso(),
            "run_id": replay_res.get("run_id"),
            "slug": replay_res.get("slug"),
            "platform": replay_res.get("platform"),
        }
    except Exception as exc:
        return "failed", {"ok": False, "error": str(exc), "failed_at": _now_iso()}


def tick_once(now: Optional[datetime] = None) -> int:
    """Check for due scheduled jobs and dispatch them. Returns count dispatched."""
    ref_now = now or _now_utc()
    due_jobs: List[Dict[str, Any]] = []

    with _LOCK:
        jobs = _load_jobs_unlocked()
        changed = False
        for job in jobs:
            if job.get("status") != "scheduled":
                continue
            try:
                run_dt = _parse_iso_utc(str(job.get("run_at_iso") or ""))
            except Exception:
                job["status"] = "failed"
                job["result"] = {"ok": False, "error": "Invalid run_at_iso timestamp"}
                changed = True
                continue
            if run_dt <= ref_now:
                job["status"] = "running"
                changed = True
                due_jobs.append(dict(job))
        if changed:
            _save_jobs_unlocked(jobs)

    for job_snapshot in due_jobs:
        final_status, result_payload = _dispatch_job(job_snapshot)
        with _LOCK:
            jobs = _load_jobs_unlocked()
            for job in jobs:
                if job.get("id") == job_snapshot["id"]:
                    job["status"] = final_status
                    job["result"] = result_payload
                    break
            _save_jobs_unlocked(jobs)

    return len(due_jobs)


def start_scheduler(interval_sec: float = _DEFAULT_INTERVAL_SEC) -> bool:
    """Start the background scheduler ticker thread (idempotent)."""
    global _TICKER_THREAD
    with _LOCK:
        if _TICKER_THREAD is not None and _TICKER_THREAD.is_alive():
            return False
        _STOP_EVENT.clear()

        def _loop() -> None:
            while not _STOP_EVENT.is_set():
                try:
                    tick_once()
                except Exception:
                    pass
                _STOP_EVENT.wait(max(1.0, float(interval_sec)))

        _TICKER_THREAD = threading.Thread(
            target=_loop,
            name="zoth-social-scheduler",
            daemon=True,
        )
        _TICKER_THREAD.start()
        return True


def stop_scheduler(timeout: float = 2.0) -> None:
    """Signal the background ticker thread to stop."""
    global _TICKER_THREAD
    _STOP_EVENT.set()
    t = _TICKER_THREAD
    if t is not None and t.is_alive():
        t.join(timeout=timeout)
    _TICKER_THREAD = None


# ---------------------------------------------------------------------------
# HTTP API Dispatcher
# ---------------------------------------------------------------------------


def _parse_body(body: Any) -> Dict[str, Any]:
    if body is None:
        return {}
    if isinstance(body, dict):
        return body
    if isinstance(body, (bytes, bytearray)):
        text = body.decode("utf-8", errors="replace").strip()
        return json.loads(text) if text else {}
    if isinstance(body, str):
        text = body.strip()
        return json.loads(text) if text else {}
    return {}


def handle_schedule_api(
    method: str,
    path: str,
    body: Any = None,
) -> Tuple[int, Dict[str, Any]]:
    """
    Dispatch /api/social/schedule* routes and return (http_status_code, dict_payload).

    Supported routes:
      GET    /api/social/schedule
      POST   /api/social/schedule
      DELETE /api/social/schedule/<id>
    """
    verb = (method or "GET").strip().upper()
    clean_path = (path or "").split("?", 1)[0].rstrip("/")

    try:
        payload = _parse_body(body)
    except Exception as exc:
        return 400, {"ok": False, "error": f"Invalid JSON body: {exc}"}

    try:
        if verb == "GET" and clean_path == "/api/social/schedule":
            return 200, list_scheduled()

        if verb == "POST" and clean_path == "/api/social/schedule":
            vars_dict = payload.get("vars")
            if not isinstance(vars_dict, dict):
                vars_dict = payload.get("variables") if isinstance(payload.get("variables"), dict) else {}
            res = add_scheduled(
                slug=str(payload.get("slug") or ""),
                platform=str(payload.get("platform") or "x"),
                run_at_iso=str(payload.get("run_at_iso") or payload.get("run_at") or ""),
                vars_dict=vars_dict,
                mode=str(payload.get("mode") or "playbook"),
            )
            return 201, res

        m_del = re.fullmatch(r"/api/social/schedule/([^/]+)", clean_path)
        if verb == "DELETE" and m_del:
            job_id = urllib.parse.unquote(m_del.group(1))
            return 200, cancel_scheduled(job_id)

        return 404, {"ok": False, "error": f"Unknown schedule API route: {verb} {clean_path}"}

    except KeyError as exc:
        return 404, {"ok": False, "error": str(exc).strip("'")}
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except Exception as exc:
        return 500, {"ok": False, "error": str(exc)}
