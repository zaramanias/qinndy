# qinndy email delivery

## Launch configuration

`RESEND_API_KEY` stays server-side. `RESEND_FROM_EMAIL=support@qinndy.com` is used;
the branded display name is `qinndy`, Reply-To is `support@qinndy.com`.
`RESEND_FROM_NAME` is retained in configuration but does not override the requested brand name.

`QINNDY_PUBLIC_API_ORIGIN=https://api.qinndy.com` must point to this FastAPI deployment.
Links use `/auth/email/registration#TOKEN` and `/auth/email/reset#TOKEN`; those routes
are served by the API itself. No Flutter screen or deep link is assumed. Only a public
HTTPS origin without a path, credentials, query, fragment or nonstandard port is accepted.
A missing/invalid origin fails closed with a safe configuration error, independent of
whether the reset account exists. It is not silently replaced with localhost.

Install the updated `requirements-api.txt` in the API runtime (new dependency:
`cryptography`). After the normal database backup, restart FastAPI normally with lifespan
enabled. Startup runs `db.init_db()` and starts one mail worker per API process. Workers
share SQLite leases; no Redis, Celery or additional service is required. Queued jobs
survive process restart. Environment configuration is loaded before workers start.

Do not change the public Cloudflare Tunnel to install this feature. Deployment, real
HTTPS routing, Resend domain verification and inbox delivery must be checked in the
actual deployment. No production database migration or live sending was performed by
the tests. No public diagnostic/send-mail endpoint was added.

## Durable background delivery

All FastAPI registration, reset and Welcome email is queued; HTTP handlers never wait
for Resend. A successful start response means **accepted for delivery**, not delivered.
The Flutter timeout remains 10 seconds. The provider's 15-second timeout runs only in
the mail worker and no longer determines HTTP response latency.

The challenge, link hash and encrypted mail job commit in one SQLite transaction.
Welcome and its unique claim commit with user creation. Each job has an expiring
120-second lease, at most eight attempts and exponential backoff (5 to 300 seconds).
After a worker crash, another worker can reclaim the job after the lease expires.
Superseded, consumed, locked or expired challenges are not sent when picked up.
A resend concurrent with an already in-flight provider request may still deliver an
old email, but its code/link is invalid and cannot change the account.

Retries reuse the exact saved message, sender and Resend idempotency key. Welcome
reopens/concurrent confirmations do not enqueue another job. Its retry deadline is
23 hours, within Resend's documented 24-hour idempotency window. Finite retries mean a
prolonged outage can still exhaust delivery; registration is not undone. Auth links
and codes expire 15 minutes after the request, not 15 minutes after delayed delivery.

Terminal jobs have encrypted payloads cleared, and job metadata is removed one day
after expiry. Worker warnings deliberately omit exception details, recipients, codes,
tokens, keys and message bodies. Monitor warnings and local `email_outbox` counts for
`failed`/`expired` jobs and overdue `pending`/`sending` jobs; there is no public status API.

## Encryption and key rotation

Validation stores SHA-256 link hashes and bcrypt code hashes. Reliable delivery also
requires the original email content until delivery: this is stored **only as authenticated
Fernet ciphertext** in `email_outbox.payload`, never as plaintext tokens or codes.
The default queue key is derived using HKDF-SHA256 with a separate application context
from the existing high-entropy `RESEND_API_KEY`; no new required secret is needed.

Optional `QINNDY_MAIL_QUEUE_KEY` accepts a Fernet key (URL-safe base64 of 32 random bytes),
allowing Resend credential rotation independently of the queue. Provision it securely
before queuing mail. Do not print/store it in logs. All API processes must use the same
key. Changing either this key or the fallback Resend key with pending jobs makes those
jobs unreadable; drain the queue first or perform a deliberate key migration. A lost key
cannot recover pending messages; users must request new codes. `.env` is not modified
by this implementation.

Without a Resend key, the local Streamlit SMTP path remains unchanged. API SMTP queueing
requires the explicit queue key. SMTP cannot guarantee provider-side deduplication after
an uncertain network failure; production Resend delivery uses idempotency keys.

## Public responses and abuse limits

Reset start performs the same work for every valid email: quotas, random code + bcrypt
hash, random link, encryption and atomic enqueue. It does **not query users**. Only the
worker resolves a unique account and sends; unknown/ambiguous recipients are skipped.
Resend delay/failure therefore cannot affect the HTTP start response. No claim of
constant wall-clock timing under arbitrary database/system load is made.

Delivery status is internal and never changes challenge state or verification messages.
Wrong, expired, unavailable and locked reset challenges return the same public `400`
message. Reset start still returns `challenge_id` and `expires_in=900`; validation and
quota errors remain `422`/`429`. The existing 3 requests per email per 15 minutes and
5 verification attempts remain in place. Queue/configuration/database failure produces
a generic server error for both known and unknown email addresses.

