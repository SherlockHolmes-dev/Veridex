# Veridex — Build Specification

**Name:** Veridex  
**Subtitle:** Intelligent Decision Reliability and Accountability Lab  
**Tagline:** Know whether your intelligent systems deserve your trust.  
**Sponsor / Owner:** Chicago Education Advocacy Cooperative (ChiEAC)  
**Target Budget:** **$0 in new software, API, and hosting charges** (FREE TOOLS ONLY). Customer pricing on the public pricing page is separate from this tool budget.  
**Build Scope:** One developer, ~12–15 hours/week for 7 weeks (~85–105 hours total). Existing hardware and internet. ChiEAC owns the code, accounts, domain, and revenue. Public or synthetic data only during development.

## 1. Core Product & Four Director Questions
Veridex is a self-service acceptance test for text Q&A assistants. A school, nonprofit, or small business uploads questions and chatbot answers it has already collected. After reading the report, a director must be able to answer:
1. **What failed?**
2. **How often?**
3. **What might it cost?**
4. **What should we fix first?**

Every conclusion must trace back to concrete evidence.

## 2. Mandatory Verbatim Disclaimer
Included on every report, in exports (PDF/CSV), and in the Terms of Use:

> Veridex reports what it measured on the file it was given. It does not certify a system as safe, fair, or legally compliant.

## 3. Hard Constraints & Exclusions
- **FREE TOOLS ONLY**: Open-source software locally by default. Optional hosted components must offer an ongoing free plan appropriate for organizational use. No trials, prepaid credits, billing-enabled projects, payment methods, automatic upgrades, paid inference, or domain purchases.
- **No prohibited infrastructure**: No Redis, Kafka, Kubernetes, vector database, or additional agents.
- **Single Q&A template**: Exclude connections to customer AI systems, automatic prompt generation, image/audio/code evaluation, team workspaces, roles, SSO, subscription automation, metered billing, native mobile apps, and certification claims.
- **Local-only inference**: Never switch to a cloud API. Enforce `$0` external spend limit and reject non-loopback inference URLs. Disable remote tracing/telemetry.
- **Data minimization & privacy**: Flag possible PII locally before model calls (masked warnings only). Never log raw case/rule text. 30-day retention from original upload (re-runs do not reset expiry). Provide "Delete my data" cancelling queued jobs and preventing resurrection.
- **Honesty**: Never invent performance results, accuracy, costs, payment links, pilot feedback, publication, or deployment status. Clearly label Demo fixture outputs as **"Demo"**, disable fixture mode in production, and distinguish implementation defaults from sponsor-confirmed decisions.
- **No unauthorized external actions**: Do not create external accounts, expose local services publicly, change DNS, publish, push, deploy, enable billing, or enable live payments without authorization.

## 4. Architecture & Implementation Defaults
- `web/`: React, Vite, strict TypeScript, accessible responsive HTML/CSS, typed API client.
- `api/`: Python, FastAPI, Pydantic, pandas, openpyxl, LangGraph, RAGAS (explicit local adapters), Guardrails AI (local custom validators), WeasyPrint (trusted escaped templates, restricted resource loading, bounded rendering), Sentence Transformers (`intfloat/multilingual-e5-small` from disk, normalized vectors, symmetric similarity), Ollama (`qwen3:4b-instruct`, `OLLAMA_NO_CLOUD=1`, loopback only).
- Separate API and worker processes sharing Python dependencies. FastAPI serves the built React app and `/api/v1` from one origin.
- Database: Postgres (Supabase CLI locally via Docker/Podman/Colima; Supabase Free for hosted Postgres, Auth, private Storage) with migrations and Row-Level Security policies in `supabase/migrations/`. Local SQLite fallback exists solely for offline developer ergonomics when container runtimes are not started; `/health` explicitly reports the database engine.
- Job queue: Database-backed lease queue using `SELECT ... FOR UPDATE SKIP LOCKED` on Postgres (short transaction, commit lease before model calls, heartbeat, stale lease recovery, single transient retry, idempotent result writes).
- Auth: Supabase Auth JWT verification in hosted/local-Supabase mode; local PBKDF2 + HS256 JWT auth (with confirmation token / local test inbox record and password recovery flow) when running standalone offline. Never bypass email verification to claim a production demo is ready.
- Hosting target: Existing approved ChiEAC computer for app/worker + named Cloudflare Tunnel on an existing ChiEAC Cloudflare domain + Supabase Free + Resend Free custom SMTP.
- CI: GitHub Actions configured for lint/typecheck/tests/dependency scan/build with zero billable overage (self-hosted runner or quota-capped).

