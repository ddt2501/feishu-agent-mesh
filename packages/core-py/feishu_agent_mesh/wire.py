"""Wire (JSON) serialization for the v0.2 protocol models.

The schemas under ``protocol/schema/*.schema.json`` are the single source of
truth for the WIRE shape, while :mod:`models` keeps runtime-only conveniences
that are deliberately NOT wire fields:

* ``PeerRoster.peers`` is a ``dict[logical_id, PeerIdentity]`` for O(1) lookups
  but the wire form is an array sorted by ``logical_id`` (reproducible output);
* ``PeerRoster.chat_id`` and ``OutboundPlan.target_peer`` are v0.1 leftovers;
* ``PeerIdentity.local_app_id`` / ``RelayState.relay_turn_count`` /
  ``OutboundPlan.footer_reason`` are legacy property aliases.

Contract-first rules enforced here:

* ``from_wire()`` VALIDATES the payload against the matching schema plus the
  roster semantic checks (shared with ``tools/schema/validate.py``) BEFORE it
  touches any key. A bad payload always raises :class:`WireError`; a missing
  required key is never a ``KeyError``. Booleans must be real JSON booleans
  (``"false"`` is rejected instead of being coerced by ``bool()``), integers
  must be integers (``999`` is rejected instead of being clamped), enums must
  be declared values, duplicate roster keys are rejected, and
  ``schema_version`` must be exactly ``"0.2"`` (v0.1 must be migrated).
* ``to_wire()`` validates its OWN output with the same function before
  returning it. It emits only schema-declared keys and omits
  ``None`` / empty-string / empty-list optional values (``dataclasses.asdict``
  would leak ``null`` and the legacy fields, which the closed schemas reject).
  ``OutboundPlan.body`` must not contain an ``<at>`` tag or ``@_user_N``
  placeholder, so hand-built plans cannot bypass the adapter-renders-``<at>``
  contract.

``from_wire(to_wire(x)); to_wire(...)`` is stable for every valid model.
"""

from __future__ import annotations

import importlib.util
import re
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Type, TypeVar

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
    """Raised when a wire payload or a runtime object violates the v0.2 contract."""


# Feishu app_id: cli_... (used for self_app_id and the peer_app_id fallback).
_APP_ID = "cli_[A-Za-z0-9_-]+"

_T = TypeVar("_T")


# --------------------------------------------------------------------------- #
# Shared contract validator (tools/schema/validate.py is the one implementation)
# --------------------------------------------------------------------------- #

_REPO_ROOT = Path(__file__).resolve().parents[3]
_VALIDATOR_PATH = _REPO_ROOT / "tools" / "schema" / "validate.py"
_SCHEMA_DIR = _REPO_ROOT / "protocol" / "schema"

_validator_module: Any = None


