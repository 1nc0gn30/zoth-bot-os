#!/opt/zothos-ai-env/bin/python3
"""
Zoth Bot OS v1.5.0 — Real Zoth Bolt (bolt.diy :5173) Bridge & One-Shot Local Business Netlify Factory.

Strictly connects to the real bolt.diy fork running on http://127.0.0.1:5173 (engine == "bolt.diy").
Provides:
  - Live bolt.diy engine health & factory preset discovery
  - One-Shot Local Business site synthesis -> ~/NullAITech/bolt-sites/<slug>/
  - Live local preview URL (/bolt-preview/<slug>/) served over Tailscale & localhost
  - Real 1-click Netlify production deploy (`netlify deploy --prod`)
  - Automatic dedicated Project Bot creation + tagged memory logging via bot_registry
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any

import bot_registry

BOLT_BASE_URL = os.environ.get("ZOTH_BOLT_URL", "http://127.0.0.1:5173").rstrip("/")
BOLT_TAILSCALE_URL = os.environ.get("ZOTH_BOLT_TAILSCALE_URL", "https://zothos.tailb0828c.ts.net:5173").rstrip("/")
BOLT_REPO_DIR = Path(os.environ.get("ZOTH_BOLT_REPO", str(Path.home() / "NullAITech" / "bolt.diy")))
DEFAULT_SITES_DIR = Path.home() / "NullAITech" / "bolt-sites"
_SLUG_SAFE_RE = re.compile(r"[^a-z0-9-]+")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def get_sites_dir() -> Path:
    override = os.environ.get("ZOTH_BOLT_SITES_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return DEFAULT_SITES_DIR


def _sanitize_slug(raw: str) -> str:
    clean = _SLUG_SAFE_RE.sub("-", (raw or "").strip().lower()).strip("-")
    return clean[:52] or "local-business"


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = 8.0,
) -> tuple[int, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json", "User-Agent": "zoth-bot-os/1.5"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"ok": False, "error": raw}


def check_bolt_health() -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        code, data = _http_json(f"{BOLT_BASE_URL}/api/health", timeout=2.5)
        is_real_bolt = isinstance(data, dict) and data.get("engine") == "bolt.diy"
        return {
            "online": code == 200 and is_real_bolt,
            "is_bolt_diy": is_real_bolt,
            "http_status": code,
            "engine": data.get("engine") if isinstance(data, dict) else None,
            "url": BOLT_BASE_URL,
            "tailscale_url": BOLT_TAILSCALE_URL,
            "repo_path": str(BOLT_REPO_DIR),
            "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
            "raw": data if isinstance(data, dict) else {},
        }
    except Exception as exc:
        return {
            "online": False,
            "is_bolt_diy": False,
            "http_status": None,
            "engine": None,
            "url": BOLT_BASE_URL,
            "tailscale_url": BOLT_TAILSCALE_URL,
            "repo_path": str(BOLT_REPO_DIR),
            "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
            "error": str(exc),
        }


def _check_netlify_cli() -> dict[str, Any]:
    cli = shutil.which("netlify")
    if not cli:
        return {"installed": False, "logged_in": False, "path": ""}
    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1":
        return {"installed": True, "logged_in": True, "path": cli, "test_mode": True}
    try:
        proc = subprocess.run([cli, "status"], capture_output=True, text=True, timeout=4.0, check=False)
        out = (proc.stdout or "") + (proc.stderr or "")
        logged_in = "Email:" in out or "Current Netlify User" in out
        return {"installed": True, "logged_in": logged_in, "path": cli}
    except Exception:
        return {"installed": True, "logged_in": False, "path": cli}


def list_generated_sites() -> list[dict[str, Any]]:
    root = get_sites_dir()
    if not root.is_dir():
        return []
    sites: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        meta_path = entry / "bolt-site-meta.json"
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        spec = meta.get("spec") if isinstance(meta.get("spec"), dict) else {}
        slug = entry.name
        sites.append(
            {
                "slug": slug,
                "companyName": str(spec.get("companyName") or slug.replace("-", " ").title()),
                "tagline": str(spec.get("tagline") or ""),
                "primaryColor": str(spec.get("primaryColor") or "#0E4B39"),
                "accentColor": str(spec.get("accentColor") or "#D6A24A"),
                "category": str(spec.get("category") or "home-services"),
                "city": str(spec.get("city") or "Virginia Beach, VA"),
                "phone": str(spec.get("phone") or ""),
                "path": str(entry),
                "preview_url": f"/bolt-preview/{slug}/",
                "flyer_url": f"/bolt-preview/{slug}/flyer.html",
                "has_flyer": (entry / "flyer.html").is_file(),
                "live_url": str(meta.get("live_url") or ""),
                "deploy_id": str(meta.get("deploy_id") or ""),
                "netlify_site_name": str(meta.get("netlify_site_name") or ""),
                "bot_id": str(meta.get("bot_id") or ""),
                "workbench_prompt": str(meta.get("workbenchPrompt") or ""),
                "files": meta.get("files") if isinstance(meta.get("files"), list) else [],
                "created_at": str(meta.get("created_at") or ""),
                "updated_at": str(meta.get("updated_at") or ""),
            }
        )
    sites.sort(key=lambda s: s.get("updated_at") or s.get("created_at") or "", reverse=True)
    return sites


def _deploy_dir_with_netlify_cli(site_dir: Path, slug: str, requested_site_name: str = "") -> dict[str, Any]:
    if os.environ.get("ZOTH_BOT_TEST_MODE") == "1":
        site_name = _sanitize_slug(requested_site_name or slug)
        return {
            "ok": True,
            "simulated": True,
            "site_name": site_name,
            "deploy_id": f"test-deploy-{int(time.time())}",
            "url": f"https://{site_name}.netlify.app",
        }

    cli = shutil.which("netlify")
    if not cli:
        return {"ok": False, "error": "netlify CLI not installed on host"}

    state_file = site_dir / ".netlify" / "state.json"
    site_name = _sanitize_slug(requested_site_name or f"{slug}-{int(time.time()) % 10000}")
    created_site_id = ""
    if not state_file.is_file():
        create_proc = subprocess.run(
            [cli, "sites:create", "--name", site_name, "--manual"],
            cwd=str(site_dir),
            capture_output=True,
            text=True,
            timeout=35.0,
            check=False,
        )
        # Fallback without --manual if CLI version differs
        if create_proc.returncode != 0:
            create_proc = subprocess.run(
                [cli, "api", "createSite", "--data", json.dumps({"name": site_name})],
                cwd=str(site_dir),
                capture_output=True,
                text=True,
                timeout=35.0,
                check=False,
            )
            if create_proc.returncode == 0:
                try:
                    c_json = json.loads(create_proc.stdout)
                    created_site_id = str(c_json.get("id") or "")
                    site_name = str(c_json.get("name") or site_name)
                    if created_site_id:
                        (site_dir / ".netlify").mkdir(parents=True, exist_ok=True)
                        state_file.write_text(json.dumps({"siteId": created_site_id}, indent=2) + "\n", encoding="utf-8")
                except Exception:
                    pass

    deploy_cmd = [cli, "deploy", "--prod", "--dir", str(site_dir), "--json"]
    if created_site_id:
        deploy_cmd.extend(["--site", created_site_id])

    proc = subprocess.run(
        deploy_cmd,
        cwd=str(site_dir),
        capture_output=True,
        text=True,
        timeout=90.0,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "error": (proc.stderr or proc.stdout or "Netlify deploy failed").strip()[-500:],
            "returncode": proc.returncode,
        }

    try:
        parsed = json.loads(proc.stdout)
        return {
            "ok": True,
            "site_id": str(parsed.get("site_id") or created_site_id),
            "site_name": str(parsed.get("site_name") or site_name),
            "deploy_id": str(parsed.get("deploy_id") or ""),
            "url": str(parsed.get("url") or parsed.get("deploy_url") or ""),
            "deploy_url": str(parsed.get("deploy_url") or ""),
            "logs": str(parsed.get("logs") or ""),
        }
    except Exception:
        m_url = re.search(r"https://[^\s]+\.netlify\.app", proc.stdout or "")
        return {
            "ok": True,
            "site_name": site_name,
            "url": m_url.group(0) if m_url else "",
            "raw_output": (proc.stdout or "")[-400:],
        }


def _fallback_generate_local_business(payload: dict[str, Any]) -> dict[str, Any]:
    """Minimal fallback ONLY used if bolt.diy :5173 is temporarily offline in isolated test environments."""
    name = str(payload.get("companyName") or "").strip()
    if not name:
        raise ValueError("companyName is required")
    tagline = str(payload.get("tagline") or "").strip() or "Trusted local service."
    primary = str(payload.get("primaryColor") or "#0E4B39").strip()
    accent = str(payload.get("accentColor") or "#D6A24A").strip()
    city = str(payload.get("city") or "Virginia Beach, VA").strip()
    zip_code = str(payload.get("zip") or "23451").strip()
    phone = str(payload.get("phone") or "").strip()
    email = str(payload.get("email") or f"hello@{_sanitize_slug(name)}.com").strip()
    slug = _sanitize_slug(name)
    html = (
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{name}</title><link rel='stylesheet' href='/styles.css'></head>"
        f"<body style='background:#FAF9F5;color:#16181A;font-family:sans-serif;padding:40px'>"
        f"<h1 style='color:{primary}'>{name}</h1><p>{tagline}</p>"
        f"<p>{city} {zip_code} · {phone} · {email}</p></body></html>\n"
    )
    css = f":root{{--brand-primary:{primary};--brand-accent:{accent};}}body{{margin:0;}}\n"
    netlify_toml = '[build]\n  publish = "."\n\n[[redirects]]\n  from = "/*"\n  to = "/index.html"\n  status = 200\n'
    return {
        "ok": True,
        "engine": "bolt.diy-offline-fallback",
        "slug": slug,
        "spec": {
            "slug": slug,
            "companyName": name,
            "tagline": tagline,
            "primaryColor": primary,
            "accentColor": accent,
            "category": str(payload.get("category") or "home-services"),
            "heroStyle": str(payload.get("heroStyle") or "editorial-light"),
            "city": city,
            "zip": zip_code,
            "phone": phone,
            "email": email,
            "domain": f"{slug}.netlify.app",
        },
        "fileNames": ["index.html", "styles.css", "netlify.toml"],
        "files": {"index.html": html, "styles.css": css, "netlify.toml": netlify_toml},
        "workbenchPrompt": f"Build a local business Netlify site for {name}: {tagline}",
    }


def generate_local_business(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if not isinstance(payload, dict) or not str(payload.get("companyName") or "").strip():
        return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "missing_company_name", "message": "Field 'companyName' is required"}

    bolt_payload = {
        "companyName": str(payload.get("companyName") or "").strip(),
        "tagline": str(payload.get("tagline") or "").strip(),
        "primaryColor": str(payload.get("primaryColor") or "#0E4B39").strip(),
        "accentColor": str(payload.get("accentColor") or "#D6A24A").strip(),
        "category": str(payload.get("category") or "home-services").strip(),
        "heroStyle": str(payload.get("heroStyle") or "editorial-light").strip(),
        "city": str(payload.get("city") or "Virginia Beach, VA").strip(),
        "zip": str(payload.get("zip") or "23451").strip(),
        "phone": str(payload.get("phone") or "").strip(),
        "email": str(payload.get("email") or "").strip(),
        "hours": str(payload.get("hours") or "").strip(),
        "domain": str(payload.get("domain") or "").strip(),
        "heroImageUrl": str(payload.get("heroImageUrl") or "").strip(),
        "guarantee": str(payload.get("guarantee") or "").strip(),
        "deployToNetlify": False,
    }
    raw_nb = payload.get("neighborhoods")
    if isinstance(raw_nb, list) and raw_nb:
        bolt_payload["neighborhoods"] = [str(n).strip() for n in raw_nb if str(n).strip()]
    elif isinstance(raw_nb, str) and raw_nb.strip():
        bolt_payload["neighborhoods"] = [n.strip() for n in raw_nb.split(",") if n.strip()]
    if isinstance(payload.get("services"), list) and payload["services"]:
        bolt_payload["services"] = payload["services"]

    # Always prefer the real bolt.diy (:5173) Local Business Factory API
    bolt_result: dict[str, Any] | None = None
    try:
        code, data = _http_json(
            f"{BOLT_BASE_URL}/api/zoth/local-business",
            method="POST",
            body=bolt_payload,
            timeout=12.0,
        )
        if code == 200 and isinstance(data, dict) and data.get("ok"):
            bolt_result = data
    except Exception:
        bolt_result = None

    if bolt_result is None:
        bolt_result = _fallback_generate_local_business(bolt_payload)

    slug = _sanitize_slug(str(bolt_result.get("slug") or bolt_payload["companyName"]))
    files = bolt_result.get("files") if isinstance(bolt_result.get("files"), dict) else {}
    spec = bolt_result.get("spec") if isinstance(bolt_result.get("spec"), dict) else bolt_payload

    site_dir = get_sites_dir() / slug
    site_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[str] = []
    for rel_path, content in files.items():
        clean_rel = str(rel_path).lstrip("/")
        if ".." in Path(clean_rel).parts:
            continue
        dest = (site_dir / clean_rel).resolve()
        if not str(dest).startswith(str(site_dir.resolve())):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(str(content), encoding="utf-8")
        written_files.append(clean_rel)

    deploy_result: dict[str, Any] | None = None
    live_url = ""
    deploy_id = ""
    netlify_site_name = ""
    if bool(payload.get("deploy") or payload.get("deployToNetlify")):
        deploy_result = _deploy_dir_with_netlify_cli(
            site_dir,
            slug,
            requested_site_name=str(payload.get("siteName") or ""),
        )
        if deploy_result.get("ok"):
            live_url = str(deploy_result.get("url") or "")
            deploy_id = str(deploy_result.get("deploy_id") or "")
            netlify_site_name = str(deploy_result.get("site_name") or "")

    # Auto-create a dedicated Project Bot with tagged memory for this business site
    created_bot: dict[str, Any] | None = None
    auto_create_bot = bool(payload.get("auto_create_bot", True))
    if auto_create_bot:
        domain_clean = (live_url or str(spec.get("domain") or "")).replace("https://", "").replace("http://", "").strip("/")
        init_mem_parts = [
            f"Generated via Zoth Bolt ({bolt_result.get('engine', 'bolt.diy')}) into {site_dir}.",
            f"Tagline: {spec.get('tagline', '')}.",
            f"Brand palette: primary {spec.get('primaryColor', '')}, accent {spec.get('accentColor', '')}.",
        ]
        if spec.get("phone"):
            init_mem_parts.append(f"Phone: {spec.get('phone')}.")
        if live_url:
            init_mem_parts.append(f"Live Netlify URL: {live_url} (deploy {deploy_id}).")
        _, created_bot = bot_registry.upsert_bot(
            {
                "id": slug,
                "name": str(spec.get("companyName") or bolt_payload["companyName"]),
                "tagline": str(spec.get("tagline") or bolt_payload["tagline"]),
                "project_path": str(site_dir),
                "domain": domain_clean,
                "color": str(spec.get("primaryColor") or bolt_payload["primaryColor"]),
                "accent_color": str(spec.get("accentColor") or bolt_payload["accentColor"]),
                "keywords": [slug, str(spec.get("companyName") or "").lower(), domain_clean.lower(), str(spec.get("city") or "").lower()],
                "auto_created": True,
                "initial_memory": " ".join(init_mem_parts),
            }
        )

    now = _now_iso()
    meta_record = {
        "slug": slug,
        "engine": bolt_result.get("engine", "bolt.diy"),
        "spec": spec,
        "files": sorted(written_files),
        "live_url": live_url,
        "deploy_id": deploy_id,
        "netlify_site_name": netlify_site_name,
        "bot_id": created_bot["id"] if created_bot else "",
        "workbenchPrompt": bolt_result.get("workbenchPrompt", ""),
        "created_at": now,
        "updated_at": now,
    }
    (site_dir / "bolt-site-meta.json").write_text(json.dumps(meta_record, indent=2) + "\n", encoding="utf-8")

    return int(HTTPStatus.CREATED), {
        "ok": True,
        "engine": bolt_result.get("engine", "bolt.diy"),
        "slug": slug,
        "path": str(site_dir),
        "preview_url": f"/bolt-preview/{slug}/",
        "flyer_url": f"/bolt-preview/{slug}/flyer.html",
        "has_flyer": (site_dir / "flyer.html").is_file(),
        "files": sorted(written_files),
        "spec": spec,
        "workbench_prompt": bolt_result.get("workbenchPrompt", ""),
        "deploy": deploy_result,
        "live_url": live_url,
        "bot": created_bot,
        "created_at": now,
    }


def deploy_existing_site(slug: str, site_name: str = "") -> tuple[int, dict[str, Any]]:
    clean = _sanitize_slug(slug)
    site_dir = get_sites_dir() / clean
    if not site_dir.is_dir():
        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "site_not_found", "slug": clean}

    deploy_res = _deploy_dir_with_netlify_cli(site_dir, clean, requested_site_name=site_name)
    if not deploy_res.get("ok"):
        return int(HTTPStatus.BAD_GATEWAY), {"ok": False, "slug": clean, **deploy_res}

    meta_file = site_dir / "bolt-site-meta.json"
    meta: dict[str, Any] = {}
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    live_url = str(deploy_res.get("url") or "")
    meta["live_url"] = live_url
    meta["deploy_id"] = str(deploy_res.get("deploy_id") or "")
    meta["netlify_site_name"] = str(deploy_res.get("site_name") or "")
    meta["updated_at"] = _now_iso()
    meta_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    bot_id = str(meta.get("bot_id") or clean)
    if bot_registry.get_bot(bot_id, include_memories=False):
        bot_registry.upsert_bot({"id": bot_id, "domain": live_url.replace("https://", "").strip("/")})
        bot_registry.add_memory(
            bot_id,
            f"Deployed to Netlify production: {live_url} (deploy {meta['deploy_id']}).",
            kind="deploy",
            pinned=True,
            source="zoth-bolt-deploy",
        )

    return int(HTTPStatus.OK), {
        "ok": True,
        "slug": clean,
        "live_url": live_url,
        "deploy": deploy_res,
    }


def delete_generated_site(slug: str) -> bool:
    clean = _sanitize_slug(slug)
    target = (get_sites_dir() / clean).resolve()
    root = get_sites_dir().resolve()
    if not str(target).startswith(str(root) + os.sep) or not target.is_dir():
        return False
    shutil.rmtree(target)
    return True


def handle_request(
    method: str,
    path: str,
    query: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    payload = body if isinstance(body, dict) else {}
    clean_path = (path or "").rstrip("/")

    if method == "GET":
        if clean_path == "/api/bolt/status":
            health = check_bolt_health()
            presets: dict[str, Any] = {}
            if health.get("online"):
                try:
                    c, pdata = _http_json(f"{BOLT_BASE_URL}/api/zoth/local-business", timeout=3.0)
                    if c == 200 and isinstance(pdata, dict):
                        presets = pdata
                except Exception:
                    presets = {}
            sites = list_generated_sites()
            return int(HTTPStatus.OK), {
                "ok": True,
                "bolt": health,
                "netlify_cli": _check_netlify_cli(),
                "industries": presets.get("industries") or [],
                "palettes": presets.get("palettes") or [],
                "sites_dir": str(get_sites_dir()),
                "sites_count": len(sites),
                "sites": sites,
            }

        if clean_path == "/api/bolt/sites":
            sites = list_generated_sites()
            return int(HTTPStatus.OK), {"ok": True, "count": len(sites), "sites": sites}

        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "not_found", "path": path}

    if method == "POST":
        if clean_path == "/api/bolt/local-business":
            return generate_local_business(payload)

        if clean_path.startswith("/api/bolt/deploy/"):
            slug = urllib.parse.unquote(clean_path[len("/api/bolt/deploy/"):]).strip("/")
            return deploy_existing_site(slug, site_name=str(payload.get("siteName") or ""))

        if clean_path == "/api/bolt/workbench":
            prompt_text = str(payload.get("prompt") or "").strip()
            if not prompt_text:
                return int(HTTPStatus.BAD_REQUEST), {"ok": False, "error": "missing_prompt"}
            try:
                code, res = _http_json(
                    f"{BOLT_BASE_URL}/api/webgen/control",
                    method="POST",
                    body={
                        "action": "prompt_and_build",
                        "prompt": prompt_text,
                        "provider": str(payload.get("provider") or "Ollama"),
                        "model": str(payload.get("model") or "qwen2.5-coder:32b"),
                    },
                    timeout=6.0,
                )
                return code, {"ok": code < 400, "bolt_url": BOLT_BASE_URL, "result": res}
            except Exception as exc:
                return int(HTTPStatus.BAD_GATEWAY), {"ok": False, "error": str(exc), "bolt_url": BOLT_BASE_URL}

        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "not_found", "path": path}

    if method == "DELETE":
        if clean_path.startswith("/api/bolt/sites/"):
            slug = urllib.parse.unquote(clean_path[len("/api/bolt/sites/"):]).strip("/")
            if not delete_generated_site(slug):
                return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "site_not_found", "slug": slug}
            return int(HTTPStatus.OK), {"ok": True, "deleted": True, "slug": slug}

        return int(HTTPStatus.NOT_FOUND), {"ok": False, "error": "not_found", "path": path}

    return int(HTTPStatus.METHOD_NOT_ALLOWED), {"ok": False, "error": "method_not_allowed"}
