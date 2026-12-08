"""Unit tests for feishu-agent-mesh protocol core, security guard, and env isolation."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "core-py"))

from feishu_agent_mesh import (  # noqa: E402
    ControlMarker,
    InboundMessage,
    MeshRelayGuard,
    PeerIdentity,
    PeerRoster,
    RelayPolicy,
    RelayState,
    clean_mention_text,
    extract_card_ast_text,
    format_text_relay_message,
    load_project_env,
    parse_control_markers,
)


def _make_guard_and_roster():
    policy = RelayPolicy(
        self_logical_id="agy-kiminai",
        self_display_name="基米奈",
        self_app_id="cli_agy_node",
        self_open_id="ou_agy_self",
        owner_open_ids=("ou_owner_agy_scope",),
        default_max_turns=2,
    )
    roster = PeerRoster(local_app_id="cli_agy_node", chat_id="oc_group_demo")
    roster.register(
        PeerIdentity(
            logical_id="dsh-dafeiyu",
            display_name="大肥鱼",
            local_open_id="ou_dsh_seen_by_agy",
            runtime="deepseek-harness",
            aliases=["DSH", "DeepSeek"],
            local_app_id="cli_dsh_node",
        )
    )
    state = RelayState(chat_id="oc_group_demo", relay_max_turns=2)
    return MeshRelayGuard(policy), state, roster


class TestFeishuAgentMesh(unittest.TestCase):
    def test_schema_files_are_valid_json(self) -> None:
        schema_dir = REPO_ROOT / "protocol" / "schema"
        files = sorted(schema_dir.glob("*.json"))
        self.assertGreaterEqual(len(files), 2)
        for sf in files:
            data = json.loads(sf.read_text(encoding="utf-8"))
            self.assertIn("$schema", data)
            self.assertIn("properties", data)

    def test_control_markers_respect_code_fences(self) -> None:
        reply = (
            "架构对齐建议如下：\n"
            "```markdown\n"
            "[DONE]\n"
            "[HANDOFF: fake-bot]\n"
            "```\n"
            "请大肥鱼核对 Q1 和 Q2。\n"
            "[HANDOFF: DSH]\n"
        )
        cleaned, marker, target = parse_control_markers(reply)
        self.assertEqual(marker, ControlMarker.HANDOFF)
        self.assertEqual(target, "DSH")
        self.assertIn("```markdown\n[DONE]", cleaned)
        self.assertNotIn("[HANDOFF: DSH]", cleaned)

        c2, m2, t2 = parse_control_markers("双方完全一致。\n[DONE]")
        self.assertEqual(m2, ControlMarker.DONE)
        self.assertIsNone(t2)
        self.assertEqual(c2, "双方完全一致。")

        c3, m3, t3 = parse_control_markers("有两种方案请拍板。\n[NEEDS_OWNER]")
        self.assertEqual(m3, ControlMarker.NEEDS_OWNER)
        self.assertIsNone(t3)
        self.assertEqual(c3, "有两种方案请拍板。")

    def test_clean_mention_and_dsh_card_ast_extraction(self) -> None:
        self.assertEqual(
            clean_mention_text("@_user_1 @基米奈 请评审方案", self_bot_name="基米奈"),
            "请评审方案",
        )
        raw_card_ast = {
            "body": {
                "property": {
                    "elements": [
                        {"tag": "plain_text", "property": {"content": "结论：使用 "}},
                        {"tag": "code_span", "property": {"content": "msg_type=text"}},
                        {"tag": "button", "property": {"content": "不应提取的按钮"}},
                    ]
                }
            }
        }
        wrapped = json.dumps({"json_card": json.dumps(raw_card_ast, ensure_ascii=False)})
        extracted = extract_card_ast_text(wrapped)
        self.assertIn("结论：使用 `msg_type=text`", extracted)
        self.assertNotIn("按钮", extracted)

    def test_guard_security_redlines_and_circuit_breaker(self) -> None:
        guard, state, roster = _make_guard_and_roster()

        # 1. Self message (either open_id or app_id) is always ignored
        d_self = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m0", "ou_agy_self", "app", "loop", True),
            state,
            roster,
        )
        self.assertEqual(d_self.action, "ignore")
        d_self_app = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m0b", "cli_agy_node", "app", "loop", True),
            state,
            roster,
        )
        self.assertEqual(d_self_app.action, "ignore")

        # 2. Peer bot blocked before human owner activates the group
        d_unact = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m1", "ou_dsh_seen_by_agy", "app", "hi", True),
            state,
            roster,
        )
        self.assertEqual(d_unact.action, "ignore")
        self.assertEqual(d_unact.reason, "group_not_owner_activated")

        # 3. Human owner activates group (even if not mentioning self -> silent activation)
        d_owner_chat = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m2", "ou_owner_agy_scope", "user", "闲聊", False),
            state,
            roster,
        )
        self.assertEqual(d_owner_chat.action, "ignore")
        self.assertTrue(state.owner_activated)
        self.assertFalse(state.auto_relay_enabled)

        # 3b. Peer bot blocked while auto_relay_enabled is False (fail-closed default)
        d_disabled = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m2b", "ou_dsh_seen_by_agy", "app", "hi", True),
            state,
            roster,
        )
        self.assertEqual(d_disabled.action, "ignore")
        self.assertEqual(d_disabled.reason, "auto_relay_disabled")
        self.assertEqual(state.local_turn_count, 0)

        # Owner explicitly enables auto_relay after read-only peer session is ready
        guard.set_auto_relay_enabled(
            "ou_owner_agy_scope", state, True, read_only_session_ready=True
        )
        self.assertTrue(state.auto_relay_enabled)

        # 4. Authorized peer turn 1/2: MUST enforce readonly + disable media mount & outbound images
        d_p1 = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m3", "ou_dsh_seen_by_agy", "app", "我建议方案A", True),
            state,
            roster,
        )
        self.assertEqual(d_p1.action, "peer_turn")
        self.assertTrue(d_p1.force_read_only)
        self.assertFalse(d_p1.allow_chat_media_mount)
        self.assertFalse(d_p1.allow_outbound_images)
        self.assertEqual(d_p1.turn_index, 1)
        self.assertFalse(d_p1.is_final_turn)

        # Outbound plan for turn 1/2 -> text_relay carries the structured `at`
        # target; the body MUST NOT embed the <at> tag (the adapter renders it).
        out1 = guard.plan_outbound(
            "同意第一点，补充第二点。",
            state,
            roster,
            incoming_peer=d_p1.peer,
            turn_index=d_p1.turn_index,
        )
        self.assertEqual(out1.delivery_mode, "text_relay")
        self.assertNotIn("<at", out1.body)
        self.assertIsNotNone(out1.at)
        self.assertEqual(out1.at.open_id, "ou_dsh_seen_by_agy")
        self.assertEqual(out1.at.display_name, "大肥鱼")
        self.assertTrue(out1.footer.startswith("—— 接力 1/2"))
        self.assertIn("1/2", out1.footer)

        # 5. Peer turn 2/2 via cli_ app_id fallback -> hits circuit breaker cap (is_final_turn=True)
        d_p2 = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m4", "cli_dsh_node", "app", "收到补充", True),
            state,
            roster,
        )
        self.assertEqual(d_p2.action, "peer_turn")
        self.assertEqual(d_p2.turn_index, 2)
        self.assertTrue(d_p2.is_final_turn)

        # Final turn MUST report via card_report with NO <at> tag
        out2 = guard.plan_outbound(
            "最终总结给主人拍板。",
            state,
            roster,
            incoming_peer=d_p2.peer,
            turn_index=d_p2.turn_index,
        )
        self.assertEqual(out2.delivery_mode, "card_report")
        self.assertNotIn("<at ", out2.body)
        self.assertIn("熔断上限", out2.footer_reason)

        # 6. Turn 3/2 over cap -> silently blocked
        d_p3 = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m5", "ou_dsh_seen_by_agy", "app", "还想继续", True),
            state,
            roster,
        )
        self.assertEqual(d_p3.action, "ignore")
        self.assertEqual(d_p3.reason, "circuit_breaker_tripped")

        # 7. Human /stop immediately pauses relay and resets count
        d_stop = guard.evaluate_inbound(
            InboundMessage("oc_group_demo", "m6", "ou_owner_agy_scope", "user", "/stop", False),
            state,
            roster,
        )
        self.assertEqual(d_stop.action, "emergency_stop")
        self.assertFalse(state.relay_enabled)

    def test_multi_peer_handoff_and_unknown_target_fallback(self) -> None:
        guard, state, roster = _make_guard_and_roster()
        state.owner_activated = True
        guard.set_auto_relay_enabled(
            "ou_owner_agy_scope", state, True, read_only_session_ready=True
        )
        state.relay_max_turns = 4
        roster.register(
            PeerIdentity(
                logical_id="reviewer-bot",
                display_name="审校官",
                local_open_id="ou_reviewer_local",
                aliases=["reviewer"],
            )
        )
        plan = guard.plan_outbound(
            "代码结构已就绪，请审校。\n[HANDOFF: reviewer]",
            state,
            roster,
            incoming_peer=roster.resolve_target("dsh-dafeiyu"),
            turn_index=1,
        )
        self.assertEqual(plan.delivery_mode, "text_relay")
        self.assertNotIn("<at", plan.body)
        self.assertEqual(plan.at.open_id, "ou_reviewer_local")
        self.assertEqual(plan.at.display_name, "审校官")

        # Unknown target safely degrades to card_report to owner
        plan_bad = guard.plan_outbound(
            "交给神秘人\n[HANDOFF: ghost-bot]",
            state,
            roster,
            incoming_peer=roster.resolve_target("dsh-dafeiyu"),
            turn_index=1,
        )
        self.assertEqual(plan_bad.delivery_mode, "card_report")
        self.assertIn("转交主人", plan_bad.footer_reason)

    def test_env_isolation_overrides_global_host_secret(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".env").write_text(
                'FEISHU_APP_ID=cli_local_agy\nFEISHU_APP_SECRET="local_secret_ok"\n',
                encoding="utf-8",
            )
            fake_os_env = {
                "FEISHU_APP_SECRET": "stale_global_dsh_secret_from_windows_env",
            }
            loaded = load_project_env(root, override=True, target_env=fake_os_env)
            self.assertEqual(loaded["FEISHU_APP_ID"], "cli_local_agy")
            self.assertEqual(fake_os_env["FEISHU_APP_SECRET"], "local_secret_ok")


if __name__ == "__main__":
    unittest.main()
