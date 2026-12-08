"""Behavior layer for Feishu Agent Mesh protocol models (v0.2).

The field definitions live in the single source of truth
(`protocol/schema/*.schema.json`) and are rendered into
`models_generated.py`. This module re-exports the generated enums, subclasses
the generated dataclasses to add the reference-core behavior, and keeps the
v0.1 constructor/field aliases so existing `guard.py` callers and tests keep
working:

* ``PeerRoster.local_app_id`` -> ``self_app_id``
* ``PeerIdentity.local_app_id`` -> ``peer_app_id``
* ``RelayState.relay_turn_count`` -> ``local_turn_count``
* ``OutboundPlan.footer_reason`` -> ``footer``
* ``PeerRoster.peers`` stays a ``dict[logical_id, PeerIdentity]`` for O(1)
  lookups by the guard, even though the wire schema uses an array.

Wire serialization lives in :mod:`feishu_agent_mesh.wire` and is exposed here as
``to_wire()`` / ``from_wire()`` on every model (see ``_WireMixin``). Those are
the ONLY supported way to produce JSON: `dataclasses.asdict` leaks runtime-only
fields and ``null`` values that the closed v0.2 schemas reject. Both directions
validate against the schemas and raise :class:`WireError` on any violation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from . import models_generated as _generated
from .models_generated import (
    AgentRuntime,
    AtTarget,
    ChatOverride,
    ContentType,
    ControlMarker,
    DeliveryMode,
    Mention,
    SenderType,
    TrustLevel,
)

__all__ = [
    "AgentRuntime",
    "AtTarget",
    "ChatOverride",
    "ContentType",
    "ControlMarker",
    "DeliveryMode",
    "InboundDecision",
    "InboundGroupMessage",
    "InboundMessage",
    "Mention",
    "OutboundPlan",
    "PeerIdentity",
    "PeerRoster",
    "RelayPolicy",
    "RelayState",
    "SenderType",
    "TrustLevel",
]


MIN_RELAY_MAX_TURNS = 1
MAX_RELAY_MAX_TURNS = 12
DEFAULT_RELAY_MAX_TURNS = 4


def _coerce_enum(enum_type: Any, value: Any) -> Any:
    """Best-effort enum coercion that never breaks legacy loose-string callers."""
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(value)
    except (ValueError, TypeError):
        return value


class _WireMixin:
    """Json wire projection shared by every protocol model.

    The implementation lives in :mod:`feishu_agent_mesh.wire` (imported lazily
    to avoid a module cycle) and emits ONLY schema-declared keys, omitting
    ``None`` / empty-string / empty-list optional values.
    """

    def to_wire(self) -> Dict[str, Any]:
        from .wire import to_wire

        return to_wire(self)

    @classmethod
    def from_wire(cls, payload: Mapping[str, Any]) -> Any:
        from .wire import from_wire

        return from_wire(cls, payload)


@dataclass(init=False)
class PeerIdentity(_WireMixin, _generated.PeerIdentity):
    """A single peer agent as seen from THIS node's Feishu app_id scope."""

    def __init__(
        self,
        logical_id: str,
        display_name: str,
        local_open_id: str,
        runtime: str = "custom",
        aliases: Optional[Iterable[str]] = None,
        local_app_id: str = "",
        trusted_for_relay: bool = True,
        *,
        peer_app_id: str = "",
    ) -> None:
        if local_app_id and peer_app_id and local_app_id != peer_app_id:
            raise ValueError(
                "local_app_id (v0.1 alias) and peer_app_id (v0.2) disagree: "
                f"{local_app_id!r} != {peer_app_id!r}"
            )
        super().__init__(
            logical_id=logical_id,
            display_name=display_name,
            local_open_id=local_open_id,
            peer_app_id=peer_app_id or local_app_id,
            runtime=_coerce_enum(AgentRuntime, runtime),
            aliases=list(aliases or []),
            trusted_for_relay=bool(trusted_for_relay),
        )

    @property
    def local_app_id(self) -> str:
        """v0.1 compatibility alias for :attr:`peer_app_id`."""
        return self.peer_app_id or ""

    @local_app_id.setter
    def local_app_id(self, value: str) -> None:
        self.peer_app_id = value or ""

    def matches_query(self, query: str) -> bool:
        q = (query or "").strip().lower()
        if not q:
            return False
        if q == self.logical_id.lower() or q == self.display_name.lower():
            return True
        return any(q == a.strip().lower() for a in self.aliases if a.strip())


