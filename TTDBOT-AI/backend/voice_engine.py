"""Deterministic voice command parser, fuzzy pilgrim resolver, ambiguity detector,
and duplicate-execution guard for TTDBOT-AI.

Known commands are ALWAYS parsed locally and deterministically with zero AI calls
and zero personal data leaving the machine. Any optional AI fallback hook must be
explicitly enabled with user consent, and sensitive IDs are scrubbed before leaving.
"""

from __future__ import annotations

import difflib
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .security import scrub_sensitive_text

_WORD_NUMBERS = {
    "one": 1, "first": 1, "1st": 1,
    "two": 2, "second": 2, "2nd": 2,
    "three": 3, "third": 3, "3rd": 3,
    "four": 4, "fourth": 4, "4th": 4,
    "five": 5, "fifth": 5, "5th": 5,
    "six": 6, "sixth": 6, "6th": 6,
    "seven": 7, "seventh": 7, "7th": 7,
    "eight": 8, "eighth": 8, "8th": 8,
    "nine": 9, "ninth": 9, "9th": 9,
    "ten": 10, "tenth": 10, "10th": 10,
    "eleven": 11, "eleventh": 11, "11th": 11,
    "twelve": 12, "twelfth": 12, "12th": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20,
}

_COPY_FIELD_SYNONYMS = {
    "name": "full_name",
    "full name": "full_name",
    "pilgrim name": "full_name",
    "his name": "full_name",
    "her name": "full_name",
    "their name": "full_name",
    "age": "age",
    "gender": "gender",
    "sex": "gender",
    "id type": "id_type",
    "id proof": "id_type",
    "id document": "id_type",
    "id document type": "id_type",
    "identity type": "id_type",
    "identity document": "id_type",
    "identity document type": "id_type",
    "document type": "id_type",
    "proof type": "id_type",
    "gothram": "gothram",
    "gotram": "gothram",
    "notes": "notes",
    "group": "family_group_name",
    "family group": "family_group_name",
    # Sensitive fields: parsed explicitly so the UI always demands confirmation
    "id number": "id_number",
    "aadhaar": "id_number",
    "aadhaar number": "id_number",
    "aadhar": "id_number",
    "aadhar number": "id_number",
    "passport": "id_number",
    "passport number": "id_number",
    "pan": "id_number",
    "pan number": "id_number",
    "phone": "phone",
    "phone number": "phone",
    "mobile": "phone",
    "mobile number": "phone",
    "email": "email",
    "email address": "email",
}

_SENSITIVE_COPY_FIELDS = {"id_number", "phone", "email"}


@dataclass
class ParsedCommand:
    intent: str
    params: dict[str, Any] = field(default_factory=dict)
    raw_text: str = ""
    normalized_text: str = ""
    deterministic: bool = True
    requires_confirmation: bool = False
    ambiguous: bool = False
    candidates: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""
    duplicate_suppressed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "params": self.params,
            "raw_text": self.raw_text,
            "normalized_text": self.normalized_text,
            "deterministic": self.deterministic,
            "requires_confirmation": self.requires_confirmation,
            "ambiguous": self.ambiguous,
            "candidates": self.candidates,
            "message": self.message,
            "duplicate_suppressed": self.duplicate_suppressed,
        }


