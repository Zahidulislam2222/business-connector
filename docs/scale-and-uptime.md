# Scale and uptime

Three words are used strictly here. **Measured**: a run described below. **Target**: a goal. **Planned**: designed, not built.

## Measured

Release 20261221-03 on a Linux copy with the live server's limits (1.5 CPU, 512 MB, PostgreSQL 18), 21 December 2026, 15 seconds for each row. All readers used one business and one Claude connection, with the limit of 120 calls a minute raised for the test. Every reader asks again as soon as an answer arrives. HubSpot, Google and Stripe were local stand-ins, so their own waiting time is not included.

| Readers at once, without a pause | Answers per second | Half answered within | 95% answered within | Errors |
|---|---|---|---|---|
| 20 | 101 | 0.20 s | 0.24 s | 0 |
| 50 | 87 | 0.45 s | 1.6 s | 0 |
| 100 | 64 | 1.2 s | 4.7 s | 0 |

The app used 103 MB of memory. The target of one second for 95% holds at 20 readers and not at 50. Real people pause: at one question a minute, 100 answers a second would serve about 6,000 people. That is an estimate, not a test.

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

## Planned design for that size

```mermaid
flowchart TB
  people[Claude and browsers] --> edge[Global edge: HTTPS, pages, attack protection]
  edge --> lb[Load balancers in each region]
  lb --> apps[Many equal app processes, scaled by demand]
  apps --> shared[(Shared store: limits, locks, short cache)]
  apps --> pool[Connection pooling]
  pool --> shards[(PostgreSQL groups, split by business, each with standbys)]
  apps --> queue[Queue per tool and business]
  queue --> workers[Workers: send once, check, renew access]
  workers --> tools[HubSpot, Google, Stripe]
```

| Today | Change needed to grow |
|---|---|
| The Claude address keeps no session | already fits many processes |
| Row security and a business id on connections, bookings, requests and activity | fits splitting by business; sign-in and token tables still need a business id |
| Requests are sent once, whatever process handles them | designed for it; tested with approvals at the same moment in one process |
| Limits and renewal locks in memory | move to a shared store |
| Checking of unsure changes inside the app | move to workers with a queue |
| Activity list in one table | monthly partitions, archive, retention limit |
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
| **99%** | about 7 hours 18 minutes | **the target for one server, now** |
| 99.9% | about 44 minutes | target from stage 2, with a standby |
| 99.95% | about 22 minutes | target from stage 3, three zones |

- **Measuring:** an [outside check](../.github/workflows/uptime.yml) looks at the live site about twice an hour: app and database answer, Claude's address asks for a sign-in, certificate valid for 14 more days. GitHub sends an email when it fails. A percentage is published only after 30 full days.
- **Error budget:** if a month's allowance is used up, new features wait and reliability work goes first ([the idea](https://sre.google/sre-book/embracing-risk/)). A change made twice or data shown to the wrong business has no allowance at all.
- **Recovery targets:** at most 24 hours of data lost, back within 4 hours. The restore itself is rehearsed; the 4 hours are a target. Loss of the whole server is not covered until copies are kept elsewhere (roadmap, step 1).
- **During a tool's outage:** reading gives a clear message, other tools keep working, and unsure changes are checked when it returns.