@dataclass(init=False)
class PeerRoster(_WireMixin, _generated.PeerRoster):
    """App-scoped peer directory with per-chat overrides and O(1) peer lookup."""

    peers: Dict[str, PeerIdentity] = field(default_factory=dict)
    chat_id: str = ""

    def __init__(
        self,
        local_app_id: str = "",
        chat_id: str = "",
        peers: Optional[Any] = None,
        *,
        self_app_id: str = "",
        chat_overrides: Optional[Iterable[ChatOverride]] = None,
        schema_version: str = "0.2",
    ) -> None:
        if local_app_id and self_app_id and local_app_id != self_app_id:
            raise ValueError(
                "local_app_id (v0.1 alias) and self_app_id (v0.2) disagree: "
                f"{local_app_id!r} != {self_app_id!r}"
            )
        self.schema_version = schema_version
        self.self_app_id = self_app_id or local_app_id
        self.chat_id = chat_id
        self.chat_overrides = list(chat_overrides or [])
        self.peers = self._normalize_peers(peers)

    @staticmethod
    def _normalize_peers(peers: Optional[Any]) -> Dict[str, PeerIdentity]:
        if peers is None:
            return {}
        if isinstance(peers, dict):
            return dict(peers)
        normalized: Dict[str, PeerIdentity] = {}
        for peer in peers:
            key = peer.logical_id
            if key in normalized:
                # Silently overwriting would drop a peer from the roster (and
                # from the wire array) without any error.
                raise ValueError(
                    f"duplicate peer logical_id {key!r} in peers; every peer "
                    "must have a unique logical_id (first seen as "
                    f"{normalized[key]!r})"
                )
            normalized[key] = peer
        return normalized

    @property
    def local_app_id(self) -> str:
        """v0.1 compatibility alias for :attr:`self_app_id`."""
        return self.self_app_id or ""

    @local_app_id.setter
    def local_app_id(self, value: str) -> None:
        self.self_app_id = value or ""

    def register(self, peer: PeerIdentity) -> None:
        self.peers[peer.logical_id] = peer

    def find_by_open_id(self, open_id: str) -> Optional[PeerIdentity]:
        oid = (open_id or "").strip()
        if not oid:
            return None
        for peer in self.peers.values():
            if peer.local_open_id == oid:
                return peer
        return None

    def find_by_app_id(self, app_id: str) -> Optional[PeerIdentity]:
        aid = (app_id or "").strip()
        if not aid:
            return None
        for peer in self.peers.values():
            if peer.peer_app_id and peer.peer_app_id == aid:
                return peer
        return None

    def resolve_target(self, target_query: str) -> Optional[PeerIdentity]:
        """Resolve a logical_id, display_name, or alias to a local PeerIdentity."""
        for peer in self.peers.values():
            if peer.matches_query(target_query):
                return peer
        return None

    def single_trusted_peer(self) -> Optional[PeerIdentity]:
        trusted = [p for p in self.peers.values() if p.trusted_for_relay]
        return trusted[0] if len(trusted) == 1 else None

    def chat_override(self, chat_id: str) -> Optional[ChatOverride]:
        """Return the per-chat override for ``chat_id``, if any."""
        for override in self.chat_overrides:
            if override.chat_id == chat_id:
                return override
        return None


@dataclass
class RelayPolicy:
    """Node-level identity and safety guardrails for group relay."""

    self_logical_id: str
    self_display_name: str
    self_app_id: str
    self_open_id: str
    owner_open_ids: Tuple[str, ...]
    default_max_turns: int = DEFAULT_RELAY_MAX_TURNS
    allow_auto_bind_on_owner_group: bool = True

    def clamp_turns(self, value: int) -> int:
        return max(MIN_RELAY_MAX_TURNS, min(MAX_RELAY_MAX_TURNS, int(value)))