Registration retains `409 Email already registered` for Flutter compatibility, with
persistent limits **before account lookup**:

- Per source: 10 start requests in 15 minutes; IPv6 addresses share a /64 quota.
- Global across sources/API workers: 100 start requests in 15 minutes.
- Per email: 1 request/minute and 3 requests/15 minutes, including existing addresses.

Application code ignores raw `X-Forwarded-For` and `CF-Connecting-IP`. It uses the ASGI
client address; any Uvicorn proxy-header processing must trust only the actual proxy.
If deployment supplies the tunnel's address for every user, they share the stricter
source quota. Verify this before opening registration to production traffic; do not
solve it by trusting headers from arbitrary direct clients.

**409 is still an existence signal.** Limits bound bulk querying, including distributed
sources, but cannot make a truthful 409 private or prevent slow enumeration. The global
limit can also temporarily deny legitimate registrations during abuse. Full removal
requires a generic registration start response and email-based guidance for existing
accounts, with corresponding UX changes. This compromise retains the current Flutter
flow. No Flutter timeout, screens or request/response fields were changed.

## Security, compatibility and localization

Both existing code flows remain supported. New GET routes render forms without consuming
secrets; POST performs confirmation/reset. The URL fragment avoids access-log and Referer
leakage, is cleared from browser history, and is submitted in a JSON body. Forms use
no-store, no-referrer and restrictive CSP headers. Disable authentication request-body
capture in proxies/APM and Resend click tracking for these messages.

A successful reset atomically changes the password, revokes API and Streamlit sessions,
and invalidates other reset challenges/links and legacy codes. Streamlit reset also
invalidates unresolved queued API reset requests by email. Replayed registration may
return idempotent success but never recreates the user or changes the password; reset
links are removed after success. Replays of reset links AND reset codes return HTTP 400,
including the losing concurrent request; only one transaction can succeed. Link hash,
challenge binding and expiry are checked again inside that write transaction.
GET can still show the form because the token is in the fragment; opening the form
does not validate a token or change a password. Existing login/reset race protections remain in place.

The shared HTML/plain-text templates keep ru/en/es and inline CSS. The established
graphic logos are enabled by `QINNDY_EMAIL_LOGO_LIGHT_URL` (primary PNG) and
`QINNDY_EMAIL_LOGO_DARK_URL` (light PNG). These optional public HTTPS URLs must be
verified after publishing to R2; no hosting is provisioned by the templates. See
`brand_assets/EMAIL_LOGO.md` for hosting and dark-mode rendering notes.
`QINNDY_EMAIL_LANGUAGE` selects the default (en). Streamlit forwards its existing UI
language. There is no persisted API user-language field; `render_email(language=...)`
is ready for one. Retries preserve the already-rendered locale. No IP language inference.

## Additive migrations and changed files

`init_db()` creates `email_links` and `welcome_deliveries` from the initial integration,
and now adds `email_outbox` plus `email_outbox_due`. Existing users/passwords are not
rewritten. Registration/reset DB helpers accept optional queue data to commit atomically.

This background-delivery correction changes `api_app.py`, `api_auth.py`,
`api_registration_service.py`, `api_password_reset_service.py`, `db.py`, `email_links.py`,
`resend_mailer.py`, `requirements-api.txt`, this guide and targeted tests. It adds
`email_outbox.py` and `tests/test_email_outbox.py`. Templates, Flutter source, `.env`, the
working database and the public tunnel are unchanged by this correction.

## Targeted validation

Use the Python environment with the application dependencies:

```sh
python3 -B -m unittest tests.test_email_outbox tests.test_resend_email tests.test_api_registration_service tests.test_api_password_reset_service tests.test_api_registration tests.test_api_password_reset tests.test_login_reset_race tests.test_api_startup
```

From `mobile/`:

```sh
flutter test --no-pub --dart-define=API_BASE_URL=https://config.example.test test/registration_test.dart test/password_reset_test.dart test/api_client_test.dart
```

Tests use temporary databases and mock providers. Coverage includes blocked/unavailable
Resend, uniform reset handling, queue restart/leases/retries/expiry/transaction rollback,
Welcome deduplication, source/global limits, unchanged Flutter contracts, tokens and
session revocation. No full suite or git commit is part of this task.