def _normalize(text: str) -> str:
    # Scrub accidental sensitive digits from transcripts immediately.
    safe = scrub_sensitive_text(text or "")
    s = safe.lower().strip()
    # Remove punctuation except apostrophes and hyphens inside words
    s = re.sub(r"[^a-z0-9\s'-]", " ", s)
    # Strip polite fillers at start/end
    s = re.sub(r"^(?:please|hey|ok|okay|can you|could you|would you|ttdbot|assistant)\s+", "", s)
    s = re.sub(r"\s+(?:please|now|thanks|thank you)$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _parse_number_token(token: str) -> Optional[int]:
    t = token.strip().lower()
    if t.isdigit():
        return int(t)
    m = re.fullmatch(r"(\d+)(?:st|nd|rd|th)", t)
    if m:
        return int(m.group(1))
    return _WORD_NUMBERS.get(t)


def match_pilgrim_by_name(query: str, pilgrims: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """Return (matches, is_ambiguous).

    Prefers exact match -> prefix/word match -> substring -> fuzzy match.
    """
    q = query.strip().lower()
    if not q or not pilgrims:
        return [], False

    exact = [p for p in pilgrims if p["full_name"].strip().lower() == q]
    if len(exact) == 1:
        return exact, False
    if len(exact) > 1:
        return exact, True

    # Full token match (e.g. "Rama Rao" matches "S. Rama Rao" or "Rama Rao Naidu")
    q_tokens = q.split()
    word_matches = []
    for p in pilgrims:
        p_name = p["full_name"].lower()
        p_tokens = re.findall(r"[a-z0-9]+", p_name)
        if all(any(pt == qt or pt.startswith(qt) for pt in p_tokens) for qt in q_tokens):
            word_matches.append(p)
    if len(word_matches) == 1:
        return word_matches, False
    if len(word_matches) > 1:
        return word_matches, True

    sub_matches = [p for p in pilgrims if q in p["full_name"].lower()]
    if len(sub_matches) == 1:
        return sub_matches, False
    if len(sub_matches) > 1:
        return sub_matches, True

    # Fuzzy match (only if reasonably close)
    scored: list[tuple[float, dict[str, Any]]] = []
    for p in pilgrims:
        ratio = difflib.SequenceMatcher(None, q, p["full_name"].lower()).ratio()
        if ratio >= 0.62:
            scored.append((ratio, p))
    if not scored:
        return [], False
    scored.sort(key=lambda item: item[0], reverse=True)
    top_score = scored[0][0]
    close = [p for s, p in scored if top_score - s <= 0.1]
    return close, len(close) > 1


def parse_command(raw_text: str, pilgrims: Optional[list[dict[str, Any]]] = None) -> ParsedCommand:
    """Parse a natural-language voice or text command deterministically."""
    scrubbed_raw = scrub_sensitive_text(raw_text or "").strip()
    norm = _normalize(raw_text)
    plist = pilgrims or []

    if not norm:
        return ParsedCommand(
            intent="empty",
            raw_text=scrubbed_raw,
            normalized_text="",
            message="I didn't catch a command. Try 'Next pilgrim' or 'Copy name'.",
        )

    # 1. Stop / cancel
    if norm in ("stop", "stop listening", "cancel", "quiet", "silence", "halt", "pause"):
        return ParsedCommand(
            intent="stop",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Stopping listening.",
        )

    # 2. Next / Previous
    if re.fullmatch(r"(?:next|go to next|show next|skip|move next)(?: pilgrim| person| member)?", norm):
        return ParsedCommand(
            intent="next_pilgrim",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Moving to the next pilgrim.",
        )
    if re.fullmatch(r"(?:previous|prev|back|go back|go to previous|show previous|last one)(?: pilgrim| person| member)?", norm):
        return ParsedCommand(
            intent="prev_pilgrim",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Moving to the previous pilgrim.",
        )

    # 3. First / Last pilgrim
    if re.fullmatch(r"(?:show|go to|open|select|move to)?\s*(?:the\s+)?(?:first|1st|number one|pilgrim one|pilgrim 1)(?: pilgrim| person| member)?", norm):
        return ParsedCommand(
            intent="goto_index",
            params={"index": 1},
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Showing the first pilgrim.",
        )
    if re.fullmatch(r"(?:show|go to|open|select|move to)\s+(?:the\s+)?last(?: pilgrim| person| member)?", norm):
        return ParsedCommand(
            intent="goto_last",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Showing the last pilgrim.",
        )

    # 4. Go to pilgrim N / Show pilgrim N / Show the Nth pilgrim
    m_idx = re.fullmatch(
        r"(?:go to|goto|show|open|select|jump to|move to)\s+(?:the\s+)?(?:pilgrim|person|member|number|no)?\s*([a-z0-9]+)(?:\s+(?:pilgrim|person|member))?",
        norm,
    )
    if m_idx:
        num = _parse_number_token(m_idx.group(1))
        if num is not None and num >= 1:
            return ParsedCommand(
                intent="goto_index",
                params={"index": num},
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=f"Jumping to pilgrim {num}.",
            )

    # 5. Copy All non-sensitive details
    if re.fullmatch(
        r"(?:copy|grab|get)\s+(?:all|all details|all info|all information|everything|non sensitive details|pilgrim details|details|full details)",
        norm,
    ):
        return ParsedCommand(
            intent="copy_all",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Ready to copy all non-sensitive details for the selected pilgrim.",
        )

    # 6. Copy specific field
    m_copy = re.fullmatch(
        r"(?:copy|grab|get)\s+(?:the\s+|current\s+|pilgrim'?s?\s+)?(.+)",
        norm,
    )
    if m_copy:
        target = m_copy.group(1).strip()
        # Ambiguous bare "copy id" or "copy number"
        if target in ("id", "identity", "document", "proof", "card"):
            return ParsedCommand(
                intent="clarify",
                ambiguous=True,
                raw_text=scrubbed_raw,
                normalized_text=norm,
                candidates=[
                    {"label": "Copy ID type (non-sensitive)", "command": "Copy ID type"},
                    {"label": "Copy ID number (requires confirmation)", "command": "Copy ID number"},
                ],
                message="Did you mean 'Copy ID type' or 'Copy ID number'?",
            )
        if target in _COPY_FIELD_SYNONYMS:
            field_name = _COPY_FIELD_SYNONYMS[target]
            is_sensitive = field_name in _SENSITIVE_COPY_FIELDS
            return ParsedCommand(
                intent="copy_field",
                params={"field": field_name, "sensitive": is_sensitive},
                requires_confirmation=is_sensitive,
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=(
                    f"Sensitive field '{field_name}' requires explicit confirmation before copying."
                    if is_sensitive
                    else f"Copying {field_name.replace('_', ' ')}."
                ),
            )
        # Check partial synonyms
        for syn, field_name in _COPY_FIELD_SYNONYMS.items():
            if syn in target:
                is_sensitive = field_name in _SENSITIVE_COPY_FIELDS
                return ParsedCommand(
                    intent="copy_field",
                    params={"field": field_name, "sensitive": is_sensitive},
                    requires_confirmation=is_sensitive,
                    raw_text=scrubbed_raw,
                    normalized_text=norm,
                    message=(
                        f"Sensitive field '{field_name}' requires explicit confirmation before copying."
                        if is_sensitive
                        else f"Copying {field_name.replace('_', ' ')}."
                    ),
                )
        return ParsedCommand(
            intent="clarify",
            ambiguous=True,
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message=f"I'm not sure which field '{target}' means. Try 'Copy name', 'Copy age', 'Copy gender', 'Copy ID type', or 'Copy all details'.",
        )

    # 7. Preferred dates & darshan slots
    if re.search(r"\b(?:preferred|primary|my|selected|backup|second|third|all)?\s*(?:darshan\s+)?dates?\b", norm) and not re.search(r"\bcopy\b", norm):
        return ParsedCommand(
            intent="show_dates",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Showing your preferred booking dates (not live availability).",
        )
    if re.search(r"\b(?:preferred|primary|my|selected|backup|darshan)?\s*(?:time\s+)?slots?\b", norm) and not re.search(r"\bcopy\b", norm):
        return ParsedCommand(
            intent="show_slots",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Showing your preferred darshan time slots (not live availability).",
        )

    # 8. Show / select / find pilgrim by name
    m_show = re.fullmatch(
        r"(?:show|find|select|open|go to|switch to|load|pick)\s+(?:me\s+)?(?:the\s+)?(?:pilgrim\s+)?(.+)",
        norm,
    )
    if m_show:
        query = m_show.group(1).strip()
        if query in ("pilgrims", "list", "everyone", "all pilgrims"):
            return ParsedCommand(
                intent="show_list",
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message="Showing all pilgrims.",
            )
        if not plist:
            return ParsedCommand(
                intent="select_by_name",
                params={"query": query},
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=f"No pilgrims are loaded to match '{query}'.",
            )
        matches, ambiguous = match_pilgrim_by_name(query, plist)
        if len(matches) == 1 and not ambiguous:
            p = matches[0]
            return ParsedCommand(
                intent="select_pilgrim",
                params={"pilgrim_id": p["id"], "full_name": p["full_name"]},
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=f"Selected {p['full_name']}.",
            )
        if len(matches) > 1:
            return ParsedCommand(
                intent="clarify",
                ambiguous=True,
                params={"query": query},
                candidates=[
                    {"pilgrim_id": p["id"], "full_name": p["full_name"], "age": p["age"], "family_group_name": p.get("family_group_name", "")}
                    for p in matches[:5]
                ],
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=f"Multiple pilgrims match '{query}'. Please pick one.",
            )
        return ParsedCommand(
            intent="not_found",
            params={"query": query},
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message=f"I couldn't find a pilgrim matching '{query}'.",
        )

    # 9. Bare name spoken? Check only if high-confidence match
    if plist and len(norm.split()) <= 4:
        matches, ambiguous = match_pilgrim_by_name(norm, plist)
        if len(matches) == 1 and not ambiguous:
            p = matches[0]
            return ParsedCommand(
                intent="select_pilgrim",
                params={"pilgrim_id": p["id"], "full_name": p["full_name"]},
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=f"Selected {p['full_name']}.",
            )
        if len(matches) > 1:
            return ParsedCommand(
                intent="clarify",
                ambiguous=True,
                candidates=[
                    {"pilgrim_id": p["id"], "full_name": p["full_name"], "age": p["age"]}
                    for p in matches[:5]
                ],
                raw_text=scrubbed_raw,
                normalized_text=norm,
                message=f"Multiple pilgrims match '{norm}'. Please clarify which one.",
            )

    # 10. Help / unknown
    if norm in ("help", "what can i say", "commands", "list commands"):
        return ParsedCommand(
            intent="help",
            raw_text=scrubbed_raw,
            normalized_text=norm,
            message="Try: 'Show the first pilgrim', 'Show Rama Rao', 'Next pilgrim', 'Copy name', 'Copy all details', 'Show my preferred date', or 'Stop'.",
        )

    return ParsedCommand(
        intent="unknown",
        raw_text=scrubbed_raw,
        normalized_text=norm,
        ambiguous=True,
        message=f"I didn't recognize '{scrubbed_raw}'. Say 'Help' for supported commands.",
    )


class CommandDeduplicator:
    """Suppresses duplicate execution from repeated speech-recognition final events."""

    def __init__(self, window_ms: int = 1800) -> None:
        self.window_ms = max(300, min(window_ms, 8000))
        self._last_key: str = ""
        self._last_ts: float = 0.0
        self._lock = threading.Lock()

    def set_window_ms(self, window_ms: int) -> None:
        with self._lock:
            self.window_ms = max(300, min(int(window_ms), 8000))

    def should_execute(self, command: ParsedCommand, now: Optional[float] = None) -> bool:
        if command.intent in ("empty", "unknown", "clarify", "not_found", "help"):
            return True
        if command.intent == "stop":
            return True
        ts = time.monotonic() if now is None else now
        key = f"{command.intent}:{sorted(command.params.items())}"
        with self._lock:
            elapsed_ms = (ts - self._last_ts) * 1000.0
            if key == self._last_key and elapsed_ms < self.window_ms:
                return False
            self._last_key = key
            self._last_ts = ts
            return True

    def reset(self) -> None:
        with self._lock:
            self._last_key = ""
            self._last_ts = 0.0
