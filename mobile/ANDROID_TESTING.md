# Android: direct APK testing (without Google Play)

## Current identity and signing

Package/applicationId: `com.qinndy.mobile`; launcher name: Qinndy.
Keep this ID stable for test updates and App Links; changing it creates a separate app.
INTERNET is present in the main manifest. The reset intent filter is restricted to
HTTPS `api.qinndy.com/auth/email/reset`, with autoVerify and Flutter handling enabled.
The APK must be compiled with `API_BASE_URL=https://api.qinndy.com`.

No release keystore is currently configured in `android/key.properties`. An existing
local Android debug keystore is available. The internal APK uses release-mode code
with that existing debug certificate; it is **not a production-signed release**.
No new key was created. The signing configuration now prefers a configured release
key and refuses a release without it unless internal test signing is explicitly enabled.

From `mobile/`:

```sh
ORG_GRADLE_PROJECT_qinndyTestSigning=true flutter build apk --release --dart-define=API_BASE_URL=https://api.qinndy.com
```

Build output: `build/app/outputs/flutter-apk/app-release.apk` (universal APK).
Final delivery files at the project root:

- `<local-repository-path>`
- `<local-repository-path>`

From the project root, verify with `shasum -a 256 -c qinndy-test.apk.sha256`.
Share only the APK and its checksum, never a keystore/key.properties. Tell testers
this is an internal test build using the live API; use dedicated test accounts.
Do not upload it as a production release. APK updates require the same signing key
and package. Switching to a release key requires uninstalling this test build first
(local app data is lost); back up any needed data before doing so.

## Safe release-key setup (manual; do not run if an existing key is available)

First ask the project owner for any existing Android signing key/backups. Do not
replace a key already used for distributed builds. If there is none, create it outside
Git, enter passwords interactively, and keep an encrypted backup plus passwords in
an approved password manager. Losing this key prevents signing compatible sideload updates.

```sh
umask 077
mkdir -p "$HOME/.qinndy-signing"
keytool -genkeypair -v -keystore "$HOME/.qinndy-signing/qinndy-release.jks" -storetype JKS -alias qinndy -keyalg RSA -keysize 3072 -validity 10000
```

Use the Android Studio JDK's keytool if it is not on PATH. Do not pass passwords as
command-line arguments. Create local `android/key.properties` with these four keys,
entering real values privately (absolute path for storeFile):

```properties
storeFile=/absolute/private/path/qinndy-release.jks
storePassword=<enter locally>
keyAlias=qinndy
keyPassword=<enter locally>
```

Restrict permissions to the owner (`chmod 600 android/key.properties`). This file
and *.jks/*.keystore are already ignored by android/.gitignore. Never paste their
contents into issue reports or logs. Then build without the test-signing opt-in:

```sh
flutter build apk --release --dart-define=API_BASE_URL=https://api.qinndy.com
```

## Password recovery for this test release

Android App Links are not configured for this build. Backend association settings
were deliberately left unchanged. Do not treat the existing manifest intent filter
as verified App Links. Test recovery through the HTTPS web page or the six-digit
code inside the app. Do not publish a debug fingerprint to the production domain.

## Install through Telegram

Send `qinndy-test.apk` as a **file/document**, together with `qinndy-test.apk.sha256`.
No file was sent automatically. Download it on the Android phone, open the APK,
and, if Android requests it, temporarily allow installation from Telegram (or the
file manager used to open it). Install Qinndy, then disable that permission again.
Use dedicated test accounts: this build connects to the live API.

The previous test APK used `com.example.docagent_mobile`. The new `com.qinndy.mobile`
is a separate app, not an in-place update; both may appear as Qinndy. Sign in again
in the new app. Do not uninstall the old app until any needed local data is preserved.
Future updates must keep `com.qinndy.mobile` and the same signing certificate.

## Physical-device checklist

1. Transfer the APK through a trusted private channel. Temporarily allow “Install unknown
   apps” for the file manager/browser used to install it; disable that permission afterward.
2. Confirm Qinndy opens and can log in to the production API over Wi-Fi and mobile data.
   Check camera/gallery receipt upload and app restart with a dedicated test account.
3. Request password recovery yourself and check the web form and the app's code flow.
   Check password confirmation, success -> login and rejection of a reused reset link.
   Automatic opening from email is not an acceptance criterion for this build.
4. Verify the package with `adb shell pm path com.qinndy.mobile` if using USB tools.
   Never paste real reset tokens into terminal commands or logs.
5. Test an in-place APK update signed with the same certificate. Physical-device install,
   OS link preferences, secure storage, camera permissions and background/cold start
   cannot be certified by unit tests or APK inspection alone.

References: https://docs.flutter.dev/deployment/android and
https://developer.android.com/training/app-links/verify-applinks.

## Final artifact verification

APK: `qinndy-test.apk` at the project root. Size: 53,942,316 bytes (53.94 MB).
SHA-256: `788fc5615af88d9179fa731885c96291fbaa4a38e85f8cbbd08d9e2b80d585fe`.

`apksigner verify` passed with v2 signing; the certificate matches the previous
Android Debug certificate exactly: `acb9ca1e026c5ad1d1bcc2a2541b8ca00656bfeb101559205e182fa177ec7066`. No new key was created.
Package and launcher: `com.qinndy.mobile` / `com.qinndy.mobile.MainActivity`.
INTERNET and production API verified in the built APK; arm64-v8a, armeabi-v7a,
x86_64 included. Android 7.0/API 24 minimum. Physical installation remains to be tested.
Only build/artifact checks were run for this identifier-only change; no full suite.
