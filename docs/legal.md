# Law and privacy

Written for clients and developers. Checked on 21 December 2026 against the sources below. It describes engineering and responsibilities. It is not legal advice, and no certification or legal approval is claimed.

The live service is a free pilot, by invitation, for test accounts and test data. That keeps personal data of customers out of it. The table says what is in place now and what must be done before real customer data is used.

## Roles

When a business connects its own tools, the business normally decides why customer data is used (the "controller" in the EU), and MehZ Solution processes it for them (the "processor"), which [needs a written contract](https://www.edpb.europa.eu/sme-data-protection-guide/data-controller-data-processor_en). For the owner's own account (email, sign-in, activity list) MehZ Solution decides.

## Which rules matter

| Rule | When it matters | In place now | Before real customer data |
|---|---|---|---|
| EU GDPR ([text](https://eur-lex.europa.eu/eli/reg/2016/679/oj)) | people in the EU, or a business there | data kept to the minimum; encryption; list of all lookups; [privacy page](https://connect.mehzsolution.com/privacy); full removal command; EU server | written processor agreement; list of sub-processors; transfer terms for access from outside the EU; risk assessment; request procedure practised once |
| EU AI Act, Article 50 ([text](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-50)) | people talk to an AI system | the help and [terms](https://connect.mehzsolution.com/terms) say that Claude is an AI and can be wrong; the owner decides every change | check the role again if an own AI chat is ever added |
| California CCPA ([thresholds](https://privacy.ca.gov/laws-and-regulations/monetary-thresholds-in-the-ccpa/), [guide](https://oag.ca.gov/privacy/ccpa)) | a customer above the limits, such as USD 26,625,000 yearly revenue (USD 28,488,750 from 1 January 2027) or data of 100,000 residents or households | nothing is sold or shared for advertising | service-provider terms in the contract |
| EU Cyber Resilience Act ([page](https://digital-strategy.ec.europa.eu/en/policies/cyber-resilience-act)) | products with digital elements sold in the EU; reporting since 11 September 2026, main duties from 11 December 2027 | private reporting, supported release, dependency checks | decide with a lawyer whether this hosted service is covered |
| Bangladesh Personal Data Protection Act 2026 ([register](https://bdlaws.minlaw.gov.bd/act-1692/act-chapter-print-2693.html)) | MehZ Solution works from Bangladesh | same protections | check the duties and rules then in force |
| Google user data policy ([policy](https://developers.google.com/terms/api-services-user-data-policy)) | every user of Google data | narrowest calendar permission; no advertising, no sale, no AI training | Google's review of the app |
| Card rules (PCI DSS) | whoever handles card numbers | no card number is read, shown or stored; Stripe keeps them | stays so |

Health, children's and government data are outside the scope of this service.

## Rights and how they work here

| A person asks to | What happens |
|---|---|
| see or receive their data | the owner sees requests and activity in the app; a full copy is prepared on request, within one month |
| correct it | the owner corrects customers and bookings in their own tools |
| delete it | [`remove-business.sh`](../deploy/remove-business.sh) removes the business, its access, requests and activity; backups lose it within 14 days |
| stop the use | disconnecting a tool deletes its saved access at once |

After a backup is restored, removals made since that backup are repeated before owners return.

## If data is lost or seen by a stranger

1. Stop the cause: remove access, change keys (`reseal`), keep the evidence.
2. Find out what, whose and since when, from the activity list and the server log.
3. Tell the affected businesses without undue delay. A controller in the EU [normally has 72 hours](https://www.edpb.europa.eu/sme-data-protection-guide/data-breaches_en) to tell its authority.
4. Write down the cause and the fix, and add a test that would have caught it.

## Accessibility

The pages are built and tested against WCAG 2.2 AA with automatic checks and by keyboard. That supports duties such as the European Accessibility Act but is not an audit.
