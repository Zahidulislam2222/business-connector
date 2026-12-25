# The apps

How the Android, iPhone and Windows apps behave. The iPhone app has only been tested on a simulator, and nobody can install it yet. The addresses and fields are in [`contract/openapi.json`](../contract/openapi.json), shared rule cases in `contract/rules/`, colors in `design/tokens.json`. The server decides prices, tax, totals, numbers and states. An app shows, collects and keeps a copy.

## What is where

| | Android | iPhone | Windows |
|---|---|---|---|
| Job | on site: speak a note, take photos, check the draft, issue, share | as Android | at the desk: customers, price list, drafts, issue, unpaid invoices, export |
| Built with | Kotlin, Jetpack Compose, Material 3, one activity | Swift, SwiftUI, from iOS 17.4 | C#, WinUI 3, compiled bindings, CommunityToolkit.Mvvm |
| Without a window or phone | module `rules` in plain Kotlin | folder `Core`: rules, database, sync and requests without a screen, also tested on Linux | library `BusinessConnector.Core` without UI references |
| Copy of the data | Room | SQLite through GRDB | SQLite |
| Keys | Android Keystore | Secure Enclave; in a simulator build ordinary keys and a simulated unlock, which a build for a phone does not contain | Windows CNG key for requests, Windows Hello for approvals |
| Way back from the browser | App Link `https://<server>/app/back`; in debug builds `com.mehzsolution.businessconnector:/back`. The page at that address has a button to `com.mehzsolution.businessconnector://back`, for a phone that did not open the app by itself; the app takes both | Apple's sign-in window with the system browser; the same `https://<server>/app/back`, in debug builds `com.mehzsolution.businessconnector:/back` | loopback `http://127.0.0.1:<port>/back` |

No app holds a secret, an AI key or an address of an AI company. The server's address is one setting of the build.

## Sign-in

1. Make a P-256 key that needs no unlock and cannot leave the device (the request key), and, if the device has a screen lock or Windows Hello, an approval key that works only after an unlock: P-256 on Android and iPhone, RSA 2048 on Windows.
2. Open the system browser (never a web view) at `GET /app/authorize` with `client_id` (`android`, `ios` or `windows`), `response_type=code`, `redirect_uri`, `code_challenge` and `code_challenge_method=S256`, a random `state`, `dpop_jkt` (the RFC 7638 thumbprint of the request key), `device_name`, and `approval_key` (the public key as DER SubjectPublicKeyInfo in base64url), if there is one.
3. The browser comes back with `code` and `state`, or with `error=access_denied`. Compare the state.
4. `POST /app/token` as a form: `grant_type=authorization_code`, `client_id`, `code`, `code_verifier`, `redirect_uri`, with the headers `DPoP` and `X-App-Version`. The answer has `access_token`, `refresh_token`, `expires_in` and `device_id`.
5. Renew with `grant_type=refresh_token` and `refresh_token`, one renewal at a time. The renewal code stays the same, so a lost answer is simply asked again. `invalid_grant` means: sign in again. Local data and unsent work stay on the device.
6. Every request has a new DPoP proof (RFC 9449): header `{"typ":"dpop+jwt","alg":"ES256","jwk":{...}}`, body `jti` (random, 16 or more characters), `htm`, `htu` (the address without the query), `iat`, and for API requests `ath` (base64url SHA-256 of the access token). The signature is the raw 64 bytes, not DER.
7. `clock_is_off` brings `server_time`: keep the difference, add it to `iat` from now on, and ask again once.

After a sign-in into another business than before, the local copy of the earlier business is removed, after a clear question when it has unsent work.

## Approving

Issuing a document, changing payment words, tax number or legal name, and approving a request from Claude each need the approval key. The app shows exactly what is approved, asks for the unlock, signs the text described in `contract/rules/approval.json` over the fingerprint that came from the server with what was shown, and sends it. The key of the command (`approval.key`) is made once for each tap and used again for every repeat of that tap.

- `use_web_page`: this device has no approval key. Open the page from the answer in the browser, then sync.
- `changed_elsewhere`: load the fresh copy and show it. Never sign a fingerprint that was not on the screen.
- `confirm_details`: payment or tax details changed lately. Show them with a tick box, then send `details_confirmed`.
- An issue is sent at once and needs a signal. It never waits in the outbox, because the owner approved what was true at that moment. When its answer is lost, repeat the same request.

