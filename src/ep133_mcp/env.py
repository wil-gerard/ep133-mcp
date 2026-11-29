"""Local credentials for optional services, without ever reporting their values.

The server reads FREESOUND_API_KEY from its environment, which is where an MCP
client's `env` block puts it. As a fallback it reads a `.env` file in the
working directory or the checkout root, in either of two shapes:

- dotenv lines, `KEY=value` (quotes and `export ` stripped, `#` comments ignored);
- an MCP client config, `{"mcpServers": {"<name>": {"env": {...}}}}`, so a
  snippet copied out of .mcp.json works as is.

Values already in the environment win; nothing is written back.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

CHECKOUT_ROOT = Path(__file__).resolve().parents[2]


def parse_env(text: str) -> dict[str, str]:
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            config = json.loads(stripped)
        except ValueError:
            return {}
        found: dict[str, str] = {}
        servers = config.get("mcpServers") if isinstance(config, dict) else None
        for server in (servers or {}).values():
            env = server.get("env") if isinstance(server, dict) else None
            for key, value in (env or {}).items():
                if isinstance(key, str) and isinstance(value, str):
                    found.setdefault(key, value)
        return found
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            found.setdefault(key, value)
    return found


def load_env(paths: list[Path] | None = None) -> list[str]:
    """Fill os.environ from the first readable .env files; returns the key names set (never values)."""
    candidates = paths if paths is not None else [Path.cwd() / ".env", CHECKOUT_ROOT / ".env"]
    loaded: list[str] = []
    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
            if resolved in seen or not resolved.is_file():
                continue
            seen.add(resolved)
            values = parse_env(resolved.read_text())
        except OSError as e:
            log.warning("could not read %s: %s", path, e)
            continue
        for key, value in values.items():
            if key not in os.environ:
                os.environ[key] = value
                loaded.append(key)
    return loaded
