# Changes

Newest first. Each release is built from one commit; for earlier releases it is named here. 20261223-01 is commit 70c62bc.

## iPhone app, 26 December 2026

Tested on a simulator only: no real iPhone yet, and not in the App Store. The server's part is built but not released.

| | Before | Now |
|---|---|---|
| iPhone | planned | an app in Swift with the same work as on Android: notes by voice, text and photo, AI drafts, quotes, invoices, reminders, and work without a signal |
| Server | knows Android and Windows | also knows the iPhone app: its sign-in, its name on the account page, the file Apple asks for |
| Shared rules | two apps pass the same cases | three apps |

## 20261223-02

| | Before | Now |
|---|---|---|
| Download of your data | business records; message texts, notes on documents, details of Claude's requests, search words, devices and connections were missing | everything that is kept, except passwords, keys, codes, the second contact and removed records |
| A new kind of data | could be forgotten in the download | a test compares every stored column with the download, and fails until a new one is in it or left out for a written reason |
| Files and columns in the download | `business.csv`: `legal_name`; times: `when (UTC)` | `business.csv`: `legal name`; times: `when`, always UTC; new files for messages, requests, devices, connections, numbers and more |
| Color of a document's state | "Invoiced", "Declined", "Credited", an expired quote and an issued credit note differed between the apps | one shared rule for both apps and the web page |

## Look of the apps, 23 December 2026

Android and Windows only. What the apps do and the server are unchanged.

| | Before | Now |
|---|---|---|
| Lists of documents, and notes on the phone | plain outlined boxes | slips with a colored stub for the state |
| Draft on Windows | a stack of fields for each line | one paper with the lines as a table and the total |
| Finding documents on Windows | a list box | tabs: open, drafts, unpaid, all |
| First screen | text and a button | an example of a quote beside the sign-in |
| Narrow windows and dark mode | plain | the same new look |
| Opening a draft on Windows | the first button had the focus, so a stray Enter pressed it | the page itself has the focus |

Public documents, the same day: what is live is now said the same way on every page, the speed of the paperwork part is published, and the plan for growth covers files and AI.

## 20261223-01

The apps themselves are not in a store yet.

| | Before | Now |
|---|---|---|
| Customers | only from HubSpot | HubSpot, or an own list |
| Quotes, invoices, credit notes | none | made from the own price list, issued by the owner, as PDF |
| Job notes | none | spoken or typed, with photos; AI makes a draft |
| Apps | none | Android and Windows |
| Claude | 10 tools | 16: prices, quotes, invoices, follow-ups, and asking for a quote draft |
| Taking your data out | on request | a download with all business records, at any time |
| Deleting a business | the operator runs a command | the owner asks on a page; done after 7 days |
| A lost phone | a new link by email | recovery codes and a second contact |

## 20261221-04 (233bd5c), live 21 December 2026

| | Before | After |
|---|---|---|
| Terms | none | [terms page](https://connect.mehzsolution.com/terms) in plain words |
| Privacy page | what is kept | what is kept, why, how long, who receives it, and your rights |
| Deleting a business | by hand in the database | one command that first counts and then removes everything |
| Outside check of the live site | none | planned twice an hour; GitHub really runs it about every six hours |
| Server log | no size limit set | limited to 50 MB each for app and database |
| Failed requests while the app restarts | the web server could log their full address | answered with a short message, not logged |
| Internet addresses for the request limits | kept in memory until restart | forgotten after about a minute |
| Old backups | deleted after 15 to 16 days | deleted before they are 14 days old |
| Public documents | a short README | architecture, tools, security, law, scale and uptime, roadmap, testing |

## 20261221-03 (a5e4a47), live 21 December 2026

| | Before | After |
|---|---|---|
| Connecting HubSpot | a command-line tool and an app to publish | paste one key |
| Connecting Stripe | restricted test keys only | any test key, with advice to use a restricted one |
| A refused key | "no longer accepts the saved access" | "did not accept this key" |

First real use from Claude: calendar and Stripe test account read, one customer and one booking added after approval.

## 20261221-01 (89bfc67), live 21 December 2026

First release on the server. Between the first complete version and this one, two reviews by a separate AI reviewer led to these changes:

| | Before | After |
|---|---|---|
| Ten pages opened at the same moment | all failed | 40 at once all open |
| Safety rules without a test that notices | 9 | 0 |
| Backup of a larger database | stopped with an error | made, read back and restored |
| Invitation link | could reach the server log | masked |
| A database restart | the first pages failed | broken connections are replaced |
| Changing the encryption key | locked owners out | owners keep their access; the app restarts twice |
