"""Protocol helpers: control marker parsing, canonical relay footer, Card AST extraction.

The canonical turn footer has exactly ONE implementation in this repository:
:func:`format_relay_footer`. `guard.py` (the reference core) and any adapter MUST
use it instead of hand-writing turn numbers, so the wire footer cannot drift.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, List, Mapping, Optional, Tuple

from .contract import AT_TAG_PATTERN, USER_PLACEHOLDER_PATTERN
from .models import AtTarget, ControlMarker, OutboundPlan, PeerIdentity


MAX_TEXT_RELAY_CHARS = 4000
MAX_CARD_WALK_DEPTH = 64
MAX_LIST_INDENT_LEVEL = 8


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
_OU_OPEN_ID_RE = re.compile(r"\Aou_[A-Za-z0-9_-]+\Z")
_FENCE_RE = re.compile(r"\A(`{3,}|~{3,})")
_RELAY_FOOTER_RE = re.compile(
    r"\A——\s*接力\s+([^\s/]+)\s*/\s*(\S+)\s*·\s*peer_turn=(\S+)\s*·\s*id=(.*)\Z"
)
_DIGITS_RE = re.compile(r"\A[0-9]{1,9}\Z")
_MAX_FOOTER_MESSAGE_ID_CHARS = 128


@dataclass(frozen=True)
class ParsedRelayFooter:
    """Structured representation of the canonical mesh relay footer."""

    turn_index: int
    max_turns: Optional[int]
    peer_turn: Optional[int]
    message_id: Optional[str]


def _strip_mention_residue(text: str) -> str:
    """Strip closed tags, then unclosed/tag fragments, then placeholders."""
    cleaned = text or ""
    if "</at>" in cleaned.lower():
        cleaned = _AT_TAG_CLOSED_RE.sub("", cleaned)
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


def _annotate_fenced_lines(text: str) -> List[Tuple[str, bool]]:
    """Split ``text`` into ``(line, in_fence)`` pairs respecting CommonMark fences.

    A single-line backtick code span (``marker[0] == "`"`` and another ``"`"``
    appears in the trailing text on the same line) does NOT open a fenced block.
    """
    annotated: List[Tuple[str, bool]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for line in normalized.split("\n"):
        stripped = line.lstrip()
        fence_match = _FENCE_RE.match(stripped)
        if fence_match:
            f_tok = fence_match.group(1)
            trailing = stripped[len(f_tok) :].strip()
            if not in_fence:
                if f_tok[0] == "`" and "`" in trailing:
                    annotated.append((line, False))
                    continue
                in_fence = True
                fence_char = f_tok[0]
                fence_len = len(f_tok)
                annotated.append((line, True))
                continue
            if f_tok[0] == fence_char and len(f_tok) >= fence_len and not trailing:
                in_fence = False
                fence_char = ""
                fence_len = 0
                annotated.append((line, True))
                continue
        annotated.append((line, in_fence))
    return annotated


def parse_control_markers(reply_text: str) -> Tuple[str, ControlMarker, Optional[str]]:
    """Extract a standalone protocol control marker from a model reply.

    Enforces RFC-001 §5.1: a marker only triggers when it is the LAST
    standalone non-empty line outside fenced code blocks. Markers buried
    mid-body or inside fences do not trigger and remain in the body.
    Returns (cleaned_body, marker, handoff_target).
    """
    if not reply_text:
        return "", ControlMarker.NONE, None

    annotated = _annotate_fenced_lines(reply_text)
    last_non_empty_idx: Optional[int] = None
    for idx in range(len(annotated) - 1, -1, -1):
        if annotated[idx][0].strip():
            last_non_empty_idx = idx
            break

    marker = ControlMarker.NONE
    handoff_target: Optional[str] = None
    drop_idx: Optional[int] = None

    if last_non_empty_idx is not None and not annotated[last_non_empty_idx][1]:
        candidate = annotated[last_non_empty_idx][0]
        if _DONE_LINE_RE.match(candidate):
            marker = ControlMarker.DONE
            drop_idx = last_non_empty_idx
        elif _NEEDS_OWNER_LINE_RE.match(candidate):
            marker = ControlMarker.NEEDS_OWNER
            drop_idx = last_non_empty_idx
        else:
            handoff_m = _HANDOFF_LINE_RE.match(candidate)
            if handoff_m:
                marker = ControlMarker.HANDOFF
                handoff_target = handoff_m.group(1).strip()
                drop_idx = last_non_empty_idx

    kept_lines = [
        line for idx, (line, _) in enumerate(annotated) if idx != drop_idx
    ]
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


def parse_relay_footer(text: str) -> Optional[ParsedRelayFooter]:
    """Parse the bottom-most canonical relay footer outside fenced code blocks."""
    if not isinstance(text, str) or not text:
        return None
    for line, in_fence in reversed(_annotate_fenced_lines(text)):
        if in_fence:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        match = _RELAY_FOOTER_RE.match(stripped)
        if match is None:
            continue

        turn_raw, max_raw, peer_raw, id_raw = (
            match.group(1),
            match.group(2),
            match.group(3),
            match.group(4).strip(),
        )
        if _DIGITS_RE.match(turn_raw) is None:
            return None
        try:
            turn_index = int(turn_raw)

            if max_raw == "?":
                max_turns: Optional[int] = None
            elif _DIGITS_RE.match(max_raw) is not None:
                max_turns = int(max_raw)
                if max_turns < 1:
                    return None
            else:
                return None

            if peer_raw == "?":
                peer_turn: Optional[int] = None
            elif _DIGITS_RE.match(peer_raw) is not None:
                peer_turn = int(peer_raw)
            else:
                return None
        except ValueError:
            return None

        if not id_raw:
            return None
        message_id: Optional[str] = None if id_raw == "?" else id_raw

        return ParsedRelayFooter(
            turn_index=turn_index,
            max_turns=max_turns,
            peer_turn=peer_turn,
            message_id=message_id,
        )
    return None


def _validate_peer_open_id(target_peer: PeerIdentity) -> str:
    open_id = getattr(target_peer, "local_open_id", None)
    if not isinstance(open_id, str) or _OU_OPEN_ID_RE.match(open_id) is None:
        raise ValueError(
            f"target_peer.local_open_id must match \\Aou_[A-Za-z0-9_-]+\\Z, got {open_id!r}"
        )
    return open_id


def _safe_peer_display_name(target_peer: PeerIdentity) -> str:
    for candidate in (target_peer.display_name, target_peer.logical_id):
        if isinstance(candidate, str):
            cleaned = (
                candidate.replace("<", "")
                .replace(">", "")
                .replace("\r", "")
                .replace("\n", "")
                .strip()
            )
            if cleaned:
                return cleaned
    return "协作机器人"


def format_peer_stop_message(target_peer: PeerIdentity) -> str:
    """Render the exact outbound ``[PEER_STOP]`` wire frame for ``target_peer``."""
    open_id = _validate_peer_open_id(target_peer)
    safe_name = _safe_peer_display_name(target_peer)
    return f'<at user_id="{open_id}">{safe_name}</at>\n[PEER_STOP]'


def build_peer_stop_plan(target_peer: PeerIdentity) -> OutboundPlan:
    """Build a schema-valid ``OutboundPlan`` for a ``[PEER_STOP]`` frame."""
    open_id = _validate_peer_open_id(target_peer)
    safe_name = _safe_peer_display_name(target_peer)
    return OutboundPlan(
        delivery_mode="text_relay",
        body="[PEER_STOP]",
        at=AtTarget(open_id=open_id, display_name=safe_name),
        marker=ControlMarker.NONE,
        footer="",
        target_peer=target_peer,
    )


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

    safe_msg_id = (
        (message_id or "")
        .replace("\r", "")
        .replace("\n", "")
        .strip()[:_MAX_FOOTER_MESSAGE_ID_CHARS]
        if isinstance(message_id, str)
        else ""
    )

    return (
        f"—— 接力 {_part(turn_index)}/{_part(max_turns)}"
        f" · peer_turn={_part(peer_turn)}"
        f" · id={safe_msg_id or '?'}"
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
    safe_name = _safe_peer_display_name(target_peer)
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

    def _parse_list_level(raw_level: Any, fallback: int) -> int:
        if raw_level is None or isinstance(raw_level, bool):
            return max(0, min(MAX_LIST_INDENT_LEVEL, fallback))
        try:
            parsed = int(raw_level)
        except (TypeError, ValueError, OverflowError):
            return max(0, min(MAX_LIST_INDENT_LEVEL, fallback))
        return max(0, min(MAX_LIST_INDENT_LEVEL, parsed))

    def _preferred_list(prop: Mapping[str, Any], obj: Mapping[str, Any], key: str) -> Optional[List[Any]]:
        prop_val = prop.get(key)
        if isinstance(prop_val, list):
            return prop_val
        obj_val = obj.get(key)
        if isinstance(obj_val, list):
            return obj_val
        return None

    def walk_list_items(
        items: List[Any],
        *,
        list_type: str,
        default_level: int,
        depth: int,
    ) -> None:
        if depth > MAX_CARD_WALK_DEPTH:
            return
        base_level = max(0, min(MAX_LIST_INDENT_LEVEL, default_level))
        for idx, item in enumerate(items, start=1):
            flush_inline()
            if not isinstance(item, dict):
                if isinstance(item, str):
                    text_val = item.strip()
                    if text_val and not text_val.startswith("<font color='grey'>"):
                        indent = "  " * base_level
                        prefix = f"{idx}. " if list_type == "ol" else "- "
                        lines.append(f"{indent}{prefix}{text_val}")
                continue

            item_prop = item.get("property") if isinstance(item.get("property"), dict) else {}
            raw_item_level = (
                item_prop.get("level") if "level" in item_prop else item.get("level")
            )
            item_level = _parse_list_level(raw_item_level, base_level)
            indent = "  " * item_level

            if list_type == "ol":
                raw_order = (
                    item_prop.get("order") if "order" in item_prop else item.get("order")
                )
                if isinstance(raw_order, int) and not isinstance(raw_order, bool):
                    order_label = str(raw_order)
                elif isinstance(raw_order, str) and raw_order.strip():
                    order_label = raw_order.strip()
                else:
                    order_label = str(idx)
                prefix = f"{order_label}. "
            else:
                prefix = "- "

            start_idx = len(lines)
            item_tag = str(item.get("tag") or "").lower()
            item_elements = _preferred_list(item_prop, item, "elements")

            if item_tag == "list":
                walk(item, depth + 1, default_list_level=item_level)
            else:
                if item_tag in inline_tags or item_tag in {
                    "markdown",
                    "lark_md",
                    "md",
                    "code_block",
                }:
                    walk(item, depth + 1)
                    flush_inline()
                elif isinstance(item_elements, list):
                    walk(item_elements, depth + 1)
                    flush_inline()
                elif item_tag and item_tag != "list_item":
                    walk(item, depth + 1)
                    flush_inline()

                if len(lines) == start_idx:
                    text_node = (
                        item_prop.get("text")
                        if isinstance(item_prop.get("text"), dict)
                        else item.get("text")
                    )
                    if isinstance(text_node, dict):
                        walk(text_node, depth + 1)
                        flush_inline()
                    else:
                        raw_content = (
                            item_prop.get("content")
                            or item_prop.get("text")
                            or item.get("content")
                            or item.get("text")
                            or ""
                        )
                        if isinstance(raw_content, str):
                            content_str = raw_content.strip()
                            if content_str and not content_str.startswith("<font color='grey'>"):
                                lines.append(content_str)

            if len(lines) > start_idx:
                lines[start_idx] = f"{indent}{prefix}{lines[start_idx]}"

            nested_items = _preferred_list(item_prop, item, "items")
            if isinstance(nested_items, list) and nested_items:
                nested_type = str(
                    item_prop.get("type") or item.get("type") or list_type
                ).strip().lower()
                walk_list_items(
                    nested_items,
                    list_type=nested_type,
                    default_level=min(item_level + 1, MAX_LIST_INDENT_LEVEL),
                    depth=depth + 1,
                )

    def walk(obj: Any, depth: int = 0, *, default_list_level: int = 0) -> None:
        if depth > MAX_CARD_WALK_DEPTH:
            return
        if isinstance(obj, list):
            for elem in obj:
                walk(elem, depth + 1)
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
            elems = _preferred_list(prop, obj, "elements")
            if isinstance(elems, list):
                walk(elems, depth + 1)
            return

        if tag == "list":
            flush_inline()
            raw_list_level = (
                prop.get("level") if "level" in prop else obj.get("level")
            )
            list_level = _parse_list_level(raw_list_level, default_list_level)
            list_type = str(prop.get("type") or obj.get("type") or "ul").strip().lower()
            items = _preferred_list(prop, obj, "items")
            if isinstance(items, list):
                walk_list_items(
                    items,
                    list_type=list_type,
                    default_level=list_level,
                    depth=depth + 1,
                )
            else:
                elems = _preferred_list(prop, obj, "elements")
                if isinstance(elems, list):
                    walk(elems, depth + 1)
            flush_inline()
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
            walk(obj["body"], depth + 1)
        for key in ("elements", "items", "children", "rows", "cells", "columns"):
            if key == "items" and tag == "list_item":
                continue
            seq = _preferred_list(prop, obj, key)
            if isinstance(seq, list):
                walk(seq, depth + 1)
        if isinstance(obj.get("text"), dict):
            walk(obj["text"], depth + 1)

        if tag in {"heading", "paragraph", "list_item", "blockquote", "div", "column"}:
            flush_inline()

    walk(node, 0)
    flush_inline()

    deduped: List[str] = []
    for chunk in lines:
        if not deduped or deduped[-1] != chunk:
            deduped.append(chunk)
    return "\n".join(deduped).strip()
