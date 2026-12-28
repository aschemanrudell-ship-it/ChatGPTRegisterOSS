"""Persist an operator-screened pool into the live ``proxy`` shard.

The desktop's proxy-pool window screens a pasted list and then has to *keep*
the result: the screening report is a diagnostic, while registration reads
``proxy.pool`` from the merged config. Before this module the only bridge was a
separate script that rewrote the shard by hand, so the one-click flow had a gap
between "these exits are residential" and "the batch will actually use them".

Two rules make the write safe:

* Only ``proxy.pool`` and ``proxy.one_account_one_ip`` change. Every other key
  in ``proxy.json`` (lanes, protocol/browser pools, timeouts) is carried over
  verbatim -- this is a pool import, not a configuration rewrite.
* An empty result never overwrites a populated pool. A screening run that
  rejects everything is far more likely to be a bad network day than an
  instruction to erase the operator's exits, so the caller must opt in with
  ``allow_empty``.

``one_account_one_ip`` is what turns the saved list into per-account
allocation: :mod:`sms_tool.proxy.stickiness` makes the batch runner fail closed
on it, and the runner then hands out one pool entry per account instead of
rotating a shared cursor. A rotating-gateway import therefore has to *clear*
the switch explicitly (``False``); leaving the previous ``True`` in place would
make the batch treat the gateway list as a pinned one-exit-per-account pool.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .routing import parse_lane_proxy_pool

PROXY_SHARD = "proxy.json"


def config_path(config_dir: str | Path | None = None) -> Path:
    """Return the ``proxy.json`` path, honouring ``GPT_REGISTER_CONFIG_DIR``."""
    if config_dir:
        return Path(config_dir) / PROXY_SHARD
    from ..kernel.paths import config_dir as default_config_dir

    return Path(default_config_dir()) / PROXY_SHARD


def _read_config(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_config(path: Path, data: Mapping[str, Any]) -> None:
    """Atomic write with a best-effort ``.bak`` of the previous shard."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        except OSError:
            # A locked backup must not fail an otherwise valid import.
            pass
    payload = json.dumps(dict(data), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    handle, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".proxy.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def write_pool(
    entries: Iterable[str],
    *,
    config_dir: str | Path | None = None,
    one_account_one_ip: bool | None = True,
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Replace ``proxy.pool`` with ``entries`` and set the allocation switch.

    ``one_account_one_ip=True`` pins one entry per account (sticky pools),
    ``False`` explicitly enables shared rotation (rotating gateways), and
    ``None`` leaves the existing switch untouched.

    Returns a credential-free summary for the desktop payload: the shard path,
    the number of entries kept, the previous pool size, and whether the file
    was actually written.
    """
    normalized = list(dict.fromkeys(parse_lane_proxy_pool(entries)))
    path = config_path(config_dir)
    data = _read_config(path)
    proxy = data.get("proxy")
    proxy = dict(proxy) if isinstance(proxy, Mapping) else {}
    previous = len(parse_lane_proxy_pool(proxy.get("pool")))

    if not normalized and not allow_empty:
        return {
            "path": str(path),
            "pool": previous,
            "imported": 0,
            "previous": previous,
            "written": False,
            "skipped": "no_eligible",
            "one_account_one_ip": bool(proxy.get("one_account_one_ip")),
        }

    proxy["pool"] = normalized
    if one_account_one_ip is not None:
        # Explicit in both directions: a rotating import must clear a previous
        # sticky pool's ``True`` instead of inheriting it.
        proxy["one_account_one_ip"] = bool(one_account_one_ip)
    data["proxy"] = proxy
    _write_config(path, data)
    return {
        "path": str(path),
        "pool": len(normalized),
        "imported": len(normalized),
        "previous": previous,
        "written": True,
        "skipped": "",
        "one_account_one_ip": bool(proxy.get("one_account_one_ip")),
    }


__all__ = ["PROXY_SHARD", "config_path", "write_pool"]
