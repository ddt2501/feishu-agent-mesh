"""Wire (JSON) serialization for the v0.2 protocol models.

The schemas are the single source of truth for the WIRE shape, while
:mod:`models` keeps runtime-only conveniences that are deliberately NOT wire
fields:

* ``PeerRoster.peers`` is a ``dict[logical_id, PeerIdentity]`` for O(1) lookups
  but the wire form is an array sorted by ``logical_id`` (reproducible output);
* ``PeerRoster.chat_id`` and ``OutboundPlan.target_peer`` are v0.1 leftovers;
* ``PeerIdentity.local_app_id`` / ``RelayState.relay_turn_count`` /
  ``OutboundPlan.footer_reason`` are legacy property aliases.

``to_wire()`` therefore emits **only** keys the matching schema declares and
omits ``None`` / empty-string / empty-list optional values (``dataclasses.asdict``
would leak ``null`` and the legacy fields, which the closed schemas reject).
``from_wire()`` is the inverse and is guaranteed to round-trip:
``from_wire(to_wire(x)); to_wire(...)`` is stable.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Type, TypeVar

from .models import (
    AtTarget,
    ChatOverride,
    InboundMessage,
    Mention,
    OutboundPlan,
    PeerIdentity,
    PeerRoster,
    RelayState,
)

__all__ = [
    "WireError",
    "at_target_from_wire",
    "at_target_to_wire",
    "chat_override_from_wire",
    "chat_override_to_wire",
    "from_wire",
    "inbound_message_from_wire",
    "inbound_message_to_wire",
    "mention_from_wire",
    "mention_to_wire",
    "outbound_plan_from_wire",
    "outbound_plan_to_wire",
    "peer_identity_from_wire",
    "peer_identity_to_wire",
    "peer_roster_from_wire",
    "peer_roster_to_wire",
    "relay_state_from_wire",
    "relay_state_to_wire",
    "to_wire",
]


class WireError(ValueError):
    """Raised when a runtime object cannot be projected onto a valid wire payload."""


# Feishu app_id: cli_... (used for self_app_id and the peer_app_id fallback).
_APP_ID = "cli_[A-Za-z0-9_-]+"

_T = TypeVar("_T")


def _enum_value(value: Any) -> Any:
    """Render a generated ``str`` Enum member as its plain JSON scalar."""
    return value.value if isinstance(value, Enum) else value


def _optional_str(payload: Dict[str, Any], key: str, value: Optional[str]) -> None:
    if value:
        payload[key] = value


def _check_app_id(field_name: str, value: str) -> str:
    if not re.fullmatch(_APP_ID, value):
        raise WireError(
            f"{field_name} must match ^cli_[A-Za-z0-9_-]+$ on the wire, got {value!r}"
        )
    return value


# --------------------------------------------------------------------------- #
# AtTarget / Mention / ChatOverride / PeerIdentity
# --------------------------------------------------------------------------- #


def at_target_to_wire(target: AtTarget) -> Dict[str, Any]:
    return {"open_id": target.open_id, "display_name": target.display_name}


def at_target_from_wire(payload: Mapping[str, Any]) -> AtTarget:
    return AtTarget(
        open_id=str(payload["open_id"]),
        display_name=str(payload["display_name"]),
    )


def mention_to_wire(mention: Mention) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "open_id": mention.open_id,
        "is_bot": bool(mention.is_bot),
    }
    _optional_str(wire, "name", mention.name)
    return wire


def mention_from_wire(payload: Mapping[str, Any]) -> Mention:
    return Mention(
        open_id=str(payload["open_id"]),
        is_bot=bool(payload["is_bot"]),
        name=payload.get("name"),
    )


def chat_override_to_wire(override: ChatOverride) -> Dict[str, Any]:
    wire: Dict[str, Any] = {"chat_id": override.chat_id}
    _optional_str(wire, "default_peer_logical_id", override.default_peer_logical_id)
    if override.trusted_for_relay is not None:
        wire["trusted_for_relay"] = bool(override.trusted_for_relay)
    return wire


def chat_override_from_wire(payload: Mapping[str, Any]) -> ChatOverride:
    return ChatOverride(
        chat_id=str(payload["chat_id"]),
        default_peer_logical_id=payload.get("default_peer_logical_id"),
        trusted_for_relay=payload.get("trusted_for_relay"),
    )


def peer_identity_to_wire(peer: PeerIdentity) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "logical_id": peer.logical_id,
        "display_name": peer.display_name,
        "local_open_id": peer.local_open_id,
        # Schema defaults exist, but emitting the concrete values keeps the
        # wire payload self-describing and round-trip stable.
        "runtime": _enum_value(peer.runtime),
        "trusted_for_relay": bool(peer.trusted_for_relay),
    }
    peer_app_id = (peer.peer_app_id or "").strip()
    if peer_app_id:
        # An empty string violates the ^cli_ pattern, so it must be omitted.
        wire["peer_app_id"] = _check_app_id("PeerIdentity.peer_app_id", peer_app_id)
    if peer.aliases:
        wire["aliases"] = [str(alias) for alias in peer.aliases]
    return wire


def peer_identity_from_wire(payload: Mapping[str, Any]) -> PeerIdentity:
    return PeerIdentity(
        logical_id=str(payload["logical_id"]),
        display_name=str(payload["display_name"]),
        local_open_id=str(payload["local_open_id"]),
        runtime=payload.get("runtime", "custom"),
        aliases=payload.get("aliases") or [],
        peer_app_id=payload.get("peer_app_id") or "",
        trusted_for_relay=bool(payload.get("trusted_for_relay", True)),
    )


# --------------------------------------------------------------------------- #
# PeerRoster
# --------------------------------------------------------------------------- #


def peer_roster_to_wire(roster: PeerRoster) -> Dict[str, Any]:
    self_app_id = _check_app_id(
        "PeerRoster.self_app_id", (roster.self_app_id or "").strip()
    )
    peers = sorted(roster.peers.values(), key=lambda peer: peer.logical_id)
    wire: Dict[str, Any] = {
        "schema_version": str(roster.schema_version or "0.2"),
        "self_app_id": self_app_id,
        "peers": [peer_identity_to_wire(peer) for peer in peers],
    }
    overrides = sorted(roster.chat_overrides, key=lambda item: item.chat_id)
    if overrides:
        wire["chat_overrides"] = [
            chat_override_to_wire(override) for override in overrides
        ]
    return wire


def peer_roster_from_wire(payload: Mapping[str, Any]) -> PeerRoster:
    return PeerRoster(
        self_app_id=str(payload["self_app_id"]),
        peers=[peer_identity_from_wire(peer) for peer in payload.get("peers") or []],
        chat_overrides=[
            chat_override_from_wire(override)
            for override in payload.get("chat_overrides") or []
        ],
        schema_version=str(payload.get("schema_version", "0.2")),
    )


# --------------------------------------------------------------------------- #
# RelayState
# --------------------------------------------------------------------------- #


def relay_state_to_wire(state: RelayState) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "schema_version": str(state.schema_version or "0.2"),
        "chat_id": state.chat_id,
        "owner_activated": bool(state.owner_activated),
        "relay_enabled": bool(state.relay_enabled),
        "auto_relay_enabled": bool(state.auto_relay_enabled),
        "relay_max_turns": int(state.relay_max_turns),
        "local_turn_count": int(state.local_turn_count),
        "peer_stop_received": bool(state.peer_stop_received),
    }
    if state.last_peer_turn is not None:
        wire["last_peer_turn"] = int(state.last_peer_turn)
    _optional_str(wire, "last_speaker_logical_id", state.last_speaker_logical_id)
    _optional_str(wire, "default_peer_logical_id", state.default_peer_logical_id)
    return wire


def relay_state_from_wire(payload: Mapping[str, Any]) -> RelayState:
    return RelayState(
        chat_id=str(payload["chat_id"]),
        owner_activated=bool(payload.get("owner_activated", False)),
        relay_enabled=bool(payload.get("relay_enabled", True)),
        relay_max_turns=int(payload.get("relay_max_turns", 4)),
        local_turn_count=int(payload.get("local_turn_count", 0)),
        last_peer_turn=payload.get("last_peer_turn"),
        auto_relay_enabled=bool(payload.get("auto_relay_enabled", False)),
        peer_stop_received=bool(payload.get("peer_stop_received", False)),
        last_speaker_logical_id=str(payload.get("last_speaker_logical_id") or ""),
        default_peer_logical_id=str(payload.get("default_peer_logical_id") or ""),
        schema_version=str(payload.get("schema_version", "0.2")),
    )


# --------------------------------------------------------------------------- #
# InboundMessage
# --------------------------------------------------------------------------- #


def inbound_message_to_wire(message: InboundMessage) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "schema_version": str(message.schema_version or "0.2"),
        "chat_id": message.chat_id,
        "message_id": message.message_id,
        "sender_id": message.sender_id,
        "sender_type": _enum_value(message.sender_type),
        "content_type": _enum_value(message.content_type),
        "text": message.text,
        "mentions": [mention_to_wire(mention) for mention in message.mentions],
        "mentioned_self": bool(message.mentioned_self),
        "mentioned_peers": [str(peer) for peer in message.mentioned_peers],
        "has_images": bool(message.has_images),
        "trust_level": _enum_value(message.trust_level),
        "is_thread": bool(message.is_thread),
    }
    _optional_str(wire, "root_id", message.root_id)
    _optional_str(wire, "parent_id", message.parent_id)
    return wire


def inbound_message_from_wire(payload: Mapping[str, Any]) -> InboundMessage:
    return InboundMessage(
        chat_id=str(payload["chat_id"]),
        message_id=str(payload["message_id"]),
        sender_id=str(payload["sender_id"]),
        sender_type=payload["sender_type"],
        text=str(payload.get("text") or ""),
        mentioned_self=bool(payload.get("mentioned_self", False)),
        has_images=bool(payload.get("has_images", False)),
        content_type=payload.get("content_type", "text"),
        mentions=[mention_from_wire(mention) for mention in payload.get("mentions") or []],
        mentioned_peers=list(payload.get("mentioned_peers") or []),
        trust_level=payload.get("trust_level", "group_member"),
        root_id=payload.get("root_id"),
        parent_id=payload.get("parent_id"),
        is_thread=bool(payload.get("is_thread", False)),
        schema_version=str(payload.get("schema_version", "0.2")),
    )


# --------------------------------------------------------------------------- #
# OutboundPlan
# --------------------------------------------------------------------------- #


def outbound_plan_to_wire(plan: OutboundPlan) -> Dict[str, Any]:
    delivery_mode = _enum_value(plan.delivery_mode)
    wire: Dict[str, Any] = {
        "schema_version": str(plan.schema_version or "0.2"),
        "delivery_mode": delivery_mode,
        "body": plan.body,
        "marker": _enum_value(plan.marker),
        "footer": plan.footer or "",
    }
    if delivery_mode == "text_relay":
        if plan.at is None:
            raise WireError(
                "text_relay plan requires `at` so the adapter can render the "
                "real <at user_id=...> tag"
            )
        wire["at"] = at_target_to_wire(plan.at)
    elif plan.at is not None:
        raise WireError("card_report plan must not carry `at`")
    # `target_peer` is intentionally NOT emitted: the closed outbound_plan
    # schema has additionalProperties:false and the field is not part of it.
    return wire


def outbound_plan_from_wire(payload: Mapping[str, Any]) -> OutboundPlan:
    at_payload = payload.get("at")
    return OutboundPlan(
        delivery_mode=payload["delivery_mode"],
        body=str(payload.get("body") or ""),
        marker=payload.get("marker", "none"),
        footer=str(payload.get("footer") or ""),
        at=at_target_from_wire(at_payload) if at_payload is not None else None,
        schema_version=str(payload.get("schema_version", "0.2")),
    )


# --------------------------------------------------------------------------- #
# Generic dispatch (used by the model methods)
# --------------------------------------------------------------------------- #

_TO_WIRE = {
    PeerIdentity: peer_identity_to_wire,
    PeerRoster: peer_roster_to_wire,
    RelayState: relay_state_to_wire,
    InboundMessage: inbound_message_to_wire,
    OutboundPlan: outbound_plan_to_wire,
}

_FROM_WIRE = {
    PeerIdentity: peer_identity_from_wire,
    PeerRoster: peer_roster_from_wire,
    RelayState: relay_state_from_wire,
    InboundMessage: inbound_message_from_wire,
    OutboundPlan: outbound_plan_from_wire,
}


def to_wire(model: Any) -> Dict[str, Any]:
    """Project any protocol model onto its schema-valid wire dictionary."""
    for model_type, encoder in _TO_WIRE.items():
        if isinstance(model, model_type):
            return encoder(model)
    raise WireError(f"no wire encoder for {type(model).__name__}")


def from_wire(model_type: Type[_T], payload: Mapping[str, Any]) -> _T:
    """Rebuild a protocol model from its wire dictionary."""
    decoder = _FROM_WIRE.get(model_type)  # type: ignore[arg-type]
    if decoder is None:
        raise WireError(f"no wire decoder for {model_type!r}")
    return decoder(payload)  # type: ignore[return-value]
