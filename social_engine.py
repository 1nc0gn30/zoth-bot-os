#!/opt/zothos-ai-env/bin/python3
"""
Social Media Browser Recorder & Playbook Replay Engine for Zoth Bot OS.

Provides:
- Persistent Google Chrome profiles for Instagram, YouTube, and X
- Interactive login launcher (visible Chrome window on DISPLAY=:0)
- Teach-by-Recording engine (captures real clicks, fills, uploads, keys, navigations)
- Playbook CRUD & parameterized replay with step-by-step logs and confirmation screenshots
- HTTP dispatcher helper: handle_social_api(method, path, body) -> (status_code, dict_payload)
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PROFILES_DIR = DATA_DIR / "browser_profiles"
PLAYBOOKS_DIR = DATA_DIR / "playbooks"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"

CHROME_EXECUTABLE = "/usr/bin/google-chrome"
X_CONNECTOR_STATUS_URL = "http://127.0.0.1:8152/api/status"

PLATFORMS: Dict[str, Dict[str, str]] = {
    "instagram": {
        "label": "Instagram",
        "login_url": "https://www.instagram.com/",
        "default_start_url": "https://www.instagram.com/",
    },
    "youtube": {
        "label": "YouTube Studio",
        "login_url": "https://studio.youtube.com/",
        "default_start_url": "https://studio.youtube.com/",
    },
    "x": {
        "label": "X (Twitter)",
        "login_url": "https://x.com/home",
        "default_start_url": "https://x.com/compose/post",
    },
}

TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")

# Ensure data directories exist
for _d in (DATA_DIR, PROFILES_DIR, PLAYBOOKS_DIR, SCREENSHOTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
for _plat in PLATFORMS:
    (PROFILES_DIR / _plat).mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# In-memory state & locks
# ---------------------------------------------------------------------------

_STATE_LOCK = threading.RLock()
_PLATFORM_LOCKS: Dict[str, threading.Lock] = {p: threading.Lock() for p in PLATFORMS}
_ACTIVE_LOGIN_SESSIONS: Dict[str, Dict[str, Any]] = {}
_ACTIVE_RECORDINGS: Dict[str, Dict[str, Any]] = {}
_RUNS: Dict[str, Dict[str, Any]] = {}
_MAX_RUN_HISTORY = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", (text or "").strip().lower()).strip("-_")
    return slug or f"playbook-{uuid.uuid4().hex[:6]}"


def _safe_slug(slug: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "", (slug or "").strip().lower())
    if not cleaned:
        raise ValueError("Invalid playbook slug")
    return cleaned


def _get_platform_lock(platform: str) -> threading.Lock:
    with _STATE_LOCK:
        if platform not in _PLATFORM_LOCKS:
            _PLATFORM_LOCKS[platform] = threading.Lock()
        return _PLATFORM_LOCKS[platform]


def _ensure_display_env(headless: bool) -> None:
    """Ensure DISPLAY and XAUTHORITY are populated when launching headed Chrome."""
    if not headless:
        if not os.environ.get("DISPLAY"):
            os.environ["DISPLAY"] = ":0"
        if not os.environ.get("XAUTHORITY"):
            xauth = Path.home() / ".Xauthority"
            if xauth.exists():
                os.environ["XAUTHORITY"] = str(xauth)


def _profile_meta_path(platform: str) -> Path:
    return PROFILES_DIR / platform / ".zoth_profile_meta.json"


def _touch_profile_last_used(platform: str) -> None:
    pdir = PROFILES_DIR / platform
    pdir.mkdir(parents=True, exist_ok=True)
    meta_path = _profile_meta_path(platform)
    meta: Dict[str, Any] = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    meta["last_used"] = _now_iso()
    meta["platform"] = platform
    try:
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    except Exception:
        pass


def _profile_has_cookies(profile_dir: Path) -> bool:
    candidates = [
        profile_dir / "Default" / "Cookies",
        profile_dir / "Default" / "Network" / "Cookies",
        profile_dir / "Cookies",
    ]
    for c in candidates:
        try:
            if c.is_file() and c.stat().st_size > 0:
                return True
        except OSError:
            continue
    return False


def _profile_last_used(platform: str, profile_dir: Path) -> Optional[str]:
    meta_path = _profile_meta_path(platform)
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("last_used"):
                return str(meta["last_used"])
        except Exception:
            pass
    # Fallback to Cookies or Preferences mtime
    for rel in ("Default/Cookies", "Default/Network/Cookies", "Default/Preferences"):
        p = profile_dir / rel
        if p.exists():
            try:
                return datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat()
            except OSError:
                pass
    return None


def _launch_persistent_chrome(playwright_obj: Any, platform: str, headless: bool) -> Any:
    """Launch Chrome with the platform's persistent user_data_dir."""
    _ensure_display_env(headless)
    profile_dir = PROFILES_DIR / platform
    profile_dir.mkdir(parents=True, exist_ok=True)

    args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-infobars",
        "--disable-dev-shm-usage",
    ]
    launch_kwargs: Dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "executable_path": CHROME_EXECUTABLE,
        "headless": headless,
        "args": args,
        "ignore_default_args": ["--enable-automation"],
    }
    if headless:
        launch_kwargs["viewport"] = {"width": 1280, "height": 840}
    else:
        launch_kwargs["no_viewport"] = True

    context = playwright_obj.chromium.launch_persistent_context(**launch_kwargs)
    _touch_profile_last_used(platform)
    return context


# ---------------------------------------------------------------------------
# 1. Profile Status & X Connector Status
# ---------------------------------------------------------------------------

