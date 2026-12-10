#!/opt/zothos-ai-env/bin/python3
"""
Thread-safe atomic JSON chat thread store for Zoth Bot OS v1.4.0.

Persists synced cross-device chat threads in data/threads.json (overridable via
ZOTH_BOT_THREADS_FILE environment variable for isolated testing).
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_THREADS_FILE = DATA_DIR / "threads.json"
MAX_MESSAGES_PER_THREAD = 200

_LOCK = threading.RLock()
_ID_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def get_threads_file() -> Path:
    env_override = os.environ.get("ZOTH_BOT_THREADS_FILE", "").strip()
    if env_override:
        return Path(env_override).expanduser()
    return DEFAULT_THREADS_FILE


def _sanitize_thread_id(raw_id: str) -> str:
    cleaned = _ID_SAFE_RE.sub("_", (raw_id or "").strip()).strip("._-")
    if not cleaned:
        return f"thr_{uuid.uuid4().hex[:10]}"
    return cleaned[:64]


def _derive_title(raw_title: str, messages: list[dict[str, Any]]) -> str:
    cleaned = " ".join((raw_title or "").strip().split())
    if cleaned:
        return cleaned[:80]
    for msg in messages:
        if isinstance(msg, dict) and str(msg.get("role") or "").lower() == "user":
            text = " ".join(str(msg.get("text") or msg.get("content") or "").strip().split())
            if text:
                return (text[:57] + "…") if len(text) > 60 else text
    for msg in messages:
        if isinstance(msg, dict):
            text = " ".join(str(msg.get("text") or msg.get("content") or "").strip().split())
            if text:
                return (text[:57] + "…") if len(text) > 60 else text
    return "Untitled Thread"


def _normalize_messages(raw_messages: Any) -> list[dict[str, Any]]:
    if raw_messages is None:
        return []
    if not isinstance(raw_messages, list):
        raise ValueError("Field 'messages' must be a list")
    normalized: list[dict[str, Any]] = []
    for item in raw_messages[-MAX_MESSAGES_PER_THREAD:]:
        if not isinstance(item, dict):
            continue
        entry: dict[str, Any] = {
            "id": str(item.get("id") or f"m-{uuid.uuid4().hex[:8]}"),
            "role": str(item.get("role") or "user"),
            "engine": str(item.get("engine") or ""),
            "model": str(item.get("model") or ""),
            "text": str(item.get("text") if item.get("text") is not None else (item.get("content") or "")),
            "tools": [str(t) for t in item.get("tools", []) if t] if isinstance(item.get("tools"), list) else [],
            "attachments": item.get("attachments", []) if isinstance(item.get("attachments"), list) else [],
            "streaming": False,
        }
        if isinstance(item.get("usage"), dict) and item["usage"]:
            entry["usage"] = item["usage"]
        if item.get("duration_sec") is not None:
            entry["duration_sec"] = item["duration_sec"]
        normalized.append(entry)
    return normalized


def _load_store_unlocked() -> dict[str, dict[str, Any]]:
    path = get_threads_file()
    if not path.is_file():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("threads"), dict):
            return {
                str(k): v
                for k, v in data["threads"].items()
                if isinstance(v, dict)
            }
        if isinstance(data, list):
            out: dict[str, dict[str, Any]] = {}
            for item in data:
                if isinstance(item, dict) and item.get("id"):
                    out[str(item["id"])] = item
            return out
    except Exception:
        return {}
    return {}


def _save_store_unlocked(threads: dict[str, dict[str, Any]]) -> None:
    path = get_threads_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "updated_at": _now_iso(),
        "threads": threads,
    }
    tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def _summarize_thread(thread: dict[str, Any]) -> dict[str, Any]:
    msgs = thread.get("messages") if isinstance(thread.get("messages"), list) else []
    preview = ""
    for m in reversed(msgs):
        if isinstance(m, dict):
            txt = " ".join(str(m.get("text") or "").strip().split())
            if txt:
                preview = (txt[:110] + "…") if len(txt) > 110 else txt
                break
    return {
        "id": str(thread.get("id") or ""),
        "title": str(thread.get("title") or "Untitled Thread"),
        "engine": str(thread.get("engine") or "hermes"),
        "model": str(thread.get("model") or ""),
        "bot_id": str(thread.get("bot_id") or ""),
        "pinned": bool(thread.get("pinned", False)),
        "preview": preview,
        "updated_at": str(thread.get("updated_at") or ""),
        "created_at": str(thread.get("created_at") or ""),
        "message_count": len(msgs),
    }


def list_threads(bot_id: str | None = None, query: str | None = None) -> list[dict[str, Any]]:
    """Return metadata summaries of all saved threads (pinned first, then newest updated)."""
    q = (query or "").strip().lower()
    with _LOCK:
        store = _load_store_unlocked()
        summaries: list[dict[str, Any]] = []
        for thread in store.values():
            if bot_id is not None and bot_id != "" and str(thread.get("bot_id") or "") != bot_id:
                continue
            if q:
                haystack_parts = [
                    str(thread.get("title") or ""),
                    str(thread.get("engine") or ""),
                    str(thread.get("model") or ""),
                    str(thread.get("bot_id") or ""),
                ]
                for m in (thread.get("messages") or [])[-20:]:
                    if isinstance(m, dict):
                        haystack_parts.append(str(m.get("text") or ""))
                if q not in " ".join(haystack_parts).lower():
                    continue
            summaries.append(_summarize_thread(thread))
    summaries.sort(key=lambda item: (1 if item.get("pinned") else 0, item.get("updated_at") or ""), reverse=True)
    return summaries


def get_thread(thread_id: str) -> dict[str, Any] | None:
    """Return full thread object (including messages) by id, or None if not found."""
    key = (thread_id or "").strip()
    if not key:
        return None
    with _LOCK:
        store = _load_store_unlocked()
        found = store.get(key)
        if found is None:
            return None
        msgs = found.get("messages") if isinstance(found.get("messages"), list) else []
        return {
            "id": str(found.get("id") or key),
            "title": str(found.get("title") or "Untitled Thread"),
            "engine": str(found.get("engine") or "hermes"),
            "model": str(found.get("model") or ""),
            "bot_id": str(found.get("bot_id") or ""),
            "pinned": bool(found.get("pinned", False)),
            "created_at": str(found.get("created_at") or ""),
            "updated_at": str(found.get("updated_at") or ""),
            "message_count": len(msgs),
            "messages": list(msgs),
        }


def upsert_thread(payload: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Create or update a synced thread atomically. Returns (created, full_thread)."""
    if not isinstance(payload, dict):
        raise ValueError("Thread payload must be a JSON object")

    raw_id = str(payload.get("id") or "").strip()
    thread_id = _sanitize_thread_id(raw_id) if raw_id else f"thr_{uuid.uuid4().hex[:10]}"
    messages = _normalize_messages(payload.get("messages"))
    now = _now_iso()

    with _LOCK:
        store = _load_store_unlocked()
        existing = store.get(thread_id)
        created = existing is None

        engine = str(payload.get("engine") or (existing.get("engine") if existing else "") or "hermes").strip().lower()
        if not engine:
            engine = "hermes"
        model = str(
            payload.get("model")
            if "model" in payload and payload.get("model") is not None
            else (existing.get("model") if existing else "")
        ).strip()
        bot_id = str(
            payload.get("bot_id")
            if "bot_id" in payload and payload.get("bot_id") is not None
            else (existing.get("bot_id") if existing else "")
        ).strip()

        raw_title = str(payload.get("title") or "").strip()
        if not raw_title and existing and not messages:
            raw_title = str(existing.get("title") or "").strip()
        title = _derive_title(raw_title, messages)

        pinned = bool(
            payload.get("pinned")
            if "pinned" in payload and payload.get("pinned") is not None
            else (existing.get("pinned", False) if existing else False)
        )
        created_at = str(existing.get("created_at") or now) if existing else now
        record: dict[str, Any] = {
            "id": thread_id,
            "title": title,
            "engine": engine,
            "model": model,
            "bot_id": bot_id,
            "pinned": pinned,
            "created_at": created_at,
            "updated_at": now,
            "message_count": len(messages),
            "messages": messages,
        }
        store[thread_id] = record
        _save_store_unlocked(store)

    return created, record


