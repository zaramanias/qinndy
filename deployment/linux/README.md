# Minimal Linux beta deployment — 2026-10-06

Status: deployment package prepared; Linux host/access not supplied. No Linux deployment, DNS change, Mac shutdown or real provider smoke has been performed.

## Topology

Recommend one Ubuntu Linux x86_64 VPS (Python 3.12+; checks currently on Python 3.13), initially ~2 vCPU / 4GB RAM, persistent local SSD. Hetzner Cloud is a suitable option if no host exists; use an existing suitable VPS instead of creating parallel infrastructure. No containers, Kubernetes or PostgreSQL are required.

Public HTTPS -> separate Linux Cloudflare Tunnel -> 127.0.0.1:8000 -> one Uvicorn process/worker under systemd. Tunnel is an ordinary Linux service. Never attach Linux to the existing Mac tunnel during staging: that could load-balance between divergent SQLite files. Use a NEW tunnel and temporary hostname, e.g. api-beta.qinndy.com. Keep old tunnel intact until cutover is verified.

Firewall: SSH only from administrator IP; no inbound API port, no public file server. cloudflared connects outbound. Uvicorn trusts proxy headers only from loopback. Do not use `--forwarded-allow-ips=*`. Native iPhone traffic does not need CORS; exact browser origins may use existing QINNDY_DEV_CORS_ORIGINS.

