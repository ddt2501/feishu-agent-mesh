"""Protocol helpers: control marker parsing, text relay formatting, and Card AST extraction."""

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


def format_text_relay_message(
    target_peer: PeerIdentity,
    body: str,
    *,
    turn_index: Optional[int] = None,
    max_turns: Optional[int] = None,
) -> str:
    """Format a plain-text Feishu message with a real <at user_id=...> tag to trigger a peer bot."""
    safe_name = (
        (target_peer.display_name or target_peer.logical_id)
        .replace("<", "")
        .replace(">", "")
        .strip()
    )
    body_clean = (body or "").strip() or "(空回复)"
    prefix = f'<at user_id="{target_peer.local_open_id}">{safe_name}</at>\n'
    footer = ""
    if turn_index is not None and max_turns is not None:
        footer = f"\n\n—— 群聊技术接力 {turn_index}/{max_turns} · 发 /stop 随时叫停"
    return f"{prefix}{body_clean}{footer}"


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
