# Licenses, Recurring Free Quotas, Data Flows & Fail-Safes

> Electricity, existing hardware, internet service, and staff time are **not** free and are tracked separately from the `$0` new software/API/hosting target.

## Software & Model Licenses
| Component | License | Cost | Notes |
| --- | --- | --- | --- |
| React / Vite / TypeScript | MIT / Apache-2.0 | $0 | Frontend SPA |
| FastAPI / Pydantic / SQLAlchemy / httpx | MIT / BSD | $0 | API & worker backend |
| pandas / openpyxl / numpy | BSD-3 / MIT | $0 | Parsing & math |
| LangGraph / RAGAS / Guardrails AI | MIT / Apache-2.0 | $0 | Evaluation orchestration & local validators |
| WeasyPrint | BSD-3 | $0 | Trusted HTML→PDF rendering (needs system pango) |
| Ollama + `qwen3:4b-instruct` | MIT / Apache-2.0 (verify model card) | $0 | Local-only loopback judge (`OLLAMA_NO_CLOUD=1`) |
| `intfloat/multilingual-e5-small` | MIT | $0 | Local disk-loaded embeddings |
| Supabase CLI (local) | Apache-2.0 | $0 | Local Postgres/Auth/Storage/Inbucket containers |

## Optional Hosted Services (Ongoing Free Plans — Recheck Terms Before Launch!)
| Service | Free Plan Purpose | Key Free Quota Limit to Monitor | Fail-Safe if Exhausted |
| --- | --- | --- | --- |
| Supabase Free | Hosted Postgres, Auth, private Storage | DB size, MAUs, egress, inactivity pause | Stop affected upload/write, show quota message, keep local workflow usable; document pause recovery |
| Resend Free | Supabase custom SMTP (auth emails) | Monthly/daily email send cap | Pause new signup/reset emails with clear error; never bypass email verification |
| Cloudflare Named Tunnel | Stable HTTPS hostname on existing ChiEAC domain | Free tier tunnel / bandwidth | Keep worker/DB/Ollama private; report tunnel down |
| GitHub Free | Repo & quota-capped CI | Monthly Actions minutes (or self-hosted runner) | Run every lint/test/build step locally via `Makefile` |
| Stripe Sandbox | Test-mode Payment Links only | $0 (no real charges) | Use labeled local simulation until sandbox links configured |

## Data Flows (Hosted Mode vs Local Mode)
- **Local inference guarantee:** Prompts, responses, contexts, and policy rules are evaluated strictly on the worker machine via loopback Ollama and local disk embeddings. No external inference API ever receives case content.
- **Hosted control-plane disclosure:** In hosted mode, Supabase Free stores account records, uploaded files, case rows, and reports; Resend Free receives auth email addresses/links; Cloudflare Tunnel carries HTTPS traffic between browser and the ChiEAC host. **Local inference alone does not make a hosted web app offline.**
- **Retention:** 30-day automatic purge from original upload; re-runs never reset expiry.
