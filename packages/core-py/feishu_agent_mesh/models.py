"""Core data models for Feishu Agent Mesh protocol (v0.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


MIN_RELAY_MAX_TURNS = 1
MAX_RELAY_MAX_TURNS = 12
DEFAULT_RELAY_MAX_TURNS = 4


class ControlMarker(str, Enum):
    NONE = "none"
    DONE = "done"
    NEEDS_OWNER = "needs_owner"
    HANDOFF = "handoff"


@dataclass
class PeerIdentity:
    """A single peer agent as seen from THIS node's Feishu app_id scope."""

    logical_id: str
    display_name: str
    local_open_id: str
    runtime: str = "custom"
    aliases: List[str] = field(default_factory=list)
    local_app_id: str = ""
    trusted_for_relay: bool = True

    def matches_query(self, query: str) -> bool:
        q = (query or "").strip().lower()
        if not q:
            return False
        if q == self.logical_id.lower() or q == self.display_name.lower():
            return True
        return any(q == a.strip().lower() for a in self.aliases if a.strip())


@dataclass
class PeerRoster:
    """App-scoped directory mapping logical peer identities to local Feishu open_ids."""

    local_app_id: str
    chat_id: str
    peers: Dict[str, PeerIdentity] = field(default_factory=dict)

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
            if peer.local_app_id and peer.local_app_id == aid:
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


@dataclass
class RelayState:
    """Mutable per-group relay state and circuit breaker counters."""

    chat_id: str
    owner_activated: bool = False
    relay_enabled: bool = True
    relay_max_turns: int = DEFAULT_RELAY_MAX_TURNS
    relay_turn_count: int = 0
    last_speaker_logical_id: str = ""
    default_peer_logical_id: str = ""

    def __post_init__(self) -> None:
        self.relay_max_turns = max(
            MIN_RELAY_MAX_TURNS,
            min(MAX_RELAY_MAX_TURNS, int(self.relay_max_turns or DEFAULT_RELAY_MAX_TURNS)),
        )
        self.relay_turn_count = max(0, int(self.relay_turn_count or 0))


@dataclass
class InboundMessage:
    """Normalized Feishu group message event consumed by MeshRelayGuard."""

    chat_id: str
    message_id: str
    sender_id: str
    sender_type: str  # "user" | "app" | "bot"
    text: str
    mentioned_self: bool
    has_images: bool = False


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


@dataclass
class OutboundPlan:
    """Dual-mode delivery plan produced after an agent turn finishes."""

    delivery_mode: str  # "text_relay" | "card_report"
    body: str
    target_peer: Optional[PeerIdentity] = None
    marker: ControlMarker = ControlMarker.NONE
    footer_reason: str = ""
