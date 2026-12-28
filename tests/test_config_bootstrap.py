"""Configuration bootstrap: the bundled example validates and splits into shards."""

from __future__ import annotations

import json
from pathlib import Path

from sms_tool.config.loader import (
    SHARD_FILES,
    example_config_candidates,
    initialize_config_shards,
    load_merged_config,
)
from sms_tool.config.schema import validate_config


def _example(oss_root: Path) -> dict:
    return json.loads((oss_root / "config.example.json").read_text(encoding="utf-8-sig"))


def test_example_config_is_present_and_validates(oss_root: Path) -> None:
    config = _example(oss_root)
    validate_config(config)
    assert config["proxy"]["one_account_one_ip"] is False
    assert config["email_registration"]["sentinel_backend"] == "python"


def test_example_config_has_no_private_payment_sections(oss_root: Path) -> None:
    config = _example(oss_root)
    for removed in ("paypal", "paypal_nocard", "upi", "protocol_payments", "payment_qualification"):
        assert removed not in config
    assert config["codex_oauth"] == {"allow_passwordless_takeover": False}


def test_initialize_config_shards_writes_three_shards_once(tmp_path: Path, oss_root: Path) -> None:
    first = initialize_config_shards(tmp_path, source=oss_root / "config.example.json")
    assert [name for name, _ in first] == list(SHARD_FILES.values())
    assert all(state == "written" for _, state in first)
    for filename in SHARD_FILES.values():
        assert (tmp_path / filename).is_file()

    second = initialize_config_shards(tmp_path, source=oss_root / "config.example.json")
    assert all(state == "skipped" for _, state in second)


def test_initialize_config_shards_keeps_existing_pool(tmp_path: Path, oss_root: Path) -> None:
    initialize_config_shards(tmp_path, source=oss_root / "config.example.json")
    proxy_path = tmp_path / "proxy.json"
    proxy = json.loads(proxy_path.read_text(encoding="utf-8"))
    proxy["proxy"]["pool"] = ["http://u:p@127.0.0.1:8080"]
    proxy_path.write_text(json.dumps(proxy), encoding="utf-8")

    initialize_config_shards(tmp_path, source=oss_root / "config.example.json")
    kept = json.loads(proxy_path.read_text(encoding="utf-8"))
    assert kept["proxy"]["pool"] == ["http://u:p@127.0.0.1:8080"]


def test_merged_config_reads_shards(tmp_path: Path, oss_root: Path, monkeypatch) -> None:
    initialize_config_shards(tmp_path, source=oss_root / "config.example.json")
    # ``config._state.config_dir`` resolves the directory once at import time, so
    # an env var set after import would not be observed; point the loader's
    # module-level seam at the scratch directory instead.
    monkeypatch.setattr("sms_tool.config.loader._config_dir", lambda: tmp_path)
    monkeypatch.setattr("sms_tool.config.loader._resolve_config_dir", lambda: tmp_path)
    monkeypatch.setattr("sms_tool.config.loader.migrate_legacy_root_files_if_default", lambda: [])
    merged = load_merged_config()
    validate_config(merged)
    assert merged["chatgpt"]["auth_base_url"]
    assert "pool" in merged["proxy"]


def test_example_candidates_point_at_repo_root(oss_root: Path) -> None:
    candidates = example_config_candidates(oss_root)
    assert oss_root / "config.example.json" in candidates
    assert all(isinstance(path, Path) for path in candidates)
