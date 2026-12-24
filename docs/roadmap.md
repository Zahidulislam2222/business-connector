# Roadmap

Steps 3 to 7 are built but not finished, as explained below. Everything else on this page is planned. What exists today is in the [change list](../CHANGELOG.md). Order matters more than dates; no date is promised.

The plan changed on 22 December 2026. The connector gets its own records and its own apps, so that a business without a CRM can use it: customers, a price list, quotes, invoices and reminders, with an Android app and a Windows app. How it works: [architecture](architecture.md#job-paperwork-and-own-apps).

On 23 December 2026 the owner chose to build steps 3 to 7 at once, before the talks of step 2. So they are built and tested, and the server part is live for test accounts. None of them counts as done: the talks can still change them, and the last column still has to be met.

| Step | What | Why | Done when |
|---|---|---|---|
| 1 | Ready for a first customer: processor agreement, legal review, backups copied off the server, Google's app review. A second outside check that really looks every few minutes. The privacy and terms pages already name the new records and the companies that process voice and text for the AI drafts; a lawyer still has to review both pages | real customer data needs it | each row in [law and privacy](legal.md) that names a duty before real customer data has proof |
| 2 | Design with business owners: talks with owners of small service businesses, then a clickable design of the main flow tried by five of them | build what owners need, the way they work: one hand, no signal, in a hurry | the pass mark written before the talks is met, and every main screen has all its states |
| 3 | Own records on the server: customers, price list, quotes, invoices, credit notes, reminders and export, behind one written contract for the apps | a business without a CRM can use the product, and several apps cannot disagree about an invoice | every rule has a test that fails when the rule is removed; two invoices issued at the same moment get two numbers |
| 4 | AI drafts: a spoken job note becomes a draft quote, with prices only from the owner's own price list. Photos are used for the draft only if a trial shows that they help | the paperwork gets done on site, not at night | a fixed test set is passed with pass marks written before the test; hostile words in a note change nothing but a draft |
| 5 | Android app (Kotlin, Jetpack Compose): notes without signal, review, issue, share, reminders | the phone is where the work happens | works with TalkBack and large text; nothing is lost without signal; the closed test is finished |
| 6 | Windows app (C#, WinUI 3): the office side | price list, review, printing and export are easier on a PC | works by keyboard and with Narrator; installs and updates as a package |
| 7 | Claude reads the new records and can ask for a draft quote | one question in Claude covers quotes and invoices too | same approval rules and same tests as today's tools |
| 8 | First businesses in daily use, with Stripe live mode still read only | learn from real work | 30 days without a wrong or double change or document, 99% uptime measured |
| 9 | iPhone app (Swift, SwiftUI). Planned on 24 December 2026, not started; building waits for the talks of step 2, and may then begin before step 8 | owners who use an iPhone | it passes the same rule cases as the other apps; works with VoiceOver and the largest text size; nothing is lost without signal; a whole job was done on a real iPhone, not only on a simulator |
| 10 | More than one process, a shared store, files in object storage | updates without a stop, first growth stage | stage 1 in [scale and uptime](scale-and-uptime.md) is proven |
| 11 | More people in one business, with roles such as "may ask" and "may approve" | teams | tests for every role and page |
| 12 | HubSpot by its own sign-in page instead of a key; the own customer list and HubSpot joined | easier for many customers | a customer connects without help |
| 13 | Moving a booking, adding a note, working hours and services | the most natural next questions | same approval rules, same tests |
| 14 | More tools, chosen by customers, such as Outlook or QuickBooks | other businesses use other tools | each tool passes the same fault tests |
| 15 | Pages and apps in Bangla and other languages | owners who do not work in English | reviewed by a native speaker |
| 16 | Independent security test | proof for larger customers | no open serious finding |
| 17 | Growth stages 2 to 4, up to 1,000,000+ people at once | scale | the proof listed for each stage |

Real customer data waits for step 1.

## What will not change

- The AI never approves.
- Each change is exact, approved once and sent once.
- No moving of money without a new design, a new review and the owner's clear wish.
- No sale of data, and no training of AI with it.
