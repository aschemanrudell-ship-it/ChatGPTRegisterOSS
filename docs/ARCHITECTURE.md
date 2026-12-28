# Architecture

ChatGPTRegisterOSS is the protocol-lane core of a larger registration tool,
extracted as a self-contained Python package. It has no GUI, no payment or
promotion code, and no private data. This note explains how the pieces fit
together and where the extension seams are.

## 1. Layers

```
chatgpt_phone_reg.py            thin entry point → sms_tool.cli.main
src/sms_tool/cli.py             argument parsing, dispatch, doctor, config bootstrap
src/sms_tool/cli_parsers/       argparse flag groups (core, proxy, password)
src/sms_tool/_data/             packaged copies of sensitive_policy.json and
                                payment_methods.json for installed builds
        │
        ├── commands/           use-case orchestration
        │     registration.py         preflight, persist, save, promotions
        │     proxy_admin.py          proxy list/test/screen/screen-save
        │     password_set.py         --set-password batch
        │     helpers.py              mailbox-file readers, small utilities
        │
        ├── registration/       batch runner, pulse waves, stage handlers,
        │                       checkpoints, retry guard, finalization
        ├── registration_drivers/     protocol lane (curl_cffi) + optional
        │                             browser lanes (playwright, roko/cloak/…)
        ├── accounts/           password set/reset, TOTP 2FA, recovery, health
        ├── auth_flow/          signup / login state machine
        ├── codex/              OAuth helpers, sentinel token plumbing
        ├── mailbox/, mailbox_vocab/  mailbox file parsing, OTP providers
        ├── proxy/              entry parsing, screening, rotation, routing,
        │                       pool_config (write proxy.json), admin
        ├── geo/                country / ASN / network-type classification
        ├── sentinel/           request signing runtime (python or native)
        ├── transport/          curl_cffi / wreq clients, header builders
        ├── store/, storage.py  SQLite account store
        ├── session/            session JSON builder
        ├── config/             shard loading, schema validation
        ├── kernel/             paths, sanitizer, payment contract, native loader
        ├── observability/      logging, safe stdio, stdout mirror
        ├── desktop/            stdout IPC envelope (host-agnostic)
        └── paypal/proxy.py     proxy-geography helper reused by account recovery
```

Dependencies point downward only: `commands` → feature packages → `kernel`,
`transport`, `config`. The single upward-looking seam is
`accounts/account_recovery.py`, which lazily imports `paypal/proxy.py` to pick a
proxy for relogin.

## 2. Configuration

`config.example.json` is the template. On first run `--init-config` splits it
into three shards under the user config directory (`GPT_REGISTER_CONFIG_DIR`
overrides the location):

| Shard | Top-level keys |
|---|---|
| `proxy.json` | `proxy`, `mailbox_proxy`, `mailbox_proxy_pool` |
| `runtime.json` | everything else (`registration`, `email_registration`, `chatgpt`, `timeouts`, `runtime`, `storage`, `output`, `account_health`, `codex_oauth`, `phone_reuse`, …) |
| `payment.json` | `payment_*` keys; kept for schema compatibility, unused here |

Existing shards are never overwritten. `load_merged_config()` merges them and
`validate_config()` checks types and URL schemes. Runtime data (SQLite DB,
session dumps, proxy health) stays under `runtime/` and `sessions/` in the
checkout and is git-ignored.

Two JSON files sit at the repo root because shared code loads them at import
time: `sensitive_policy.json` (redaction keys and regexes) and
`payment_methods.json` (method catalog validated even when unused). Copies under
`sms_tool/_data/` let an installed wheel resolve them too.

## 3. Registration pipeline

`cli.main()` → `_run_registration_entry()` → `_main_registration_pipeline()`:

1. `mailbox.router.load_mailbox_pool(args)` builds the mailbox list from
   `--mailbox-file`, `--chatai-mailbox-file`, or configured providers.
