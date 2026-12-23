# Scale and uptime

Three words are used strictly here. **Measured**: a run described below. **Target**: a goal. **Planned**: designed, not built.

## Where it stands

| | Today | Goal | State |
|---|---|---|---|
| People at the same time | 20 without a pause, measured on a PC and on a copy, not on the live server | 1,000,000+ | planned, in the [stages](#stages-and-what-must-be-proven-at-each) below |
| Uptime | 8 outside checks since 21 December 2026, none failed | 99% | target; a percentage needs 30 full days |
| Servers | one, in the EU | several regions | planned |
| Customers | none yet, test accounts only | - | waits for [law and privacy](legal.md) |

## Measured

### Questions from Claude

Release 20261221-03 on a Linux copy with the live server's limits (1.5 CPU, 512 MB, PostgreSQL 18), 21 December 2026, 15 seconds for each row. All readers used one business and one Claude connection, with the limit of 120 calls a minute raised for the test. Every reader asks again as soon as an answer arrives. HubSpot, Google and Stripe were local stand-ins, so their own waiting time is not included.

| Readers at once, without a pause | Answers per second | Half answered within | 95% answered within | Errors |
|---|---|---|---|---|
| 20 | 101 | 0.20 s | 0.24 s | 0 |
| 50 | 87 | 0.45 s | 1.6 s | 0 |
| 100 | 64 | 1.2 s | 4.7 s | 0 |

The app used 103 MB of memory. The target of one second for 95% holds at 20 readers and not at 50. Real people pause: at one question a minute, 100 answers a second would serve about 6,000 people. That is an estimate, not a test.

### Paperwork for the apps

The code of release 20261223-01 on a PC that was about 60% busy with other work, 23 December 2026, PostgreSQL 18, a stand-in for the AI.

| People at once, without a pause | Answers per second | 95% of reads within | 95% of writes within | Errors |
|---|---|---|---|---|
| 20 | 67 | 0.476 s (goal 0.5 s) | 0.516 s (goal 0.8 s) | 0 |

An earlier run, while the same PC was overloaded, took 1.5 to over 4 seconds. It has not been measured on the live server, and more than 20 people have not been tried.

With the real AI, a draft from a typed note took under 1.5 seconds in half of the runs and under 3.3 seconds in 95% ([scored test](../evals/README.md)). That is the AI's own time, without the way to the phone.

## The goal: 1,000,000+ people at the same time

Assumption for planning: each person asks one question a minute.

| | Average | Planned peak (2x) |
|---|---|---|
| Questions per second | 16,700 | 33,300 |
| App processes at the measured 100 per second | 167 | 333, or 500 with a third in reserve |
| New activity lines per day | 1.44 billion | needs partitions and a retention limit |
| Google Calendar requests, if one question in four reads it | 250,000 a minute | 500,000 a minute |

What decides whether this works is not only our code:

| Outside limit | Number | Consequence |
|---|---|---|
| [Google Calendar](https://developers.google.com/workspace/calendar/api/guides/quotas) | 10,000 requests a minute for the whole project, 600 for one user | the first real wall; needs a higher limit agreed with Google, and short-lived caching |
| [HubSpot](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines) | 100 to 190 requests in 10 seconds, search 5 a second, for each customer account | grows with the number of businesses; one busy business must wait its turn |
| [Stripe](https://docs.stripe.com/rate-limits) | 100 requests a second for each live account, 25 in test mode | same |
| Claude | the plan of each user | no cost or limit on our side |
| AI drafts (Anthropic, Mistral AI through OpenRouter) | limits and price of our own accounts; about USD 0.001 for a draft with speech | grows with every note: a million drafts a day would cost about USD 1,000 a day. Today one cap of USD 5 a month covers everybody |

## Planned design for that size

```mermaid
flowchart TB
  people[Claude, apps and browsers] --> edge[Global edge: HTTPS, pages, attack protection]
  edge --> lb[Load balancers in each region]
  lb --> apps[Many equal app processes, scaled by demand]
  apps --> shared[(Shared store: limits, locks, short cache)]
  apps --> pool[Connection pooling]
  pool --> shards[(PostgreSQL groups, split by business, each with standbys)]
  apps --> queue[Queue per tool and business]
  queue --> workers[Workers: send once, check, renew access]
  workers --> tools[HubSpot, Google, Stripe]
  workers --> ai[AI companies, behind one gateway with limits]
  apps --> objects[(Object storage: voice, photos, PDFs)]
  workers --> objects
```

| Today | Change needed to grow |
|---|---|
| The Claude address keeps no session | already fits many processes |
| Row security and a business id on connections, bookings, requests and activity | fits splitting by business; sign-in and token tables still need a business id |
| Requests are sent once, whatever process handles them | designed for it; tested with approvals at the same moment in one process |
| Limits and renewal locks in memory | move to a shared store |
| Checking of unsure changes inside the app | move to workers with a queue |
| Activity list in one table | monthly partitions, archive, retention limit |
| Voice, photos and PDFs on the server's disk, encrypted | object storage, before about 100 businesses or 50 GB |
| Drafts and PDFs made by two jobs at a time, kept in the database | separate workers; the jobs already survive a restart |
| Apps keep a copy and send later | already takes pressure off the server; needs a random wait, so that not all devices return at the same second after a stop |
| Document numbers in order for each business | fits splitting by business, because a number never crosses two of them |
| One region | customer data stays in the chosen region; EU first |

## Stages and what must be proven at each

No stage counts as reached until its test has been run and written down. Cost is agreed before each stage.

| Stage | People at once | Design | Proof needed |
|---|---|---|---|
| Now | tens | one server, one process | the table above |
| 1 | 1,000 | two or more processes, shared limits, copies of backups off the server | 1,000 people at one question a minute for an hour; a process stopped during the run; restore on a new server |
| 2 | 10,000 | separate database with a standby, workers and queue, connection pooling | switch to the standby during load; one tool down without slowing the others |
| 3 | 100,000 | automatic scaling in three zones, partitions, higher Google limit | loss of one zone; one very busy business does not slow others |
| 4 | 1,000,000+ | database groups by business, several regions, edge protection | full load for an hour, loss of a region, and a cost for each 1,000 people that the price covers |

## Uptime

| Goal | Allowed stop in a month | Fits |
|---|---|---|
| **99%** | about 7 hours 18 minutes | **the target for one server; not proven yet** |
| 99.9% | about 44 minutes | target from stage 2, with a standby |
| 99.95% | about 22 minutes | target from stage 3, three zones |

- **Measuring:** an [outside check](../.github/workflows/uptime.yml) looks at the live site: app and database answer, Claude's address asks for a sign-in, certificate valid for 14 more days. GitHub should send an email when it fails; that has not been tried yet. It is planned twice an hour, but in the first 42 hours GitHub started it only 7 times. With one start by hand that makes 8 checks; all 8 passed. That is too rare to prove 99%, so a checker outside GitHub that looks every few minutes comes first ([roadmap](roadmap.md), step 1). A percentage is published only after 30 full days with it.
- **Error budget:** if a month's allowance is used up, new features wait and reliability work goes first ([the idea](https://sre.google/sre-book/embracing-risk/)). A change made twice or data shown to the wrong business has no allowance at all.
- **Recovery targets:** at most 24 hours of data lost, back within 4 hours. The restore itself is rehearsed; the 4 hours are a target. Loss of the whole server is not covered until copies are kept elsewhere (roadmap, step 1).
- **If the server stops:** the apps keep working on their own copy. Notes and drafts wait on the device and are sent later. Issuing a document needs the server.
- **If the AI stops or its cap is reached:** the owner writes the quote by hand; everything else works.
- **During a tool's outage:** reading gives a clear message, other tools keep working, and unsure changes are checked when it returns.
