<div align="center">

# Zoth Bot OS

Local command deck for Hermes, Antigravity, Meta Muse Code, Live Agent Fleet HUD, Chronicle Vault, Social playbooks, and Netlify Cove on port `8190`.

[![version](https://img.shields.io/badge/version-2.4.0-blue?style=flat-square)](server.py)
[![license](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-yellow?style=flat-square)](server.py)
[![tests](https://img.shields.io/badge/tests-pytest-lightgrey?style=flat-square)](tests/test_bot_os.py)

</div>

| Version | Serve port | Daemon fleet | Test suite |
| --- | --- | --- | --- |
| `2.4.0` (`versionCode 16`) | `127.0.0.1:8190` + Tailscale HTTPS | 11 services + live Konsole Fleet HUD | `tests/test_bot_os.py` (36 pytest) |

## 30-Second Quickstart

```bash
cd ~/NullAITech/zoth-bot-os
python3 server.py --port 8190
# open http://127.0.0.1:8190
```

Tailscale (tailnet-only): `https://zothos.tailb0828c.ts.net:8190`

```bash
tailscale serve --bg --https=8190 http://127.0.0.1:8190
systemctl --user restart zoth-bot-os.service
/opt/zothos-ai-env/bin/pytest -v tests/test_bot_os.py
```

## What It Does (v2.4.0)

1. **01 · Chat (`Hermes` / `AGY` / `Muse` / `Cove`)**: Unified 4-engine command deck with native Meta Muse Code (`muse exec --yolo --json`) streaming, per-engine isolated session IDs, Hermes `google-ai-ultra` default priority, automatic self-healing recovery from stale conversation/provider errors, dynamic model discovery (`/api/models`), Multi-Engine Split Compare Mode, SSE streaming + reconnect recovery, Voice Loop HUD, Sandboxed HTML/SVG Preview, and Synced Thread Manager.
2. **02 · Fleet HUD Mission Control (`fleet_hud.py`, `/api/fleet/*`)**: Real-time KDE Konsole D-Bus mission control across all running AGY, Muse, and Hermes tabs — live terminal viewport inspection, direct prompt dispatch, multi-agent **Fleet Broadcast** (`/api/fleet/broadcast`), **Attention Queue Banner** (auto-flags trust prompts, billing hits, and hardware BOOT/RESET waits), 1-click spawn/resume, live USB serial hardware & ADB telemetry (LAFVIN ESP32-S3, NeoWardrive ESP32-S2, Quest 3S), 9 live companion app probes, and interactive **WD My Passport + Google Drive (`gdrive20tb:`) Browser & Backup Sync** (`/api/fleet/storage/*`).
3. **03 · Project Bots, Tagged Memories & AutoBot Governor (`bot_registry.py`, `/api/autobot/*`)**: Scores conversations for project-worthiness (workspace repos, domains, client/brand focus) to auto-spawn Project Bots, injects `bot:<slug>` pinned/matched memories plus Chronicle Vault continuity into prompts, and tags completed turns back to that bot. Live Zoth AutoBot Governor (`:8192`) card with AGY, Hermes & Meta Muse Code context windows, cross-agent handoffs, mode switching (`Observe` / `Copilot` / `Auto`), `Forge Bot` / `Dismiss` controls, `Scan ~/NullAITech`.
4. **04 · Zoth Bolt (`bolt_bridge.py` -> `bolt.diy` `:5173`)**: Bridge to the `bolt.diy` workbench plus One-Shot Local Business Netlify Site Factory (name, tagline, colors, industry, NAP, services -> 9-file production site with Schema.org `@graph`, live `/bolt-preview/<slug>/`, 1-click Netlify deploy, auto-created Project Bot).
5. **05 · Convos (Chronicle Vault `:8161`)**: Proxy to Chronicle Vault for searching Hermes + AGY transcripts, resolving open continuity items or sending them to Chat via `Ask Agent`, and resuming threads.
6. **06 · Social (Teach-by-Recording Studio)**: Persistent Chrome profiles for Instagram, YouTube, and X; Direct X API dry-run/live publisher; step editor; scheduled post queue.
7. **07 · Cove (Netlify Cove Agent)**: Netlify site inventory, local Cove Knowledge Base full-text search, live site ping, one-click `Ask Cove` context injection into Chat.
8. **08 · System, Telemetry, Logs & Android App (`versionCode 16`)**: 11-service fleet probes (incl. `zoth-autobot` `:8192`), CPU/RAM/NVMe/GPU telemetry with SVG sparklines (`/api/system/telemetry/history`), allowlisted systemd log viewer (`/api/system/logs`, 1-tap `Diagnose in Chat`), 7 Quick Macros, `zoth-comfy` foundry, Signal notify, Tailscale QR, SHA-256 verified OTA self-updater, origin-scoped `ZothNative` guard, and Android APK (`dist/zoth-bot-os-v2.4.0.apk` — Home Screen Widget `Fleet` button & `Ctrl+2` shortcut open Live Fleet HUD directly over Tailnet).

```mermaid
flowchart LR
    UI[PWA / Command Deck :8190] --> CHAT[Chat: Hermes / AGY / Cove]
    CHAT --> MODELS[/api/models]
    CHAT --> JOBS[/api/chat/jobs + SSE stream]
    UI --> BOTS[Project Bots + AutoBot :8192]
    UI --> BOLT[Bolt bridge :5173]
    UI --> CONVOS[Chronicle Vault :8161]
    UI --> SOCIAL[Social Studio + scheduler]
    UI --> COVE[Cove agent]
    UI --> SYS[System status + telemetry + logs]
```

## Phone Install (iOS / Android PWA)

1. Connect your phone to your **Tailscale** tailnet.
2. Open the **System** tab on desktop and scan the QR code, or visit:
   `https://zothos.tailb0828c.ts.net:8190`
3. Install as a standalone app:
   - **iOS (Safari):** Tap **Share** → **Add to Home Screen** → **Add**.
   - **Android (Chrome):** Tap **⋮** → **Install app** / **Add to Home screen**.

## Social Record & Replay Workflow

1. Open the **Social** tab and click **Open Login Browser** for Instagram, YouTube, or X to authenticate once in the persistent profile.
2. Click **● Record New Flow**, perform the posting/upload workflow in the browser window, then enter a playbook name and click **■ Stop & Save**.
3. Select the saved playbook from **Saved Playbooks**, supply `Title`, `Caption`, and optional media upload, then click **▶ Run Playbook** to execute with live step telemetry and a confirmation screenshot.

## CLI & API

| Command / Route | Purpose |
| --- | --- |
| `python3 server.py --port 8190` | Start backend (`--host` default `127.0.0.1`) |
| `systemctl --user status zoth-bot-os.service` | Check systemd user service |
| `systemctl --user restart zoth-bot-os.service` | Restart service |
| `tailscale serve --bg --https=8190 http://127.0.0.1:8190` | Expose over Tailscale HTTPS |
| `zoth-bot-os status` / `version` / `models` | Service state, version, model list |
| `zoth-bot-os threads` / `jobs` | Thread list, chat job list |
| `zoth-bot-os logs zoth-bot-os 80` | Tail service logs |
| `zoth-bot-os telemetry` / `system` | Host telemetry, fleet status |
| `zoth-bot-os rebuild-apk` / `url` | Rebuild APK, print URLs |
| `GET /health` | Liveness (`service`, `version`, `tailscale_url`) |
| `GET /api/models` | `hermes` / `agy` / `cove` lists + defaults |
| `POST /api/chat/run`, `POST /api/chat` | Start run (202 + `stream_url`) |
| `GET /api/chat/stream/<id>` | SSE `chunk` / `done` events |
| `GET /api/chat/jobs` | Job snapshots |
| `GET,POST /api/threads` | Thread sync store |
| `POST /api/uploads` | JSON base64 or multipart upload |
| `GET /api/social/profiles`, `/api/social/playbooks`, `/api/social/runs`, `/api/social/schedule`, `POST /api/social/x-direct` | Social Studio |
| `GET /api/cove/status`, `/api/cove/search`, `/api/cove/docs` | Cove agent |
| `GET /api/system/status`, `/api/system/telemetry`, `/api/system/telemetry/history`, `/api/system/logs`, `POST /api/system/action` | Fleet, telemetry, logs, allowlisted actions |
| `GET /api/comfy/status`, `POST /api/comfy/render` | `zoth-comfy` presets incl. `hero-specimen` |

## Running Tests

```bash
cd ~/NullAITech/zoth-bot-os
/opt/zothos-ai-env/bin/pytest -v tests/test_bot_os.py
```

<details>
<summary>Repository tree</summary>

```
zoth-bot-os/
├── server.py            # Core HTTP/SSE server (:8190)
├── bot_registry.py      # Project bots + AutoBot governor
├── bolt_bridge.py       # bolt.diy bridge (:5173)
├── cove_bridge.py       # Netlify Cove agent
├── model_registry.py    # Model discovery
├── agent_runner.py      # Agent runs
├── social_engine.py     # Teach-by-recording engine
├── social_scheduler.py  # Scheduled post queue
├── thread_store.py      # Synced threads
├── public/              # PWA (index.html, app.js, styles.css, manifest.json, sw.js, icon.svg)
├── dist/                # Built APKs (v2.2.0 current)
├── data/playbooks/     # Saved Social playbooks
├── tests/test_bot_os.py # Pytest suite
└── README.md
```

</details>

---

MIT · Engineered by [Neal Frazier Tech](https://nullai.tech) ([@1nc0gn30](https://github.com/1nc0gn30)) · NullAI Platform
