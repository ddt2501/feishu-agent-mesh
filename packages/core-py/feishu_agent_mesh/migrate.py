"""Explicit v0.1 -> v0.2 payload migration helpers.

``wire.from_wire()`` intentionally rejects ``schema_version == "0.1"``. Callers
with persisted v0.1 JSON payloads MUST run these explicit field-by-field
converters first; both helpers validate the resulting v0.2 structure via
``from_wire()`` and ``to_wire()`` so every schema and semantic invariant holds.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from .models import PeerRoster, RelayState
from .wire import WireError, from_wire, to_wire

__all__ = [
    "migrate_v01_peer_roster",
    "migrate_v01_relay_state",
]


def _require_v01_mapping(name: str, payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise WireError(
            f"{name} v0.1 payload must be a mapping, got {type(payload).__name__}"
        )
    version = payload.get("schema_version")
    if version != "0.1":
        raise WireError(
            f"{name}.schema_version must be exactly '0.1' for migration, got {version!r}"
        )
    return dict(payload)


def migrate_v01_peer_roster(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Migrate a v0.1 ``PeerRoster`` payload to a validated v0.2 wire dict."""
    migrated = _require_v01_mapping("peer_roster", payload)

    has_local_app_id = "local_app_id" in migrated
    local_app_id = migrated.pop("local_app_id", None)
    if has_local_app_id:
        if not isinstance(local_app_id, str):
            raise WireError(
                "peer_roster.local_app_id must be a string, "
                f"got {type(local_app_id).__name__}"
            )
        self_app_id = migrated.get("self_app_id")
        if self_app_id is not None:
            if self_app_id != local_app_id:
                raise WireError(
                    "peer_roster has conflicting local_app_id and self_app_id: "
                    f"{local_app_id!r} != {self_app_id!r}"
                )
        else:
            migrated["self_app_id"] = local_app_id

    if "chat_id" in migrated:
        chat_id = migrated.pop("chat_id")
        if chat_id is not None:
            if not isinstance(chat_id, str):
                raise WireError(
                    "peer_roster.chat_id must be a string, "
                    f"got {type(chat_id).__name__}"
                )
            if chat_id:
                raw_overrides = migrated.get("chat_overrides")
                if raw_overrides is None:
                    migrated["chat_overrides"] = [{"chat_id": chat_id}]
                elif isinstance(raw_overrides, list):
                    already_present = any(
                        isinstance(item, Mapping) and item.get("chat_id") == chat_id
                        for item in raw_overrides
                    )
                    if not already_present:
                        migrated["chat_overrides"] = [
                            *raw_overrides,
                            {"chat_id": chat_id},
                        ]
                else:
                    raise WireError(
                        "peer_roster.chat_overrides must be a list, "
                        f"got {type(raw_overrides).__name__}"
                    )

    raw_peers = migrated.get("peers")
    if isinstance(raw_peers, list):
        migrated_peers: List[Any] = []
        for index, raw_peer in enumerate(raw_peers):
            if not isinstance(raw_peer, Mapping):
                migrated_peers.append(raw_peer)
                continue
            peer = dict(raw_peer)
            if "local_app_id" in peer:
                p_local_app_id = peer.pop("local_app_id")
                if p_local_app_id is not None:
                    if not isinstance(p_local_app_id, str):
                        raise WireError(
                            f"peer_roster.peers[{index}].local_app_id must be a string, "
                            f"got {type(p_local_app_id).__name__}"
                        )
                    p_peer_app_id = peer.get("peer_app_id")
                    if p_local_app_id:
                        if p_peer_app_id is not None and p_peer_app_id != p_local_app_id:
                            raise WireError(
                                f"peer_roster.peers[{index}] has conflicting local_app_id "
                                f"and peer_app_id: {p_local_app_id!r} != {p_peer_app_id!r}"
                            )
                        if p_peer_app_id is None:
                            peer["peer_app_id"] = p_local_app_id
            migrated_peers.append(peer)
        migrated["peers"] = migrated_peers

    migrated["schema_version"] = "0.2"
    model = from_wire(PeerRoster, migrated)
    return to_wire(model)


def migrate_v01_relay_state(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Migrate a v0.1 ``RelayState`` payload to a validated v0.2 wire dict."""
    migrated = _require_v01_mapping("relay_state", payload)

    if "relay_turn_count" in migrated:
        relay_turn_count = migrated.pop("relay_turn_count")
        if isinstance(relay_turn_count, bool) or not isinstance(relay_turn_count, int):
            raise WireError(
                "relay_state.relay_turn_count must be an integer, "
                f"got {type(relay_turn_count).__name__}"
            )
        if "local_turn_count" in migrated:
            local_turn_count = migrated["local_turn_count"]
            if isinstance(local_turn_count, bool) or not isinstance(
                local_turn_count, int
            ):
                raise WireError(
                    "relay_state.local_turn_count must be an integer, "
                    f"got {type(local_turn_count).__name__}"
                )
            if local_turn_count != relay_turn_count:
                raise WireError(
                    "relay_state has conflicting relay_turn_count and local_turn_count: "
                    f"{relay_turn_count!r} != {local_turn_count!r}"
                )
        else:
            migrated["local_turn_count"] = relay_turn_count

    migrated["schema_version"] = "0.2"
    migrated["auto_relay_enabled"] = False
    migrated["peer_stop_received"] = False
    model = from_wire(RelayState, migrated)
    return to_wire(model)
