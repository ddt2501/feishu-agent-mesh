"""Feishu Agent Mesh — zero-dependency Python protocol reference core."""

from .env_isolation import load_project_env, parse_dotenv_lines
from .guard import MeshRelayGuard
from .models import (
    ControlMarker,
    InboundDecision,
    InboundMessage,
    OutboundPlan,
    PeerIdentity,
    PeerRoster,
    RelayPolicy,
    RelayState,
)
from .protocol import (
    clean_mention_text,
    extract_card_ast_text,
    format_text_relay_message,
    parse_control_markers,
)

__all__ = [
    "ControlMarker",
    "InboundDecision",
    "InboundMessage",
    "MeshRelayGuard",
    "OutboundPlan",
    "PeerIdentity",
    "PeerRoster",
    "RelayPolicy",
    "RelayState",
    "clean_mention_text",
    "extract_card_ast_text",
    "format_text_relay_message",
    "load_project_env",
    "parse_control_markers",
    "parse_dotenv_lines",
]