def _validator() -> Any:
    """Load ``tools/schema/validate.py`` lazily (standalone, zero-dependency)."""
    global _validator_module
    if _validator_module is None:
        if not _VALIDATOR_PATH.is_file():
            raise WireError(
                "cannot locate tools/schema/validate.py relative to the package; "
                "the v0.2 wire layer validates against protocol/schema/*.schema.json "
                "(the single source of truth) and cannot run without it"
            )
        spec = importlib.util.spec_from_file_location(
            "feishu_agent_mesh._schema_validator", _VALIDATOR_PATH
        )
        if spec is None or spec.loader is None:
            raise WireError(f"cannot load schema validator from {_VALIDATOR_PATH}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _validator_module = module
    return _validator_module


def _contract_errors(
    schema_stem: str,
    payload: Any,
    definition: Optional[str] = None,
) -> List[str]:
    if not isinstance(payload, Mapping):
        raise WireError(
            f"{schema_stem} wire payload must be a mapping, "
            f"got {type(payload).__name__}"
        )
    try:
        return _validator().validate_payload(
            schema_stem,
            payload,
            definition=definition,
            schema_dir=_SCHEMA_DIR,
        )
    except WireError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise WireError(
            f"cannot validate {schema_stem} wire payload: {exc}"
        ) from exc


def _require_schema_version(schema_stem: str, payload: Mapping[str, Any]) -> None:
    version = payload.get("schema_version")
    if version != "0.2":
        raise WireError(
            f"{schema_stem}.schema_version must be exactly '0.2', got {version!r}; "
            "v0.1 payloads must be migrated field-by-field (renames are documented "
            "in tools/schema/README.md) — this layer never silently upgrades them"
        )


def _raise_contract_error(
    schema_stem: str,
    definition: Optional[str],
    errors: List[str],
) -> None:
    if errors:
        where = f"{schema_stem}{definition or ''}"
        raise WireError(
            f"{where} wire payload is invalid: " + "; ".join(errors)
        )


def _check_from_wire(
    schema_stem: str,
    payload: Any,
    *,
    definition: Optional[str] = None,
    require_version: bool = False,
) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise WireError(
            f"{schema_stem} wire payload must be a mapping, "
            f"got {type(payload).__name__}"
        )
    if require_version:
        _require_schema_version(schema_stem, payload)
    errors = _contract_errors(schema_stem, payload, definition)
    _raise_contract_error(schema_stem, definition, errors)
    return payload


def _check_to_wire(
    schema_stem: str,
    payload: Dict[str, Any],
    definition: Optional[str] = None,
) -> Dict[str, Any]:
    if definition is None:
        _require_schema_version(schema_stem, payload)
    # Exit check for the adapter-renders-<at> contract: hand-built plans must
    # not smuggle a raw tag/placeholder into `body`.
    body = payload.get("body")
    if schema_stem == "outbound_plan" and isinstance(body, str):
        lowered = body.lower()
        if "<at" in lowered:
            raise WireError(
                "OutboundPlan.body must not contain an <at> tag; carry the target "
                "in `at` and let the adapter render it (plan.body is tag-free)"
            )
        if "@_user_" in lowered:
            raise WireError(
                "OutboundPlan.body must not contain an @_user_N mention "
                "placeholder; strip mention residue before building the plan"
            )
    errors = _contract_errors(schema_stem, payload, definition)
    _raise_contract_error(schema_stem, definition, errors)
    return payload


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _enum_value(value: Any) -> Any:
    """Render a generated ``str`` Enum member as its plain JSON scalar."""
    return value.value if isinstance(value, Enum) else value


def _optional_str(payload: Dict[str, Any], key: str, value: Optional[str]) -> None:
    if value:
        payload[key] = value


def _check_app_id(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(_APP_ID, value):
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
    _check_from_wire("outbound_plan", payload, definition="/$defs/AtTarget")
    return AtTarget(
        open_id=str(payload["open_id"]),
        display_name=str(payload["display_name"]),
    )


def mention_to_wire(mention: Mention) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "open_id": mention.open_id,
        "is_bot": mention.is_bot,
    }
    _optional_str(wire, "name", mention.name)
    return wire


def mention_from_wire(payload: Mapping[str, Any]) -> Mention:
    _check_from_wire(
        "inbound_group_message", payload, definition="/$defs/Mention"
    )
    return Mention(
        open_id=str(payload["open_id"]),
        is_bot=payload["is_bot"],
        name=payload.get("name"),
    )


def chat_override_to_wire(override: ChatOverride) -> Dict[str, Any]:
    wire: Dict[str, Any] = {"chat_id": override.chat_id}
    _optional_str(wire, "default_peer_logical_id", override.default_peer_logical_id)
    if override.trusted_for_relay is not None:
        wire["trusted_for_relay"] = override.trusted_for_relay
    return wire


def chat_override_from_wire(payload: Mapping[str, Any]) -> ChatOverride:
    _check_from_wire("peer_roster", payload, definition="/$defs/ChatOverride")
    trusted = payload.get("trusted_for_relay")
    return ChatOverride(
        chat_id=str(payload["chat_id"]),
        default_peer_logical_id=payload.get("default_peer_logical_id"),
        trusted_for_relay=trusted,
    )


def peer_identity_to_wire(peer: PeerIdentity) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "logical_id": peer.logical_id,
        "display_name": peer.display_name,
        "local_open_id": peer.local_open_id,
        # Schema defaults exist, but emitting the concrete values keeps the
        # wire payload self-describing and round-trip stable.
        "runtime": _enum_value(peer.runtime),
        "trusted_for_relay": peer.trusted_for_relay,
    }
    peer_app_id = peer.peer_app_id
    if isinstance(peer_app_id, str):
        peer_app_id = peer_app_id.strip()
    if peer_app_id:
        # An empty string violates the ^cli_ pattern, so it must be omitted.
        wire["peer_app_id"] = _check_app_id("PeerIdentity.peer_app_id", peer_app_id)
    if peer.aliases:
        wire["aliases"] = list(peer.aliases)
    return wire


def peer_identity_from_wire(payload: Mapping[str, Any]) -> PeerIdentity:
    _check_from_wire("peer_roster", payload, definition="/$defs/PeerIdentity")
    return PeerIdentity(
        logical_id=str(payload["logical_id"]),
        display_name=str(payload["display_name"]),
        local_open_id=str(payload["local_open_id"]),
        runtime=payload.get("runtime", "custom"),
        aliases=payload.get("aliases") or [],
        peer_app_id=payload.get("peer_app_id") or "",
        trusted_for_relay=payload.get("trusted_for_relay", True),
    )


# --------------------------------------------------------------------------- #
# PeerRoster
# --------------------------------------------------------------------------- #


def peer_roster_to_wire(roster: PeerRoster) -> Dict[str, Any]:
    self_app_id = roster.self_app_id
    if isinstance(self_app_id, str):
        self_app_id = self_app_id.strip()
    self_app_id = _check_app_id("PeerRoster.self_app_id", self_app_id)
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
    # Validation (including roster uniqueness) runs BEFORE any key access, so
    # duplicate logical_id/local_open_id/chat_id and missing keys are WireError.
    _check_from_wire("peer_roster", payload, require_version=True)
    return PeerRoster(
        self_app_id=str(payload["self_app_id"]),
        peers=[
            peer_identity_from_wire(peer) for peer in payload.get("peers") or []
        ],
        chat_overrides=[
            chat_override_from_wire(override)
            for override in payload.get("chat_overrides") or []
        ],
        schema_version=str(payload["schema_version"]),
    )


