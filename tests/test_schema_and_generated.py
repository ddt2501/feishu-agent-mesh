"""Tests for the v0.2 single-source schema contract and generated models."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = REPO_ROOT / "protocol" / "schema"
FIXTURE_DIR = REPO_ROOT / "protocol" / "fixtures"
TOOLS_DIR = REPO_ROOT / "tools" / "schema"
sys.path.insert(0, str(REPO_ROOT / "packages" / "core-py"))

from feishu_agent_mesh import (  # noqa: E402
    AtTarget,
    ChatOverride,
    ControlMarker,
    DeliveryMode,
    InboundMessage,
    MeshRelayGuard,
    OutboundPlan,
    PeerIdentity,
    PeerRoster,
    RelayPolicy,
    RelayState,
    TrustLevel,
    format_relay_footer,
    format_text_relay_message,
    from_wire,
)


def _load_tool(name: str):
    path = TOOLS_DIR / f"{name}.py"
    module_name = f"mesh_{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register before executing: dataclasses (used by build.py) resolves the
    # defining module through sys.modules.
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


VALIDATE = _load_tool("validate")
BUILD = _load_tool("build")
PACKAGE_SCHEMA_DIR = (
    REPO_ROOT / "packages" / "core-py" / "feishu_agent_mesh" / "schema"
)


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _validate(stem: str, instance: dict) -> list:
    registry = VALIDATE.get_registry(SCHEMA_DIR)
    return VALIDATE.validate_with_semantics(
        instance, registry.schemas[stem], registry, stem
    )


def _make_guard_env():
    """Reference guard + a single bound peer, as the adapter would wire it."""
    policy = RelayPolicy(
        self_logical_id="agy-kiminai",
        self_display_name="基米奈",
        self_app_id="cli_agy_node",
        self_open_id="ou_agy_self",
        owner_open_ids=("ou_owner_agy_scope",),
        default_max_turns=4,
    )
    roster = PeerRoster(self_app_id="cli_agy_node", chat_id="oc_group_demo")
    peer = PeerIdentity(
        logical_id="dsh-dafeiyu",
        display_name="大肥鱼",
        local_open_id="ou_dsh_seen_by_agy",
        runtime="deepseek-harness",
        aliases=["DSH", "DeepSeek"],
        peer_app_id="cli_dsh_node",
    )
    roster.register(peer)
    state = RelayState(
        chat_id="oc_group_demo",
        relay_max_turns=4,
        owner_activated=True,
        auto_relay_enabled=True,
    )
    return MeshRelayGuard(policy), state, roster, peer


class TestSchemaSingleSource(unittest.TestCase):
    def test_generated_models_are_not_drifted(self) -> None:
        result = subprocess.run(
            [sys.executable, "tools/schema/build.py", "--check"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("up to date", result.stdout)

    def test_packaged_schema_copies_are_byte_identical(self) -> None:
        """The wheel copy is package data; `--check` must fail when it drifts."""
        self.assertEqual(BUILD.package_schema_drift(), [])
        self.assertEqual(
            sorted(path.name for path in PACKAGE_SCHEMA_DIR.glob("*.schema.json")),
            sorted(path.name for path in SCHEMA_DIR.glob("*.schema.json")),
        )
        for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
            self.assertEqual(
                path.read_bytes(),
                (PACKAGE_SCHEMA_DIR / path.name).read_bytes(),
                f"{path.name} must be mirrored byte-for-byte",
            )

        with tempfile.TemporaryDirectory() as td:
            proto = Path(td) / "protocol"
            packaged = Path(td) / "packaged"
            proto.mkdir()
            packaged.mkdir()
            for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
                shutil.copy2(path, proto / path.name)
                shutil.copy2(path, packaged / path.name)
            self.assertEqual(BUILD.package_schema_drift(proto, packaged), [])

            tampered = packaged / "relay_state.schema.json"
            tampered.write_bytes(tampered.read_bytes() + b"\n")
            drift = BUILD.package_schema_drift(proto, packaged)
            self.assertTrue(
                any(
                    "relay_state.schema.json" in problem and "differs" in problem
                    for problem in drift
                ),
                drift,
            )

            (packaged / "peer_roster.schema.json").unlink()
            (packaged / "ghost.schema.json").write_text("{}", encoding="utf-8")
            joined = "\n".join(BUILD.package_schema_drift(proto, packaged))
            self.assertIn("missing", joined)
            self.assertIn("stale", joined)

    def test_check_prints_the_packaged_schema_gate(self) -> None:
        result = subprocess.run(
            [sys.executable, "tools/schema/build.py", "--check"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("byte-identical", result.stdout)

    def test_check_exits_nonzero_on_tampered_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            subprocess.run(
                [
                    sys.executable,
                    "tools/schema/build.py",
                    "--out",
                    str(out),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            tampered = out / "types.generated.ts"
            with tampered.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("// tampered\n")
            result = subprocess.run(
                [
                    sys.executable,
                    "tools/schema/build.py",
                    "--check",
                    "--out",
                    str(out),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                result.returncode,
                1,
                msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
            )
            self.assertIn("DRIFTED", result.stderr)
            self.assertIn("tampered", result.stderr)

    def test_fixtures_validate_against_schemas(self) -> None:
        result = subprocess.run(
            [sys.executable, "tools/schema/validate.py"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("fixtures validated", result.stdout)

    def test_invalid_fixture_is_rejected_by_subset_validator(self) -> None:
        registry = VALIDATE.SchemaRegistry(SCHEMA_DIR)
        instance = json.loads(
            (FIXTURE_DIR / "relay_state.invalid.json").read_text(encoding="utf-8")
        )
        errors = VALIDATE.validate(
            instance, registry.schemas["relay_state"], registry, "relay_state"
        )
        joined = "\n".join(errors)
        self.assertTrue(errors)
        self.assertIn("relay_turn_count", joined)  # v0.1 field must be rejected
        self.assertIn("relay_max_turns", joined)

    def test_peer_roster_unique_keys_are_rejected(self) -> None:
        registry = VALIDATE.SchemaRegistry(SCHEMA_DIR)
        instance = json.loads(
            (FIXTURE_DIR / "peer_roster.invalid.json").read_text(encoding="utf-8")
        )
        # The fixture is schema-valid on purpose: only the roster-specific
        # uniqueness rules may reject it.
        self.assertFalse(
            VALIDATE.validate(
                instance, registry.schemas["peer_roster"], registry, "peer_roster"
            )
        )
        errors = VALIDATE.check_peer_roster_semantics(instance)
        joined = "\n".join(errors)
        self.assertEqual(len(errors), 3)
        self.assertIn("peers[1].logical_id", joined)
        self.assertIn("peers[2].local_open_id", joined)
        self.assertIn("chat_overrides[1].chat_id", joined)

        valid = json.loads(
            (FIXTURE_DIR / "peer_roster.valid.json").read_text(encoding="utf-8")
        )
        self.assertEqual(VALIDATE.check_peer_roster_semantics(valid), [])

    def test_all_schemas_are_v02_and_closed(self) -> None:
        schema_files = sorted(SCHEMA_DIR.glob("*.schema.json"))
        self.assertGreaterEqual(len(schema_files), 4)
        for path in schema_files:
            schema = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                schema["$schema"], "https://json-schema.org/draft/2020-12/schema"
            )
            self.assertIs(schema["additionalProperties"], False, path.name)
            self.assertEqual(schema["properties"]["schema_version"]["const"], "0.2")
        self.assertEqual(
            _schema("relay_state")["required"].count("auto_relay_enabled"), 1
        )
        self.assertNotIn("relay_turn_count", _schema("relay_state")["properties"])

    def test_peer_stop_and_auto_relay_semantics(self) -> None:
        relay = _schema("relay_state")
        stop = relay["properties"]["peer_stop_received"]
        gate = relay["properties"]["auto_relay_enabled"]
        self.assertEqual(stop["type"], "boolean")
        self.assertIn("[PEER_STOP]", stop["description"])
        self.assertIn("BEFORE any LLM call", stop["description"])
        self.assertEqual(stop["default"], False)
        self.assertIn("MUST remain false", gate["description"])
        self.assertIn("read-only peer session", gate["description"])

        state = RelayState(chat_id="oc_group_demo", relay_max_turns=4)
        self.assertFalse(state.auto_relay_enabled)
        self.assertFalse(state.peer_stop_received)
        self.assertIsNone(state.last_peer_turn)
        state.peer_stop_received = True
        state.last_peer_turn = 2
        self.assertTrue(state.peer_stop_received)
        self.assertEqual(state.last_peer_turn, 2)

    def test_trust_level_contract(self) -> None:
        inbound = _schema("inbound_group_message")
        trust = inbound["properties"]["trust_level"]
        self.assertEqual(trust["enum"], ["owner", "peer_bot", "group_member"])
        self.assertEqual(trust["title"], "TrustLevel")

        ts = (REPO_ROOT / "packages/dsh-adapter-spec/types.generated.ts").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            'export type TrustLevel = "owner" | "peer_bot" | "group_member";', ts
        )

        py = (
            REPO_ROOT
            / "packages/core-py/feishu_agent_mesh/models_generated.py"
        ).read_text(encoding="utf-8")
        self.assertIn("class TrustLevel(str, Enum):", py)
        self.assertEqual(
            {member.value for member in TrustLevel},
            {"owner", "peer_bot", "group_member"},
        )
        msg = InboundMessage(
            "oc_group_demo",
            "om_1",
            "ou_peer",
            "app",
            "hi",
            True,
            trust_level="peer_bot",
        )
        self.assertIs(msg.trust_level, TrustLevel.PEER_BOT)
        self.assertIs(msg.content_type.value, "text")
        self.assertEqual(msg.mentions, [])
        self.assertEqual(msg.mentioned_peers, [])
        self.assertIsNone(msg.root_id)
        self.assertFalse(msg.is_thread)

    def test_renamed_fields_and_legacy_aliases(self) -> None:
        peer = PeerIdentity(
            logical_id="dsh-dafeiyu",
            display_name="大肥鱼",
            local_open_id="ou_dsh_local",
            local_app_id="cli_dsh_node",
        )
        self.assertEqual(peer.peer_app_id, "cli_dsh_node")
        self.assertEqual(peer.local_app_id, "cli_dsh_node")

        roster = PeerRoster(local_app_id="cli_agy_node", chat_id="oc_group_demo")
        roster.register(peer)
        self.assertEqual(roster.self_app_id, "cli_agy_node")
        self.assertEqual(roster.local_app_id, "cli_agy_node")
        self.assertIs(roster.find_by_app_id("cli_dsh_node"), peer)

        state = RelayState(chat_id="oc_group_demo", relay_turn_count=2)
        self.assertEqual(state.local_turn_count, 2)
        state.relay_turn_count += 1
        self.assertEqual(state.local_turn_count, 3)

        plan = RelayPlanFactory.make_text(peer)
        self.assertEqual(plan.footer, "—— 接力 1/4 · peer_turn=? · id=om_1")
        self.assertEqual(plan.footer_reason, plan.footer)
        self.assertEqual(plan.delivery_mode, DeliveryMode.TEXT_RELAY)
        self.assertEqual(plan.marker, ControlMarker.HANDOFF)
        self.assertEqual(plan.at.open_id, "ou_dsh_local")

    def test_outbound_plan_requires_at_only_for_text_relay(self) -> None:
        registry = VALIDATE.SchemaRegistry(SCHEMA_DIR)
        schema = registry.schemas["outbound_plan"]

        base = {
            "schema_version": "0.2",
            "delivery_mode": "text_relay",
            "body": "hello",
            "marker": "none",
            "footer": "",
        }
        self.assertTrue(VALIDATE.validate(base, schema, registry, "outbound_plan"))

        with_at = dict(
            base,
            at={"open_id": "ou_peer", "display_name": "Peer"},
        )
        self.assertFalse(VALIDATE.validate(with_at, schema, registry, "outbound_plan"))

        card_with_at = {
            "schema_version": "0.2",
            "delivery_mode": "card_report",
            "body": "report",
            "marker": "done",
            "footer": "",
            "at": {"open_id": "ou_peer", "display_name": "Peer"},
        }
        self.assertTrue(
            VALIDATE.validate(card_with_at, schema, registry, "outbound_plan")
        )

    def test_guard_plans_pass_the_outbound_schema(self) -> None:
        """Both guard plan modes must serialize to schema-valid wire payloads."""
        guard, state, roster, peer = _make_guard_env()

        relay_plan = guard.plan_outbound(
            # A stale mention in the model reply must never reach `body`.
            '收到。<at user_id="ou_stale">旧残留</at> 请补充 Q2。',
            state,
            roster,
            incoming_peer=peer,
            turn_index=1,
            message_id="om_turn_1",
        )
        self.assertEqual(relay_plan.delivery_mode, DeliveryMode.TEXT_RELAY)
        self.assertIsNotNone(relay_plan.at)
        self.assertNotIn("<at", relay_plan.body)
        self.assertNotIn("@_user_", relay_plan.body)
        relay_wire = relay_plan.to_wire()
        self.assertNotIn("target_peer", relay_wire)
        self.assertEqual(
            relay_wire["at"],
            {"open_id": "ou_dsh_seen_by_agy", "display_name": "大肥鱼"},
        )
        self.assertEqual(_validate("outbound_plan", relay_wire), [])

        card_plan = guard.plan_outbound(
            "方案已收敛。\n[DONE]",
            state,
            roster,
            incoming_peer=peer,
            turn_index=2,
            message_id="om_turn_2",
        )
        self.assertEqual(card_plan.delivery_mode, DeliveryMode.CARD_REPORT)
        self.assertIsNone(card_plan.at)
        card_wire = card_plan.to_wire()
        self.assertNotIn("at", card_wire)
        self.assertNotIn("<at", card_wire["body"])
        self.assertTrue(card_wire["footer"].startswith("双方已收敛"))
        self.assertIn("—— 接力 2/4 · peer_turn=? · id=om_turn_2", card_wire["footer"])
        self.assertEqual(_validate("outbound_plan", card_wire), [])

    def test_runtime_models_serialize_to_schema_valid_wire(self) -> None:
        _, _, roster, peer = _make_guard_env()
        # A second peer registered after the first proves the wire array is
        # sorted by logical_id instead of dict/insertion order.
        roster.register(
            PeerIdentity(
                logical_id="agy-kiminai",
                display_name="基米奈",
                local_open_id="ou_agy_from_dsh",
            )
        )
        roster.chat_overrides.extend(
            [
                ChatOverride(chat_id="oc_b", default_peer_logical_id="dsh-dafeiyu"),
                ChatOverride(chat_id="oc_a", trusted_for_relay=False),
            ]
        )
        roster_wire = roster.to_wire()
        self.assertIsInstance(roster_wire["peers"], list)
        self.assertEqual(
            [item["logical_id"] for item in roster_wire["peers"]],
            ["agy-kiminai", "dsh-dafeiyu"],
        )
        self.assertEqual(
            [item["chat_id"] for item in roster_wire["chat_overrides"]],
            ["oc_a", "oc_b"],
        )
        # An empty peer_app_id is omitted (it would violate ^cli_).
        self.assertNotIn("peer_app_id", roster_wire["peers"][0])
        self.assertEqual(roster_wire["peers"][1]["peer_app_id"], "cli_dsh_node")
        self.assertEqual(_validate("peer_roster", roster_wire), [])

        inbound = InboundMessage(
            "oc_group_demo",
            "om_inbound_1",
            "ou_dsh_seen_by_agy",
            "app",
            "我建议方案 A",
            True,
            content_type="text",
            mentions=[{"open_id": "ou_agy_self", "is_bot": True}],
            mentioned_peers=["agy-kiminai"],
            trust_level="peer_bot",
            root_id=None,
        )
        inbound_wire = inbound.to_wire()
        # Optional None values are omitted instead of serialized as null.
        self.assertNotIn("root_id", inbound_wire)
        self.assertNotIn("name", inbound_wire["mentions"][0])
        self.assertEqual(_validate("inbound_group_message", inbound_wire), [])

        state = RelayState(
            chat_id="oc_group_demo",
            relay_max_turns=4,
            last_peer_turn=2,
            peer_stop_received=True,
        )
        state.local_turn_count = 2
        state.last_speaker_logical_id = "dsh-dafeiyu"
        relay_wire = state.to_wire()
        self.assertEqual(relay_wire["local_turn_count"], 2)
        self.assertEqual(relay_wire["last_peer_turn"], 2)
        self.assertTrue(relay_wire["peer_stop_received"])
        self.assertEqual(_validate("relay_state", relay_wire), [])

        default_state_wire = RelayState(chat_id="oc_group_demo").to_wire()
        self.assertNotIn("last_peer_turn", default_state_wire)
        self.assertEqual(_validate("relay_state", default_state_wire), [])

        self.assertEqual(peer.local_app_id, "cli_dsh_node")

    def test_wire_round_trip_is_stable(self) -> None:
        guard, state, roster, peer = _make_guard_env()
        state.last_peer_turn = 2
        models = [
            peer,
            roster,
            state,
            InboundMessage(
                "oc_group_demo",
                "om_inbound_2",
                "ou_owner_agy_scope",
                "user",
                "请两位对齐",
                True,
                mentions=[{"open_id": "ou_dsh_seen_by_agy", "name": "大肥鱼", "is_bot": True}],
                trust_level="owner",
            ),
            guard.plan_outbound(
                "请补充 Q2。",
                state,
                roster,
                incoming_peer=peer,
                turn_index=1,
                message_id="om_round_trip",
            ),
            guard.plan_outbound(
                "收敛了。\n[DONE]",
                state,
                roster,
                incoming_peer=peer,
                turn_index=2,
            ),
        ]
        for model in models:
            first = model.to_wire()
            rebuild = type(model).from_wire(first)
            self.assertEqual(rebuild.to_wire(), first, type(model).__name__)
            self.assertEqual(from_wire(type(model), first).to_wire(), first)

    def test_canonical_footer_has_exactly_one_definition(self) -> None:
        self.assertEqual(
            format_relay_footer(2, 4, peer_turn=2, message_id="om_peer_reply_001"),
            "—— 接力 2/4 · peer_turn=2 · id=om_peer_reply_001",
        )
        self.assertEqual(
            format_relay_footer(1, 4),
            "—— 接力 1/4 · peer_turn=? · id=?",
        )
        self.assertEqual(
            format_relay_footer(None, None),
            "—— 接力 ?/? · peer_turn=? · id=?",
        )

        # The schemas document this exact template, and both language bindings
        # carry it from the schema descriptions.
        schema_text = json.dumps(
            _schema("outbound_plan"), ensure_ascii=False
        ) + json.dumps(_schema("relay_state"), ensure_ascii=False)
        self.assertIn(
            "—— 接力 <local_turn_count>/<relay_max_turns>"
            " · peer_turn=<last_peer_turn or ?> · id=<message_id>",
            schema_text,
        )

        # No legacy footer wording may survive in the reference core.
        core_dir = REPO_ROOT / "packages" / "core-py" / "feishu_agent_mesh"
        for path in sorted(core_dir.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("群聊技术接力", source, path.name)
            self.assertNotIn("继续接力", source, path.name)

        guard, state, roster, peer = _make_guard_env()
        state.last_peer_turn = 2
        relay_plan = guard.plan_outbound(
            "请补充 Q2。",
            state,
            roster,
            incoming_peer=peer,
            turn_index=1,
            message_id="om_footer",
        )
        self.assertEqual(
            relay_plan.footer,
            format_relay_footer(1, 4, peer_turn=2, message_id="om_footer"),
        )

        card_plan = guard.plan_outbound(
            "收敛了。\n[DONE]",
            state,
            roster,
            incoming_peer=peer,
            turn_index=1,
            message_id="om_footer",
        )
        self.assertEqual(
            card_plan.footer,
            "双方已收敛，等待主人确认\n\n"
            + format_relay_footer(1, 4, peer_turn=2, message_id="om_footer"),
        )

        # The adapter helper renders <at> + body + the same canonical footer.
        rendered = format_text_relay_message(
            peer,
            "hello",
            turn_index=1,
            max_turns=4,
            peer_turn=2,
            message_id="om_footer",
        )
        self.assertTrue(
            rendered.startswith('<at user_id="ou_dsh_seen_by_agy">大肥鱼</at>\n')
        )
        self.assertTrue(
            rendered.endswith("—— 接力 1/4 · peer_turn=2 · id=om_footer")
        )

    def test_types_ts_is_a_thin_handwritten_adapter_layer(self) -> None:
        ts = (REPO_ROOT / "packages/dsh-adapter-spec/types.ts").read_text(
            encoding="utf-8"
        )
        self.assertIn("types.generated.js", ts)
        self.assertIn("submitPeerTurn", ts)
        self.assertIn("onTurnEvent", ts)
        self.assertIn("PeerTurnParams", ts)
        self.assertIn("TurnEvent", ts)
        self.assertNotIn("runAgentTurn", ts)
        self.assertIn("OutboundPlanForAdapter", ts)
        self.assertIn("sendPeerStop", ts)
        self.assertIn("cancelPeerTurn", ts)
        # P2: the read-only security redline is a compile-time literal.
        self.assertIn("forceReadOnly: true;", ts)
        type_tests = (
            REPO_ROOT / "packages/dsh-adapter-spec/type-tests.ts"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "@ts-expect-error peer turns are always read-only", type_tests
        )

    def test_generated_docstrings_are_raw_and_preserve_backslashes(self) -> None:
        """P2: schema descriptions contain literal ``\\n`` / ``\\+`` sequences."""
        source = (
            REPO_ROOT
            / "packages/core-py/feishu_agent_mesh/models_generated.py"
        ).read_text(encoding="utf-8")
        self.assertIn('r"""Dual-mode outbound delivery plan.', source)
        # The schema's two-character `\n` stays escaped in the .py source.
        self.assertIn(r"\n[PEER_STOP]", source)
        self.assertIn(r"@_user_N\n[PEER_STOP]", source)

        # Importing the generated module must not raise SyntaxWarning for an
        # unknown escape; `-W error` makes that a hard failure.
        result = subprocess.run(
            [
                sys.executable,
                "-W",
                "error::SyntaxWarning",
                "-c",
                "import feishu_agent_mesh.models_generated",
            ],
            cwd=REPO_ROOT,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "packages/core-py")},
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode, 0, msg=result.stdout + result.stderr
        )


class RelayPlanFactory:
    """Small helper mirroring guard.py's OutboundPlan construction."""

    @staticmethod
    def make_text(peer: PeerIdentity):
        return OutboundPlan(
            delivery_mode="text_relay",
            # body carries NO <at> tag: the adapter renders it from `at`.
            body="hello",
            target_peer=peer,
            marker=ControlMarker.HANDOFF,
            footer="—— 接力 1/4 · peer_turn=? · id=om_1",
            at=AtTarget(open_id=peer.local_open_id, display_name=peer.display_name),
        )


if __name__ == "__main__":
    unittest.main()
