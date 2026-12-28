# Veridex — Launch & Handoff Pack (Week 7)

## 1. Two-Page User Guide (Summary)
- **What Veridex does:** Tests exported Q&A assistant transcripts across six checks (Factual accuracy, Unsupported claims, Policy adherence, Contradiction, Consistency, Demographic disparity).
- **How to prepare a file:** Export `case_id`, `prompt`, `response` plus optional columns (`expected_answer`, `context`, `repeat_group`, `segment`, `outcome`). Strip names, emails, phones, and IDs.
- **How to read the report:** Start with the red **Highest-priority fix** card at the top, check the **Grade** and **Coverage**, review the **Six checks table**, inspect **Estimated monthly exposure** (distinct failed rows only), and click **Inspect** on any row in the **Evidence explorer** to verify exact prompts, responses, and sources.
- **Disclaimer:** Veridex reports what it measured on the file it was given. It does not certify a system as safe, fair, or legally compliant.

## 2. Privacy Notice & Terms Draft (For Sponsor Legal Review)
- Uploads expire automatically 30 days after original upload; re-runs do not reset expiry.
- Users may trigger **Delete my data** at any time; queued jobs cancel immediately.
- Local inference ensures prompts/responses are never sent to external LLM APIs for inference or training.
- Hosted control plane disclosures: Supabase Free (DB/Auth/Storage), Resend Free (auth emails), Cloudflare Tunnel (HTTPS).
- Sponsor counsel must review before public customer launch.

## 3. Cost Ledger ($0 Target for New Software, API & Hosting Charges)
| Line Item | Monthly New Charge | Annual New Charge | Notes |
| --- | --- | --- | --- |
| Software & ML packages (open-source) | $0.00 | $0.00 | MIT / Apache / BSD |
| Local Ollama + E5 inference | $0.00 | $0.00 | External API spend cap = `$0.00` |
| Supabase Free / Resend Free / Cloudflare Tunnel | $0.00 | $0.00 | Monitor free quotas; no billing enabled |
| Existing ChiEAC hardware, electricity, internet, staff time | *Track separately* | *Track separately* | Not claimed to be free |

## 4. Three-Minute Demo Script & Shot List
- **0:00–0:25** Problem & landing page (Veridex subtitle, tagline, 4 director questions).
- **0:25–0:55** Sign in → Dashboard → download `planted_errors.json`.
- **0:55–1:35** Upload → Validation review (eligibility table, PII masking, policy rule) → Submit.
- **1:35–2:00** Live queue progress bar & worker status.
- **2:00–2:40** Report walkthrough: Top fix card, Grade, 6-check table, Exposure math, Evidence drawer.
- **2:40–3:00** Export CSV/HTML/PDF, Methods ("Pending validation" transparency), Disclaimer.

## 5. 45-Minute ChiEAC Handoff Agenda & Credential-Transfer Checklist
1. 0–10 min: Architecture & $0 constraint walkthrough.
2. 10–25 min: Live independent staff run (clone → setup → upload → report → delete).
3. 25–35 min: Security, RLS, retention, backups, and quota monitoring review.
4. 35–45 min: Credential ownership transfer (rotate temporary secrets, confirm ChiEAC owns GitHub, Supabase, Resend, Cloudflare, Stripe sandbox).

*Credential checklist:* [ ] No secrets in repo/docs · [ ] ChiEAC owns GitHub repo · [ ] ChiEAC owns Supabase project · [ ] ChiEAC owns Resend sender · [ ] ChiEAC owns Cloudflare domain/tunnel · [ ] Stripe sandbox only (no live keys).

## 6. Seven Weekly Sponsor Update Templates (Placeholders Only)
For each week (1–7), copy and fill actual verified figures before sending:
```text
Subject: Veridex Weekly Update — Week [N]/7
- Completed this week: [actual milestones & verified tests]
- Benchmark status: [PENDING / actual live rows, elapsed time, errors, model]
- Hours logged: [actual] / ~12–15 hrs
- New tool/API/hosting spend: $0.00
- Blockers / decisions needed from ChiEAC: [list or None]
```
*(Weeks: 1 Foundation, 2 Auth/Upload/Queue, 3 Core 3 Checks, 4 Contradiction/Consistency/Disparity/Manifest, 5 Actionable Report & Exports, 6 Validation/Security/Pilots, 7 Pricing/Launch/Handoff.)*

## 7. Seven LinkedIn Drafts (Do NOT Auto-Post — Placeholders for Unverified Results!)
Remember to manually tag live LinkedIn handles for `@Chicago Education Advocacy Cooperative` and `@Benjamin Drury` before publishing.

1. **Purpose:** Why schools/nonprofits need acceptance tests for Q&A bots before trusting answers. Visual: 4-question report card. Q: Which question do directors ask first? `#ResponsibleAI #EdTech #ChiEAC` (NIST AI RMF)
2. **Input format:** Simple CSV/JSON/XLSX — just `case_id`, `prompt`, `response` + optional columns. Visual: clean sample table. Q: What's your biggest barrier to testing transcripts? `#AIGovernance #OpenSource #NonprofitTech`
3. **First 3 checks:** Accuracy, unsupported claims, and policy adherence (including human referrals). Visual: 3-row check summary. Q: Which failure costs your team more? `#LLMTesting #OWASP #ChiEAC` (https://genai.owasp.org/)
4. **Repeated answers:** Why high wording similarity never overrides a May 1 vs May 15 contradiction. Visual: paired answer diff. Q: Have you tested asking your bot the same deadline twice? `#AIReliability #NLP #EdTech`
5. **Dashboard & pilot invite:** Seeking 3 pilot testers on synthetic/de-identified data. Visual: redacted dashboard screenshot. Q: Want to test a sample file? `#Pilot #CommunityTech #ChiEAC`
6. **Validation:** Publishing honest confusion counts & false-pass/false-fail rates on `/methods` — `[PLACEHOLDER: measured results once live run completes]`. Visual: Methods table. Q: Do your tools publish error rates? `#Transparency #NISTAIRMF #ChiEAC`
7. **Launch:** Open-source Veridex built with `$0` in new software/API/hosting charges — `[PLACEHOLDER: live URL & demo video after sign-off]`. Visual: 3-min demo thumbnail. Q: What should nonprofits test next? `#OpenSource #AccountableAI #ChiEAC`
