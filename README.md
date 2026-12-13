# Zoth Bot OS

Mobile-first PWA and desktop Command Deck for **Hermes**, **Antigravity (AGY)**, **Chronicle Vault**, **Social Teach-by-Recording Playbooks**, and **Netlify Cove** — served locally on port `8190` and over Tailscale HTTPS.

- **Local URL:** `http://127.0.0.1:8190`
- **Tailscale HTTPS URL:** `https://zothos.tailb0828c.ts.net:8190`
- **Systemd User Unit:** `~/.config/systemd/user/zoth-bot-os.service`
- **CLI Wrapper:** `~/.local/bin/zoth-bot-os`

## What It Does (v2.2.0)

1. **01 · Chat (`Hermes` / `AGY` / `Cove`)**: Unified multi-engine command deck with dynamic model discovery (`/api/models`), AGY reasoning effort controls, **Multi-Engine Split Compare Mode** (race Hermes vs AGY side-by-side live and adopt the winning reply into Chat), real-time SSE streaming with **automatic background stream reconnect & job snapshot recovery** (`/api/chat/jobs/<id>`), Live Active Host Runs bar, **Hands-Free Voice Conversation Loop HUD**, **Sandboxed HTML/SVG Code Artifact Preview + Save File**, **In-Chat Search (`Ctrl+F`)**, GFM Markdown (tables, blockquotes, task lists, code blocks), inline image lightbox, **Retry / Edit** message controls, **Synced Thread Manager** (search, pin, rename, fork), Saved Prompt Snippets, and Slash Command Palette (`/` or `Ctrl+K`).
2. **02 · Project Bots, Tagged Memories & Live AutoBot Governor (`bot_registry.py`, `/api/autobot/*`)**: Automatically scores conversations for project-worthiness (workspace repos, domains, client/brand focus) to auto-spawn dedicated Project Bots, injects `bot:<slug>` pinned/matched memories + Chronicle Vault continuity into prompts, and auto-tags completed turns back to that bot. Includes a live **Zoth AutoBot Governor (:8192)** card surfacing active **AGY, Hermes & Meta Muse Code** context windows, cross-agent handoffs, mode switching (`Observe` / `Copilot` / `Auto`), and 1-tap `Forge Bot` / `Dismiss` calibration controls alongside `Scan ~/NullAITech`.
3. **03 · Zoth Bolt (`bolt_bridge.py` -> real `bolt.diy` :5173)**: Direct bridge to the real `bolt.diy` workbench plus a **One-Shot Local Business Netlify Site Factory** (company name, tagline, primary/accent colors, industry, NAP, services -> 9-file production site with Schema.org `@graph`, live `/bolt-preview/<slug>/`, 1-click Netlify deploy, and auto-created Project Bot).
4. **04 · Convos (Chronicle Vault)**: Live proxy to Chronicle Vault (`:8161`) for searching Hermes + AGY transcripts, resolving open continuity items or sending them straight to Chat via `Ask Agent`, and resuming threads.
5. **05 · Social (Teach-by-Recording Studio)**: Persistent Chrome profiles for Instagram, YouTube, and X, Direct X API dry-run/live publisher, step editor, and scheduled post queue.
6. **06 · Cove (Netlify Cove Agent)**: Live Netlify site inventory, local Cove Knowledge Base full-text search, live site ping, and one-click `Ask Cove` context injection into Chat.
7. **07 · System, Telemetry Sparklines, Host Log Viewer & Android Native App (`v2.2.0`, `versionCode 14`)**: 11-service daemon fleet probes (including `zoth-autobot` `:8192`), host CPU/RAM/NVMe/GPU telemetry with **Live SVG Telemetry Sparklines** (`/api/system/telemetry/history`), **Live Allowlisted Systemd Log Viewer** (`/api/system/logs` with `zoth-autobot.service` + 1-tap `Diagnose in Chat`), 7 Quick Macros (including `AutoBot Governor`), `zoth-comfy` foundry, Signal quick notify, Tailscale QR, SHA-256 verified 1-tap OTA self-updater, origin-scoped `ZothNative` security guard, and the **Zoth Bot OS Android APK (`public/zoth-bot-os-v2.2.0.apk`)** featuring:
   - **Native Offline Briefing Reader & 1-Tap Copy** (`cacheOfflineSnapshot`): automatically syncs your latest thread turns + host CPU/RAM status into native Android storage so you can read and copy your last briefing even when Tailscale or Wi-Fi drops.
   - **Hardware Volume-Up Long-Press Voice Hotkey** (`volume_key_voice`): opt-in one-handed hardware trigger that launches Hands-Free Voice Loop on long-press while preserving normal volume control on short presses.
   - **System-Wide "Ask Zoth Bot" Selection Menu (`ACTION_PROCESS_TEXT`)**: highlight text in Chrome, Signal, Gmail, PDFs, or any Android app and send it straight to Chat.
   - **Hands-Free Voice Loop + AudioFocus Ducking**: live speech recognition with hardware RMS equalizer bars, automatic submit, native TTS readout that smoothly ducks music/podcasts via `AudioFocusRequest`, and automatic re-listen loop.
   - **Foreground Keep-Alive Service & Lock-Screen Shade Actions** (`ZothKeepAliveService` + `ZothActionReceiver`): keeps streams alive when switching apps or locking your phone, with direct notification actions for **Copy Reply**, **Read Aloud**, and **Stop Run**.
   - **Full Android Media Share Sheet & 1-Tap Camera Snap** (`ShareMediaUploader`) for sharing screenshots, photos, videos, audio, and PDFs directly into Chat with clickable image thumbnails & lightbox.
   - **Home Screen Command Bar Widget (`4x1`, live fleet status)** + **Quick Settings Shade Tile** + **Static & Dynamic Project Bot App Shortcuts** + **Material You Monochrome Icon**.
   - **Offline Prompt Draft Queue, WebView Crash Recovery & Memory Trim**: queue prompts offline (auto-loads on reconnect), persist unsent composer drafts, and recover cleanly from renderer eviction.
   - **Native Settings & Diagnostics Control Center**: saved multi-server profile chips, live `/health` RTT ping, Copy Diagnostics report, TTS speech-rate slider (`0.6x–2.0x`), **Interface Text Scale (`85%–130%`)**, Haptics, Keep-Screen-On, Pull-to-Refresh, Background Alerts, Device PIN/Biometric Lock, optional Hide-Floating-Chrome mode, and 1-tap **Open Tailscale**.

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

## Service & CLI Commands

```bash
# Manage systemd user service
systemctl --user status zoth-bot-os.service
systemctl --user restart zoth-bot-os.service

# Tailscale HTTPS Serve (tailnet-only)
tailscale serve --bg --https=8190 http://127.0.0.1:8190
tailscale serve status

# CLI wrapper
zoth-bot-os status
zoth-bot-os version
zoth-bot-os models
zoth-bot-os threads
zoth-bot-os jobs
zoth-bot-os logs zoth-bot-os 80
zoth-bot-os telemetry
zoth-bot-os system
zoth-bot-os rebuild-apk
zoth-bot-os url
```

## Running Tests

```bash
cd ~/NullAITech/zoth-bot-os
/opt/zothos-ai-env/bin/pytest -v tests/test_bot_os.py
```

---

Engineered by [Neal Frazier Tech](https://nullai.tech) ([@1nc0gn30](https://github.com/1nc0gn30)) • NullAI Platform
