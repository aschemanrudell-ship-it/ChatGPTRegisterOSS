"""Proxy-pool administration flags for ``sms_tool.cli.build_parser``.

Three read-only commands that answer three different questions about a pool:

* ``--proxy-list``   what is configured (masked), plus cached geo/health
* ``--proxy-test``   can it reach the ChatGPT edge, and where does it exit
* ``--proxy-screen`` is it a stable residential line (dual-pass + ASN ranking)

and one write command:

* ``--proxy-screen-save`` screen, then replace ``proxy.pool`` with the eligible
  exits. Rotating and sticky exits are detected automatically; ``--proxy-auto``
  selects the one-click profile (no country lock, 16 workers, quality >= 70,
  25 s probes).

Each writes one JSON document to stdout.
"""

import argparse


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--proxy-list",
        action="store_true",
        help="List the configured proxy pool (credentials masked) with cached geo/health",
    )
    parser.add_argument(
        "--proxy-test",
        action="store_true",
        help="Probe each pool entry against the ChatGPT edge and measure its exit country",
    )
    parser.add_argument(
        "--proxy-screen",
        action="store_true",
        help="Residential screening: stable exits use dual-pass, rotating exits are sampled repeatedly",
    )
    parser.add_argument(
        "--proxy-screen-save",
        action="store_true",
        help=(
            "Screen, then replace proxy.pool with the eligible exits. A purely rotating pool is shared "
            "(proxy.one_account_one_ip off); a sticky pool keeps one account per entry"
        ),
    )
    parser.add_argument(
        "--proxy-auto",
        action="store_true",
        help=(
            "With --proxy-screen-save: ignore the manual tuning flags and use the one-click profile "
            "(no country lock, 16 workers, quality >= 70, 25 s probes, sticky/rotating detected automatically)"
        ),
    )
    parser.add_argument(
        "--proxy-read-lane",
        default="protocol_registration",
        help="Config lane to list/probe when --proxy-pool is not given",
    )
    parser.add_argument("--proxy-country", default="", help="Target ISO country for --proxy-test/--proxy-screen")
    parser.add_argument(
        "--proxy-quality-min",
        type=int,
        default=0,
        help="Minimum residential quality score (0-100) for --proxy-screen",
    )
    parser.add_argument(
        "--proxy-workers", type=int, default=8, help="Concurrent probes for --proxy-test/--proxy-screen"
    )
    parser.add_argument("--proxy-timeout", type=float, default=6.0, help="Per-probe timeout seconds")
