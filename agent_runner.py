#!/usr/bin/env python3
"""
Zoth Bot OS — Streaming Agent Runner (v1.6.0)
Manages asynchronous subprocess execution for Hermes, AGY, and Cove engines
with thread-safe SSE event replay/streaming, full AGY step_update NDJSON parsing,
smart effort-suffix conflict resolution, Hermes deduplication, and clean kill/stop.
"""

from __future__ import annotations

import json
import os
import re
import signal
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

HERMES_BIN = os.environ.get("ZOTH_HERMES_BIN", "/home/zoth/.local/bin/hermes")
AGY_BIN = os.environ.get("ZOTH_AGY_BIN", "/home/zoth/.local/bin/agy")
MUSE_BIN = os.environ.get("ZOTH_MUSE_BIN", "/home/zoth/.local/bin/muse")
MAX_JOBS_RETAINED = 100

_EFFORT_SUFFIX_RE = re.compile(r"-(low|medium|high|xhigh|max)$", re.IGNORECASE)
_HERMES_SESSION_LINE_RE = re.compile(r"^(?:Session|session_id)\s*:\s*(\S+)\s*$")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_AGY_BRAIN_DIR = Path.home() / ".gemini" / "antigravity-cli" / "brain"

_RECOVERABLE_SESSION_ERR_RE = re.compile(
    r"conversation\s+[\"']?[^\"'\s]+[\"']?\s+not\s+found"
    r"|session\s+[\"']?[^\"'\s]+[\"']?\s+not\s+found"
    r"|creation overrides are unsupported on resume"
    r"|resume retains gateway session policy",
    re.IGNORECASE,
)
_RECOVERABLE_MODEL_ERR_RE = re.compile(
    r"isn't available on\s+\S+|model\s+['\"][^'\"]+['\"]\s+not\s+found|unsupported\s+provider",
    re.IGNORECASE,
)


def sanitize_session_id_for_engine(engine: str, session_id: str) -> str:
    """Prevent cross-engine or nonexistent session IDs from crashing AGY or Hermes."""
    sid = (session_id or "").strip()
    if not sid:
        return ""
    eng = (engine or "").strip().lower()
    if eng == "agy":
        # AGY conversations are strictly UUIDs stored under ~/.gemini/antigravity-cli/brain/<uuid>
        if not _UUID_RE.match(sid):
            return ""
        if _AGY_BRAIN_DIR.is_dir() and not (_AGY_BRAIN_DIR / sid).is_dir():
            return ""
        return sid
    if eng == "hermes":
        # Reject bare AGY UUIDs accidentally carried over when switching engines
        if _UUID_RE.match(sid):
            return ""
        return sid
    return sid


def _test_mode_enabled() -> bool:
    return os.environ.get("ZOTH_BOT_TEST_MODE", "").strip().lower() in {"1", "true", "yes"}


def _safe_import_cove_bridge() -> Any | None:
    try:
        import cove_bridge  # type: ignore
        return cove_bridge
    except Exception:
        return None


def _safe_import_model_registry() -> Any | None:
    try:
        import model_registry  # type: ignore
        return model_registry
    except Exception:
        return None