## The copy and the outbox

- Screens read only from the local database. Every edit is written there first, together with an entry in the outbox, in one transaction.
- The outbox is sent in order. Each entry ends in one of three ways: **saved**, **try later** (no signal, 429, 5xx, with growing pauses), or **needs the owner** (`changed_elsewhere`, `removed_elsewhere`, `check_fields` and other 4xx). The last kind is parked and shown; entries about other records go on. Nothing is dropped silently. The owner can discard a parked entry after a question.
- Ids are made on the device (UUID). A create is sent with `version` 0, a change with the version it was made on. While an older entry for the same record waits, a newer edit replaces its body. When the older entry is refused, both become one parked entry with the newest content, so that correcting it and trying again works.
- A form or sheet remembers the version it was opened on. When another device changed the record meanwhile, saving leads to the two-versions screen, not to a silent overwrite.
- "Sign out and remove the copy" first stops a running sync. A copy without a known owner is never used for another account.
- Files are sent first, then the note that names them. A photo is made smaller (longest side 2,000 pixels, JPEG) and its location is taken out before it is saved. A file stays on the device until the server has it and its note is answered.
- `GET /changes?after=<cursor>&generation=<known>` gives pages until `more` is false. The cursor is sent back exactly as it came. It is negative while a first load runs; never compare it or count with it. A first load that is not finished within a day starts again from 0. A record with a waiting local edit is not overwritten: the server's copy is kept beside it.
- `reload: true` or a new `generation`: start again from 0 **into a new copy**. After a restore (`restored_counter` is not null) compare first: a record that this device got with a `change` above `restored_counter` is newer than the backup. The server may have lost it, or may hold an **older state** of it. Both are sent back, never dropped silently. Customers, prices and drafts that are missing go through the outbox as new; an edit that is missing goes as an edit, or as a conflict when it was also changed since. Lines keep the price they had, and an invoice draft that is sent again names its `from_quote_id`. Issued documents that the server lost **or holds as a draft** go to `/restore/documents` (an invoice with its `from_quote_id`), marks to `/restore/marks`, a mark that was taken back as `undo`, and a mark that differs as the one this device holds. Changed business details are kept as a conflict; nothing is issued while a lost change of payment, tax or legal-name details waits. The server refuses to issue a draft while the same paper, or the quote of a returned invoice draft, waits for the owner (`missing`: `restore_check_open`). An invoice draft may come back before its quote: `from_quote_id` is then empty until the quote is taken back. Taking a document back is like issuing it: `GET /restore` gives the whole `document` of each check and its `fingerprint`. Show all of it, then sign with command `restore` and the check's id as the target, and send it as `approval`. A mark needs no signature. A device without an approval key gets `use_web_page` with the address `/restored/<check id>`. After each sign-in, and when the app starts, `/changes` is asked before anything of the outbox is sent, so that a restore is noticed first (a restore ends all sign-ins). A record at or below `restored_counter` that is missing was removed on purpose. Then the new copy takes the place of the old one.
- When to sync: at start, after each saved entry, when the signal comes back, when the owner pulls or presses refresh, and every 5 seconds with growing pauses up to 60 while a note is being read, a message is being written or a PDF is being made. There is no push.

## Screens

