# Email rules by country (as built into `outreach.EMAIL_RULES`)

Generated from the code, so the table and the tool agree. This is a working summary for a first outreach test, **not legal advice**: have it reviewed before the first send. Countries not listed are treated as **consent required**, so the tool skips them.

| Country | Rule in the tool | What it means in practice | Legal basis noted in the code |
|---|---|---|---|
| United States (US) | `opt_out` | May email without prior consent; honour opt-outs | CAN-SPAM Act: no prior consent needed; truthful headers and subject, identify the message as an ad, give a valid postal address, honour opt-outs within 10 business days. |
| United Kingdom (GB) | `opt_out_corporate` | Companies only (not sole traders or individuals); opt-out in every message | PECR reg. 22 protects individual subscribers (incl. sole traders and some partnerships). Limited companies and LLPs may be emailed if you identify yourself and offer an opt-out. UK GDPR applies to named employees (legitimate interests, privacy notice). |
| Ireland (IE) | `opt_out_corporate` | Companies only (not sole traders or individuals); opt-out in every message | S.I. 336/2011 reg. 13: email to corporate subscribers allowed unless they object; consent needed for individuals. |
| Sweden (SE) | `opt_out_corporate` | Companies only (not sole traders or individuals); opt-out in every message | Marketing Act s.19 consent rule protects natural persons; legal persons may be emailed with an opt-out. |
| Finland (FI) | `opt_out_corporate` | Companies only (not sole traders or individuals); opt-out in every message | Information Society Code ss.200-202: legal persons may be emailed unless they have refused. |
| France (FR) | `opt_out_relevant` | Only if the message relates to the recipient's job; opt-out in every message | CNIL: B2B email prospecting allowed without consent if the subject relates to the recipient's profession, with an opt-out in every message. |
| Germany (DE) | `consent` | Prior consent needed: the tool skips these leads | UWG s.7(2) no. 2: email advertising needs prior express consent, also to businesses. |
| Austria (AT) | `consent` | Prior consent needed: the tool skips these leads | TKG 2021 s.174: prior consent required, also for businesses. |
| Italy (IT) | `consent` | Prior consent needed: the tool skips these leads | Privacy Code art. 130: prior consent, applied to business contacts too. |
| Spain (ES) | `consent` | Prior consent needed: the tool skips these leads | LSSI art. 21: prior request or express authorisation required, including B2B. |
| Netherlands (NL) | `consent` | Prior consent needed: the tool skips these leads | Telecommunicatiewet art. 11.7: consent needed for natural and legal persons, narrow exceptions. |
| Poland (PL) | `consent` | Prior consent needed: the tool skips these leads | Electronic communications law: prior consent for direct marketing, also B2B. |
| Denmark (DK) | `consent` | Prior consent needed: the tool skips these leads | Marketing Practices Act s.10: no unsolicited email marketing to anyone without consent. |
| Belgium (BE) | `generic_or_consent` | Only impersonal company addresses (info@); personal addresses need consent | Consent required; a Royal Decree (4 April 2003) exception covers impersonal addresses of legal persons, such as info@. |
| Canada (CA) | `implied_published` | Only addresses published openly without a 'no marketing' notice, and only on a relevant subject | CASL: consent required; implied consent where the address is conspicuously published without a 'no CEM' statement and the message is relevant to the role. |
| Australia (AU) | `implied_published` | Only addresses published openly without a 'no marketing' notice, and only on a relevant subject | Spam Act 2003: consent required; inferred consent where the address is conspicuously published without a 'no spam' statement and the message is relevant to the role. |
| Japan (JP) | `implied_published` | Only addresses published openly without a 'no marketing' notice, and only on a relevant subject | Act on Specified Electronic Mail: opt-in, with an exception for addresses published for business purposes unless refusal is indicated. |
| South Korea (KR) | `consent` | Prior consent needed: the tool skips these leads | Network Act art. 50: prior consent for advertising information. |
| China (CN) | `consent` | Prior consent needed: the tool skips these leads | Measures for Internet E-mail Services art. 13: express consent for commercial email. |
| Israel (IL) | `consent` | Prior consent needed: the tool skips these leads | Communications Law s.30A: consent required (a single consent request to a business is allowed; this tool does not send those). |
| Hong Kong (HK) | `opt_out` | May email without prior consent; honour opt-outs | UEMO (Cap. 593): sender identification and a working unsubscribe facility. |
| Singapore (SG) | `opt_out_adv` | Subject must start with <ADV>; unsubscribe facility | Spam Control Act: '<ADV>' label in the subject and an unsubscribe facility for unsolicited commercial email sent in bulk. |

Default for any other country: `consent`: Country not in the table: treated as consent-required until reviewed.

## Rules that apply everywhere in the tool

- Never write to an address published for vulnerability reports: security.txt contacts, or names such as security@, psirt@ or cert@.
- Identify the sender, give a postal address, and say where the data came from (GDPR Art. 14 for EU and UK recipients).
- Put a one-click unsubscribe (`List-Unsubscribe`) and a plain-text opt-out line in every message, and check the suppression list before every send.
- Send at most 30 a day by default, with three touches at most (days 0, 4 and 10); stop at the first reply or opt-out.
- Only use facts from the company's own scan. If a site could not be read, the tool does not write to that company.
