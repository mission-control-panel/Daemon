# src/llm/context_manager.py

"""ContextManager — builds minimal trigger prompts and XML-structured blocks."""
from __future__ import annotations
import logging
import re
import time
from typing import TYPE_CHECKING

from src.mcp_server import VALID_ACTIONS, FSM_ACTIONS, EXPRESSION_ACTIONS
from src.animator import Emotion

VISUAL_STATES = frozenset(e.value for e in Emotion)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from src.memory import Memory
    from src.history import History


def _apm_bucket(apm: int) -> str:
    if apm < 60:
        return "low"
    if apm <= 150:
        return "medium"
    return "high"


# ── XML block builders (Phase 4 Task 4.2) ─────────────────────────────────

_XML_TRUNCATE = 1500  # max chars per dynamic-block field


def build_static_block(mode: str, apm: int, idle_seconds: float = 0.0,
                       persona: str = "") -> str:
    """Build XML-wrapped static context block (context that doesn't change rapidly)."""
    lines = ["<static>"]
    if persona:
        lines.append(f"  <persona>{_xml_escape(persona)}</persona>")
    lines.extend([
        f"  <mode>{_xml_escape(mode)}</mode>",
        f"  <apm>{apm}</apm>",
        f"  <idle_seconds>{int(idle_seconds)}</idle_seconds>",
    ])
    lines.append("</static>")
    return "\n".join(lines)


def build_dynamic_block(*, user_input: str = "", typing_content: str = "",
                        screen_text: str = "") -> str:
    """Build XML-wrapped dynamic context block (rapidly changing fields)."""
    lines = ["<dynamic>"]
    if user_input:
        lines.append(f"  <user_input>{_xml_escape(user_input[:_XML_TRUNCATE])}</user_input>")
    if typing_content:
        lines.append(f"  <typing>{_xml_escape(typing_content[:_XML_TRUNCATE])}</typing>")
    if screen_text:
        lines.append(f"  <screen>{_xml_escape(screen_text[:_XML_TRUNCATE])}</screen>")
    if len(lines) == 1:
        return ""  # no dynamic fields
    lines.append("</dynamic>")
    return "\n".join(lines)


