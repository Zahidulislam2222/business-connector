# Law and privacy

Written for clients and developers. Checked on 21 and 22 December 2026 against the sources below; what the service does was updated on 23 December 2026. It describes engineering and responsibilities. It is not legal advice, and no certification or legal approval is claimed.

The live service is a free pilot, by invitation, for test accounts and test data. That keeps personal data of customers out of it. The table says what is in place now and what must be done before real customer data is used.

## Roles

When a business connects its own tools, the business normally decides why customer data is used (the "controller" in the EU), and MehZ Solution processes it for them (the "processor"), which [needs a written contract](https://www.edpb.europa.eu/sme-data-protection-guide/data-controller-data-processor_en). For the owner's own account (email, sign-in, activity list) MehZ Solution decides.

## Which rules matter

| Rule | When it matters | In place now | Before real customer data |
|---|---|---|---|
| EU GDPR ([text](https://eur-lex.europa.eu/eli/reg/2016/679/oj)) | people in the EU, or a business there | data kept to the minimum; encryption; list of all lookups; [privacy page](https://connect.mehzsolution.com/privacy); full removal command; EU server | written processor agreement; list of sub-processors; transfer terms for access from outside the EU; risk assessment; request procedure practised once |
| EU AI Act, Article 50 ([text](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-50)) | people talk to an AI system | the help and [terms](https://connect.mehzsolution.com/terms) say that Claude is an AI and can be wrong; the owner decides every change; drafts made by our own AI part are marked, see [below](#own-records-ai-drafts-and-apps) | check the role again if an own AI chat is ever added |
| California CCPA ([thresholds](https://privacy.ca.gov/laws-and-regulations/monetary-thresholds-in-the-ccpa/), [guide](https://oag.ca.gov/privacy/ccpa)) | a customer above the limits, such as USD 26,625,000 yearly revenue (USD 28,488,750 from 1 January 2027) or data of 100,000 residents or households | nothing is sold or shared for advertising | service-provider terms in the contract |
| EU Cyber Resilience Act ([page](https://digital-strategy.ec.europa.eu/en/policies/cyber-resilience-act)) | products with digital elements sold in the EU; reporting since 11 September 2026, main duties from 11 December 2027 | private reporting, supported release, dependency checks | decide with a lawyer whether this hosted service is covered |
| Bangladesh Personal Data Protection Act 2026 ([register](https://bdlaws.minlaw.gov.bd/act-1692/act-chapter-print-2693.html)) | MehZ Solution works from Bangladesh | same protections | check the duties and rules then in force |
| Google user data policy ([policy](https://developers.google.com/terms/api-services-user-data-policy)) | every user of Google data | narrowest calendar permission; no advertising, no sale, no AI training | Google's review of the app |
| Card rules (PCI DSS) | whoever handles card numbers | no card number is read, shown or stored; Stripe keeps them | stays so |

Health, children's and government data are outside the scope of this service.

## Rights and how they work here

| A person asks to | What happens |
|---|---|
| see or receive their data | the owner sees requests and activity on the pages and can download everything under Account at any time: records, messages, Claude's requests, activity, devices and connections as CSV files, with PDFs, photos and voice notes. Passwords, keys, codes, the second contact and records that were removed are left out; details of a removed customer can still stand in issued documents, in Claude's requests and in checks after a restore. A test holds the download against every stored column |
| correct it | the owner corrects customers and bookings in their own tools, and own records in the apps; an issued document is corrected by a credit note or a new quote |
| delete it | the owner asks for it on the page `/account/remove`; access ends at once, everything is removed 7 days later unless the owner cancels, and backups lose it within 14 days after that. The operator can also run [`remove-business.sh`](../deploy/remove-business.sh) |
| stop the use | disconnecting a tool deletes its saved access at once |

After a backup is restored, removals made since that backup are repeated before owners return.

## If data is lost or seen by a stranger

1. Stop the cause: remove access, change keys (`reseal`), keep the evidence.
2. Find out what, whose and since when, from the activity list and the server log.
3. Tell the affected businesses without undue delay. A controller in the EU [normally has 72 hours](https://www.edpb.europa.eu/sme-data-protection-guide/data-breaches_en) to tell its authority.
4. Write down the cause and the fix, and add a test that would have caught it.

## Accessibility

The pages are built and tested against WCAG 2.2 AA with automatic checks and by keyboard. That supports duties such as the European Accessibility Act but is not an audit.

## Own records, AI drafts and apps

Live on the server since 23 December 2026, for test accounts and made-up data only; the apps are in no store. The rules were read on 22 December 2026 to see what [this part](architecture.md#job-paperwork-and-own-apps) must allow for. The first country is not chosen yet; they were read for the United Kingdom, the EU and the United States. The limits from the top of this page apply here too: this is engineering, not legal advice.

What changed: the first part of the service only passes data from the owner's own tools. This part stores customers, quotes and invoices itself, receives voice notes and photos, has the voice turned into text by Mistral AI through OpenRouter and sends the text to Anthropic, whose model drafts the quote. Photos go to no AI company. That adds duties.

| Point | What the rule asks | Answer | Before real customer data |
|---|---|---|---|
| Roles ([UK GDPR Article 28](https://www.legislation.gov.uk/eur/2016/679/article/28); the EU text says the same) | the business stays the controller; a processor works only on written instructions, under a written contract that names the data, the purpose, the security and every sub-processor | customer records are never used for our own purposes; quality is counted without content | the written contract and the list of sub-processors: hosting, AI model, speech to text |
| Telling people ([UK GDPR Article 13](https://www.legislation.gov.uk/eur/2016/679/article/13)) | people are told who uses their data, for what, for how long and who receives it | the privacy page and the terms name the new records, voice notes, photos, the companies that process them and the keep times | both pages reviewed by a lawyer |
| Access from Bangladesh, and an AI company in the United States ([UK GDPR Chapter V](https://www.legislation.gov.uk/eur/2016/679/chapter/V), [EDPB guide](https://www.edpb.europa.eu/sme-data-protection-guide/international-data-transfers_en)) | both are transfers to another country and need a legal ground, such as approved contract terms with a written risk check; Bangladesh is on no adequacy list | records stay on the EU server; the operator looks at content only to help an owner who asks; the support commands write a line into that owner's activity list, but a look straight into the database does not, so this rests on the operator's word until a second person or a separate log is in place; the AI gets only what one draft needs (the note and the names, other names and units of the price-list items without their prices; for a message, the customer's name, the business's name and the document's figures) and has no tools | transfer terms with each business and each sub-processor; the risk check |
| Voice notes and photos ([EDPB guidelines 02/2021](https://www.edpb.europa.eu/our-work-tools/our-documents/guidelines/guidelines-022021-virtual-voice-assistants_en)) | a recording can hold other people's voices; voice becomes a special kind of data when it is used to recognise a person | the owner speaks the note; voice is never used to recognise anyone; the voice file and the text heard from it are deleted after set times; a photo stays with its job until the owner removes it; location is removed from photos on the phone and checked again on the server | a short notice in the app and in the terms: do not record other people or health details, and do not photograph people |
| EU AI Act, Article 50, which applies since 2 August 2026 ([guidelines of 12 November 2026](https://eur-lex.europa.eu/eli/C/2026/6005/oj)) | whoever offers an AI application in the EU under its own name tells people that they deal with AI and marks generated content so that software can detect it; a plain transcription is exempt | every draft is marked as made by AI, for people and in the data; the owner is told at first use | decide with a lawyer how a drafted message must be marked when the owner sends it on; needed if the product is offered in the EU or its output is used there |
| UK invoices ([what they must include](https://www.gov.uk/invoicing-and-taking-payment-from-customers/invoices-what-they-must-include), [VAT Notice 700](https://www.gov.uk/guidance/vat-guide-notice-700)) | a unique number, both names and addresses, a description, supply date, invoice date, amounts and total; a VAT invoice adds a number in sequence, the VAT number, the tax point, for each line the unit price, quantity, rate and net amount, and the total VAT | numbers in order, guarded by the database; the paper carries these fields | the invoice layout checked by someone who knows that country's rules |
| Quotes to consumers at their home ([Consumer Contracts Regulations 2013, Schedule 2](https://www.legislation.gov.uk/uksi/2013/3134/schedule/2)) | the trader gives set information before the contract, such as the total price with taxes and the right to cancel | the owner's own terms are printed on the quote; the product writes no legal text by itself | decide whether to offer a reviewed standard text |
| Keeping records ([self-employed](https://www.gov.uk/self-employed-records/how-long-to-keep-your-records), [VAT](https://www.gov.uk/charge-reclaim-record-vat/keeping-vat-records)) | a self-employed person in the UK keeps records for at least 5 years after the 31 January deadline; VAT records for at least 6 years | issued documents are not deleted while the account lives; everything can be exported at any time; removing an account offers the export first and waits a set time in which the owner can cancel | - |
| Making Tax Digital ([digital records](https://www.gov.uk/guidance/use-making-tax-digital-for-income-tax/keep-digital-records)) | many self-employed people must keep digital records and send updates to HMRC with compatible software; data moves between programs by a digital link such as a CSV file, not by retyping | this product sends nothing to HMRC and is not tax software; its CSV export can be loaded into tax software | say so plainly in the apps and on the store pages |
| E-invoicing ([UK roadmap](https://www.gov.uk/government/publications/e-invoicing-implementation-roadmap/roadmap-for-e-invoicing-implementation), [EU](https://taxation-customs.ec.europa.eu/taxation/vat/vat-digital-age-vida_en)) | UK: from 1 April 2029 VAT invoices must be issued as e-invoices, and a PDF does not count; sales to consumers are excluded. EU: across borders from 1 July 2030, and some countries have their own rules already | PDF invoices only where a PDF is allowed; elsewhere quotes only | a new design before April 2029 |
| App stores | Google Play and the Microsoft Store ask for a privacy policy, a statement of the data that leaves the device, a way to delete the account, and a way to report AI content | part of the apps and of the account page | the store forms filled from the real data list |

Not read yet, or not confirmed: the rules of US states for quotes, deposits and subscriptions; whether a provider outside the UK needs a UK representative or pays the UK data protection fee, and whether it needs an EU representative once a business in the EU uses it; guidance on photos that show other people; the invoice rules of any country other than the United Kingdom.
