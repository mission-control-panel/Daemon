"""src/llm/opencode_worker.py — Stateless burst LLM execution coordinator.

Every call creates a fresh ephemeral OpenCode v2 session (POST /api/session →
/prompt → poll messages → DELETE), carrying the full XML context payload every time.
Zero SQLite accumulation in opencode serve.
"""
from __future__ import annotations

import json
import logging
import re
import warnings
import time
import threading
import threading
from typing import Any

import requests
from PyQt6.QtCore import QThread, pyqtSignal

from src.config import config_get, DEFAULT_SERVER_URL
from src.opencode_serve_manager import server_auth_headers, session_model_payload
from src.observability import (
    RequestTiming, record_request_phase, record_llm_fallback,
    record_request_cancellation,
)
from src.log_context import correlation_scope

logger = logging.getLogger(__name__)


def _strip_trailing_commas(text: str) -> str:
    """Remove commas immediately before }/] — common free-model JSON sloppiness."""
    return re.sub(r",(\s*[}\]])", r"\1", text)

warnings.filterwarnings("ignore", category=DeprecationWarning, module="src.llm.opencode_worker")


class OpencodeWorker(QThread):
    """Stateless burst LLM worker. Creates/destroys an OpenCode session per call.

    Every burst is fully self-contained: session create, message post, session
    delete.  No session state persists across calls.
    """

    # ── Signals (forward-compatible aliases) ────────────────────────────────

    response_ready = pyqtSignal(list)       # list[dict] — parsed structured items
    partial_response = pyqtSignal(str)      # incremental user-visible dialogue
    first_visible = pyqtSignal(float)       # seconds from request start
    stream_disconnected = pyqtSignal(str)   # event stream ended unexpectedly
    error_occurred = pyqtSignal(str)        # error description
    trigger_ready = pyqtSignal(list)        # alias for response_ready
    session_created = pyqtSignal(str)       # emitted for backward compat (never fires in stateless mode)
    brain_update_ready = pyqtSignal(dict)   # emitted if items contain brain_update
    error = pyqtSignal(str)                 # alias for error_occurred

    # ── Constructor ─────────────────────────────────────────────────────────

    def __init__(
        self,
        *args: Any,
        prompt: str = "",
        is_autonomous: bool = False,
        screen_context: str | None = None,
        parent: Any = None,
        **kwargs: Any,  # absorb legacy kwargs for backward compat
    ):
        super().__init__(parent)
        self._prompt = prompt
        self._is_autonomous = is_autonomous
        self._screen_context = screen_context
        self._abort = False
        self._cancel_event = threading.Event()
        self._last_raw_response = ""
        self._timed_out = False
        self._timing: RequestTiming | None = kwargs.pop("timing", None)
        self._session_manager = kwargs.pop("session_manager", None)
        self._session_request_succeeded = False
        self._using_managed_session = False
        self._correlation_id = kwargs.pop("correlation_id", "") or (
            self._timing.correlation_id if self._timing else ""
        )
        self._streaming_enabled = kwargs.pop("streaming", True)
        self._stream_thread: threading.Thread | None = None
        self._stream_response = None
        self._stream_stop = threading.Event()
        self._stream_ready = threading.Event()
        self._stream_disconnected = False
        self._active_session_id: str | None = None
        self._first_visible_emitted = False
        self._stream_text = ""
        self._stream_dialogue = ""
        self._started_at = time.monotonic()

        # Config — local opencode serve URL for session management
        self._server_url = (config_get("llm.server_url") or DEFAULT_SERVER_URL).rstrip("/")
        timeout = int(config_get("llm.timeout_sec") or 30)
        self._post_timeout = min(timeout, 60)
        # Refill operations get a longer timeout
        if is_autonomous:
            self._post_timeout = max(timeout, 120)

        # MCP tool forwarding: in opencode 1.17.x the session message API rejects
        # an inline ``tools`` schema (HTTP 400 "Expected object | null, got [...]")
        # and only honours tools registered via its own MCP config. The Daemon's
        # ``daemon_fsm`` MCP server is already registered in ``.opencode/opencode.json``,
        # so opencode calls the pet's tools (e.g. ``change_visual_state``) directly
        # and performs the action server-side. We therefore MUST NOT send an inline
        # ``tools`` list. Keep this disabled (default) so each tool is executed
        # exactly once — by opencode via its MCP connection, not by this worker.
        # Set llm.opencode_forward_tools=true only for legacy opencode versions
        # that accepted inline tool schemas.
        self._forward_tools = str(config_get("llm.opencode_forward_tools") or "false").lower() != "false"
        self._mcp = None
        self._tools = None
        self._tool_budget = None

    # ── Public API ──────────────────────────────────────────────────────────

    def abort(self) -> None:
        self._abort = True
        self._cancel_event.set()
        self._stream_stop.set()
        stream_response = self._stream_response
        if stream_response is not None:
            try:
                stream_response.close()
            except Exception:
                pass
        session_id = self._active_session_id
        if session_id:
            try:
                requests.post(
                    f"{self._server_url}/api/session/{session_id}/interrupt",
                    headers=server_auth_headers(),
                    timeout=2,
                )
            except Exception:
                logger.debug("abort request failed for session %s", session_id[:8])

    def run(self) -> None:
        """Execute a single stateless burst: create → post → parse → cleanup."""
        if self._abort:
            return

        scope = correlation_scope(self._correlation_id) if self._correlation_id else correlation_scope("")
        with scope:
            self._mark("queue")
            from src.llm.mcp_client import MCPExecutionBudget
            self._tool_budget = MCPExecutionBudget(cancellation=self._cancel_event)
            session_id = self._create_session()
        if not session_id:
            self._fallback("session_create")
            self.error.emit("session_create_failed")
            self.error_occurred.emit("session_create_failed")
            return

        try:
            self._active_session_id = session_id
            if self._abort:
                return

            started = time.monotonic()
            raw = self._post_message_streaming(session_id, self._prompt)
            self._mark("provider", started=started)
            if self._abort:
                return

            if raw:
                self._last_raw_response = raw
                started = time.monotonic()
                items = self._parse_response(raw)
                self._mark("parse", started=started)
                if items:
                    # Extract brain_update before emitting
                    self._extract_brain_update(items)
                    self._emit_first_visible()
                    self._session_request_succeeded = True
                    self.response_ready.emit(items)
                    return

            if self._timed_out:
                self._fallback("timeout")
                logger.warning("run: post_message timed out for %s",
                               session_id[:8] if session_id else "?")
                self.error.emit("timeout")
                self.error_occurred.emit("timeout")
            else:
                self._fallback("parse_failed")
                logger.warning("run: all parse strategies failed for %s (response_chars=%d)",
                               session_id[:8] if session_id else "?", len(raw or ""))
                self.error.emit("parse_failed")
                self.error_occurred.emit("parse_failed")

        finally:
            self._stream_stop.set()
            if self._stream_thread and self._stream_thread.is_alive():
                self._stream_thread.join(timeout=1)
            if self._session_manager is not None and self._using_managed_session:
                self._session_manager.record_result(self._session_request_succeeded)
            else:
                self._delete_session(session_id)
            self._active_session_id = None

    def _mark(self, phase: str, *, started: float | None = None, record: bool = True) -> None:
        if not self._timing:
            return
        if started is None:
            self._timing.mark(phase)
        else:
            self._timing.marks[phase] = time.monotonic() - started
        if record:
            record_request_phase(self._timing, phase, "autonomous" if self._is_autonomous else "user", "opencode")

    def _fallback(self, reason: str) -> None:
        record_llm_fallback("opencode", reason)

    # ── HTTP helpers ────────────────────────────────────────────────────────

    def _create_session(self) -> str | None:
        """POST /session → returns session_id or None."""
        if self._abort:
            return None
        if self._session_manager is not None and getattr(self._session_manager, "enabled", False):
            session_id = self._session_manager.acquire()
            if session_id:
                self._using_managed_session = True
                return session_id
        payload: dict = {}
        model = session_model_payload(config_get("llm.model_id"))
        if model:
            payload["model"] = model
        try:
            resp = requests.post(
                f"{self._server_url}/api/session",
                json=payload,
                headers=server_auth_headers(),
                timeout=10,
            )
            if resp.status_code >= 400:
                logger.warning("create_session failed: HTTP %s", resp.status_code)
                return None
            data = resp.json()
            # v2 wraps payloads: {data: {id, ...}}; v1 returned the object directly.
            inner = data.get("data") if isinstance(data, dict) else None
            sid = (inner or {}).get("id") or data.get("id") or data.get("session_id")
            if not sid:
                logger.warning("create_session returned no id (HTTP %s)", resp.status_code)
                return None
            return sid
        except requests.exceptions.ConnectionError:
            logger.warning("create_session: connection refused to %s", self._server_url)
            return None
        except Exception as exc:
            logger.warning("create_session exception (%s)", type(exc).__name__)
            return None

    @staticmethod
    def _to_opencode_tools(openai_tools: list[dict] | None) -> list[dict]:
        """Convert OpenAI-style function tools to opencode/Anthropic-native shape.

        ``opencode serve`` rejects the OpenAI wrapper
        ``{"type": "function", "function": {...}}`` with HTTP 400
        ("Expected object | null") — it wants a tool object directly in the
        form ``{"name", "description", "input_schema"}``.
        """
        out: list[dict] = []
        for t in openai_tools or []:
            fn = t.get("function") if isinstance(t, dict) else None
            if not isinstance(fn, dict) or not fn.get("name"):
                continue
            out.append({
                "name": fn["name"],
                "description": fn.get("description", "") or "",
                "input_schema": fn.get("parameters") or {},
            })
        return out

    def _post_message(self, session_id: str, payload_text: str) -> str:
        """POST a v2 prompt and poll for the completed assistant reply.

        opencode v2's prompt endpoint is asynchronous: it queues a user
        inbox item and returns an ack (no assistant text). The reply lands
        as an assistant message readable via GET /api/session/{id}/message;
        poll until its time.completed is set or the post timeout elapses.
        """
        if self._abort:
            return ""
        self._ensure_tools()
        if self._tools:
            logger.debug("opencode v2 prompt API has no inline tools; opencode runs MCP tools itself")
        sent_ms = int(time.time() * 1000) - 1000  # tolerance for clock skew
        try:
            resp = requests.post(
                f"{self._server_url}/api/session/{session_id}/prompt",
                json={"text": payload_text},
                headers=server_auth_headers(),
                timeout=15,
            )
            if resp.status_code >= 400:
                logger.warning("post_prompt failed: HTTP %s", resp.status_code)
                return ""
        except requests.exceptions.Timeout:
            logger.warning("post_prompt timed out after %ss", self._post_timeout)
            self._timed_out = True
            return ""
        except Exception as exc:
            logger.warning("post_prompt exception (%s)", type(exc).__name__)
            return ""

        deadline = time.monotonic() + self._post_timeout
        waited = False
        if not self._abort:
            waited = self._wait_for_idle(session_id, max(1.0, deadline - time.monotonic()))
        # Accept text only once the latest assistant step is completed AND
        # the joined text is unchanged across two polls. /wait alone is not
        # proof of completion (it can return between steps), and with a
        # reused session a previous turn's completed item must never count —
        # hence the sent_ms filter in _poll_assistant_text.
        last_text = ""
        stable_polls = 0
        finished_empty = False
        while time.monotonic() < deadline and not self._abort:
            text, complete = self._poll_assistant_text(session_id, sent_ms)
            if text and text == last_text:
                stable_polls += 1
            elif text:
                last_text = text
                stable_polls = 0
            if text and complete and stable_polls >= 2:
                return text
            if complete and not text:
                finished_empty = True
                break
            time.sleep(0.5)
        if finished_empty:
            logger.debug("post_prompt turn finished with no assistant text (tool-only/empty reply)")
            return ""
        if not self._abort:
            logger.warning("post_prompt timed out waiting for assistant reply after %ss", self._post_timeout)
            self._timed_out = True
        return ""

    def _wait_for_idle(self, session_id: str, timeout_sec: float) -> bool:
        """Block until the v2 session goes idle (204), in short chunks.

        Chunked so abort() stays responsive even if the server never
        answers: each chunk is at most 5s and re-checks the abort flag.
        """
        end = time.monotonic() + timeout_sec
        while not self._abort and time.monotonic() < end:
            try:
                resp = requests.post(
                    f"{self._server_url}/api/experimental/session/{session_id}/wait",
                    json={},
                    headers=server_auth_headers(),
                    timeout=min(5.0, max(0.5, end - time.monotonic())),
                )
            except requests.exceptions.Timeout:
                continue
            except Exception as exc:
                logger.debug("wait_for_idle failed (%s); falling back to polling", type(exc).__name__)
                return False
            if resp.status_code in (200, 204):
                return True
            if resp.status_code >= 400:
                return False
        return False

    def _poll_assistant_text(self, session_id: str, sent_ms: int = 0) -> tuple[str, bool]:
        """Join this turn's assistant steps; complete when the latest finished.

        A v2 turn is multiple assistant steps (preamble fragments complete
        one-by-one while later steps still run), so a single completed item
        is not the turn's end. Items created before sent_ms (previous turns
        of a reused session) are ignored.
        """
        try:
            resp = requests.get(
                f"{self._server_url}/api/session/{session_id}/message",
                params={"limit": 20},
                headers=server_auth_headers(),
                timeout=5,
            )
            if resp.status_code >= 400:
                logger.debug("poll_messages failed: HTTP %s", resp.status_code)
                return "", False
            data = resp.json()
        except Exception:
            return "", False
        items = data.get("data") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return "", False
        assistants = [
            m for m in items
            if isinstance(m, dict) and (m.get("type") or m.get("role")) == "assistant"
            and not (
                sent_ms
                and (m.get("time") or {}).get("created")
                and m["time"]["created"] < sent_ms
            )
        ]
        if not assistants:
            return "", False
        assistants.sort(key=lambda m: (m.get("time") or {}).get("created", 0))
        chunks: list[str] = []
        for item in assistants:
            parts = item.get("content") or item.get("parts") or []
            chunks.extend(
                part.get("text", "")
                for part in parts
                if isinstance(part, dict) and part.get("type") == "text"
            )
        latest = assistants[-1]
        complete = bool(isinstance(latest.get("time"), dict) and latest["time"].get("completed"))
        if complete and latest.get("error"):
            logger.debug("assistant turn error: %s", str(latest["error"])[:300])
        return "".join(chunks), complete

    def _post_message_streaming(self, session_id: str, payload_text: str) -> str:
        """Use global SSE events when available; retain final POST fallback."""
        if not self._streaming_enabled or self._abort:
            return self._post_message(session_id, payload_text)
        self._stream_stop.clear()
        self._stream_ready.clear()
        self._stream_disconnected = False
        self._stream_text = ""
        self._stream_dialogue = ""
        self._stream_thread = threading.Thread(
            target=self._consume_events, args=(session_id,),
            name="opencode-events", daemon=True,
        )
        self._stream_thread.start()
        self._stream_ready.wait(timeout=2)
        raw = self._post_message(session_id, payload_text)
        self._stream_stop.set()
        return raw

    def _consume_events(self, session_id: str) -> None:
        """Consume SSE events and emit newly visible dialogue text."""
        response = None
        try:
            response = requests.get(
                f"{self._server_url}/api/event",
                headers={"Accept": "text/event-stream", **server_auth_headers()},
                stream=True, timeout=(2, 1),
            )
            self._stream_response = response
            self._stream_ready.set()
            if response.status_code >= 400:
                return
            for line in response.iter_lines(decode_unicode=True):
                if self._stream_stop.is_set() or self._abort:
                    return
                if not line:
                    continue
                if isinstance(line, bytes):
                    line = line.decode("utf-8", errors="replace")
                if line.startswith("data:"):
                    self._handle_stream_event(line[5:].strip(), session_id)
            if not self._stream_stop.is_set() and not self._abort:
                self._stream_disconnected = True
                self.stream_disconnected.emit("eof")
        except (requests.exceptions.RequestException, OSError) as exc:
            self._stream_ready.set()
            if not self._stream_stop.is_set() and not self._abort:
                self._stream_disconnected = True
                self.stream_disconnected.emit(type(exc).__name__)
        except Exception as exc:
            self._stream_ready.set()
            if not self._stream_stop.is_set() and not self._abort:
                self._stream_disconnected = True
                self.stream_disconnected.emit(type(exc).__name__)
        finally:
            self._stream_ready.set()
            self._stream_response = None
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

    def _handle_stream_event(self, payload: str, session_id: str) -> None:
        try:
            event = json.loads(payload)
        except (TypeError, json.JSONDecodeError):
            return
        props = event.get("properties") or event.get("data") or {}
        part = props.get("part") if isinstance(props, dict) else None
        if not isinstance(part, dict):
            part = props if isinstance(props, dict) else {}
        event_session = part.get("sessionID") or props.get("sessionID")
        if event_session and event_session != session_id:
            return
        etype = event.get("type", "")
        if etype == "session.text.ended":
            full = part.get("text") or props.get("text") or ""
            if isinstance(full, str) and full:
                self._stream_text = full
        elif etype == "session.text.delta":
            delta = part.get("delta") or props.get("delta") or ""
            if isinstance(delta, str) and delta:
                self._stream_text += delta
        elif etype and etype != "message.part.updated":
            # reasoning/tool/other deltas must not leak into partial dialogue
            return
        else:
            if part.get("type") not in (None, "text"):
                return
            text = part.get("text") or part.get("delta") or part.get("content")
            if not isinstance(text, str) or not text:
                return
            if part.get("delta") is not None:
                self._stream_text += text
            elif text.startswith(self._stream_text):
                self._stream_text = text
            else:
                self._stream_text += text
        from src.llm import extract_dialogue_stream
        dialogue = extract_dialogue_stream(self._stream_text)
        if not dialogue or dialogue == self._stream_dialogue:
            return
        delta = dialogue[len(self._stream_dialogue):]
        self._stream_dialogue = dialogue
        if delta:
            self._emit_first_visible()
            self.partial_response.emit(delta)

    def _emit_first_visible(self) -> None:
        if self._first_visible_emitted:
            return
        self._first_visible_emitted = True
        elapsed = time.monotonic() - (self._timing.started_at if self._timing else self._started_at)
        if self._timing:
            self._timing.mark("first_visible")
        self.first_visible.emit(max(0.0, elapsed))

    def _ensure_tools(self) -> None:
        """Build the MCP tool catalog for opencode (no-op if disabled/unreachable)."""
        if not self._forward_tools or self._tools is not None:
            return
        try:
            from src.llm.mcp_client import build_client
            client = build_client()
            schema = client.get_tool_schema()
            if schema:
                self._mcp = client
                self._tools = schema
                logger.debug("OpencodeWorker advertising %d MCP tools to opencode", len(schema))
        except Exception as exc:  # pragma: no cover - depends on runtime MCP state
            logger.warning("OpencodeWorker: live MCP tool schema unavailable (%s); tools disabled", exc)
            self._mcp = None
            self._tools = None

    @staticmethod
    def _extract_tool_calls(data: dict) -> list[dict]:
        """Defensively pull tool calls from an opencode response (any known shape)."""
        calls: list[dict] = []

        def _normalize(block):
            fn = block.get("function") or {}
            name = fn.get("name")
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if name:
                calls.append({"name": name, "arguments": args})

        for tc in (data.get("tool_calls") or []):
            if isinstance(tc, dict):
                _normalize(tc)
        msg = data.get("message") or {}
        for tc in (msg.get("tool_calls") or []):
            if isinstance(tc, dict):
                _normalize(tc)
        for part in (data.get("parts") or []):
            if isinstance(part, dict) and part.get("type") == "tool_call":
                name = part.get("name") or (part.get("function") or {}).get("name")
                args = part.get("arguments") or part.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                if name:
                    calls.append({"name": name, "arguments": args})
        return calls

    def _forward_tool_calls(self, data: dict) -> None:
        """Execute any tool calls opencode emitted, via the Daemon MCP server."""
        if self._mcp is None:
            return
        from src.llm.mcp_client import MCPExecutionBudgetError, MCPExecutionError
        for call in self._extract_tool_calls(data):
            name = call["name"]
            args = call.get("arguments") or {}
            try:
                logger.info("OpencodeWorker forwarding tool call '%s' to MCP server", name)
                if self._tool_budget is not None:
                    self._tool_budget.check_tool(name, args)
                if self._tool_budget is None:
                    self._mcp.call_tool(name, args)
                else:
                    self._mcp.call_tool(
                        name, args, budget=self._tool_budget,
                        cancellation=self._cancel_event,
                    )
            except (MCPExecutionBudgetError, MCPExecutionError) as exc:
                logger.warning("OpencodeWorker MCP tool budget/cancellation: %s", exc)
                if "cancelled" in str(exc).lower():
                    record_request_cancellation("opencode")
                break
            except Exception as exc:  # pragma: no cover - depends on runtime MCP state
                logger.warning("OpencodeWorker MCP call_tool failed for '%s': %s", name, exc)

    def _delete_session(self, session_id: str) -> None:
        """DELETE /api/session/{id}. Non-critical — failures logged at debug level."""
        if not session_id:
            return
        try:
            requests.delete(
                f"{self._server_url}/api/session/{session_id}",
                headers=server_auth_headers(),
                timeout=5,
            )
        except Exception as exc:
            logger.debug("delete_session failed (non-critical): %s", exc)

    # ── Response parsing ────────────────────────────────────────────────────

    def _parse_response(self, raw: str) -> list[dict] | None:
        """Parse LLM response into list[dict].

        Strategies, in order:
          1. Direct JSON array
          2. Single JSON object → wrapped in list
          3. JSONL (multiple objects on separate lines)
        Returns None if all strategies fail.
        """
        if not raw or not raw.strip():
            return None

        # Trim degenerate responses
        from src.constants import MAX_RESPONSE_CHARS
        if len(raw) > MAX_RESPONSE_CHARS:
            logger.warning("Response truncated from %d to %d chars",
                           len(raw), MAX_RESPONSE_CHARS)
            raw = raw[:MAX_RESPONSE_CHARS]

        text = raw.strip()

        # Strip markdown code fences
        if text.startswith("```"):
            lines = text.splitlines()
            inner = []
            in_fence = False
            for line in lines:
                if line.strip().startswith("```") and not in_fence:
                    in_fence = True
                    continue
                if line.strip().startswith("```") and in_fence:
                    break
                if in_fence:
                    inner.append(line)
            if inner:
                text = "\n".join(inner).strip()

        # Strategy 1: direct JSON array
        try:
            items = json.loads(text)
            if isinstance(items, list):
                validated = [i for i in items if isinstance(i, dict)]
                if validated:
                    return validated
            if isinstance(items, dict):
                return [items]
        except json.JSONDecodeError:
            pass

        # Strategy 2: find JSON array in text (bracket matching)
        start = text.find("[")
        if start != -1:
            end = text.rfind("]")
            if end != -1 and end > start:
                candidate = text[start:end + 1]
                for attempt in (candidate, _strip_trailing_commas(candidate)):
                    try:
                        items = json.loads(attempt)
                        if isinstance(items, list):
                            validated = [i for i in items if isinstance(i, dict)]
                            if validated:
                                return validated
                    except json.JSONDecodeError:
                        pass

        # Strategy 3: single JSON object
        start = text.find("{")
        if start != -1:
            end = text.rfind("}")
            if end != -1 and end > start:
                candidate = text[start:end + 1]
                for attempt in (candidate, _strip_trailing_commas(candidate)):
                    try:
                        obj = json.loads(attempt)
                        if isinstance(obj, dict):
                            return [obj]
                    except json.JSONDecodeError:
                        pass

        # Strategy 4: JSONL — objects on separate lines
        items = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        items.append(obj)
                except json.JSONDecodeError:
                    pass
        if items:
            return items

        # Strategy 5: numbered-list format weak free models emit instead of
        # JSON, e.g. '1. **typing_reaction**: "Hehe, nice typing!"'. Recover
        # typed items deterministically; unknown types are dropped.
        listed: list[dict] = []
        for m in re.finditer(
            r'^\s*\d+[.)]\s*\*{0,2}([A-Za-z_]+)\*{0,2}\s*:\s*["“](.*)["”]\s*$',
            text, re.MULTILINE,
        ):
            itype, dialogue = m.group(1), m.group(2)
            if itype not in ("typing_reaction", "observation", "intel_roast", "idle_thought"):
                continue
            try:
                dialogue = json.loads(f'"{dialogue}"')
            except (TypeError, json.JSONDecodeError):
                pass
            listed.append({"type": itype, "dialogue": dialogue, "thought": ""})
        if listed:
            return listed

        # Strategy N — all strategies exhausted: signal failure explicitly.
        # Do NOT silently wrap garbage as dialogue — that hides parse errors and
        # leaves the FSM stuck in AUTONOMOUS_THINKING with no exit.
        logger.warning("All JSON parse strategies failed (chars=%d): %.300s", len(text), text)
        self.error.emit("parse_failed")
        self.error_occurred.emit("parse_failed")
        return None

    def _extract_brain_update(self, items: list[dict]) -> None:
        """Emit brain_update_ready if any item contains a brain_update field."""
        emitted = False
        for item in items:
            bu = item.pop("brain_update", None)
            if bu is not None and not emitted:
                self.brain_update_ready.emit(bu)
                emitted = True
