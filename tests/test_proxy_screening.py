"""Screening verdict logic: rotation contract, sticky contract and quality score."""

from __future__ import annotations

from sms_tool.geo.resolver import ProxyGeo
from sms_tool.proxy.screening import (
    NETWORK_DATACENTER,
    NETWORK_MOBILE,
    NETWORK_RESIDENTIAL,
    NETWORK_UNKNOWN,
    REASON_ASN_CHANGED,
    REASON_COUNTRY_MISMATCH,
    REASON_DATACENTER,
    REASON_INTEL_INSUFFICIENT,
    REASON_INTEL_UNKNOWN,
    REASON_NOT_ROTATING,
    REASON_OK,
    REASON_PROXY_DETECTED,
    REASON_PROXY_FAILED,
    REASON_UNSTABLE_EXIT,
    ScreeningPass,
    evaluate_rotation,
    evaluate_sample,
    score_rotation_quality,
    screen_proxy,
)


def _pass(ip: str, *, country: str = "IN", asn: str = "AS135817", network_type: str = NETWORK_RESIDENTIAL,
          ok: bool = True, sources: int = 2, **extra) -> ScreeningPass:
    return ScreeningPass(
        ok=ok,
        ip=ip,
        country=country,
        asn=asn,
        org="Some ISP",
        isp="Some ISP",
        network_type=network_type,
        intel_sources=sources,
        **extra,
    )


# ── sticky dual-pass contract ─────────────────────────────────────────────────


def test_sticky_same_ip_is_eligible() -> None:
    first = _pass("203.0.113.10")
    second = _pass("203.0.113.10")
    eligible, code, _ = evaluate_sample(first, second, "IN")
    assert (eligible, code) == (True, REASON_OK)


def test_sticky_different_ip_is_unstable() -> None:
    eligible, code, _ = evaluate_sample(_pass("203.0.113.10"), _pass("203.0.113.11"), "IN")
    assert (eligible, code) == (False, REASON_UNSTABLE_EXIT)


def test_sticky_country_mismatch() -> None:
    eligible, code, _ = evaluate_sample(_pass("203.0.113.10", country="US"), _pass("203.0.113.10", country="US"), "IN")
    assert (eligible, code) == (False, REASON_COUNTRY_MISMATCH)


def test_sticky_asn_changed() -> None:
    eligible, code, _ = evaluate_sample(_pass("203.0.113.10", asn="AS1"), _pass("203.0.113.10", asn="AS2"), "IN")
    assert (eligible, code) == (False, REASON_ASN_CHANGED)


def test_sticky_privacy_flag_and_datacenter() -> None:
    flagged = _pass("203.0.113.10", is_vpn=True)
    assert evaluate_sample(flagged, _pass("203.0.113.10"), "IN")[:2] == (False, REASON_PROXY_DETECTED)
    dc = _pass("203.0.113.10", network_type=NETWORK_DATACENTER)
    assert evaluate_sample(dc, dc, "IN")[:2] == (False, REASON_DATACENTER)
    unknown = _pass("203.0.113.10", network_type=NETWORK_UNKNOWN)
    assert evaluate_sample(unknown, unknown, "IN")[:2] == (False, REASON_INTEL_UNKNOWN)


def test_sticky_quality_floor() -> None:
    low = _pass("203.0.113.10", sources=1, intel_conflict=True)
    eligible, code, _ = evaluate_sample(low, low, "IN", quality_min=95)
    assert (eligible, code) == (False, REASON_INTEL_INSUFFICIENT)


def test_failed_probe_is_proxy_failed() -> None:
    eligible, code, _ = evaluate_sample(_pass("", ok=False), _pass("203.0.113.10"), "IN")
    assert (eligible, code) == (False, REASON_PROXY_FAILED)


# ── rotating contract ─────────────────────────────────────────────────────────


def test_rotation_all_distinct_residential_passes() -> None:
    passes = [_pass(f"203.0.113.{i}") for i in (1, 2, 3)]
    eligible, code, reason = evaluate_rotation(passes, "IN")
    assert (eligible, code) == (True, REASON_OK)
    assert "3 次探测 3 个不同" in reason


