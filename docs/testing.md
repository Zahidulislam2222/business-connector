# Testing

293 automated tests run against a real PostgreSQL 18. HubSpot, Google and Stripe are replaced by stand-ins that can be slow, be down, lose answers or send rubbish on purpose, because the real services cannot be asked to fail.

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
| Apps (not released) | stolen token or code, copied and old proofs, another device; an approval fits one document once; what the apps are told matches the [contract](../contract/README.md) |
| Documents (not released) | sums and tax, numbers without gaps at the same moment, no change after issuing, also directly in the database |
| Notes and AI (not released) | hostile notes, invented prices, a failing AI company, spending cap with calls at the same moment, uploads that are slow, cut, too large or not what they claim |
| Restore (not released) | nothing lost silently, nothing doubled, nothing issued without the owner's yes |

A safety test counts only after it has been seen to fail: 20 rules of the live version were removed one at a time, and a test noticed each. For the new part it was 52 rules; four were not noticed at first and got a test.

## Also checked

| Check | Result |
|---|---|
| Real use, 21 December 2026 | from Claude against the live site: read the calendar and Stripe test account, added a customer and a booking after approval |
| Pages | every page in light and dark at 320 and 1280 pixels: no problem found by axe (WCAG 2.2 A and AA); approval by keyboard only |
| Server files | [`rehearse.sh`](../deploy/rehearse.sh): start, invite, 19 MB backup, trial and real restore, database restart, key change, removal of a business |
| Installation | first install, update, going back, damaged file, wrong web address and stopped database in a separate Ubuntu 24.04 container |
| Code | types (mypy strict), ruff, bandit, semgrep, gitleaks, pip-audit on every push to `main` and every pull request. Two are red on purpose until something outside changes: pip-audit, for a fault in Pillow that has no fix yet and sits in a part this server does not use; semgrep, for P-256 keys in a test helper, the kind of key that the secure chips of phones support |
| Review | three rounds by a separate AI reviewer that did not write the code; the first listed 16 points, all fixed |

The part for quotes, invoices and apps is checked on a PC only: a separate AI reviewer first said "do not ship" and listed 25 points, which are fixed. How well the AI drafts: [scored test](../evals/README.md), with one mark missed. How it behaves with many users at once is not known yet.

## Repeat it

```sh
uv sync
docker run -d --name bc-test-db -e POSTGRES_PASSWORD=local-throwaway -p 127.0.0.1:55418:5432 postgres:18-alpine
export BC_TEST_ADMIN_URL=postgresql://postgres:local-throwaway@127.0.0.1:55418/postgres
uv run pytest
uv run ruff check . && uv run mypy && uv run bandit -q -r api connector intake paperwork server design evals tests && uv run pip-audit
bash deploy/rehearse.sh
```

The tests make and remove their own database. The rehearsal uses its own names and ports and removes what it made.
