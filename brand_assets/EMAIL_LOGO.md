# qinndy email logos and themes

Use the approved files unchanged:

- Light theme: `brand_assets/qinndy-logo-primary.png`.
- Dark theme: `brand_assets/qinndy-logo-light.png`.

Both are 2172 × 724 PNGs, displayed at 216 × 72 (3:1), with responsive height.
No cropping, recolouring, redrawing or PNG modification is performed. The HTML has no separate tagline; plain text retains “Spend with clarity.” Square icons and tagline variants are not used.

## Publish and verify before enabling

Planned storage: Cloudflare R2 bucket `qinndy-assets`, prefix `email/`, with public
custom domain `assets.qinndy.com`. Upload the two original PNGs byte-for-byte.
Configure these optional server runtime settings only after checking public access:

| Setting | Planned URL |
| --- | --- |
| `QINNDY_EMAIL_LOGO_LIGHT_URL` | `https://assets.qinndy.com/email/qinndy-logo-primary.png` |
| `QINNDY_EMAIL_LOGO_DARK_URL` | `https://assets.qinndy.com/email/qinndy-logo-light.png` |

These addresses are planned, **not verified as live by this task**. No upload, DNS,
Tunnel or `.env` changes were made. Public read access should apply only to static brand
assets; bucket write access must remain private. No auth API route is needed.
Verify each URL returns HTTP 200 and `Content-Type: image/png`, without authentication,
cookies, expiring signatures or anti-bot challenges. Compare downloaded bytes with the
originals. Use versioned paths for future replacements because mail proxies cache images.

The previous single-image `QINNDY_EMAIL_LOGO_URL` setting is replaced by the two settings
above. Missing/invalid settings omit their image without stopping mail delivery. Both
absent means no graphic logo, while the full message remains available.
The renderer validates URL syntax (public HTTPS, no credentials, query or fragment),
not DNS, availability or image content; it never fetches a logo while rendering mail.
Blocked/unavailable remote images have `alt="qinndy"`; no attachment or data URI is used.

## Theme behaviour and client limits

Shared layout: presentation tables, inline light-theme CSS, fluid width up to 600px,
soft corners and generous spacing. Light colours: background #F4F8F2, card #FFFFFF,
heading #244C38, accent #327A53. Dark colours: background #202720, card #303730,
heading #E3F1E6, body #CED9D0, accent #A9D7B9. Buttons and decorative blocks switch too.

`prefers-color-scheme: dark` selects the dark palette and light-lettered logo in
supporting clients such as Apple Mail. There is no clock or time-of-day logic.
Both transparent logos sit directly on the card, without a separate background,
border or shadow. The dark logo is hidden inline by default. Unsupported clients
use the primary logo on the white card. If the dark logo is unavailable, supporting
dark-mode clients hide the primary image to avoid dark lettering on a dark card.
If only the dark URL is configured, it appears only when the dark query is active.

Gmail support varies and may force its own colour transformations; exact appearance
and contrast under every client's rewriting cannot be guaranteed. Essential content,
links and codes work without theme CSS or images. Automated tests verify markup and
fallbacks, **not actual Gmail/Apple Mail inbox rendering**. After publishing, separately
authorize a real-client check in light/dark modes and with remote images blocked.
No real messages were sent during this task.

## Content and compatibility

All three messages have complete ru/en/es HTML and plain-text versions, including
warnings, codes and 15-minute expiry text. Welcome uses numbered steps. Streamlit's
code-only reset instruction does not refer to an absent button. The render signature,
subject/html/text fields, action URLs and escaped code values remain unchanged.

Queue, Resend, authentication, expiry and retry logic are unchanged. Welcome remains
an atomic, unique enqueue after verification. Already queued emails contain frozen
HTML/text and retain their old design; only newly rendered jobs receive this design.

## Targeted checks

`tests/test_email_templates.py` checks all nine locale/message combinations, both
original PNG dimensions, both configured URLs, theme/fallback markup, missing and
invalid URLs, partial configuration, HTML escaping, action links/codes and plain text.
Selected existing transport, code-verification and queue retry/replay tests use mock
senders and temporary databases. No additional dependency is needed.

## Authentication link privacy

HTML contains one direct action link, in the primary button, with `rel="noreferrer"`
and `referrerpolicy="no-referrer"`. There is no visible raw URL or fallback-link block.
Plain text includes the app code instead of the secret URL. Token generation is
unchanged: the token is a URL fragment, excluded from HTTP request URLs and Referer.
The landing page clears the fragment, sends it only in the same-origin POST body,
and uses no-store, no-referrer and a restrictive CSP without external resources.
Do not enable request-body logging at proxies/APM or click tracking for auth mail.

Resend click tracking is a domain-level setting; keep it disabled in the Resend
Dashboard. This task did not access or change that setting. See
https://resend.com/changelog/update-click-open-tracking-via-api.
No tracking redirect or pixel is added by these templates. Provider/client rewriting
and actual Apple Mail rendering require a separately authorized real-client check.
