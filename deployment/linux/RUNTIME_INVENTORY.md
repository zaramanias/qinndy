# qinndy Linux runtime inventory — 2026-10-06

Target: Ubuntu Linux, code `/opt/qinndy`, persistent data `/var/lib/qinndy`, **one backend env `/etc/qinndy/.env`**, one Uvicorn worker, `QINNDY_OCR_ENGINE=disabled`. No full repository upload. Canonical exact allowlist: `runtime_manifest.txt` (139 individual files, ~7.1MiB); graph: `runtime_graph.json`; env references: `runtime_env_inventory.json`. These inventory reports themselves are not application dependencies and aren't uploaded, except the small manifest for release provenance.

## Exact source scope

Static AST closure from `api_app:app` traverses eager AND function-local imports (auth/register/reset, expense CRUD/image, prepare/confirm/save, writer/evidence, both Assistants). Conditional Apple/Paddle and Streamlit UI-only imports explicitly excluded for this target. Source references and all static file reads reviewed.74 local application Python modules, plus1 operational backup module. All third-party and stdlib imports resolved separately. The closure is target-specific, not a promise every unused helper/CLI branch is callable without optional packages.

Root Python files (every one explicitly listed in manifest):

```text
api_admission.py api_app.py api_app_links.py api_auth.py api_email_routes.py
api_evidence_context.py api_expense_assistant.py api_expense_service.py
api_mobile_ocr.py api_models.py api_password_reset_service.py
api_product_assistant.py api_product_query_context.py api_receipt_lifecycle.py
api_registration_service.py categories.py db.py email_links.py email_outbox.py
email_templates.py i18n.py item_classifier.py mailer.py merchant_memory.py
merchant_parser.py merchant_search.py mobile_ocr.py ocr.py ocr_layout.py
receipt_context.py receipt_item_finance.py receipt_item_services.py
receipt_identity.py receipt_item_structure.py receipt_items.py receipt_models.py receipt_parser.py
receipt_service.py receipt_storage.py receipt_weight_relationship.py
resend_mailer.py reset_web_page.py runtime_paths.py
```

Package files:
- `category_rules/{__init__,common,en,es,ru}.py`: fixed multilingual category/merchant rules.
- `assistant_foundation/`: only26 Python files in manifest (including __init__, DTO/reader/calculations/tools/Assistant/provider/periods, writer/verification/quantity/geometry, identity/read trust/query vocabulary and schema validation). Don't copy whole directory recursively; it includes development documents/operational/evaluation helpers outside closure.
- `assistant_foundation/schema.sql` and `identity_schema.sql`: **required on runtime**. migrations.ready reconstructs expected schema/fingerprint and reads both even when not applying a migration. Migration ledger itself is a DB table, no extra file metadata to upload. Flags alone don't install assistant tables on a fresh DB; existing explicit foundation initialization remains a separate controlled staging step; no production migration executed here.
- `assistant_foundation/identity_authority/`: every JSON in the two read-trusted folders `6d520da7e36317fd0ba2badca807ca261dda492641720983e0bcc5d65f0d6333` and `81fb24967842dd602443fd936beaef58211099e1c7d69df291523c9650bfba7e`. Includes active publication, historical publication, manifest and hash-named expansion/review/registry chain. Keep filenames/bytes unchanged.
- `assistant_foundation/quantity_semantics_authority/3c54524fab74c8a04c5e1928b9f945dfcd4d10b8f40eec1e67e994eae243c6ad/`: both manifest/decision JSON files.
- `assistant_foundation/query_vocabulary_authority/e631d0bef27889a18d29bdf678bb365780672003a7c9e728b33f20c27f3bbf14/`:8JSON files, includes immutable v1 parent chain inside this folder. Standalone older v1 folder not selected by runtime and excluded. Product route remains supported; don't remove its vocabulary just because expense Assistant is newer.
- `auth_web/reset.html`, `reset.css`, `reset.js`: server assembles email reset page from them.
- **`web/src/styles/tokens.css`**: exact standalone frontend-origin CSS token resource read by reset_web_page.py. This is the only `web/` file required; no frontend build/npm/node_modules.
- `brand_assets/qinndy-logo-primary.png` and `qinndy-logo-light.png`: exact two allowlisted email image routes. Other icons/taglines/docs excluded.
-9deployment files: `backup.py`, `backup_job.py`, `restore_backup.py`, `qinndy-api.service`, `qinndy-backup.service`, `qinndy-backup.timer`, `requirements-runtime.txt`, `api.env.example`, `runtime_manifest.txt`. These support install/backup operation, not API imports.

