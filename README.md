# ChatGPTRegisterOSS

Standalone, CLI-only toolkit for **account registration over the protocol lane**
(no browser): email + password signup, TOTP 2FA enrollment, mailbox OTP
retrieval, and residential/rotating proxy screening. Sessions are persisted to
SQLite so a later run can set or reset passwords without repeating signup.

This project is an extracted subset of a larger private tool. It keeps only the
pieces needed to register accounts and enrol 2FA; payment, promotion and the
desktop GUI shell are not part of it.

## Goal

Register ChatGPT accounts end to end over the HTTP protocol lane — email +
password signup, mailbox OTP retrieval, TOTP 2FA enrollment, session capture,
SQLite persistence, then password set/reset for stored accounts — and screen the
residential proxy pool the whole flow runs through. Non-goals: payment and
promotion lanes, the desktop shell, and phone-only lanes.

## Tech stack

Python 3.12+, `curl_cffi` (TLS-fingerprinted HTTP), `pyotp` (TOTP), `psutil`
(process/browser helpers), `cryptography`, `tzdata`, SQLite via stdlib
`sqlite3`. Optional: `wreq`, and Playwright + stealth plugins for the browser
drivers.

## Requirements

- Python 3.12+
- A mailbox source that can hand out the emailed OTP (see
  [Mailbox file format](#mailbox-file-format))
- Optionally a proxy. Without one the client uses your direct egress.

## Install

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt   # Windows
.venv/bin/python -m pip install -r requirements.txt           # POSIX
```

Browser drivers are optional and not installed by default (this build registers
through the protocol lane). Only if you intend to use them:

```bash
.venv\Scripts\python.exe -m pip install "playwright>=1.40" playwright-stealth
```

## Quick start

```bash
# 1. create the config shards (never overwrites an existing file)
.venv\Scripts\python.exe chatgpt_phone_reg.py --init-config

# 2. check the environment
.venv\Scripts\python.exe chatgpt_phone_reg.py --doctor

# 3. screen a proxy list and save the eligible exits to the proxy pool
#    (auto-detects rotating vs sticky; keeps residential exits only)
.venv\Scripts\python.exe chatgpt_phone_reg.py --proxy-screen-save --proxy-auto \
    --proxy-pool "host:port:user:pass"

# 4. register 20 accounts from a mailbox file, with password + TOTP 2FA
.venv\Scripts\python.exe chatgpt_phone_reg.py \
    --mailbox-file mailboxes.txt --count 20 --workers 4 \
    --registration-mode password --no-phone-reuse
```

`--registration-mode password` sets a random strong password during signup and
2FA is enrolled unless you pass `--no-2fa`.

## Mailbox file format

One mailbox per line. The supported line shapes are:

| Shape | Example |
|---|---|
| iCloud/OTP URL | `user@icloud.com----https://mail.example/api/v1/mailboxes/user@icloud.com/code?key=TOKEN` |
| Legacy 4-field | `user@example.com----password----refresh_token----client_id` |

Blank lines and `#` comments are ignored. Duplicate addresses are collapsed.

## Proxies

Two pool modes exist and the screening command picks one automatically:

| Mode | What screening sees | Pool config |
|---|---|---|
| Rotating | a new exit IP per request | `one_account_one_ip: false` |
| Sticky | one exit IP per session | `one_account_one_ip: true` |

- `--proxy-screen` reports only. `--proxy-screen-save` also writes the eligible
  entries into `proxy.pool`.
- `--proxy-auto` ignores the manual screening knobs (country, workers, quality,
  timeout) and uses the one-click profile.
- The report shows the number of distinct IPs seen, the country, the network
  type (residential/mobile) and a quality score per entry.

## Configuration

Configuration is three JSON shards, created from `config.example.json`:

| Shard | Holds |
|---|---|
| `proxy.json` | proxy pool, lanes, screening defaults |
| `runtime.json` | registration, mailbox, phone, output, storage |
| `payment.json` | created empty for compatibility; this build ships no payment keys |

They live in a per-user directory outside the checkout:

| OS | Default location |
|---|---|
| Windows | `%LOCALAPPDATA%\ChatGPTRegisterOSS\config` |
| POSIX | `$XDG_CONFIG_HOME/ChatGPTRegisterOSS/config` |

Set `GPT_REGISTER_CONFIG_DIR` to point somewhere else (portable installs, one
config per batch). Secrets are never read from the repository.

Runtime state stays in the checkout and is git-ignored:

| Path | Contents |
|---|---|
| `runtime/accounts.sqlite3` | accounts, sessions, audit rows |
| `runtime/*.json` | proxy/phone health and reuse state |
| `sessions/` | one JSON session dump per registered account |

## CLI overview

```
--init-config                 write the config shards, never overwrite
--doctor                      environment and dependency checks
--proxy-list                  show the resolved pool for a lane
--proxy-test                  probe the pool once
--proxy-screen                screen a pasted list, report only
--proxy-screen-save           screen and write eligible entries to the pool
--proxy-auto                  one-click screening profile
--mailbox-file PATH           unified mailbox file
--chatai-mailbox-file PATH    legacy mixed-format mailbox file
--count N --workers N         batch size and concurrency
--registration-mode MODE      passwordless | password | har | legacy
--no-2fa                      skip TOTP enrollment
--no-phone-reuse              never reuse a phone number
--set-password                set/reset passwords for stored accounts
--target-success N            stop the batch once N accounts are created
```

Run `--help` for the full list.

## Project layout

```
chatgpt_phone_reg.py       entry point
config.example.json        template for the three config shards
sensitive_policy.json      redaction policy (keys + text patterns)
payment_methods.json       payment method catalog (imported by shared code)
src/sms_tool/
  accounts/                account rows, password set/reset, health
  auth_flow/               signup and login state machine
  cli_parsers/             argparse layer
  codex/                   optional Codex OAuth helpers
  commands/                command implementations
  config/                  shard loading, schema validation
  desktop/                 stdout IPC envelope (host-agnostic)
  geo/                     country/asn profiles
  kernel/                  paths, sanitizer, payment contract, terminal state
  mailbox/ mailbox_vocab/  mailbox parsing and providers
  observability/           logging, redaction-safe stdio
  phone/                   phone verification providers
  proxy/                   parsing, screening, rotation, routing, health
  registration/            batch runner, pulse waves, stage timeouts
  registration_drivers/    protocol lane (browser drivers optional)
  sentinel/                request signing runtime
  session/ store/          session JSON and SQLite persistence
  transport/               curl_cffi/wreq clients, TLS fingerprints
tests/                     pytest suite
docs/                      design notes (ARCHITECTURE.md, HANDOFF.md)
```

## Registration pipeline

1. **Preflight** — resolve the proxy pool, probe one exit.
2. **Mailbox claim** — pull the next unused address from the pool.
3. **Auth flow** — establish the auth session (cookies, device id).
4. **User register** — submit email (+password in `password` mode).
5. **Email OTP** — request the code, poll the mailbox, validate it.
6. **Create account** — submit the profile, then recover the NextAuth session.
7. **TOTP enroll** — generate the secret, confirm the 6-digit code.
8. **Finalize** — persist the account row and the session JSON.

Stage timeouts, retry policy and the pulse wave size are config values
(`registration.stage_timeouts`, `registration.pulse`, `registration.retry_*`).

## Verification

```bash
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe chatgpt_phone_reg.py --doctor
```

`--doctor` returns non-zero only for real failures; an empty proxy pool and a
missing optional browser stack are reported as `[--]` advisories.

## Status

Working: protocol-lane registration with password + TOTP, rotating and sticky
proxy screening, mailbox OTP retrieval, SQLite persistence, password set/reset.

Not included: payment/promotion lanes, the desktop GUI, browser drivers (the
modules are present but their dependencies are optional).

## Known issues

- Throughput depends on the OTP provider; a slow mailbox blocks its wave.
- A registration that reached the profile step without a NextAuth cookie is
  reported as `existing_login_landed_on_profile_step` and is not retried in the
  same run.
- Screening assumes the proxy rotates per request unless the sticky check proves
  otherwise; a proxy that rotates per TCP connection may look unstable.

## Next steps

- Optional per-lane proxy routing for mailbox fetching.
- Retry policy for the profile-step session recovery failure.
- Metrics export for screening and registration runs.

## Hand-off notes

- The package lives under `src/`; run everything through the repo-root entry
  point (`chatgpt_phone_reg.py`) or install the project, so `src` is on
  `sys.path` (`pyproject.toml` sets it for pytest and setuptools).
- Config shards are per-user, not in the checkout. Delete
  `%LOCALAPPDATA%\ChatGPTRegisterOSS\config` (or `$XDG_CONFIG_HOME/...`) to start
  from a clean template, then run `--init-config` again.
- Runtime state (`runtime/accounts.sqlite3`, `runtime/*.json`, `sessions/`) is
  git-ignored and machine-local; it is safe to delete, at the cost of losing the
  stored accounts and their 2FA secrets.
- The optional Rust accelerators under `rust/` are absent from this repository.
  `kernel.native_loader` returns `None` and every hot path falls back to Python.
- Design notes: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
  [docs/HANDOFF.md](docs/HANDOFF.md).