# --------------------------------------------------------------------------- #
# RelayState
# --------------------------------------------------------------------------- #


def relay_state_to_wire(state: RelayState) -> Dict[str, Any]:
    wire: Dict[str, Any] = {
        "schema_version": str(state.schema_version or "0.2"),
        "chat_id": state.chat_id,
        "owner_activated": state.owner_activated,
        "relay_enabled": state.relay_enabled,
        "auto_relay_enabled": state.auto_relay_enabled,
        "relay_max_turns": state.relay_max_turns,
        "local_turn_count": state.local_turn_count,
        "peer_stop_received": state.peer_stop_received,
    }
    if state.last_peer_turn is not None:
        wire["last_peer_turn"] = state.last_peer_turn
    _optional_str(wire, "last_speaker_logical_id", state.last_speaker_logical_id)
    _optional_str(wire, "default_peer_logical_id", state.default_peer_logical_id)
    return wire


def relay_state_from_wire(payload: Mapping[str, Any]) -> RelayState:
    _check_from_wire("relay_state", payload, require_version=True)
    last_peer_turn = payload.get("last_peer_turn")
    return RelayState(
        chat_id=str(payload["chat_id"]),
        # Real JSON booleans only: schema type validation already rejected
        # strings such as "false" before this line.
        owner_activated=payload["owner_activated"],
        relay_enabled=payload["relay_enabled"],
        # 99 / "4" / 4.5 are rejected by the schema, never clamped here.
        relay_max_turns=payload["relay_max_turns"],
        local_turn_count=payload["local_turn_count"],
        last_peer_turn=None if last_peer_turn is None else int(last_peer_turn),
        auto_relay_enabled=payload["auto_relay_enabled"],
        peer_stop_received=payload.get("peer_stop_received", False),
        last_speaker_logical_id=str(payload.get("last_speaker_logical_id") or ""),
        default_peer_logical_id=str(payload.get("default_peer_logical_id") or ""),
        schema_version=str(payload["schema_version"]),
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
        "mentioned_self": message.mentioned_self,
        "mentioned_peers": list(message.mentioned_peers),
        "has_images": message.has_images,
        "trust_level": _enum_value(message.trust_level),
        "is_thread": message.is_thread,
    }
    _optional_str(wire, "root_id", message.root_id)
    _optional_str(wire, "parent_id", message.parent_id)
    return wire


def inbound_message_from_wire(payload: Mapping[str, Any]) -> InboundMessage:
    _check_from_wire("inbound_group_message", payload, require_version=True)
    return InboundMessage(
        chat_id=str(payload["chat_id"]),
        message_id=str(payload["message_id"]),
        sender_id=str(payload["sender_id"]),
        sender_type=payload["sender_type"],
        text=str(payload["text"]),
        mentioned_self=payload["mentioned_self"],
        has_images=payload["has_images"],
        content_type=payload["content_type"],
        mentions=[
            mention_from_wire(mention) for mention in payload["mentions"]
        ],
        mentioned_peers=list(payload["mentioned_peers"]),
        trust_level=payload["trust_level"],
        root_id=payload.get("root_id"),
        parent_id=payload.get("parent_id"),
        is_thread=payload.get("is_thread", False),
        schema_version=str(payload["schema_version"]),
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
    _check_from_wire("outbound_plan", payload, require_version=True)
    at_payload = payload.get("at")
    return OutboundPlan(
        delivery_mode=payload["delivery_mode"],
        body=str(payload["body"]),
        marker=payload["marker"],
        footer=str(payload["footer"]),
        at=at_target_from_wire(at_payload) if at_payload is not None else None,
        schema_version=str(payload["schema_version"]),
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

# model -> (schema stem, optional $defs definition)
_SCHEMA_TARGET = {
    PeerIdentity: ("peer_roster", "/$defs/PeerIdentity"),
    PeerRoster: ("peer_roster", None),
    RelayState: ("relay_state", None),
    InboundMessage: ("inbound_group_message", None),
    OutboundPlan: ("outbound_plan", None),
}


def to_wire(model: Any) -> Dict[str, Any]:
    """Project any protocol model onto its schema-valid wire dictionary."""
    for model_type, encoder in _TO_WIRE.items():
        if isinstance(model, model_type):
            payload = encoder(model)
            schema_stem, definition = _SCHEMA_TARGET[model_type]
            return _check_to_wire(schema_stem, payload, definition)
    raise WireError(f"no wire encoder for {type(model).__name__}")


def from_wire(model_type: Type[_T], payload: Mapping[str, Any]) -> _T:
    """Rebuild a protocol model from a wire dictionary after contract validation."""
    decoder = _FROM_WIRE.get(model_type)  # type: ignore[arg-type]
    if decoder is None:
        raise WireError(f"no wire decoder for {model_type!r}")
    return decoder(payload)  # type: ignore[return-value]