## Necessary minimal application change

Found hidden Streamlit startup requirement on lazy `/categories`: i18n.py globally imported Streamlit. Moved ONLY that import into UI-only language(). Static CATEGORY_TRANSLATIONS unchanged. `/categories` now works with no Streamlit installed; existing UI still imports Streamlit when it actually asks for session language. No parser/auth/schema/UI redesign.

## Do not copy

`mobile/`, `tests/`, `diagnostics/`, `.git`, `.agents/.codex`, local `.venv/venv`, build outputs, node_modules, __pycache__, .pytest_cache, temporary native OCR comparison apps, APKs, old/, backups/, experiments/, evaluation/, user receipt photos, local SQLite/WAL/SHM, local storage/files, secrets/.env or arbitrary logs/archives. Exclude Streamlit `agent_app.py`, `persistent_auth.py`, cookie_component and UI CSS, obsolete financial assistant/dev OCR scripts, native `ocr_apple.py`, `ocr_paddle.py`, requirements-ocr-*.txt. They are not called by the Linux Bearer API/mobile DTO path. Legacy cookie/Streamlit app is not mounted in api_app; DB legacy session methods remain in db.py.

Do not recursively copy all assistant_foundation/brand_assets/web/deployment. Exact manifest includes only necessary subfiles. Requirement `*.md` isn't unconditional: docs aren't read by app and are excluded; this inventory/README stay local. No runtime secret file appears in manifest. Existing data migration, if needed, uses a separate verified private snapshot/restore into `/var/lib/qinndy`, never this code transfer.

## Linux Python/runtime dependencies

Use **`deployment/linux/requirements-runtime.txt`**: pinned fastapi, uvicorn, python-multipart, cryptography, bcrypt, pandas, python-dotenv, certifi, pydantic, starlette, anyio. Dependencies such as NumPy, cffi, h11, click etc resolved by pip from these packages; no manually copied site-packages. Existing requirements-api.txt / old deployment requirements.txt include TestClient httpx and aren't production install input.

No httpx/httpx2, pytest, Streamlit, Pillow, OpenAI SDK, PyObjC/Vision/Cocoa, PaddleOCR, Flutter/Dart/npm/compiler frameworks required. Provider integrations use stdlib urllib/smtplib; certifi is used by existing SMTP/Brave TLS helpers. Ubuntu packages: python3 (3.12+ target), python3-venv, ca-certificates, tzdata; rsync/SSH/cloudflared for operations. Python sqlite3 links system SQLite; do not ship Mac binary SQLite/Python libraries. Current package smoke uses installed Mac Python3.13 packages; all allowlisted Python syntax parses as3.12, but actual Ubuntu import/wheels/runtime verification remains mandatory. Fresh Linux install must run pip check; use standard Ubuntu x86_64 wheels, don't copy Mac venv.

## One env file: full inventory

**Systemd: `EnvironmentFile=/etc/qinndy/.env`.** No separate API/mail/Assistant env files or Environment=overrides. `api.env.example` is a template/reference only. Mac continues existing repository-root `.env`. Existing dotenv calls in resend_mailer.py/mailer.py and merchant_search.py look at root `.env` for DEV fallback; with no code-root .env on Linux, service environment supplies all settings. They do not expect `/etc/qinndy/api.env` or any second subsystem env. dotenv override default is false. Do not symlink/copy production secret .env into /opt/qinndy.

36 explicit configured variables (35 application + Python flag), all present in template:

