# Architecture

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
2. PostgreSQL row security guards the four tables with business data: connections, booking calendar, requests and activity. A transaction sees only the rows of one business. It is forced, so it also holds for the table owner.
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
