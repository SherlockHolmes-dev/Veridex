# Security Checklist, Pilot Script & Issue Backlog

## Security Checklist (Evidence Tracking)
| Control | Standard Reference | Local Status | External Verification |
| --- | --- | --- | --- |
| Loopback-only Ollama (`OLLAMA_NO_CLOUD=1`) & non-loopback rejection | OWASP LLM06 / LLM08 | Implemented & unit-tested | Pending live Ollama host |
| Untrusted-data fencing & prompt-injection defense | OWASP LLM01 | Implemented & tested | Pending live model test |
| Masked PII warnings before model calls; zero raw text in logs/cost events | OWASP LLM02 / Privacy | Implemented & tested | Pending |
| CSV formula-injection neutralization (`CWE-1236`) | OWASP Web A03 | Implemented & tested | Pending |
| XLSX zip-bomb / macro / formula rejection | OWASP Web A04 / A05 | Implemented & tested | Pending |
| WeasyPrint restricted resource loader (blocks external fetches) & HTML escaping | WeasyPrint Security Docs | Implemented | Pending pango install |
| Server-derived identity, ownership checks, Supabase RLS policies | OWASP Web A01 | Implemented + SQL migration | Pending live Postgres test |
| Idempotency key + atomic quota reservation | Race condition defense | Implemented & tested | Pending Postgres concurrency |
| 30-day retention (no reset on re-run) + Delete my data | NIST AI RMF Manage / Privacy | Implemented & tested | Pending scheduled drill |
| Production blocks `demo_fixture`, weak JWT secret, live Stripe keys | Hard constraint | Implemented & tested | Pending deploy check |

## Pilot Script (3 Outside Testers)
**Testers:** (1) ChiEAC school/nonprofit contact, (2) Parth network tester #1, (3) Parth network tester #2.  
**Data rule:** Synthetic or fully de-identified public sample only.  
**Tasks:**
1. Sign up, verify email, and sign in.
2. Download `planted_errors.json` and `policy_example.csv`.
3. Upload, inspect eligibility and masked warnings, enter `2000` monthly interactions & `$12` cost/error, and submit.
4. Wait for report completion; **without help**, answer:
   - What failed?
   - How often?
   - What might it cost per month?
   - **What should we fix first?**
5. Inspect evidence for the top fix and export CSV.
6. Test deleting the run or account data.

### Observation Log (LEAVE BLANK UNTIL ACTUALLY OBSERVED)
| Tester | Cohort | Completed run? | Identified top fix? | Confusion points | Quote / notes |
| --- | --- | --- | --- | --- | --- |
| Tester 1 | ChiEAC school/nonprofit | *Pending* | *Pending* | *Pending* | *Pending* |
| Tester 2 | Parth network | *Pending* | *Pending* | *Pending* | *Pending* |
| Tester 3 | Parth network | *Pending* | *Pending* | *Pending* | *Pending* |

## Top-5 Pilot Issue Backlog (Populate After Observed Pilots)
1. *Pending pilot observation*
2. *Pending pilot observation*
3. *Pending pilot observation*
4. *Pending pilot observation*
5. *Pending pilot observation*
