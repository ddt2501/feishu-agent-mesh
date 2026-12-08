"""Strict v0.2 wire-contract tests.

Acceptance for the second audit round:

* ``from_wire`` VALIDATES the payload (schema + roster semantics) and always
  raises :class:`WireError` — never ``KeyError`` and never a silent coercion.
* ``to_wire`` validates its own output and rejects tag-leaking bodies.
* ``[PEER_STOP]`` has one fixed frame and one parser.
* the TypeScript adapter contract exposes the plan-based send methods and the
  discriminated ``TurnEvent`` union (and no pre-rendered-string overload).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = REPO_ROOT / "protocol" / "fixtures"
SCHEMA_DIR = REPO_ROOT / "protocol" / "schema"
TOOLS_DIR = REPO_ROOT / "tools" / "schema"
sys.path.insert(0, str(REPO_ROOT / "packages" / "core-py"))

from feishu_agent_mesh import (  # noqa: E402
    AtTarget,
    ChatOverride,
    InboundMessage,
    OutboundPlan,
    PeerIdentity,
    PeerRoster,
    RelayState,
    WireError,
    from_wire,
    parse_peer_stop,
    to_wire,
)
from feishu_agent_mesh.wire import at_target_from_wire  # noqa: E402


def _load_tool(name: str):
    path = TOOLS_DIR / f"{name}.py"
    module_name = f"mesh_wire_{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


VALIDATE = _load_tool("validate")

# (schema stem, root model, invalid-fixture name)
INVALID_FIXTURES = (
    ("inbound_group_message", InboundMessage),
    ("outbound_plan", OutboundPlan),
    ("peer_roster", PeerRoster),
    ("relay_state", RelayState),
)
ROOT_MODELS = dict(INVALID_FIXTURES)


def _fixture(stem: str, kind: str = "valid") -> dict:
    return json.loads(
        (FIXTURE_DIR / f"{stem}.{kind}.json").read_text(encoding="utf-8")
    )


def _copy(payload: dict) -> dict:
    return json.loads(json.dumps(payload))


class TestFromWireIsStrict(unittest.TestCase):
    def test_invalid_fixtures_raise_wire_error_not_key_error(self) -> None:
        """All four counter-example fixtures must be rejected by from_wire."""
        for stem, model in INVALID_FIXTURES:
            with self.subTest(fixture=f"{stem}.invalid.json"):
                payload = _fixture(stem, "invalid")
                with self.assertRaises(WireError) as ctx:
                    from_wire(model, payload)
                self.assertNotIsInstance(ctx.exception, KeyError)
                self.assertTrue(str(ctx.exception).strip())

    def test_string_booleans_are_rejected(self) -> None:
        """`bool("false")` would flip trust/pause/mention semantics."""
        inbound = _fixture("inbound_group_message")
        for key in ("mentioned_self", "has_images"):
            payload = _copy(inbound)
            payload[key] = "false"
            with self.subTest(kind="inbound", key=key):
                with self.assertRaises(WireError) as ctx:
                    from_wire(InboundMessage, payload)
                self.assertIn("expected boolean", str(ctx.exception))

        relay = _fixture("relay_state")
        for key in ("owner_activated", "relay_enabled", "auto_relay_enabled"):
            payload = _copy(relay)
            payload[key] = "false"
            with self.subTest(kind="relay", key=key):
                with self.assertRaises(WireError):
                    from_wire(RelayState, payload)

        roster = _fixture("peer_roster")
        payload = _copy(roster)
        payload["peers"][0]["trusted_for_relay"] = "false"
        with self.assertRaises(WireError):
            from_wire(PeerRoster, payload)

        payload = _copy(roster)
        payload["chat_overrides"][0]["trusted_for_relay"] = "false"
        with self.assertRaises(WireError):
            from_wire(PeerRoster, payload)

    def test_duplicate_roster_keys_are_rejected(self) -> None:
        roster = _fixture("peer_roster")

        duplicate_logical = _copy(roster)
        clone = _copy(duplicate_logical["peers"][0])
        clone["local_open_id"] = "ou_other_open_id"
        duplicate_logical["peers"].append(clone)
        with self.assertRaises(WireError) as ctx:
            from_wire(PeerRoster, duplicate_logical)
        self.assertIn("duplicate", str(ctx.exception))
        self.assertIn("logical_id", str(ctx.exception))

        duplicate_open_id = _copy(roster)
        clone = _copy(duplicate_open_id["peers"][0])
        clone["logical_id"] = "different-logical-id"
        duplicate_open_id["peers"].append(clone)
        with self.assertRaises(WireError) as ctx:
            from_wire(PeerRoster, duplicate_open_id)
        self.assertIn("local_open_id", str(ctx.exception))

        duplicate_chat = _copy(roster)
        duplicate_chat["chat_overrides"].append(
            _copy(duplicate_chat["chat_overrides"][0])
        )
        with self.assertRaises(WireError) as ctx:
            from_wire(PeerRoster, duplicate_chat)
        self.assertIn("chat_overrides", str(ctx.exception))

    def test_out_of_range_and_wrong_int_types_are_not_clamped(self) -> None:
        relay = _fixture("relay_state")

        for value, reason in ((99, "maximum"), (0, "minimum")):
            payload = _copy(relay)
            payload["relay_max_turns"] = value
            with self.subTest(relay_max_turns=value):
                with self.assertRaises(WireError) as ctx:
                    from_wire(RelayState, payload)
                self.assertIn(reason, str(ctx.exception))

        for value in ("4", 4.5, True):
            payload = _copy(relay)
            payload["relay_max_turns"] = value
            with self.subTest(relay_max_turns=value):
                with self.assertRaises(WireError) as ctx:
                    from_wire(RelayState, payload)
                self.assertIn("expected integer", str(ctx.exception))

        payload = _copy(relay)
        payload["local_turn_count"] = -1
        with self.assertRaises(WireError):
            from_wire(RelayState, payload)

    def test_unknown_enum_values_are_rejected(self) -> None:
        inbound = _fixture("inbound_group_message")
        for key, value in (
            ("trust_level", "stranger"),
            ("sender_type", "robot"),
            ("content_type", "video"),
        ):
            payload = _copy(inbound)
            payload[key] = value
            with self.subTest(key=key):
                with self.assertRaises(WireError) as ctx:
                    from_wire(InboundMessage, payload)
                self.assertIn("is not one of", str(ctx.exception))

        plan = _fixture("outbound_plan")
        for key, value in (("delivery_mode", "carrier_pigeon"), ("marker", "done_v2")):
            payload = _copy(plan)
            payload[key] = value
            with self.subTest(key=key):
                with self.assertRaises(WireError):
                    from_wire(OutboundPlan, payload)

        roster = _fixture("peer_roster")
        roster["peers"][0]["runtime"] = "skynet"
        with self.assertRaises(WireError):
            from_wire(PeerRoster, roster)

    def test_schema_version_must_be_exactly_0_2(self) -> None:
        for stem, model in INVALID_FIXTURES:
            payload = _copy(_fixture(stem))
            payload["schema_version"] = "0.1"
            with self.subTest(stem=stem):
                with self.assertRaises(WireError) as ctx:
                    from_wire(model, payload)
                message = str(ctx.exception)
                self.assertIn("0.2", message)
                self.assertIn("migrat", message.lower())

            missing = _copy(_fixture(stem))
            missing.pop("schema_version")
            with self.subTest(stem=stem, missing=True):
                with self.assertRaises(WireError):
                    from_wire(model, missing)

    def test_missing_required_keys_are_wire_error(self) -> None:
        cases = [
            ("inbound_group_message", InboundMessage, "message_id", None),
            ("inbound_group_message", InboundMessage, "mentions", None),
            ("outbound_plan", OutboundPlan, "footer", None),
            ("outbound_plan", OutboundPlan, "body", None),
            ("peer_roster", PeerRoster, "self_app_id", None),
            ("relay_state", RelayState, "auto_relay_enabled", None),
        ]
        for stem, model, key, _ in cases:
            payload = _copy(_fixture(stem))
            payload.pop(key)
            with self.subTest(stem=stem, key=key):
                with self.assertRaises(WireError) as ctx:
                    from_wire(model, payload)
                self.assertIn("missing required property", str(ctx.exception))

        # Nested objects go through the same validation (no KeyError).
        with self.assertRaises(WireError) as ctx:
            at_target_from_wire({"open_id": "ou_peer"})
        self.assertIn("display_name", str(ctx.exception))

        inbound = _copy(_fixture("inbound_group_message"))
        inbound["mentions"][0].pop("is_bot")
        with self.assertRaises(WireError):
            from_wire(InboundMessage, inbound)

        roster = _copy(_fixture("peer_roster"))
        roster["peers"][0].pop("local_open_id")
        with self.assertRaises(WireError):
            from_wire(PeerRoster, roster)

        roster = _copy(_fixture("peer_roster"))
        roster["chat_overrides"][0].pop("chat_id")
        with self.assertRaises(WireError):
            from_wire(PeerRoster, roster)

    def test_non_mapping_payload_is_wire_error(self) -> None:
        for payload in (None, [], "not a mapping", 42):
            with self.subTest(payload=payload):
                with self.assertRaises(WireError):
                    from_wire(InboundMessage, payload)  # type: ignore[arg-type]

    def test_invalid_at_target_is_wire_error(self) -> None:
        bad_targets = (
            {"open_id": "not_an_open_id", "display_name": "X"},
            {"open_id": "cli_not_an_open_id", "display_name": "X"},
            {"open_id": "ou_peer", "display_name": ""},
            {"open_id": "ou_peer", "display_name": "X" * 49},
            {"open_id": "ou_peer"},
        )
        for target in bad_targets:
            with self.subTest(target=target):
                with self.assertRaises(WireError):
                    at_target_from_wire(target)

        plan = _fixture("outbound_plan")
        plan["at"] = {"open_id": "bad", "display_name": "大肥鱼"}
        with self.assertRaises(WireError):
            from_wire(OutboundPlan, plan)


class TestToWireSelfValidates(unittest.TestCase):
    def _text_plan(self, body: str, **kwargs) -> OutboundPlan:
        return OutboundPlan(
            delivery_mode="text_relay",
            body=body,
            marker="none",
            footer="—— 接力 1/4 · peer_turn=? · id=om_1",
            at=AtTarget(open_id="ou_dsh_seen_by_agy", display_name="大肥鱼"),
            **kwargs,
        )

    def test_body_with_at_tag_or_placeholder_is_rejected(self) -> None:
        leaking = [
            'hello <at user_id="ou_peer">Peer</at>',
            "hello <AT user_id=\"ou_peer\">Peer</AT>",
            "hello @_user_1 world",
        ]
        for body in leaking:
            with self.subTest(body=body):
                with self.assertRaises(WireError) as ctx:
                    self._text_plan(body).to_wire()
                self.assertIn("body", str(ctx.exception))

    def test_valid_plan_still_serializes(self) -> None:
        wire = self._text_plan("plain body").to_wire()
        self.assertEqual(wire["schema_version"], "0.2")
        self.assertEqual(
            wire["at"],
            {"open_id": "ou_dsh_seen_by_agy", "display_name": "大肥鱼"},
        )
        self.assertEqual(
            VALIDATE.validate_payload("outbound_plan", wire), []
        )

    def test_invalid_models_are_rejected(self) -> None:
        cases = []

        cases.append(
            (
                "invalid trust_level",
                InboundMessage(
                    "oc_group_demo",
                    "om_1",
                    "ou_peer",
                    "app",
                    "hi",
                    True,
                    trust_level="stranger",
                ),
            )
        )
        cases.append(
            (
                "invalid delivery_mode",
                OutboundPlan(
                    delivery_mode="carrier_pigeon", body="hello", footer=""
                ),
            )
        )
        cases.append(
            (
                "invalid marker",
                OutboundPlan(
                    delivery_mode="card_report",
                    body="hello",
                    marker="made_up",
                    footer="",
                ),
            )
        )
        cases.append(
            (
                "empty body",
                OutboundPlan(
                    delivery_mode="text_relay",
                    body="",
                    at=AtTarget("ou_peer", "Peer"),
                    footer="",
                ),
            )
        )
        cases.append(
            (
                "text_relay without at",
                OutboundPlan(delivery_mode="text_relay", body="hello", footer=""),
            )
        )
        cases.append(
            (
                "card_report with at",
                OutboundPlan(
                    delivery_mode="card_report",
                    body="hello",
                    at=AtTarget("ou_peer", "Peer"),
                    footer="",
                ),
            )
        )
        cases.append(
            (
                "bad at target",
                OutboundPlan(
                    delivery_mode="text_relay",
                    body="hello",
                    at=AtTarget("not_an_open_id", ""),
                    footer="",
                ),
            )
        )
        cases.append(
            (
                "invalid peer logical_id",
                PeerIdentity(
                    logical_id="BAD ID",
                    display_name="Peer",
                    local_open_id="ou_peer",
                ),
            )
        )
        cases.append(
            (
                "invalid roster self_app_id",
                PeerRoster(self_app_id="not-an-app-id"),
            )
        )

        for label, model in cases:
            with self.subTest(label=label):
                with self.assertRaises(WireError):
                    model.to_wire()

    def test_to_wire_rejects_v01_schema_version(self) -> None:
        state = RelayState(chat_id="oc_group_demo", schema_version="0.1")
        with self.assertRaises(WireError) as ctx:
            state.to_wire()
        self.assertIn("migrat", str(ctx.exception).lower())

        roster = PeerRoster(self_app_id="cli_agy_node", schema_version="0.1")
        with self.assertRaises(WireError):
            roster.to_wire()

    def test_to_wire_rejects_manually_corrupted_ints(self) -> None:
        state = RelayState(chat_id="oc_group_demo", relay_max_turns=4)
        state.local_turn_count = -1
        with self.assertRaises(WireError) as ctx:
            state.to_wire()
        self.assertIn("minimum", str(ctx.exception))

        state = RelayState(chat_id="oc_group_demo", relay_max_turns=4)
        state.relay_max_turns = 99
        with self.assertRaises(WireError) as ctx:
            state.to_wire()
        self.assertIn("maximum", str(ctx.exception))

        state = RelayState(chat_id="oc_group_demo", relay_max_turns=4)
        state.relay_max_turns = "4"  # type: ignore[assignment]
        with self.assertRaises(WireError) as ctx:
            state.to_wire()
        self.assertIn("expected integer", str(ctx.exception))

    def test_to_wire_rejects_corrupted_booleans(self) -> None:
        """Exit validation must not let a stray string be sent as a bool."""
        state = RelayState(chat_id="oc_group_demo", relay_max_turns=4)
        state.owner_activated = "false"  # type: ignore[assignment]
        with self.assertRaises(WireError) as ctx:
            state.to_wire()
        self.assertIn("expected boolean", str(ctx.exception))

        message = InboundMessage(
            "oc_group_demo", "om_1", "ou_peer", "app", "hi", True
        )
        message.mentioned_self = "false"  # type: ignore[assignment]
        with self.assertRaises(WireError):
            message.to_wire()

    def test_valid_fixtures_round_trip_and_stay_schema_valid(self) -> None:
        for stem, model in INVALID_FIXTURES:
            payload = _fixture(stem)
            rebuild = from_wire(model, payload)
            wire = rebuild.to_wire()
            with self.subTest(stem=stem):
                self.assertEqual(wire, payload)
                self.assertEqual(VALIDATE.validate_payload(stem, wire), [])
                self.assertEqual(
                    to_wire(type(rebuild).from_wire(wire)), wire
                )


class TestBodyContractAppliesToBothDirections(unittest.TestCase):
    def test_from_wire_rejects_body_with_at_tag_or_placeholder(self) -> None:
        """The tag-free body rule is a contract check, not a to_wire-only hook."""
        plan = _fixture("outbound_plan")
        leaking = [
            'hello <at user_id="ou_peer">Peer</at>',
            'hello <AT user_id="ou_peer">Peer</AT>',
            "hello @_user_1 world",
            "hello @_user_",
        ]
        for body in leaking:
            payload = _copy(plan)
            payload["body"] = body
            with self.subTest(body=body):
                with self.assertRaises(WireError) as ctx:
                    from_wire(OutboundPlan, payload)
                self.assertIn("body", str(ctx.exception))

    def test_body_rule_uses_word_boundaries(self) -> None:
        """`<attachment>` / `@_user_name` are prose, not tags or placeholders."""
        plan = _copy(_fixture("outbound_plan"))
        body = '见附件 <attachment id="om_file"/> 与 @_user_name 字样'
        plan["body"] = body
        rebuilt = from_wire(OutboundPlan, plan)
        self.assertEqual(rebuilt.body, body)
        self.assertEqual(rebuilt.to_wire()["body"], body)


class TestSemanticChecks(unittest.TestCase):
    def test_dangling_chat_override_default_is_rejected(self) -> None:
        roster = _copy(_fixture("peer_roster"))
        roster["chat_overrides"][0]["default_peer_logical_id"] = "ghost-peer"
        with self.assertRaises(WireError) as ctx:
            from_wire(PeerRoster, roster)
        message = str(ctx.exception)
        self.assertIn("default_peer_logical_id", message)
        self.assertIn("ghost-peer", message)

        fixture = json.loads(
            (FIXTURE_DIR / "peer_roster.dangling_default.invalid.json").read_text(
                encoding="utf-8"
            )
        )
        errors = VALIDATE.validate_payload("peer_roster", fixture)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("does not resolve", errors[0])

    def test_turn_counts_above_the_cap_are_rejected(self) -> None:
        relay = _fixture("relay_state")  # relay_max_turns = 4, local_turn_count = 2

        over = _copy(relay)
        over["local_turn_count"] = 10
        with self.assertRaises(WireError) as ctx:
            from_wire(RelayState, over)
        self.assertIn("relay_max_turns", str(ctx.exception))

        last = _copy(relay)
        last["last_peer_turn"] = 5
        with self.assertRaises(WireError) as ctx:
            from_wire(RelayState, last)
        self.assertIn("last_peer_turn", str(ctx.exception))

        fixture = json.loads(
            (FIXTURE_DIR / "relay_state.over_max.invalid.json").read_text(
                encoding="utf-8"
            )
        )
        errors = VALIDATE.validate_payload("relay_state", fixture)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("exceeds relay_max_turns", errors[0])

        # to_wire() runs the same semantic rule on runtime state.
        state = RelayState(chat_id="oc_group_demo", relay_max_turns=4)
        state.local_turn_count = 10
        with self.assertRaises(WireError) as ctx:
            state.to_wire()
        self.assertIn("relay_max_turns", str(ctx.exception))


class TestModelConstructorGuards(unittest.TestCase):
    def test_roster_rejects_duplicate_logical_id_instead_of_dropping(self) -> None:
        first = PeerIdentity(
            logical_id="dsh-dafeiyu",
            display_name="大肥鱼",
            local_open_id="ou_first",
        )
        second = PeerIdentity(
            logical_id="dsh-dafeiyu",
            display_name="重复的大肥鱼",
            local_open_id="ou_second",
        )
        with self.assertRaises(ValueError) as ctx:
            PeerRoster(self_app_id="cli_agy_node", peers=[first, second])
        message = str(ctx.exception)
        self.assertIn("duplicate", message)
        self.assertIn("dsh-dafeiyu", message)

        # Distinct peers still normalize normally.
        roster = PeerRoster(
            self_app_id="cli_agy_node",
            peers=[
                first,
                PeerIdentity(
                    logical_id="agy-kiminai",
                    display_name="基米奈",
                    local_open_id="ou_agy",
                ),
            ],
        )
        self.assertEqual(sorted(roster.peers), ["agy-kiminai", "dsh-dafeiyu"])

    def test_relay_state_rejects_out_of_range_values(self) -> None:
        for kwargs in (
            {"relay_max_turns": 0},
            {"relay_max_turns": 13},
            {"relay_turn_count": -1},
            {"local_turn_count": -3},
        ):
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    RelayState(chat_id="oc_group_demo", **kwargs)

        # The valid boundaries are kept as-is (no silent clamping).
        self.assertEqual(
            RelayState(chat_id="oc_group_demo", relay_max_turns=1).relay_max_turns, 1
        )
        state = RelayState(chat_id="oc_group_demo", relay_max_turns=12)
        self.assertEqual(state.relay_max_turns, 12)
        state.local_turn_count = 12
        self.assertEqual(state.to_wire()["local_turn_count"], 12)


class TestPeerStopFrame(unittest.TestCase):
    FRAME = '<at user_id="ou_dsh_seen_by_agy">大肥鱼</at>\n[PEER_STOP]'

    def test_well_formed_frame_parses(self) -> None:
        self.assertTrue(parse_peer_stop(self.FRAME))
        self.assertTrue(parse_peer_stop(self.FRAME + "\n"))
        self.assertTrue(parse_peer_stop(self.FRAME.replace("\n", "\r\n")))
        self.assertTrue(parse_peer_stop("  " + self.FRAME + "  "))

    def test_marker_alone_or_in_prose_does_not_stop(self) -> None:
        rejected = [
            "",
            "[PEER_STOP]",
            "请看 [PEER_STOP] 的语义",
            "前面的说明\n[PEER_STOP]",
            '@_user_1\n[PEER_STOP]',
            '<at user_id="cli_not_an_open_id">X</at>\n[PEER_STOP]',
            '<at user_id="ou_peer">X</at> extra\n[PEER_STOP]',
            '<at user_id="ou_peer">X</at>\n[PEER_STOP]\n还有话',
            '<at user_id="ou_peer">X</at>\n[PEER_STOPPED]',
        ]
        for text in rejected:
            with self.subTest(text=text):
                self.assertFalse(parse_peer_stop(text))

    def test_exactly_one_at_tag_is_required(self) -> None:
        rejected = [
            '<at user_id="ou_a">A</at><at user_id="ou_b">B</at>\n[PEER_STOP]',
            '<at user_id="ou_a">A</at>\n<at user_id="ou_b">B</at>\n[PEER_STOP]',
            '<at user_id="ou_a"><at user_id="ou_b">B</at></at>\n[PEER_STOP]',
        ]
        for text in rejected:
            with self.subTest(text=text):
                self.assertFalse(parse_peer_stop(text))

    def test_frame_is_case_sensitive_per_schema(self) -> None:
        rejected = [
            '<at user_id="ou_peer">X</at>\n[peer_stop]',
            '<at user_id="ou_peer">X</at>\n[Peer_Stop]',
            '<AT user_id="ou_peer">X</AT>\n[PEER_STOP]',
        ]
        for text in rejected:
            with self.subTest(text=text):
                self.assertFalse(parse_peer_stop(text))

    def test_parser_rejects_non_strings(self) -> None:
        self.assertFalse(parse_peer_stop(None))  # type: ignore[arg-type]
        self.assertFalse(parse_peer_stop(42))  # type: ignore[arg-type]

    def test_frame_format_is_documented_in_the_schema(self) -> None:
        schema = json.loads(
            (SCHEMA_DIR / "outbound_plan.schema.json").read_text(encoding="utf-8")
        )
        description = schema["description"]
        self.assertIn(
            '<at user_id="ou_...">名字</at>\\n[PEER_STOP]', description
        )
        self.assertIn("parse_peer_stop", description)
        self.assertIn("before any llm call", description.lower())


class TestReusableValidator(unittest.TestCase):
    def test_validate_payload_matches_fixture_evidence(self) -> None:
        invalid = _fixture("peer_roster", "invalid")
        errors = VALIDATE.validate_payload("peer_roster", invalid)
        self.assertEqual(len(errors), 3)
        self.assertIn("duplicate", "\n".join(errors))

        self.assertEqual(
            VALIDATE.validate_payload("peer_roster", _fixture("peer_roster")),
            [],
        )

        # Plain validate() alone must NOT be used by the wire layer: it misses
        # roster uniqueness (kept as an explicit regression assertion).
        registry = VALIDATE.get_registry(SCHEMA_DIR)
        self.assertFalse(
            VALIDATE.validate(
                invalid,
                registry.schemas["peer_roster"],
                registry,
                "peer_roster",
            )
        )
        self.assertEqual(
            VALIDATE.validate_with_semantics(
                invalid,
                registry.schemas["peer_roster"],
                registry,
                "peer_roster",
            ),
            errors,
        )

    def test_unknown_definition_is_a_loud_error(self) -> None:
        with self.assertRaises(VALIDATE.SchemaLoadError):
            VALIDATE.validate_payload("no_such_schema", {})
        with self.assertRaises(VALIDATE.SchemaLoadError):
            VALIDATE.validate_payload(
                "outbound_plan", {}, definition="/$defs/NoSuchDef"
            )


class TestTypeScriptContract(unittest.TestCase):
    def test_adapter_interface_is_plan_based_and_type_safe(self) -> None:
        ts = (REPO_ROOT / "packages/dsh-adapter-spec/types.ts").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "sendPlainTextRelay(chatId: string, plan: TextRelayPlan)"
            ": Promise<void>;",
            ts,
        )
        self.assertIn(
            "sendOwnerReportCard(chatId: string, plan: CardReportPlan)"
            ": Promise<void>;",
            ts,
        )
        self.assertIn(
            "sendPeerStop(chatId: string, plan: PeerStopPlan)"
            ": Promise<void>;",
            ts,
        )
        self.assertIn(
            'export type PeerStopPlan = TextRelayPlan & { body: "[PEER_STOP]" };',
            ts,
        )
        # The send methods are narrowed by plan kind; the wide union must not
        # come back as their parameter type.
        self.assertNotIn("plan: OutboundPlanForAdapter", ts)
        self.assertNotIn("plan: OutboundPlan", ts)
        self.assertIn(
            "onTurnEvent(handler: (event: TurnEvent) => void): () => void;", ts
        )
        self.assertNotIn("textWithAtTag", ts)

    def test_compile_time_negative_tests_cover_the_narrowed_signatures(self) -> None:
        path = REPO_ROOT / "packages/dsh-adapter-spec/type-tests.ts"
        source = path.read_text(encoding="utf-8")
        # CI compiles this file with `tsc --strict --noEmit`; an unused
        # @ts-expect-error fails the build, so these are live assertions.
        self.assertIn(
            "// @ts-expect-error a card_report plan must not be sent "
            "through the plain-text relay",
            source,
        )
        self.assertIn(
            'adapter.sendPlainTextRelay("oc_group_demo", cardReportPlan);', source
        )
        self.assertIn(
            "// @ts-expect-error a text_relay plan must not be sent "
            "through the owner card path",
            source,
        )
        self.assertIn(
            'adapter.sendOwnerReportCard("oc_group_demo", textRelayPlan);', source
        )
        self.assertIn(
            "// @ts-expect-error sendPeerStop only accepts the literal",
            source,
        )

    def test_turn_event_is_a_discriminated_union(self) -> None:
        ts = (REPO_ROOT / "packages/dsh-adapter-spec/types.ts").read_text(
            encoding="utf-8"
        )
        self.assertIn("export type TurnEvent =", ts)
        self.assertIn('| { type: "progress"; turnId: string; text: string }', ts)
        self.assertIn('| { type: "final"; turnId: string; text: string }', ts)
        self.assertIn(
            '| { type: "error"; turnId: string; error: TurnError }', ts
        )
        # The old optional-field shape must be gone.
        self.assertNotIn("type: \"progress\" | \"final\" | \"error\"", ts)


if __name__ == "__main__":
    unittest.main()
