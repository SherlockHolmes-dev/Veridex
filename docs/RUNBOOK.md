# Veridex — Operations Runbook

## 1. Environments & Process Topology
- **API + Web UI:** `uvicorn veridex_api.main:app --host 127.0.0.1 --port 8000` (serves `web/dist` and `/api/v1` on one origin).
- **Worker:** `python -m veridex_api.worker` (polls DB queue, writes heartbeats, runs hourly retention purge).
- **Private services (NEVER expose publicly):** Worker process, Postgres admin/Studio, test inbox, local Ollama (`127.0.0.1:11434`).

## 2. Deploy & Rollback
1. Pull passing `main` commit onto approved ChiEAC host.
2. Verify `.env` has `VERIDEX_ENV=production`, `VERIDEX_MODEL_MODE=local`, strong random `VERIDEX_JWT_SECRET`, and loopback `OLLAMA_BASE_URL`.
3. Build UI (`make build`), apply migrations (`supabase db push --local` or hosted migration), restart API and worker.
4. Run `python scripts/smoke_test.py --origin https://<approved-domain>`.
5. **Rollback:** Revert to previous tagged commit/container image, restart API + worker, re-run smoke test. Schema migrations are additive where possible.

## 3. Backup & Restore
- **Postgres:** Scheduled `pg_dump` to ChiEAC-approved existing encrypted storage.
- **Retention caveat:** Encrypted backups roll off on their backup retention schedule; document this when confirming deletion requests.
- **Restore drill:** Restore dump to a scratch Postgres DB, run `make test-api`, verify row counts and RLS policies.

## 4. Key Rotation & Secret Management
- Rotate `VERIDEX_JWT_SECRET` (invalidates active local sessions), Supabase anon/service keys, and Resend SMTP API keys via host secret store / `.env` (never committed).
- Never expose `SUPABASE_SERVICE_ROLE_KEY` to `web/`.

## 5. Queue Recovery & Stale Worker
- Inspect `/health` for `worker.stale`.
- Jobs stuck in `running` past `VERIDEX_WORKER_LEASE_SECONDS` (default 120s) are automatically reclaimed by the next healthy worker up to `max_attempts=2`.
- Check redacted worker logs (`job_id`, `run_id`, `status`, `err` — never raw case text).

## 6. Retention Purge & Monitoring
- Hourly purge in `veridex_api.worker` deletes runs where `expires_at <= now()`.
- Trigger manually via operator screen (`GET /api/v1/operator/usage`) or `purge_expired_runs()`.
- Optional external uptime monitor: self-hosted **Uptime Kuma** on another existing ChiEAC device polling `/health` (currently **Pending** — monitoring gap noted until deployed).

## 7. Primary References Checklist (Verify Official Terms Before Enabling!)
Status: **To be live-verified with network access before launch** (date checked: `PENDING`).
- [ ] https://supabase.com/docs/guides/auth/auth-smtp
- [ ] https://supabase.com/docs/guides/database/postgres/row-level-security
- [ ] https://supabase.com/pricing
- [ ] https://supabase.com/docs/guides/local-development/cli/getting-started
- [ ] https://resend.com/docs/send-with-supabase-smtp
- [ ] https://resend.com/pricing
- [ ] https://developers.cloudflare.com/tunnel/get-started/
- [ ] https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/
- [ ] https://docs.stripe.com/test-mode
- [ ] https://docs.ollama.com/faq
- [ ] https://docs.ollama.com/capabilities/structured-outputs
- [ ] https://ollama.com/library/qwen3:4b-instruct
- [ ] https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507
- [ ] https://huggingface.co/intfloat/multilingual-e5-small
- [ ] https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/answer_correctness/
- [ ] https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/
- [ ] https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#security
- [ ] https://github.com/RUCAIBox/HaluEval
- [ ] https://github.com/sylinrl/TruthfulQA
- [ ] https://rajpurkar.github.io/SQuAD-explorer/
- [ ] https://www.nist.gov/itl/ai-risk-management-framework
- [ ] https://genai.owasp.org/
- [ ] https://owasp.org/www-project-top-ten/
