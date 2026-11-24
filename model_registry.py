#!/usr/bin/env python3
"""
Zoth Bot OS — Dynamic Model Registry
Zero-dependency Python 3 stdlib module that discovers models from:
  - AGY local OpenAI-compatible gateway (http://127.0.0.1:18000/v1/models)
  - Hermes (~/.hermes/config.yaml + ~/.hermes/provider_models_cache.json)
  - Local Ollama (http://127.0.0.1:11434/api/tags)
  - Cove Netlify Guide models (backed by AGY / Hermes + Cove knowledge)
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HOME = Path.home()
HERMES_DIR = HOME / ".hermes"
HERMES_CONFIG_PATH = HERMES_DIR / "config.yaml"
HERMES_CACHE_PATH = HERMES_DIR / "provider_models_cache.json"

AGY_MODELS_URL = os.environ.get("ZOTH_AGY_MODELS_URL", "http://127.0.0.1:18000/v1/models")
OLLAMA_TAGS_URL = os.environ.get("ZOTH_OLLAMA_TAGS_URL", "http://127.0.0.1:11434/api/tags")

FALLBACK_AGY_MODELS: list[dict[str, Any]] = [
    {"id": "gemini-3.8-flash-high", "name": "Gemini 3.8 Flash (High)", "provider": "agy", "owned_by": "google-antigravity"},
    {"id": "gemini-3.8-flash-medium", "name": "Gemini 3.8 Flash (Medium)", "provider": "agy", "owned_by": "google-antigravity"},
    {"id": "gemini-4-argon-medium", "name": "Gemini 4 Argon (Medium)", "provider": "agy", "owned_by": "google-antigravity"},
    {"id": "claude-sonnet-5-5-high", "name": "Claude Sonnet 5.5 (High)", "provider": "agy", "owned_by": "anthropic-antigravity"},
    {"id": "claude-opus-5-5-high", "name": "Claude Opus 5.5 (High)", "provider": "agy", "owned_by": "anthropic-antigravity"},
    {"id": "gpt-oss-120b-medium", "name": "GPT-OSS 120B (Medium)", "provider": "agy", "owned_by": "antigravity"},
]

DEFAULT_NOUS_MODELS: list[str] = [
    "Hermes-4-70B",
    "Hermes-4-405B",
    "DeepHermes-3-Mistral-24B-Preview",
]


def _http_get_json(url: str, timeout: float = 1.5) -> Any | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "zoth-bot-os/1.0"})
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
    # Keep version numbers and colons tidy
    return " ".join(part.upper() if part.lower() in {"gpt", "oss", "agi", "agy"} else part.capitalize() for part in clean.split())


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

    # Minimal zero-dependency YAML extractor for model.default, model.provider, and providers.*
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


def _discover_agy_models() -> tuple[list[dict[str, Any]], bool]:
    payload = _http_get_json(AGY_MODELS_URL, timeout=1.5)
    if isinstance(payload, dict) and isinstance(payload.get("data"), list) and payload["data"]:
        models: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in payload["data"]:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or item.get("name") or "").strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            models.append({
                "id": mid,
                "name": str(item.get("name") or _humanize_model_name(mid)),
                "provider": "agy",
                "owned_by": str(item.get("owned_by") or "antigravity"),
            })
        if models:
            return models, True
    return [dict(m) for m in FALLBACK_AGY_MODELS], False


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
    # Generic provider name before colon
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


def _discover_hermes_providers(agy_models: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    config = _parse_hermes_config(HERMES_CONFIG_PATH)
    model_cfg = config.get("model") if isinstance(config.get("model"), dict) else {}
    default_model = str(model_cfg.get("default") or "").strip()
    default_provider = str(model_cfg.get("provider") or "custom").strip()

    raw_by_provider: dict[str, list[str]] = {
        "custom": [],
        "copilot": [],
        "ollama": [],
        "nous": [],
    }

    # Seed custom (AGY) with live AGY models
    for m in agy_models:
        raw_by_provider["custom"].append(m["id"])

    # Read ~/.hermes/provider_models_cache.json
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

    # Live local Ollama models (1s timeout)
    ollama_live, ollama_online = _discover_ollama_models()
    if ollama_live:
        # Put live models first, followed by cached ollama models
        raw_by_provider["ollama"] = ollama_live + raw_by_provider.get("ollama", [])

    # Ensure Nous Portal has baseline models if configured anywhere in Hermes config
    if not raw_by_provider["nous"]:
        raw_by_provider["nous"] = list(DEFAULT_NOUS_MODELS)

    # Ensure configured default model is present in its provider group
    if default_model:
        raw_by_provider.setdefault(default_provider, [])
        if default_model not in raw_by_provider[default_provider]:
            raw_by_provider[default_provider].insert(0, default_model)

    provider_labels = {
        "custom": "AGY Gateway (Custom)",
        "copilot": "GitHub Copilot",
        "ollama": "Local Ollama",
        "nous": "Nous Portal",
    }

    providers_structured: dict[str, list[dict[str, Any]]] = {}
    for prov, ids in raw_by_provider.items():
        deduped = _dedupe_preserve(ids)
        if not deduped:
            continue
        providers_structured[prov] = [
            {
                "id": mid,
                "name": mid,
                "provider": prov,
                "provider_label": provider_labels.get(prov, prov.title()),
            }
            for mid in deduped
        ]

    meta = {
        "default_model": default_model or (agy_models[0]["id"] if agy_models else "gemini-3.8-flash-high"),
        "default_provider": default_provider,
        "ollama_online": ollama_online,
        "ollama_live_count": len(ollama_live),
    }
    return providers_structured, meta


def _build_cove_models(default_agy: str, default_hermes: str) -> list[dict[str, Any]]:
    return [
        {
            "id": f"cove:{default_agy}",
            "name": f"Cove Netlify Guide ({default_agy})",
            "base_model": default_agy,
            "engine": "agy",
            "provider": "cove",
            "description": "Netlify & Cove documentation-grounded assistant via AGY",
        },
        {
            "id": "cove:claude-sonnet-5-5-high",
            "name": "Cove Netlify Guide (Claude Sonnet 5.5)",
            "base_model": "claude-sonnet-5-5-high",
            "engine": "agy",
            "provider": "cove",
            "description": "Deep Netlify architecture & deployment guidance via Claude Sonnet 5.5",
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


def get_models_payload() -> dict[str, Any]:
    """Return full unified model catalog for Hermes, AGY, and Cove."""
    agy_models, agy_online = _discover_agy_models()
    providers, hermes_meta = _discover_hermes_providers(agy_models)

    # Flatten Hermes list in priority order: custom (AGY), nous, copilot, ollama, others
    priority = ["custom", "nous", "copilot", "ollama"]
    ordered_keys = [k for k in priority if k in providers] + [k for k in providers if k not in priority]
    hermes_flat: list[dict[str, Any]] = []
    for prov in ordered_keys:
        hermes_flat.extend(providers[prov])

    default_agy = agy_models[0]["id"] if agy_models else "gemini-3.8-flash-high"
    default_hermes = hermes_meta["default_model"] or default_agy
    cove_models = _build_cove_models(default_agy, default_hermes)

    return {
        "hermes": hermes_flat,
        "agy": agy_models,
        "cove": cove_models,
        "providers": providers,
        "default_hermes": default_hermes,
        "default_hermes_provider": hermes_meta["default_provider"],
        "default_agy": default_agy,
        "default_cove": cove_models[0]["id"],
        "status": {
            "agy_online": agy_online,
            "ollama_online": hermes_meta["ollama_online"],
            "ollama_live_count": hermes_meta["ollama_live_count"],
            "updated_at": time.time(),
        },
    }


if __name__ == "__main__":
    print(json.dumps(get_models_payload(), indent=2))
