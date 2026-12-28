"""proxy.pool persistence and the one-click screen+save contract."""

from __future__ import annotations

import json
from pathlib import Path

from sms_tool.geo.resolver import ProxyGeo
from sms_tool.proxy.admin import screen_and_save, screen_and_save_auto
from sms_tool.proxy.pool_config import write_pool

ROTATING_A = "http://user:pass@rot.example.net:3000"
ROTATING_B = "http://user:pass@rot.example.net:3001"
STICKY = "http://user:pass@sticky.example.net:8080"


def _read_proxy_shard(config_dir: Path) -> dict:
    return json.loads((config_dir / "proxy.json").read_text(encoding="utf-8"))


def _seed(config_dir: Path, payload: dict) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "proxy.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_write_pool_sets_sticky_allocation_by_default(tmp_path: Path) -> None:
    _seed(tmp_path, {"proxy": {"pool": [], "lanes": {"protocol_registration": ["keep-me"]}}})
    result = write_pool([STICKY, STICKY], config_dir=tmp_path)
    assert result["written"] is True
    assert result["pool"] == 1  # deduplicated
    assert result["one_account_one_ip"] is True
    shard = _read_proxy_shard(tmp_path)
    assert shard["proxy"]["one_account_one_ip"] is True
    # Unrelated keys are carried over verbatim: this is a pool import, not a rewrite.
    assert shard["proxy"]["lanes"]["protocol_registration"] == ["keep-me"]


def test_write_pool_clears_sticky_switch_when_explicitly_false(tmp_path: Path) -> None:
    _seed(tmp_path, {"proxy": {"pool": [STICKY], "one_account_one_ip": True}})
    result = write_pool([ROTATING_A], config_dir=tmp_path, one_account_one_ip=False)
    assert result["one_account_one_ip"] is False
    assert _read_proxy_shard(tmp_path)["proxy"]["one_account_one_ip"] is False


def test_write_pool_leaves_switch_untouched_with_none(tmp_path: Path) -> None:
    _seed(tmp_path, {"proxy": {"pool": [STICKY], "one_account_one_ip": True}})
    result = write_pool([ROTATING_A], config_dir=tmp_path, one_account_one_ip=None)
    assert result["one_account_one_ip"] is True
    assert _read_proxy_shard(tmp_path)["proxy"]["one_account_one_ip"] is True


def test_empty_result_never_erases_a_populated_pool(tmp_path: Path) -> None:
    _seed(tmp_path, {"proxy": {"pool": [STICKY]}})
    result = write_pool([], config_dir=tmp_path)
    assert result["written"] is False
    assert result["skipped"] == "no_eligible"
    assert result["pool"] == 1
    assert _read_proxy_shard(tmp_path)["proxy"]["pool"] == [STICKY]


def _rotating_probe(_proxy: str, **_kwargs) -> ProxyGeo:
    _rotating_probe.counter = getattr(_rotating_probe, "counter", 0) + 1
    return ProxyGeo(
        ip=f"203.0.113.{_rotating_probe.counter}",
        country="IN",
        org="Some Residential ISP",
        asn="AS64500",
        isp="Some ISP",
        intel_sources=2,
    )


def _sticky_probe(_proxy: str, **_kwargs) -> ProxyGeo:
    return ProxyGeo(
        ip="198.51.100.7",
        country="IN",
        org="Some Residential ISP",
        asn="AS64501",
        isp="Some ISP",
        intel_sources=2,
    )


def test_screen_and_save_marks_rotating_pool_as_shared(tmp_path: Path) -> None:
    payload = screen_and_save([ROTATING_A], probe=_rotating_probe, config_dir=str(tmp_path))
    saved = payload["saved"]
    assert payload["counts"]["eligible"] == 1
    assert saved["rotating"] is True
    assert saved["mode"] == "rotating"
    assert saved["one_account_one_ip"] is False
    assert _read_proxy_shard(tmp_path)["proxy"]["pool"] == [ROTATING_A]


def test_screen_and_save_marks_sticky_pool_as_one_ip_per_account(tmp_path: Path) -> None:
    payload = screen_and_save([STICKY], probe=_sticky_probe, config_dir=str(tmp_path))
    saved = payload["saved"]
    assert payload["counts"]["eligible"] == 1
    assert saved["rotating"] is False
    assert saved["mode"] == "sticky"
    assert saved["one_account_one_ip"] is True


def test_screen_and_save_auto_uses_house_profile(tmp_path: Path) -> None:
    payload = screen_and_save_auto([ROTATING_A], probe=_rotating_probe, config_dir=str(tmp_path))
    assert payload["ok"] is True
    assert payload["quality_min"] == 70
    assert payload["saved"]["written"] is True