References: [Resend REST](https://resend.com/docs/api-reference/emails/send-email),
[Resend idempotency](https://resend.com/docs/dashboard/emails/idempotency-keys),
[Fernet](https://cryptography.io/en/latest/fernet/).

Validation completed: **94/94 targeted Python tests** and **22/22 targeted Flutter tests**
passed. Python syntax checks and `git diff --check` passed. Flutter used the test-only
`API_BASE_URL` above. Provider calls were mocked; real delivery remains a deployment check.
The targeted test files added/updated by this correction are:
`tests/test_email_outbox.py`, `tests/test_resend_email.py`,
`tests/test_api_registration.py`, `tests/test_api_registration_service.py`,
`tests/test_api_password_reset.py`, `tests/test_api_password_reset_service.py`.

## Controlled-launch preflight (local environment)

Dependency installation/check completed with
`/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m pip install -r requirements-api.txt`.
All requirements were already satisfied, including cryptography 50.0.1. This is the
validated Python environment; the repository `.venv` is not equivalent and was not
selected as the deployment runtime. No running FastAPI process was found, so the actual
production launch interpreter still needs confirmation.

With the existing `.env` and no secret output, two separate Python processes successfully
queued and decrypted a test message in a temporary SQLite database. The second process
ran the real API lifespan/worker with a mock transport, stopped its thread cleanly, then
restarted without redelivery. Existing key material is stable across restarts; no new
mandatory environment variable is required. `QINNDY_MAIL_QUEUE_KEY` remains optional.
Do not introduce/change it with pending jobs without a key migration.

29 targeted checks passed: API startup, durable outbox, email transport/templates and
four offline Uvicorn trust-boundary tests (`tests/test_api_proxy_boundary.py`). No public
listener was started and no real email was sent. Working `.env`, database and Tunnel
were not modified.

The active cloudflared process was found, but no local ingress config was available and
the API was not running. Therefore **the deployed client-IP trust boundary is not yet
verified**. Obtain the actual Service URL for api.qinndy.com and the API launch command
before approving restart.

For a confirmed same-host cloudflared -> loopback-only API topology, use the validated
interpreter, bind only to the loopback address matched by that Service URL, and configure
Uvicorn `--proxy-headers --forwarded-allow-ips=127.0.0.1,::1` explicitly. Do not use `*`.
These flags do not authenticate local processes: all software able to connect from the
trusted loopback is part of the trust boundary. A different topology needs a separate
review, not automatic trust of private networks or raw request headers.

No direct CF-Connecting-IP handling was enabled. The current application consumes the
ASGI client address; Uvicorn handles X-Forwarded-For from the explicitly trusted peer.
The offline tests verify rejection of spoofed headers from untrusted peers and selection
of the last untrusted address in the forwarded chain. They do not prove that a live
Tunnel has the expected configuration. For normal Cloudflare ingress, the forwarded
header behavior is documented in
[Cloudflare HTTP headers](https://developers.cloudflare.com/fundamentals/reference/http-headers/);
proxy allowlisting is described in [Uvicorn settings](https://www.uvicorn.org/settings/).

### Transactional email tracking (contract checked 2026-09-29)

For registration, password reset and Welcome, disable **both Click tracking and
Open tracking** on the sending domain in Resend Dashboard. The equivalent domain
API operation is `PATCH /domains/{domain_id}` with
`{"click_tracking": false, "open_tracking": false}`. This affects the whole domain.

The current [Send Email contract](https://resend.com/docs/api-reference/emails/send-email)
has no per-send tracking controls. These fields belong to
[Update Domain](https://resend.com/docs/api-reference/domains/update-domain), not
`POST /emails`. Do not add unsupported payload fields, invented headers or HTML
attributes as a substitute for the domain settings. `resend_mailer.py` preserves
HTML/text and does not add tracking. Absence of tracking fields in its request
**does not override tracking enabled on the domain**.

The mocked transactional payload test covers all three message kinds and verifies
supported fields and unchanged content. It cannot confirm the live domain settings.
No live domain configuration was inspected or changed during this check.

### Mobile password reset links

See [MOBILE_RESET_LINKS.md](MOBILE_RESET_LINKS.md) for iOS/Android associations,
manual signing/deployment steps, certificate configuration and physical-device checks.
The existing fragment-token URL and reset API remain unchanged.

### Branded reset web fallback

Deploy `reset_web_page.py`, `auth_web/reset.html`, `auth_web/reset.css`,
`auth_web/reset.js`, existing `web/src/styles/tokens.css`, and both original
`brand_assets/qinndy-logo-{primary,light}.png` with the API. The page embeds CSS/JS
with the existing CSP nonce and serves only these two PNGs from same-origin
`/auth/email/assets/`. No third-party image/font/analytics requests are used.
The CSP permits same-origin images only on reset pages; other restrictions remain.
RU/EN/ES follow browser language preferences and can be selected on-page, never by IP.
Success shows a localized instruction to return to the installed app, without a
fabricated return URL or button. No-JavaScript form submission uses POST, never
password query parameters. Existing reset JSON submission and token semantics remain.
