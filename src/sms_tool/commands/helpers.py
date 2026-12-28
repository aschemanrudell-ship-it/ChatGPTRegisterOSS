"""Shared CLI helper functions extracted from cli.py.

These are pure utility functions that don't depend on cli.CFG.
Functions that need CFG remain in cli.py so test patches work correctly.
"""

from __future__ import annotations

import os
from email.utils import formataddr

from ..observability.diagnostics import safe_print as safe_print


def read_email_file(path):
    """Read one email per line from a file, skipping blanks and comments."""
    if not path:
        return []
    if not os.path.exists(path):
        safe_print(f"[Error] --email-file not found: {path}")
        raise SystemExit(2)
    emails = []
    seen = set()
    with open(path, "r", encoding="utf-8-sig") as handle:
        for raw in handle:
            value = raw.strip()
            if not value or value.startswith("#"):
                continue
            email = value.split()[0].strip().lower()
            if not email or email in seen:
                continue
            seen.add(email)
            emails.append(email)
    return emails


def unique_emails(emails):
    """Deduplicate email list, preserving order."""
    output = []
    seen = set()
    for email in emails or []:
        value = str(email or "").strip().lower()
        if value and value not in seen:
            seen.add(value)
            output.append(value)
    return output

