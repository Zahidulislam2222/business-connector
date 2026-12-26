# Business Connector for iPhone

Speak a job note on site, check the draft, issue the quote with the phone's unlock and share the PDF. An independent build in Swift and SwiftUI. **Tested on a simulator only.** It has not run on a real iPhone, and it is not in the App Store.

![The first page, an AI draft that still needs a price, the quote before it is issued, and the paid invoice](../docs/img/iphone.png)

How the app must behave is written in [`docs/apps.md`](../docs/apps.md), every address in [`contract/openapi.json`](../contract/openapi.json), the colors in [`design/tokens.json`](../design/tokens.json), and the look in [`DESIGN.md`](../DESIGN.md#android-iphone-and-windows-apps). A change of any of these starts there.

## Without a Mac

The folder `Core` has no screens. It builds and passes its tests on Linux with Swift 6.2 and the SQLite headers (`libsqlite3-dev`):

```
swift test --package-path ios
```

Everything else needs Xcode. The workflow [`ios.yml`](../.github/workflows/ios.yml) runs it on GitHub's Macs at every push to its branches, on three simulated phones: one with the newest iOS, one with the iOS before it, and the iPhone Duo, closed and upright. Its large inner screen has not been tried: we found no way for a test to open or turn this phone. It keeps pictures of the screens.

Known small fault: on the closed iPhone Duo the clock beside the page is sometimes black on dark green for some seconds, mostly after a page opens. iOS chooses its color. SwiftUI's setting for it (`toolbarColorScheme(_:for: .statusBar)`) does not get through a stack of pages: in a small test app iOS reported "no color asked for" wherever it was set. Only a layer of UIKit around the whole app got through, and that is too much for this. The test lists such pictures and fails at eight.

## On a Mac

You need Xcode 27, [XcodeGen](https://github.com/yonaskolb/XcodeGen), and for the whole job also uv and PostgreSQL 18 (`brew install uv postgresql@18`).

```
xcodegen generate --spec ios/project.yml
bash ios/Tests/gates.sh build       the app and its tests, warnings are errors
bash ios/Tests/gates.sh parts       the tests of Core once more, and of what needs an iPhone
bash ios/Tests/gates.sh job         our own server on this Mac, and one whole job in the real app
bash ios/Tests/gates.sh phone       a build for a phone without a signature, and what must not be in it
bash ios/Tests/gates.sh pictures    the pictures of the job
```

`BC_PHONE="iPhone Duo"` before a command chooses the phone by its name; without it, it is the iPhone 17.

A debug build talks to `http://localhost:8400` and comes back from the browser at `com.mehzsolution.businessconnector:/back`, which the server takes only with `BC_IOS_DEBUG_RETURN=true`. A release build talks to the live server and comes back at `https://<server>/app/back`. For that, Apple must know the app's team, and the server names it in `BC_IOS_TEAM`. There is none yet.

A simulator has no Secure Enclave. Its builds use ordinary keys, and the launch argument `-simulated-unlock yes`, `no` or `none` answers in place of Face ID. That code is not compiled into a build for a phone.

## Structure

| Where | What |
|---|---|
| `Core/Rules` | wire formats, sums, money, states, proofs and approval text, order of the outbox, comparison after a restore, reminders |
| `Core/Data` | `Tables` and `Store` (reading, and every change with its outbox entry), `Sync`, `Online` (what needs a signal), `Account` (whose copy this is), `Courier` (when to sync), `Files` |
| `Core/Net` | `Api` (signed requests, renewal, clock), `SignIn`, `Vault` |
| `App/Phone` | keychain, keys, network, recording, photos, notifications |
| `App/Screens` | one file for each group of screens; `Parts` are the shared building blocks |
| `App/Services`, `Shelf`, `Go` | all parts, made once; what the screens read; where the owner is |

## Rules that are easy to break

- Everything under "Rules that are easy to break" in the [Android guide](../android/README.md) holds here too. The tables have a version; a new one needs a migration and a test with a kept file of the old version (`Tests/Core/kept-1.json`).
- `App/Words.swift` is made from Android's texts by `uv run python ios/words.py`, `App/Tokens.swift` and the color of the launch screen by `uv run python design/export.py`, the icon by `uv run python ios/icon.py`. Do not edit them.
- `App/PrivacyInfo.xcprivacy` must say the same as our privacy page.
