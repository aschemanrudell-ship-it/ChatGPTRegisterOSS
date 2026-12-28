"""Command-line entrypoint for the standalone ChatGPT registration toolkit.

There is no positional subcommand; the mode is selected by flags:

* ``--init-config``       bootstrap config shards from ``config.example.json``
* ``--proxy-list`` / ``--proxy-test`` / ``--proxy-screen`` / ``--proxy-screen-save``
  (``--proxy-auto`` for the one-click screening profile)
* ``--set-password``      batch password set/reset over the email-OTP protocol
* ``--doctor``            offline environment self-check
* (default)               register accounts from a mailbox file. ``--registration-mode
  password`` signs up with email + password; TOTP 2FA is enrolled unless ``--no-2fa``.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
from typing import Any

from .config import (
    CFG,
    ConfigError,
    default_config_dir,
    initialize_config_shards,
    initialize_runtime_config,
)
from .kernel.paths import output_dir, runtime_file
from .observability.diagnostics import install_safe_stdio, safe_print

logger = logging.getLogger(__name__)

#: Environment transport for the proxy flags (the command line wins when set).
_PROXY_ENV = "SMS_TOOL_PROXY"
_PROXY_POOL_ENV = "SMS_TOOL_PROXY_POOL"
_PROXY_TRANSPORT_ROUTES = (
    (_PROXY_ENV, "proxy"),
    (_PROXY_POOL_ENV, "proxy_pool"),
)


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser (kept separate from ``main`` so it is testable)."""
    parser = argparse.ArgumentParser(
        description=(
            "ChatGPT email registration toolkit: mailbox OTP, email+password signup, "
            "TOTP 2FA enrollment, residential/rotating proxy screening and batch password reset."
        ),
    )
    from .cli_parsers import core, password, proxy

    core.register(parser)
    password.register(parser)
    proxy.register(parser)
    return parser


# ---------------------------------------------------------------------------
# proxy routing helpers
# ---------------------------------------------------------------------------


def _registration_proxy_lane(registration_driver: object, cfg: Any) -> str:
    from .registration_drivers.base import normalize_registration_driver

    driver = normalize_registration_driver(registration_driver, cfg)
    return "protocol_registration" if driver == "protocol" else "browser_registration"


def _configured_registration_proxy(registration_driver: object = None, tracker=None) -> str:
    from .proxy.routing import proxy_pool_for

    raw_proxy_cfg: object = CFG.get("proxy")
    proxy_cfg: dict = raw_proxy_cfg if isinstance(raw_proxy_cfg, dict) else {}
    lane = _registration_proxy_lane(registration_driver, CFG)
    lane_keys = (
        ("browser_pool", "browser_registration_pool")
        if lane == "browser_registration"
        else ("protocol_pool", "protocol_registration_pool")
    )
    if CFG.get("registration_proxy") and not any(proxy_cfg.get(key) for key in (*lane_keys, "registration", "pool")):
        return str(CFG["registration_proxy"]).strip()
    values = proxy_pool_for(CFG, lane)
    if values:
        if len(values) > 1:
            from .proxy.health import ProxyHealthTracker

            tracker = tracker or ProxyHealthTracker(CFG)
            return tracker.rank(values)[0]
        return values[0]
    return str(proxy_cfg.get("default") or "").strip()


def _apply_proxy_argument_transport(args: Any) -> None:
    for env_name, attribute in _PROXY_TRANSPORT_ROUTES:
        value = str(os.environ.pop(env_name, "") or "").strip()
        if not value or not hasattr(args, attribute):
            continue
        if str(getattr(args, attribute, "") or "").strip():
            continue
        setattr(args, attribute, value)


def _normalize_proxy_args(args: Any) -> None:
    _apply_proxy_argument_transport(args)
    args.proxy_explicit = bool(args.proxy)
    if not args.proxy:
        args.proxy = ((CFG.get("proxy") or {}).get("default") or "").strip() or None


def _apply_registration_proxy_defaults(args: Any) -> None:
    if bool(getattr(args, "proxy_explicit", False)):
        return
    if str(getattr(args, "proxy_pool", "") or "").strip():
        args.proxy = None
        return
    args.proxy = _configured_registration_proxy(getattr(args, "registration_driver", None)) or None


def _proxy_pool_values(args: Any) -> list[str]:
    from .proxy.routing import proxy_pool_for

    raw = str(getattr(args, "proxy_pool", "") or "").strip()
    values = [item.strip() for item in re.split(r"[\r\n,;]+", raw) if item.strip()]
    primary = str(getattr(args, "proxy", "") or "").strip()
    if bool(getattr(args, "proxy_explicit", False)) and primary:
        values.insert(0, primary)
    if values:
        return list(dict.fromkeys(values))
    values.extend(proxy_pool_for(CFG, _registration_proxy_lane(getattr(args, "registration_driver", None), CFG)))
    if not values:
        fallback = _configured_registration_proxy(getattr(args, "registration_driver", None))
        if fallback:
            values.append(fallback)
    return list(dict.fromkeys(values))


