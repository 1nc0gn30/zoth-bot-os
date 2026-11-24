#!/usr/bin/env python3
"""
Zoth Bot OS — Streaming Agent Runner
Manages asynchronous subprocess execution for Hermes, AGY, and Cove engines
with thread-safe SSE event replay/streaming, NDJSON parsing, and clean kill/stop.
"""

from __future__ import annotations

import json
import os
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
MAX_JOBS_RETAINED = 100


def _test_mode_enabled() -> bool:
    return os.environ.get("ZOTH_BOT_TEST_MODE", "").strip().lower() in {"1", "true", "yes"}


def _safe_import_cove_bridge() -> Any | None:
    try:
        import cove_bridge  # type: ignore
        return cove_bridge
    except Exception:
        return None


@dataclass
class AgentJob:
    job_id: str
    engine: str
    model: str
    provider: str = ""
    effort: str = ""
    session_id: str = ""
    image_path: str = ""
    prompt_preview: str = ""
    status: str = "queued"  # queued | running | completed | stopped | error
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    return_code: int | None = None
    resolved_session_id: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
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
            "session_id": self.resolved_session_id or self.session_id,
            "prompt_preview": self.prompt_preview,
            "status": self.status,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "return_code": self.return_code,
            "event_count": len(self.events),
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
        session_id: str = "",
        image_path: str = "",
        cwd: str | None = None,
        on_complete: Any = None,
    ) -> AgentJob:
        eng = (engine or "hermes").strip().lower()
        if eng not in {"hermes", "agy", "cove"}:
            raise ValueError(f"Unsupported engine: {eng}")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt must be a non-empty string")

        job_id = uuid.uuid4().hex[:12]
        job = AgentJob(
            job_id=job_id,
            engine=eng,
            model=(model or "").strip(),
            provider=(provider or "").strip(),
            effort=(effort or "").strip(),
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

        # Parse optional cove: model prefixes like cove:gemini-3.8-flash-high or cove:hermes:model
        backend_engine = "agy"
        backend_model = job.model
        if backend_model.startswith("cove:hermes:"):
            backend_engine = "hermes"
            backend_model = backend_model[len("cove:hermes:"):]
        elif backend_model.startswith("cove:"):
            backend_model = backend_model[len("cove:"):]

        # Fallback to hermes if agy binary is unavailable
        if backend_engine == "agy" and not (Path(AGY_BIN).exists() or shutil.which("agy")):
            backend_engine = "hermes"

        return backend_engine, backend_model, effective_prompt

    def _build_command(
        self,
        engine: str,
        model: str,
        provider: str,
        effort: str,
        session_id: str,
        image_path: str,
        prompt: str,
    ) -> tuple[list[str], str | None]:
        """Return (argv, stdin_payload). Uses argv arrays only — zero shell injection."""
        if engine == "hermes":
            binary = HERMES_BIN if Path(HERMES_BIN).exists() else (shutil.which("hermes") or HERMES_BIN)
            cmd = [binary, "chat", "--query-file", "-", "--oneshot", "--format", "stream-json"]
            if model:
                cmd.extend(["-m", model])
            if provider:
                cmd.extend(["--provider", provider])
            if effort:
                cmd.extend(["--reasoning", effort])
            if session_id:
                cmd.extend(["--resume", session_id])
            if image_path and Path(image_path).is_file():
                cmd.extend(["--image", image_path])
            return cmd, prompt

        if engine == "agy":
            binary = AGY_BIN if Path(AGY_BIN).exists() else (shutil.which("agy") or AGY_BIN)
            cmd = [binary, "-p", prompt, "--output-format", "stream-json"]
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            if session_id:
                cmd.extend(["--conversation", session_id])
            return cmd, None

        raise ValueError(f"Unknown backend engine: {engine}")

    def _handle_stream_line(self, job: AgentJob, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            # Plain-text fallback
            job.emit("chunk", {"text": line})
            return

        if not isinstance(obj, dict):
            job.emit("chunk", {"text": str(obj)})
            return

        # Capture session/conversation IDs if reported
        for key in ("session_id", "conversation_id", "conversationId"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                job.resolved_session_id = val.strip()

        ev_type = str(obj.get("type") or obj.get("event") or "").lower()

        # Tool events (Hermes & AGY stream-json formats)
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
            job.emit("chunk", {"text": text})
            return

        # Status / lifecycle events
        if ev_type in {"status", "init", "system", "start", "thinking", "progress", "result"}:
            msg = obj.get("message") or obj.get("status") or ev_type
            job.emit("status", {"status": ev_type, "message": str(msg)[:240]})

    @staticmethod
    def _extract_text(obj: dict[str, Any]) -> str:
        # Direct fields used by stream-json formats
        for key in ("delta", "text", "content", "chunk", "output", "response", "result"):
            val = obj.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, dict):
                nested = val.get("text") or val.get("content")
                if isinstance(nested, str) and nested:
                    return nested

        # Message-wrapped blocks (Anthropic/AGY/OpenAI style)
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

        # Choices delta (OpenAI-compatible stream chunks)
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

            cmd, stdin_payload = self._build_command(
                engine=backend_engine,
                model=backend_model,
                provider=job.provider if backend_engine == "hermes" else "",
                effort=job.effort,
                session_id=job.session_id,
                image_path=job.image_path,
                prompt=effective_prompt,
            )

            env = os.environ.copy()
            env.setdefault("PYTHONUNBUFFERED", "1")
            env.setdefault("NO_COLOR", "1")

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE if stdin_payload is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=cwd or str(Path.home()),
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

            stderr_lines: list[str] = []

            def _drain_stderr() -> None:
                if proc.stderr is None:
                    return
                for err_line in proc.stderr:
                    stderr_lines.append(err_line)
                    if len(stderr_lines) > 50:
                        stderr_lines.pop(0)

            stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
            stderr_thread.start()

            if proc.stdout is not None:
                for line in proc.stdout:
                    if job._cancel_requested:
                        break
                    self._handle_stream_line(job, line)

            rc = proc.wait()
            stderr_thread.join(timeout=1.0)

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


# Singleton runner instance
RUNNER = AgentRunner()


def start_job(**kwargs: Any) -> AgentJob:
    return RUNNER.start_job(**kwargs)


def stop_job(job_id: str) -> dict[str, Any]:
    return RUNNER.stop_job(job_id)


def get_job(job_id: str) -> AgentJob | None:
    return RUNNER.get_job(job_id)


def list_jobs(limit: int = 30) -> list[dict[str, Any]]:
    return RUNNER.list_jobs(limit=limit)


def iter_sse(job_id: str) -> Iterator[bytes]:
    return RUNNER.iter_sse(job_id)
