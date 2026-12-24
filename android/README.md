# Business Connector for Android

Speak a job note on site, check the draft, issue the quote with the phone's unlock and share the PDF. An independent build in Kotlin and Jetpack Compose. Built and tested, not in Google Play yet.

![The list of documents, an issued invoice, and an example of an AI draft that still needs a price](../docs/img/android.png)

How the app must behave is written in [`docs/apps.md`](../docs/apps.md), every address in [`contract/openapi.json`](../contract/openapi.json), the colors in [`design/tokens.json`](../design/tokens.json), and the look in [`DESIGN.md`](../DESIGN.md#android-iphone-and-windows-apps). A change of any of these starts there.

## Build and test

You need JDK 17 and the Android SDK (platform 37.1 to compile; the app targets 36 and runs from 26). Set `ANDROID_HOME`, or write `sdk.dir` into `local.properties`, which Git ignores.

```
./gradlew :rules:test                 the rules, with the shared cases of contract/rules
./gradlew :app:testDebugUnitTest      database, sync, sign-in, screens and accessibility checks, on the PC
./gradlew :app:lintDebug
./gradlew :app:assembleDebug
./gradlew :app:assembleRelease        unsigned
```

The first run of the tests downloads the Android libraries of Robolectric.

## Run against a server on your PC

A debug build talks to `http://localhost:8400`, and only it may use plain HTTP, only to `localhost`.
It comes back from the browser at `com.mehzsolution.businessconnector:/back`, which the server takes only with `BC_ANDROID_DEBUG_RETURN=true`. A release build comes back at `https://<server>/app/back`.

```
adb reverse tcp:8400 tcp:8400
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Another server: `-PbcServerDebug=...` for debug and `-PbcServer=...` for release builds. The usual values are in `gradle.properties`.

Issuing needs a screen lock on the phone or emulator before the sign-in, because the approval key is made then.

## Structure

| Where | What |
|---|---|
| `rules/` | plain Kotlin without Android: wire formats, sums, money, states, proofs and approval text, order of the outbox, comparison after a restore, reminders |
| `app/.../data` | `Database` (Room), `Store` (reading and every change with its outbox entry), `Sync` (send, load, new copy, restore), `Online` (what needs a signal), `Account` (whose copy this is), `Courier` (when to sync) |
| `app/.../net` | `DeviceKeys` and `Vault` (Android Keystore), `Api` (signed requests, renewal, clock), `SignIn` (system browser, PKCE) |
| `app/.../media` | recording, photos, folders |
| `app/.../remind` | the morning reminder |
| `app/.../ui` | one file for each group of screens; `Parts` are the shared building blocks, `Words` the texts for the server's codes |

Screens read only from the database. `App.kt` makes all parts once and hands them on by constructors.

## Rules that are easy to break

- The tables hold unsent work. A new version of them needs a migration and its schema file in `app/schemas`. There is no destructive fallback.
- An outbox entry that may have reached the server keeps its words. Only then is a repeat harmless.
- Every save reaches the disk before the app goes on, so the database does not use write-ahead mode. An entry is read and marked as sent in one transaction.
- A form is saved on the version it was opened with, also after the phone was turned (`rememberOpened`).
- Only the fingerprint of the paper on the screen is signed.
- `ui/theme/Tokens.kt` is made by `uv run python design/export.py`. Do not edit it.
- No log lines. A test looks for them.

## A release, later

1. Raise `versionCode` and `versionName` in `app/build.gradle.kts`. The server refuses versions below its lowest one, so publish before raising that.
2. Make the bundle: `./gradlew :app:bundleRelease`. It is not signed.
3. Sign it with the upload key, for example `jarsigner -keystore <path outside this repository> app-release.aab upload`. The key, its password and any keystore never come into this repository or into Gradle files. Google Play keeps the signing key of the app itself.
4. Put the SHA-256 of the Play signing certificate (and of the upload certificate for tests) into the server's setting `android_fingerprints`. Without it Android does not open `https://<server>/app/back` in the app, and sign-in ends on a page with a button.
5. Test the signed build on a phone: sign-in, issue, share.
