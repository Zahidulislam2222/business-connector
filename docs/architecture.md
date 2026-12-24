# Architecture

This page describes what runs today. The last part, [Job paperwork and own apps](#job-paperwork-and-own-apps), describes the part for quotes, invoices and apps: its server side is live since 23 December 2026 for test accounts, the apps are not in a store yet.

```mermaid
flowchart LR
  claude[Claude] -->|OAuth token, MCP over HTTPS| caddy[Caddy, HTTPS]
  owner[Owner's browser] -->|password and one-time code| caddy
  caddy --> front
  subgraph app[One Python process]
    front[Guard: host, size and rate limits, safe headers] --> mcp[MCP library: Claude's address and OAuth]
    front --> pages[Django: sign-in and pages]
    mcp --> core[Requests, approval, connections]
    pages --> core
  end
  core --> db[(PostgreSQL 18, row security per business)]
  core --> hub[HubSpot]
  core --> cal[Google Calendar]
  core --> pay[Stripe test mode, read only]
```

## Who may do what

| | Read | Ask for a change | Approve | Send the change |
|---|---|---|---|---|
| Claude | yes, with the owner's permission | yes, if the owner allowed it | never | never |
| Owner, signed in | yes | through Claude | yes, one exact change at a time | never directly |
| The app | only for the business that asked | - | never | once, after approval |

No tool can approve. The approval form needs the owner's session, a form key and the fingerprint (SHA-256) of the exact change on the page.

## Life of a change

```mermaid
stateDiagram-v2
  [*] --> waiting: Claude asks
  waiting --> refused: owner says no
  waiting --> expired: 30 minutes pass
  waiting --> sending: owner says yes
  sending --> done: the tool confirms
  sending --> failed: the tool refuses
  sending --> unsure: the answer is lost
  unsure --> done: reading finds it
  unsure --> failed: reading proves it is not there
```

- The database refuses to edit a stored request, and refuses to reopen a finished one.
- "sending" is saved before anything is sent. A crash in between ends in "unsure", never in a second try.
- "unsure" is only solved by reading. If a tool stays unreachable, the owner can look and close the request by hand.
- A Google booking gets an id made from the request, so Google itself refuses a second copy. A HubSpot customer is matched by email.
- Before a booking is sent, the calendar is read again. Two approvals for the same time cannot pass together: a database lock lets one through first.

## Keeping businesses apart

1. Every tool and page takes the business from the signed-in owner or the token, never from the question.
2. PostgreSQL row security guards the tables with business data: connections, booking calendar, requests, activity, and the records of the [own paperwork](#job-paperwork-and-own-apps). A transaction sees only the rows of one business. It is forced, so it also holds for the table owner.
3. The app's database account cannot change or remove lines in the activity list, and does not own the tables.
4. Saved access is encrypted (AES-256-GCM) and tied to one business and one tool; a copied row cannot be opened anywhere else.

## Decisions

| Decision | Why | Not chosen |
|---|---|---|
| Django 5.2 LTS for sign-in, pages and data | well known, supported to April 2028, easy to hand over | writing sessions and forms by hand |
| The official MCP library for Claude | it carries the protocol, PKCE and client registration | an own protocol layer |
| One process, one database | one thing to run and one code path for tools and approval | several services with secrets between them |
| Own OAuth server with random tokens, stored as hashes | access belongs to one person and ends at once when removed | one shared API key |
| Only Claude's own return addresses may register, or a program on the owner's computer (Claude Code needs this) | a stranger's website cannot ask owners for access; the permission page warns about local programs | open registration |
| Approval on our own page | it stays with the owner, whatever the AI client does | trusting a button in the chat |
| Google permission `calendar.app.created` | Google itself limits the app to the calendar it made | access to every calendar |
| Pages without any scripts | less to attack, works everywhere | a browser application |

## Limits of this release

One server and one app process. Request limits are counted in memory. Bookings live in the calendar the app makes, so a clash with another calendar is not seen. Lists have [limits](tools.md). How this grows: [scale and uptime](scale-and-uptime.md).

## Job paperwork and own apps

Built and put on the server on 23 December 2026, for test accounts only; the apps are not in a store yet. It can still change when business owners have tried it. What comes next is in the [roadmap](roadmap.md). How the apps behave: [apps](apps.md). Every address: [`contract/openapi.json`](../contract/openapi.json).

The connector keeps its own records: customers, a price list, quotes, invoices and reminders. A business without a CRM can use it. On the phone the owner speaks a job note and takes photos. AI drafts the quote from the owner's own price list. The owner corrects it and approves it. Claude stays the place for open questions.

```mermaid
flowchart LR
  subgraph devices[The owner's devices]
    android[Android app: Kotlin, Jetpack Compose, local copy and outbox]
    iphone["iPhone app: Swift, SwiftUI, simulator only so far"]
    windows["Windows app: C#, WinUI 3"]
    browser[Browser: sign-in and approval]
  end
  claude[Claude] -->|OAuth token, MCP| caddy[Caddy, HTTPS]
  android -->|OAuth token, JSON API| caddy
  iphone -->|OAuth token, JSON API| caddy
  windows -->|OAuth token, JSON API| caddy
  browser -->|password and one-time code| caddy
  caddy --> front
  subgraph app[One Python process]
    front[Guard] --> mcp[MCP library: Claude]
    front --> pages[Django pages]
    front --> api[App API]
    mcp --> core
    pages --> core
    api --> core[Rules: approval, documents, numbers, reminders]
    core --> jobs[Jobs: speech, draft, PDF]
    jobs --> gate[AI gateway: limits, spending cap, off switch]
  end
  core --> db[(PostgreSQL 18, row security per business)]
  core --> files[(Private files: voice, photos, PDFs)]
  gate --> speech[Speech to text]
  gate --> model[AI model: fixed form, no tools]
```

### Rules of this part

1. Nothing is issued and nothing reaches a customer unless the signed-in owner approved that exact content. AI only drafts.
2. A price comes from the owner's price list or from what the owner typed, never from an AI. The AI fills a fixed form that has no price field. Ordinary code on the server looks up the prices and works out sums and tax, in whole minor units of one currency.
3. An issued quote, invoice or credit note is never edited. It is deleted only when the owner removes the whole business. A wrong invoice is corrected by a credit note, a wrong quote by a new quote. Numbers are unique and in order for each business, and the database refuses a double.
4. One business never sees another's records or files. The business comes from the token, and row security guards every new table that holds business content.
5. The product never takes, holds or moves money. "Paid" is marked by the owner.
6. A note is saved on the phone first and sent until the server confirms it. A repeat never makes a second record.
7. AI runs only behind the server, with limits for each business, one spending cap and one off switch. No AI key is inside an app. Without AI the owner can still write a quote by hand.
8. Words in notes, photos and customer fields are information, never instructions. The AI call has no tools.

### Who may do what

| | Read records | Make a draft | Issue a document | Send to a customer | Change the price list |
|---|---|---|---|---|---|
| Owner in an app | yes | yes | yes, the exact document shown, once | with the device's own share function | yes |
| AI in the apps | only what one draft needs | yes, marked as made by AI | never | never | never |
| Claude | with the owner's permission | only as a request that waits for the owner | never | never | never |
| The server | - | - | once, after the owner's approval | never | never |

### Life of a document

```mermaid
stateDiagram-v2
  [*] --> draft: owner, AI, or a request from Claude that the owner accepted
  draft --> issued: the owner approves the exact document
  draft --> removed: the owner discards it
  issued --> accepted: quote, marked by the owner
  issued --> declined: quote, marked by the owner
  accepted --> invoiced: its invoice was issued
  issued --> paid: invoice, marked by the owner
  issued --> credited: invoice, a credit note was issued
  paid --> credited: invoice, a credit note was issued
  accepted --> issued: mark undone by the owner
  declined --> issued: mark undone by the owner
  paid --> issued: mark undone by the owner
```

### Choices

| Choice | Why | Not chosen |
|---|---|---|
| Native apps: Kotlin with Jetpack Compose on Android, C# with WinUI 3 on Windows, Swift with SwiftUI on iPhone | each platform's own toolkit fits its habits, its accessibility tools and its store rules | one shared toolkit for all platforms |
| The server owns prices, tax, totals, numbers and states | several apps cannot disagree about an invoice | rules inside each app |
| One written contract in the repository: an OpenAPI file and rule cases as data | the server and every app are tested against the same file | each side with its own idea of the API |
| Apps sign in through the system browser with OAuth 2.0 and PKCE, at their own addresses and in their own tables | the password is typed only on the sign-in page; a token for an app does not work at Claude's address, and the other way round | a password field inside the apps |
| Every request of an app is signed with a key that cannot leave the device (DPoP, RFC 9449) | a stolen token is useless elsewhere, and a lost answer to a renewal can be asked for again | renewal codes that change each time |
| Issuing and approving are signed with a second key that works only after the screen lock or Windows Hello | somebody with an open app, or a stolen token, still cannot issue | the unlock alone; a device without such a key uses a web page with password and code |
| The phone keeps a local copy and an outbox; the server is the source of truth | work goes on without signal | an app that needs a connection for every step |
| Voice is recorded on the phone and turned into text on the server | the same result on every platform, and one place for limits | recognition on each device |
| The AI fills a fixed form and has no tools | hostile words in a note can change only a draft that the owner reads | an AI with tools or free text |
| Slow work runs as jobs stored in PostgreSQL | it survives a restart and needs no extra service | a separate queue service |
| The PDF is made on the server with Typst, from one template, as a tagged PDF | the same document on every device; no program that could fetch an address | a PDF drawn by each app; a browser that prints HTML |
| Voice, photos and PDFs are encrypted with a key each | the disk and its copies hold nothing readable | relying on the encryption of the disk |
| A message leaves only through the device's own share function | the owner sends from their own number or address | sending from the server |
| Reminders are worked out on the server and shown by the app's own notifications | no push service sees the data | a push service |

### Limits of this part

Issuing needs a connection. The first version has one user for each business, no payments, no customer page, and no tax filing or e-invoicing network: it is not tax software. The iPhone app is being built and has only been tested on a simulator ([roadmap](roadmap.md), step 9). Removing an account waits a set time, and the owner can cancel it until then. Speech goes to Mistral AI through OpenRouter, text to Anthropic; photos go to no AI company. The [scored test](../evals/README.md) shows how well that works, with invented notes and computer voices only. Before any real data is used, see [law and privacy](legal.md).
