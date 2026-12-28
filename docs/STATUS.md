# Veridex — Project Status & Tracking

Last updated: 2026-12-28 (local session)

## Hardware & Local Environment Observed
- **Host:** Darwin 25.6.0 arm64, Apple M1, 8 CPU cores, **8 GB RAM**
- **Installed:** Node `v22.14.0`, npm `10.9.2`, Python `3.13.17` (`/opt/homebrew/bin/python3.13`), Python `3.10.22` (`/opt/homebrew/bin/python3.10`), Docker CLI `29.1.2` (`Docker.app` present), `gh`, Homebrew (`cairo`, `harfbuzz`, `glib`, `fontconfig`, `freetype`, `openssl@3`, `sqlite`, etc.)
- **Missing on host (launch/live-model prerequisites):**
  - `ollama` (and `qwen3:4b-instruct` model weights)
  - `supabase` CLI
  - `cloudflared`
  - `pango` (required by WeasyPrint for full PDF rendering; printable HTML export works immediately)
  - `git` command line developer tools (`/var/db/xcode_select_link` inaccessible in sandbox)
  - Optional heavy ML wheels (`langgraph`, `ragas`, `guardrails-ai`, `sentence-transformers`, `torch`) listed in `api/requirements-ml.txt` (not installed yet on this 8 GB laptop; built-in typed-state DAG runner executes identically)
- **Hardware note:** 8 GB RAM on M1 is tight for running Docker/Supabase + Ollama `qwen3:4b-instruct` + `intfloat/multilingual-e5-small` concurrently. Benchmarks on this laptop vs. the approved ChiEAC always-on host must be measured and recorded separately.

## Milestone Tracker
| Milestone | Status | Notes |
| --- | --- | --- |
| Week 1 — Foundation & Deployment | Implemented locally | Docs, env, Dockerfile, Supabase SQL + RLS migration, CI workflow, Makefile, scripts, samples complete; live Ollama/Supabase/tunnel pending host setup |
| Week 2 — Sign-in, Upload & Reliable Jobs | Implemented & tested locally | Auth flows, local test inbox, CSV/JSON/XLSX validator, masked PII guard, idempotency, quota reservation, durable lease queue (`FOR UPDATE SKIP LOCKED` on Postgres) |
| Week 3 — Core Evaluation (LangGraph) | Implemented & tested locally | Accuracy (exact normalized + judge), Faithfulness, Policy (literal, safe regex, PII, natural-language judge); untrusted-data fencing, `$0` external cap, operator usage screen |
| Week 4 — Repeated Answers, Disparities & Reproducibility | Implemented & tested locally | Seeded contradiction pair sampling, embedding cosine consistency, descriptive disparity (`<30` excluded), immutable manifest + stable config fingerprint, linked re-run, comparison |
| Week 5 — Report That Leads to Action | Implemented & tested locally | Shared report engine, top fix card, grade bands, distinct-failure exposure math, ranked fixes, searchable evidence, safe CSV + escaped HTML/PDF templates, verbatim disclaimer, all 3 synthetic acceptance tests passing |
| Week 6 — Validation, Security & Pilot | Implemented locally (human validation pending) | Public dataset prep script, blinded labeling sheet, aggregate validation scorer (blocks demo_fixture), `/methods` showing "Pending validation", 30-day expiry + Delete my data, security checklist & pilot script |
| Week 7 — Pricing, Launch & Handoff | Implemented locally (external setup pending) | Public `/pricing` page with sandbox placeholders + local UI simulation, Terms/Privacy/User guide, Cost Ledger, Runbook (23 references), demo script, handoff agenda, 7 sponsor updates, 7 LinkedIn drafts |

## Locally Tested Software (Verified This Session)
- `api/.venv/bin/python scripts/generate_samples.py` -> Generated `samples/` (7 files) and `validation/` (`blinded_labeling_sheet.csv`, `latest_metrics.json`).
- `api/.venv/bin/ruff check api/src api/tests` -> **All checks passed!**
- `VERIDEX_ENV=test VERIDEX_MODEL_MODE=demo_fixture PYTHONPATH=api/src api/.venv/bin/pytest api/tests -v` -> **9 passed in 1.15s** (May 1 vs May 15 deadline contradiction, `$1,200` distinct-failure exposure math, 20 pp disparity gap + 29-row small segment exclusion, production blocks `demo_fixture`/non-loopback/`>$0` spend, 50/51 & 500/501 limits + leading zeros + duplicate IDs + masked PII, formula-safe CSV + verbatim disclaimer, local model offline error withholding grade, full E2E API/worker/isolation/idempotency/re-run/expiry/Delete my data, health & public endpoints).
- `npm --prefix web run typecheck` -> **0 errors** (strict TypeScript).
- `npm --prefix web test` -> **3 passed in 831ms** (Vitest: Terms disclaimer, Methods Pending validation, Pricing Free/unset).
- `npm --prefix web run build` -> **Built cleanly in 461ms** (`web/dist/` served from FastAPI single origin).
- `api/.venv/bin/python scripts/smoke_test.py --origin http://127.0.0.1:8000` -> **Smoke test passed** against live API + worker processes.
- `scripts/benchmark.py --rows 10 --mode demo_fixture` -> `0.003s`, `36` calls, `0` errors, `$0.00` external fee (**DEMO FIXTURE ONLY — does NOT count toward live 500-row ≤15 min target**).
- `scripts/benchmark.py --rows 500 --mode demo_fixture` -> `0.049s`, `1521` calls, `0` errors, `$0.00` external fee (**DEMO FIXTURE ONLY — does NOT count toward live 500-row ≤15 min target**).

## Externally Verified Results
- **None yet.** Live Ollama `qwen3:4b-instruct`, `intfloat/multilingual-e5-small`, SQuAD 2.0 / HaluEval / TruthfulQA downloads, Supabase Free hosted project + real Postgres RLS concurrency test, Resend Free SMTP, Cloudflare Named Tunnel, Stripe sandbox Payment Links, GitHub Actions CI run, WeasyPrint PDF binary (needs `pango`), and 500-row **live** benchmark are all **Pending**.

## Outstanding Human Tasks (ChiEAC / Parth / Benjamin)
1. Approve ChiEAC shared project email, always-on host machine, and existing Cloudflare-managed domain.
2. Install local prerequisites on worker host: `ollama` (`OLLAMA_NO_CLOUD=1`, pull `qwen3:4b-instruct`), `supabase` CLI, `pango` (for WeasyPrint PDF), `cloudflared`, and optional `api/requirements-ml.txt`.
3. Provision Supabase Free project (confirm no billing enabled), run `supabase/migrations/0001_init.sql`, configure Resend Free custom SMTP on authorized sender domain, and verify confirmation + recovery with an outside email.
4. Create ChiEAC Stripe sandbox Payment Links for Starter & Team (test mode only; no live keys).
5. Run `scripts/prepare_public_datasets.py` online; complete human blinded labeling; run `scripts/score_validation.py --model-mode local` to replace `"Pending validation"` on `/methods`.
6. Run live 10-row, 100-row, and 500-row benchmarks (`--mode local`) on target worker hardware and verify ≤15 minutes for 500 rows with `$0` external fees.
7. Run 3 outside pilots (1 ChiEAC school/nonprofit, 2 from Parth's network) and record actual observations in `docs/SECURITY_AND_PILOT.md`.
8. Review privacy notice, terms of use, and security checklist; verify all 23 URLs in `docs/RUNBOOK.md`; record 3-min demo video; complete 45-min handoff.