# ---------------------------------------------------------------------------
# registration command context
# ---------------------------------------------------------------------------


def _registration_phone_pool(args: Any):
    from .commands import registration as registration_commands

    return registration_commands.registration_phone_pool(args)


def _check_registered_promotions(
    emails,
    workers=4,
    proxy=None,
    timeout=20,
    proxy_pool=None,
    *,
    emit_batch_events: bool = True,
    skip_preflight: bool = False,
    on_preflight_done=None,
):
    from .commands import registration as registration_commands

    return registration_commands.check_registered_promotions(
        emails,
        workers=workers,
        proxy=proxy,
        timeout=timeout,
        proxy_pool=proxy_pool,
        emit_batch_events=emit_batch_events,
        skip_preflight=skip_preflight,
        on_preflight_done=on_preflight_done,
    )


def _import_registered_accounts(args: Any, emails) -> Any:
    """The standalone CLI does not import a desktop account store; nothing to sync."""
    return {"imported": 0, "emails": list(emails or [])}


def _save_registration_results(
    args: Any,
    results: Any,
    effective_count: int,
    base_dir: str,
    pipeline_started: float,
    mailbox_seconds: float,
    register_seconds: float,
) -> Any:
    from .commands import registration as registration_commands

    return registration_commands.save_registration_results(
        args,
        results,
        effective_count,
        base_dir,
        pipeline_started,
        mailbox_seconds,
        register_seconds,
        _registration_command_context(),
    )


def _registration_command_context():
    from .commands import registration as registration_commands
    from .mailbox.router import load_mailbox_pool
    from .registration.batch_runner import run_batch_impl
    from .registration.orchestrator import _build_session_file, run_email
    from .store import database_path, upsert_account

    return registration_commands.RegistrationCommandContext(
        proxy_pool_values=_proxy_pool_values,
        load_mailbox_pool=load_mailbox_pool,
        run_batch=run_batch_impl,
        run_email=run_email,
        build_session_file=_build_session_file,
        save_results=_save_registration_results,
        check_registered_promotions=_check_registered_promotions,
        import_registered_accounts=_import_registered_accounts,
        registration_phone_pool=_registration_phone_pool,
        upsert_account=upsert_account,
        database_path=database_path,
        runtime_file=lambda name: runtime_file(CFG, name),
        runtime_config=CFG,
    )


# ---------------------------------------------------------------------------
# registration pipeline
# ---------------------------------------------------------------------------


def _emit_registration_error(args: Any, error: str, *, exit_code: int) -> dict:
    from .kernel.sanitizer import sanitize_text

    safe_error = sanitize_text(error)[:500]
    payload = {
        "ok": False,
        "total": 0,
        "success": 0,
        "failed": 1,
        "batch_id": str(getattr(args, "registration_batch_id", "") or ""),
        "error": safe_error,
        "exit_code": int(exit_code),
    }
    safe_print(f"[Error] {safe_error}")
    return payload


def _registration_exit_code(report: Any, *, target_success: int = 0) -> int:
    data: dict = report if isinstance(report, dict) else {}
    if target_success > 0:
        return 0 if data.get("ok") is True else 3
    if data.get("ok") is False:
        return 3
    try:
        failed = int(data.get("failed") or 0)
    except (TypeError, ValueError):
        return 0
    return 3 if failed > 0 else 0


def _resolve_target_success_plan(args: Any, mailboxes: list, effective_count: int) -> tuple[int, int]:
    target = max(0, int(getattr(args, "target_success", 0) or 0))
    if target <= 0:
        return effective_count, 0
    if mailboxes and effective_count < len(mailboxes) and int(getattr(args, "count", 1) or 1) <= target:
        effective_count = len(mailboxes)
    return effective_count, target


