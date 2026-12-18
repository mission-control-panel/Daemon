"""Shared LLM response parsing for both provider workers (audit 19).

One implementation of the recovery strategies both workers used to carry
as near-copies. Policy knobs:
- ``normalize``: Ollama items are normalized to a fixed shape; OpenCode
  items pass through raw (existing tests pin both behaviors).
- ``freeform_fallback``: Ollama wraps non-JSON text as one dialogue item;
  OpenCode returns ``None`` so its caller can surface a parse failure.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


def _strip_trailing_commas(text: str) -> str:
    """Remove commas immediately before }/] — common free-model JSON sloppiness."""
    return re.sub(r",(\s*[}\]])", r"\1", text)


def _strip_code_fence(text: str) -> str:
    if not text.startswith("```"):
        return text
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
    return "\n".join(inner).strip() if inner else text


def normalize_item(item: dict) -> dict:
    """Normalize one raw model item to the fixed worker shape (Ollama policy)."""
    normalized = {
        "dialogue": "",
        "action": "idle",
        "type": "observation",
        "priority": 3,
        "thought": "",
    }
    if "thought" in item:
        normalized["thought"] = str(item["thought"])
    elif "reasoning" in item:
        normalized["thought"] = str(item["reasoning"])

    raw_dialogue = item.get("dialogue") or item.get("content") or item.get("response") or item.get("message") or ""
    if isinstance(raw_dialogue, list):
        msg_texts = []
        for d in raw_dialogue:
            if isinstance(d, dict):
                role = str(d.get("role") or d.get("speaker") or "").lower()
                content = d.get("content") or d.get("text") or ""
                if role in ("assistant", "me", "kenny", "pet", "response"):
                    msg_texts.append(str(content))
                elif not role:
                    msg_texts.append(str(content))
            elif isinstance(d, str):
                msg_texts.append(d)
        normalized["dialogue"] = " ".join(msg_texts) if msg_texts else str(raw_dialogue)
    elif isinstance(raw_dialogue, dict):
        normalized["dialogue"] = str(raw_dialogue.get("content") or raw_dialogue.get("text") or raw_dialogue)
    else:
        normalized["dialogue"] = str(raw_dialogue)

    normalized["dialogue"] = normalized["dialogue"].strip()

    raw_action = item.get("action")
    if isinstance(raw_action, str):
        normalized["action"] = raw_action
    elif isinstance(raw_action, list) and raw_action:
        normalized["action"] = str(raw_action[0])

    raw_type = item.get("type")
    if isinstance(raw_type, str):
        normalized["type"] = raw_type

    try:
        normalized["priority"] = int(item.get("priority", 3))
    except (ValueError, TypeError):
        pass

    if "brain_update" in item:
        normalized["brain_update"] = item["brain_update"]

    return normalized


def parse_llm_response(
    raw: str,
    *,
    freeform_fallback: bool = False,
    normalize: bool = False,
) -> list[dict] | None:
    """Parse a model reply into item dicts, or ``None`` when nothing parses."""
    if not raw or not raw.strip():
        return None

    from src.constants import MAX_RESPONSE_CHARS
    if len(raw) > MAX_RESPONSE_CHARS:
        logger.warning("Response truncated from %d to %d chars", len(raw), MAX_RESPONSE_CHARS)
        raw = raw[:MAX_RESPONSE_CHARS]

    maybe = normalize_item if normalize else (lambda i: i)
    text = _strip_code_fence(raw.strip())

    # Strategy 1: direct JSON (array or single object)
    try:
        items = json.loads(text)
        if isinstance(items, list):
            validated = [maybe(i) for i in items if isinstance(i, dict)]
            if validated:
                return validated
        if isinstance(items, dict):
            return [maybe(items)]
    except json.JSONDecodeError:
        pass

    # Strategy 2: JSON array embedded in prose (trailing-comma tolerant)
    start = text.find("[")
    if start != -1:
        end = text.rfind("]")
        if end != -1 and end > start:
            candidate = text[start:end + 1]
            for attempt in (candidate, _strip_trailing_commas(candidate)):
                try:
                    items = json.loads(attempt)
                    if isinstance(items, list):
                        validated = [maybe(i) for i in items if isinstance(i, dict)]
                        if validated:
                            return validated
                except json.JSONDecodeError:
                    pass

    # Strategy 3: single JSON object embedded in prose
    start = text.find("{")
    if start != -1:
        end = text.rfind("}")
        if end != -1 and end > start:
            candidate = text[start:end + 1]
            for attempt in (candidate, _strip_trailing_commas(candidate)):
                try:
                    obj = json.loads(attempt)
                    if isinstance(obj, dict):
                        return [maybe(obj)]
                except json.JSONDecodeError:
                    pass

    # Strategy 4: JSONL — one object per line
    items = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(maybe(obj))
            except json.JSONDecodeError:
                pass
    if items:
        return items

    # Strategy 5: numbered-list format weak free models emit instead of
    # JSON, e.g. '1. **typing_reaction**: "Hehe, nice typing!"'.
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
        listed.append(maybe({"type": itype, "dialogue": dialogue, "thought": ""}))
    if listed:
        return listed

    # Strategy 6 (Ollama only): free-form text becomes one dialogue item.
    if freeform_fallback:
        truncated = raw[:400].strip()
        if truncated:
            return [maybe({
                "dialogue": truncated, "action": "idle", "type": "observation",
                "priority": 3, "thought": "",
            })]

    return None


_SPEAKER_LABEL = re.compile(r"^\s*(kenny|daemon|assistant|pet)\s*:\s*", re.IGNORECASE)
_META_PATTERNS = (
    re.compile(r"^\s*(using|via)\s+[\w-]+\s+to\s+", re.IGNORECASE),
    re.compile(r"\bawaiting input\b", re.IGNORECASE),
    re.compile(r"^\s*(\.\.\.\s*)?(checking|awaiting|processing|loading|thinking)\b", re.IGNORECASE),
    re.compile(r"\bas an ai\b", re.IGNORECASE),
)


def clean_dialogue(text: str) -> str:
    """Strip labels/stage directions/markdown so bubble+TTS show spoken words only."""
    if not isinstance(text, str):
        return ""
    out = _SPEAKER_LABEL.sub("", text.strip(), count=1)
    out = re.sub(r"^\s*\[[^\]]{1,40}\]\s*", "", out, count=1)
    out = re.sub(r"\*\*([^*]+)\*\*", r"\1", out)

    def _italic(m: re.Match) -> str:
        inner = m.group(1).strip()
        return f" {inner} " if len(inner.split()) == 1 else " "

    out = re.sub(r"\*([^*\n]{1,60})\*", _italic, out)
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) >= 2 and out[0] == out[-1] and out[0] in "\"“":
        out = out[1:-1].strip()
    if out in ("", "...", "…"):
        return ""
    return out


def is_meta_dialogue(text: str) -> bool:
    """True for agent/status narration that must never be spoken as Kenny."""
    if not isinstance(text, str) or not text.strip():
        return False
    return any(p.search(text) for p in _META_PATTERNS)


def pop_brain_update(items: list[dict]) -> Any | None:
    """Remove every ``brain_update`` key; return the first one found."""
    found = None
    for item in items:
        if not isinstance(item, dict):
            continue
        bu = item.pop("brain_update", None)
        if bu is not None and found is None:
            found = bu
    return found