def _xml_escape(text: str) -> str:
    """Escape & < > for safe XML embedding."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_SENTINELS = ("[END TOKENS]", "=== END CODE ===")


def _escape_dynamic(text, *, limit=_XML_TRUNCATE, single_line=False,
                    xml=True, sentinels=_SENTINELS) -> str:
    """Escape one dynamic prompt field so it cannot close its enclosing block:
    truncate, optionally flatten to a single line, XML-escape, and break up
    any block sentinel substrings found in the value."""
    s = "" if text is None else str(text)
    if limit is not None:
        s = s[:limit]
    if single_line:
        s = re.sub(r"[\r\n]+", " ", s)
    if xml:
        s = _xml_escape(s)
    for sentinel in sentinels:
        s = s.replace(sentinel, sentinel[:-1] + " " + sentinel[-1])
    return s


# ── Existing ContextManager class ─────────────────────────────────────────


class ContextManager:
    def __init__(self, memory: "Memory", history: "History", rag_retriever=None) -> None:
        self._memory = memory
        self._history = history
        self._rag_retriever = rag_retriever
        self._snapshot: dict = {}
        self._cached_prompt: str | None = None
        self._cache_key: tuple | None = None

    def _invalidate_cache(self) -> None:
        self._cached_prompt = None
        self._cache_key = None

    def _build_cache_key(self, prefix: str, mode: str, user_input: str = "",
                         apm: int = 0, idle_seconds: float = 0.0,
                         typing_content: str = "", screen_text: str = "",
                         ide_slug: str = "") -> tuple:
        return (prefix, mode, user_input, _apm_bucket(apm), int(idle_seconds),
                hash(typing_content) if typing_content else "",
                hash(screen_text) if screen_text else "",
                ide_slug or "")

    def _get_memory_block(self) -> str:
        facts = self._memory.get_all() if getattr(self, "_memory", None) else {}
        block = ""
        if facts:
            items = [
                f"{_escape_dynamic(k, single_line=True)}: "
                f"{_escape_dynamic(v[0] if isinstance(v, list) else v, single_line=True)}"
                for k, v in list(facts.items())[:5]
            ]
            block = "Memory: " + " | ".join(items)
        if self._rag_retriever is not None:
            rag_started = time.monotonic()
            related = self._rag_retriever.retrieve("current context", limit=3)
            try:
                from src.observability import record_stage_duration
                record_stage_duration("rag", time.monotonic() - rag_started)
            except Exception:
                logger.debug("Context RAG metrics unavailable", exc_info=True)
            logger.debug("Context RAG block built: results=%d", len(related))
            if related:
                semantic = "Related semantic memory: " + " | ".join(
                    _escape_dynamic(item.get("content", ""), single_line=True)
                    for item in related
                )
                block = f"{block}\n{semantic}".strip()
        return block

    def _build_persona_tokens(self) -> str:
        facts = self._memory.get_all() if getattr(self, "_memory", None) else {}
        user_nickname = _escape_dynamic(facts.get("user_nickname", "garbage meat"), single_line=True)
        user_partner_name = _escape_dynamic(facts.get("user_partner_name", "The Overseer"), single_line=True)
        user_engineer_name = _escape_dynamic(facts.get("user_engineer_name", "Locksmith"), single_line=True)
        nsfw_level = _escape_dynamic(facts.get("pet_nsfw_level", "full"), single_line=True)
        user_current_project = _escape_dynamic(facts.get("user_current_project", ""), single_line=True)

        return (
            "[PERSONA TOKENS]\n"
            f"user_nickname: {user_nickname}\n"
            f"user_partner_name: {user_partner_name}\n"
            f"user_engineer_name: {user_engineer_name}\n"
            f"nsfw_level: {nsfw_level}\n"
            f"user_current_project: {user_current_project}\n"
            "[END TOKENS]"
        )

    def build_user_trigger(self, mode: str, user_input: str, apm: int,
                           idle_seconds: float, typing_content: str = "",
                           screen_text: str = "",
                           ide_slug: str = "") -> str:
        key = self._build_cache_key("user", mode, user_input, apm, idle_seconds,
                                     typing_content, screen_text,
                                     ide_slug)
        if key == self._cache_key and self._cached_prompt:
            return self._cached_prompt

        persona_tokens = self._build_persona_tokens()

        lines = [
            persona_tokens,
            f"[CONTEXT]",
            f"Mode: {_escape_dynamic(mode, limit=None, single_line=True)}",
            f"APM: {apm}",
            f"Idle: {int(idle_seconds)}s",
        ]
        if ide_slug:
            lines.append(f"Window: {_escape_dynamic(ide_slug, limit=None, single_line=True)}")
        if user_input:
            lines.append(f"User: {_escape_dynamic(user_input)}")
        if typing_content:
            lines.append(f"Typing:\n{_escape_dynamic(typing_content)}")
        if screen_text:
            lines.append(f"Screen:\n{_escape_dynamic(screen_text)}")
        lines.append("")
        fsm_list = ", ".join(sorted(FSM_ACTIONS))
        expr_list = ", ".join(sorted(EXPRESSION_ACTIONS))
        vs_list = ", ".join(sorted(VISUAL_STATES))
        lines.append(
            "Respond as Kenny, the trained desktop pet personality. "
            "Output ONLY a JSON array: "
            '[{"dialogue": "...", "thought": "...", "type": "typing_reaction|observation|intel_roast|idle_thought", '
            f'"action": "<one of: {fsm_list} or {expr_list}>", '
            f'"visual_state": "<one of: {vs_list}>", '
            '"priority": 1-5}]'
            " — include action and/or visual_state (at least one required)."
        )
        self._cached_prompt = "\n".join(lines)
        self._cache_key = key
        return self._cached_prompt

    def build_autonomous_trigger(self, mode: str, apm: int,
                                  idle_seconds: float, typing_content: str = "",
                                  screen_text: str = "",
                                  ide_slug: str = "") -> str:
        key = self._build_cache_key("auto", mode, "", apm, idle_seconds,
                                     typing_content, screen_text,
                                     ide_slug)
        if key == self._cache_key and self._cached_prompt:
            return self._cached_prompt

        persona_tokens = self._build_persona_tokens()

        lines = [
            persona_tokens,
            f"[CONTEXT - Autonomous]",
            f"Mode: {_escape_dynamic(mode, limit=None, single_line=True)}",
            f"APM: {apm}",
            f"Idle: {int(idle_seconds)}s",
        ]
        if ide_slug:
            lines.append(f"Window: {_escape_dynamic(ide_slug, limit=None, single_line=True)}")
        if typing_content:
            lines.append(f"Typing:\n{_escape_dynamic(typing_content)}")
        if screen_text:
            lines.append(f"Screen:\n{_escape_dynamic(screen_text)}")
        lines.append("")
        fsm_list = ", ".join(sorted(FSM_ACTIONS))
        expr_list = ", ".join(sorted(EXPRESSION_ACTIONS))
        vs_list = ", ".join(sorted(VISUAL_STATES))
        lines.append(
            "[This is an internal monologue — you are NOT responding to the user.] "
            "Think as Kenny, the trained desktop pet personality. "
            "Output ONLY a JSON array: "
            '[{"dialogue": "...", "thought": "...", "type": "typing_reaction|observation|intel_roast|idle_thought", '
            f'"action": "<one of: {fsm_list} or {expr_list}>", '
            f'"visual_state": "<one of: {vs_list}>", '
            '"priority": 1-5}]'
            " — include action and/or visual_state (at least one required)."
        )
        self._cached_prompt = "\n".join(lines)
        self._cache_key = key
        return self._cached_prompt

    def build_context(self, mode: str, user_input: str = "", apm: int = 0,
                      idle_seconds: float = 0.0, typing_content: str = "",
                      screen_text: str = "") -> str:
        parts = [f"Mode: {_escape_dynamic(mode, limit=None, single_line=True)}"]
        parts.append(f"APM: {apm}")
        if idle_seconds > 0:
            parts.append(f"(idle {int(idle_seconds)}s)")
        window = self._snapshot.get("active_window", "")
        if window:
            parts.append(f'Window: "{_escape_dynamic(window, limit=None, single_line=True)}"')
        mem_block = self._get_memory_block()
        if mem_block:
            parts.append(mem_block)
        context = " | ".join(parts)
        if user_input:
            context = f"{context}\nUser: {_escape_dynamic(user_input)}"
        if typing_content:
            context = f"{context}\n{_escape_dynamic(typing_content)}"
        if screen_text:
            context = f"{context}\nScreen: {_escape_dynamic(screen_text)}"
        return context

    def reset(self) -> None:
        self._snapshot = {}

    def snapshot_context(self, context_hint: str, apm: int) -> None:
        """Update active_window and apm_bucket in snapshot."""
        if self._snapshot:
            self._snapshot["active_window"] = context_hint
            self._snapshot["apm_bucket"] = _apm_bucket(apm)

    def build_mixed_bag_prompt(self, count: int = 5) -> str:
        """Build prompt for unified Mixed-Bag ThoughtPool refill."""
        return (
            f"Generate exactly {count} thoughts. Types: "
            f"typing_reaction, observation, intel_roast, idle_thought.\n"
            f"Respond with ONLY a JSON array — no preamble, no prose, no "
            f"markdown, no numbered list. Each item must be exactly: "
            f'{{"type": "<one of the types>", "dialogue": "<in-character line>", '
            f'"thought": "<brief internal note>"}}.'
        )

    def build_code_analysis_prompt(
        self,
        screen_text: str,
        ide_slug: str,
        apm: int,
        chattiness: float = 0.5,
    ) -> str:
        """Build code analysis prompt for Active Coding Assistant mode."""
        persona_tokens = self._build_persona_tokens()
        if chattiness >= 0.8:
            depth = "Be thorough — surface ALL issues: bugs, anti-patterns, naming, style, performance."
        elif chattiness >= 0.5:
            depth = "Surface significant bugs and obvious improvements. Skip minor style nits."
        else:
            depth = "Only flag clear bugs or critical issues. Be very brief."

        lines = [
            persona_tokens,
            "You are in ACTIVE CODING ASSISTANT MODE.",
            f"PERSONA: You are Kenny — a snarky hyperactive code reviewer.",
            f"IDE: {_escape_dynamic(ide_slug, limit=None, single_line=True)}. APM: {apm}.",
            depth,
            "",
            "TASK: Analyze the code on screen. Identify bugs, issues, improvements, enhancements.",
            "Respond in-character with dialogue AND a code_issues list.",
            "",
            "=== CODE ON SCREEN ===",
            # Plain-text block, not XML: keep code's < > verbatim, only break up sentinels.
            _escape_dynamic(screen_text, xml=False),
            "=== END CODE ===",
            "",
            "Respond ONLY in JSON schema format. 'dialogue' max 60 words, in-character.",
            "'code_issues' = list with severity (bug/warning/suggestion/enhancement), line_hint, description.",
        ]
        return "\n".join(lines)