def _fetch_x_connector_status() -> Dict[str, Any]:
    """Query local zoth-x-connector (:8152) for direct X API posting status."""
    try:
        req = urllib.request.Request(X_CONNECTOR_STATUS_URL, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            accounts = data.get("accounts") or []
            connected = [
                {
                    "handle": a.get("handle"),
                    "totalPosts": a.get("totalPosts", 0),
                    "lastPost": a.get("lastPost"),
                }
                for a in accounts
                if a.get("connected")
            ]
            return {
                "online": bool(data.get("ok", True)),
                "port": 8152,
                "service": data.get("service", "zoth-x-connector"),
                "version": data.get("version"),
                "timer_active": bool((data.get("timer") or {}).get("active")),
                "next_trigger": (data.get("timer") or {}).get("nextTrigger"),
                "connected_count": len(connected),
                "total_accounts": len(accounts),
                "connected_accounts": connected,
            }
    except Exception as exc:
        return {
            "online": False,
            "port": 8152,
            "service": "zoth-x-connector",
            "error": str(exc),
            "connected_count": 0,
            "connected_accounts": [],
        }


def get_profiles_status() -> Dict[str, Any]:
    """Return persistent Chrome profile status for instagram, youtube, x + zoth-x-connector."""
    profiles: Dict[str, Dict[str, Any]] = {}
    with _STATE_LOCK:
        active_logins = dict(_ACTIVE_LOGIN_SESSIONS)
        active_recs = {
            r.get("platform"): sid
            for sid, r in _ACTIVE_RECORDINGS.items()
            if r.get("status") == "recording"
        }

    for key, info in PLATFORMS.items():
        pdir = PROFILES_DIR / key
        exists = pdir.is_dir()
        has_cookies = _profile_has_cookies(pdir) if exists else False
        profiles[key] = {
            "platform": key,
            "label": info["label"],
            "login_url": info["login_url"],
            "profile_dir": str(pdir),
            "exists": exists,
            "has_cookies": has_cookies,
            "signed_in": has_cookies,
            "last_used": _profile_last_used(key, pdir) if exists else None,
            "login_browser_open": key in active_logins,
            "recording_session_id": active_recs.get(key),
        }

    x_connector = _fetch_x_connector_status()
    return {
        "ok": True,
        "chrome_executable": CHROME_EXECUTABLE,
        "chrome_installed": Path(CHROME_EXECUTABLE).exists(),
        "profiles": profiles,
        "x_connector": x_connector,
        "checked_at": _now_iso(),
    }


# ---------------------------------------------------------------------------
# 2. Interactive Login Launcher
# ---------------------------------------------------------------------------

def open_login_browser(platform: str) -> Dict[str, Any]:
    """Launch a visible persistent Chrome window so Neal can sign in once and close it."""
    plat = (platform or "").strip().lower()
    if plat not in PLATFORMS:
        raise ValueError(f"Unsupported platform '{platform}'. Choose from: {', '.join(PLATFORMS)}")

    with _STATE_LOCK:
        if plat in _ACTIVE_LOGIN_SESSIONS:
            return {
                "ok": True,
                "platform": plat,
                "status": "already_open",
                "login_url": PLATFORMS[plat]["login_url"],
                "profile_dir": str(PROFILES_DIR / plat),
                "started_at": _ACTIVE_LOGIN_SESSIONS[plat].get("started_at"),
            }

    lock = _get_platform_lock(plat)
    if not lock.acquire(blocking=False):
        raise RuntimeError(f"Browser profile for '{plat}' is currently busy with another session.")

    login_url = PLATFORMS[plat]["login_url"]
    started_at = _now_iso()
    session_info = {
        "platform": plat,
        "login_url": login_url,
        "started_at": started_at,
        "status": "opening",
    }
    with _STATE_LOCK:
        _ACTIVE_LOGIN_SESSIONS[plat] = session_info

    def _worker() -> None:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                context = _launch_persistent_chrome(p, plat, headless=False)
                with _STATE_LOCK:
                    if plat in _ACTIVE_LOGIN_SESSIONS:
                        _ACTIVE_LOGIN_SESSIONS[plat]["status"] = "open"
                page = context.pages[0] if context.pages else context.new_page()
                try:
                    page.goto(login_url, wait_until="domcontentloaded", timeout=45000)
                except Exception:
                    pass

                # Wait until Neal closes all browser windows/tabs
                while True:
                    try:
                        if not context.pages:
                            break
                        # Trigger lightweight heartbeat to detect browser close
                        _ = context.pages[0].url
                    except Exception:
                        break
                    time.sleep(0.5)

                try:
                    context.close()
                except Exception:
                    pass
                _touch_profile_last_used(plat)
        except Exception as exc:
            with _STATE_LOCK:
                if plat in _ACTIVE_LOGIN_SESSIONS:
                    _ACTIVE_LOGIN_SESSIONS[plat]["error"] = str(exc)
        finally:
            with _STATE_LOCK:
                _ACTIVE_LOGIN_SESSIONS.pop(plat, None)
            lock.release()

    t = threading.Thread(target=_worker, name=f"zoth-login-{plat}", daemon=True)
    t.start()

    return {
        "ok": True,
        "platform": plat,
        "status": "opened",
        "login_url": login_url,
        "profile_dir": str(PROFILES_DIR / plat),
        "started_at": started_at,
        "message": f"Chrome opened for {PLATFORMS[plat]['label']} on DISPLAY={os.environ.get('DISPLAY', ':0')}. Sign in and close the window when done.",
    }


# ---------------------------------------------------------------------------
# 3. Teach-by-Recording Engine
# ---------------------------------------------------------------------------

_RECORDER_INIT_JS = r"""
(() => {
  if (window.__zothRecorderInstalled) return;
  window.__zothRecorderInstalled = true;

  function cssEscape(str) {
    if (window.CSS && typeof window.CSS.escape === 'function') {
      return window.CSS.escape(str);
    }
    return String(str).replace(/([^\w-])/g, '\\$1');
  }

  function cleanText(s) {
    return (s || '').replace(/\s+/g, ' ').trim();
  }

  function isUnique(sel) {
    try {
      return document.querySelectorAll(sel).length === 1;
    } catch (e) {
      return false;
    }
  }

  function buildSelector(el) {
    if (!el || el.nodeType !== 1) return '';
    const tag = el.tagName.toLowerCase();

    // 1. data-testid (very resilient on X, Instagram, YouTube)
    const testId = el.getAttribute('data-testid');
    if (testId) {
      const sel = `[data-testid="${testId.replace(/"/g, '\\"')}"]`;
      if (isUnique(sel)) return sel;
    }

    // 2. aria-label
    const aria = el.getAttribute('aria-label');
    if (aria && aria.length <= 80) {
      const sel = `${tag}[aria-label="${aria.replace(/"/g, '\\"')}"]`;
      if (isUnique(sel)) return sel;
      const selAny = `[aria-label="${aria.replace(/"/g, '\\"')}"]`;
      if (isUnique(selAny)) return selAny;
    }

    // 3. Stable id (avoid random numeric/hash IDs when possible)
    if (el.id && !/^\d+$/.test(el.id) && !/^[a-f0-9]{12,}$/i.test(el.id)) {
      const sel = `#${cssEscape(el.id)}`;
      if (isUnique(sel)) return sel;
    }

    // 4. name or placeholder for inputs
    const nameAttr = el.getAttribute('name');
    if (nameAttr) {
      const sel = `${tag}[name="${nameAttr.replace(/"/g, '\\"')}"]`;
      if (isUnique(sel)) return sel;
    }
    const placeholder = el.getAttribute('placeholder');
    if (placeholder && placeholder.length <= 60) {
      const sel = `${tag}[placeholder="${placeholder.replace(/"/g, '\\"')}"]`;
      if (isUnique(sel)) return sel;
    }

    // 5. File input
    if (tag === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'file') {
      return 'input[type="file"]';
    }

    // 6. role + visible text (Playwright selector syntax)
    const role = el.getAttribute('role');
    const txt = cleanText(el.innerText || el.textContent);
    if ((role || tag === 'button' || tag === 'a') && txt && txt.length <= 40) {
      const safeTxt = txt.replace(/"/g, '\\"');
      if (role) return `[role="${role}"]:has-text("${safeTxt}")`;
      return `${tag}:has-text("${safeTxt}")`;
    }

    // 7. contenteditable textbox
    if (el.isContentEditable) {
      if (role) return `[role="${role}"][contenteditable="true"]`;
      return '[contenteditable="true"]';
    }

    // 8. Concise CSS path fallback
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur.nodeType === 1 && depth < 5) {
      let part = cur.tagName.toLowerCase();
      if (cur.id && !/^\d+$/.test(cur.id)) {
        part = `#${cssEscape(cur.id)}`;
        parts.unshift(part);
        break;
      }
      const parent = cur.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
        if (siblings.length > 1) {
          part += `:nth-of-type(${siblings.indexOf(cur) + 1})`;
        }
      }
      parts.unshift(part);
      cur = parent;
      depth++;
    }
    return parts.join(' > ');
  }

  function detectVariableHint(el) {
    const bag = [
      el.getAttribute('aria-label') || '',
      el.getAttribute('placeholder') || '',
      el.getAttribute('data-testid') || '',
      el.getAttribute('name') || '',
      el.id || ''
    ].join(' ').toLowerCase();

    if (/\btitle\b/.test(bag)) return '{{title}}';
    if (/\b(tag|hashtag|keyword)\b/.test(bag)) return '{{tags}}';
    if (/\b(caption|description|tweet|post|happening|comment|body|message|textbox)\b/.test(bag) || el.isContentEditable) {
      return '{{caption}}';
    }
    return null;
  }

  function emit(payload) {
    try {
      if (typeof window.__zothRecordEvent === 'function') {
        window.__zothRecordEvent(payload);
      }
    } catch (e) {}
  }

  // Click listener (capture phase so SPA stopPropagation doesn't hide clicks)
  document.addEventListener('click', (ev) => {
    const rawTarget = ev.target;
    if (!rawTarget || rawTarget.nodeType !== 1) return;
    // Bubble up to nearest interactive element if clicking an SVG/span inside a button
    const el = rawTarget.closest('button, a, [role="button"], [role="menuitem"], [role="tab"], [data-testid], input, textarea, [contenteditable="true"]') || rawTarget;
    if (el.tagName && el.tagName.toLowerCase() === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'file') {
      return; // handled by change listener
    }
    const selector = buildSelector(el);
    if (!selector) return;
    emit({
      action: 'click',
      selector,
      text: cleanText(el.innerText || el.getAttribute('aria-label') || '').slice(0, 80),
      url: window.location.href,
      ts: Date.now()
    });
  }, true);

  // Input / contenteditable fill listener
  function handleTextInput(ev) {
    const el = ev.target;
    if (!el || el.nodeType !== 1) return;
    const tag = el.tagName.toLowerCase();
    if (tag === 'input' && ['file', 'checkbox', 'radio', 'submit', 'button'].includes((el.getAttribute('type') || '').toLowerCase())) {
      return;
    }
    const isEditable = tag === 'input' || tag === 'textarea' || el.isContentEditable || el.getAttribute('role') === 'textbox';
    if (!isEditable) return;

    const val = (tag === 'input' || tag === 'textarea') ? (el.value || '') : (el.innerText || el.textContent || '').trim();
    const selector = buildSelector(el);
    if (!selector) return;
    emit({
      action: 'fill',
      selector,
      value: val,
      suggested_var: detectVariableHint(el),
      is_contenteditable: !!el.isContentEditable,
      url: window.location.href,
      ts: Date.now()
    });
  }
  document.addEventListener('input', handleTextInput, true);

  // File upload listener
  document.addEventListener('change', (ev) => {
    const el = ev.target;
    if (!el || el.nodeType !== 1) return;
    if (el.tagName.toLowerCase() === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'file') {
      const files = Array.from(el.files || []).map(f => f.name);
      emit({
        action: 'upload',
        selector: buildSelector(el) || 'input[type="file"]',
        value: '{{media_path}}',
        recorded_files: files,
        url: window.location.href,
        ts: Date.now()
      });
    }
  }, true);

  // Key submit listener
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && (!ev.shiftKey || ev.ctrlKey || ev.metaKey)) {
      const combo = ev.metaKey ? 'Meta+Enter' : (ev.ctrlKey ? 'Control+Enter' : 'Enter');
      const el = ev.target && ev.target.nodeType === 1 ? ev.target : null;
      emit({
        action: 'press',
        selector: el ? buildSelector(el) : '',
        key: combo,
        url: window.location.href,
        ts: Date.now()
      });
    }
  }, true);
})();
"""


def _extract_variables_from_steps(steps: List[Dict[str, Any]]) -> List[str]:
    found: List[str] = []
    seen = set()
    for step in steps:
        for field in ("value", "url", "selector", "file_path"):
            v = step.get(field)
            if isinstance(v, str):
                for m in TEMPLATE_VAR_RE.findall(v):
                    if m not in seen:
                        seen.add(m)
                        found.append(m)
    return found


def _deduplicate_recorded_steps(raw_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse noisy sequential keystrokes and redundant navigations into clean steps."""
    cleaned: List[Dict[str, Any]] = []

    for ev in raw_events:
        action = ev.get("action")
        if not action:
            continue

        if action == "goto":
            url = (ev.get("url") or "").strip()
            if not url or url.startswith("about:") or url.startswith("chrome:"):
                continue
            if cleaned and cleaned[-1].get("action") == "goto" and cleaned[-1].get("url") == url:
                continue
            cleaned.append({"action": "goto", "url": url})

        elif action == "fill":
            selector = (ev.get("selector") or "").strip()
            value = ev.get("value", "")
            suggested_var = ev.get("suggested_var")
            if not selector:
                continue
            step: Dict[str, Any] = {
                "action": "fill",
                "selector": selector,
                "value": suggested_var if suggested_var else value,
            }
            if suggested_var:
                step["sample_value"] = value
                step["parameterized"] = True
            if ev.get("is_contenteditable"):
                step["contenteditable"] = True

            # Collapse sequential typing on the same selector into one fill step
            if cleaned and cleaned[-1].get("action") == "fill" and cleaned[-1].get("selector") == selector:
                cleaned[-1] = step
            else:
                cleaned.append(step)

        elif action == "upload":
            selector = (ev.get("selector") or 'input[type="file"]').strip()
            step = {
                "action": "upload",
                "selector": selector,
                "value": "{{media_path}}",
            }
            if ev.get("recorded_files"):
                step["recorded_files"] = ev["recorded_files"]
            cleaned.append(step)

        elif action == "click":
            selector = (ev.get("selector") or "").strip()
            if not selector:
                continue
            step = {"action": "click", "selector": selector}
            if ev.get("text"):
                step["label"] = ev["text"]
            # Avoid exact duplicate double-triggers within 250ms
            if (
                cleaned
                and cleaned[-1].get("action") == "click"
                and cleaned[-1].get("selector") == selector
                and abs(int(ev.get("ts", 0)) - int(cleaned[-1].get("_ts", 0))) < 250
            ):
                continue
            step["_ts"] = ev.get("ts", 0)
            cleaned.append(step)

        elif action == "press":
            key = ev.get("key") or "Enter"
            step = {"action": "press", "key": key}
            if ev.get("selector"):
                step["selector"] = ev["selector"]
            cleaned.append(step)

    # Strip internal timestamp metadata
    for s in cleaned:
        s.pop("_ts", None)

    return cleaned


def start_recording(
    platform: str,
    name: str,
    start_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Open a visible persistent-profile Chrome window and record user actions."""
    plat = (platform or "x").strip().lower()
    if plat not in PLATFORMS:
        raise ValueError(f"Unsupported platform '{platform}'. Choose from: {', '.join(PLATFORMS)}")

    playbook_name = (name or f"{PLATFORMS[plat]['label']} Recording").strip()
    slug = _slugify(playbook_name)
    url = (start_url or PLATFORMS[plat]["default_start_url"]).strip()

    lock = _get_platform_lock(plat)
    if not lock.acquire(blocking=False):
        raise RuntimeError(f"Browser profile for '{plat}' is currently busy with another session.")

    session_id = f"rec_{uuid.uuid4().hex[:10]}"
    stop_event = threading.Event()
    done_event = threading.Event()
    raw_events: List[Dict[str, Any]] = []
    events_lock = threading.Lock()

    session: Dict[str, Any] = {
        "session_id": session_id,
        "platform": plat,
        "name": playbook_name,
        "slug": slug,
        "start_url": url,
        "status": "recording",
        "started_at": _now_iso(),
        "stopped_at": None,
        "event_count": 0,
        "raw_events": raw_events,
        "stop_event": stop_event,
        "done_event": done_event,
        "saved_playbook": None,
        "error": None,
    }
    with _STATE_LOCK:
        _ACTIVE_RECORDINGS[session_id] = session

    def _record_event(ev: Dict[str, Any]) -> None:
        if not isinstance(ev, dict):
            return
        with events_lock:
            raw_events.append(ev)
            session["event_count"] = len(raw_events)

    def _worker() -> None:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                context = _launch_persistent_chrome(p, plat, headless=False)
                context.expose_function("__zothRecordEvent", _record_event)
                context.add_init_script(_RECORDER_INIT_JS)

                def _attach_page_listeners(pg: Any) -> None:
                    def _on_nav(frame: Any) -> None:
                        try:
                            if frame == pg.main_frame:
                                _record_event({"action": "goto", "url": frame.url, "ts": int(time.time() * 1000)})
                        except Exception:
                            pass

                    pg.on("framenavigated", _on_nav)

                context.on("page", _attach_page_listeners)
                page = context.pages[0] if context.pages else context.new_page()
                _attach_page_listeners(page)

                _record_event({"action": "goto", "url": url, "ts": int(time.time() * 1000)})
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                except Exception:
                    pass

                # Pump events while recording until stop_recording() or browser closed
                while not stop_event.is_set():
                    try:
                        if not context.pages:
                            break
                        # wait_for_timeout pumps Playwright sync callbacks cleanly
                        context.pages[0].wait_for_timeout(250)
                    except Exception:
                        break

                try:
                    context.close()
                except Exception:
                    pass
                _touch_profile_last_used(plat)

            # Deduplicate and persist playbook
            with events_lock:
                steps = _deduplicate_recorded_steps(list(raw_events))

            playbook = {
                "slug": slug,
                "name": playbook_name,
                "platform": plat,
                "description": f"Recorded {PLATFORMS[plat]['label']} workflow ({len(steps)} steps).",
                "variables": _extract_variables_from_steps(steps),
                "steps": steps,
                "created_at": session["started_at"],
                "updated_at": _now_iso(),
                "source": "recorded",
            }
            saved = save_playbook(slug, playbook)
            session["saved_playbook"] = saved["playbook"]
            session["status"] = "stopped"
            session["stopped_at"] = _now_iso()
        except Exception as exc:
            session["status"] = "error"
            session["error"] = str(exc)
            session["stopped_at"] = _now_iso()
        finally:
            done_event.set()
            lock.release()

    t = threading.Thread(target=_worker, name=f"zoth-rec-{session_id}", daemon=True)
    t.start()

    return {
        "ok": True,
        "session_id": session_id,
        "platform": plat,
        "name": playbook_name,
        "slug": slug,
        "start_url": url,
        "status": "recording",
        "started_at": session["started_at"],
    }


def stop_recording(session_id: Optional[str] = None) -> Dict[str, Any]:
    """Stop an active recording session, save clean JSON playbook, and return it."""
    with _STATE_LOCK:
        target_id = session_id
        if not target_id:
            # Find most recent active recording
            for sid, s in reversed(list(_ACTIVE_RECORDINGS.items())):
                if s.get("status") == "recording":
                    target_id = sid
                    break
        if not target_id or target_id not in _ACTIVE_RECORDINGS:
            raise KeyError(f"Recording session '{session_id or 'active'}' not found")
        session = _ACTIVE_RECORDINGS[target_id]

    session["stop_event"].set()
    session["done_event"].wait(timeout=15.0)

    if session.get("error"):
        return {
            "ok": False,
            "session_id": target_id,
            "status": "error",
            "error": session["error"],
        }

    pb = session.get("saved_playbook")
    return {
        "ok": True,
        "session_id": target_id,
        "slug": session["slug"],
        "status": session["status"],
        "event_count": session["event_count"],
        "playbook": pb,
        "path": str(PLAYBOOKS_DIR / f"{session['slug']}.json"),
    }


def get_active_recording() -> Dict[str, Any]:
    """Return currently active recording session(s), if any."""
    active: List[Dict[str, Any]] = []
    with _STATE_LOCK:
        for sid, s in _ACTIVE_RECORDINGS.items():
            if s.get("status") == "recording":
                active.append(
                    {
                        "session_id": sid,
                        "platform": s["platform"],
                        "name": s["name"],
                        "slug": s["slug"],
                        "start_url": s["start_url"],
                        "status": s["status"],
                        "started_at": s["started_at"],
                        "event_count": s["event_count"],
                    }
                )
    return {
        "ok": True,
        "recording": len(active) > 0,
        "active": active[0] if active else None,
        "sessions": active,
    }


# ---------------------------------------------------------------------------
# 4. Playbook CRUD
# ---------------------------------------------------------------------------

def list_playbooks() -> Dict[str, Any]:
    """List all saved playbooks in data/playbooks/."""
    PLAYBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    items: List[Dict[str, Any]] = []
    for path in sorted(PLAYBOOKS_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            data.setdefault("slug", path.stem)
            data.setdefault("variables", _extract_variables_from_steps(data.get("steps") or []))
            items.append(data)
        except Exception:
            continue
    return {
        "ok": True,
        "count": len(items),
        "playbooks": items,
    }


def get_playbook(slug: str) -> Dict[str, Any]:
    """Load a single playbook by slug."""
    safe = _safe_slug(slug)
    path = PLAYBOOKS_DIR / f"{safe}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Playbook '{safe}' not found")
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("slug", safe)
    data.setdefault("variables", _extract_variables_from_steps(data.get("steps") or []))
    return {
        "ok": True,
        "slug": safe,
        "playbook": data,
        "path": str(path),
    }


def save_playbook(slug: Optional[str], data: Dict[str, Any]) -> Dict[str, Any]:
    """Create or update a playbook JSON file."""
    if not isinstance(data, dict):
        raise ValueError("Playbook payload must be a JSON object")
    raw_slug = slug or data.get("slug") or data.get("name")
    if not raw_slug:
        raise ValueError("Playbook requires 'slug' or 'name'")
    safe = _safe_slug(_slugify(str(raw_slug)))

    PLAYBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    path = PLAYBOOKS_DIR / f"{safe}.json"

    existing: Dict[str, Any] = {}
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    steps = data.get("steps")
    if steps is None:
        steps = existing.get("steps") or []
    if not isinstance(steps, list):
        raise ValueError("Playbook 'steps' must be a list")

    platform = str(data.get("platform") or existing.get("platform") or "x").strip().lower()
    now = _now_iso()
    playbook: Dict[str, Any] = {
        "slug": safe,
        "name": str(data.get("name") or existing.get("name") or safe),
        "platform": platform,
        "description": str(data.get("description") or existing.get("description") or ""),
        "variables": data.get("variables") if isinstance(data.get("variables"), list) else _extract_variables_from_steps(steps),
        "steps": steps,
        "created_at": existing.get("created_at") or data.get("created_at") or now,
        "updated_at": now,
    }
    if data.get("source") or existing.get("source"):
        playbook["source"] = data.get("source") or existing.get("source")

    path.write_text(json.dumps(playbook, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "slug": safe,
        "playbook": playbook,
        "path": str(path),
    }


def delete_playbook(slug: str) -> Dict[str, Any]:
    """Delete a saved playbook by slug."""
    safe = _safe_slug(slug)
    path = PLAYBOOKS_DIR / f"{safe}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Playbook '{safe}' not found")
    path.unlink()
    return {
        "ok": True,
        "deleted": safe,
    }


# ---------------------------------------------------------------------------
# 5. Parameterized Playbook Replay Engine
# ---------------------------------------------------------------------------

def _substitute_vars(text: Any, vars_dict: Dict[str, Any]) -> Any:
    if not isinstance(text, str):
        return text

    def _repl(match: re.Match[str]) -> str:
        key = match.group(1)
        val = vars_dict.get(key)
        return "" if val is None else str(val)

    return TEMPLATE_VAR_RE.sub(_repl, text)


def _resolve_locator(page: Any, step: Dict[str, Any], timeout_ms: int) -> Tuple[Any, str]:
    """Try primary selector and any fallback selectors until one appears."""
    selectors: List[str] = []
    if step.get("selector"):
        selectors.append(str(step["selector"]))
    if isinstance(step.get("selectors"), list):
        for s in step["selectors"]:
            if s and str(s) not in selectors:
                selectors.append(str(s))
    if not selectors:
        raise ValueError("Step is missing 'selector'")

    per_sel_timeout = max(1500, timeout_ms // max(1, len(selectors)))
    last_err: Optional[Exception] = None
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            loc.wait_for(state="attached", timeout=per_sel_timeout)
            return loc, sel
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"Selector not found ({', '.join(selectors)}): {last_err}")


def _trim_run_history() -> None:
    with _STATE_LOCK:
        if len(_RUNS) > _MAX_RUN_HISTORY:
            overflow = len(_RUNS) - _MAX_RUN_HISTORY
            for old_key in list(_RUNS.keys())[:overflow]:
                _RUNS.pop(old_key, None)


def start_replay(
    slug: str,
    vars_dict: Optional[Dict[str, Any]] = None,
    headless: bool = True,
) -> Dict[str, Any]:
    """Execute a saved playbook asynchronously with {{variable}} substitution and screenshot proof."""
    pb_res = get_playbook(slug)
    playbook = pb_res["playbook"]
    plat = str(playbook.get("platform") or "x").strip().lower()
    if plat not in PLATFORMS:
        raise ValueError(f"Unsupported platform '{plat}' in playbook '{slug}'")

    lock = _get_platform_lock(plat)
    if not lock.acquire(blocking=False):
        raise RuntimeError(f"Browser profile for '{plat}' is currently busy with another session.")

    variables = dict(vars_dict or {})
    run_id = f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    screenshot_path = SCREENSHOTS_DIR / f"{run_id}.jpg"
    steps = playbook.get("steps") or []

    run_state: Dict[str, Any] = {
        "run_id": run_id,
        "slug": playbook["slug"],
        "playbook_name": playbook.get("name", playbook["slug"]),
        "platform": plat,
        "headless": bool(headless),
        "status": "running",
        "started_at": _now_iso(),
        "finished_at": None,
        "total_steps": len(steps),
        "completed_steps": 0,
        "current_step": None,
        "vars": {k: (str(v)[:200] if v is not None else "") for k, v in variables.items()},
        "steps_log": [],
        "screenshot_path": None,
        "screenshot_filename": None,
        "error": None,
    }
    with _STATE_LOCK:
        _RUNS[run_id] = run_state
    _trim_run_history()

    def _worker() -> None:
        context = None
        page = None
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                context = _launch_persistent_chrome(p, plat, headless=bool(headless))
                page = context.pages[0] if context.pages else context.new_page()

                for idx, raw_step in enumerate(steps):
                    step_num = idx + 1
                    action = str(raw_step.get("action") or "").strip().lower()
                    optional = bool(raw_step.get("optional", False))
                    timeout_ms = int(raw_step.get("timeout_ms") or (5000 if optional else 15000))
                    label = raw_step.get("label") or raw_step.get("description") or f"{action} step {step_num}"

                    step_entry: Dict[str, Any] = {
                        "step": step_num,
                        "action": action,
                        "label": label,
                        "status": "running",
                        "started_at": _now_iso(),
                    }
                    with _STATE_LOCK:
                        run_state["current_step"] = step_num
                        run_state["steps_log"].append(step_entry)

                    try:
                        # Skip optional step if its template value resolved to empty
                        raw_val = raw_step.get("value")
                        resolved_val = _substitute_vars(raw_val, variables) if raw_val is not None else None
                        if optional and isinstance(raw_val, str) and TEMPLATE_VAR_RE.search(raw_val) and not str(resolved_val or "").strip():
                            step_entry["status"] = "skipped"
                            step_entry["detail"] = "Optional variable empty"
                            step_entry["finished_at"] = _now_iso()
                            with _STATE_LOCK:
                                run_state["completed_steps"] = step_num
                            continue

                        if action == "goto":
                            url = _substitute_vars(raw_step.get("url", ""), variables)
                            if not url:
                                raise ValueError("goto step missing url")
                            page.goto(url, wait_until="domcontentloaded", timeout=max(timeout_ms, 30000))
                            step_entry["detail"] = url

                        elif action == "wait":
                            ms = int(raw_step.get("ms") or raw_step.get("value") or 1000)
                            time.sleep(max(0.05, ms / 1000.0))
                            step_entry["detail"] = f"Waited {ms}ms"

                        elif action == "click":
                            loc, matched_sel = _resolve_locator(page, raw_step, timeout_ms)
                            loc.wait_for(state="visible", timeout=timeout_ms)
                            loc.click(timeout=timeout_ms)
                            step_entry["detail"] = f"Clicked {matched_sel}"

                        elif action == "fill":
                            text = str(resolved_val or "")
                            loc, matched_sel = _resolve_locator(page, raw_step, timeout_ms)
                            loc.wait_for(state="visible", timeout=timeout_ms)
                            loc.click(timeout=timeout_ms)
                            time.sleep(0.15)
                            try:
                                # Standard inputs & many contenteditable elements support fill()
                                if raw_step.get("contenteditable"):
                                    page.keyboard.insert_text(text)
                                else:
                                    loc.fill(text, timeout=timeout_ms)
                            except Exception:
                                # Fallback for complex DraftJS / Lexical editors (X, Instagram, YouTube)
                                loc.click(timeout=timeout_ms)
                                page.keyboard.insert_text(text)
                            step_entry["detail"] = f"Filled {matched_sel} ({len(text)} chars)"

                        elif action == "upload":
                            file_path = str(_substitute_vars(raw_step.get("file_path") or raw_step.get("value") or "", variables)).strip()
                            if not file_path:
                                if optional:
                                    step_entry["status"] = "skipped"
                                    step_entry["detail"] = "No media_path provided"
                                    step_entry["finished_at"] = _now_iso()
                                    with _STATE_LOCK:
                                        run_state["completed_steps"] = step_num
                                    continue
                                raise ValueError("upload step missing media_path")
                            p_file = Path(file_path).expanduser().resolve()
                            if not p_file.is_file():
                                raise FileNotFoundError(f"Media file not found: {p_file}")
                            loc, matched_sel = _resolve_locator(page, raw_step, timeout_ms)
                            loc.set_input_files(str(p_file), timeout=timeout_ms)
                            step_entry["detail"] = f"Uploaded {p_file.name} via {matched_sel}"

                        elif action == "press":
                            key = str(_substitute_vars(raw_step.get("key") or raw_step.get("value") or "Enter", variables))
                            if raw_step.get("selector"):
                                loc, _ = _resolve_locator(page, raw_step, timeout_ms)
                                loc.press(key, timeout=timeout_ms)
                            else:
                                page.keyboard.press(key)
                            step_entry["detail"] = f"Pressed {key}"

                        else:
                            raise ValueError(f"Unknown step action '{action}'")

                        step_entry["status"] = "ok"
                        step_entry["finished_at"] = _now_iso()
                        with _STATE_LOCK:
                            run_state["completed_steps"] = step_num

                        # Brief human-like settle pause between steps
                        delay_ms = int(raw_step.get("delay_ms") or 650)
                        time.sleep(max(0.1, delay_ms / 1000.0))

                    except Exception as step_exc:
                        if optional:
                            step_entry["status"] = "skipped"
                            step_entry["detail"] = f"Optional step skipped: {step_exc}"
                            step_entry["finished_at"] = _now_iso()
                            with _STATE_LOCK:
                                run_state["completed_steps"] = step_num
                            continue
                        step_entry["status"] = "error"
                        step_entry["error"] = str(step_exc)
                        step_entry["finished_at"] = _now_iso()
                        raise

                # Final settle & confirmation screenshot
                time.sleep(1.5)
                try:
                    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(screenshot_path), type="jpeg", quality=82, full_page=False)
                    with _STATE_LOCK:
                        run_state["screenshot_path"] = str(screenshot_path)
                        run_state["screenshot_filename"] = screenshot_path.name
                except Exception:
                    pass

                with _STATE_LOCK:
                    run_state["status"] = "completed"
                    run_state["finished_at"] = _now_iso()

                _touch_profile_last_used(plat)
                try:
                    context.close()
                except Exception:
                    pass

        except Exception as exc:
            # Capture failure screenshot if browser page is still alive
            if page is not None:
                try:
                    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(screenshot_path), type="jpeg", quality=80, full_page=False)
                    with _STATE_LOCK:
                        run_state["screenshot_path"] = str(screenshot_path)
                        run_state["screenshot_filename"] = screenshot_path.name
                except Exception:
                    pass
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            with _STATE_LOCK:
                run_state["status"] = "failed"
                run_state["error"] = str(exc)
                run_state["finished_at"] = _now_iso()
        finally:
            lock.release()

    t = threading.Thread(target=_worker, name=f"zoth-replay-{run_id}", daemon=True)
    t.start()

    return {
        "ok": True,
        "run_id": run_id,
        "slug": playbook["slug"],
        "platform": plat,
        "status": "running",
        "run": dict(run_state),
    }