def patch_thread(thread_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Update thread metadata (title, pinned, bot_id) without overwriting messages."""
    key = (thread_id or "").strip()
    if not key or not isinstance(payload, dict):
        return None
    with _LOCK:
        store = _load_store_unlocked()
        existing = store.get(key)
        if existing is None:
            return None
        if "title" in payload and payload.get("title") is not None:
            new_title = " ".join(str(payload.get("title") or "").strip().split())
            if new_title:
                existing["title"] = new_title[:80]
        if "pinned" in payload and payload.get("pinned") is not None:
            existing["pinned"] = bool(payload.get("pinned"))
        if "bot_id" in payload and payload.get("bot_id") is not None:
            existing["bot_id"] = str(payload.get("bot_id") or "").strip()
        existing["updated_at"] = _now_iso()
        store[key] = existing
        _save_store_unlocked(store)
        return dict(existing)


def fork_thread(thread_id: str, title: str | None = None, up_to_index: int | None = None) -> dict[str, Any] | None:
    """Clone an existing thread (optionally truncated to up_to_index inclusive) into a new branch."""
    key = (thread_id or "").strip()
    if not key:
        return None
    with _LOCK:
        store = _load_store_unlocked()
        src = store.get(key)
        if src is None:
            return None
        src_msgs = list(src.get("messages") or [])
        if up_to_index is not None and 0 <= up_to_index < len(src_msgs):
            src_msgs = src_msgs[: up_to_index + 1]
        now = _now_iso()
        new_id = f"thr_{uuid.uuid4().hex[:10]}"
        base_title = str(src.get("title") or "Untitled Thread")
        fork_title = (title or "").strip()[:80] or f"{base_title[:66]} (Fork)"
        record: dict[str, Any] = {
            "id": new_id,
            "title": fork_title,
            "engine": str(src.get("engine") or "hermes"),
            "model": str(src.get("model") or ""),
            "bot_id": str(src.get("bot_id") or ""),
            "pinned": False,
            "forked_from": key,
            "created_at": now,
            "updated_at": now,
            "message_count": len(src_msgs),
            "messages": src_msgs,
        }
        store[new_id] = record
        _save_store_unlocked(store)
        return record


def delete_thread(thread_id: str) -> bool:
    """Delete a saved thread by id. Returns True if deleted, False if not found."""
    key = (thread_id or "").strip()
    if not key:
        return False
    with _LOCK:
        store = _load_store_unlocked()
        if key not in store:
            return False
        del store[key]
        _save_store_unlocked(store)
    return True