| Screen | Shows | Actions |
|---|---|---|
| Welcome | what the app does, and that AI is used only after the owner agrees | sign in |
| Jobs (start, Android) | notes and drafts, newest first, with their state; a banner for things that need the owner | big **Speak a note** button at the thumb; type a note; take a photo |
| Note | timer, level, stop; photos; typed text; customer (optional) | save. Saved on the device at once, also when the app is closed by Android |
| Documents | quotes, invoices and credit notes; filters open, drafts, unpaid, all; search | new quote, new invoice |
| Draft | customer, title, lines with amounts, sums, notes; for AI drafts what was heard, matched and unsure, and "made by AI" | edit a line in one tap, add from the price list or by hand, take the newer list price, use the AI suggestion, "this draft was wrong", **Look and issue** |
| Issue | the whole paper as it will be, from the server's copy: both names with all their details, the tax number, every line, sums, dates, notes, payment words and terms; warning when details changed; the letters that cannot be printed (`cannot_print`) | **Issue** with the unlock |
| Issued document | number, state, dates, the PDF | share, open or save the PDF, write a message, accepted, declined, paid, undo, make invoice, credit note |
| Message | the text, which can be edited, and "AI wrote this" when it did | share with the device's own function, then "I sent it" |
| Customers | list and search | add, change, remove |
| Price list | items with unit, price and tax rate; tax rates | add, change, remove |
| Reminders | quotes without an answer, invoices past their date | open, write a message |
| Requests | what Claude asks for, with every detail | approve with the unlock, refuse |
| Activity | who did what, from the server | older lines |
| Needs you | parked entries, both versions of a conflict, restore checks, missing numbers | keep mine, take theirs, discard; confirm the last numbers; decide on each document, with the unlock when a document is taken back |
| Settings | business details, reminders, AI on or off with what goes to which company, devices, recovery, export, account page, removal, privacy, help, version, licenses | sign out |

## States every screen can show

Empty, loading, no signal ("saved on this device"), sending, uploads paused, storage low, needs you, removed elsewhere, draft not ready, AI not sure, AI off or paused with the reason, limit reached, two versions, suggestion on your own draft, sum not final (a preview made on the device, until the server answers), list price changed, details changed, PDF being made, file missing, confirm your last numbers, please check these documents, permission refused, signed out, update needed (426: nothing is sent, everything stays), and an unknown problem with the server's own words.

## Rules for the user's safety

- A sum that the device worked out is marked "not final" until the server confirms it. The device's rule passes `contract/rules/totals.json`.
- Typed numbers are read as `contract/rules/typed.json` says, also with a decimal comma. What cannot be read for certain is refused with a word about it, never guessed.
- Buttons for a document follow `contract/rules/states.json`, the color of its state `contract/rules/tones.json`: green went well, amber waits for somebody, grey is over. The web page follows the same cases.
- AI is asked for only after the owner read what is sent to which company (from `/config`) and agreed. Without it everything else works.
- An AI draft is marked as made by AI until it is issued.
- Nothing is sent to a customer by the app itself. The share function of the device opens, and the owner sends.
- Text from customers, notes and other devices is shown as plain text, never as links or markup.
- Tokens and business content are never written to a log and are kept out of cloud backup and device transfer.
- Removing the business opens the account page in the browser. The app never asks for the password.

## Words

Short and direct, British English, the same in all apps: "Speak a note", "Saved on this phone", "Look and issue", "Issue", "Needs you", "Made by AI. Check every line.", "Not final yet", "Keep mine", "Take theirs". A button says what happens. An error says what to do next.

## Must hold

- Android: works with TalkBack, at 200% text size, turned and resized, with touch targets of at least 48 dp. Killing the app, a restart or days without signal lose nothing. A refused permission never blocks the rest.
- iPhone: works with VoiceOver, at the largest text size, turned, with touch targets of at least 44 points. Ending the app, a phone call during a recording, a restart or days without signal lose nothing that was a note, a draft or a recording.
- Windows: works by keyboard alone, with Narrator, in contrast themes, at 200% text scaling and in a window 360 pixels wide.

## What is different on the iPhone

- **When it syncs.** Only while the app is open, and for the short time that iOS gives when it is closed. What is unsent waits on the phone, and the app shows it.
- **Reminders** are planned 30 days ahead on the phone, each time the app is open. After 30 days without opening the app they stop.
- **A form that was not saved** (a customer, a price, business details) is lost when iOS ends the app in the background. Android brings it back. Notes, drafts and recordings are saved at every change on both.
- **A phone call** ends the recording. What was said until then is kept, and the app says so.
- **A phone on its side or with a short screen, with very large text, or on its side with the keyboard open:** the main buttons come after the list instead of staying below it, so that the list keeps its height.
- **The unlock** is Face ID, Touch ID or the passcode. Removing the passcode removes the approval key; then the web page is used.
- **Photos** come from Apple's picker, which needs no permission. A picture taken in the app does not go into the photo library.
- **The database, recordings and photos** are kept out of iCloud and computer backups.