| Variable | Production policy |
|---|---|
| PYTHONDONTWRITEBYTECODE |1; avoids writing code directory |
| QINNDY_DATA_DIR |/var/lib/qinndy; mandatory outside code |
| QINNDY_OCR_ENGINE |disabled; native OCR files aren't shipped |
| QINNDY_PUBLIC_API_ORIGIN |https://api.qinndy.com; temporary HTTPS staging origin before cutover |
| OPENAI_API_KEY |Required for Assistant; secret, never in manifest/logs |
| QINNDY_ASSISTANT_MODEL |gpt-5.4-mini existing default |
| RESEND_API_KEY |Required for chosen normal Resend registration/reset flow; secret |
| RESEND_FROM_EMAIL |support@qinndy.com verified sender |
| QINNDY_MAIL_QUEUE_KEY |Preserve existing explicit key if used; otherwise existing key derives from Resend secret. Do not rotate derivation during data move |
| QINNDY_EMAIL_LANGUAGE |en default; supportedru/en/es |
| QINNDY_ASSISTANT_ITEMS_ENABLED |1 to enable existing readiness-validated writer |
| QINNDY_PRODUCT_IDENTITY_ENABLED |1 to enable pinned confirmed identity overlay |
| BRAVE_SEARCH_API_KEY |Optional existing unknown-merchant enrichment; secret |
| QINNDY_DEV_CORS_ORIGINS |Optional exact browser origins, same existing mechanism; empty for mobile-only |
| QINNDY_ANDROID_SHA256_CERT_FINGERPRINTS |Optional verified Android app-links, not needed for iOS |
| QINNDY_EMAIL_LOGO_LIGHT_URL |Optional explicit public HTTPS primary logo URL |
| QINNDY_EMAIL_LOGO_DARK_URL |Optional explicit public HTTPS light logo URL |
| QINNDY_SMTP_HOST |Optional fallback, default smtp.gmail.com |
| QINNDY_SMTP_PORT |Optional fallback465/587 |
| QINNDY_SMTP_USER |Optional SMTP user; secret/private |
| QINNDY_SMTP_PASSWORD |Optional SMTP secret |
| QINNDY_SMTP_FROM |Optional fallback sender; else SMTP_USER |
| QINNDY_ASSISTANT_WINDOW_SECONDS |3600, positive<=86400 |
| QINNDY_ASSISTANT_USER_LIMIT |10 |
| QINNDY_ASSISTANT_GLOBAL_LIMIT |100 |
| QINNDY_ASSISTANT_USER_DAILY_LIMIT |30 |
| QINNDY_ASSISTANT_GLOBAL_DAILY_LIMIT |300 |
| QINNDY_ASSISTANT_MAX_CONCURRENT |2, bounded1..8 |
| QINNDY_PREPARE_WINDOW_SECONDS |3600, positive<=86400 |
| QINNDY_PREPARE_USER_LIMIT |30 |
| QINNDY_PREPARE_GLOBAL_LIMIT |100 |
| QINNDY_PREPARE_USER_DAILY_LIMIT |100 |
| QINNDY_PREPARE_GLOBAL_DAILY_LIMIT |300 |
| QINNDY_MAX_ACTIVE_PENDING |5 |
| QINNDY_MIN_FREE_DISK_BYTES |1073741824 |
| QINNDY_MIN_FREE_DISK_PERCENT |10 |

No invented AUTH/JWT secret/DATABASE_URL/DB_PATH setting: existing opaque sessions/password hashes live in SQLite, all runtime paths derive QINNDY_DATA_DIR. Public/mobile API_BASE_URL remains Flutter build configuration, not a backend env variable. Cloudflare connector credentials are infrastructure configuration, not a second qinndy application env file. No actual secrets read/printed in generated env inventory.

## Manifest-based copy to /opt/qinndy

Run from repository root. Replace deploy@HOST with real authorized SSH target; destination prepared fresh under /opt/qinndy. Keep root-owned code after transfer; remote sudo rsync must be authorized (or omit rsync-path only if deployment account temporarily owns destination).

```sh
cd <local-repository-path>
# Inspect exact transfer first; no excluded directories can be recursively copied.
rsync -rtn --files-from=deployment/linux/runtime_manifest.txt \
  --rsync-path='sudo -n rsync' ./ deploy@HOST:/opt/qinndy/
# Same command without dry-run:
rsync -rt --files-from=deployment/linux/runtime_manifest.txt \
  --rsync-path='sudo -n rsync' ./ deploy@HOST:/opt/qinndy/
```