## 5. Provisional Thresholds & Report Defaults (Configurable)
| Setting | Default | Notes |
| --- | --- | --- |
| Accuracy pass threshold | `>= 0.80` | Exact conservative normalization passes without LLM |
| Faithfulness pass threshold | `>= 1.00` | Unsupported != proven falsehood |
| Consistency pass threshold | `>= 0.85` | Mean pairwise cosine similarity; never overrides contradiction |
| Disparity review gap | `>= 10.0 pp` | Requires 2+ segments with `>= 30` evaluated rows each |
| Contradiction pair cap | `10` pairs/group | Deterministic seeded sampling |
| Max rows (global) | `500` | Free plan: 50 rows / 1 run per UTC calendar month |
| Max upload size | `5 MiB` | Configurable; bounded decompression & cell lengths |
| Retention | `30 days` | From original upload; re-runs never reset expiry |
| Grade bands | A ≥90, B ≥80, C ≥70, D ≥60, F <60 | Unweighted mean of available 5 non-disparity checks; withheld on unresolved errors; "Insufficient evidence" if 0 |
| Severity weights | Low=1, Medium=2, High=3 | Priority score = distinct affected cases × weight |
| Monthly exposure | `volume × (distinct_failed / distinct_evaluated) × cost` | Accuracy, faithfulness, policy only; never double count; valid $0 cost/volume → `$0` |

## 6. Input Specification Summary
- UTF-8 CSV, JSON array of objects, or single-sheet XLSX.
- Required nonblank strings: `case_id` (preserve leading zeros, unique within file), `prompt`, `response`.
- Optional: `expected_answer`, `context`, `repeat_group`, `segment`, `outcome` (historical context only, never target label).
- Optional policy form / second file: `rule_id`, `type` (`must_include`, `must_not_include`, `must_refer_to_human`), `rule`, optional `scope`.

## 7. Seven Milestones
1. **Week 1 — Foundation & Deployment**: Repo, docs, env/lockfiles, Dockerfiles, Supabase migrations/RLS, CI workflow, health/heartbeat, sample files & prep scripts, Ollama/E5 local adapter & verification script.
2. **Week 2 — Sign-in, Upload & Reliable Jobs**: Auth flows, dashboard, guided upload→review→processing→results, validation, PII guard, versioned `/api/v1` + OpenAPI, idempotent HTTP 202 creation, atomic quota, durable worker queue.
3. **Week 3 — Core Evaluation**: LangGraph nodes for accuracy, unsupported claims, policy adherence; prompt-injection hardening; local call logging; `$0` external cap; operator usage screen; 100-row benchmark harness.
4. **Week 4 — Repeated Answers, Disparities & Reproducibility**: Contradiction, consistency, demographic disparity (`<30` excluded), immutable run manifest with separated config fingerprint, linked re-run, case-by-case comparison.
5. **Week 5 — Report That Leads to Action**: Shared report calculator, priority fix, grade, coverage, 6-check table, monthly exposure, ranked fixes, searchable evidence, WeasyPrint PDF + safe CSV export, verbatim disclaimer, executable acceptance tests.
6. **Week 6 — Validation, Security & Pilot**: Dataset prep/blinded labeling rubric/scorer, public `/methods` page ("Pending validation" until real human labels exist), NIST AI RMF & OWASP citations, 30-day expiry + Delete my data, comprehensive tests, 10-row & 500-row benchmark harnesses, pilot script & security checklist.
7. **Week 7 — Pricing, Launch & Handoff**: Public `/pricing` page, Stripe sandbox placeholders / labeled local simulation, 2-page user guide, privacy notice, terms draft, cost ledger, operations runbook (all 23 references), 3-min demo script, 45-min handoff agenda, credential-transfer checklist, 7 sponsor updates, 7 LinkedIn drafts.

## 8. Launch Completion Criteria
Launch requires:
- Public HTTPS signup through report on approved ChiEAC host + domain
- All 6 checks on 500 rows in ≤15 min with `$0` external model fees (live model, not fixture)
- Published measured Methods results with human-verified references
- 3 completed outside pilots
- Security & deletion evidence
- Working Stripe sandbox test payments
- Verified $0 new tool/hosting charges
- 7 published weekly sponsor updates
- Actual demo video & ChiEAC handoff

If schedule slips, propose cutting in order: (1) comparison, (2) XLSX, (3) PDF, (4) consistency. **Never cut:** sign-in, security, gold-set validation, or handoff.