@dataclass(init=False)
class RelayState(_WireMixin, _generated.RelayState):
    """Mutable per-group relay state and circuit breaker counters.

    Constructor arguments are validated, never clamped: ``relay_max_turns``
    must be within 1..12 and ``local_turn_count`` must be >= 0 (``ValueError``
    otherwise), so a misconfigured breaker fails loudly at construction.
    """

    def __init__(
        self,
        chat_id: str,
        owner_activated: bool = False,
        relay_enabled: bool = True,
        relay_max_turns: int = DEFAULT_RELAY_MAX_TURNS,
        relay_turn_count: int = 0,
        last_speaker_logical_id: str = "",
        default_peer_logical_id: str = "",
        *,
        local_turn_count: Optional[int] = None,
        last_peer_turn: Optional[int] = None,
        auto_relay_enabled: bool = False,
        peer_stop_received: bool = False,
        schema_version: str = "0.2",
    ) -> None:
        # Out-of-range values are a caller bug, not something to clamp: a
        # silent clamp would hide a misconfigured circuit breaker.
        if relay_max_turns is None:
            relay_max_turns = DEFAULT_RELAY_MAX_TURNS
        turns = int(relay_max_turns)
        if not (MIN_RELAY_MAX_TURNS <= turns <= MAX_RELAY_MAX_TURNS):
            raise ValueError(
                f"relay_max_turns must be between {MIN_RELAY_MAX_TURNS} and "
                f"{MAX_RELAY_MAX_TURNS}, got {relay_max_turns!r}"
            )
        if local_turn_count is None:
            local_turn_count = relay_turn_count
        count = int(local_turn_count)
        if count < 0:
            raise ValueError(
                f"local_turn_count must be >= 0, got {local_turn_count!r}"
            )
        super().__init__(
            schema_version=schema_version,
            chat_id=chat_id,
            owner_activated=bool(owner_activated),
            relay_enabled=bool(relay_enabled),
            auto_relay_enabled=bool(auto_relay_enabled),
            relay_max_turns=turns,
            local_turn_count=count,
            last_peer_turn=last_peer_turn,
            peer_stop_received=bool(peer_stop_received),
            last_speaker_logical_id=last_speaker_logical_id or "",
            default_peer_logical_id=default_peer_logical_id or "",
        )

    @property
    def relay_turn_count(self) -> int:
        """v0.1 compatibility alias for :attr:`local_turn_count`."""
        return self.local_turn_count

    @relay_turn_count.setter
    def relay_turn_count(self, value: int) -> None:
        self.local_turn_count = max(0, int(value or 0))


@dataclass(init=False)
class InboundMessage(_WireMixin, _generated.InboundGroupMessage):
    """Normalized Feishu group message event consumed by MeshRelayGuard."""

    def __init__(
        self,
        chat_id: str,
        message_id: str,
        sender_id: str,
        sender_type: str,
        text: str,
        mentioned_self: bool,
        has_images: bool = False,
        *,
        content_type: str = "text",
        mentions: Optional[Iterable[Any]] = None,
        mentioned_peers: Optional[Iterable[str]] = None,
        trust_level: str = "group_member",
        root_id: Optional[str] = None,
        parent_id: Optional[str] = None,
        is_thread: bool = False,
        schema_version: str = "0.2",
    ) -> None:
        super().__init__(
            schema_version=schema_version,
            chat_id=chat_id,
            message_id=message_id,
            sender_id=sender_id,
            sender_type=_coerce_enum(SenderType, sender_type),
            content_type=_coerce_enum(ContentType, content_type),
            text=text,
            mentions=[
                mention
                if isinstance(mention, Mention)
                else Mention(
                    open_id=str(mention.get("open_id", "")),
                    name=mention.get("name"),
                    is_bot=bool(mention.get("is_bot", False)),
                )
                for mention in (mentions or [])
            ],
            mentioned_self=bool(mentioned_self),
            mentioned_peers=list(mentioned_peers or []),
            has_images=bool(has_images),
            trust_level=_coerce_enum(TrustLevel, trust_level),
            root_id=root_id,
            parent_id=parent_id,
            is_thread=bool(is_thread),
        )


@dataclass
class InboundDecision:
    """Guard verdict for an incoming group message."""

    action: str  # "ignore" | "emergency_stop" | "owner_turn" | "peer_turn"
    reason: str
    force_read_only: bool = True
    allow_chat_media_mount: bool = False
    allow_outbound_images: bool = False
    peer: Optional[PeerIdentity] = None
    turn_index: int = 0
    is_final_turn: bool = False


@dataclass(init=False)
class OutboundPlan(_WireMixin, _generated.OutboundPlan):
    """Dual-mode delivery plan produced after an agent turn finishes."""

    target_peer: Optional[PeerIdentity] = None

    def __init__(
        self,
        delivery_mode: str,
        body: str,
        target_peer: Optional[PeerIdentity] = None,
        marker: ControlMarker = ControlMarker.NONE,
        footer_reason: str = "",
        *,
        at: Optional[Any] = None,
        footer: Optional[str] = None,
        schema_version: str = "0.2",
    ) -> None:
        if at is not None and not isinstance(at, AtTarget):
            at = AtTarget(
                open_id=str(at.get("open_id", "")),
                display_name=str(at.get("display_name", "")),
            )
        super().__init__(
            schema_version=schema_version,
            delivery_mode=_coerce_enum(DeliveryMode, delivery_mode),
            body=body,
            marker=_coerce_enum(ControlMarker, marker),
            footer=footer if footer is not None else footer_reason,
            at=at,
        )
        self.target_peer = target_peer

    @property
    def footer_reason(self) -> str:
        """v0.1 compatibility alias for :attr:`footer`."""
        return self.footer

    @footer_reason.setter
    def footer_reason(self, value: str) -> None:
        self.footer = value or ""


# ``InboundGroupMessage`` is the wire-model name; from the reference core's
# point of view it is the same object as the behavior-rich ``InboundMessage``.
InboundGroupMessage = InboundMessage