No --delete: do not erase server venv or runtime state. Initial destination should be fresh, otherwise excluded old files already on server remain; manually review leftovers rather than auto-deleting. For code updates stop API/preserve prior reviewed bundle before overwriting version-sensitive source/resources; no new release manager introduced. None of these remote commands was executed here.

On host:

```sh
cd /opt/qinndy
python3 -m venv .venv
.venv/bin/python -m pip install -r deployment/linux/requirements-runtime.txt
.venv/bin/python -m pip check
sudo install -d -m 0700 /etc/qinndy
# FIRST provision only, if /etc/qinndy/.env does not exist:
sudo install -m 0600 deployment/linux/api.env.example /etc/qinndy/.env
# Fill protected file with real values locally; don't overwrite it on subsequent deploys.
```

Create qinndy user/private data root and install supplied units per deployment README. Secrets/DB/images aren't deployed by rsync. API unit WorkingDirectory=/opt/qinndy; ExecStart=/opt/qinndy/.venv/bin/python -m uvicorn api_app:app --host127.0.0.1 --port8000 --workers1 --proxy-headers --forwarded-allow-ips=127.0.0.1 (actual unit includes graceful-stop parameters). Backup unit path also updated from old /opt/qinndy/current to /opt/qinndy; no unit/script points to old /etc/qinndy/api.env. Copy units to /etc/systemd/system and daemon-reload only during actual host setup; not executed now.

## Validation / limits

9 targeted tests passed: runtime inventory + existing i18n/categories/Linux boundary suites. Fresh interpreter in an isolated manifest-only package, no source PYTHONPATH or secret env: startup/lifespan, login, categories, reset page and2logo route assets, prepare-ocr→confirm→expenses/image read/evidence/source persistence with existing opt-in schema initialization on TEMP DB, both Assistants with fake provider, logout→401. Authority pins/parent chains/quantity semantics and schema readiness all validated. Streamlit/native OCR imports forbidden throughout. No real providers, OCR rerun, production DB mutation or commit.

Actual rsync into temporary local directory produced exactly134 files matching manifest; no .env/data/test/diagnostic files. Actual Ubuntu package/wheel/install/startup/public smoke still pending. This is a runtime inventory/packaging proof on Mac, not a production deployment or whole-code branch coverage proof.

2026-10-07 receipt identity stage: added receipt_identity.py (stdlib-only runtime dependency of db.py and receipt_service.py) to the manifest/import graph. Current manifest has 135 files; the older 134-file clean-room check above predates this addition. No new env or Python package dependencies.

2026-10-07 backup gate: manifest adds only backup_job.py and restore_backup.py (stdlib-only operational dependencies); current allowlist137 files. API import closure unchanged. age/rsync/openssh-client are system dependencies for the job, not Python packages. Remote-retention units are copied only to the separate storage host, not added to API runtime manifest. New QINNDY_BACKUP_* settings belong to the same /etc/qinndy/.env. See diagnostics/production_backup_restore/README.md before enabling backup timer.

2026-10-09 public ingress/auth P1 stage: api_ingress.py added; current runtime manifest138 files. No new Python packages or schema. Optional QINNDY_AUTH_* overrides remain in the one /etc/qinndy/.env; defaults/templates and operator acceptance: diagnostics/public_ingress_security/README.md.

2026-10-11 account deletion stage: api_account_service.py added; current manifest139 files. No new env, schema, Python dependency or systemd unit. Private .account-deletions intents live under QINNDY_DATA_DIR and are retried by the existing API lifespan via a bounded worker. See diagnostics/account_deletion/README.md.

Assistant beta: `QINNDY_DEFAULT_CURRENCY=EUR` in the existing `/etc/qinndy/.env` enables an explicitly configured currency assumption for absent expense/item currency. Omit it to preserve UNKNOWN. Explicit currency evidence is never overwritten. Runtime manifest includes `currency_policy.py`, `expense_language.py`, `item_assistant.py`; the mobile response DTO must also accept `receipt_items`. No new requirements or schema.
