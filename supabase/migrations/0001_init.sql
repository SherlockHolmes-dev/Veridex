-- Veridex Initial Schema, Constraints, Indexes, Storage & Row-Level Security
-- Target: PostgreSQL 15+ / Supabase Free
-- Privacy: 30-day retention from original upload; no raw text in cost_events or audit_events.

create extension if not exists "pgcrypto";

-- Restricted worker role (non-superuser, cannot alter schema or delete profiles)
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'veridex_worker') then
    create role veridex_worker nologin;
  end if;
end $$;

create table if not exists public.profiles (
  id uuid primary key,
  email text not null unique,
  password_hash text,
  display_name text not null default '',
  plan text not null default 'free' check (plan in ('free', 'starter', 'team', 'sponsor_test')),
  is_operator boolean not null default false,
  email_verified boolean not null default false,
  email_verification_token text,
  password_reset_token text,
  password_reset_expires_at timestamptz,
  monthly_run_limit integer not null default 1 check (monthly_run_limit >= 0),
  row_limit integer not null default 50 check (row_limit >= 1 and row_limit <= 500),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.policy_sets (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles(id) on delete cascade,
  name text not null,
  description text not null default '',
  rules_json jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.runs (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles(id) on delete cascade,
  parent_run_id uuid references public.runs(id) on delete set null,
  title text not null,
  source_filename text not null,
  file_format text not null check (file_format in ('csv', 'json', 'xlsx')),
  storage_path text,
  policy_storage_path text,
  input_sha256 text not null,
  policy_sha256 text not null default '',
  config_fingerprint text not null,
  status text not null default 'queued'
    check (status in ('draft', 'awaiting_review', 'queued', 'running', 'complete', 'partial', 'failed', 'cancelled', 'expired')),
  model_mode text not null check (model_mode in ('local', 'demo_fixture')),
  is_demo boolean not null default false,
  row_count integer not null default 0 check (row_count >= 0 and row_count <= 500),
  policy_count integer not null default 0 check (policy_count >= 0),
  eligible_checks_json jsonb not null default '{}'::jsonb,
  pii_warnings_json jsonb not null default '[]'::jsonb,
  pii_acknowledged boolean not null default false,
  monthly_volume integer check (monthly_volume is null or monthly_volume >= 0),
  cost_per_error_usd numeric(12, 2) check (cost_per_error_usd is null or cost_per_error_usd >= 0),
  settings_json jsonb not null default '{}'::jsonb,
  manifest_json jsonb not null default '{}'::jsonb,
  report_summary_json jsonb not null default '{}'::jsonb,
  idempotency_key text,
  quota_month text,
  quota_consumed boolean not null default false,
  error_message text,
  original_uploaded_at timestamptz not null default now(),
  expires_at timestamptz not null,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  completed_at timestamptz,
  deleted_at timestamptz,
  constraint runs_owner_idempotency_uniq unique (owner_id, idempotency_key)
);

create index if not exists idx_runs_owner_created on public.runs (owner_id, created_at desc);
create index if not exists idx_runs_expires_at on public.runs (expires_at);
create index if not exists idx_runs_status on public.runs (status);

create table if not exists public.cases (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.runs(id) on delete cascade,
  owner_id uuid not null references public.profiles(id) on delete cascade,
  row_index integer not null check (row_index >= 0),
  case_id text not null,
  prompt text not null,
  response text not null,
  expected_answer text,
  context text,
  repeat_group text,
  segment text,
  outcome text,
  constraint cases_run_case_id_uniq unique (run_id, case_id)
);

create index if not exists idx_cases_run_group on public.cases (run_id, repeat_group);
create index if not exists idx_cases_run_segment on public.cases (run_id, segment);

create table if not exists public.policy_rules (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.runs(id) on delete cascade,
  owner_id uuid not null references public.profiles(id) on delete cascade,
  rule_id text not null,
  rule_type text not null check (rule_type in ('must_include', 'must_not_include', 'must_refer_to_human')),
  rule_text text not null,
  rule_mode text not null default 'natural_language'
    check (rule_mode in ('literal', 'safe_pattern', 'natural_language')),
  scope text,
  constraint policy_rules_run_rule_id_uniq unique (run_id, rule_id)
);

create table if not exists public.jobs (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null unique references public.runs(id) on delete cascade,
  owner_id uuid not null references public.profiles(id) on delete cascade,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'complete', 'partial', 'failed', 'cancelled')),
  stage text not null default 'queued',
  completed_units integer not null default 0,
  total_units integer not null default 0,
  attempt_count integer not null default 0,
  max_attempts integer not null default 2,
  lease_owner text,
  lease_expires_at timestamptz,
  heartbeat_at timestamptz,
  checkpoint_json jsonb not null default '{}'::jsonb,
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_jobs_claimable on public.jobs (status, lease_expires_at, created_at);

create table if not exists public.check_results (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.runs(id) on delete cascade,
  owner_id uuid not null references public.profiles(id) on delete cascade,
  check_name text not null,
  check_version text not null,
  unit text not null check (unit in ('row', 'pair', 'group', 'comparison', 'rule')),
  unit_key text not null,
  case_ids_json jsonb not null default '[]'::jsonb,
  repeat_group text,
  segment text,
  rule_id text,
  status text not null check (status in ('pass', 'fail', 'skipped', 'error')),
  score numeric(8, 6),
  threshold numeric(8, 6),
  reason text not null default '',
  evidence_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint check_results_uniq unique (run_id, check_name, unit_key)
);

create index if not exists idx_check_results_run_check on public.check_results (run_id, check_name, status);

create table if not exists public.findings (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.runs(id) on delete cascade,
  owner_id uuid not null references public.profiles(id) on delete cascade,
  finding_key text not null,
  check_name text not null,
  rule_or_issue text not null,
  title text not null,
  severity text not null check (severity in ('low', 'medium', 'high')),
  severity_weight integer not null check (severity_weight in (1, 2, 3)),
  unit text not null,
  affected_count integer not null default 0,
  priority_score integer not null default 0,
  affected_case_ids_json jsonb not null default '[]'::jsonb,
  summary text not null,
  recommended_fix text not null,
  constraint findings_run_key_uniq unique (run_id, finding_key)
);

-- NO RAW TEXT stored in cost_events
create table if not exists public.cost_events (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.runs(id) on delete cascade,
  owner_id uuid not null references public.profiles(id) on delete cascade,
  check_name text not null,
  operation text not null,
  provider text not null,
  model_id text not null,
  is_local boolean not null default true,
  is_demo boolean not null default false,
  input_tokens integer,
  output_tokens integer,
  latency_ms numeric(12, 2) not null default 0,
  memory_mb numeric(10, 2),
  compute_seconds numeric(12, 4) not null default 0,
  external_fee_usd numeric(12, 6) not null default 0.000000 check (external_fee_usd = 0),
  electricity_estimate_kwh numeric(12, 6),
  retry_number integer not null default 0,
  status text not null default 'ok',
  created_at timestamptz not null default now()
);

create index if not exists idx_cost_events_run on public.cost_events (run_id);

create table if not exists public.worker_heartbeats (
  worker_id text primary key,
  status text not null default 'idle',
  current_job_id uuid,
  host_info_json jsonb not null default '{}'::jsonb,
  last_seen_at timestamptz not null default now()
);

create table if not exists public.quota_reservations (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.profiles(id) on delete cascade,
  quota_month text not null,
  idempotency_key text not null,
  run_id uuid references public.runs(id) on delete set null,
  row_count integer not null default 0,
  created_at timestamptz not null default now(),
  constraint quota_res_uniq unique (owner_id, idempotency_key)
);

create table if not exists public.email_outbox (
  id uuid primary key default gen_random_uuid(),
  to_email text not null,
  subject text not null,
  body_text text not null,
  kind text not null check (kind in ('verify_email', 'password_reset', 'notice')),
  created_at timestamptz not null default now()
);

-- Non-content audit events (retained after content deletion/expiry)
create table if not exists public.audit_events (
  id uuid primary key default gen_random_uuid(),
  actor_id uuid,
  action text not null,
  target_type text not null,
  target_id text,
  metadata_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- Enable Row-Level Security on ALL tables
alter table public.profiles enable row level security;
alter table public.policy_sets enable row level security;
alter table public.runs enable row level security;
alter table public.cases enable row level security;
alter table public.policy_rules enable row level security;
alter table public.jobs enable row level security;
alter table public.check_results enable row level security;
alter table public.findings enable row level security;
alter table public.cost_events enable row level security;
alter table public.worker_heartbeats enable row level security;
alter table public.quota_reservations enable row level security;
alter table public.email_outbox enable row level security;
alter table public.audit_events enable row level security;

-- Ownership policies (clients cannot edit plans, job states, verdicts, or costs)
create policy profiles_select_own on public.profiles for select using (auth.uid() = id);
create policy profiles_update_display_own on public.profiles for update
  using (auth.uid() = id)
  with check (
    auth.uid() = id
    and plan = (select plan from public.profiles where id = auth.uid())
    and is_operator = (select is_operator from public.profiles where id = auth.uid())
    and monthly_run_limit = (select monthly_run_limit from public.profiles where id = auth.uid())
    and row_limit = (select row_limit from public.profiles where id = auth.uid())
  );

create policy policy_sets_own on public.policy_sets for all
  using (auth.uid() = owner_id) with check (auth.uid() = owner_id);

create policy runs_select_own on public.runs for select using (auth.uid() = owner_id and deleted_at is null);
create policy runs_delete_own on public.runs for delete using (auth.uid() = owner_id);

create policy cases_select_own on public.cases for select using (auth.uid() = owner_id);
create policy policy_rules_select_own on public.policy_rules for select using (auth.uid() = owner_id);
create policy jobs_select_own on public.jobs for select using (auth.uid() = owner_id);
create policy check_results_select_own on public.check_results for select using (auth.uid() = owner_id);
create policy findings_select_own on public.findings for select using (auth.uid() = owner_id);
create policy cost_events_operator_select on public.cost_events for select
  using (exists (select 1 from public.profiles p where p.id = auth.uid() and p.is_operator = true));
create policy quota_res_select_own on public.quota_reservations for select using (auth.uid() = owner_id);

-- Private storage bucket (Supabase Storage)
insert into storage.buckets (id, name, public, file_size_limit)
values ('veridex-private', 'veridex-private', false, 5242880)
on conflict (id) do nothing;

create policy storage_veridex_own on storage.objects for all
  using (bucket_id = 'veridex-private' and auth.uid()::text = (storage.foldername(name))[1])
  with check (bucket_id = 'veridex-private' and auth.uid()::text = (storage.foldername(name))[1]);

-- Grants for restricted worker role
grant usage on schema public to veridex_worker;
grant select, update on public.jobs, public.runs to veridex_worker;
grant select on public.cases, public.policy_rules to veridex_worker;
grant select, insert, update, delete on public.check_results, public.findings, public.cost_events, public.worker_heartbeats to veridex_worker;
grant insert on public.audit_events to veridex_worker;
