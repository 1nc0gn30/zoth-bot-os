#!/usr/bin/env python3
"""
Zoth Bot OS — Dynamic Model Registry
Zero-dependency Python 3 stdlib module that discovers models from:
  - Live `agy models` CLI catalog (all 27+ Antigravity models, cached 5m)
  - AGY local OpenAI-compatible gateway (http://127.0.0.1:18000/v1/models)
  - Hermes (~/.hermes/config.yaml + ~/.hermes/provider_models_cache.json)
  - Local Ollama (http://127.0.0.1:11434/api/tags)
  - Cove Netlify Guide models (backed by AGY / Hermes + Cove knowledge)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HOME = Path.home()
HERMES_DIR = HOME / ".hermes"
HERMES_CONFIG_PATH = HERMES_DIR / "config.yaml"
HERMES_CACHE_PATH = HERMES_DIR / "provider_models_cache.json"

AGY_BIN = os.environ.get("ZOTH_AGY_BIN", "/home/zoth/.local/bin/agy")
AGY_MODELS_URL = os.environ.get("ZOTH_AGY_MODELS_URL", "http://127.0.0.1:18000/v1/models")
OLLAMA_TAGS_URL = os.environ.get("ZOTH_OLLAMA_TAGS_URL", "http://127.0.0.1:11434/api/tags")

_EFFORT_SUFFIX_RE = re.compile(r"-(low|medium|high|xhigh|max)$", re.IGNORECASE)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_AGY_CLI_CACHE_LOCK = threading.Lock()
_AGY_CLI_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_AGY_CLI_CACHE_TTL = 300.0

FALLBACK_AGY_MODELS: list[dict[str, Any]] = [
    {"id": "gemini-4-neon-xhigh", "name": "Gemini 4 Neon (XHigh)", "family": "Gemini 4 Neon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-neon-high", "name": "Gemini 4 Neon (High)", "family": "Gemini 4 Neon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-neon-medium", "name": "Gemini 4 Neon (Medium)", "family": "Gemini 4 Neon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-neon-low", "name": "Gemini 4 Neon (Low)", "family": "Gemini 4 Neon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-carbon-high", "name": "Gemini 4 Carbon (High)", "family": "Gemini 4 Carbon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-carbon-medium", "name": "Gemini 4 Carbon (Medium)", "family": "Gemini 4 Carbon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-carbon-low", "name": "Gemini 4 Carbon (Low)", "family": "Gemini 4 Carbon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-argon-high", "name": "Gemini 4 Argon (High)", "family": "Gemini 4 Argon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-argon-medium", "name": "Gemini 4 Argon (Medium)", "family": "Gemini 4 Argon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-argon-low", "name": "Gemini 4 Argon (Low)", "family": "Gemini 4 Argon", "owned_by": "google-antigravity"},
    {"id": "gemini-4-hydrogen-xhigh", "name": "Gemini 4 Hydrogen (XHigh)", "family": "Gemini 4 Hydrogen", "owned_by": "google-antigravity"},
    {"id": "gemini-4-hydrogen-high", "name": "Gemini 4 Hydrogen (High)", "family": "Gemini 4 Hydrogen", "owned_by": "google-antigravity"},
    {"id": "gemini-4-hydrogen-medium", "name": "Gemini 4 Hydrogen (Medium)", "family": "Gemini 4 Hydrogen", "owned_by": "google-antigravity"},
    {"id": "gemini-4-hydrogen-low", "name": "Gemini 4 Hydrogen (Low)", "family": "Gemini 4 Hydrogen", "owned_by": "google-antigravity"},
    {"id": "gemini-pro-orchestrator-neon", "name": "Orchestrator (Neon)", "family": "AGY Orchestrators", "owned_by": "google-antigravity"},
    {"id": "gemini-pro-orchestrator", "name": "Orchestrator (Carbon)", "family": "AGY Orchestrators", "owned_by": "google-antigravity"},
    {"id": "gemini-pro-orchestrator-argon", "name": "Orchestrator (Argon)", "family": "AGY Orchestrators", "owned_by": "google-antigravity"},
    {"id": "gemini-3.8-flash-high", "name": "Gemini 3.8 Flash (High)", "family": "Gemini 3.8 Flash", "owned_by": "google-antigravity"},
    {"id": "gemini-3.8-flash-medium", "name": "Gemini 3.8 Flash (Medium)", "family": "Gemini 3.8 Flash", "owned_by": "google-antigravity"},
    {"id": "gemini-3.8-flash-low", "name": "Gemini 3.8 Flash (Low)", "family": "Gemini 3.8 Flash", "owned_by": "google-antigravity"},
    {"id": "claude-opus-5-5-high", "name": "Claude Opus 5.5 (High)", "family": "Claude 5.5", "owned_by": "anthropic-antigravity"},
    {"id": "claude-opus-5-5-medium", "name": "Claude Opus 5.5 (Medium)", "family": "Claude 5.5", "owned_by": "anthropic-antigravity"},
    {"id": "claude-opus-5-5-low", "name": "Claude Opus 5.5 (Low)", "family": "Claude 5.5", "owned_by": "anthropic-antigravity"},
    {"id": "claude-sonnet-5-5-high", "name": "Claude Sonnet 5.5 (High)", "family": "Claude 5.5", "owned_by": "anthropic-antigravity"},
    {"id": "claude-sonnet-5-5-medium", "name": "Claude Sonnet 5.5 (Medium)", "family": "Claude 5.5", "owned_by": "anthropic-antigravity"},
    {"id": "claude-sonnet-5-5-low", "name": "Claude Sonnet 5.5 (Low)", "family": "Claude 5.5", "owned_by": "anthropic-antigravity"},
    {"id": "gpt-oss-120b-medium", "name": "GPT-OSS 120B (Medium)", "family": "Open & Specialist", "owned_by": "antigravity"},
]

DEFAULT_NOUS_MODELS: list[str] = [
    "Hermes-4-70B",
    "Hermes-4-405B",
    "DeepHermes-3-Mistral-24B-Preview",
]


def _http_get_json(url: str, timeout: float = 1.5) -> Any | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "zoth-bot-os/1.6"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return None


def _humanize_model_name(model_id: str) -> str:
    if not model_id:
        return ""
    clean = model_id.replace("_", " ").replace("-", " ")
    return " ".join(
        part.upper() if part.lower() in {"gpt", "oss", "agi", "agy"} else part.capitalize()
        for part in clean.split()
    )


def _classify_agy_family(model_id: str) -> str:
    low = (model_id or "").lower()
    if "orchestrator" in low:
        return "AGY Orchestrators"
    if "gemini-4-neon" in low:
        return "Gemini 4 Neon"
    if "gemini-4-carbon" in low:
        return "Gemini 4 Carbon"
    if "gemini-4-argon" in low:
        return "Gemini 4 Argon"
    if "gemini-4-hydrogen" in low:
        return "Gemini 4 Hydrogen"
    if "gemini-3.8" in low or "flash" in low:
        return "Gemini 3.8 Flash"
    if "claude-opus" in low:
        return "Claude Opus"
    if "claude-sonnet" in low:
        return "Claude Sonnet"
    if "claude" in low:
        return "Claude"
    if "gemini" in low:
        return "Gemini"
    return "Open & Specialist"


def _decorate_agy_model(mid: str, name: str = "", owned_by: str = "") -> dict[str, Any]:
    m = _EFFORT_SUFFIX_RE.search(mid)
    built_in_effort = m.group(1).lower() if m else ""
    base_id = mid[: m.start()] if m else mid
    family = _classify_agy_family(mid)
    owner = owned_by or ("anthropic-antigravity" if "claude" in mid.lower() else "google-antigravity")
    return {
        "id": mid,
        "name": name or _humanize_model_name(mid),
        "base_id": base_id,
        "family": family,
        "built_in_effort": built_in_effort,
        "has_built_in_effort": bool(built_in_effort),
        "provider": "agy",
        "owned_by": owner,
    }


def _discover_agy_cli_models(force_refresh: bool = False) -> tuple[list[dict[str, Any]], bool]:
    """Run `agy models` (cached 5m) to enumerate the full live Antigravity model catalog."""
    global _AGY_CLI_CACHE
    if os.environ.get("ZOTH_BOT_TEST_MODE", "").strip().lower() in {"1", "true", "yes"}:
        return [_decorate_agy_model(m["id"], m["name"], m["owned_by"]) for m in FALLBACK_AGY_MODELS], True

    now = time.monotonic()
    with _AGY_CLI_CACHE_LOCK:
        if not force_refresh and _AGY_CLI_CACHE is not None and (now - _AGY_CLI_CACHE[0]) < _AGY_CLI_CACHE_TTL:
            return [dict(m) for m in _AGY_CLI_CACHE[1]], True

    binary = AGY_BIN if Path(AGY_BIN).exists() else (shutil.which("agy") or "")
    if not binary:
        return [], False

    try:
        proc = subprocess.run(
            [binary, "models"],
            capture_output=True,
            text=True,
            timeout=8.0,
            check=False,
            env={**os.environ, "NO_COLOR": "1"},
        )
        if proc.returncode != 0:
            return [], False
        parsed: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw_line in (proc.stdout or "").splitlines():
            # Strip ANSI escapes & carriage-return spinner frames
            clean = _ANSI_RE.sub("", raw_line.split("\r")[-1]).strip()
            if not clean or clean.startswith("Fetching"):
                continue
            parts = re.split(r"\t+|\s{2,}", clean, maxsplit=1)
            mid = parts[0].strip()
            label = parts[1].strip() if len(parts) > 1 else ""
            if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{2,}$", mid):
                continue
            if mid in seen:
                continue
            seen.add(mid)
            parsed.append(_decorate_agy_model(mid, label))
        if parsed:
            with _AGY_CLI_CACHE_LOCK:
                _AGY_CLI_CACHE = (time.monotonic(), parsed)
            return [dict(m) for m in parsed], True
    except Exception:
        pass
    return [], False


def _discover_agy_models(force_refresh: bool = False) -> tuple[list[dict[str, Any]], bool, list[str]]:
    """Return (all_agy_models, agy_online, gateway_model_ids)."""
    gateway_ids: list[str] = []
    gateway_online = False
    payload = _http_get_json(AGY_MODELS_URL, timeout=1.5)
    if isinstance(payload, dict) and isinstance(payload.get("data"), list) and payload["data"]:
        gateway_online = True
        for item in payload["data"]:
            if isinstance(item, dict):
                mid = str(item.get("id") or item.get("name") or "").strip()
                if mid and mid not in gateway_ids:
                    gateway_ids.append(mid)

    cli_models, cli_online = _discover_agy_cli_models(force_refresh=force_refresh)

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in cli_models:
        if m["id"] not in seen:
            seen.add(m["id"])
            merged.append(m)

    for gid in gateway_ids:
        if gid not in seen:
            seen.add(gid)
            merged.append(_decorate_agy_model(gid))

    if not merged:
        merged = [_decorate_agy_model(m["id"], m["name"], m["owned_by"]) for m in FALLBACK_AGY_MODELS]

    if not gateway_ids:
        gateway_ids = [
            "gemini-3.8-flash-high",
            "gemini-3.8-flash-medium",
            "gemini-4-argon-medium",
            "claude-sonnet-5-5-high",
            "claude-opus-5-5-high",
            "gpt-oss-120b-medium",
        ]

    return merged, (cli_online or gateway_online), gateway_ids


def _parse_hermes_config(path: Path) -> dict[str, Any]:
    """Read ~/.hermes/config.yaml using PyYAML if available, else a minimal stdlib fallback."""
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(raw)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    result: dict[str, Any] = {"model": {}, "providers": {}}
    section = ""
    subsection = ""
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0 and stripped.endswith(":"):
            section = stripped[:-1].strip()
            subsection = ""
            continue
        if indent == 2 and ":" in stripped:
            k, _, v = stripped.partition(":")
            k = k.strip()
            v = v.strip().strip("\"'")
            if section == "model" and v:
                result["model"][k] = v
            elif section == "providers":
                if not v:
                    subsection = k
                    result["providers"].setdefault(subsection, {})
        elif indent == 4 and section == "providers" and subsection and ":" in stripped:
            k, _, v = stripped.partition(":")
            result["providers"].setdefault(subsection, {})[k.strip()] = v.strip().strip("\"'")
    return result


def _discover_ollama_models() -> tuple[list[str], bool]:
    payload = _http_get_json(OLLAMA_TAGS_URL, timeout=1.0)
    if isinstance(payload, dict) and isinstance(payload.get("models"), list):
        names: list[str] = []
        seen: set[str] = set()
        for entry in payload["models"]:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or entry.get("model") or "").strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
        return names, True
    return [], False


def _classify_cache_provider(key: str) -> str:
    low = key.lower()
    if low == "copilot" or low.startswith("copilot:"):
        return "copilot"
    if low == "nous" or low.startswith("nous:"):
        return "nous"
    if "11434" in low or "ollama" in low:
        return "ollama"
    if "18000" in low or low == "custom" or low.startswith("custom:"):
        return "custom"
    return re.split(r"[:#]", low, maxsplit=1)[0] or "other"


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        s = str(item).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _discover_hermes_providers(gateway_ids: list[str]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    config = _parse_hermes_config(HERMES_CONFIG_PATH)
    model_cfg = config.get("model") if isinstance(config.get("model"), dict) else {}
    default_model = str(model_cfg.get("default") or "").strip()
    default_provider = str(model_cfg.get("provider") or "custom").strip()

    raw_by_provider: dict[str, list[str]] = {
        "custom": list(gateway_ids),
        "copilot": [],
        "ollama": [],
        "nous": [],
    }

    if HERMES_CACHE_PATH.is_file():
        try:
            cache = json.loads(HERMES_CACHE_PATH.read_text(encoding="utf-8", errors="replace"))
            if isinstance(cache, dict):
                for key, entry in cache.items():
                    if not isinstance(entry, dict):
                        continue
                    models_list = entry.get("models")
                    if not isinstance(models_list, list):
                        continue
                    group = _classify_cache_provider(str(key))
                    raw_by_provider.setdefault(group, [])
                    for m in models_list:
                        if isinstance(m, str) and m.strip():
                            raw_by_provider[group].append(m.strip())
                        elif isinstance(m, dict) and m.get("id"):
                            raw_by_provider[group].append(str(m["id"]).strip())
        except Exception:
            pass

    ollama_live, ollama_online = _discover_ollama_models()
    if ollama_live:
        raw_by_provider["ollama"] = ollama_live + raw_by_provider.get("ollama", [])

    if not raw_by_provider["nous"]:
        raw_by_provider["nous"] = list(DEFAULT_NOUS_MODELS)

    if default_model:
        raw_by_provider.setdefault(default_provider, [])
        if default_model not in raw_by_provider[default_provider]:
            raw_by_provider[default_provider].insert(0, default_model)

    provider_labels = {
        "google-ai-ultra": "Google AI Ultra (Default)",
        "nous": "Nous Portal",
        "copilot": "GitHub Copilot",
        "ollama": "Local Ollama",
        "custom": "AGY Gateway (:18000)",
    }

    providers_structured: dict[str, list[dict[str, Any]]] = {}
    # Order default_provider first so Hermes always picks its configured working provider
    ordered_raw_keys = ([default_provider] if default_provider in raw_by_provider else []) + [
        k for k in raw_by_provider if k != default_provider
    ]
    for prov in ordered_raw_keys:
        ids = raw_by_provider[prov]
        deduped = _dedupe_preserve(ids)
        if not deduped:
            continue
        providers_structured[prov] = [
            {
                "id": mid,
                "name": mid,
                "provider": prov,
                "provider_label": provider_labels.get(prov, prov.replace("-", " ").title()),
            }
            for mid in deduped
        ]

    meta = {
        "default_model": default_model or (gateway_ids[0] if gateway_ids else "gemini-3.8-flash-high"),
        "default_provider": default_provider,
        "ollama_online": ollama_online,
        "ollama_live_count": len(ollama_live),
    }
    return providers_structured, meta


def _build_cove_models(default_agy: str, default_hermes: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "cove:gemini-4-neon-high",
            "name": "Cove Netlify Guide (Gemini 4 Neon High)",
            "base_model": "gemini-4-neon-high",
            "engine": "agy",
            "provider": "cove",
            "description": "Frontier Netlify & Cove architecture assistant via AGY Gemini 4 Neon",
        },
        {
            "id": "cove:claude-sonnet-5-5-high",
            "name": "Cove Netlify Guide (Claude Sonnet 5.5 High)",
            "base_model": "claude-sonnet-5-5-high",
            "engine": "agy",
            "provider": "cove",
            "description": "Deep Netlify architecture & deployment guidance via Claude Sonnet 5.5",
        },
        {
            "id": f"cove:{default_agy}",
            "name": f"Cove Netlify Guide ({default_agy})",
            "base_model": default_agy,
            "engine": "agy",
            "provider": "cove",
            "description": "Fast Netlify & Cove documentation-grounded assistant via AGY",
        },
        {
            "id": f"cove:hermes:{default_hermes}",
            "name": f"Cove Netlify Guide (Hermes / {default_hermes})",
            "base_model": default_hermes,
            "engine": "hermes",
            "provider": "cove",
            "description": "Netlify & Cove guidance via Hermes Agent toolsets",
        },
    ]


def get_models_payload(force_refresh: bool = False) -> dict[str, Any]:
    """Return full unified model catalog for Hermes, AGY (all 27+ models), and Cove."""
    agy_models, agy_online, gateway_ids = _discover_agy_models(force_refresh=force_refresh)
    providers, hermes_meta = _discover_hermes_providers(gateway_ids)

    default_hermes_prov = str(hermes_meta.get("default_provider") or "google-ai-ultra").strip()
    priority = [default_hermes_prov, "google-ai-ultra", "nous", "copilot", "ollama", "custom"]
    ordered_keys: list[str] = []
    for k in priority:
        if k in providers and k not in ordered_keys:
            ordered_keys.append(k)
    for k in providers:
        if k not in ordered_keys:
            ordered_keys.append(k)
    hermes_flat: list[dict[str, Any]] = []
    for prov in ordered_keys:
        hermes_flat.extend(providers[prov])

    # Group AGY models by family for crisp UI optgroups
    agy_by_family: dict[str, list[dict[str, Any]]] = {}
    for m in agy_models:
        fam = str(m.get("family") or "Antigravity (AGY)")
        agy_by_family.setdefault(fam, []).append(m)

    # Prefer gemini-4-neon-high or gemini-3.8-flash-high as default AGY
    agy_ids = {m["id"] for m in agy_models}
    if "gemini-4-neon-high" in agy_ids:
        default_agy = "gemini-4-neon-high"
    elif "gemini-3.8-flash-high" in agy_ids:
        default_agy = "gemini-3.8-flash-high"
    else:
        default_agy = agy_models[0]["id"] if agy_models else "gemini-3.8-flash-high"

    default_hermes = hermes_meta["default_model"] or "gemini-3.8-flash-high"
    cove_models = _build_cove_models("gemini-3.8-flash-high", default_hermes)

    muse_models = [
        {"id": "muse-spark-1.3", "name": "Muse Spark 1.3 (Default)", "provider": "meta", "family": "Meta Muse Code"},
    ]

    return {
        "hermes": hermes_flat,
        "agy": agy_models,
        "muse": muse_models,
        "agy_families": agy_by_family,
        "agy_count": len(agy_models),
        "agy_options": {
            "efforts": ["auto", "low", "medium", "high", "xhigh"],
            "modes": [
                {"id": "", "label": "Default"},
                {"id": "accept-edits", "label": "Accept Edits"},
                {"id": "plan", "label": "Plan Only"},
            ],
        },
        "cove": cove_models,
        "providers": providers,
        "defaults": {
            "hermes": default_hermes,
            "agy": default_agy,
            "muse": "muse-spark-1.3",
            "cove": cove_models[0]["id"] if cove_models else "cove:gemini-4-neon-high",
        },
        "default_hermes": default_hermes,
        "default_hermes_provider": hermes_meta["default_provider"],
        "default_muse": "muse-spark-1.3",
        "default_agy": default_agy,
        "default_cove": cove_models[0]["id"],
        "status": {
            "agy_online": agy_online,
            "agy_model_count": len(agy_models),
            "ollama_online": hermes_meta["ollama_online"],
            "ollama_live_count": hermes_meta["ollama_live_count"],
            "updated_at": time.time(),
        },
    }


if __name__ == "__main__":
    print(json.dumps(get_models_payload(), indent=2))
