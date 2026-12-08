"""Tests for the v0.2 single-source schema contract and generated models."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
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
    ControlMarker,
    DeliveryMode,
    InboundMessage,
    PeerIdentity,
    PeerRoster,
    RelayState,
    TrustLevel,
)


def _load_tool(name: str):
    path = TOOLS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"mesh_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VALIDATE = _load_tool("validate")


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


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


class RelayPlanFactory:
    """Small helper mirroring guard.py's OutboundPlan construction."""

    @staticmethod
    def make_text(peer: PeerIdentity):
        from feishu_agent_mesh import AtTarget, OutboundPlan

        return OutboundPlan(
            delivery_mode="text_relay",
            body='<at user_id="ou_dsh_local">大肥鱼</at>\nhello',
            target_peer=peer,
            marker=ControlMarker.HANDOFF,
            footer="—— 接力 1/4 · peer_turn=? · id=om_1",
            at=AtTarget(open_id=peer.local_open_id, display_name=peer.display_name),
        )


if __name__ == "__main__":
    unittest.main()
