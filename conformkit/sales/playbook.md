# Sales playbook (one person, mostly automated)

## The funnel

1. **Free value first.** The free check, the security.txt generator and validator, and the rules checker work without sign-up. Each scan ends with a report link and one call to action: "generate the missing documents".
2. **Sign-up.** Email plus consent. The plan clicked is recorded (`/api/signup`, `/api/event`), so pricing interest is measured before anything can be paid for.
3. **Self-serve purchase.** Through a Merchant of Record, which handles VAT and sales tax worldwide. It is **not set up yet** and needs the owner's approval (`docs/06-approvals.md`). Until then, sign-ups are a waiting list, and the founding offer is a pre-order with no charge.
4. **Onboarding without a call.** Company and product profile → document pack → SBOM upload → monitoring on. Article 14 case files open from an alert.
5. **A human only where it pays.** Calls are for Scale-tier buyers, partners, and anyone stuck. Everything else is answered by email, with the legal reference.

## Plans (as on the landing page)

| Plan | Price | Limits | What is included |
|---|---|---|---|
| Free | $0 | anyone | readiness check and report, security.txt generator, rules checker |
| Starter | $79/mo | 1 domain, up to 3 products | full document pack kept current, monthly re-check, expiry reminders |
| Growth | $249/mo | up to 15 products | everything in Starter, plus SBOM watch against exploited-vulnerability lists, Article 14 cases with drafts and CSAF VEX, weekly re-check |
| Scale | $599/mo | unlimited products and brands | everything in Growth, plus API and CI upload of SBOMs, priority human review |
| Founding offer | $490/yr (Starter) | first 50 companies | Starter at a founding price |
| Done-for-you pack | $1,490 once | teams without time | we prepare and review the full pack with you once |

These prices are a hypothesis to test, not a finding. The anchors are the published prices of CRA-Ready ($49, $99 and $299 a month) and the EU planning estimate of €78,300 one-off plus €13,500 a year for a basic product. Sources are in `docs/03-opportunity.md`.

## Discovery call (15 minutes, only when asked)

1. "Which markets do you ship to: EU, UK, Australia? Through which channels?" Amazon and distributors count.
2. "How many products, and which have radios, cameras or microphones?" Run `classify` live.
3. "If someone reported an exploited flaw tomorrow, who would file the 24-hour early warning, and where?"
4. "Do you have an SBOM per release? Who watches it for new exploited vulnerabilities?"
5. "What would you otherwise spend on this: consultant days, test-lab fees, staff time?"
6. Close: offer the founding plan or the done-for-you pack. Never promise "compliance"; promise drafts, clocks and monitoring.

## Objections and honest answers

| They say | Answer |
|---|---|
| "Our test lab or consultant handles this." | "Good. ConformKit is the part that keeps running after the report: the support-period table, the SBOM watch and the 24-hour clocks. Many labs prefer clients who arrive with the paperwork drafted." |
| "There are free templates (ENISA, OSCRAT, CYBERFORT)." | "Yes, use them if they fit. What they don't do is watch your SBOM against exploited-vulnerability lists, or run the Article 14 clocks and drafts for you." |
| "We only sell in the US." | "Then none of these three laws applies to you, unless your products reach EU, UK or Australian buyers through distributors or marketplaces. The rules checker shows it in one minute." |
| "Is this legal advice?" | "No. Every item cites its legal reference. Your lawyer or notified body has the final word." |
| "Your scan is wrong; our policy is in the manual." | "That's possible: the check only sees public pages. Publishing the same text online also helps researchers find it." |

## Partners (proposal: nothing agreed, no commitments made)

- **Test labs and notified bodies.** Their clients need drafts and monitoring before and after testing. Offer a white-label pack or a referral fee. Any revenue share needs the owner's approval.
- **Compliance consultants.** Give them a multi-client workspace at partner pricing. They bring clients from Germany, Austria and other consent-only countries, where cold email is not allowed.
- **Distributors and marketplace sellers** who must check maker documents before listing products: offer a bulk check of their suppliers.
- **SME programmes.** The EU SECURE project co-funds CRA preparation for SMEs (grants up to €30,000 at 50% co-financing, per its site). ConformKit should be easy to buy with such grants. Check the eligibility rules before claiming anything.

## Content that compounds (written once, works for months)

- One page per obligation: "UK PSTI statement of compliance: what goes in it", "CRA Article 14 in one page", "security.txt for device makers". Each links to the free tool that does it.
- A quarterly public statistic from scans of manufacturer sites, published only in aggregate and never naming companies, with the method stated.
- Answers in the places makers already ask: maker forums, r/embedded, LinkedIn groups for product compliance, with a link only where it answers the question.
