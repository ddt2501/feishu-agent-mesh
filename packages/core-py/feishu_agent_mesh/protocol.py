"""Protocol helpers: control marker parsing, canonical relay footer, Card AST extraction.

The canonical turn footer has exactly ONE implementation in this repository:
:func:`format_relay_footer`. `guard.py` (the reference core) and any adapter MUST
use it instead of hand-writing turn numbers, so the wire footer cannot drift.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, List, Mapping, Optional, Tuple

from .contract import AT_TAG_PATTERN, USER_PLACEHOLDER_PATTERN
from .models import ControlMarker, PeerIdentity


# Cleaners are DERIVED from the contract's single-source patterns: the checker
# (`contract.check_outbound_plan_semantics`) and the cleaner (`clean_mention_text`)
# can never disagree about what counts as mention residue again.
_AT_TAG_CLOSED_RE = re.compile(
    AT_TAG_PATTERN + r"[^>]*>.*?</at>\s*", re.IGNORECASE | re.DOTALL
)
# Residual/unclosed `<at ...>` (including bare `<at>` / `<at/>`) after the
# closed-tag pass above: consume to the next `>` (or end of line) so the tag
# itself is removed without swallowing the following prose.
_AT_TAG_RESIDUAL_RE = re.compile(AT_TAG_PATTERN + r"[^>\n]*>?\s*", re.IGNORECASE)
_USER_PLACEHOLDER_RE = re.compile(
    USER_PLACEHOLDER_PATTERN + r"\s*", re.IGNORECASE
)

_DONE_LINE_RE = re.compile(r"\A\s*\[DONE\]\s*\Z", re.IGNORECASE)
_NEEDS_OWNER_LINE_RE = re.compile(r"\A\s*\[NEEDS_OWNER\]\s*\Z", re.IGNORECASE)
_HANDOFF_LINE_RE = re.compile(
    r"\A\s*\[HANDOFF:\s*([^\]]+?)\s*\]\s*\Z", re.IGNORECASE
)

# `[PEER_STOP]` control frame, OUTBOUND form: exactly one literal
# <at user_id="ou_...">名字</at> tag followed by a single [PEER_STOP] line, sent
# as plain text.
#
# Deliberately case-sensitive and anchored: the schema fixes the wire form as
# lowercase `<at ...>` + newline + UPPERCASE `[PEER_STOP]`. The attributes and
# the tag body may not contain a newline, so a second tag cannot hide inside the
# first tag's body/attributes.
_PEER_STOP_FRAME_RE = re.compile(
    r'\A<at[ \t]+user_id="(ou_[A-Za-z0-9_-]+)">[^<\r\n]+</at>'
    r"\n[ \t]*\[PEER_STOP\]\Z"
)
_PEER_STOP_AT_COUNT_RE = re.compile(AT_TAG_PATTERN, re.IGNORECASE)
_OU_OPEN_ID_RE = re.compile(r"ou_[A-Za-z0-9_-]+")


def _strip_mention_residue(text: str) -> str:
    """Strip closed tags, then unclosed/tag fragments, then placeholders."""
    cleaned = _AT_TAG_CLOSED_RE.sub("", text or "")
    cleaned = _AT_TAG_RESIDUAL_RE.sub("", cleaned)
    return _USER_PLACEHOLDER_RE.sub("", cleaned)


def clean_mention_text(text: str, *, self_bot_name: str = "") -> str:
    """Strip Feishu mention placeholders (@_user_1), <at> tags, and optional @self_bot_name."""
    cleaned = _strip_mention_residue(text)
    if self_bot_name:
        cleaned = re.sub(
            rf"(?<!\S)@{re.escape(self_bot_name)}(?:\s+|\Z)",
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
        fence_match = re.match(r"\A(`{3,}|~{3,})", stripped)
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


def _mention_open_id(mention: Any) -> Optional[str]:
    """Extract the resolved ``ou_...`` id from a Mention or a Feishu mention item."""
    if isinstance(mention, Mapping):
        open_id = mention.get("open_id")
        if isinstance(open_id, str):
            return open_id
        nested = mention.get("id")
        if isinstance(nested, Mapping):
            nested_open_id = nested.get("open_id")
            if isinstance(nested_open_id, str):
                return nested_open_id
        return None
    open_id = getattr(mention, "open_id", None)
    return open_id if isinstance(open_id, str) else None


def _normalized_mentions(mentions: Any) -> List[Any]:
    if mentions is None or isinstance(mentions, str):
        return []
    if isinstance(mentions, Mapping):
        return [mentions]
    try:
        return list(mentions)
    except TypeError:
        return []


def _mentions_authorize_peer_stop(
    mentions: Any, self_open_id: Optional[str]
) -> bool:
    """True when the inbound mention list resolves to the intended stop target.

    With ``self_open_id`` the event must mention this exact ``ou_...`` id. With
    no ``self_open_id`` the frame is accepted only when exactly one mention is
    present and it resolves to a single ``ou_...`` id (never ``cli_...``), so a
    bare ``@_user_1`` cannot stop the relay without a resolved target.
    """
    items = _normalized_mentions(mentions)
    ids = [open_id for open_id in (_mention_open_id(item) for item in items) if open_id]
    if self_open_id is not None:
        if (
            not isinstance(self_open_id, str)
            or _OU_OPEN_ID_RE.fullmatch(self_open_id) is None
        ):
            return False
        return self_open_id in ids
    return (
        len(items) == 1
        and len(ids) == 1
        and _OU_OPEN_ID_RE.fullmatch(ids[0]) is not None
    )


def _is_mention_residue_only(text: str) -> bool:
    return not _strip_mention_residue(text).strip()


def parse_peer_stop(
    text: str,
    mentions: Optional[Iterable[Any]] = None,
    self_open_id: Optional[str] = None,
) -> bool:
    """Return True iff ``text`` is a well-formed ``[PEER_STOP]`` control frame.

    Two wire forms are accepted, because Feishu rewrites the outbound tag before
    the receiver sees it:

    1. **Outbound / raw XML form** — exactly one real tag, no extra prose::

           <at user_id="ou_...">名字</at>
           [PEER_STOP]

       Strict: lowercase ``<at`` with only ``user_id="ou_..."``, a non-empty
       single-line body, one tag, uppercase ``[PEER_STOP]`` on the last line.
       When ``self_open_id`` is given it MUST equal the tag's ``user_id`` (a
       stop frame addressed to Peer C must not stop Peer B).

    2. **Feishu inbound form** — ``im.message.receive_v1`` replaces that tag
       with an ``@_user_N`` placeholder, so the event text is usually::

           @_user_1
           [PEER_STOP]

       with the resolved target in ``event.message.mentions[]``. This form is
       accepted only when the last line is exactly ``[PEER_STOP]``, the lines
       before it are mention residue only, and the ``mentions`` list resolves
       to ``self_open_id`` (or, when no ``self_open_id`` is given, to exactly
       one mention whose id is ``ou_...``). An unresolved ``@_user_1`` with no
       matching mention, a ``cli_...`` target, prose before the marker, or any
       line after it is rejected.

    The receiver MUST call this predicate at the inbound layer BEFORE any LLM
    call, set ``RelayState.peer_stop_received`` to true, and swallow the frame
    silently (no prompt, no counter increment). The owner's next message clears
    the flag.
    """
    if not isinstance(text, str):
        return False
    candidate = text.strip().replace("\r\n", "\n").replace("\r", "\n")
    if not candidate:
        return False
    # Exactly one <at> tag is allowed, and a malformed/extra one never falls
    # back to the mention form (otherwise a forged tag could be ignored).
    at_tags = _PEER_STOP_AT_COUNT_RE.findall(candidate)
    if len(at_tags) > 1:
        return False
    frame = _PEER_STOP_FRAME_RE.match(candidate)
    if frame is not None:
        if self_open_id is not None and frame.group(1) != self_open_id:
            return False
        return True
    if at_tags:
        return False

    # Feishu inbound form: last line is the marker, mention residue before it.
    lines = candidate.split("\n")
    if lines[-1].strip() != "[PEER_STOP]":
        return False
    if not _is_mention_residue_only("\n".join(lines[:-1])):
        return False
    return _mentions_authorize_peer_stop(mentions, self_open_id)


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
