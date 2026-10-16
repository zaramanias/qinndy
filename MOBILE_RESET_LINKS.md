# Password reset: Universal Links / App Links

The existing URL remains `https://api.qinndy.com/auth/email/reset#TOKEN`.
No query token, custom URL scheme, analytics or new authentication endpoint is added.
Flutter uses its built-in platform link handler (no new dependency), validates the
full HTTPS origin/path/fragment before navigation and uses sanitized route names.
Cold Android initial routes, cold iOS delayed links, and links received while running
open the existing password reset form in link mode. It submits only a JSON body to
`POST /auth/email/reset`. Production link tokens are refused if API_BASE_URL points
anywhere other than `https://api.qinndy.com` (root origin). The old code flow remains.

After success the screen shows confirmation and a button to sign in. That action
clears the local stored session and removes the old navigation stack. No automatic
login occurs. Server-side session revocation/one-use tokens/15-minute TTL are unchanged.
The web fallback at the same URL adds password confirmation and UTF-8 validation;
it still clears the fragment, submits same-origin JSON, loads no external resources,
and sends no-store/no-referrer/CSP headers. Existing ru/en/es email templates are unchanged.
Mobile UI remains Russian and web UI English, as before this integration.

## Server publication (manual deployment)

Deploy the code and restart the API yourself. The new public GET routes return JSON
without authentication or redirects:

- `/.well-known/apple-app-site-association`: app ID
  `9JUHVK6F4K.com.qinndy.mobile`, taken from the current Xcode project, reset path only.
  Verify that the actual signed application's application-identifier prefix matches;
  older Apple accounts can have a prefix different from Team ID. If different, update
  this association value before deployment.
- `/.well-known/assetlinks.json`: package `com.example.docagent_mobile`, matching the
  current Gradle applicationId. Set optional server environment variable
  `QINNDY_ANDROID_SHA256_CERT_FINGERPRINTS` to the actual signing certificate SHA-256
  (colon-delimited hex; comma-separated for multiple legitimate signing certificates).
  Missing/invalid configuration publishes an empty list, never an invented fingerprint.

Cloudflare Tunnel must pass those paths to the same FastAPI application and allow
public HTTPS GET, including Apple CDN and Android verification, without Access login,
WAF/bot challenges or redirects. Check status 200 and application/json externally
before installing the app. No DNS/Tunnel changes should be necessary if the existing
catch-all already forwards to FastAPI. Do not cache auth POSTs or log request bodies.
Keep both Resend click/open tracking disabled on the sending domain; rewritten
tracking links can prevent OS association and expose capabilities to tracking systems.
No infrastructure, live environment, signing settings or real messages were changed.

## iPhone: manual steps

1. In Apple Developer, enable Associated Domains on App ID `com.qinndy.mobile` for
   team `9JUHVK6F4K`; regenerate the provisioning profile if needed. A supported paid
   developer team is required for this capability. In Xcode Runner Signing &
   Capabilities verify `applinks:api.qinndy.com` and the signed entitlements.
2. Publish/check the AASA route first. Rebuild with
   `flutter run --dart-define=API_BASE_URL=https://api.qinndy.com` on the physical iPhone.
   Reinstall after association/profile changes; Apple CDN can delay fetching updates.
3. Request a fresh reset email yourself. Tap its button in Apple Mail with the app
   fully closed, then repeat with the app open. Both should show the two-password form.
   Do not paste a real token into Terminal, logs, screenshots or analytics.
4. Check mismatched passwords, success -> sign-in, and rejected reuse of the same
   link. A fresh link is needed for each successful reset. Check expiry after 15 minutes.
5. If Safari opens, long-press the link and choose Open in qinndy if offered. Typing
   the URL into Safari's address bar is not an equivalent Universal Link test; same-domain
   Safari navigation may intentionally remain in Safari. Check installation, entitlements,
   CDN association and user preference before changing code.
6. On a device without the app, the same button must open the HTTPS web form, with
   password/repeat validation and a completion message directing the user back to sign-in.

## Android

Use the SHA-256 of the certificate signing the installed build (`./gradlew signingReport`
for local development). For Play-distributed builds use the Play App Signing certificate,
not merely the upload certificate. Current release Gradle config still uses a debug
signing key: configure real release signing before production; do not publish debug
certificate associations on a production domain just to test a public release.
If changing the package ID before release, update Gradle and association together.
After publication/install, use `adb shell pm verify-app-links --re-verify
com.example.docagent_mobile`, then `adb shell pm get-app-links com.example.docagent_mobile`.
Verify cold/warm launches by tapping a fresh email link, not by logging a real token
in an adb command. OS/user link preferences can leave navigation in the web fallback.

## Validation and references

Targeted tests use HTTP mocks and temporary databases; no real delivery. They cover
strict URL handling, cold/warm navigation, validation, JSON-body submission, safe errors,
return to login, platform JSON, web confirmation, token expiry/replay/session revocation.
Actual signed-device association remains a deployment/device check.

- https://docs.flutter.dev/ui/navigation/deep-linking
- https://developer.apple.com/documentation/xcode/supporting-associated-domains
- https://developer.apple.com/documentation/technotes/tn3155-debugging-universal-links
- https://developer.android.com/training/app-links/configure-assetlinks
- https://developer.android.com/training/app-links/verify-applinks
