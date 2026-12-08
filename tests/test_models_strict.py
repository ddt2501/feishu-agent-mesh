"""Strict runtime-constructor tests.

The wire layer already rejects ``"false"`` / ``"4"`` / ``4.5`` / ``True`` for
bool and int fields, but the reference-core constructors used to run the same
values through ``bool()`` / ``int()``. That made ``PeerIdentity(trusted_for_relay="false")``
truthy and let ``RelayState(relay_max_turns=True)`` pass as one turn. These
tests pin the constructor to the same strictness: every bool field requires a
real ``bool`` and every int field requires a real ``int`` that is not a bool.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "core-py"))

from feishu_agent_mesh import (  # noqa: E402
    ChatOverride,
    InboundMessage,
    Mention,
    PeerIdentity,
    PeerRoster,
    RelayState,
)


def _peer(**overrides) -> PeerIdentity:
    kwargs = {
        "logical_id": "dsh-dafeiyu",
        "display_name": "大肥鱼",
        "local_open_id": "ou_dsh_seen_by_agy",
    }
    kwargs.update(overrides)
    return PeerIdentity(**kwargs)


def _inbound(**overrides) -> InboundMessage:
    kwargs = {
        "chat_id": "oc_group_demo",
        "message_id": "om_1",
        "sender_id": "ou_peer",
        "sender_type": "app",
        "text": "hi",
        "mentioned_self": True,
    }
    kwargs.update(overrides)
    return InboundMessage(**kwargs)


class TestBooleanConstructorsAreStrict(unittest.TestCase):
    """No bool field may accept a truthy/falsy non-bool (esp. the string "false")."""

    def _assert_rejected(self, call, field_name: str, value) -> None:
        with self.assertRaises(ValueError) as ctx:
            call()
        message = str(ctx.exception)
        self.assertIn(field_name, message)
        self.assertIn(type(value).__name__, message)

    def test_peer_identity_trusted_for_relay(self) -> None:
        for value in ("false", "true", 0, 1, None):
            with self.subTest(value=value):
                self._assert_rejected(
                    lambda value=value: _peer(trusted_for_relay=value),
                    "trusted_for_relay",
                    value,
                )

    def test_relay_state_flags(self) -> None:
        for field_name in (
            "owner_activated",
            "relay_enabled",
            "auto_relay_enabled",
            "peer_stop_received",
        ):
            for value in ("false", "true", 0, 1, None):
                with self.subTest(field=field_name, value=value):
                    self._assert_rejected(
                        lambda field_name=field_name, value=value: RelayState(
                            chat_id="oc_group_demo", **{field_name: value}
                        ),
                        field_name,
                        value,
                    )

    def test_inbound_message_flags(self) -> None:
        for field_name in ("mentioned_self", "has_images", "is_thread"):
            for value in ("false", "true", 0, 1, None):
                with self.subTest(field=field_name, value=value):
                    self._assert_rejected(
                        lambda field_name=field_name, value=value: _inbound(
                            **{field_name: value}
                        ),
                        field_name,
                        value,
                    )

    def test_inbound_mention_dict_is_bot(self) -> None:
        self._assert_rejected(
            lambda: _inbound(mentions=[{"open_id": "ou_agy_self", "is_bot": "false"}]),
            "Mention.is_bot",
            "false",
        )
        # A Mention instance built loosely through the generated dataclass must
        # also be rejected when it crosses the InboundMessage boundary.
        from feishu_agent_mesh.models_generated import (
            Mention as GeneratedMention,
        )

        self._assert_rejected(
            lambda: _inbound(
                mentions=[GeneratedMention(open_id="ou_agy_self", is_bot="false")]
            ),
            "Mention.is_bot",
            "false",
        )

    def test_mention_and_chat_override_constructors(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            Mention(open_id="ou_agy_self", is_bot="false")
        self.assertIn("is_bot", str(ctx.exception))
        self.assertIn("str", str(ctx.exception))

        for value in ("false", 0, 1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as ctx:
                    ChatOverride(chat_id="oc_group_demo", trusted_for_relay=value)
                self.assertIn("trusted_for_relay", str(ctx.exception))
                self.assertIn(type(value).__name__, str(ctx.exception))


class TestIntegerConstructorsAreStrict(unittest.TestCase):
    def _assert_rejected(self, call, field_name: str, value) -> None:
        with self.assertRaises(ValueError) as ctx:
            call()
        message = str(ctx.exception)
        self.assertIn(field_name, message)
        self.assertIn(type(value).__name__, message)

    def test_relay_max_turns_rejects_string_float_and_bool(self) -> None:
        for value in ("4", 4.5, True, False):
            with self.subTest(value=value):
                self._assert_rejected(
                    lambda value=value: RelayState(
                        chat_id="oc_group_demo", relay_max_turns=value
                    ),
                    "relay_max_turns",
                    value,
                )

    def test_turn_counts_reject_string_float_and_bool(self) -> None:
        for field_name, value in (
            ("local_turn_count", "1"),
            ("local_turn_count", 1.5),
            ("local_turn_count", True),
            ("relay_turn_count", "1"),
            ("relay_turn_count", 1.5),
            ("relay_turn_count", True),
            ("last_peer_turn", "2"),
            ("last_peer_turn", 2.5),
            ("last_peer_turn", True),
        ):
            with self.subTest(field=field_name, value=value):
                self._assert_rejected(
                    lambda field_name=field_name, value=value: RelayState(
                        chat_id="oc_group_demo", **{field_name: value}
                    ),
                    field_name,
                    value,
                )

    def test_negative_counts_are_rejected(self) -> None:
        for field_name in ("local_turn_count", "relay_turn_count", "last_peer_turn"):
            with self.subTest(field=field_name):
                with self.assertRaises(ValueError) as ctx:
                    RelayState(chat_id="oc_group_demo", **{field_name: -1})
                self.assertIn(field_name, str(ctx.exception))


class TestLegalValuesStillConstruct(unittest.TestCase):
    def test_booleans(self) -> None:
        peer = _peer(trusted_for_relay=False)
        self.assertIs(peer.trusted_for_relay, False)

        state = RelayState(
            chat_id="oc_group_demo",
            owner_activated=True,
            relay_enabled=False,
            auto_relay_enabled=True,
            peer_stop_received=False,
        )
        self.assertIs(state.owner_activated, True)
        self.assertIs(state.relay_enabled, False)
        self.assertIs(state.auto_relay_enabled, True)
        self.assertIs(state.peer_stop_received, False)

        message = _inbound(
            mentioned_self=False,
            has_images=True,
            is_thread=False,
            mentions=[{"open_id": "ou_agy_self", "is_bot": True}],
        )
        self.assertIs(message.mentioned_self, False)
        self.assertIs(message.has_images, True)
        self.assertIs(message.is_thread, False)
        self.assertIsInstance(message.mentions[0], Mention)
        self.assertIs(message.mentions[0].is_bot, True)

        self.assertIsNone(ChatOverride(chat_id="oc_a").trusted_for_relay)
        self.assertIs(
            ChatOverride(chat_id="oc_a", trusted_for_relay=True).trusted_for_relay,
            True,
        )
        self.assertIs(
            ChatOverride(chat_id="oc_a", trusted_for_relay=False).trusted_for_relay,
            False,
        )

    def test_integers(self) -> None:
        self.assertEqual(
            RelayState(chat_id="oc_group_demo", relay_max_turns=1).relay_max_turns,
            1,
        )
        self.assertEqual(
            RelayState(chat_id="oc_group_demo", relay_max_turns=12).relay_max_turns,
            12,
        )
        state = RelayState(
            chat_id="oc_group_demo",
            relay_max_turns=4,
            local_turn_count=3,
            last_peer_turn=2,
        )
        self.assertEqual(state.local_turn_count, 3)
        self.assertEqual(state.last_peer_turn, 2)
        self.assertIsNone(RelayState(chat_id="oc_group_demo").last_peer_turn)

        # The v0.1 alias still feeds the v0.2 field.
        self.assertEqual(
            RelayState(chat_id="oc_group_demo", relay_turn_count=2).local_turn_count,
            2,
        )

    def test_peers(self) -> None:
        first = _peer()
        second = _peer(logical_id="agy-kiminai", local_open_id="ou_agy")
        roster = PeerRoster(self_app_id="cli_agy_node", peers=[first, second])
        self.assertEqual(sorted(roster.peers), ["agy-kiminai", "dsh-dafeiyu"])

        as_dict = PeerRoster(
            self_app_id="cli_agy_node", peers={"dsh-dafeiyu": first}
        )
        self.assertIs(as_dict.peers["dsh-dafeiyu"], first)

    def test_wire_projection_still_works(self) -> None:
        peer = _peer(trusted_for_relay=False)
        self.assertIs(peer.to_wire()["trusted_for_relay"], False)
        roster = PeerRoster(self_app_id="cli_agy_node", peers=[peer])
        wire = roster.to_wire()
        self.assertIs(wire["peers"][0]["trusted_for_relay"], False)
        self.assertEqual(
            RelayState(chat_id="oc_group_demo").to_wire()["relay_max_turns"], 4
        )


class TestRosterEntriesMustBePeerIdentity(unittest.TestCase):
    def test_list_entry_raises_value_error_not_attribute_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            PeerRoster(self_app_id="cli_agy_node", peers=["not-a-peer"])
        message = str(ctx.exception)
        self.assertIn("PeerIdentity", message)
        self.assertIn("not-a-peer", message)

    def test_dict_value_raises_value_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            PeerRoster(self_app_id="cli_agy_node", peers={"ghost": 42})
        self.assertIn("PeerIdentity", str(ctx.exception))

    def test_duplicate_logical_id_still_rejected(self) -> None:
        first = _peer()
        second = _peer(display_name="重复的大肥鱼", local_open_id="ou_other")
        with self.assertRaises(ValueError) as ctx:
            PeerRoster(self_app_id="cli_agy_node", peers=[first, second])
        self.assertIn("duplicate", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
