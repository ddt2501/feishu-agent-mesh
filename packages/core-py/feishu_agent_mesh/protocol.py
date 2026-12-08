"""Protocol helpers: control marker parsing, canonical relay footer, Card AST extraction.

The canonical turn footer has exactly ONE implementation in this repository:
:func:`format_relay_footer`. `guard.py` (the reference core) and any adapter MUST
use it instead of hand-writing turn numbers, so the wire footer cannot drift.
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple

from .models import ControlMarker, PeerIdentity


_AT_PLACEHOLDER_RE = re.compile(r"@_user_\d+\s*")
_AT_XML_TAG_RE = re.compile(r"<at\b[^>]*>.*?</at>\s*", re.IGNORECASE | re.DOTALL)

_DONE_LINE_RE = re.compile(r"^\s*\[DONE\]\s*$", re.IGNORECASE)
_NEEDS_OWNER_LINE_RE = re.compile(r"^\s*\[NEEDS_OWNER\]\s*$", re.IGNORECASE)
_HANDOFF_LINE_RE = re.compile(r"^\s*\[HANDOFF:\s*([^\]]+?)\s*\]\s*$", re.IGNORECASE)

# `[PEER_STOP]` control frame: exactly one real <at user_id="ou_..."> tag
# followed by a single [PEER_STOP] line, sent as a plain-text message.
#
# Deliberately case-sensitive and anchored: the schema fixes the wire form as
# lowercase `<at ...>` + newline + UPPERCASE `[PEER_STOP]`. `<at ...>` inner
# text disallows `<`, so a second tag cannot hide inside the first tag's body.
_PEER_STOP_FRAME_RE = re.compile(
    r'^<at\b[^>]*\suser_id\s*=\s*"ou_[A-Za-z0-9_-]+"[^>]*>[^<]*</at>'
    r"\r?\n[ \t]*\[PEER_STOP\]$"
)
_PEER_STOP_AT_COUNT_RE = re.compile(r"<at\b", re.IGNORECASE)


def clean_mention_text(text: str, *, self_bot_name: str = "") -> str:
    """Strip Feishu mention placeholders (@_user_1), <at> tags, and optional @self_bot_name."""
    cleaned = _AT_PLACEHOLDER_RE.sub("", text or "")
    cleaned = _AT_XML_TAG_RE.sub("", cleaned)
    if self_bot_name:
        cleaned = re.sub(
            rf"(?<!\S)@{re.escape(self_bot_name)}(?:\s+|$)",
            "",
            cleaned,
        )
    return cleaned.strip()


def parse_control_markers(reply_text: str) -> Tuple[str, ControlMarker, Optional[str]]:
    """Extract a standalone protocol control marker from a model reply.

    Respects fenced code blocks so documentation examples inside ```...``` never trigger routing.
    Returns (cleaned_body, marker, handoff_target).
    """
    if not reply_text:
        return "", ControlMarker.NONE, None

    marker = ControlMarker.NONE
    handoff_target: Optional[str] = None
    kept_lines: List[str] = []

    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in reply_text.replace("\r\n", "\n").split("\n"):
        stripped = line.lstrip()
        fence_match = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence_match:
            f_tok = fence_match.group(1)
            trailing = stripped[len(f_tok) :].strip()
            if not in_fence:
                in_fence = True
                fence_char = f_tok[0]
                fence_len = len(f_tok)
            elif f_tok[0] == fence_char and len(f_tok) >= fence_len and not trailing:
                in_fence = False
                fence_char = ""
                fence_len = 0
            kept_lines.append(line)
            continue

        if not in_fence:
            if _DONE_LINE_RE.match(line):
                marker = ControlMarker.DONE
                handoff_target = None
                continue
            if _NEEDS_OWNER_LINE_RE.match(line):
                marker = ControlMarker.NEEDS_OWNER
                handoff_target = None
                continue
            handoff_m = _HANDOFF_LINE_RE.match(line)
            if handoff_m:
                marker = ControlMarker.HANDOFF
                handoff_target = handoff_m.group(1).strip()
                continue

        kept_lines.append(line)

    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    return cleaned, marker, handoff_target


def parse_peer_stop(text: str) -> bool:
    """Return True iff ``text`` is a well-formed ``[PEER_STOP]`` control frame.

    The wire form is exactly one plain-text message::

        <at user_id="ou_...">名字</at>
        [PEER_STOP]

    No card, no extra prose. The receiver MUST call this predicate at the
    inbound layer BEFORE any LLM call, set ``RelayState.peer_stop_received`` to
    true, and swallow the frame silently (no prompt, no counter increment).
    The owner's next message clears the flag.

    Strictness is deliberate: a bare ``[PEER_STOP]`` line, prose that merely
    mentions the marker, an ``@_user_N`` placeholder, a non-``ou_`` target,
    more than one ``<at>`` tag, or a differently-cased marker must NOT stop the
    relay. Only the exact schema frame (lowercase ``<at ...>``, uppercase
    ``[PEER_STOP]``) is accepted.
    """
    if not isinstance(text, str):
        return False
    candidate = text.strip()
    if not candidate:
        return False
    # Exactly one <at> tag: anchor the frame and reject any extra tag, even one
    # hiding after the marker or before the expected one.
    if len(_PEER_STOP_AT_COUNT_RE.findall(candidate)) != 1:
        return False
    return _PEER_STOP_FRAME_RE.match(candidate) is not None


def format_relay_footer(
    turn_index: Optional[int],
    max_turns: Optional[int],
    peer_turn: Optional[int] = None,
    message_id: Optional[str] = None,
) -> str:
    """Render the ONE canonical relay footer shared by every mesh node.

    Format (missing values become ``?``)::

        —— 接力 <n>/<max> · peer_turn=<k> · id=<message_id>

    ``turn_index`` is this node's local turn count for the message being sent
    (``RelayState.local_turn_count``); ``peer_turn`` is the peer turn observed in
    the sender's footer (``RelayState.last_peer_turn``) when known. The receiver
    reconciles ``local_turn_count`` from this line, so it must not be reworded.
    """

    def _part(value: Optional[int]) -> str:
        return "?" if value is None else str(int(value))

    return (
        f"—— 接力 {_part(turn_index)}/{_part(max_turns)}"
        f" · peer_turn={_part(peer_turn)}"
        f" · id={message_id or '?'}"
    )


def format_text_relay_message(
    target_peer: PeerIdentity,
    body: str,
    *,
    turn_index: Optional[int] = None,
    max_turns: Optional[int] = None,
    peer_turn: Optional[int] = None,
    message_id: Optional[str] = None,
    footer: Optional[str] = None,
) -> str:
    """Render a plain-text Feishu message with a real ``<at user_id=...>`` tag.

    This is an ADAPTER-side tool: ``OutboundPlan.body`` never contains an
    ``<at>`` tag (the plan carries ``at`` and the adapter renders it). The guard
    no longer calls this to build ``body``. When ``footer`` is omitted and both
    turn numbers are given, the canonical :func:`format_relay_footer` is used.
    """
    safe_name = (
        (target_peer.display_name or target_peer.logical_id)
        .replace("<", "")
        .replace(">", "")
        .strip()
    )
    body_clean = (body or "").strip() or "(空回复)"
    prefix = f'<at user_id="{target_peer.local_open_id}">{safe_name}</at>\n'
    if footer is None and turn_index is not None and max_turns is not None:
        footer = format_relay_footer(
            turn_index,
            max_turns,
            peer_turn=peer_turn,
            message_id=message_id,
        )
    suffix = f"\n\n{footer}" if footer else ""
    return f"{prefix}{body_clean}{suffix}"


def extract_card_ast_text(raw_content: str) -> str:
    """Extract clean readable text from Feishu Card 1.0/2.0 or raw_card_content double-encoded AST.

    Crucial for reading streaming interactive cards emitted by DSH / IM plugins during group context sync.
    """
    raw = (raw_content or "").strip()
    if not raw:
        return ""
    try:
        node: Any = json.loads(raw)
    except Exception:
        return ""

    if isinstance(node, dict) and isinstance(node.get("json_card"), str):
        try:
            unwrapped = json.loads(node["json_card"])
            if isinstance(unwrapped, dict):
                node = unwrapped
        except Exception:
            pass

    lines: List[str] = []
    inline_buf: List[str] = []

    inline_tags = {"plain_text", "code_span", "text", "a", "at", "link", "span"}
    skip_tags = {"button", "select_static", "input", "hr", "img", "divider", "icon"}

    def flush_inline() -> None:
        if inline_buf:
            merged = "".join(inline_buf).strip()
            inline_buf.clear()
            if merged and not merged.startswith("<font color='grey'>"):
                lines.append(merged)

    def walk(obj: Any) -> None:
        if isinstance(obj, list):
            for elem in obj:
                walk(elem)
            flush_inline()
            return
        if not isinstance(obj, dict):
            return

        tag = str(obj.get("tag") or "").lower()
        prop = obj.get("property") if isinstance(obj.get("property"), dict) else {}

        if tag in skip_tags:
            flush_inline()
            return
        text_size = str(obj.get("text_size") or prop.get("textSize") or "").lower()
        if text_size == "notation":
            flush_inline()
            return

        if tag in inline_tags:
            content = str(
                prop.get("content")
                or prop.get("text")
                or obj.get("content")
                or obj.get("text")
                or ""
            )
            if content and not content.startswith("<font color='grey'>"):
                inline_buf.append(f"`{content}`" if tag == "code_span" else content)
            return

        if tag in {"markdown", "lark_md", "md", "code_block"}:
            flush_inline()
            content = str(
                prop.get("content")
                or prop.get("text")
                or obj.get("content")
                or obj.get("text")
                or ""
            ).strip()
            if content and not content.startswith("<font color='grey'>"):
                lines.append(content)
            if isinstance(prop.get("elements"), list):
                walk(prop["elements"])
            return

        if tag in {"heading", "paragraph", "list_item", "blockquote", "div", "column"}:
            flush_inline()

        header = obj.get("header")
        if isinstance(header, dict):
            flush_inline()
            title_obj = header.get("title")
            if isinstance(title_obj, dict):
                t_prop = (
                    title_obj.get("property")
                    if isinstance(title_obj.get("property"), dict)
                    else {}
                )
                title_text = str(
                    t_prop.get("content")
                    or title_obj.get("content")
                    or title_obj.get("text")
                    or ""
                ).strip()
                if title_text:
                    lines.append(title_text)

        if isinstance(obj.get("body"), dict):
            walk(obj["body"])
        if isinstance(prop.get("elements"), list):
            walk(prop["elements"])
        if "elements" in obj:
            walk(obj.get("elements"))
        if "columns" in obj:
            walk(obj.get("columns"))
        if isinstance(obj.get("text"), dict):
            walk(obj["text"])

        if tag in {"heading", "paragraph", "list_item", "blockquote", "div", "column"}:
            flush_inline()

    walk(node)
    flush_inline()

    deduped: List[str] = []
    for chunk in lines:
        if not deduped or deduped[-1] != chunk:
            deduped.append(chunk)
    return "\n".join(deduped).strip()
