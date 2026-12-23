# Changes

Newest first. Each release is built from one commit; for earlier releases it is named here. 20261223-01 is commit 70c62bc.

## 20261223-01

The apps themselves are not in a store yet.

| | Before | Now |
|---|---|---|
| Customers | only from HubSpot | HubSpot, or an own list |
| Quotes, invoices, credit notes | none | made from the own price list, issued by the owner, as PDF |
| Job notes | none | spoken or typed, with photos; AI makes a draft |
| Apps | none | Android and Windows |
| Claude | 10 tools | 16: prices, quotes, invoices, follow-ups, and asking for a quote draft |
| Taking your data out | on request | a download with everything, at any time |
| Deleting a business | the operator runs a command | the owner asks on a page; done after 7 days |
| A lost phone | a new link by email | recovery codes and a second contact |

## 20261221-04

| | Before | After |
|---|---|---|
| Terms | none | [terms page](https://connect.mehzsolution.com/terms) in plain words |
| Privacy page | what is kept | what is kept, why, how long, who receives it, and your rights |
| Deleting a business | by hand in the database | one command that first counts and then removes everything |
| Outside check of the live site | none | about twice an hour, with an email when it fails |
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