def test_rotation_sticky_ip_rejected_as_not_rotating() -> None:
    passes = [_pass("203.0.113.1") for _ in range(3)]
    assert evaluate_rotation(passes, "IN")[:2] == (False, REASON_NOT_ROTATING)


def test_rotation_repeated_ip_is_unstable() -> None:
    passes = [_pass("203.0.113.1"), _pass("203.0.113.2"), _pass("203.0.113.1")]
    assert evaluate_rotation(passes, "IN")[:2] == (False, REASON_UNSTABLE_EXIT)


def test_rotation_country_and_flag_and_datacenter() -> None:
    mixed = [_pass("203.0.113.1", country="US"), _pass("203.0.113.2", country="US")]
    assert evaluate_rotation(mixed, "IN")[:2] == (False, REASON_COUNTRY_MISMATCH)
    flagged = [_pass("203.0.113.1", is_proxy=True), _pass("203.0.113.2")]
    assert evaluate_rotation(flagged, "IN")[:2] == (False, REASON_PROXY_DETECTED)
    dc = [_pass("203.0.113.1", network_type=NETWORK_DATACENTER), _pass("203.0.113.2")]
    assert evaluate_rotation(dc, "IN")[:2] == (False, REASON_DATACENTER)


def test_rotation_mobile_exits_are_accepted() -> None:
    passes = [_pass(f"203.0.113.{i}", network_type=NETWORK_MOBILE) for i in (1, 2, 3)]
    assert evaluate_rotation(passes, "IN")[:2] == (True, REASON_OK)


def test_rotation_tolerates_one_failed_probe() -> None:
    passes = [_pass("203.0.113.1"), _pass("", ok=False), _pass("203.0.113.2"), _pass("203.0.113.3")]
    assert evaluate_rotation(passes, "IN")[:2] == (True, REASON_OK)


def test_rotation_quality_score_bounds() -> None:
    assert score_rotation_quality([_pass("203.0.113.1")]) == 0
    good = score_rotation_quality([_pass(f"203.0.113.{i}") for i in (1, 2, 3)])
    assert good >= 90
    weak = score_rotation_quality([_pass("203.0.113.1", sources=1), _pass("203.0.113.2", sources=1)])
    assert 0 <= weak < good
    flagged = score_rotation_quality([_pass("203.0.113.1", is_hosting=True), _pass("203.0.113.2")])
    assert flagged == 0


# ── screen_proxy with a fake probe ────────────────────────────────────────────


def _geo(ip: str, *, country: str = "IN", org: str = "Some ISP", **extra) -> ProxyGeo:
    return ProxyGeo(ip=ip, country=country, timezone="Asia/Kolkata", org=org, isp=org, asn="AS135817",
                    network_type="residential", source="probe", intel_sources=2, **extra)


def test_screen_proxy_auto_detects_rotating_gateway() -> None:
    seen = {"n": 0}

    def fake_probe(proxy, *, timeout=6.0, endpoints=None, need_timezone=True):
        seen["n"] += 1
        return _geo(f"203.0.113.{seen['n']}")

    sample = screen_proxy("http://u:p@127.0.0.1:8080", country="IN", probe=fake_probe, rotating="auto")
    assert sample.eligible is True
    assert sample.rotating is True
    assert seen["n"] >= 3


def test_screen_proxy_sticky_exit_is_eligible() -> None:
    def fake_probe(proxy, *, timeout=6.0, endpoints=None, need_timezone=True):
        return _geo("203.0.113.7")

    sample = screen_proxy("http://u:p@127.0.0.1:8080", country="IN", probe=fake_probe, rotating="auto")
    assert sample.eligible is True
    assert sample.rotating is False


def test_screen_proxy_failure_is_reported_not_raised() -> None:
    def broken_probe(proxy, **kwargs):
        raise RuntimeError("connection refused")

    sample = screen_proxy("http://u:p@127.0.0.1:8080", country="IN", probe=broken_probe)
    assert sample.eligible is False
    assert sample.reason_code == REASON_PROXY_FAILED
