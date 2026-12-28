# Handoff — ChatGPTRegisterOSS 0.1.0

## What this is

A clean, standalone extraction of the registration core from the private
`GptRegisterTool` repository: protocol-lane signup (email + password), TOTP 2FA
enrollment, mailbox OTP retrieval, residential/rotating proxy screening, and
batch password set/reset backed by SQLite. No GUI, no payment/promotion lanes,
no private data or credentials.

## State (verified 2026-12-28)

- `pytest tests -q` → **39 passed** in the project `.venv` (Python 3.12.10).
- `chatgpt_phone_reg.py --help` prints all flags (drivers: browser302, camoucat,
  cloak, playwright, protocol, roxy).
- `--init-config` writes `proxy.json` / `runtime.json` / `payment.json` from
  `config.example.json`; `--doctor --json` exits 0 with required modules `ok`
  and only advisories for empty pool / missing optional Playwright.
- Live proxy E2E against a rotating residential gateway (scratch config dir):
  `--proxy-screen-save --proxy-auto` detected `mode=rotating`,
  `one_account_one_ip=false`, `rotating=true`, 3 distinct IPs, pool written.
- Local git repo on `main`, four commits (extraction, docs, src layout, handoff
  notes), pushed to the public GitHub repository
  <https://github.com/aschemanrudell-ship-it/ChatGPTRegisterOSS>
  (`origin`, tracking `origin/main`).

## Layout

- Entry: `chatgpt_phone_reg.py` → `src/sms_tool/cli.py`.
- Feature packages under `src/sms_tool/`: `registration`, `registration_drivers`,
  `accounts`, `auth_flow`, `mailbox`, `proxy`, `transport`, `store`, `config`,
  `kernel`, plus helpers. See `docs/ARCHITECTURE.md` for layers and seams.
- Tests: `tests/` (config bootstrap, screening verdicts, pool write/admin,
  sanitizer, CLI smoke).
- Templates: `config.example.json`, `sensitive_policy.json`,
  `payment_methods.json` (the last two also copied under `src/sms_tool/_data/`
  for wheel installs).

## What was deliberately removed

- Payment stack (`payment`, `upi_link`, `pay_link`, PayPal flows) and the lazy
  import seam in `commands/helpers.py` that pulled it in.
- Desktop GUI, `--desktop-ipc` / `--desktop-serve` / `--desktop-read` flags, and
  the `cli_dispatch` module that depended on them; the CLI writes plain text.
- Private identifiers found by scanning: one personal email in a comment in
  `sms_tool/store/markers.py` and one private proxy host comment in
  `sms_tool/registration/register_stages.py` were replaced with example values.
- Default config/cache dirs renamed to `ChatGPTRegisterOSS` so an installed copy
  never shares state with the private tool.

## Convention checker note (AIProjectGuard)

`aiprojectguard <project> --base D:\AIProjects --verbose` reports
**20 pass, 0 warn, 1 fail, 0 skip**. The only failure is `08-secrets.scan`, a
line-level regex heuristic. It matched 204 lines in 51 of 254 scanned files:
113 `password` assignments, 79 `token` assignments, 5 `api-key`, 3 `secret`,
4 `connection-string`. All were reviewed: every hit is an identifier, a type
annotation (`password: str,`), a keyword argument fed from a function call, or
a loopback-only proxy URL built from variables. None carries a literal
credential (a quoted-literal check over the same 204 lines returned 0 rows).
The checker offers only a per-line `# secret-scan: allow` marker and no
project-level allowlist, so the markers were not pasted into 204 ordinary
source lines. Re-run with `--no-secrets` to see the other 20 checks pass:
**20 pass, 0 warn, 0 fail, 1 skip**.

## Known issues / next steps

- Browser driver modules are shipped but their optional dependencies are not in
  the base requirements; the protocol lane needs only `curl_cffi`, `requests`,
  `pyotp`, `psutil`, `cryptography`.
- `payment.json` and `payment_methods.json` are kept only because shared config
  validation still references the catalog; they are inert in this build.
- Throughput is bounded by the mailbox OTP provider; a slow mailbox blocks its
  pulse wave.
- Profile-step session recovery (`existing_login_landed_on_profile_step`) is
  reported but not retried within the same run.
- Next: per-lane mailbox proxy routing, metrics export, packaging smoke test of
  the built wheel (`pip install .` then `--init-config`).