2. `registration.batch_runner.filter_registered_mailboxes()` drops addresses
   already in the account store (and dead-ends recorded by the retry guard).
3. `commands.registration.registration_phone_pool()` resolves the optional phone
   pool (`--phone-source`, `--no-phone-reuse`, …).
4. `resolve_target_success_plan()` clamps the count to the mailbox count and
   applies `--target-success`.
5. `batch_runner.run_batch_impl()` runs the batch. With `workers > 1` it uses
   `registration.pulse` waves (canary + wave size + ban threshold/pause).
   Each account runs `registration.orchestrator.run_email()` through the state
   machine: preflight → auth session → user register → email OTP → create
   account → auth-session recovery → TOTP enroll → finalize.
6. Per-account results go through `commands.registration.persist_registration_result()`
   (session JSON via `registration.orchestrator._build_session_file`, then
   `store.upsert_account`).
7. `commands.registration.save_registration_results()` writes the batch report;
   exit code is non-zero when the success target is missed.

Checkpoints live in `runtime/registration_checkpoints`; the retry guard is a
separate SQLite file. Both are keyed by email and survive process restarts.

## 4. Password and 2FA

- During signup in `--registration-mode password`, the protocol lane generates a
  random password and submits it in the user-register step. Unless `--no-2fa` is
  given, `accounts.account_2fa.setup_totp_2fa()` enrolls and activates TOTP
  before the account is persisted, so `totp_secret` and `twofa_enrolled_at` are
  stored together with the session.
- `--set-password` runs `commands.password_set.run_set_password()` →
  `accounts.password_set.set_password_batch()`. For each stored account it first
  tries the reset flow, then the add flow, and updates the DB row only on
  success. OTPs are polled through `mailbox.router`.

## 5. Proxy screening

`proxy.entry.parse_proxy` normalises `host:port:user:pass`, URL and list forms.
`proxy.screening` probes each entry twice (forward and reverse geo endpoints)
and classifies the exit:

- **Sticky** (`evaluate_sample`): both probes must return the same IP, the
  target country, the same ASN, no privacy flag and not a datacenter.
- **Rotating** (`evaluate_rotation`, auto-detected when the two probes differ):
  at least `rotation_probes` passes, nearly all successful, two or more distinct
  residential/mobile IPs in one country.

`proxy.admin.screen_and_save()` keeps eligible samples, sets
`one_account_one_ip` to `false` for an all-rotating pool and `true` for sticky
exits, and `proxy.pool_config.write_pool()` writes `proxy.json` atomically
(keeping a `.bak`). An empty screening result never erases an existing pool.
`--proxy-auto` selects the house profile (country any, quality ≥ 70, 3 rotation
probes, 25 s timeout).

## 6. Redaction and logging

`sms_tool/kernel/sanitizer.py` loads `sensitive_policy.json` at import and
provides `sanitize` (structured payloads), `sanitize_text` (credentials in free
text), `sanitize_log_text` (also masks account emails), `describe_exception`,
`sanitize_command_args`. CLI output goes through `observability.diagnostics.safe_print`;
`install_safe_stdio()` keeps Windows consoles from crashing on non-UTF-8 bytes.

## 7. Optional native accelerators

`kernel.native_loader.load_native_module()` tries a compiled module under
`rust/<crate>/python` and returns `None` when absent, in which case pure-Python
implementations are used. Nothing in this repository requires a native build.

## 8. Extension points

- **New mailbox provider**: add a parser in `mailbox/` and register it in
  `mailbox/router.py`; the file format is documented in the README.
- **New proxy mode**: extend `proxy/screening.py` verdicts and `proxy/admin.py`;
  persistence is a single call to `write_pool`.
- **New account operation**: implement under `accounts/`, expose a flag in
  `cli_parsers/`, and dispatch from `cli.py` next to `--set-password`.
- **Tests**: every seam above is testable offline — screening takes a `probe`
  callable, pool writes take a `config_dir`, config loading takes `source=`.
