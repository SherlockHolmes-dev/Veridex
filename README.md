# Veridex

**Intelligent Decision Reliability and Accountability Lab**  
*Know whether your intelligent systems deserve your trust.*

Built for the **Chicago Education Advocacy Cooperative (ChiEAC)**.  
**Constraint:** **FREE TOOLS ONLY** — `$0` in new software, API, and hosting charges.

Veridex is a self-service acceptance test for text Q&A assistants. A school, nonprofit, or small business uploads questions and chatbot answers it has already collected and receives an evidence-backed report answering four director questions:

1. **What failed?**
2. **How often?**
3. **What might it cost?**
4. **What should we fix first?**

> Veridex reports what it measured on the file it was given. It does not certify a system as safe, fair, or legally compliant.

## Architecture (One Origin, Separate Worker, Local-Only Inference)

```mermaid
flowchart LR
  U["Director / Tester Browser"] --> CF["Cloudflare Tunnel (HTTPS)"]
  CF --> API["FastAPI (Web UI + /api/v1)"]
  API --> DB[("Supabase Postgres\n(RLS + Job Queue)")]
  API --> ST[("Private Storage\n(30-day retention)")]
  API --> AUTH["Supabase Auth\n(+ Resend Free SMTP)"]
  W["Veridex Worker\n(FOR UPDATE SKIP LOCKED)"] --> DB
  W --> ST
  W --> OLL["Local Ollama\nqwen3:4b-instruct\n(OLLAMA_NO_CLOUD=1)"]
  W --> EMB["Local Sentence Transformers\nmultilingual-e5-small"]
```

*Zero Redis, zero Kafka, zero Kubernetes, zero vector database, zero cloud inference APIs.*

## Fresh-Clone Walkthrough (Local Dev)

### 1. Generate sample datasets (already included in `samples/`)
```bash
/opt/homebrew/bin/python3.13 scripts/generate_samples.py
```

### 2. Set up environment
```bash
cp .env.example .env
make setup
```
> By default, `.env.example` uses standalone SQLite (`./data/veridex.db`) and `VERIDEX_MODEL_MODE=demo_fixture` so any laptop can run the complete real database, queue, scoring logic, report UI, and exports without paid APIs or container daemons. Fixture outputs are labeled **Demo** everywhere and blocked in `VERIDEX_ENV=production`.

### 3. Build frontend & run API + worker (two terminals)
```bash
make build
# Terminal 1 — API + built React app on one origin:
make dev-api
# Terminal 2 — Background evaluation worker:
make dev-worker
```
Open `http://127.0.0.1:8000` (API docs at `http://127.0.0.1:8000/api/docs`, health at `http://127.0.0.1:8000/health`).

### 4. Switch to real local Supabase + Ollama (target worker host)
```bash
# Start local Ollama with cloud features disabled (loopback only)
OLLAMA_NO_CLOUD=1 ollama serve
ollama pull qwen3:4b-instruct

# Verify local inference & embeddings
PYTHONPATH=api/src api/.venv/bin/python scripts/verify_ollama_local.py

# Start local Supabase containers & apply migrations/RLS
supabase start
supabase db push --local
```
Set `DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:54322/postgres` and `VERIDEX_MODEL_MODE=local` in `.env`.

### 5. Tests, Lint & Smoke Check
```bash
make test
make lint
make smoke
make benchmark
```

## Key Documentation
- [docs/BUILD_SPEC.md](docs/BUILD_SPEC.md) — Requirements, scope, provisional defaults, launch criteria
- [docs/STATUS.md](docs/STATUS.md) — Live milestone tracker, observed hardware, pending prerequisites
- [docs/INPUT_SPEC.md](docs/INPUT_SPEC.md) — One-page CSV/JSON/XLSX & policy file specification
- [docs/LICENSES_AND_QUOTAS.md](docs/LICENSES_AND_QUOTAS.md) — Licenses, free quotas, data flows, fail-safes
- [docs/RUNBOOK.md](docs/RUNBOOK.md) — Operations, deployment, recovery, monitoring, primary references
- [docs/SECURITY_AND_PILOT.md](docs/SECURITY_AND_PILOT.md) — Security checklist & 3-tester pilot script
- [docs/HANDOFF_PACK.md](docs/HANDOFF_PACK.md) — User guide, privacy/terms, cost ledger, demo script, updates & LinkedIn drafts
