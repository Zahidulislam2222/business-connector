# Testing

301 automated tests run against a real PostgreSQL 18. HubSpot, Google and Stripe are replaced by stand-ins that can be slow, be down, lose answers or send rubbish on purpose, because the real services cannot be asked to fail.

| Area | Examples |
|---|---|
| Approval | wrong, late, changed or repeated approvals; two approvals for the same time; details altered inside the database |
| Sending once | answers lost before and after the work was done; a crash; a tool that is down or too slow |
| Separation | another business's requests, customers and activity; the same checks directly in the database |
| Hostile text | orders hidden in customer notes stay plain text |
| Sign-in | guessing, code used twice, unused session, stolen token, other sites sending forms |
| Keys | live Stripe keys refused; refused or deleted keys; changing the encryption key |
| Privacy | invitation links never in the log; removing a business removes everything |
| Load | 40 pages at once; slow tools do not block other owners |
| Apps | stolen token or code, copied and old proofs, another device; an approval fits one document once; what the apps are told matches the [contract](../contract/README.md) |
| Documents | sums and tax, numbers without gaps at the same moment, no change after issuing, also directly in the database |
| Notes and AI | hostile notes, invented prices, a failing AI company, spending cap with calls at the same moment, uploads that are slow, cut, too large or not what they claim |
| Restore | nothing lost silently, nothing doubled, nothing issued without the owner's yes |

A safety test counts only after it has been seen to fail: 20 rules of the live version were removed one at a time, and a test noticed each. For the new part it was 52 rules; four were not noticed at first and got a test.

## The apps

| App | Automated tests | Looked at |
|---|---|---|
| Android | 147: 45 for the rules, 102 for data, sync, sign-in, screens and accessibility checks | light, dark, text at 200%, wide window; an emulator with Android 16, also without signal, with the app killed and after a power cut |
| iPhone | 139 for the rules, data, sync, sign-in and the parts that need a phone; and one whole job in the real app | three simulated phones: iOS 27, iOS 26, and a closed iPhone Duo; light, dark, the largest text, with the keyboard open, and turned (not the Duo). A simulator only |
| Windows | 238 for rules, data and sync, among them 11 against a running server | light, dark, 376 pixels wide, enlarged text |

Android and Windows did one full job against the live server on 23 December 2026, with made-up data: a typed note became an AI draft, the owner issued the quote and then the invoice with the device lock, and the PC and the phone emulator showed the same documents. After the new look of the same evening, the 11 tests against a running server were not repeated, because nothing in that part had changed.

The iPhone app has not met the live server. Its whole job runs against our own server on the same Mac, with stand-ins for the outside services and for the AI: sign-in with password and code, a typed note, the AI draft, a quote issued, an invoice, paid. On the way Apple's accessibility check looks at each main screen. Where it doubts the contrast of words, the contrast is measured in the picture; so is the clock beside the page on a closed iPhone Duo, which iOS sometimes leaves black for some seconds ([known fault](../ios/README.md)); up to seven such pictures do not fail the test. What Apple's check cannot tie to a part of the screen, and its remark that text sizes are "partially" supported, do not fail the test; the pictures are looked at instead. How to run it: [iPhone guide](../ios/README.md).

Not tried yet: a real Android phone, any iPhone at all, an iPhone Duo that is open or turned, VoiceOver, TalkBack and Narrator by ear, an installed store package, and people who run such a business.

## Also checked

| Check | Result |
|---|---|
| Real use, 21 December 2026 | from Claude against the live site: read the calendar and Stripe test account, added a customer and a booking after approval |
| Pages | every page in light and dark at 320 and 1280 pixels: no problem found by axe (WCAG 2.2 A and AA); approval by keyboard only |
| Server files | [`rehearse.sh`](../deploy/rehearse.sh): start, invite, 19 MB backup, trial and real restore, database restart, key change, removal of a business |
| Installation | first install, update, going back, damaged file, wrong web address and stopped database in a separate Ubuntu 24.04 container |
| Code | types (mypy strict), ruff, bandit, semgrep, gitleaks, pip-audit on every push to `main` and every pull request. Before a commit semgrep also reads the tests; there it names one thing that stays on purpose: P-256 keys, the kind that the secure chips of phones support |
| Known fault in a package | Pillow 13.0.0, CVE-2026-137940, published on 22 December 2026, has no repaired version yet. It needs `ImageMath` and a crafted TIFF; this server opens only JPEG and does not use `ImageMath`. So the check skips this one fault, and the next push or pull request turns red once a repaired version is out or the code starts to use that part |
| Review | three rounds by a separate AI reviewer that did not write the code; the first listed 16 points, all fixed |

The part for quotes, invoices and apps was checked on a PC before its release: a separate AI reviewer first said "do not ship" and listed 25 points, which are fixed. How well the AI drafts: [scored test](../evals/README.md), with one mark missed. Speed with many users at once: [scale and uptime](scale-and-uptime.md#measured).

## Repeat it

```sh
uv sync
docker run -d --name bc-test-db -e POSTGRES_PASSWORD=local-throwaway -p 127.0.0.1:55418:5432 postgres:18-alpine
export BC_TEST_ADMIN_URL=postgresql://postgres:local-throwaway@127.0.0.1:55418/postgres
uv run pytest
uv run ruff check . && uv run mypy && uv run bandit -q -r api connector intake paperwork server design evals tests && uv run pip-audit --ignore-vuln CVE-2026-137940
bash deploy/rehearse.sh
```

The tests make and remove their own database. The rehearsal uses its own names and ports and removes what it made.
