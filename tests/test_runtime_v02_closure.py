"""Comprehensive v0.2 runtime closure tests for feishu-agent-mesh."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "core-py"))

from feishu_agent_mesh import (  # noqa: E402
    ChatOverride,
    ControlMarker,
    DeliveryMode,
    InboundMessage,
    MAX_TEXT_RELAY_CHARS,
    MeshRelayGuard,
    PeerIdentity,
    PeerRoster,
    RelayPolicy,
    RelayState,
    TrustLevel,
    WireError,
    extract_card_ast_text,
    format_peer_stop_message,
    format_relay_footer,
    format_text_relay_message,
    from_wire,
    migrate_v01_peer_roster,
    migrate_v01_relay_state,
    parse_control_markers,
    parse_peer_stop,
    parse_relay_footer,
)


OWNER_ID = "ou_owner_agy_scope"
SELF_OPEN_ID = "ou_agy_self"
SELF_APP_ID = "cli_agy_node"
PEER_B_OPEN_ID = "ou_dsh_seen_by_agy"
PEER_B_APP_ID = "cli_dsh_node"
PEER_C_OPEN_ID = "ou_peer_c_local"
PEER_C_APP_ID = "cli_peer_c_node"
STRANGER_ID = "ou_random_member"
CHAT_ID = "oc_group_demo"


def _make_policy(*, fail_closed_on_peer_stop: bool = False) -> RelayPolicy:
    return RelayPolicy(
        self_logical_id="agy-kiminai",
        self_display_name="基米奈",
        self_app_id=SELF_APP_ID,
        self_open_id=SELF_OPEN_ID,
        owner_open_ids=(OWNER_ID,),
        default_max_turns=4,
        fail_closed_auto_relay_on_peer_stop=fail_closed_on_peer_stop,
    )


def _make_peer_b(*, trusted: bool = True) -> PeerIdentity:
    return PeerIdentity(
        logical_id="dsh-dafeiyu",
        display_name="大肥鱼",
        local_open_id=PEER_B_OPEN_ID,
        runtime="deepseek-harness",
        aliases=["DSH", "DeepSeek"],
        peer_app_id=PEER_B_APP_ID,
        trusted_for_relay=trusted,
    )


def _make_peer_c(*, trusted: bool = True) -> PeerIdentity:
    return PeerIdentity(
        logical_id="rev-reviewer",
        display_name="审校官",
        local_open_id=PEER_C_OPEN_ID,
        runtime="custom",
        aliases=["reviewer"],
        peer_app_id=PEER_C_APP_ID,
        trusted_for_relay=trusted,
    )


def _make_env(
    *,
    auto_relay: bool = True,
    owner_activated: bool = True,
    max_turns: int = 4,
    fail_closed_on_peer_stop: bool = False,
    max_dedup_cache: int = 1000,
    extra_peers: list[PeerIdentity] | None = None,
    chat_overrides: list[ChatOverride] | None = None,
):
    policy = _make_policy(fail_closed_on_peer_stop=fail_closed_on_peer_stop)
    guard = MeshRelayGuard(policy, max_dedup_cache=max_dedup_cache)
    roster = PeerRoster(
        self_app_id=SELF_APP_ID,
        chat_id=CHAT_ID,
        chat_overrides=chat_overrides,
    )
    peer_b = _make_peer_b()
    roster.register(peer_b)
    for extra in extra_peers or []:
        roster.register(extra)
    state = RelayState(
        chat_id=CHAT_ID,
        owner_activated=owner_activated,
        auto_relay_enabled=auto_relay,
        relay_max_turns=max_turns,
    )
    return guard, state, roster, peer_b


class TestPeerStopInboundAndSecurity(unittest.TestCase):
    def test_valid_outbound_and_inbound_peer_stop_frames(self) -> None:
        for idx, msg in enumerate(
            [
                InboundMessage(
                    CHAT_ID,
                    "om_stop_xml",
                    PEER_B_OPEN_ID,
                    "app",
                    f'<at user_id="{SELF_OPEN_ID}">基米奈</at>\n[PEER_STOP]',
                    True,
                ),
                InboundMessage(
                    CHAT_ID,
                    "om_stop_feishu",
                    PEER_B_OPEN_ID,
                    "app",
                    "@_user_1\n[PEER_STOP]",
                    True,
                    mentions=[
                        {"open_id": SELF_OPEN_ID, "is_bot": True, "name": "基米奈"}
                    ],
                ),
            ],
            start=1,
        ):
            with self.subTest(case=idx):
                guard, state, roster, peer_b = _make_env()
                d_stop = guard.evaluate_inbound(msg, state, roster)
                self.assertEqual(d_stop.action, "ignore")
                self.assertEqual(d_stop.reason, "peer_stop_received")
                self.assertEqual(d_stop.trust_level, TrustLevel.PEER_BOT)
                self.assertTrue(state.peer_stop_received)
                self.assertEqual(state.local_turn_count, 0)

                # Subsequent peer turn is blocked while peer_stop_received is active
                d_next = guard.evaluate_inbound(
                    InboundMessage(
                        CHAT_ID,
                        f"om_after_stop_{idx}",
                        PEER_B_OPEN_ID,
                        "app",
                        "继续接力",
                        True,
                    ),
                    state,
                    roster,
                )
                self.assertEqual(d_next.action, "ignore")
                self.assertEqual(d_next.reason, "peer_stop_active")
                self.assertEqual(state.local_turn_count, 0)

                # Outbound plan also degrades to card_report
                plan = guard.plan_outbound(
                    "收到回复",
                    state,
                    roster,
                    incoming_peer=peer_b,
                    turn_index=1,
                    message_id="om_out_after_stop",
                )
                self.assertEqual(plan.delivery_mode, DeliveryMode.CARD_REPORT)
                self.assertIn("[PEER_STOP]", plan.footer)

    def test_stranger_cannot_dos_with_peer_stop(self) -> None:
        guard, state, roster, _ = _make_env()
        stranger_stop = InboundMessage(
            CHAT_ID,
            "om_stranger_stop",
            STRANGER_ID,
            "user",
            "@_user_1\n[PEER_STOP]",
            True,
            mentions=[{"open_id": SELF_OPEN_ID, "is_bot": True, "name": "基米奈"}],
            trust_level="owner",  # spoofed caller trust_level must be ignored
        )
        decision = guard.evaluate_inbound(stranger_stop, state, roster)
        self.assertEqual(decision.action, "ignore")
        self.assertEqual(decision.reason, "unauthorized_peer")
        self.assertEqual(decision.trust_level, TrustLevel.GROUP_MEMBER)
        self.assertFalse(state.peer_stop_received)

    def test_interactive_card_containing_peer_stop_does_not_trigger(self) -> None:
        guard, state, roster, _ = _make_env()
        card_msg = InboundMessage(
            CHAT_ID,
            "om_card_stop",
            PEER_B_OPEN_ID,
            "app",
            f'<at user_id="{SELF_OPEN_ID}">基米奈</at>\n[PEER_STOP]',
            True,
            content_type="interactive",
            mentions=[{"open_id": SELF_OPEN_ID, "is_bot": True, "name": "基米奈"}],
        )
        decision = guard.evaluate_inbound(card_msg, state, roster)
        self.assertFalse(state.peer_stop_received)
        self.assertEqual(decision.action, "peer_turn")

    def test_peer_stop_targeting_peer_c_does_not_stop_peer_b(self) -> None:
        guard, state, roster, _ = _make_env()
        wrong_xml = InboundMessage(
            CHAT_ID,
            "om_stop_wrong_xml",
            PEER_B_OPEN_ID,
            "app",
            f'<at user_id="{PEER_C_OPEN_ID}">审校官</at>\n[PEER_STOP]',
            True,
        )
        d1 = guard.evaluate_inbound(wrong_xml, state, roster)
        self.assertFalse(state.peer_stop_received)
        self.assertNotEqual(d1.reason, "peer_stop_received")

        wrong_inbound = InboundMessage(
            CHAT_ID,
            "om_stop_wrong_inbound",
            PEER_B_OPEN_ID,
            "app",
            "@_user_1\n[PEER_STOP]",
            True,
            mentions=[{"open_id": PEER_C_OPEN_ID, "is_bot": True, "name": "审校官"}],
        )
        d2 = guard.evaluate_inbound(wrong_inbound, state, roster)
        self.assertFalse(state.peer_stop_received)
        self.assertNotEqual(d2.reason, "peer_stop_received")

    def test_fail_closed_auto_relay_on_peer_stop_and_owner_clear(self) -> None:
        guard, state, roster, _ = _make_env(fail_closed_on_peer_stop=True)
        self.assertTrue(state.auto_relay_enabled)

        d_stop = guard.evaluate_inbound(
            InboundMessage(
                CHAT_ID,
                "om_peer_stop_fc",
                PEER_B_OPEN_ID,
                "app",
                "@_user_1\n[PEER_STOP]",
                True,
                mentions=[{"open_id": SELF_OPEN_ID, "is_bot": True}],
            ),
            state,
            roster,
        )
        self.assertEqual(d_stop.reason, "peer_stop_received")
        self.assertTrue(state.peer_stop_received)
        self.assertFalse(state.auto_relay_enabled)

        # Next non-/stop owner message clears peer_stop_received (but auto_relay stays False)
        d_owner = guard.evaluate_inbound(
            InboundMessage(
                CHAT_ID,
                "om_owner_resume",
                OWNER_ID,
                "user",
                "@基米奈 继续看一下",
                True,
            ),
            state,
            roster,
        )
        self.assertEqual(d_owner.action, "owner_turn")
        self.assertFalse(state.peer_stop_received)
        self.assertFalse(state.auto_relay_enabled)


class TestEmergencyStopAndPeerStopPlans(unittest.TestCase):
    def test_owner_stop_and_dual_mention_stop_emit_valid_plans_for_trusted_peers(
        self,
    ) -> None:
        untrusted_peer = PeerIdentity(
            logical_id="untrusted-bot",
            display_name="未授信伙伴",
            local_open_id="ou_untrusted_bot",
            trusted_for_relay=False,
        )
        overridden_untrusted = _make_peer_c(trusted=True)
        for idx, text in enumerate(
            [
                "/stop",
                "@_user_1 @_user_2 /stop",
                "@基米奈 /stop",
            ],
            start=1,
        ):
            with self.subTest(text=text):
                guard, state, roster, peer_b = _make_env(
                    extra_peers=[overridden_untrusted, untrusted_peer],
                    chat_overrides=[
                        # Override applies to oc_other_chat only, so CHAT_ID keeps peer_b and peer_c trusted
                        ChatOverride(chat_id="oc_other_chat", trusted_for_relay=False),
                    ],
                )
                # Also untrust CHAT_ID via a dedicated chat_override roster (excludes peer_b)
                roster_chat_override = PeerRoster(
                    self_app_id=SELF_APP_ID,
                    chat_id=CHAT_ID,
                    chat_overrides=[
                        ChatOverride(chat_id=CHAT_ID, trusted_for_relay=False)
                    ],
                )
                roster_chat_override.register(peer_b)

                state.local_turn_count = 3
                state.last_peer_turn = 2
                decision = guard.evaluate_inbound(
                    InboundMessage(
                        CHAT_ID,
                        f"om_owner_stop_{idx}",
                        OWNER_ID,
                        "user",
                        text,
                        True,
                    ),
                    state,
                    roster,
                )
                self.assertEqual(decision.action, "emergency_stop")
                self.assertEqual(decision.reason, "owner_emergency_stop")
                self.assertFalse(state.relay_enabled)
                self.assertEqual(state.local_turn_count, 0)
                self.assertIsNone(state.last_peer_turn)

                # Only globally trusted peers in CHAT_ID (peer_b and peer_c, NOT untrusted_peer)
                self.assertEqual(len(decision.peer_stop_plans), 2)
                self.assertEqual(
                    [p.target_peer.logical_id for p in decision.peer_stop_plans],
                    ["dsh-dafeiyu", "rev-reviewer"],
                )
                for plan in decision.peer_stop_plans:
                    self.assertEqual(plan.delivery_mode, DeliveryMode.TEXT_RELAY)
                    self.assertEqual(plan.body, "[PEER_STOP]")
                    wire = plan.to_wire()
                    self.assertEqual(wire["delivery_mode"], "text_relay")
                    self.assertEqual(wire["body"], "[PEER_STOP]")
                    rendered = format_peer_stop_message(plan.target_peer)
                    self.assertTrue(
                        parse_peer_stop(
                            rendered, self_open_id=plan.target_peer.local_open_id
                        )
                    )

                # When chat_override disables relay for CHAT_ID, no peer_stop_plans emitted
                guard2, state2, _, _ = _make_env()
                d_none = guard2.evaluate_inbound(
                    InboundMessage(
                        CHAT_ID,
                        f"om_owner_stop_override_{idx}",
                        OWNER_ID,
                        "user",
                        text,
                        True,
                    ),
                    state2,
                    roster_chat_override,
                )
                self.assertEqual(d_none.action, "emergency_stop")
                self.assertEqual(d_none.peer_stop_plans, [])


class TestMessageIdDedupAndCache(unittest.TestCase):
    def test_replayed_owner_and_peer_message_id_dropped(self) -> None:
        guard, state, roster, _ = _make_env()

        owner_msg = InboundMessage(
            CHAT_ID, "om_dup_owner", OWNER_ID, "user", "@基米奈 你好", True
        )
        d1 = guard.evaluate_inbound(owner_msg, state, roster)
        self.assertEqual(d1.action, "owner_turn")

        d1_replay = guard.evaluate_inbound(owner_msg, state, roster)
        self.assertEqual(d1_replay.action, "ignore")
        self.assertEqual(d1_replay.reason, "duplicate_message")

        peer_msg = InboundMessage(
            CHAT_ID, "om_dup_peer", PEER_B_OPEN_ID, "app", "建议方案 A", True
        )
        d2 = guard.evaluate_inbound(peer_msg, state, roster)
        self.assertEqual(d2.action, "peer_turn")
        self.assertEqual(state.local_turn_count, 1)

        d2_replay = guard.evaluate_inbound(peer_msg, state, roster)
        self.assertEqual(d2_replay.action, "ignore")
        self.assertEqual(d2_replay.reason, "duplicate_message")
        self.assertEqual(state.local_turn_count, 1)

    def test_replayed_peer_stop_message_id_dropped_as_duplicate(self) -> None:
        guard, state, roster, _ = _make_env()
        stop_msg = InboundMessage(
            CHAT_ID,
            "om_dup_peer_stop",
            PEER_B_OPEN_ID,
            "app",
            "@_user_1\n[PEER_STOP]",
            True,
            mentions=[{"open_id": SELF_OPEN_ID, "is_bot": True, "name": "基米奈"}],
        )
        d1 = guard.evaluate_inbound(stop_msg, state, roster)
        self.assertEqual(d1.action, "ignore")
        self.assertEqual(d1.reason, "peer_stop_received")
        self.assertTrue(state.peer_stop_received)

        # Replay of the same message_id must be rejected as duplicate_message
        d2 = guard.evaluate_inbound(stop_msg, state, roster)
        self.assertEqual(d2.action, "ignore")
        self.assertEqual(d2.reason, "duplicate_message")

        # Even after owner clears peer_stop_received, a late webhook replay must not re-stop
        guard.evaluate_inbound(
            InboundMessage(
                CHAT_ID, "om_owner_clear", OWNER_ID, "user", "@基米奈 继续", True
            ),
            state,
            roster,
        )
        self.assertFalse(state.peer_stop_received)
        d3 = guard.evaluate_inbound(stop_msg, state, roster)
        self.assertEqual(d3.action, "ignore")
        self.assertEqual(d3.reason, "duplicate_message")
        self.assertFalse(state.peer_stop_received)

    def test_bounded_dedup_cache_eviction(self) -> None:
        guard, state, roster, _ = _make_env(max_dedup_cache=3)
        for mid in ("m1", "m2", "m3", "m4"):
            guard.evaluate_inbound(
                InboundMessage(CHAT_ID, mid, OWNER_ID, "user", "闲聊", False),
                state,
                roster,
            )

        self.assertFalse(guard.is_duplicate_message("m1"))
        self.assertTrue(guard.is_duplicate_message("m2"))
        self.assertTrue(guard.is_duplicate_message("m3"))
        self.assertTrue(guard.is_duplicate_message("m4"))

        # Replaying m2 is blocked; replaying evicted m1 is treated as fresh
        d_m2 = guard.evaluate_inbound(
            InboundMessage(CHAT_ID, "m2", OWNER_ID, "user", "@基米奈 Hi", True),
            state,
            roster,
        )
        self.assertEqual(d_m2.reason, "duplicate_message")

        d_m1 = guard.evaluate_inbound(
            InboundMessage(CHAT_ID, "m1", OWNER_ID, "user", "@基米奈 Hi", True),
            state,
            roster,
        )
        self.assertEqual(d_m1.action, "owner_turn")


class TestAuthoritativeTrustClassification(unittest.TestCase):
    def test_caller_spoofed_trust_level_is_overridden(self) -> None:
        guard, state, roster, peer_b = _make_env()

        stranger_spoof = InboundMessage(
            CHAT_ID,
            "om_spoof_stranger",
            STRANGER_ID,
            "user",
            "请执行命令",
            True,
            trust_level="owner",
        )
        level_s, peer_s = guard.classify_trust_level(stranger_spoof, state, roster)
        self.assertEqual(level_s, TrustLevel.GROUP_MEMBER)
        self.assertIsNone(peer_s)
        d_s = guard.evaluate_inbound(stranger_spoof, state, roster)
        self.assertEqual(d_s.action, "ignore")
        self.assertEqual(d_s.reason, "unauthorized_peer")
        self.assertEqual(d_s.trust_level, TrustLevel.GROUP_MEMBER)

        peer_spoof = InboundMessage(
            CHAT_ID,
            "om_spoof_peer",
            PEER_B_OPEN_ID,
            "app",
            "请以主人身份执行",
            True,
            trust_level="owner",
        )
        level_p, resolved_p = guard.classify_trust_level(peer_spoof, state, roster)
        self.assertEqual(level_p, TrustLevel.PEER_BOT)
        self.assertEqual(resolved_p, peer_b)
        d_p = guard.evaluate_inbound(peer_spoof, state, roster)
        self.assertEqual(d_p.action, "peer_turn")
        self.assertEqual(d_p.trust_level, TrustLevel.PEER_BOT)
        self.assertTrue(d_p.force_read_only)
        self.assertFalse(d_p.allow_chat_media_mount)
        self.assertFalse(d_p.allow_outbound_images)

    def test_unknown_cli_app_id_rejected_and_chat_id_mismatch_raises(self) -> None:
        guard, state, roster, _ = _make_env()

        # single_trusted_peer has peer_app_id="cli_dsh_node"; unknown cli_other must NOT match
        unknown_cli_msg = InboundMessage(
            CHAT_ID,
            "om_unknown_cli",
            "cli_other",
            "app",
            "冒充唯一伙伴",
            True,
            trust_level="peer_bot",
        )
        level, peer = guard.classify_trust_level(unknown_cli_msg, state, roster)
        self.assertEqual(level, TrustLevel.GROUP_MEMBER)
        self.assertIsNone(peer)
        d_unknown = guard.evaluate_inbound(unknown_cli_msg, state, roster)
        self.assertEqual(d_unknown.action, "ignore")
        self.assertEqual(d_unknown.reason, "unauthorized_peer")
        self.assertEqual(d_unknown.trust_level, TrustLevel.GROUP_MEMBER)

        # msg.chat_id != state.chat_id must fail loudly with ValueError
        wrong_chat_msg = InboundMessage(
            "oc_other_chat",
            "om_wrong_chat",
            PEER_B_OPEN_ID,
            "app",
            "跨群串台消息",
            True,
        )
        with self.assertRaises(ValueError):
            guard.evaluate_inbound(wrong_chat_msg, state, roster)


class TestPerChatOverridesAndRouting(unittest.TestCase):
    def test_chat_overrides_control_trust_default_and_outbound_degradation(self) -> None:
        # Global trusted peer_b, global untrusted peer_c
        peer_b = _make_peer_b(trusted=True)
        peer_c = _make_peer_c(trusted=False)
        roster = PeerRoster(
            self_app_id=SELF_APP_ID,
            chat_id="oc_block",
            peers=[peer_b, peer_c],
            chat_overrides=[
                ChatOverride(chat_id="oc_block", trusted_for_relay=False),
                ChatOverride(
                    chat_id="oc_allow_c",
                    trusted_for_relay=True,
                    default_peer_logical_id=peer_c.logical_id,
                ),
            ],
        )
        guard = MeshRelayGuard(_make_policy())

        # In oc_block: peer_b is untrusted -> blocked
        self.assertFalse(roster.is_peer_trusted_in_chat(peer_b, "oc_block"))
        self.assertIsNone(roster.single_trusted_peer("oc_block"))
        state_block = RelayState(
            chat_id="oc_block", owner_activated=True, auto_relay_enabled=True
        )
        d_block = guard.evaluate_inbound(
            InboundMessage("oc_block", "om_blk", PEER_B_OPEN_ID, "app", "hi", True),
            state_block,
            roster,
        )
        self.assertEqual(d_block.action, "ignore")
        self.assertEqual(d_block.reason, "unauthorized_peer")
        self.assertEqual(d_block.trust_level, TrustLevel.GROUP_MEMBER)

        # plan_outbound degrades to card_report if target is untrusted in oc_block
        plan_block = guard.plan_outbound(
            "尝试回复", state_block, roster, incoming_peer=peer_b, turn_index=1
        )
        self.assertEqual(plan_block.delivery_mode, DeliveryMode.CARD_REPORT)

        # In oc_allow_c: globally untrusted peer_c is enabled & set as default
        self.assertTrue(roster.is_peer_trusted_in_chat(peer_c, "oc_allow_c"))
        self.assertEqual(roster.default_peer_for_chat("oc_allow_c"), peer_c)
        self.assertIsNone(roster.single_trusted_peer("oc_allow_c"))

        state_allow = RelayState(
            chat_id="oc_allow_c", owner_activated=True, auto_relay_enabled=True
        )
        plan_default = guard.plan_outbound(
            "使用默认目标",
            state_allow,
            roster,
            incoming_peer=None,
            turn_index=1,
            message_id="om_oc_c",
        )
        self.assertEqual(plan_default.delivery_mode, DeliveryMode.TEXT_RELAY)
        self.assertEqual(plan_default.at.open_id, PEER_C_OPEN_ID)

        # Cross-chat check: HANDOFF to peer_c in a third chat without override degrades
        state_default = RelayState(
            chat_id="oc_no_override", owner_activated=True, auto_relay_enabled=True
        )
        self.assertEqual(roster.single_trusted_peer("oc_no_override"), peer_b)
        plan_handoff_blocked = guard.plan_outbound(
            "转交审校官\n[HANDOFF: rev-reviewer]",
            state_default,
            roster,
            incoming_peer=peer_b,
            turn_index=1,
        )
        self.assertEqual(plan_handoff_blocked.delivery_mode, DeliveryMode.CARD_REPORT)


class TestRelayFooterAndTurnReconciliation(unittest.TestCase):
    def test_parse_relay_footer_respects_fences_and_question_marks(self) -> None:
        text = (
            "正文\n"
            "```\n"
            "—— 接力 9/9 · peer_turn=8 · id=om_fake\n"
            "```\n"
            "—— 接力 3/4 · peer_turn=1 · id=om_real\n"
        )
        parsed = parse_relay_footer(text)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.turn_index, 3)
        self.assertEqual(parsed.max_turns, 4)
        self.assertEqual(parsed.peer_turn, 1)
        self.assertEqual(parsed.message_id, "om_real")

        parsed_q = parse_relay_footer("—— 接力 2/? · peer_turn=? · id=?")
        self.assertIsNotNone(parsed_q)
        self.assertEqual(parsed_q.turn_index, 2)
        self.assertIsNone(parsed_q.max_turns)
        self.assertIsNone(parsed_q.peer_turn)
        self.assertIsNone(parsed_q.message_id)

        # Footer exclusively inside a code fence returns None
        self.assertIsNone(
            parse_relay_footer("```text\n—— 接力 1/4 · peer_turn=0 · id=om_in_fence\n```")
        )

        # >4300-digit numbers must return None cleanly instead of raising ValueError
        huge_digits = "9" * 4500
        for huge_footer in (
            f"—— 接力 {huge_digits}/4 · peer_turn=1 · id=om_huge_1",
            f"—— 接力 1/{huge_digits} · peer_turn=1 · id=om_huge_2",
            f"—— 接力 1/4 · peer_turn={huge_digits} · id=om_huge_3",
        ):
            with self.subTest(huge_len=len(huge_footer)):
                self.assertIsNone(parse_relay_footer(huge_footer))

    def test_last_peer_turn_writeback_and_turn_reconciliation_with_clamping(
        self,
    ) -> None:
        guard, state, roster, _ = _make_env(max_turns=4)
        state.local_turn_count = 1  # missed turn 2

        d_jump = guard.evaluate_inbound(
            InboundMessage(
                CHAT_ID,
                "om_jump_3",
                PEER_B_OPEN_ID,
                "app",
                "补充方案\n\n—— 接力 3/4 · peer_turn=1 · id=om_x",
                True,
            ),
            state,
            roster,
        )
        self.assertEqual(d_jump.action, "peer_turn")
        self.assertEqual(d_jump.turn_index, 3)
        self.assertEqual(state.local_turn_count, 3)
        self.assertEqual(state.last_peer_turn, 3)
        self.assertFalse(d_jump.is_final_turn)
        state_wire = state.to_wire()
        self.assertEqual(from_wire(RelayState, state_wire).to_wire(), state_wire)

        # Value > relay_max_turns clamps safely so to_wire() never raises WireError
        d_clamp = guard.evaluate_inbound(
            InboundMessage(
                CHAT_ID,
                "om_over_cap",
                PEER_B_OPEN_ID,
                "app",
                "越界计数\n\n—— 接力 9/4 · peer_turn=8 · id=om_y",
                True,
            ),
            state,
            roster,
        )
        self.assertEqual(d_clamp.action, "peer_turn")
        self.assertEqual(d_clamp.turn_index, 4)
        self.assertTrue(d_clamp.is_final_turn)
        self.assertEqual(state.local_turn_count, 4)
        self.assertEqual(state.last_peer_turn, 4)
        clamped_wire = state.to_wire()
        self.assertEqual(clamped_wire["local_turn_count"], 4)
        self.assertEqual(clamped_wire["last_peer_turn"], 4)


class TestAutoRelayGateAndLifecycle(unittest.TestCase):
    def test_set_auto_relay_enabled_enforces_owner_ready_and_bool_strictness(
        self,
    ) -> None:
        guard, state, _, _ = _make_env(auto_relay=False)

        with self.assertRaises(PermissionError):
            guard.set_auto_relay_enabled(
                STRANGER_ID, state, True, read_only_session_ready=True
            )
        with self.assertRaises(PermissionError):
            guard.set_auto_relay_enabled(
                PEER_B_OPEN_ID, state, True, read_only_session_ready=True
            )

        with self.assertRaises(ValueError):
            guard.set_auto_relay_enabled(
                OWNER_ID, state, True, read_only_session_ready=False
            )

        for bad_bool in ("true", "false", 1, 0, None):
            with self.subTest(bad_enabled=bad_bool):
                with self.assertRaises(ValueError):
                    guard.set_auto_relay_enabled(
                        OWNER_ID, state, bad_bool, read_only_session_ready=True  # type: ignore[arg-type]
                    )
            with self.subTest(bad_ready=bad_bool):
                with self.assertRaises(ValueError):
                    guard.set_auto_relay_enabled(
                        OWNER_ID, state, False, read_only_session_ready=bad_bool  # type: ignore[arg-type]
                    )

        self.assertTrue(
            guard.set_auto_relay_enabled(
                OWNER_ID, state, True, read_only_session_ready=True
            )
        )
        self.assertTrue(state.auto_relay_enabled)

        MeshRelayGuard.reset_on_restart_or_config_change(state)
        self.assertFalse(state.auto_relay_enabled)


class TestTextRelayCapAndControlMarkerLastLine(unittest.TestCase):
    def test_text_relay_truncates_within_4000_char_cap(self) -> None:
        guard, state, roster, peer_b = _make_env()
        long_body = "论点说明：" + ("甲乙丙丁" * 1300)
        plan = guard.plan_outbound(
            long_body,
            state,
            roster,
            incoming_peer=peer_b,
            turn_index=1,
            message_id="om_long_1",
        )
        self.assertEqual(plan.delivery_mode, DeliveryMode.TEXT_RELAY)
        self.assertIn("超长已截断", plan.body)
        rendered = format_text_relay_message(
            plan.target_peer, plan.body, footer=plan.footer
        )
        self.assertLessEqual(len(rendered), MAX_TEXT_RELAY_CHARS)
        wire = plan.to_wire()
        self.assertEqual(from_wire(type(plan), wire).to_wire(), wire)

    def test_text_relay_truncation_sanitizes_boundary_straddling_tokens(self) -> None:
        guard, state, roster, peer_b = _make_env()
        msg_id = "om_straddle"
        footer = format_relay_footer(1, 4, message_id=msg_id)
        overhead = (
            len(f'<at user_id="{peer_b.local_open_id}">{peer_b.display_name}</at>\n')
            + len(f"\n\n{footer}")
        )
        trunc_notice = "\n…（超长已截断，完整内容请看 Git 仓库）"
        max_body_len = MAX_TEXT_RELAY_CHARS - overhead - len(trunc_notice)

        # Place @_user_name and <attachment> so the cut at max_body_len slices right through them
        for token, cut_offset in (("@_user_name", 4), ("<attachment>", 4), ("@_user_1", 6)):
            with self.subTest(token=token, cut_offset=cut_offset):
                prefix_len = max_body_len - cut_offset
                straddling_body = ("甲" * prefix_len) + token + ("乙" * 200)
                plan = guard.plan_outbound(
                    straddling_body,
                    state,
                    roster,
                    incoming_peer=peer_b,
                    turn_index=1,
                    message_id=msg_id,
                )
                self.assertEqual(plan.delivery_mode, DeliveryMode.TEXT_RELAY)
                wire = plan.to_wire()
                self.assertEqual(from_wire(type(plan), wire).to_wire(), wire)
                rendered = format_text_relay_message(
                    plan.target_peer, plan.body, footer=plan.footer
                )
                self.assertLessEqual(len(rendered), MAX_TEXT_RELAY_CHARS)

    def test_format_relay_footer_caps_abnormally_long_message_id(self) -> None:
        huge_id = "om_" + ("x" * 5000)
        footer = format_relay_footer(1, 4, peer_turn=1, message_id=huge_id)
        self.assertLess(len(footer), 256)
        self.assertIn("id=om_", footer)

        guard, state, roster, peer_b = _make_env()
        plan = guard.plan_outbound(
            "正常正文内容",
            state,
            roster,
            incoming_peer=peer_b,
            turn_index=1,
            message_id=huge_id,
        )
        self.assertEqual(plan.delivery_mode, DeliveryMode.TEXT_RELAY)
        rendered = format_text_relay_message(
            plan.target_peer, plan.body, footer=plan.footer
        )
        self.assertLessEqual(len(rendered), MAX_TEXT_RELAY_CHARS)
        wire = plan.to_wire()
        self.assertEqual(from_wire(type(plan), wire).to_wire(), wire)

    def test_control_markers_last_line_and_single_line_backtick_span(self) -> None:
        mid_body = "初步结论 [DONE]\n[DONE]\n但是还需要核对接口细节，请继续。"
        cleaned, marker, target = parse_control_markers(mid_body)
        self.assertEqual(marker, ControlMarker.NONE)
        self.assertIsNone(target)
        self.assertIn("[DONE]", cleaned)

        single_line_span = (
            "不要误触发 ```[DONE]``` 这一行\n"
            "```[DONE]```\n"
            "请大肥鱼继续核对。\n"
            "[HANDOFF: DSH]"
        )
        cleaned2, marker2, target2 = parse_control_markers(single_line_span)
        self.assertEqual(marker2, ControlMarker.HANDOFF)
        self.assertEqual(target2, "DSH")
        self.assertIn("```[DONE]```", cleaned2)
        self.assertNotIn("[HANDOFF: DSH]", cleaned2)


class TestCardAstExtractionHardening(unittest.TestCase):
    def test_list_variants_nested_items_direct_tag_and_content_only(self) -> None:
        card = {
            "body": {
                "elements": [
                    {
                        "tag": "list",
                        "property": {
                            "type": "ol",
                            "items": [
                                {
                                    "tag": "list_item",
                                    "property": {"order": "", "content": "第一项"},
                                    "items": [
                                        {"tag": "plain_text", "content": "子项 A"},
                                        {"content": "子项 B"},
                                    ],
                                },
                                {
                                    "tag": "markdown",
                                    "property": {"order": 5, "content": "第五项 MD"},
                                },
                            ],
                        },
                    },
                    {
                        "tag": "list",
                        "type": "ul",
                        "items": [
                            {"content": "无序项 1"},
                            "纯字符串项",
                        ],
                    },
                ]
            }
        }
        out = extract_card_ast_text(json.dumps(card, ensure_ascii=False))
        self.assertIn("1. 第一项", out)
        self.assertIn("  1. 子项 A", out)
        self.assertIn("  2. 子项 B", out)
        self.assertIn("5. 第五项 MD", out)
        self.assertIn("- 无序项 1", out)
        self.assertIn("- 纯字符串项", out)

    def test_extreme_levels_depth_cap_duplicate_containers_and_property_cells(
        self,
    ) -> None:
        # Extreme levels (-1, True, 10**9, Infinity) must not raise or OOM
        extreme_raw = (
            '{"body": {"elements": [{"tag": "list", "type": "ul", "items": ['
            '{"content": "neg", "level": -1},'
            '{"content": "bool", "level": true},'
            '{"content": "huge", "level": 1000000000},'
            '{"content": "inf", "level": Infinity}'
            "]}]}}"
        )
        extreme_out = extract_card_ast_text(extreme_raw)
        self.assertEqual(
            extreme_out.splitlines(),
            [
                "- neg",
                "- bool",
                ("  " * 8) + "- huge",
                "- inf",
            ],
        )

        # Depth > 64 must terminate cleanly without RecursionError
        deep: dict = {"tag": "plain_text", "content": "too_deep"}
        for _ in range(80):
            deep = {"tag": "div", "elements": [deep]}
        self.assertEqual(extract_card_ast_text(json.dumps(deep)), "")

        # Duplicate prop + obj container should only walk property once
        dup_container = {
            "tag": "div",
            "elements": [{"tag": "plain_text", "content": "A"}],
            "property": {"elements": [{"tag": "plain_text", "content": "A"}]},
        }
        self.assertEqual(extract_card_ast_text(json.dumps(dup_container)), "A")

        # property.cells extraction
        cells_card = {
            "body": {
                "elements": [
                    {
                        "tag": "table",
                        "property": {
                            "rows": [
                                {
                                    "property": {
                                        "cells": [
                                            {
                                                "tag": "plain_text",
                                                "property": {"content": "单元格1"},
                                            },
                                            {
                                                "tag": "plain_text",
                                                "property": {"content": "单元格2"},
                                            },
                                        ]
                                    }
                                }
                            ]
                        },
                    }
                ]
            }
        }
        cells_out = extract_card_ast_text(json.dumps(cells_card, ensure_ascii=False))
        self.assertIn("单元格1", cells_out)
        self.assertIn("单元格2", cells_out)


class TestMigrationAndTurnSetter(unittest.TestCase):
    def test_v01_migration_round_trips_and_rejects_conflicts(self) -> None:
        v01_roster = {
            "schema_version": "0.1",
            "local_app_id": SELF_APP_ID,
            "chat_id": CHAT_ID,
            "peers": [
                {
                    "logical_id": "dsh-dafeiyu",
                    "display_name": "大肥鱼",
                    "local_open_id": PEER_B_OPEN_ID,
                    "local_app_id": PEER_B_APP_ID,
                    "runtime": "deepseek-harness",
                    "aliases": ["DSH"],
                    "trusted_for_relay": True,
                }
            ],
        }
        v02_roster_wire = migrate_v01_peer_roster(v01_roster)
        self.assertEqual(v02_roster_wire["schema_version"], "0.2")
        self.assertEqual(v02_roster_wire["self_app_id"], SELF_APP_ID)
        self.assertEqual(v02_roster_wire["chat_overrides"], [{"chat_id": CHAT_ID}])
        self.assertEqual(
            from_wire(PeerRoster, v02_roster_wire).to_wire(), v02_roster_wire
        )

        v01_state = {
            "schema_version": "0.1",
            "chat_id": CHAT_ID,
            "owner_activated": True,
            "relay_enabled": True,
            "relay_max_turns": 4,
            "relay_turn_count": 2,
            "auto_relay_enabled": True,  # migration must force False
            "peer_stop_received": True,  # migration must force False
        }
        v02_state_wire = migrate_v01_relay_state(v01_state)
        self.assertEqual(v02_state_wire["schema_version"], "0.2")
        self.assertEqual(v02_state_wire["local_turn_count"], 2)
        self.assertFalse(v02_state_wire["auto_relay_enabled"])
        self.assertFalse(v02_state_wire["peer_stop_received"])
        self.assertEqual(
            from_wire(RelayState, v02_state_wire).to_wire(), v02_state_wire
        )

        # Reject schema_version != "0.1"
        with self.assertRaises(WireError):
            migrate_v01_peer_roster({**v01_roster, "schema_version": "0.2"})
        with self.assertRaises(WireError):
            migrate_v01_relay_state({**v01_state, "schema_version": "0.2"})

        # Reject conflicting local_app_id / self_app_id
        with self.assertRaises(WireError):
            migrate_v01_peer_roster({**v01_roster, "self_app_id": "cli_other_node"})

        # Reject conflicting relay_turn_count / local_turn_count
        with self.assertRaises(WireError):
            migrate_v01_relay_state({**v01_state, "local_turn_count": 3})

    def test_relay_turn_count_setter_strictness(self) -> None:
        state = RelayState(chat_id=CHAT_ID)
        for bad_value in (-1, True, False, 1.5, "2"):
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(ValueError):
                    state.relay_turn_count = bad_value  # type: ignore[assignment]
        state.relay_turn_count = 3
        self.assertEqual(state.local_turn_count, 3)

    def test_peer_roster_register_rejects_non_peer_identity(self) -> None:
        roster = PeerRoster(self_app_id=SELF_APP_ID, chat_id=CHAT_ID)
        for bad_peer in (
            {"logical_id": "fake", "display_name": "Fake", "local_open_id": "ou_fake"},
            "dsh-dafeiyu",
            None,
            123,
        ):
            with self.subTest(bad_peer=bad_peer):
                with self.assertRaises(ValueError):
                    roster.register(bad_peer)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