def get_run_status(run_id: str) -> Dict[str, Any]:
    """Return status, step logs, and screenshot path for a replay run."""
    with _STATE_LOCK:
        run = _RUNS.get(run_id)
        if not run:
            raise KeyError(f"Run '{run_id}' not found")
        payload = json.loads(json.dumps(run))
    return {
        "ok": True,
        "run_id": run_id,
        "run": payload,
    }


def list_runs() -> Dict[str, Any]:
    """Return recent replay runs in reverse chronological order."""
    with _STATE_LOCK:
        items = [json.loads(json.dumps(r)) for r in reversed(list(_RUNS.values()))]
    return {
        "ok": True,
        "count": len(items),
        "runs": items,
    }


# ---------------------------------------------------------------------------
# 6. HTTP API Dispatcher Helper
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


def handle_social_api(
    method: str,
    path: str,
    body: Any = None,
) -> Tuple[int, Dict[str, Any]]:
    """
    Dispatch /api/social/* routes and return (http_status_code, dict_payload).

    Supported routes:
      GET    /api/social/profiles
      POST   /api/social/login
      GET    /api/social/playbooks
      GET    /api/social/playbooks/<slug>
      POST   /api/social/playbooks
      DELETE /api/social/playbooks/<slug>
      POST   /api/social/record/start
      POST   /api/social/record/stop
      GET    /api/social/record/active
      POST   /api/social/playbooks/<slug>/run
      GET    /api/social/runs/<run_id>
      GET    /api/social/runs
    """
    verb = (method or "GET").strip().upper()
    clean_path = (path or "").split("?", 1)[0].rstrip("/")

    try:
        payload = _parse_body(body)
    except Exception as exc:
        return 400, {"ok": False, "error": f"Invalid JSON body: {exc}"}

    try:
        # Profiles
        if verb == "GET" and clean_path == "/api/social/profiles":
            return 200, get_profiles_status()

        # Interactive Login
        if verb == "POST" and clean_path == "/api/social/login":
            platform = payload.get("platform", "")
            return 200, open_login_browser(platform)

        # Recording controls
        if verb == "POST" and clean_path == "/api/social/record/start":
            return 200, start_recording(
                platform=payload.get("platform", "x"),
                name=payload.get("name", ""),
                start_url=payload.get("start_url"),
            )

        if verb == "POST" and clean_path == "/api/social/record/stop":
            return 200, stop_recording(session_id=payload.get("session_id") or payload.get("recording_id"))

        if verb == "GET" and clean_path == "/api/social/record/active":
            return 200, get_active_recording()

        # Playbooks collection
        if verb == "GET" and clean_path == "/api/social/playbooks":
            return 200, list_playbooks()

        if verb == "POST" and clean_path == "/api/social/playbooks":
            pb_data = payload.get("playbook") if isinstance(payload.get("playbook"), dict) else payload
            slug = payload.get("slug") or pb_data.get("slug") or pb_data.get("name")
            return 200, save_playbook(slug, pb_data)

        # Playbook run: POST /api/social/playbooks/<slug>/run
        m_run = re.fullmatch(r"/api/social/playbooks/([^/]+)/run", clean_path)
        if verb == "POST" and m_run:
            slug = urllib.parse.unquote(m_run.group(1))
            vars_dict = payload.get("vars")
            if not isinstance(vars_dict, dict):
                vars_dict = payload.get("variables")
            if not isinstance(vars_dict, dict):
                # Allow flat payload fields as variables
                vars_dict = {
                    k: v for k, v in payload.items()
                    if k not in ("headless", "vars", "variables")
                }
            headless = bool(payload.get("headless", True))
            return 200, start_replay(slug, vars_dict=vars_dict, headless=headless)

        # Playbook item: GET / DELETE /api/social/playbooks/<slug>
        m_pb = re.fullmatch(r"/api/social/playbooks/([^/]+)", clean_path)
        if m_pb:
            slug = urllib.parse.unquote(m_pb.group(1))
            if verb == "GET":
                return 200, get_playbook(slug)
            if verb == "DELETE":
                return 200, delete_playbook(slug)

        # Runs status
        if verb == "GET" and clean_path == "/api/social/runs":
            return 200, list_runs()

        m_run_status = re.fullmatch(r"/api/social/runs/([^/]+)", clean_path)
        if verb == "GET" and m_run_status:
            run_id = urllib.parse.unquote(m_run_status.group(1))
            return 200, get_run_status(run_id)

        return 404, {"ok": False, "error": f"Unknown social API route: {verb} {clean_path}"}

    except FileNotFoundError as exc:
        return 404, {"ok": False, "error": str(exc)}
    except KeyError as exc:
        return 404, {"ok": False, "error": str(exc).strip("'")}
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except RuntimeError as exc:
        return 409, {"ok": False, "error": str(exc)}
    except Exception as exc:
        return 500, {"ok": False, "error": str(exc)}


if __name__ == "__main__":
    print(json.dumps(get_profiles_status(), indent=2))
