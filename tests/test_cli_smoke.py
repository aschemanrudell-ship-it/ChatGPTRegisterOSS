"""CLI smoke tests: help, offline doctor and config bootstrap through the real entrypoint."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _run(oss_root: Path, *args: str, config_dir: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if config_dir is not None:
        env["GPT_REGISTER_CONFIG_DIR"] = str(config_dir)
    return subprocess.run(
        [sys.executable, str(oss_root / "chatgpt_phone_reg.py"), *args],
        cwd=oss_root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def test_help_lists_core_flags(oss_root: Path) -> None:
    proc = _run(oss_root, "--help")
    assert proc.returncode == 0, proc.stderr[-2000:]
    for flag in ("--registration-mode", "--proxy-auto", "--set-password", "--mailbox-file", "--no-2fa", "--doctor"):
        assert flag in proc.stdout


def test_init_config_then_doctor_in_scratch_dir(oss_root: Path, tmp_path: Path) -> None:
    init = _run(oss_root, "--init-config", config_dir=tmp_path)
    assert init.returncode == 0, init.stderr[-2000:]
    for shard in ("proxy.json", "runtime.json", "payment.json"):
        assert (tmp_path / shard).is_file()

    doctor = _run(oss_root, "--doctor", "--json", config_dir=tmp_path)
    assert doctor.returncode == 0, doctor.stdout[-2000:] + doctor.stderr[-2000:]
    payload = json.loads(doctor.stdout[doctor.stdout.index("{"):])
    checks = {item["name"]: item for item in payload["checks"]}
    assert checks["python"]["ok"] is True
    assert checks["curl_cffi"]["ok"] is True
    assert checks["pyotp"]["ok"] is True
    # No proxies configured yet is a warning, never a hard failure.
    assert checks["proxy.pool"]["warn"] is True