References: [Debian Python 3.13](https://packages.debian.org/trixie/amd64/python3.13), [Cloudflare setup](https://developers.cloudflare.com/tunnel/get-started/), [Linux service](https://developers.cloudflare.com/tunnel/features/locally-managed-tunnels/as-a-service/linux/), [Hetzner backups](https://docs.hetzner.com/cloud/servers/backups-snapshots/overview/).

## Audit and minimal changes

Current verified developer interpreter: Python 3.13.7. No project's pinned Python/runtime existed. `requirements-api.txt` previously omitted bcrypt, pandas, python-dotenv and certifi used by API dependency paths. Added them; deployment requirements pin directly verified package versions. Linux wheel installation / `pip check` still needs actual Linux verification. Transitive dependency lock is not claimed; record the host's `pip freeze` after validation. No Streamlit/native OCR/Paddle needed.

Apple Vision/Cocoa imports are already inside `ocr_apple_vision_grouped`; `ocr.py` lazily selects engines. Importing app, auth, receipt service, mobile OCR and Assistant does not import native OCR. `/receipts/analyze` and `/receipts/prepare` now return authenticated explicit 503 if server OCR is unavailable. macOS default remains Apple; configured Paddle remains available. iOS DTO route does not invoke this check or server OCR.

New QINNDY_DATA_DIR unifies API DB, images, evidence reader and merchant cache/memory. Default remains repo root for legacy dev compatibility. Production uses an absolute external directory. No schema migration added. Existing `db.init_db()` still runs existing idempotent schema initialization/migrations at startup; copy backups first and verify on staging copy.

Runtime contents:
- `/var/lib/qinndy/database.db` (+ SQLite WAL/SHM during operation): users/password hashes, API sessions, expenses, pending snapshots, assistant item/evidence/raw OCR/geometry, mail outbox/challenges.
- `/var/lib/qinndy/storage/users/<backend user id>/`: private receipt originals; existing filename/relative references survive keeping IDs and layout.
- `/var/lib/qinndy/merchant_memory.db`, `merchant_search.db`: correction memory and search cache.
- Native OCR scratch / multipart temp files live in private temp storage, not durable evidence.
- `/opt/qinndy/`: code, packaged authority JSON and email/brand static assets; immutable except release-local venv during installation.
- `/etc/qinndy/.env`: root-only secrets. `/var/backups/qinndy/`: restrictive runtime archives. systemd journal: logs, no uploaded receipt text or Bearer tokens.

Background jobs: one MailWorker thread per API process started by lifespan; DB-backed encrypted queue, leases and retries. Keep one worker/process. Pending receipt cleanup remains existing request-triggered behavior, no new scheduler. SQLite remains local disk, no NFS/shared writers/multiple backend replicas.

## Environment

Install `api.env.example` outside repo, fill actual secrets through protected editor/secret transfer (not command-line arguments or logs). Environment overrides existing dev `.env`; never ship dev `.env`.

Required for production functionality: QINNDY_DATA_DIR, QINNDY_OCR_ENGINE=disabled, QINNDY_PUBLIC_API_ORIGIN, OPENAI_API_KEY, RESEND_API_KEY, RESEND_FROM_EMAIL. Preserve QINNDY_MAIL_QUEUE_KEY if set; if existing encrypted queue derived its key from RESEND_API_KEY, preserve that exact key during move, do not set a new explicit key without handling existing encrypted payloads. QINNDY_ASSISTANT_MODEL and both existing item/identity flags shown in example preserve current behavior. Optional BRAVE_SEARCH_API_KEY for existing enrichment. CORS exact origins and Android signing fingerprints are optional as documented in example. SMTP fallback variables exist in mailer.py but Resend is the shortest existing production path.

Bearer API sessions are random opaque capabilities whose hashes live in SQLite; no JWT signing secret exists to invent. Password hashes/user IDs/sessions move with DB. Cloudflare tunnel credential is separate from application env; install using Cloudflare's service workflow, protect credential and never paste token into diagnostics.

## Provision/install checklist (run on selected host)

1. Provision Ubuntu persistent VPS, administrator SSH key, firewall and provider daily backups. Confirm storage capacity for image growth and backup archives. No ephemeral filesystem.
2. As root:

```sh
apt-get update
apt-get install -y python3 python3-venv ca-certificates rsync
useradd --system --home-dir /var/lib/qinndy --shell /usr/sbin/nologin qinndy
install -d -m 0700 -o qinndy -g qinndy /var/lib/qinndy
install -d -m 0700 /etc/qinndy /var/backups/qinndy
install -d -m 0755 /opt/qinndy
```

3. Transfer ONLY the exact files in `deployment/linux/runtime_manifest.txt`, using the command in RUNTIME_INVENTORY.md. It includes required currently untracked backend modules and authority resources. Do not upload the whole working tree, tests, diagnostics, local venv, data or secrets; one required web CSS token file is explicitly allowlisted.
4. Install allowlisted runtime under /opt/qinndy (see RUNTIME_INVENTORY.md), root-owned readable source, venv:

```sh
cd /opt/qinndy
python3 -m venv .venv
.venv/bin/python -m pip install -r deployment/linux/requirements-runtime.txt
.venv/bin/python -m pip check
install -m 0600 deployment/linux/api.env.example /etc/qinndy/.env
```

Edit the single protected /etc/qinndy/.env; check all path directories exist. Preserve a reviewed previous code bundle outside runtime for code rollback.
5. Install `qinndy-api.service` in /etc/systemd/system; `systemctl daemon-reload`; `systemctl enable --now qinndy-api`. Health must return only `{"status":"ok"}`. Check service/journal without dumping env values.
6. Install cloudflared from official repository; create NEW Linux-only tunnel/service and map temporary hostname to `http://127.0.0.1:8000`, catch-all 404. Use strict HTTPS at edge, no origin debug or directory listing. Verify service after reboot.

Actual command (systemd ExecStart):

```sh
/opt/qinndy/.venv/bin/python -m uvicorn api_app:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1 --timeout-graceful-shutdown 60
```

## Storage move and backups

Staging: start with fresh test DB or a controlled COPY of current dataset only if needed for preservation validation. Never merge live independent SQLite datasets. Do not import current private development history merely to seed an external beta user's account. Account migration is needed if current users/history must survive cutover.

Production backup instructions are now in [the operator runbook](../../diagnostics/production_backup_restore/README.md). `backup.py create` publishes age-encrypted snapshots only; `restore_backup.py` decrypts/verifies into a new private drill directory. The old positional plaintext backup CLI is superseded (legacy Python backup() API remains for offline tests).

Daily qinndy-backup.service no longer stops/restarts the API: it uses SQLite Backup API with self-contained DELETE-mode snapshots, streams referenced images with digest validation, encrypts with an operator-managed age recipient, optionally uploads off-host through restricted rsync, and retains 7 local archives. All four remote variables absent selects local-only; partial/empty remote configuration fails closed. Timer: 03:00 UTC, Persistent=true. Separate storage-host timer retains 30 archives; no braidbot paths/services touched. One `/etc/qinndy/.env` supplies configuration. For current beta, enable local-only after the verified encrypted manual backup/isolated restore and a successful manual service run. Hetzner server backups remain enabled. External off-host copy/drill is DEFERRED and remains an open gate; local-only files do not satisfy that gate.

For future Mac→Linux/cutover snapshots, use the same encrypted create/restore path with operator-managed key; stop application writes only if a complete operational cutover requires it. No live `.db` file copying or WAL/SHM restore. Current encrypted backup preserves primary DB + merchant memory + referenced receipts; merchant_search.db is disposable cache and deliberately excluded.

## Targeted verification and smoke

Local results: 217 tests + 18 subtests passed in listed seven suites. Fresh subprocess refuses Vision/Cocoa/Paddle/Streamlit imports, checks external runtime paths/initialization/evidence reader/router registration. Authenticated legacy OCR503 tested. Backup restored DB and image bytes. Isolated Uvicorn macOS smoke with OCR disabled returned health200 and registered mobile OCR/Assistant paths. Current public api.qinndy.com health/OpenAPI also returned200 using the mobile User-Agent; this still checks the existing Mac origin, not a Linux deployment. No provider calls were made. This is NOT a real Linux test.

On the actual host validate the manifest-only application with its runtime venv and existing service environment, native imports disabled, health/OpenAPI and authenticated smoke. Do not install pytest/httpx or copy tests into /opt/qinndy. Existing targeted tests are run in development/isolated verification environments; the runtime manifest clean-room smoke demonstrates required source/resources without a repository fallback. Actual Linux wheels/import/service checks remain mandatory.
Use `QINNDY_OCR_ENGINE=disabled` for mobile/new path checks; legacy macOS tests requiring real Vision are not Linux acceptance tests. Confirm `api_app` import/native absence, supervisor restart, health/OpenAPI and `/receipts/prepare-ocr` auth401. Then normal user login (no hardcoded user/token), saved-image local OCR preparation201, preview El Corte Inglés/home/21.98/2026-10-01, confirm expense save and read; cross-user isolation; existing session logout401/relogin; one minimal Assistant real call if authorized, preserve UNKNOWN currency caveat. Real iPhone temporary-host build uses existing --dart-define=API_BASE_URL=https://api-beta.qinndy.com. Do not log Bearer/full OCR. Route access status/server_ocr=false plus scoped persisted snapshot proves no server Vision.

## Cutover and rollback

Do not switch until Linux install/import/tests, temp HTTPS/auth/receipt-save/Assistant and device smoke pass, backups/restore proven, mail/keys configured.
1. Record existing Cloudflare hostname route/DNS target and Linux tunnel target. Keep existing Mac tunnel recoverable. Configure Linux ingress for api.qinndy.com WITHOUT changing public route yet.
2. Freeze writes briefly (stop old API); make final consistent snapshot and restore on stopped Linux API. Start Linux, verify locally and temporary hostname. Do not reopen independent Mac writer with same accounts.
3. Switch api.qinndy.com route/CNAME to NEW Linux tunnel in Cloudflare; prevent same hostname simultaneously routed to different DB owners. Clear any stale old tunnel ingress mapping as needed only after route ownership is verified. Existing Flutter production URL does not change.
4. Verify public health/OpenAPI, normal login, one receipt and Assistant, logout/relogin on physical iPhone. Observe Linux service logs for these requests; validate Mac is not serving.
5. Only after success disable old Mac backend autostart and tunnel connector; retain protected backup/release and old tunnel configuration for rollback.

Before Linux accepts writes: rollback route to old tunnel, restart unchanged Mac API. After Linux accepted ANY writes: do not simply restore stale Mac DB; stop Linux writers, backup new authoritative DB+storage, restore to Mac with original layout, then restart Mac and switch route. This temporary rollback reintroduces Mac dependency, to recover service only. Never run split-brain SQLite writers. Code-only rollback on Linux restores the previous reviewed code bundle plus service restart, preserving external runtime; if existing init_db changed schema incompatibly, use tested matching DB snapshot and account for post-snapshot writes.

## Outstanding acceptance

No host, SSH target or hosting authorization/account provided yet. No actual Linux public endpoint exists from this task; api.qinndy.com still points to Mac. Cloudflare dashboard change, secrets installation, off-host backup destination and real Linux/iPhone smoke remain mandatory. Android next: ML Kit adapter emitting the existing DTO (text/order/normalized geometry/token evidence when available), client local-OCR selection and targeted device regressions; backend DTO need not change. Android legacy image-only uploads intentionally return503 on Linux until that adapter exists.

## Beta admission activation

Both Assistant routes now share scoped/global hourly+daily SQLite quotas and2 actual worker slots. Mobile/legacy receipt preparation shares quotas,5active pending/user and free-disk reserve max(1GiB,10%) after image+32MiB metadata, with1 nonblocking preparation slot. Configure QINNDY_* admission values in api.env.example; restart to apply. Positive bounds validated. Quota DB failure rejects before provider/storage. No schema migration. See diagnostics/preprod_security/p0_fixes.md for limits/coverage. Verify quotas, disk rejection/recovery and healthy-volume receipt smoke on Linux. Operational backup/archive capacity and other P1 gates still apply.
