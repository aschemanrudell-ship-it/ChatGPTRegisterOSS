"""Per-account egress policy shared by registration transport and pool selection."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_TRUE = {"1", "true", "yes", "on"}


def one_account_one_ip_enabled(config: Any = None) -> bool:
    """Return whether the batch must pin each account to its audited proxy entry.

    Enabled by ``proxy.one_account_one_ip`` in the merged proxy shard. The mode is
    deliberately fail-closed in the batch runner: no SID refresh, no dynamic pool
    generation, no cursor rotation, and never more accounts than pool entries.
    """
    if config is None:
        try:
            from ..config import CFG

            config = CFG
        except Exception:
            return False
    try:
        proxy_cfg = config.get("proxy") if callable(getattr(config, "get", None)) else None
        if not isinstance(proxy_cfg, Mapping):
            proxy_cfg = config.get("proxy") if isinstance(config, Mapping) else None
        if not isinstance(proxy_cfg, Mapping):
            return False
        value = proxy_cfg.get("one_account_one_ip", False)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    if isinstance(value, str):
        return value.strip().lower() in _TRUE
    return value is True or (isinstance(value, int) and not isinstance(value, bool) and value == 1)
