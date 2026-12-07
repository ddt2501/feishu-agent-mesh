"""Project-local .env isolation loader.

Prevents host-global environment variables (e.g. another Feishu bot's FEISHU_APP_SECRET
configured in Windows User Environment) from silently overriding a node's own .env file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, MutableMapping, Optional


def parse_dotenv_lines(content: str) -> Dict[str, str]:
    """Parse standard KEY=VALUE .env content without external dependencies."""
    parsed: Dict[str, str] = {}
    for raw_line in (content or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, raw_val = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        parsed[key] = val
    return parsed


def load_project_env(
    project_root: Path,
    *,
    filename: str = ".env",
    override: bool = True,
    target_env: Optional[MutableMapping[str, str]] = None,
) -> Dict[str, str]:
    """Load an anchored project-local .env file with override=True by default.

    Returns the dictionary of key/value pairs loaded from disk.
    """
    env_file = (project_root.expanduser().resolve() / filename).resolve()
    if not env_file.exists() or not env_file.is_file():
        return {}
    loaded = parse_dotenv_lines(env_file.read_text(encoding="utf-8"))
    dest = os.environ if target_env is None else target_env
    for key, val in loaded.items():
        if override or key not in dest:
            dest[key] = val
    return loaded
