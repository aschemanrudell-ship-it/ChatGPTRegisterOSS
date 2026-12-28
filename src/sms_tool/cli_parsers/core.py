"""Core registration flags for ``sms_tool.cli.build_parser``."""

import argparse

from ..registration_drivers.base import driver_choices
from ..phone.sms_providers import available_provider_keys


def _register_batch_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--count", type=int, default=1, help="Number of mailboxes to register (default: 1)")
    parser.add_argument(
        "--target-success",
        type=int,
        default=0,
        help="Stop batch registration once N accounts succeed (unconsumed mailboxes stay untouched)",
    )
    parser.add_argument(
        "--workers", type=int, default=4, help="Concurrent workers for batch registration and account operations"
    )


def _register_mailbox_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mailbox-file",
        default=None,
        help="Unified mailbox file: Graph, Gmail, ReMail, CFWorker, or iCloud receive URL (one per line)",
    )
    parser.add_argument(
        "--chatai-mailbox-file", default=None, help="Legacy mixed mailbox file: Chatai plus unified mailbox formats"
    )


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--init-config",
        action="store_true",
        help="Create config shards from config.example.json (existing shards are never overwritten), then exit",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Offline environment self-check (python/config/optional deps), then exit",
    )
    parser.add_argument("--json", dest="json_output", action="store_true", help="Machine-readable JSON output")
    parser.add_argument("--proxy", default=None, help="Single proxy URL, e.g. http://user:pass@host:port")
    parser.add_argument(
        "--proxy-pool", default="", help="Ordered registration proxy fallbacks, one per line or comma separated"
    )
    _register_batch_flags(parser)
    parser.add_argument("--password", default=None, help="Use a specific password (with --registration-mode password)")
    parser.add_argument("--email", default=None, help="Mailbox email address")
    parser.add_argument("--email-password", default=None, help="Mailbox password")
    parser.add_argument("--email-refresh-token", default=None, help="Mailbox refresh token")
    parser.add_argument("--email-access-token", default=None, help="Mailbox access token")
    _register_mailbox_flags(parser)
    parser.add_argument(
        "--registration-mode",
        choices=["passwordless", "password", "har", "legacy"],
        default=None,
        help="Auth mode: passwordless (default), password (email+password signup), har, or legacy",
    )
    parser.add_argument(
        "--registration-driver", choices=driver_choices(), default=None, help="Registration driver (default: protocol)"
    )
    parser.add_argument(
        "--browser-headless",
        dest="browser_headless",
        action="store_true",
        default=None,
        help="Run Playwright registration headless",
    )
    parser.add_argument(
        "--browser-visible",
        dest="browser_headless",
        action="store_false",
        help="Run Playwright registration with a visible browser",
    )
    parser.add_argument(
        "--registration-batch-id",
        default=None,
        help="Stable registration cohort ID stored with active accounts and audit rows",
    )
    parser.add_argument("--output-dir", default=None, help="Directory for saved session files")
    parser.add_argument(
        "--registration-at-only",
        action="store_true",
        default=True,
        help="Compatibility flag; protocol registration is AT-only by default",
    )
    parser.add_argument("--no-2fa", action="store_true", help="Skip TOTP 2FA enrollment after a successful registration")
    parser.add_argument(
        "--phone-reuse", action="store_true", help="Enable phone number reuse: one phone verifies up to N accounts"
    )
    parser.add_argument(
        "--no-phone-reuse", action="store_true", help="Disable phone verification even when a phone pool is configured"
    )
    parser.add_argument(
        "--phone-source", default=None, choices=available_provider_keys(), help="Override the SMS provider"
    )
    parser.add_argument(
        "--max-reuse-count", type=int, default=0, help="Max times a phone can be reused (0=config default or 1)"
    )
    parser.add_argument(
        "--phone-send-cooldown", type=int, default=None, help="Seconds to wait before reusing the same phone"
    )