def _run_email_registration_batch(
    args: Any,
    mailboxes: list,
    *,
    effective_count: int,
    target_success: int,
    phone_pool: Any,
    base_dir: str,
    pipeline_started: float,
    mailbox_seconds: float,
    register_started: float,
) -> Any:
    from .commands import registration as registration_commands
    from .registration.batch_runner import run_batch_impl
    from .registration.orchestrator import run_email

    proxy_pool = _proxy_pool_values(args)
    ctx_instance = _registration_command_context()
    enroll_2fa = not bool(getattr(args, "no_2fa", False))

    if effective_count > 1:

        def persist_completed_result(_index, result):
            registration_commands.persist_registration_result(
                args,
                result,
                base_dir,
                ctx_instance,
                pipeline_timing=registration_commands.registration_pipeline_timing(
                    pipeline_started, mailbox_seconds, register_started
                ),
            )

        batch_kwargs: dict[str, Any] = {
            "count": effective_count,
            "proxy": args.proxy,
            "proxy_pool": proxy_pool,
            "mailboxes": mailboxes,
            "workers": args.workers,
            "phone_pool": phone_pool,
            "codex_oauth": False,
            "registration_mode": args.registration_mode,
            "registration_driver": getattr(args, "registration_driver", None),
            "browser_headless": getattr(args, "browser_headless", None),
            "enroll_2fa": enroll_2fa,
            "run_email_func": run_email,
            "on_result": persist_completed_result,
        }
        if target_success > 0:
            batch_kwargs["target_success"] = target_success
        reg_batch_id = str(getattr(args, "registration_batch_id", "") or "").strip()
        if reg_batch_id:
            batch_kwargs["batch_id"] = reg_batch_id
        return run_batch_impl(**batch_kwargs)

    mailbox = mailboxes[0] if mailboxes else None
    return run_batch_impl(
        count=1,
        proxy=args.proxy,
        proxy_pool=proxy_pool,
        mailboxes=[mailbox] if mailbox else [],
        workers=1,
        phone_pool=phone_pool,
        codex_oauth=False,
        registration_mode=args.registration_mode,
        registration_driver=getattr(args, "registration_driver", None),
        browser_headless=getattr(args, "browser_headless", None),
        enroll_2fa=enroll_2fa,
        run_email_func=run_email,
    )


def _main_registration_pipeline(args: Any, base_dir: str) -> None:
    from .mailbox.router import load_mailbox_pool
    from .registration.batch_runner import filter_registered_mailboxes

    if not getattr(args, "registration_batch_id", None):
        args.registration_batch_id = f"registration_{time.strftime('%Y%m%d_%H%M%S')}_{os.urandom(3).hex()}"
    pipeline_started = time.time()
    mailbox_started = time.time()
    mailboxes = load_mailbox_pool(args)
    mailbox_seconds = time.time() - mailbox_started

    # Drop already-registered mailboxes before anything counts them.
    loaded_mailboxes = mailboxes
    mailboxes = filter_registered_mailboxes(mailboxes)
    if loaded_mailboxes and not mailboxes:
        _emit_registration_error(
            args,
            "every loaded mailbox already has a registered account; add fresh mailboxes, "
            "or set registration.skip_registered_mailboxes=false to attempt them anyway",
            exit_code=2,
        )
        raise SystemExit(2)
    explicit_mailbox_source = bool(
        getattr(args, "chatai_mailbox_file", None)
        or getattr(args, "mailbox_file", None)
        or getattr(args, "email", None)
        or getattr(args, "email_refresh_token", None)
        or getattr(args, "email_access_token", None)
    )
    if not mailboxes and explicit_mailbox_source:
        _emit_registration_error(
            args,
            "no mailbox account was found from the requested source; "
            "check the selected mailbox row or mailbox file format",
            exit_code=2,
        )
        raise SystemExit(2)
    if not mailboxes:
        _emit_registration_error(
            args,
            "no mailbox account was found; pass --mailbox-file/--chatai-mailbox-file, --email, "
            "or set email_registration.token_file in the config",
            exit_code=2,
        )
        raise SystemExit(2)

    requested_count = max(1, int(args.count or 1))
    effective_count = requested_count
    if mailboxes and requested_count > len(mailboxes):
        effective_count = len(mailboxes)
        safe_print(
            f"[!] Requested {requested_count} account(s), but only {effective_count} mailbox(es) were loaded; "
            "registering loaded mailboxes only."
        )

    phone_pool = _registration_phone_pool(args)
    effective_count, target_success = _resolve_target_success_plan(args, mailboxes, effective_count)
    register_started = time.time()
    results = _run_email_registration_batch(
        args,
        mailboxes,
        effective_count=effective_count,
        target_success=target_success,
        phone_pool=phone_pool,
        base_dir=base_dir,
        pipeline_started=pipeline_started,
        mailbox_seconds=mailbox_seconds,
        register_started=register_started,
    )
    register_seconds = time.time() - register_started
    report = _save_registration_results(
        args,
        results,
        effective_count=effective_count,
        base_dir=base_dir,
        pipeline_started=pipeline_started,
        mailbox_seconds=mailbox_seconds,
        register_seconds=register_seconds,
    )
    exit_code = _registration_exit_code(report, target_success=target_success)
    if exit_code:
        raise SystemExit(exit_code)


