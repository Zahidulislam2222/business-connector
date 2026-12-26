# Business Connector

Ask Claude about your own customers, bookings and payments. It reads what you allow, and every change waits for your approval on a web page.

**Live:** [connect.mehzsolution.com](https://connect.mehzsolution.com), by invitation. An independent build by [MehZ Solution](https://mehzsolution.com), for test accounts and Stripe test mode only.

[Architecture](docs/architecture.md) · [Apps](docs/apps.md) · [Tools](docs/tools.md) · [Security](SECURITY.md) · [Law and privacy](docs/legal.md) · [Scale and uptime](docs/scale-and-uptime.md) · [Roadmap](docs/roadmap.md) · [Testing](docs/testing.md) · [Changes](CHANGELOG.md)

| Part | State on 26 December 2026 |
|---|---|
| Claude connection, approval pages, HubSpot, Google Calendar, Stripe test mode | live since 21 December, used from Claude with test accounts |
| Customers, price list, quotes, invoices, AI drafts on the server | live since 23 December, one full job done with made-up data |
| Android and Windows apps | built, tested and used with the live server (Android on an emulator, not yet on a real phone); not in a store yet |
| Real customer data | not accepted yet; [what must be done first](docs/legal.md) |
| iPhone app | built, tested on a simulator only; no real iPhone yet, not in the App Store |
| More people in one business, larger scale | planned, see the [roadmap](docs/roadmap.md) |

## What it does

| Ask Claude | It uses | Changes something? |
|---|---|---|
| Which customers have not paid? | Stripe test invoices | No |
| What is on my calendar tomorrow? | Its own booking calendar in your Google account | No |
| Who is Rahim? Any notes? | HubSpot contacts and notes | No |
| Book Rahim for Tuesday at 3 | Google Calendar | Only after you approve |
| Cancel a booking, add a customer | Google Calendar, HubSpot | Only after you approve |

No tool can approve a request, move money or message a customer.

## Quotes and invoices, with apps for Android and Windows

The server part is live since 23 December 2026, for test accounts. The apps are built and tested but not in a store yet. Speak or type a job note; AI turns it into a quote draft with items from your own price list; you check it, issue it with your screen lock and share the PDF. Then it becomes an invoice. Without signal you can record notes and write quotes by hand; the AI draft and issuing need a connection.

- Prices, tax, totals and numbers come from fixed rules on the server. AI has no place to put a price, and it can neither issue nor send.
- An issued document cannot be changed, not even by the app's own database account.
- Everything kept about your business can be downloaded at any time: tables as CSV files, PDFs, photos and voice notes. Passwords, keys, codes, your second contact and records you removed are left out.

![The Windows app: a list of one quote and one invoice, each with a stub that shows its state](docs/img/windows.png)

![The Android app: the list of documents, an issued invoice, and an example of how an AI draft looks that still needs a price](docs/img/android.png)

![The iPhone app on a simulator: the first page, an AI draft with a line that still needs a price, the quote before it is issued, and the paid invoice](docs/img/iphone.png)

The names, addresses and amounts in the pictures are made up.

How it is built: [architecture](docs/architecture.md#job-paperwork-and-own-apps). How well the AI does: [scored test](evals/README.md).

## How a change works

1. Claude calls a `request_...` tool. The exact change is stored and cannot be edited.
2. You open the link, sign in with password and authenticator code, and see every detail.
3. "Yes, do it" marks it approved in the database first, then sends it once.
4. If the provider's answer is lost, the request shows "Not sure yet". The app checks by reading. It never sends it twice.

## Parts

| Path | Purpose |
|---|---|
| `connector/tools.py` | What Claude can call |
| `connector/actions.py` | Requests, approval, sending once, checking |
| `connector/claude_access.py` | OAuth storage for Claude (the official MCP library runs the protocol) |
| `connector/accounts.py`, `views.py`, `templates/` | Owner sign-in and pages (Django) |
| `connector/connections.py`, `providers/` | HubSpot, Google Calendar, Stripe |
| `connector/settings.py` | Settings and limits you may want to change |
| `connector/models.py`, `migrations/` | Tables, row security, and the rule that a stored request never changes |
| `paperwork/` | Customers, prices, quotes, invoices, numbers, PDFs, export, removal |
| `intake/` | Notes, voice and photos, jobs, the AI gateway with its limits |
| `api/`, `contract/` | The API for the apps, their sign-in, and the written contract |
| `android/`, `windows/`, `ios/` | The apps |
| `design/` | Colors and sizes for the pages and all apps |
| `evals/` | The scored test of the AI |
| `server/` | Django settings and addresses, the front door, and how both parts run together |
| `deploy/` | Server files, backup and restore ([guide](deploy/README.md)) |

## How it runs

One Python process and one PostgreSQL database on a server in the EU. The apps and Claude use the same server; no app holds a secret or an AI key. `server/asgi.py` sends `/mcp` and the OAuth addresses to the official MCP library and everything else to Django 5.2 LTS. Both use the same code for tools and approvals.

## Run it on your computer

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker.

```sh
uv sync
docker run -d --name bc-test-db -e POSTGRES_PASSWORD=local-throwaway -p 127.0.0.1:55418:5432 postgres:18-alpine
export BC_TEST_ADMIN_URL=postgresql://postgres:local-throwaway@127.0.0.1:55418/postgres
```

Then `uv run pytest`. All checks: [testing](docs/testing.md). Rules for changes: [for developers](CONTRIBUTING.md). On a server: [server guide](deploy/README.md).

## Limits

- Test accounts only. No customer uses it yet, and no outside security test has been done.
- One app process. Request limits are kept in memory and reset on restart.
- Bookings live in one calendar that the app makes. Other calendars are not visible, so a clash with them is not seen.
- Lists have limits, see [tools](docs/tools.md).
- While the Google project is in testing, Google ends the calendar access after 7 days and the owner connects again.

## License

Published to be read and evaluated. All rights reserved, see [LICENSE](LICENSE).
