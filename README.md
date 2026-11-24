# Zoth Bot OS

Mobile-first PWA and desktop Command Deck for **Hermes**, **Antigravity (AGY)**, **Chronicle Vault**, **Social Teach-by-Recording Playbooks**, and **Netlify Cove** — served locally on port `8190` and over Tailscale HTTPS.

- **Local URL:** `http://127.0.0.1:8190`
- **Tailscale HTTPS URL:** `https://zothos.tailb0828c.ts.net:8190`
- **Systemd User Unit:** `~/.config/systemd/user/zoth-bot-os.service`
- **CLI Wrapper:** `~/.local/bin/zoth-bot-os`

## What It Does

1. **01 · Chat (`Hermes` / `AGY` / `Cove`)**: Unified multi-engine command deck with dynamic model discovery (`/api/models`), AGY reasoning effort controls, real-time SSE token/tool streaming (`/api/chat/run` & `/api/chat/stream/<job_id>`), session resume, and photo/file uploads (`/api/uploads`, supporting both browser `FormData` and JSON base64).
2. **02 · Convos (Chronicle Vault)**: Live proxy to Chronicle Vault (`:8161`) for searching Hermes + AGY transcripts, resolving open continuity items, and resuming any thread straight into Chat.
3. **03 · Social (Teach-by-Recording Studio)**: Persistent Chrome profiles for **Instagram**, **YouTube**, and **X** with one-click login browser launch, live click/type recording into reusable JSON playbooks, and parameterized headless/headed replay with confirmation screenshots.
4. **04 · Cove (Netlify Cove Agent)**: Live Netlify site inventory, local Cove Knowledge Base full-text search, and one-click `Ask Cove` context injection into Chat.
5. **05 · System & Phone Pairing**: Live daemon fleet health probes, `zoth-comfy` pipeline status, and a pure-JS SVG QR code for instant phone onboarding.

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
zoth-bot-os models
zoth-bot-os system
zoth-bot-os url
```

## Running Tests

```bash
cd ~/NullAITech/zoth-bot-os
/opt/zothos-ai-env/bin/pytest -v tests/test_bot_os.py
```

---

Engineered by [Neal Frazier Tech](https://nullai.tech) ([@1nc0gn30](https://github.com/1nc0gn30)) • NullAI Platform
