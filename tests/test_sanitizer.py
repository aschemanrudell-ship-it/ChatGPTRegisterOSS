"""Sanitizer: credentials and account references never reach logs or payloads."""

from __future__ import annotations

from sms_tool.kernel.sanitizer import (
    account_reference,
    describe_exception,
    mask_account,
    sanitize,
    sanitize_command_args,
    sanitize_log_text,
    sanitize_text,
)


def test_email_is_masked_in_log_text() -> None:
    out = sanitize_log_text("login failed for sample.user@example.com (proxy down)")
    assert "sample.user@example.com" not in out
    assert "***@example.com" in out
    assert "proxy down" in out


def test_email_is_left_alone_in_generic_text() -> None:
    # sanitize_text is the credential filter; only log text masks account emails.
    assert sanitize_text("contact sample.user@example.com") == "contact sample.user@example.com"


def test_secret_keys_are_redacted_in_structured_payloads() -> None:
    payload = {
        "email": "someone@example.com",
        "access_token": "tok_should_not_leak",
        "password": "hunter2-should-not-leak",
        "totp_secret": "JBSWY3DPEHPK3PXP",
        "nested": {"cookie_header": "session=abc", "status": "ok"},
        "count": 3,
    }
    cleaned = sanitize(payload)
    blob = repr(cleaned)
    for secret in ("tok_should_not_leak", "hunter2-should-not-leak", "JBSWY3DPEHPK3PXP", "session=abc"):
        assert secret not in blob
    assert cleaned["count"] == 3
    assert cleaned["nested"]["status"] == "ok"


def test_proxy_credentials_are_redacted_in_log_text() -> None:
    line = "connecting via http://alice:s3cret@proxy.example.net:8080 now"
    out = sanitize_log_text(line)
    assert "alice" not in out and "s3cret" not in out
    assert "proxy.example.net:8080" in out


def test_command_args_drop_secret_values() -> None:
    cleaned = sanitize_command_args(["chatgpt_phone_reg.py", "--password", "topsecret", "--count", "2"])
    assert "topsecret" not in cleaned
    assert "2" in cleaned


def test_account_helpers_do_not_echo_full_address() -> None:
    assert "longlocalpart@example.com" not in account_reference("longlocalpart@example.com")
    assert "longlocalpart@example.com" not in mask_account("longlocalpart@example.com")


def test_describe_exception_hides_secret_bearing_message() -> None:
    described = describe_exception(RuntimeError("auth failed: Bearer abc.def.ghi at http://u:p@host:1"))
    assert "abc.def.ghi" not in described
    assert "u:p" not in described
    assert described.startswith("RuntimeError: ")
    assert "[REDACTED]@host:1" in described
