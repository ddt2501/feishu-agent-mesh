"""Security & circuit-breaker state machine for Feishu multi-agent group relay."""

from __future__ import annotations

from typing import Optional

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
)
from .protocol import clean_mention_text, format_relay_footer, parse_control_markers


class MeshRelayGuard:
    """Enforces anti-loop, owner-activation, mandatory read-only lock, and dual-mode outbound routing."""

    def __init__(self, policy: RelayPolicy) -> None:
        self.policy = policy

    def is_self_sender(self, sender_id: str) -> bool:
        sid = (sender_id or "").strip()
        if not sid:
            return False
        return (
            (bool(self.policy.self_open_id) and sid == self.policy.self_open_id)
            or (bool(self.policy.self_app_id) and sid == self.policy.self_app_id)
        )

    def evaluate_inbound(
        self,
        msg: InboundMessage,
        state: RelayState,
        roster: PeerRoster,
    ) -> InboundDecision:
        """Decide whether to ignore, emergency-stop, run an owner turn, or run a locked peer turn."""
        if self.is_self_sender(msg.sender_id):
            return InboundDecision(action="ignore", reason="self_message")

        # Branch 1: Whitelisted human owner
        if msg.sender_id in self.policy.owner_open_ids:
            state.owner_activated = True
            text = (msg.text or "").strip()
            cmd_head = text.split(maxsplit=1)[0].lower() if text.startswith("/") else ""

            if cmd_head in {"/stop", "/pause"}:
                state.relay_enabled = False
                state.relay_turn_count = 0
                return InboundDecision(
                    action="emergency_stop",
                    reason="owner_emergency_stop",
                    force_read_only=True,
                )

            is_command = text.startswith("/") and not msg.has_images
            if not msg.mentioned_self and not is_command:
                return InboundDecision(action="ignore", reason="owner_not_addressed")
            if not text and not msg.has_images:
                return InboundDecision(action="ignore", reason="empty_owner_message")

            if not is_command:
                # Only whitelisted human owner turns reset the bot-to-bot circuit breaker
                state.relay_turn_count = 0

            return InboundDecision(
                action="owner_turn",
                reason="authorized_owner",
                force_read_only=False,
                allow_chat_media_mount=True,
                allow_outbound_images=True,
            )

        # Branch 2: Peer bot mention (must be silenced unless authorized + mentioned + active)
        if not msg.mentioned_self:
            return InboundDecision(action="ignore", reason="not_mentioned")

        sender_type = (msg.sender_type or "").strip().lower()
        is_bot = sender_type in {"app", "bot"}
        peer = roster.find_by_open_id(msg.sender_id) or roster.find_by_app_id(msg.sender_id)

        # Feishu app-sent events sometimes report cli_... app_id or empty sender_id while
        # the roster holds the single bound peer's ou_... open_id.
        if (
            peer is None
            and is_bot
            and state.owner_activated
            and (not msg.sender_id or msg.sender_id.startswith("cli_"))
        ):
            peer = roster.single_trusted_peer()

        if peer is None or not peer.trusted_for_relay:
            return InboundDecision(action="ignore", reason="unauthorized_peer")

        if not state.owner_activated:
            return InboundDecision(action="ignore", reason="group_not_owner_activated")

        if not state.relay_enabled:
            return InboundDecision(action="ignore", reason="relay_paused")

        if state.relay_turn_count >= state.relay_max_turns:
            return InboundDecision(action="ignore", reason="circuit_breaker_tripped")

        if not (msg.text or "").strip():
            return InboundDecision(action="ignore", reason="empty_peer_message")

        state.relay_turn_count += 1
        state.last_speaker_logical_id = peer.logical_id
        is_final = state.relay_turn_count >= state.relay_max_turns

        # HARD REDLINE: Peer-triggered turns MUST remain strictly read-only with no media exfil
        return InboundDecision(
            action="peer_turn",
            reason="authorized_peer_relay",
            force_read_only=True,
            allow_chat_media_mount=False,
            allow_outbound_images=False,
            peer=peer,
            turn_index=state.relay_turn_count,
            is_final_turn=is_final,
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

        # Determine next peer target
        next_peer: Optional[PeerIdentity] = None
        if marker == ControlMarker.HANDOFF and handoff_target:
            next_peer = roster.resolve_target(handoff_target)
            if next_peer is None or not next_peer.trusted_for_relay:
                return self._card_report(
                    body,
                    marker,
                    f"未在本地名册找到交接目标 `{handoff_target}`，已转交主人处理",
                    state,
                    turn_index,
                    message_id,
                )
        else:
            next_peer = incoming_peer or roster.single_trusted_peer()

        if next_peer is None or not next_peer.local_open_id:
            return self._card_report(
                body,
                marker,
                "未解析到下一棒伙伴，已转为向主人汇报",
                state,
                turn_index,
                message_id,
            )

        return OutboundPlan(
            delivery_mode="text_relay",
            body=body,
            # Runtime-only convenience for the guard; `to_wire()` never emits it.
            target_peer=next_peer,
            marker=marker,
            footer=self._canonical_footer(state, turn_index, message_id),
            at=AtTarget(
                open_id=next_peer.local_open_id,
                display_name=next_peer.display_name,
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
