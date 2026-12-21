"""Load Alpaca Pro credentials from the environment. Secrets are never logged."""
from __future__ import annotations

import os
from typing import Optional

from ..errors import ConfigError

# Preferred names for this viewer, then Alpaca's official APCA_* names.
_KEY_NAMES = ("ALPACA_PRO_API_KEY_ID", "APCA_API_KEY_ID", "ALPACA_API_KEY_ID")
_SECRET_NAMES = ("ALPACA_PRO_API_SECRET_KEY", "APCA_API_SECRET_KEY", "ALPACA_API_SECRET_KEY")


def _first_env(names: tuple[str, ...]) -> Optional[str]:
    for name in names:
        value = os.environ.get(name)
        if value and value.strip() and not value.strip().startswith("your_"):
            return value.strip()
    return None


def has_footprint_credentials() -> bool:
    return bool(_first_env(_KEY_NAMES) and _first_env(_SECRET_NAMES))


def footprint_credentials() -> tuple[str, str]:
    """Return (key_id, secret). Raises ConfigError if either is missing."""
    key = _first_env(_KEY_NAMES)
    secret = _first_env(_SECRET_NAMES)
    if not key or not secret:
        raise ConfigError(
            "Set ALPACA_PRO_API_KEY_ID and ALPACA_PRO_API_SECRET_KEY "
            "(or APCA_API_KEY_ID / APCA_API_SECRET_KEY) in the environment"
        )
    return key, secret


def credential_source() -> Optional[str]:
    """Name of the env var pair in use, for status display. Never returns the secret."""
    if os.environ.get("ALPACA_PRO_API_KEY_ID") and os.environ.get("ALPACA_PRO_API_SECRET_KEY"):
        return "ALPACA_PRO_API_KEY_ID"
    if os.environ.get("APCA_API_KEY_ID") and os.environ.get("APCA_API_SECRET_KEY"):
        return "APCA_API_KEY_ID"
    if os.environ.get("ALPACA_API_KEY_ID") and os.environ.get("ALPACA_API_SECRET_KEY"):
        return "ALPACA_API_KEY_ID"
    return None
