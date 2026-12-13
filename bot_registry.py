#!/opt/zothos-ai-env/bin/python3
"""
Zoth Bot OS v1.5.0 — Project Bot Registry, Auto-Bot Detection & Bot-Tagged Memory Engine.

Organizes recurring projects, client sites, and repos into dedicated Project Bots.
Each bot maintains:
  - Isolated memory tag (e.g. `bot:coastal-curb`)
  - Local tagged memories (fact, decision, deploy, auto) persisted atomically in data/project_bots.json
  - Optional Chronicle Vault (:8161) continuity recall & context injection per prompt
  - Deterministic project-worthiness analysis so conversations auto-promote into a dedicated Project Bot
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_REGISTRY_FILE = DATA_DIR / "project_bots.json"
WORKSPACE_ROOT = Path(os.environ.get("ZOTH_WORKSPACE_ROOT", str(Path.home() / "NullAITech")))
VAULT_BASE_URL = os.environ.get("ZOTH_VAULT_URL", "http://127.0.0.1:8161").rstrip("/")

_LOCK = threading.RLock()
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_DOMAIN_RE = re.compile(r"\b([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:com|tech|io|app|org|net|dev|ai|pro))\b", re.I)
_REPO_PATH_RE = re.compile(r"(?:~/NullAITech|/home/[^/\s]+/NullAITech)/([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)?)")
_PROJECT_INTENT_WORDS = {
    "website", "site", "netlify", "deploy", "repo", "repository", "project",
    "client", "brand", "schema", "seo", "aeo", "domain", "apk", "android",
    "app", "bolt", "landing", "business", "launch", "bot", "refactor", "upgrade",
}
_NAMED_PROJECT_PATTERNS = (
    re.compile(r"(?:new\s+project|working\s+on|build(?:ing)?\s+(?:a\s+)?(?:site|app|bot)\s+for|dedicated\s+bot\s+for|for\s+company)\s+[\"']?([A-Z][A-Za-z0-9&.'-]*(?:\s+[A-Z0-9][A-Za-z0-9&.'-]*){0,3})[\"']?"),
    re.compile(r"(?:project|client|brand)\s*:\s*[\"']?([A-Za-z0-9][A-Za-z0-9&.'\s-]{2,36})[\"']?", re.I),
)
_STOP_DOMAINS = {"example.com", "domain.com", "schema.org", "github.com", "google.com", "netlify.com", "stripe.com"}

_CURATED_COLOR_CYCLE = [
    ("#0E4B39", "#D6A24A"),
    ("#123A6F", "#E85D3F"),
    ("#2D211B", "#C8643C"),
    ("#182226", "#10B981"),
    ("#251B3A", "#D4AF37"),
    ("#3A1F2B", "#F59E0B"),
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def get_registry_file() -> Path:
    override = os.environ.get("ZOTH_BOT_REGISTRY_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return DEFAULT_REGISTRY_FILE


def slugify(raw: str) -> str:
    cleaned = _SLUG_RE.sub("-", (raw or "").lower().replace("&", " and ")).strip("-")
    return cleaned[:48] or f"project-{uuid.uuid4().hex[:6]}"


def _pick_colors(seed: str) -> tuple[str, str]:
    idx = sum(ord(ch) for ch in seed) % len(_CURATED_COLOR_CYCLE)
    return _CURATED_COLOR_CYCLE[idx]


def _load_unlocked() -> dict[str, Any]:
    path = get_registry_file()
    if not path.is_file():
        return {"version": 1, "auto_bot_enabled": True, "bots": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"version": 1, "auto_bot_enabled": True, "bots": {}}
        bots = data.get("bots")
        if not isinstance(bots, dict):
            bots = {}
        return {
            "version": int(data.get("version") or 1),
            "auto_bot_enabled": bool(data.get("auto_bot_enabled", True)),
            "bots": {str(k): v for k, v in bots.items() if isinstance(v, dict)},
        }
    except Exception:
        return {"version": 1, "auto_bot_enabled": True, "bots": {}}


def _save_unlocked(store: dict[str, Any]) -> None:
    path = get_registry_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "auto_bot_enabled": bool(store.get("auto_bot_enabled", True)),
        "updated_at": _now_iso(),
        "bots": store.get("bots") or {},
    }
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _summarize_bot(bot: dict[str, Any], include_memories: bool = False) -> dict[str, Any]:
    mems = bot.get("memories") if isinstance(bot.get("memories"), list) else []
    pinned_count = sum(1 for m in mems if isinstance(m, dict) and m.get("pinned"))
    out = {
        "id": str(bot.get("id") or ""),
        "name": str(bot.get("name") or "Project Bot"),
        "tagline": str(bot.get("tagline") or ""),
        "project_path": str(bot.get("project_path") or ""),
        "domain": str(bot.get("domain") or ""),
        "memory_tag": str(bot.get("memory_tag") or f"bot:{bot.get('id', 'project')}"),
        "default_engine": str(bot.get("default_engine") or "hermes"),
        "default_model": str(bot.get("default_model") or ""),
        "system_prompt": str(bot.get("system_prompt") or ""),
        "color": str(bot.get("color") or "#0E4B39"),
        "accent_color": str(bot.get("accent_color") or "#D4AF37"),
        "keywords": [str(k) for k in (bot.get("keywords") or []) if str(k).strip()],
        "auto_created": bool(bot.get("auto_created", False)),
        "memory_count": len(mems),
        "pinned_memory_count": pinned_count,
        "created_at": str(bot.get("created_at") or ""),
        "updated_at": str(bot.get("updated_at") or ""),
        "last_used_at": str(bot.get("last_used_at") or ""),
    }
    if include_memories:
        out["memories"] = list(mems)
    return out


def list_bots() -> dict[str, Any]:
    with _LOCK:
        store = _load_unlocked()
        bots = [_summarize_bot(b, include_memories=False) for b in store["bots"].values()]
        auto_enabled = bool(store.get("auto_bot_enabled", True))
    bots.sort(key=lambda b: (b.get("last_used_at") or b.get("updated_at") or ""), reverse=True)
    return {
        "ok": True,
        "auto_bot_enabled": auto_enabled,
        "count": len(bots),
        "bots": bots,
    }


def get_bot(bot_id: str, include_memories: bool = True) -> dict[str, Any] | None:
    key = slugify(bot_id) if bot_id else ""
    if not key:
        return None
    with _LOCK:
        store = _load_unlocked()
        found = store["bots"].get(key) or store["bots"].get((bot_id or "").strip())
        if not found:
            return None
        return _summarize_bot(found, include_memories=include_memories)


def set_auto_bot_enabled(enabled: bool) -> dict[str, Any]:
    with _LOCK:
        store = _load_unlocked()
        store["auto_bot_enabled"] = bool(enabled)
        _save_unlocked(store)
    return {"ok": True, "auto_bot_enabled": bool(enabled)}


def upsert_bot(payload: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ValueError("Bot payload must be a JSON object")
    name = str(payload.get("name") or "").strip()
    raw_id = str(payload.get("id") or "").strip()
    if not name and not raw_id:
        raise ValueError("Field 'name' is required")
    bot_id = slugify(raw_id or name)
    if not name:
        name = bot_id.replace("-", " ").title()

    now = _now_iso()
    primary_default, accent_default = _pick_colors(bot_id)

    with _LOCK:
        store = _load_unlocked()
        existing = store["bots"].get(bot_id)
        created = existing is None

        domain = str(
            payload.get("domain") if "domain" in payload else (existing.get("domain") if existing else "")
        ).strip().replace("https://", "").replace("http://", "").strip("/")
        project_path = str(
            payload.get("project_path")
            if "project_path" in payload
            else (existing.get("project_path") if existing else "")
        ).strip()
        tagline = str(
            payload.get("tagline") if "tagline" in payload else (existing.get("tagline") if existing else "")
        ).strip()
        default_engine = str(
            payload.get("default_engine")
            or (existing.get("default_engine") if existing else "")
            or "hermes"
        ).strip().lower()
        if default_engine not in {"hermes", "agy", "cove"}:
            default_engine = "hermes"
        default_model = str(
            payload.get("default_model")
            if "default_model" in payload
            else (existing.get("default_model") if existing else "")
        ).strip()
        color = str(payload.get("color") or (existing.get("color") if existing else primary_default)).strip()
        accent_color = str(
            payload.get("accent_color") or (existing.get("accent_color") if existing else accent_default)
        ).strip()

        raw_keywords = payload.get("keywords")
        if isinstance(raw_keywords, list):
            keywords = [str(k).strip().lower() for k in raw_keywords if str(k).strip()]
        elif isinstance(raw_keywords, str):
            keywords = [k.strip().lower() for k in raw_keywords.split(",") if k.strip()]
        elif existing and isinstance(existing.get("keywords"), list):
            keywords = list(existing["keywords"])
        else:
            keywords = []
        # Always seed core identity keywords
        for seed_kw in (bot_id, name.lower(), domain.lower() if domain else ""):
            if seed_kw and seed_kw not in keywords:
                keywords.append(seed_kw)

        memory_tag = f"bot:{bot_id}"
        system_prompt = str(
            payload.get("system_prompt")
            if "system_prompt" in payload
            else (existing.get("system_prompt") if existing else "")
        ).strip()
        if not system_prompt:
            parts = [f"You are the dedicated Project Bot for {name} (memory tag: {memory_tag})."]
            if tagline:
                parts.append(f"Project summary: {tagline}.")
            if project_path:
                parts.append(f"Primary workspace path: {project_path}.")
            if domain:
                parts.append(f"Canonical live domain: https://{domain}/.")
            parts.append("Keep decisions, verification proofs, and deliverables scoped cleanly to this project.")
            system_prompt = " ".join(parts)

        memories = list(existing.get("memories") or []) if existing else []
        initial_memory = str(payload.get("initial_memory") or "").strip()
        if initial_memory:
            memories.insert(
                0,
                {
                    "id": f"mem_{uuid.uuid4().hex[:10]}",
                    "tag": memory_tag,
                    "content": initial_memory[:600],
                    "kind": "fact",
                    "pinned": True,
                    "source": "bot_init",
                    "created_at": now,
                },
            )

        record = {
            "id": bot_id,
            "name": name,
            "tagline": tagline,
            "project_path": project_path,
            "domain": domain,
            "memory_tag": memory_tag,
            "default_engine": default_engine,
            "default_model": default_model,
            "system_prompt": system_prompt,
            "color": color,
            "accent_color": accent_color,
            "keywords": keywords[:20],
            "auto_created": bool(payload.get("auto_created", existing.get("auto_created", False) if existing else False)),
            "memories": memories[:200],
            "created_at": str(existing.get("created_at") or now) if existing else now,
            "updated_at": now,
            "last_used_at": str(existing.get("last_used_at") or now) if existing else now,
        }
        store["bots"][bot_id] = record
        _save_unlocked(store)

    return created, _summarize_bot(record, include_memories=True)


def delete_bot(bot_id: str) -> bool:
    key = slugify(bot_id)
    with _LOCK:
        store = _load_unlocked()
        if key not in store["bots"]:
            return False
        del store["bots"][key]
        _save_unlocked(store)
    return True


def add_memory(
    bot_id: str,
    content: str,
    *,
    kind: str = "fact",
    pinned: bool = False,
    source: str = "manual",
) -> dict[str, Any]:
    text = " ".join((content or "").strip().split())
    if not text:
        raise ValueError("Memory content cannot be empty")
    key = slugify(bot_id)
    now = _now_iso()
    clean_kind = kind if kind in {"fact", "decision", "deploy", "task", "auto"} else "fact"

    with _LOCK:
        store = _load_unlocked()
        bot = store["bots"].get(key)
        if not bot:
            raise KeyError(f"Bot not found: {bot_id}")
        tag = str(bot.get("memory_tag") or f"bot:{key}")
        mems = bot.get("memories") if isinstance(bot.get("memories"), list) else []
        # Deduplicate exact recent text
        for existing in mems[:10]:
            if isinstance(existing, dict) and str(existing.get("content") or "").strip().lower() == text.lower():
                existing["updated_at"] = now
                if pinned:
                    existing["pinned"] = True
                _save_unlocked(store)
                return dict(existing)

        entry = {
            "id": f"mem_{uuid.uuid4().hex[:10]}",
            "tag": tag,
            "content": text[:800],
            "kind": clean_kind,
            "pinned": bool(pinned),
            "source": str(source or "manual"),
            "created_at": now,
        }
        mems.insert(0, entry)
        bot["memories"] = mems[:200]
        bot["updated_at"] = now
        bot["last_used_at"] = now
        _save_unlocked(store)

    return entry


def toggle_pin_memory(bot_id: str, mem_id: str) -> dict[str, Any] | None:
    key = slugify(bot_id)
    with _LOCK:
        store = _load_unlocked()
        bot = store["bots"].get(key)
        if not bot:
            return None
        for mem in bot.get("memories") or []:
            if isinstance(mem, dict) and mem.get("id") == mem_id:
                mem["pinned"] = not bool(mem.get("pinned"))
                bot["updated_at"] = _now_iso()
                _save_unlocked(store)
                return dict(mem)
    return None


def delete_memory(bot_id: str, mem_id: str) -> bool:
    key = slugify(bot_id)
    with _LOCK:
        store = _load_unlocked()
        bot = store["bots"].get(key)
        if not bot:
            return False
        mems = bot.get("memories") or []
        kept = [m for m in mems if not (isinstance(m, dict) and m.get("id") == mem_id)]
        if len(kept) == len(mems):
            return False
        bot["memories"] = kept
        bot["updated_at"] = _now_iso()
        _save_unlocked(store)
        return True


def search_memories(bot_id: str, query: str = "", limit: int = 40) -> list[dict[str, Any]]:
    bot = get_bot(bot_id, include_memories=True)
    if not bot:
        return []
    mems = list(bot.get("memories") or [])
    q = (query or "").strip().lower()
    if not q:
        mems.sort(key=lambda m: (0 if m.get("pinned") else 1, -(len(m.get("created_at") or ""))))
        pinned = [m for m in mems if m.get("pinned")]
        unpinned = [m for m in mems if not m.get("pinned")]
        return (pinned + unpinned)[:limit]

    tokens = [t for t in re.split(r"\W+", q) if len(t) >= 2]
    scored: list[tuple[int, dict[str, Any]]] = []
    for m in mems:
        hay = f"{m.get('content', '')} {m.get('kind', '')} {m.get('tag', '')}".lower()
        score = (3 if m.get("pinned") else 0) + (5 if q in hay else 0)
        for tok in tokens:
            if tok in hay:
                score += 2
        if score > 0:
            scored.append((score, m))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [m for _, m in scored[:limit]]


def _query_vault_recall(query: str) -> list[str]:
    if os.environ.get("ZOTH_BOT_TEST_MODE", "").strip().lower() in {"1", "true", "yes"}:
        return []
    clean = (query or "").strip()
    if not clean:
        return []
    try:
        url = f"{VAULT_BASE_URL}/api/continuity/recall?q={urllib.parse.quote(clean)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "zoth-bot-os/1.5"})
        with urllib.request.urlopen(req, timeout=0.9) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        snippets: list[str] = []
        for warn in (data.get("breakage_warnings") or [])[:2]:
            if isinstance(warn, dict):
                w_title = str(warn.get("title") or "").strip()
                w_sev = str(warn.get("severity") or "medium").upper()
                if w_title:
                    snippets.append(f"[{w_sev} LOOP] {w_title}"[:140])
        for item in (data.get("related_memories") or data.get("conversations") or data.get("matches") or [])[:3]:
            if isinstance(item, dict):
                title = str(item.get("title") or item.get("summary") or "").strip()
                if title and len(snippets) < 4:
                    snippets.append(title[:140])
        return snippets
    except Exception:
        return []


def build_prompt_with_bot_context(bot_id: str, user_prompt: str) -> tuple[str, str | None, dict[str, Any]]:
    """Inject bot identity + top bot:<slug> memories + optional Chronicle recall into a prompt."""
    bot = get_bot(bot_id, include_memories=True)
    if not bot:
        return user_prompt, None, {}

    pinned = [m for m in (bot.get("memories") or []) if m.get("pinned")][:5]
    matched = [m for m in search_memories(bot_id, user_prompt, limit=6) if not m.get("pinned")][:4]
    selected = pinned + matched
    if not selected:
        selected = (bot.get("memories") or [])[:4]

    vault_hits = _query_vault_recall(f"{bot['name']} {bot.get('domain', '')}".strip())

    lines = [
        f"[PROJECT BOT CONTEXT · {bot['name']} · tag={bot['memory_tag']}]",
        bot["system_prompt"],
    ]
    if bot.get("project_path"):
        lines.append(f"Workspace: {bot['project_path']}")
    if bot.get("domain"):
        lines.append(f"Live Domain: https://{bot['domain']}/")
    if selected:
        lines.append(f"Tagged Memories ({bot['memory_tag']}):")
        for m in selected:
            pin_mark = "[PIN] " if m.get("pinned") else ""
            lines.append(f"- {pin_mark}({m.get('kind', 'fact')}) {m.get('content', '')}")
    if vault_hits:
        lines.append("Chronicle Vault Related Threads:")
        for hit in vault_hits:
            lines.append(f"- {hit}")
    lines.append("[/PROJECT BOT CONTEXT]")

    cwd = bot.get("project_path") or None
    if cwd and not Path(cwd).expanduser().is_dir():
        cwd = None

    meta = {
        "bot_id": bot["id"],
        "bot_name": bot["name"],
        "memory_tag": bot["memory_tag"],
        "memories_injected": len(selected),
        "vault_hits": len(vault_hits),
        "cwd": cwd,
    }
    return f"{user_prompt}\n\n" + "\n".join(lines), cwd, meta


def sync_bot_to_vault(bot_id: str) -> dict[str, Any]:
    """Export a Project Bot's tagged memories to a structured Markdown engram note for Chronicle Vault."""
    bot = get_bot(bot_id, include_memories=True)
    if not bot:
        raise KeyError(f"Bot not found: {bot_id}")

    notes_dir = get_registry_file().parent / "bot_vault_notes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    note_path = notes_dir / f"{bot['id']}.md"

    lines = [
        f"# {bot['name']} ({bot['memory_tag']})",
        "",
        f"- **Updated**: {_now_iso()}",
        f"- **Engine**: {bot.get('default_engine', 'hermes')}",
    ]
    if bot.get("domain"):
        lines.append(f"- **Domain**: https://{bot['domain']}/")
    if bot.get("project_path"):
        lines.append(f"- **Workspace**: `{bot['project_path']}`")
    if bot.get("tagline"):
        lines.append(f"- **Scope**: {bot['tagline']}")
    lines.extend(["", "## Tagged Memories", ""])
    mems = bot.get("memories") or []
    if not mems:
        lines.append("_No tagged memories recorded yet._")
    else:
        for m in mems:
            pin = "[PIN] " if m.get("pinned") else ""
            lines.append(
                f"- {pin}`{m.get('tag', bot['memory_tag'])}` ({m.get('kind', 'fact')}, {m.get('created_at', '')}): {m.get('content', '')}"
            )
    note_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    vault_synced = False
    vault_msg = "Exported local bot memory engram."
    if os.environ.get("ZOTH_BOT_TEST_MODE", "").strip().lower() not in {"1", "true", "yes"}:
        try:
            url = f"{VAULT_BASE_URL}/api/sync"
            req = urllib.request.Request(
                url,
                data=b"{}",
                headers={"Content-Type": "application/json", "User-Agent": "zoth-bot-os/1.5.1"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                vault_synced = resp.status < 400
                vault_msg = "Exported engram & nudged Chronicle Vault."
        except Exception:
            vault_synced = False
            vault_msg = "Exported engram to disk (Chronicle Vault will index on next cycle)."

    return {
        "ok": True,
        "bot_id": bot["id"],
        "memory_tag": bot["memory_tag"],
        "memory_count": len(mems),
        "note_path": str(note_path),
        "vault_synced": vault_synced,
        "message": vault_msg,
    }


def record_turn_memory(
    bot_id: str,
    user_prompt: str,
    assistant_text: str,
    *,
    engine: str = "hermes",
    model: str = "",
) -> dict[str, Any] | None:
    if not bot_id:
        return None
    clean_q = " ".join((user_prompt or "").strip().split())[:110]
    clean_a = " ".join((assistant_text or "").strip().split())
    urls = re.findall(r"https?://[^\s)\]>\"']+", clean_a)
    summary_tail = clean_a[:170] if clean_a else "Completed run."
    note = f"Q: {clean_q} -> {summary_tail}"
    if urls:
        note += f" [URL: {urls[0]}]"
    try:
        return add_memory(
            bot_id,
            note,
            kind="auto",
            pinned=False,
            source=f"{engine}:{model or 'default'}",
        )
    except Exception:
        return None


def scan_workspace_projects(base_dir: Path | None = None) -> list[dict[str, Any]]:
    root = base_dir or WORKSPACE_ROOT
    candidates: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    existing_ids = {b["id"] for b in list_bots()["bots"]}

    # 1. Generated Bolt local-business sites (~/NullAITech/bolt-sites/*)
    bolt_sites_dir = root / "bolt-sites"
    if bolt_sites_dir.is_dir():
        for site_dir in sorted(bolt_sites_dir.iterdir()):
            if not site_dir.is_dir():
                continue
            meta_file = site_dir / "bolt-site-meta.json"
            meta: dict[str, Any] = {}
            if meta_file.is_file():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            spec = meta.get("spec") if isinstance(meta.get("spec"), dict) else {}
            name = str(spec.get("companyName") or site_dir.name.replace("-", " ").title())
            slug = slugify(site_dir.name)
            if slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            candidates.append(
                {
                    "id": slug,
                    "name": name,
                    "tagline": str(spec.get("tagline") or "Zoth Bolt Local Business Site"),
                    "project_path": str(site_dir),
                    "domain": str(meta.get("live_url") or spec.get("domain") or "").replace("https://", "").strip("/"),
                    "color": str(spec.get("primaryColor") or _pick_colors(slug)[0]),
                    "accent_color": str(spec.get("accentColor") or _pick_colors(slug)[1]),
                    "source": "bolt-site",
                    "already_bot": slug in existing_ids,
                }
            )

    # 2. Priority known active projects + top workspace repos with .git or netlify.toml
    curated_paths = [
        (root / "vb-bin-butler", "Coastal Curb", "coastalcurb.com", "Virginia Beach trash bin valet & driveway scrub", "#0E4B39", "#D6A24A"),
        (root / "hermes-laboratory" / "hatch", "Hatch 23462", "hatchvb.com", "Town Center 23462 verified resident pantry", "#14171F", "#FF541F"),
        (root / "hermes-laboratory" / "hush", "Hush VB", "hushvb.com", "2-hour Virginia Beach organic reserve delivery", "#0A0E0C", "#CBA35C"),
        (root / "bolt.diy", "Zoth Bolt", "", "Sovereign bolt.diy AI web architect & Local Business Factory", "#121621", "#D4AF37"),
        (root / "zoth-studio-v2", "Zoth Studio v2", "zoth.nullai.tech", "NullAI Platform sovereign tool arsenal", "#11141B", "#D4AF37"),
        (root / "netlify-bot", "Cove Netlify Agent", "cove-netlify-bot.netlify.app", "Autonomous Netlify ops & KB agent", "#0C2229", "#10B981"),
        (root / "zoth-bot-os", "Zoth Bot OS", "", "Mobile-first PWA & multi-engine command deck", "#0B0C10", "#D4AF37"),
    ]
    for path, name, domain, tagline, col, acc in curated_paths:
        if not path.is_dir():
            continue
        slug = slugify(name)
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        candidates.append(
            {
                "id": slug,
                "name": name,
                "tagline": tagline,
                "project_path": str(path),
                "domain": domain,
                "color": col,
                "accent_color": acc,
                "source": "workspace",
                "already_bot": slug in existing_ids,
            }
        )

    return candidates


def analyze_for_project_bot(
    prompt: str,
    *,
    messages: list[dict[str, Any]] | None = None,
    active_bot_id: str = "",
) -> dict[str, Any]:
    """
    Determine whether the prompt / conversation belongs to an existing Project Bot
    or warrants auto-creating a dedicated Project Bot with isolated memory tagging.
    """
    text = (prompt or "").strip()
    hist_texts = [
        str(m.get("text") or m.get("content") or "")
        for m in (messages or [])[-8:]
        if isinstance(m, dict)
    ]
    combined = "\n".join([*hist_texts, text])
    lower = combined.lower()

    # 1. Check existing bots for direct match
    all_bots = list_bots()["bots"]
    if active_bot_id:
        active = next((b for b in all_bots if b["id"] == slugify(active_bot_id)), None)
        if active:
            return {
                "ok": True,
                "action": "use_active",
                "should_create": False,
                "score": 100,
                "reasons": [f"Explicitly chatting inside {active['name']} ({active['memory_tag']})"],
                "matched_bot": active,
                "proposed_bot": None,
            }

    best_match: tuple[int, dict[str, Any]] | None = None
    for bot in all_bots:
        m_score = 0
        if bot.get("domain") and bot["domain"].lower() in lower:
            m_score += 70
        if bot.get("project_path") and Path(bot["project_path"]).name.lower() in lower:
            m_score += 55
        if bot["name"].lower() in lower:
            m_score += 60
        for kw in bot.get("keywords") or []:
            if len(kw) >= 4 and kw in lower:
                m_score += 20
        if m_score >= 55 and (best_match is None or m_score > best_match[0]):
            best_match = (m_score, bot)

    if best_match is not None:
        return {
            "ok": True,
            "action": "route_existing",
            "should_create": False,
            "score": min(100, best_match[0]),
            "reasons": [f"Matched existing Project Bot '{best_match[1]['name']}' ({best_match[1]['memory_tag']})"],
            "matched_bot": best_match[1],
            "proposed_bot": None,
        }

    # 2. Score signals for auto-spawning a new dedicated Project Bot
    score = 0
    reasons: list[str] = []
    detected_name = ""
    detected_path = ""
    detected_domain = ""

    # Signal A: Matches a workspace project directory
    workspace_candidates = scan_workspace_projects()
    for cand in workspace_candidates:
        dir_name = Path(cand["project_path"]).name.lower()
        if (cand["domain"] and cand["domain"].lower() in lower) or cand["name"].lower() in lower or dir_name in lower:
            detected_name = cand["name"]
            detected_path = cand["project_path"]
            detected_domain = cand["domain"]
            score += 45
            reasons.append(f"Matched active workspace project '{cand['name']}' ({cand['project_path']})")
            break

    # Signal B: Explicit ~/NullAITech/<repo> mention
    if not detected_path:
        repo_m = _REPO_PATH_RE.search(combined)
        if repo_m:
            rel = repo_m.group(1).strip("/")
            candidate_path = WORKSPACE_ROOT / rel
            detected_path = str(candidate_path)
            detected_name = detected_name or Path(rel).name.replace("-", " ").title()
            score += 40
            reasons.append(f"Referenced workspace path ~/NullAITech/{rel}")

    # Signal C: Distinct domain name mentioned
    if not detected_domain:
        for dom_m in _DOMAIN_RE.finditer(combined):
            dom = dom_m.group(1).lower()
            if dom not in _STOP_DOMAINS:
                detected_domain = dom
                if not detected_name:
                    detected_name = dom.split(".")[0].replace("-", " ").title()
                score += 35
                reasons.append(f"Referenced dedicated domain {dom}")
                break

    # Signal D: Explicit named project / client / company phrase
    if not detected_name:
        for pat in _NAMED_PROJECT_PATTERNS:
            m = pat.search(text) or pat.search(combined)
            if m:
                cand_name = " ".join(m.group(1).strip().split())
                if 2 <= len(cand_name) <= 40:
                    detected_name = cand_name
                    score += 35
                    reasons.append(f"Detected named project/client entity '{cand_name}'")
                    break

    # Signal E: Project-ops intent vocabulary
    words = set(re.findall(r"[a-z0-9-]+", lower))
    intent_hits = sorted(words.intersection(_PROJECT_INTENT_WORDS))
    if intent_hits:
        pts = min(25, 10 + 5 * len(intent_hits))
        score += pts
        reasons.append(f"Project engineering intent ({', '.join(intent_hits[:4])})")

    # Signal F: Multi-turn focus on same entity
    if detected_name and sum(1 for h in hist_texts if detected_name.lower() in h.lower()) >= 1:
        score += 15
        reasons.append(f"Recurring project thread mentioning '{detected_name}'")

    should_create = bool(detected_name and score >= 55)
    proposed = None
    if detected_name:
        slug = slugify(detected_name)
        col, acc = _pick_colors(slug)
        proposed = {
            "id": slug,
            "name": detected_name,
            "tagline": f"Dedicated Project Bot for {detected_name}",
            "project_path": detected_path,
            "domain": detected_domain,
            "memory_tag": f"bot:{slug}",
            "default_engine": "hermes",
            "color": col,
            "accent_color": acc,
            "keywords": [k for k in (slug, detected_name.lower(), detected_domain.lower()) if k],
            "auto_created": True,
        }

    return {
        "ok": True,
        "action": "create_bot" if should_create else "none",
        "should_create": should_create,
        "score": min(100, score),
        "reasons": reasons,
        "matched_bot": None,
        "proposed_bot": proposed,
    }


def handle_request(
    method: str,
    path: str,
    query: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    q = query or {}
    payload = body if isinstance(body, dict) else {}
    clean_path = (path or "").rstrip("/")

    # GET routes
    if method == "GET":
        if clean_path == "/api/bots":
            return int(HTTPStatus.OK), list_bots()

        if clean_path == "/api/bots/scan":
            projects = scan_workspace_projects()
            return int(HTTPStatus.OK), {"ok": True, "count": len(projects), "projects": projects}

        if clean_path.startswith("/api/bots/") and clean_path.endswith("/memories"):
            bot_id = urllib.parse.unquote(clean_path[len("/api/bots/"):-len("/memories")]).strip("/")
            bot = get_bot(bot_id, include_memories=False)
            if not bot:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "bot_not_found", "id": bot_id}
            mems = search_memories(bot_id, str(q.get("q") or ""), limit=int(q.get("limit") or 50))
            return int(HTTPStatus.OK), {
                "ok": True,
                "bot_id": bot["id"],
                "memory_tag": bot["memory_tag"],
                "count": len(mems),
                "memories": mems,
            }

        if clean_path.startswith("/api/bots/"):
            bot_id = urllib.parse.unquote(clean_path[len("/api/bots/"):]).strip("/")
            bot = get_bot(bot_id, include_memories=True)
            if not bot:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "bot_not_found", "id": bot_id}
            return int(HTTPStatus.OK), {"ok": True, "bot": bot}

        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "not_found", "path": path}

    # POST routes
    if method == "POST":
        if clean_path == "/api/bots":
            try:
                created, bot = upsert_bot(payload)
                return (
                    int(HTTPStatus.CREATED if created else HTTPStatus.OK),
                    {"ok": True, "created": created, "bot": bot},
                )
            except ValueError as exc:
                return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "bad_request", "message": str(exc)}

        if clean_path == "/api/bots/settings":
            return int(HTTPStatus.OK), set_auto_bot_enabled(bool(payload.get("auto_bot_enabled", True)))

        if clean_path == "/api/bots/analyze":
            res = analyze_for_project_bot(
                str(payload.get("prompt") or ""),
                messages=payload.get("messages") if isinstance(payload.get("messages"), list) else None,
                active_bot_id=str(payload.get("active_bot_id") or ""),
            )
            return int(HTTPStatus.OK), res

        if clean_path == "/api/bots/auto-create":
            if isinstance(payload.get("bot"), dict):
                created, bot = upsert_bot({**payload["bot"], "auto_created": True})
                return int(HTTPStatus.CREATED if created else HTTPStatus.OK), {
                    "ok": True,
                    "created": created,
                    "action": "created",
                    "bot": bot,
                }
            analysis = analyze_for_project_bot(
                str(payload.get("prompt") or ""),
                messages=payload.get("messages") if isinstance(payload.get("messages"), list) else None,
                active_bot_id=str(payload.get("active_bot_id") or ""),
            )
            if analysis.get("matched_bot"):
                return int(HTTPStatus.OK), {**analysis, "created": False, "bot": analysis["matched_bot"]}
            if analysis.get("should_create") and analysis.get("proposed_bot"):
                proposal = dict(analysis["proposed_bot"])
                proposal["initial_memory"] = (
                    f"Auto-created Project Bot ({'; '.join(analysis.get('reasons') or [])}). "
                    f"Trigger prompt: {str(payload.get('prompt') or '')[:140]}"
                )
                created, bot = upsert_bot(proposal)
                return int(HTTPStatus.CREATED), {
                    **analysis,
                    "created": created,
                    "bot": bot,
                }
            return int(HTTPStatus.OK), {**analysis, "created": False, "bot": None}

        if clean_path.startswith("/api/bots/") and clean_path.endswith("/memories"):
            bot_id = urllib.parse.unquote(clean_path[len("/api/bots/"):-len("/memories")]).strip("/")
            try:
                mem = add_memory(
                    bot_id,
                    str(payload.get("content") or payload.get("text") or ""),
                    kind=str(payload.get("kind") or "fact"),
                    pinned=bool(payload.get("pinned", False)),
                    source=str(payload.get("source") or "manual"),
                )
                return int(HTTPStatus.CREATED), {"ok": True, "memory": mem}
            except KeyError:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "bot_not_found", "id": bot_id}
            except ValueError as exc:
                return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "bad_request", "message": str(exc)}

        if clean_path.startswith("/api/bots/") and clean_path.endswith("/sync-vault"):
            bot_id = urllib.parse.unquote(clean_path[len("/api/bots/"):-len("/sync-vault")]).strip("/")
            try:
                res = sync_bot_to_vault(bot_id)
                return int(HTTPStatus.OK), res
            except KeyError:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "bot_not_found", "id": bot_id}

        if clean_path.startswith("/api/bots/") and "/memories/" in clean_path and clean_path.endswith("/pin"):
            rest = clean_path[len("/api/bots/"):-len("/pin")]
            bot_id, mem_id = rest.split("/memories/", 1)
            mem = toggle_pin_memory(urllib.parse.unquote(bot_id), urllib.parse.unquote(mem_id))
            if not mem:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "memory_not_found"}
            return int(HTTPStatus.OK), {"ok": True, "memory": mem}

        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "not_found", "path": path}

    # DELETE routes
    if method == "DELETE":
        if clean_path.startswith("/api/bots/") and "/memories/" in clean_path:
            rest = clean_path[len("/api/bots/"):]
            bot_id, mem_id = rest.split("/memories/", 1)
            ok = delete_memory(urllib.parse.unquote(bot_id), urllib.parse.unquote(mem_id))
            if not ok:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "memory_not_found"}
            return int(HTTPStatus.OK), {"ok": True, "deleted": True, "memory_id": mem_id}

        if clean_path.startswith("/api/bots/"):
            bot_id = urllib.parse.unquote(clean_path[len("/api/bots/"):]).strip("/")
            ok = delete_bot(bot_id)
            if not ok:
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "bot_not_found", "id": bot_id}
            return int(HTTPStatus.OK), {"ok": True, "deleted": True, "id": bot_id}

        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "not_found", "path": path}

    return int(HTTPStatus.METHOD_NOT_ALLOWED), {"ok": False, "error": "method_not_allowed"}