def _run_registration_entry(args: Any, base_dir: str) -> None:
    from .commands import registration as registration_commands
    from .registration.cancel import RegistrationCancelled, cancel_scope, registration_cancel_requested

    with cancel_scope():
        try:
            registration_commands.preflight_registration_before_mailbox(args, _registration_command_context())
        except RegistrationCancelled:
            safe_print("[*] 已取消当前批次。")
            return
        except Exception as exc:
            _emit_registration_error(args, str(exc), exit_code=2)
            raise SystemExit(2) from None
        if registration_cancel_requested():
            safe_print("[*] 已取消当前批次。")
            return
        _main_registration_pipeline(args, base_dir)


# ---------------------------------------------------------------------------
# other modes
# ---------------------------------------------------------------------------


def _run_proxy_mode(args: Any) -> None:
    from .commands.proxy_admin import run_proxy_command

    run_proxy_command(args)


def _run_set_password_mode(args: Any) -> None:
    from .accounts.password_set import PasswordSetRequest, load_password_set_accounts, set_password_batch
    from .commands.password_set import run_set_password
    from .desktop.ipc import emit_result

    run_set_password(
        args,
        load_accounts=load_password_set_accounts,
        password_batch=set_password_batch,
        request_type=PasswordSetRequest,
        emit_result=emit_result,
    )


def _doctor_checks(cfg: Any, config_dir: str) -> list[dict[str, Any]]:
    import importlib

    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "", warn: bool = False) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "warn": bool(warn)})

    add("python", sys.version_info >= (3, 12), sys.version.split()[0])
    add("config_dir", os.path.isdir(config_dir), config_dir)
    proxy_cfg = cfg.get("proxy") if isinstance(cfg, dict) else {}
    pool = (proxy_cfg or {}).get("pool") if isinstance(proxy_cfg, dict) else None
    # An empty pool is the normal first-run state; a full pool is not a
    # prerequisite for importing one, so this stays an advisory check.
    add(
        "proxy.pool",
        bool(pool),
        f"{len(pool) if isinstance(pool, list) else 0} entries (add proxies with --proxy-screen-save)",
        warn=True,
    )
    for mod in ("curl_cffi", "requests", "pyotp", "psutil", "cryptography"):
        try:
            importlib.import_module(mod)
            add(mod, True, "importable")
        except Exception as exc:  # noqa: BLE001
            add(mod, False, type(exc).__name__)
    # Browser drivers are optional: the default protocol driver never imports it.
    try:
        importlib.import_module("playwright")
        add("playwright", True, "importable (optional, browser drivers only)", warn=True)
    except Exception as exc:  # noqa: BLE001
        add("playwright", False, f"{type(exc).__name__} (optional, browser drivers only)", warn=True)
    return checks


def _run_doctor(args: Any) -> int:
    config_dir = str(default_config_dir())
    checks = _doctor_checks(CFG, config_dir)
    failed = sum(1 for c in checks if not c["ok"] and not c.get("warn"))
    report = {"ok": failed == 0, "failed": failed, "config_dir": config_dir, "checks": checks}
    if getattr(args, "json_output", False):
        import json

        safe_print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            marker = "ok" if c["ok"] else ("--" if c.get("warn") else "!!")
            safe_print(f"[{marker}] {c['name']:<14} {c['detail']}")
        safe_print(f"\n{failed} check(s) failed" if failed else "\nall checks passed")
    return failed


def _init_config_command() -> int:
    try:
        results = initialize_config_shards()
    except ConfigError as error:
        safe_print(f"--init-config: {error}", file=sys.stderr)
        return 2
    config_dir = default_config_dir()
    for filename, status in results:
        safe_print(f"{status:8s} {config_dir / filename}")
    if all(status == "skipped" for _, status in results):
        safe_print("nothing to do: every config shard already exists")
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.init_config:
        raise SystemExit(_init_config_command())

    try:
        initialize_runtime_config()
    except ConfigError as error:
        safe_print(f"[Error] configuration: {error}", file=sys.stderr)
        safe_print("Run `--init-config` first, then edit the files under the config directory.", file=sys.stderr)
        raise SystemExit(2) from None
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    install_safe_stdio()

    if args.doctor:
        raise SystemExit(_run_doctor(args))

    _normalize_proxy_args(args)

    if args.proxy_list or args.proxy_test or args.proxy_screen or args.proxy_screen_save:
        _run_proxy_mode(args)
        return 0
    if getattr(args, "set_password", False):
        _run_set_password_mode(args)
        return 0

    base_dir = args.output_dir or str(output_dir(CFG))
    _apply_registration_proxy_defaults(args)
    _run_registration_entry(args, base_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
