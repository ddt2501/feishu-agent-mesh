"""Security & circuit-breaker state machine for Feishu multi-agent group relay."""

from __future__ import annotations

import re
from collections import deque
from typing import Deque, Optional, Set, Tuple

from .contract import check_outbound_plan_semantics
from .models import (
    AtTarget,
    ControlMarker,
    InboundDecision,
    InboundMessage,
    OutboundPlan,
    PeerIdentity,
    PeerRoster,
    RelayPolicy,
    RelayState,
    TrustLevel,
    _require_bool,
    _require_int,
)
from .protocol import (
    MAX_TEXT_RELAY_CHARS,
    _safe_peer_display_name,
    build_peer_stop_plan,
    clean_mention_text,
    format_relay_footer,
    parse_control_markers,
    parse_peer_stop,
    parse_relay_footer,
)


class MeshRelayGuard:
    """Enforces anti-loop, owner-activation, mandatory read-only lock, and dual-mode outbound routing."""

    def __init__(self, policy: RelayPolicy, *, max_dedup_cache: int = 1000) -> None:
        self.policy = policy
        self._max_dedup_cache = _require_int(
            "max_dedup_cache", max_dedup_cache, minimum=1
        )
        self._seen_message_order: Deque[str] = deque()
        self._seen_message_ids: Set[str] = set()

    def is_duplicate_message(self, message_id: str) -> bool:
        """Return True when ``message_id`` is already present in the bounded cache."""
        mid = message_id.strip() if isinstance(message_id, str) else ""
        if not mid:
            return False
        return mid in self._seen_message_ids

    def _record_message_id(self, message_id: str) -> None:
        mid = message_id.strip() if isinstance(message_id, str) else ""
        if not mid or mid in self._seen_message_ids:
            return
        if len(self._seen_message_order) >= self._max_dedup_cache:
            evicted = self._seen_message_order.popleft()
            self._seen_message_ids.discard(evicted)
        self._seen_message_order.append(mid)
        self._seen_message_ids.add(mid)

    def is_self_sender(self, sender_id: str) -> bool:
        sid = (sender_id or "").strip()
        if not sid:
            return False
        return (
            (bool(self.policy.self_open_id) and sid == self.policy.self_open_id)
            or (bool(self.policy.self_app_id) and sid == self.policy.self_app_id)
        )

    def classify_trust_level(
        self,
        msg: InboundMessage,
        state: RelayState,
        roster: PeerRoster,
    ) -> Tuple[TrustLevel, Optional[PeerIdentity]]:
        """Authoritatively classify sender trust level, ignoring caller-supplied ``msg.trust_level``."""
        if msg.sender_id in self.policy.owner_open_ids:
            return TrustLevel.OWNER, None

        sender_type = (
            msg.sender_type.value
            if hasattr(msg.sender_type, "value")
            else str(msg.sender_type or "")
        ).strip().lower()
        if sender_type in {"app", "bot"}:
            peer = roster.find_by_open_id(msg.sender_id) or roster.find_by_app_id(
                msg.sender_id
            )
            # Feishu app-sent events sometimes report cli_... app_id or empty sender_id while
            # the roster holds the single bound peer's ou_... open_id.
            if (
                peer is None
                and state.owner_activated
                and (not msg.sender_id or msg.sender_id.startswith("cli_"))
            ):
                candidate = roster.single_trusted_peer(msg.chat_id)
                if candidate is not None and (
                    not msg.sender_id
                    or not candidate.peer_app_id
                    or candidate.peer_app_id == msg.sender_id
                ):
                    peer = candidate
            if peer is not None and roster.is_peer_trusted_in_chat(peer, msg.chat_id):
                return TrustLevel.PEER_BOT, peer

        return TrustLevel.GROUP_MEMBER, None

    def set_auto_relay_enabled(
        self,
        actor_open_id: str,
        state: RelayState,
        enabled: bool,
        *,
        read_only_session_ready: bool,
    ) -> bool:
        """Owner-gated setter for ``RelayState.auto_relay_enabled``."""
        if actor_open_id not in self.policy.owner_open_ids:
            raise PermissionError(
                f"actor {actor_open_id!r} is not an authorized owner for auto_relay_enabled"
            )
        enabled_bool = _require_bool("enabled", enabled)
        ready_bool = _require_bool("read_only_session_ready", read_only_session_ready)
        if enabled_bool and not ready_bool:
            raise ValueError(
                "cannot enable auto_relay_enabled before read-only peer session is ready"
            )
        state.auto_relay_enabled = bool(enabled_bool)
        return state.auto_relay_enabled

    @staticmethod
    def reset_on_restart_or_config_change(state: RelayState) -> None:
        """Fail-closed helper: disable ``auto_relay_enabled`` on restart or config change."""
        state.auto_relay_enabled = False

    def evaluate_inbound(
        self,
        msg: InboundMessage,
        state: RelayState,
        roster: PeerRoster,
    ) -> InboundDecision:
        """Decide whether to ignore, emergency-stop, run an owner turn, or run a locked peer turn."""
        if msg.chat_id and state.chat_id and msg.chat_id != state.chat_id:
            raise ValueError(
                f"chat_id mismatch: inbound {msg.chat_id!r} != state {state.chat_id!r}"
            )

        if self.is_self_sender(msg.sender_id):
            return InboundDecision(
                action="ignore",
                reason="self_message",
                trust_level=TrustLevel.GROUP_MEMBER,
            )

        trust_level, peer = self.classify_trust_level(msg, state, roster)

        # message_id dedup BEFORE any state mutations, [PEER_STOP] handling, or LLM turns
        if self.is_duplicate_message(msg.message_id):
            return InboundDecision(
                action="ignore",
                reason="duplicate_message",
                trust_level=trust_level,
            )
        self._record_message_id(msg.message_id)

        # Pre-LLM / pre-circuit-breaker [PEER_STOP] intercept (after sender auth & dedup)
        content_type = (
            msg.content_type.value
            if hasattr(msg.content_type, "value")
            else str(msg.content_type or "")
        ).strip().lower()
        if (
            trust_level in {TrustLevel.OWNER, TrustLevel.PEER_BOT}
            and content_type == "text"
            and parse_peer_stop(
                msg.text,
                mentions=msg.mentions,
                self_open_id=self.policy.self_open_id or None,
            )
        ):
            state.peer_stop_received = True
            if self.policy.fail_closed_auto_relay_on_peer_stop:
                state.auto_relay_enabled = False
            return InboundDecision(
                action="ignore",
                reason="peer_stop_received",
                trust_level=trust_level,
            )

        # Branch 1: Whitelisted human owner
        if trust_level == TrustLevel.OWNER:
            state.owner_activated = True
            cleaned_text = clean_mention_text(
                msg.text or "", self_bot_name=self.policy.self_display_name
            )
            cmd_head = (
                cleaned_text.split(maxsplit=1)[0].lower()
                if cleaned_text.startswith("/")
                else ""
            )

            if cmd_head in {"/stop", "/pause"}:
                state.relay_enabled = False
                state.local_turn_count = 0
                state.last_peer_turn = None
                peer_stop_plans = [
                    build_peer_stop_plan(p)
                    for p in sorted(roster.peers.values(), key=lambda item: item.logical_id)
                    if roster.is_peer_trusted_in_chat(p, state.chat_id) and p.local_open_id
                ]
                return InboundDecision(
                    action="emergency_stop",
                    reason="owner_emergency_stop",
                    force_read_only=True,
                    trust_level=TrustLevel.OWNER,
                    peer_stop_plans=peer_stop_plans,
                )

            # Any non-/stop owner message clears peer_stop_received
            state.peer_stop_received = False

            is_command = cleaned_text.startswith("/") and not msg.has_images
            if not msg.mentioned_self and not is_command:
                return InboundDecision(
                    action="ignore",
                    reason="owner_not_addressed",
                    trust_level=TrustLevel.OWNER,
                )
            if not cleaned_text and not msg.has_images:
                return InboundDecision(
                    action="ignore",
                    reason="empty_owner_message",
                    trust_level=TrustLevel.OWNER,
                )

            if not is_command:
                # Only whitelisted human owner turns reset the bot-to-bot circuit breaker
                state.local_turn_count = 0
                state.last_peer_turn = None

            return InboundDecision(
                action="owner_turn",
                reason="authorized_owner",
                force_read_only=False,
                allow_chat_media_mount=True,
                allow_outbound_images=True,
                trust_level=TrustLevel.OWNER,
            )

        # Branch 2: Peer bot mention (must be silenced unless authorized + mentioned + active)
        if not msg.mentioned_self:
            return InboundDecision(
                action="ignore",
                reason="not_mentioned",
                trust_level=trust_level,
            )

        if trust_level != TrustLevel.PEER_BOT or peer is None:
            return InboundDecision(
                action="ignore",
                reason="unauthorized_peer",
                trust_level=trust_level,
            )

        if not state.owner_activated:
            return InboundDecision(
                action="ignore",
                reason="group_not_owner_activated",
                trust_level=trust_level,
            )

        if not state.relay_enabled:
            return InboundDecision(
                action="ignore",
                reason="relay_paused",
                trust_level=trust_level,
            )

        if state.peer_stop_received:
            return InboundDecision(
                action="ignore",
                reason="peer_stop_active",
                trust_level=trust_level,
            )

        if not state.auto_relay_enabled:
            return InboundDecision(
                action="ignore",
                reason="auto_relay_disabled",
                trust_level=trust_level,
            )

        if not (msg.text or "").strip():
            return InboundDecision(
                action="ignore",
                reason="empty_peer_message",
                trust_level=trust_level,
            )

        parsed_footer = parse_relay_footer(msg.text)
        if parsed_footer is not None:
            observed_turn = min(parsed_footer.turn_index, state.relay_max_turns)
            state.last_peer_turn = max(state.last_peer_turn or 0, observed_turn)

        if state.local_turn_count >= state.relay_max_turns:
            return InboundDecision(
                action="ignore",
                reason="circuit_breaker_tripped",
                trust_level=trust_level,
            )

        next_turn = state.local_turn_count + 1
        if parsed_footer is not None and parsed_footer.turn_index > next_turn:
            next_turn = min(parsed_footer.turn_index, state.relay_max_turns)

        state.local_turn_count = next_turn
        state.last_speaker_logical_id = peer.logical_id
        is_final = state.local_turn_count >= state.relay_max_turns

        # HARD REDLINE: Peer-triggered turns MUST remain strictly read-only with no media exfil
        return InboundDecision(
            action="peer_turn",
            reason="authorized_peer_relay",
            force_read_only=True,
            allow_chat_media_mount=False,
            allow_outbound_images=False,
            peer=peer,
            turn_index=state.local_turn_count,
            is_final_turn=is_final,
            trust_level=TrustLevel.PEER_BOT,
        )

    def plan_outbound(
        self,
        raw_reply: str,
        state: RelayState,
        roster: PeerRoster,
        *,
        incoming_peer: Optional[PeerIdentity],
        turn_index: int,
        message_id: Optional[str] = None,
    ) -> OutboundPlan:
        """Convert an agent's peer-turn output into a text relay or a Card report.

        The plan NEVER embeds an ``<at>`` tag in ``body``:

        * ``text_relay`` carries the target in ``at`` and the adapter renders
          ``<at user_id="{at.open_id}">{at.display_name}</at>``;
        * ``card_report`` carries no ``at`` and reports to the human owner.

        Every footer comes from the single canonical
        :func:`feishu_agent_mesh.protocol.format_relay_footer`; card reports
        prefix a human reason line. ``message_id``/``state.last_peer_turn`` fill
        the canonical ``id=``/``peer_turn=`` slots (``?`` when unknown).
        """
        cleaned, marker, handoff_target = parse_control_markers(raw_reply)
        # Strip any residual <at> / @_user_N mention so neither mode can leak a
        # tag into `body` (the card_report contract forbids it outright).
        body = clean_mention_text(cleaned) or "✅ 双方已达成共识，等待主人确认。"
        is_final_turn = turn_index >= state.relay_max_turns

        if not state.relay_enabled:
            return self._card_report(
                body, marker, "已按 /stop 暂停接力", state, turn_index, message_id
            )

        if state.peer_stop_received:
            return self._card_report(
                body,
                marker,
                "已收到对端 [PEER_STOP] 停火帧，停止接力",
                state,
                turn_index,
                message_id,
            )

        if not state.auto_relay_enabled:
            return self._card_report(
                body,
                marker,
                "只读门控未开启（auto_relay_enabled=false），已转为向主人汇报",
                state,
                turn_index,
                message_id,
            )

        if marker == ControlMarker.DONE:
            return self._card_report(
                body, marker, "双方已收敛，等待主人确认", state, turn_index, message_id
            )

        if marker == ControlMarker.NEEDS_OWNER:
            return self._card_report(
                body, marker, "等待主人拍板", state, turn_index, message_id
            )

        if is_final_turn:
            return self._card_report(
                body,
                marker,
                "已达熔断上限，等待主人拍板",
                state,
                turn_index,
                message_id,
            )

        # Determine next peer target respecting per-chat trust and overrides
        next_peer: Optional[PeerIdentity] = None
        if marker == ControlMarker.HANDOFF and handoff_target:
            next_peer = roster.resolve_target(handoff_target)
            if next_peer is None or not roster.is_peer_trusted_in_chat(
                next_peer, state.chat_id
            ):
                return self._card_report(
                    body,
                    marker,
                    f"未在本地名册找到交接目标 `{handoff_target}`，已转交主人处理",
                    state,
                    turn_index,
                    message_id,
                )
        else:
            if incoming_peer is not None and roster.is_peer_trusted_in_chat(
                incoming_peer, state.chat_id
            ):
                next_peer = incoming_peer
            if next_peer is None:
                next_peer = roster.default_peer_for_chat(state.chat_id)
            if next_peer is None and state.default_peer_logical_id:
                candidate = roster.resolve_target(state.default_peer_logical_id)
                if candidate is not None and roster.is_peer_trusted_in_chat(
                    candidate, state.chat_id
                ):
                    next_peer = candidate
            if next_peer is None:
                next_peer = roster.single_trusted_peer(state.chat_id)

        if next_peer is None or not next_peer.local_open_id:
            return self._card_report(
                body,
                marker,
                "未解析到下一棒伙伴，已转为向主人汇报",
                state,
                turn_index,
                message_id,
            )

        footer = self._canonical_footer(state, turn_index, message_id)
        safe_name = _safe_peer_display_name(next_peer)
        overhead = (
            len(f'<at user_id="{next_peer.local_open_id}">{safe_name}</at>\n')
            + len(f"\n\n{footer}")
        )
        trunc_notice = "\n…（超长已截断，完整内容请看 Git 仓库）"
        fallback_body = "（内容超长已截断，完整内容请看 Git 仓库）"
        if overhead >= MAX_TEXT_RELAY_CHARS or overhead + len(fallback_body) > MAX_TEXT_RELAY_CHARS:
            return self._card_report(
                body,
                marker,
                "接力元信息过长，已转为向主人汇报",
                state,
                turn_index,
                message_id,
            )
        if len(body) + overhead > MAX_TEXT_RELAY_CHARS:
            max_body_len = MAX_TEXT_RELAY_CHARS - overhead - len(trunc_notice)
            if max_body_len > 0:
                truncated = body[:max_body_len]
                # Strip any trailing incomplete tag/mention fragment created by the cut
                truncated = re.sub(r"(?:<[^>\s]*|@_[^\s]*|@)\Z", "", truncated)
                truncated = clean_mention_text(truncated).rstrip()
                body = (truncated + trunc_notice) if truncated else fallback_body
            else:
                body = fallback_body
            if check_outbound_plan_semantics({"body": body}):
                body = fallback_body

        return OutboundPlan(
            delivery_mode="text_relay",
            body=body,
            # Runtime-only convenience for the guard; `to_wire()` never emits it.
            target_peer=next_peer,
            marker=marker,
            footer=footer,
            at=AtTarget(
                open_id=next_peer.local_open_id,
                display_name=safe_name,
            ),
        )

    def _canonical_footer(
        self,
        state: RelayState,
        turn_index: int,
        message_id: Optional[str],
    ) -> str:
        """The one canonical turn footer; never hand-write turn numbers."""
        return format_relay_footer(
            turn_index,
            state.relay_max_turns,
            peer_turn=state.last_peer_turn,
            message_id=message_id,
        )

    def _card_report(
        self,
        body: str,
        marker: ControlMarker,
        reason: str,
        state: RelayState,
        turn_index: int,
        message_id: Optional[str],
    ) -> OutboundPlan:
        """Owner-facing Card plan: human reason first, canonical footer below."""
        footer = f"{reason}\n\n{self._canonical_footer(state, turn_index, message_id)}"
        return OutboundPlan(
            delivery_mode="card_report",
            body=body,
            marker=marker,
            footer=footer,
        )
