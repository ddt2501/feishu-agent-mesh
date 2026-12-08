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
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from . import models_generated as _generated
from .models_generated import (
    AgentRuntime,
    AtTarget,
    ContentType,
    ControlMarker,
    DeliveryMode,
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


def _require_bool(
    field_name: str, value: Any, *, allow_none: bool = False
) -> Optional[bool]:
    """Return ``value`` only if it is a real ``bool`` (never a truthy string).

    ``bool("false") == True`` is the classic silent-flip bug: it can enable
    relay, claim owner activation, or mark a message as a mention. The runtime
    constructors therefore reject anything that is not a real bool instead of
    coercing it, naming the field and the actual type in the error.
    """
    if value is None:
        if allow_none:
            return None
        raise ValueError(
            f"{field_name} must be a bool, got NoneType (None)"
        )
    if not isinstance(value, bool):
        raise ValueError(
            f"{field_name} must be a bool, got {type(value).__name__} ({value!r})"
        )
    return value


def _require_int(
    field_name: str, value: Any, *, minimum: Optional[int] = None
) -> int:
    """Return ``value`` only if it is a real ``int`` (bools/floats/strs rejected).

    ``int("4")`` and ``int(4.5)`` silently accept values that the closed v0.2
    schema would later reject (or truncate), and ``True`` is an ``int`` in
    Python. The runtime constructors keep the same strictness as ``from_wire``.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"{field_name} must be an int, got {type(value).__name__} ({value!r})"
        )
    if minimum is not None and value < minimum:
        raise ValueError(f"{field_name} must be >= {minimum}, got {value!r}")
    return value


@dataclass(init=False)
class Mention(_generated.Mention):
    """A single resolved mention target with a strict boolean constructor."""

    def __init__(
        self, open_id: str, is_bot: bool, name: Optional[str] = None
    ) -> None:
        super().__init__(
            open_id=open_id,
            is_bot=_require_bool("Mention.is_bot", is_bot),
            name=name,
        )


@dataclass(init=False)
class ChatOverride(_generated.ChatOverride):
    """Per-chat relay override with a strict optional boolean constructor."""

    def __init__(
        self,
        chat_id: str,
        default_peer_logical_id: Optional[str] = None,
        trusted_for_relay: Optional[bool] = None,
    ) -> None:
        super().__init__(
            chat_id=chat_id,
            default_peer_logical_id=default_peer_logical_id,
            trusted_for_relay=_require_bool(
                "ChatOverride.trusted_for_relay",
                trusted_for_relay,
                allow_none=True,
            ),
        )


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
            trusted_for_relay=_require_bool(
                "PeerIdentity.trusted_for_relay", trusted_for_relay
            ),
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


def _require_peer(peer: Any) -> "PeerIdentity":
    """Reject non-PeerIdentity roster entries instead of raising AttributeError."""
    if not isinstance(peer, PeerIdentity):
        raise ValueError(
            "PeerRoster.peers entries must be PeerIdentity instances, "
            f"got {type(peer).__name__} ({peer!r})"
        )
    return peer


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
            for peer in peers.values():
                _require_peer(peer)
            return dict(peers)
        normalized: Dict[str, PeerIdentity] = {}
        for peer in peers:
            _require_peer(peer)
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
        _require_peer(peer)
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

    def is_peer_trusted_in_chat(self, peer: PeerIdentity, chat_id: str) -> bool:
        override = self.chat_override(chat_id) if chat_id else None
        if override is not None and override.trusted_for_relay is not None:
            return override.trusted_for_relay
        return peer.trusted_for_relay

    def default_peer_for_chat(self, chat_id: str) -> Optional[PeerIdentity]:
        override = self.chat_override(chat_id)
        if override is None or not override.default_peer_logical_id:
            return None
        peer = self.peers.get(override.default_peer_logical_id)
        if peer is not None and self.is_peer_trusted_in_chat(peer, chat_id):
            return peer
        return None

    def single_trusted_peer(self, chat_id: str = "") -> Optional[PeerIdentity]:
        if chat_id:
            trusted = [
                p
                for p in self.peers.values()
                if self.is_peer_trusted_in_chat(p, chat_id)
            ]
        else:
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
    fail_closed_auto_relay_on_peer_stop: bool = False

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
        # silent clamp would hide a misconfigured circuit breaker. Types are
        # checked as strictly as the wire layer: "4", 4.5 and True are not
        # integers here (bool is an int subclass in Python, hence the guard).
        if relay_max_turns is None:
            relay_max_turns = DEFAULT_RELAY_MAX_TURNS
        turns = _require_int("RelayState.relay_max_turns", relay_max_turns)
        if not (MIN_RELAY_MAX_TURNS <= turns <= MAX_RELAY_MAX_TURNS):
            raise ValueError(
                f"relay_max_turns must be between {MIN_RELAY_MAX_TURNS} and "
                f"{MAX_RELAY_MAX_TURNS}, got {relay_max_turns!r}"
            )
        if local_turn_count is None:
            count = _require_int(
                "RelayState.relay_turn_count", relay_turn_count, minimum=0
            )
        else:
            count = _require_int(
                "RelayState.local_turn_count", local_turn_count, minimum=0
            )
        if last_peer_turn is not None:
            last_peer_turn = _require_int(
                "RelayState.last_peer_turn", last_peer_turn, minimum=0
            )
        super().__init__(
            schema_version=schema_version,
            chat_id=chat_id,
            owner_activated=_require_bool(
                "RelayState.owner_activated", owner_activated
            ),
            relay_enabled=_require_bool(
                "RelayState.relay_enabled", relay_enabled
            ),
            auto_relay_enabled=_require_bool(
                "RelayState.auto_relay_enabled", auto_relay_enabled
            ),
            relay_max_turns=turns,
            local_turn_count=count,
            last_peer_turn=last_peer_turn,
            peer_stop_received=_require_bool(
                "RelayState.peer_stop_received", peer_stop_received
            ),
            last_speaker_logical_id=last_speaker_logical_id or "",
            default_peer_logical_id=default_peer_logical_id or "",
        )

    @property
    def relay_turn_count(self) -> int:
        """v0.1 compatibility alias for :attr:`local_turn_count`."""
        return self.local_turn_count

    @relay_turn_count.setter
    def relay_turn_count(self, value: int) -> None:
        self.local_turn_count = _require_int(
            "RelayState.relay_turn_count", value, minimum=0
        )


def _mention_from_any(mention: Any) -> Mention:
    """Normalize a Mention or mapping into the strict Mention constructor.

    The mapping path keeps the old ``is_bot=False`` default for legacy callers
    but no longer coerces strings: ``{"is_bot": "false"}`` raises instead of
    silently becoming True.
    """
    if isinstance(mention, _generated.Mention):
        open_id, is_bot, name = mention.open_id, mention.is_bot, mention.name
    else:
        open_id = str(mention.get("open_id", ""))
        is_bot = mention.get("is_bot", False)
        name = mention.get("name")
    return Mention(open_id=open_id, is_bot=is_bot, name=name)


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
            mentions=[_mention_from_any(mention) for mention in (mentions or [])],
            mentioned_self=_require_bool(
                "InboundMessage.mentioned_self", mentioned_self
            ),
            mentioned_peers=list(mentioned_peers or []),
            has_images=_require_bool("InboundMessage.has_images", has_images),
            trust_level=_coerce_enum(TrustLevel, trust_level),
            root_id=root_id,
            parent_id=parent_id,
            is_thread=_require_bool("InboundMessage.is_thread", is_thread),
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
    trust_level: TrustLevel = TrustLevel.GROUP_MEMBER
    peer_stop_plans: List["OutboundPlan"] = field(default_factory=list)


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