def resolve_agy_model_and_effort(model: str, effort: str) -> tuple[str, str]:
    """
    Resolve AGY model ID + --effort cleanly so `agy` NEVER crashes with:
      `--model <id> conflicts with --effort=<tier>`

    Rules:
      - If effort is empty or 'auto': keep `model` untouched and omit `--effort`.
      - If `model` already ends in -(low|medium|high|xhigh|max):
          * If requested effort matches the suffix -> keep `model`, omit `--effort`.
          * If a sibling variant `<base>-<effort>` exists in the AGY model catalog -> switch
            to `<base>-<effort>` and omit `--effort`.
          * Otherwise keep `model` and omit `--effort` so AGY never errors.
      - If `model` has NO effort suffix (e.g. `gemini-pro-orchestrator` or empty):
          * Pass `--effort <effort>` when effort is in {low, medium, high, xhigh, max}.
    """
    m = (model or "").strip()
    eff = (effort or "").strip().lower()
    if eff in {"", "auto", "default"}:
        return m, ""
    if eff not in {"low", "medium", "high", "xhigh", "max"}:
        return m, ""

    match = _EFFORT_SUFFIX_RE.search(m)
    if match:
        built_in = match.group(1).lower()
        if built_in == eff:
            return m, ""
        candidate = f"{m[:match.start()]}-{eff}"
        reg = _safe_import_model_registry()
        if reg is not None:
            try:
                catalog = reg.get_models_payload()
                known_ids = {item["id"] for item in (catalog.get("agy") or []) if isinstance(item, dict)}
                if candidate in known_ids:
                    return candidate, ""
            except Exception:
                pass
        # Never send a conflicting --effort alongside a suffixed model ID
        return m, ""

    return m, eff


@dataclass
class AgentJob:
    job_id: str
    engine: str
    model: str
    provider: str = ""
    effort: str = ""
    mode: str = ""
    sandbox: bool = False
    auto_approve: bool = True
    add_dirs: list[str] = field(default_factory=list)
    session_id: str = ""
    image_path: str = ""
    prompt_preview: str = ""
    status: str = "queued"  # queued | running | completed | stopped | error
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    return_code: int | None = None
    resolved_session_id: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    _streamed_text: bool = field(default=False, repr=False)
    _cond: threading.Condition = field(default_factory=threading.Condition, repr=False)
    _proc: subprocess.Popen[str] | None = field(default=None, repr=False)
    _cancel_requested: bool = field(default=False, repr=False)
    _on_complete: Any = field(default=None, repr=False)

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {
            "type": event_type,
            "job_id": self.job_id,
            "ts": time.time(),
            **data,
        }
        with self._cond:
            self.events.append(payload)
            self._cond.notify_all()

    def mark_finished(self, status: str, return_code: int | None = None, error: str | None = None) -> None:
        callback = None
        collected_text = ""
        with self._cond:
            self.status = status
            self.return_code = return_code
            self.finished_at = time.time()
            if error:
                self.events.append({
                    "type": "error",
                    "job_id": self.job_id,
                    "ts": self.finished_at,
                    "message": error,
                })
            self.events.append({
                "type": "done",
                "job_id": self.job_id,
                "ts": self.finished_at,
                "status": status,
                "return_code": return_code,
                "session_id": self.resolved_session_id or self.session_id,
                "usage": self.usage,
                "duration_sec": round(self.finished_at - self.created_at, 2),
            })
            if self._on_complete is not None and status == "completed":
                callback = self._on_complete
                self._on_complete = None
                collected_text = "".join(
                    str(ev.get("text") or "")
                    for ev in self.events
                    if ev.get("type") == "chunk"
                )
            self._cond.notify_all()
        if callback is not None:
            try:
                callback(self, collected_text)
            except Exception:
                pass

    def to_summary(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "engine": self.engine,
            "model": self.model,
            "provider": self.provider,
            "effort": self.effort,
            "mode": self.mode,
            "sandbox": self.sandbox,
            "auto_approve": self.auto_approve,
            "session_id": self.resolved_session_id or self.session_id,
            "prompt_preview": self.prompt_preview,
            "status": self.status,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "return_code": self.return_code,
            "usage": self.usage,
            "event_count": len(self.events),
        }

    def to_snapshot(self) -> dict[str, Any]:
        """Return full reconstructed state (text, tools, error, usage) for stream reconnect/recovery."""
        with self._cond:
            chunks: list[str] = []
            tools: list[str] = []
            last_error = ""
            for ev in self.events:
                etype = ev.get("type")
                if etype == "chunk":
                    chunks.append(str(ev.get("text") or ""))
                elif etype == "tool":
                    tname = str(ev.get("name") or ev.get("tool") or "").strip()
                    if tname and tname not in tools:
                        tools.append(tname)
                elif etype == "error":
                    last_error = str(ev.get("message") or ev.get("error") or "")
            summary = self.to_summary()
            duration_sec = round(((self.finished_at or time.time()) - self.created_at), 2)
            return {
                **summary,
                "text": "".join(chunks),
                "tools": tools,
                "error": last_error,
                "duration_sec": duration_sec,
            }


class AgentRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, AgentJob] = {}

    def _prune_old_jobs(self) -> None:
        if len(self._jobs) <= MAX_JOBS_RETAINED:
            return
        finished = sorted(
            (j for j in self._jobs.values() if j.finished_at is not None),
            key=lambda j: j.finished_at or 0.0,
        )
        excess = len(self._jobs) - MAX_JOBS_RETAINED
        for job in finished[:excess]:
            self._jobs.pop(job.job_id, None)

    def get_job(self, job_id: str) -> AgentJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            return [j.to_summary() for j in jobs[:limit]]

    def start_job(
        self,
        *,
        engine: str,
        prompt: str,
        model: str = "",
        provider: str = "",
        effort: str = "",
        mode: str = "",
        sandbox: bool = False,
        auto_approve: bool = True,
        add_dirs: list[str] | None = None,
        session_id: str = "",
        image_path: str = "",
        cwd: str | None = None,
        on_complete: Any = None,
    ) -> AgentJob:
        eng = (engine or "hermes").strip().lower()
        if eng not in {"hermes", "agy", "muse", "cove"}:
            raise ValueError(f"Unsupported engine: {eng}")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt must be a non-empty string")

        clean_mode = (mode or "").strip().lower()
        if clean_mode not in {"", "accept-edits", "plan"}:
            clean_mode = ""

        clean_dirs = [str(d).strip() for d in (add_dirs or []) if str(d).strip()]

        job_id = uuid.uuid4().hex[:12]
        job = AgentJob(
            job_id=job_id,
            engine=eng,
            model=(model or "").strip(),
            provider=(provider or "").strip(),
            effort=(effort or "").strip(),
            mode=clean_mode,
            sandbox=bool(sandbox),
            auto_approve=bool(auto_approve),
            add_dirs=clean_dirs,
            session_id=(session_id or "").strip(),
            image_path=(image_path or "").strip(),
            prompt_preview=prompt.strip()[:140],
            _on_complete=on_complete,
        )

        with self._lock:
            self._jobs[job_id] = job
            self._prune_old_jobs()

        thread = threading.Thread(
            target=self._run_worker,
            args=(job, prompt, cwd),
            name=f"agent-job-{job_id}",
            daemon=True,
        )
        thread.start()
        return job

    def stop_job(self, job_id: str) -> dict[str, Any]:
        job = self.get_job(job_id)
        if not job:
            return {"ok": False, "error": "job_not_found", "job_id": job_id}

        with job._cond:
            job._cancel_requested = True
            proc = job._proc

        if proc is not None and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

        if job.finished_at is None:
            job.emit("status", {"status": "stopped", "message": "Job cancelled by user"})
            job.mark_finished("stopped", return_code=-15)

        return {"ok": True, "job_id": job_id, "status": job.status}

    def iter_sse(self, job_id: str, heartbeat_seconds: float = 15.0) -> Iterator[bytes]:
        job = self.get_job(job_id)
        if not job:
            err = json.dumps({"type": "error", "message": "Job not found", "job_id": job_id})
            yield f"event: error\ndata: {err}\n\n".encode("utf-8")
            return

        cursor = 0
        while True:
            batch: list[dict[str, Any]] = []
            finished = False
            with job._cond:
                if cursor < len(job.events):
                    batch = job.events[cursor:]
                    cursor = len(job.events)
                    finished = job.finished_at is not None and cursor >= len(job.events)
                elif job.finished_at is not None:
                    finished = True
                else:
                    job._cond.wait(timeout=heartbeat_seconds)
                    if cursor < len(job.events):
                        batch = job.events[cursor:]
                        cursor = len(job.events)
                    finished = job.finished_at is not None and cursor >= len(job.events)

            if not batch and not finished:
                yield b": keepalive\n\n"
                continue

            for ev in batch:
                ev_type = str(ev.get("type") or "message")
                data_str = json.dumps(ev, ensure_ascii=False)
                yield f"event: {ev_type}\ndata: {data_str}\n\n".encode("utf-8")

            if finished:
                break

    def _run_test_mode(self, job: AgentJob, prompt: str) -> None:
        job.status = "running"
        job.emit("status", {"status": "running", "engine": job.engine, "model": job.model or "mock-model"})
        time.sleep(0.05)
        if job._cancel_requested:
            job.mark_finished("stopped", return_code=-15)
            return
        job.emit("tool", {"name": f"{job.engine}_dry_run", "status": "running", "detail": "ZOTH_BOT_TEST_MODE=1"})
        time.sleep(0.05)
        chunks = [
            f"[TEST MODE | {job.engine}] ",
            f"Model={job.model or 'default'} ",
            f"Prompt received ({len(prompt)} chars): {prompt[:80]}",
        ]
        for chunk in chunks:
            if job._cancel_requested:
                job.mark_finished("stopped", return_code=-15)
                return
            job.emit("chunk", {"text": chunk})
            time.sleep(0.03)
        job.resolved_session_id = job.session_id or f"test-{job.job_id}"
        job.usage = {"input_tokens": 42, "output_tokens": 18, "total_tokens": 60}
        job.mark_finished("completed", return_code=0)

    def _resolve_cove_execution(self, job: AgentJob, prompt: str) -> tuple[str, str, str]:
        """Inject Cove Netlify context via cove_bridge if available, and pick backend engine/model."""
        effective_prompt = prompt
        cove_bridge = _safe_import_cove_bridge()
        if cove_bridge is not None and hasattr(cove_bridge, "build_cove_prompt"):
            try:
                built = cove_bridge.build_cove_prompt(prompt)
                if isinstance(built, tuple) and built:
                    effective_prompt = str(built[0])
                elif isinstance(built, str) and built.strip():
                    effective_prompt = built
                job.emit("tool", {"name": "cove_knowledge", "status": "ok", "detail": "Injected Cove Netlify Guide context"})
            except Exception as exc:
                job.emit("status", {"status": "running", "message": f"Cove bridge warning: {exc}"})

        backend_engine = "agy"
        backend_model = job.model
        if backend_model.startswith("cove:hermes:"):
            backend_engine = "hermes"
            backend_model = backend_model[len("cove:hermes:"):]
        elif backend_model.startswith("cove:"):
            backend_model = backend_model[len("cove:"):]

        if backend_engine == "agy" and not (Path(AGY_BIN).exists() or shutil.which("agy")):
            backend_engine = "hermes"

        return backend_engine, backend_model, effective_prompt

    def _build_command(
        self,
        engine: str,
        model: str,
        provider: str,
        effort: str,
        mode: str,
        sandbox: bool,
        auto_approve: bool,
        add_dirs: list[str],
        session_id: str,
        image_path: str,
        prompt: str,
    ) -> tuple[list[str], str | None]:
        """Return (argv, stdin_payload). Uses argv arrays only — zero shell injection."""
        if engine == "hermes":
            binary = HERMES_BIN if Path(HERMES_BIN).exists() else (shutil.which("hermes") or HERMES_BIN)
            clean_sid = sanitize_session_id_for_engine("hermes", session_id)
            cmd = [binary, "chat", "--query-file", "-", "--oneshot", "--format", "stream-json"]
            if clean_sid:
                # Hermes rejects -m/--provider creation overrides when resuming an existing session
                cmd.extend(["--resume", clean_sid])
            else:
                if model:
                    cmd.extend(["-m", model])
                if provider and provider not in {"agy", "cove"}:
                    cmd.extend(["--provider", provider])
            if effort and effort not in {"auto", "default"}:
                cmd.extend(["--reasoning", effort])
            if image_path and Path(image_path).is_file():
                cmd.extend(["--image", image_path])
            return cmd, prompt

        if engine == "agy":
            binary = AGY_BIN if Path(AGY_BIN).exists() else (shutil.which("agy") or AGY_BIN)
            resolved_model, resolved_effort = resolve_agy_model_and_effort(model, effort)
            clean_sid = sanitize_session_id_for_engine("agy", session_id)
            effective_prompt = prompt
            if image_path and Path(image_path).is_file():
                effective_prompt = f"[Attached local file: {image_path}]\n\n{prompt}"

            cmd = [binary, "-p", effective_prompt, "--output-format", "stream-json"]
            if resolved_model:
                cmd.extend(["--model", resolved_model])
            if resolved_effort:
                cmd.extend(["--effort", resolved_effort])
            if mode in {"accept-edits", "plan"}:
                cmd.extend(["--mode", mode])
            if auto_approve and mode != "plan":
                cmd.append("--dangerously-skip-permissions")
            if sandbox:
                cmd.append("--sandbox")
            for extra_dir in add_dirs:
                expanded = str(Path(extra_dir).expanduser())
                if Path(expanded).is_dir():
                    cmd.extend(["--add-dir", expanded])
            if clean_sid:
                cmd.extend(["--conversation", clean_sid])
            return cmd, None

        if engine == "muse":
            binary = MUSE_BIN if Path(MUSE_BIN).exists() else (shutil.which("muse") or MUSE_BIN)
            effective_prompt = prompt
            if image_path and Path(image_path).is_file():
                effective_prompt = f"[Attached local file: {image_path}]\n\n{prompt}"
            cmd = [binary, "exec", "--yolo", "--json"]
            if model and model not in {"auto", "default", "muse-spark-1.3"}:
                cmd.extend(["--model", model])
            if effort and effort not in {"auto", "default"}:
                cmd.extend(["--reasoning-effort", effort])
            cmd.append(effective_prompt)
            return cmd, None

        raise ValueError(f"Unknown backend engine: {engine}")

    def _handle_stream_line(self, job: AgentJob, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return

        # Filter out Hermes CLI plain-text session banner lines (capture ID silently)
        sess_match = _HERMES_SESSION_LINE_RE.match(stripped)
        if sess_match:
            job.resolved_session_id = sess_match.group(1).strip()
            return

        # Ignore benign AGY / Muse CLI info lines printed to stdout
        if stripped.startswith("warning:") or stripped.startswith("muse:"):
            if stripped.startswith("warning:"):
                job.emit("status", {"status": "warning", "message": stripped[:240]})
            return

        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            job._streamed_text = True
            job.emit("chunk", {"text": line})
            return

        if not isinstance(obj, dict):
            job._streamed_text = True
            job.emit("chunk", {"text": str(obj)})
            return

        # Capture session/conversation IDs if reported at top level or nested
        for key in ("session_id", "conversation_id", "conversationId"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                job.resolved_session_id = val.strip()

        ev_type = str(obj.get("type") or obj.get("event") or "").lower()

        # --- Meta Muse Code NDJSON stream (`payload_type` envelope) ---
        payload_type = str(obj.get("payload_type") or "")
        if payload_type:
            stream_meta = obj.get("stream")
            if isinstance(stream_meta, dict) and stream_meta.get("kind") == "session" and stream_meta.get("id"):
                job.resolved_session_id = str(stream_meta["id"])
            mpayload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
            if payload_type == "run.model.configured":
                if mpayload.get("model_id"):
                    job.model = str(mpayload["model_id"])
                job.emit("status", {"status": "init", "model": job.model, "session_id": job.resolved_session_id})
                return
            if payload_type == "run.output.delta":
                delta = mpayload.get("text")
                if isinstance(delta, str) and delta:
                    job._streamed_text = True
                    job.emit("chunk", {"text": delta})
                return
            if payload_type == "run.usage":
                models_u = mpayload.get("models")
                if isinstance(models_u, list) and models_u and isinstance(models_u[0], dict):
                    u0 = models_u[0]
                    job.usage = {
                        "input_tokens": int(u0.get("input_tokens") or 0),
                        "output_tokens": int(u0.get("output_tokens") or 0),
                        "reasoning_tokens": int(u0.get("reasoning_tokens") or 0),
                    }
                return
            if payload_type in {"task.lifecycle.started", "task.lifecycle.completed"}:
                ev_inner = mpayload.get("event") if isinstance(mpayload.get("event"), dict) else {}
                tkind = str(ev_inner.get("task_kind") or ev_inner.get("operation") or "")
                if tkind and not tkind.startswith(("model.", "reminder.")):
                    job.emit("tool", {
                        "name": tkind,
                        "status": "done" if payload_type.endswith("completed") else "running",
                        "detail": tkind,
                        "raw_type": payload_type,
                    })
                return
            if "error" in payload_type or mpayload.get("error"):
                job.emit("error", {"message": str(mpayload.get("error") or mpayload.get("message") or payload_type)})
            return

        # --- AGY CLI native stream-json schema (`init`, `step_update`, `result`) ---
        if ev_type == "init" and isinstance(obj.get("init"), dict):
            init_info = obj["init"]
            if init_info.get("model"):
                job.model = str(init_info["model"])
            job.emit("status", {
                "status": "init",
                "model": job.model,
                "cwd": str(init_info.get("cwd") or ""),
                "session_id": job.resolved_session_id,
            })
            return

        if ev_type == "step_update" and isinstance(obj.get("step_update"), dict):
            su = obj["step_update"]
            cid = su.get("conversation_id")
            if isinstance(cid, str) and cid.strip():
                job.resolved_session_id = cid.strip()
            if isinstance(su.get("usage"), dict):
                job.usage = su["usage"]

            step_type = str(su.get("step_type") or "").lower()
            state_str = str(su.get("state") or "").lower()

            text_delta = su.get("text_delta")
            if isinstance(text_delta, str) and text_delta:
                job._streamed_text = True
                job.emit("chunk", {"text": text_delta})
                return

            if step_type in {"user_input", "agent_response", ""}:
                return

            # Emit real AGY tool/action badges (run_command, view_file, search_web, etc.)
            tool_name = str(su.get("tool_name") or su.get("name") or step_type)
            detail = str(su.get("summary") or su.get("title") or state_str or step_type)[:200]
            job.emit("tool", {
                "name": tool_name,
                "status": "done" if state_str in {"done", "completed", "ok"} else "running",
                "detail": detail,
                "raw_type": step_type,
            })
            return

        if ev_type == "result":
            # AGY nested result object
            nested_res = obj.get("result")
            if isinstance(nested_res, dict):
                cid = nested_res.get("conversation_id")
                if isinstance(cid, str) and cid.strip():
                    job.resolved_session_id = cid.strip()
                if isinstance(nested_res.get("usage"), dict):
                    job.usage = nested_res["usage"]
                res_status = str(nested_res.get("status") or "").upper()
                if res_status == "ERROR" or nested_res.get("error"):
                    job.emit("error", {"message": str(nested_res.get("error") or "AGY returned an error")})
                    return
                resp_text = nested_res.get("response")
                if isinstance(resp_text, str) and resp_text and not job._streamed_text:
                    job._streamed_text = True
                    job.emit("chunk", {"text": resp_text})
                return

            # Hermes final result event: {"type": "result", "text": "...", "tokens": {...}}
            if isinstance(obj.get("tokens"), dict):
                job.usage = obj["tokens"]
            final_text = obj.get("text")
            if isinstance(final_text, str) and final_text and not job._streamed_text:
                job._streamed_text = True
                job.emit("chunk", {"text": final_text})
            return

        # --- Generic / Hermes tool events ---
        if ev_type in {"tool", "tool_call", "tool_use", "tool_start", "tool_result", "tool_end"}:
            tool_name = (
                obj.get("tool")
                or obj.get("name")
                or obj.get("tool_name")
                or (obj.get("data", {}).get("name") if isinstance(obj.get("data"), dict) else None)
                or "tool"
            )
            detail = obj.get("summary") or obj.get("detail") or obj.get("status") or ev_type
            job.emit("tool", {
                "name": str(tool_name),
                "status": "done" if ev_type in {"tool_result", "tool_end"} else "running",
                "detail": str(detail)[:240],
                "raw_type": ev_type,
            })
            return

        # Error events
        if ev_type == "error" or obj.get("error"):
            err_msg = obj.get("message") or obj.get("error") or str(obj)
            if isinstance(err_msg, dict):
                err_msg = err_msg.get("message") or json.dumps(err_msg)
            job.emit("error", {"message": str(err_msg)})
            return

        # Text / delta / assistant content extraction
        text = self._extract_text(obj)
        if text:
            job._streamed_text = True
            job.emit("chunk", {"text": text})
            return

        # Status / lifecycle events
        if ev_type in {"status", "system", "start", "thinking", "progress"}:
            msg = obj.get("message") or obj.get("status") or obj.get("subtype") or ev_type
            job.emit("status", {"status": ev_type, "message": str(msg)[:240]})

    @staticmethod
    def _extract_text(obj: dict[str, Any]) -> str:
        for key in ("text_delta", "delta", "text", "content", "chunk", "output", "response"):
            val = obj.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, dict):
                nested = val.get("text_delta") or val.get("text") or val.get("content")
                if isinstance(nested, str) and nested:
                    return nested

        msg = obj.get("message")
        if isinstance(msg, dict):
            content = msg.get("content")
            if isinstance(content, str) and content:
                return content
            if isinstance(content, list):
                parts: list[str] = []
                for block in content:
                    if isinstance(block, dict):
                        if block.get("type") == "text" and isinstance(block.get("text"), str):
                            parts.append(block["text"])
                if parts:
                    return "".join(parts)

        choices = obj.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                delta = first.get("delta") or first.get("message")
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    return delta["content"]

        return ""

    def _run_worker(self, job: AgentJob, prompt: str, cwd: str | None) -> None:
        if _test_mode_enabled():
            self._run_test_mode(job, prompt)
            return

        job.status = "running"
        job.emit("status", {"status": "running", "engine": job.engine, "model": job.model})

        try:
            backend_engine = job.engine
            backend_model = job.model
            effective_prompt = prompt

            if job.engine == "cove":
                backend_engine, backend_model, effective_prompt = self._resolve_cove_execution(job, prompt)

            env = os.environ.copy()
            env.setdefault("PYTHONUNBUFFERED", "1")
            env.setdefault("NO_COLOR", "1")

            resolved_cwd = str(Path(cwd).expanduser()) if cwd else str(Path.home())
            if not Path(resolved_cwd).is_dir():
                resolved_cwd = str(Path.home())

            def _execute_once(run_model: str, run_provider: str, run_sid: str) -> tuple[int, list[str], list[str]]:
                cmd, stdin_payload = self._build_command(
                    engine=backend_engine,
                    model=run_model,
                    provider=run_provider if backend_engine == "hermes" else "",
                    effort=job.effort,
                    mode=job.mode,
                    sandbox=job.sandbox,
                    auto_approve=job.auto_approve,
                    add_dirs=job.add_dirs,
                    session_id=run_sid,
                    image_path=job.image_path,
                    prompt=effective_prompt,
                )
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE if stdin_payload is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    cwd=resolved_cwd,
                    env=env,
                    start_new_session=True,
                )
                with job._cond:
                    job._proc = proc

                if stdin_payload is not None and proc.stdin is not None:
                    try:
                        proc.stdin.write(stdin_payload)
                        proc.stdin.close()
                    except BrokenPipeError:
                        pass

                err_lines: list[str] = []
                out_tail: list[str] = []

                def _drain_stderr() -> None:
                    if proc.stderr is None:
                        return
                    for err_line in proc.stderr:
                        err_lines.append(err_line)
                        if len(err_lines) > 50:
                            err_lines.pop(0)

                stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
                stderr_thread.start()

                if proc.stdout is not None:
                    for line in proc.stdout:
                        if job._cancel_requested:
                            break
                        out_tail.append(line)
                        if len(out_tail) > 25:
                            out_tail.pop(0)
                        self._handle_stream_line(job, line)

                code = proc.wait()
                stderr_thread.join(timeout=1.0)
                return code, err_lines, out_tail

            run_sid = sanitize_session_id_for_engine(backend_engine, job.session_id)
            if job.session_id and not run_sid:
                job.session_id = ""
                job.emit("status", {"status": "recovered", "message": "Started fresh conversation for switched engine"})

            rc, stderr_lines, stdout_tail = _execute_once(backend_model, job.provider, run_sid)

            # Automatic self-healing retry if a stale conversation ID or unavailable provider/model failed
            if rc != 0 and not job._cancel_requested:
                combined_diag = "".join(stderr_lines[-12:]) + "\n" + "".join(stdout_tail[-12:])
                session_err = bool(_RECOVERABLE_SESSION_ERR_RE.search(combined_diag))
                model_err = bool(_RECOVERABLE_MODEL_ERR_RE.search(combined_diag))
                if (session_err and run_sid) or (model_err and (backend_model or job.provider)):
                    retry_sid = "" if session_err else run_sid
                    retry_model = "" if model_err else backend_model
                    retry_prov = "" if model_err else job.provider
                    reason = "stale conversation" if session_err else "unavailable provider/model"
                    # Drop error/failed chunks from the first attempt before cleanly retrying
                    with job._cond:
                        job.events = [e for e in job.events if e.get("type") not in {"chunk", "error"}]
                        job._streamed_text = False
                        if session_err:
                            job.session_id = ""
                            job.resolved_session_id = ""
                    job.emit("status", {"status": "recovered", "message": f"Auto-recovered ({reason}) — retrying fresh…"})
                    rc, stderr_lines, stdout_tail = _execute_once(retry_model, retry_prov, retry_sid)

            if job._cancel_requested:
                if job.finished_at is None:
                    job.mark_finished("stopped", return_code=rc)
                return

            if rc != 0:
                err_tail = "".join(stderr_lines[-8:]).strip()
                msg = f"{backend_engine} exited with code {rc}" + (f": {err_tail}" if err_tail else "")
                job.mark_finished("error", return_code=rc, error=msg)
            else:
                job.mark_finished("completed", return_code=0)

        except FileNotFoundError as exc:
            job.mark_finished("error", return_code=127, error=f"CLI binary not found: {exc}")
        except Exception as exc:
            job.mark_finished("error", return_code=1, error=str(exc))


RUNNER = AgentRunner()


def start_job(**kwargs: Any) -> AgentJob:
    return RUNNER.start_job(**kwargs)


def stop_job(job_id: str) -> dict[str, Any]:
    return RUNNER.stop_job(job_id)


def get_job(job_id: str) -> AgentJob | None:
    return RUNNER.get_job(job_id)


def get_job_snapshot(job_id: str) -> dict[str, Any] | None:
    job = RUNNER.get_job(job_id)
    return job.to_snapshot() if job is not None else None


def list_jobs(limit: int = 30) -> list[dict[str, Any]]:
    return RUNNER.list_jobs(limit=limit)


def iter_sse(job_id: str) -> Iterator[bytes]:
    return RUNNER.iter_sse(job_id)
