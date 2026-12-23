# Security

## Report a problem

Please report it privately: open the **Security** tab of this repository and choose **Report a vulnerability**. Do not open a public issue.

Say what you found, how to repeat it and what it allows. Please use only your own account, do not read or change other people's data, and do not run load or denial-of-service tests against the live site.

| Step | Target |
|---|---|
| We confirm that we received it | 3 working days |
| First assessment | 10 working days |
| Fix for a serious problem | 30 days, sooner if it is being used |
| Public note | together with you, after the fix |

Good-faith research inside these rules is welcome. Only the newest release is supported.

## What is protected

| Threat | Control |
|---|---|
| The AI misunderstands or is tricked | it can only ask; the owner approves one exact change on a separate page |
| Orders hidden in a customer note | outside text is passed on as information; no tool can approve |
| The change is altered after approval was shown | fingerprint checked at approval; the database refuses edits to a stored request |
| The same change made twice | saved before sending, sent once, unclear results are only read |
| One business sees another | business taken from the sign-in, plus forced row security in PostgreSQL |
| Stolen Claude token | valid for 60 minutes; stored as a hash; using an old renewal code twice ends the access |
| Guessed password | Argon2 hashing, one-time code, lock after 5 tries, limits for each address |
| Another website sends our forms | form keys, same-site cookies, checked origin |
| A stranger's app asks for access | only Claude's own return addresses may register, or a program on the owner's own computer, which the permission page warns about; PKCE is required |
| Database copy is stolen | saved access and authenticator keys encrypted with AES-256-GCM, bound to their place; keys are not in the database |
| Leaks through logs | the app writes no tokens, search words, internet addresses or invitation links; the web server keeps no access log and answers failed requests without logging them. Only an answer cut off halfway by a crash can leave its address and link in the web server's log |
| Stolen token of an app | works only together with a key that cannot leave the device; each request is signed and counts once |
| Somebody holds the unlocked phone | issuing, approving and changing payment details need the screen lock or Windows Hello again; the server checks that signature over the exact content |
| A tricked or wrong AI draft | the AI fills a form without a price, has no tools and cannot issue or send; messages with a web address, a phone number or a foreign figure are thrown away |
| Harmful uploads | only JPEG and M4A, checked by content and size; stored encrypted under random names and given only to the same business; photos that say where they were taken are refused |
| An issued invoice is altered | the database refuses it, also from the app's own account |
| Server break-in through the app | runs without root, read-only files, no extra rights, no route to the database from outside |
| Bad dependency | exact versions with hashes, scanners on every push to `main` and every pull request. One published fault without a repaired version is skipped for now, with the [reason](docs/testing.md#also-checked) |

## Keys

On the server, secrets live only in root-only files. They are never in this repository; its whole history is scanned. Encryption keys can be changed without locking owners out; the app restarts twice: new key first, `reseal`, remove the old one.

## Known limits

- One server, and backups are still on that server. A break-in at the hosting company, or loss of the whole server, is outside these controls until copies are kept elsewhere.
- On a PC, another program of the same Windows user could use the app's stored sign-in. It still cannot issue or approve without Windows Hello.
- A pasted Stripe or HubSpot key can do what its owner allowed. The page recommends the narrowest one.
- No outside security test has been done yet; it is on the [roadmap](docs/roadmap.md). The reviews so far were made by a separate AI reviewer that did not write the code, not by a security company.
