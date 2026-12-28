export const VERBATIM_DISCLAIMER =
  "Veridex reports what it measured on the file it was given. It does not certify a system as safe, fair, or legally compliant.";

export interface UserProfile {
  id: string;
  email: string;
  display_name: string;
  plan: string;
  plan_label: string;
  is_operator: boolean;
  email_verified: boolean;
  monthly_run_limit: number;
  row_limit: number;
  features: {
    pdf_export: boolean;
    csv_export: boolean;
    comparison: boolean;
    policy_sets: boolean;
    all_six_checks: boolean;
  };
}

export interface QuotaInfo {
  month: string;
  runs_used: number;
  runs_limit: number;
  runs_remaining: number;
  row_limit: number;
}

export interface HealthInfo {
  status: string;
  version: string;
  env: string;
  database_engine: string;
  model_mode: string;
  is_demo_mode: boolean;
  external_spend_cap_usd: number;
  worker: {
    online: boolean;
    stale: boolean;
    age_seconds?: number;
    last_seen_at: string | null;
    worker_id: string | null;
  };
  warnings: string[];
}

export interface RunListItem {
  id: string;
  title: string;
  source_filename: string;
  status: string;
  is_demo: boolean;
  row_count: number;
  policy_count: number;
  grade: string | null;
  contributing_check_count: number;
  parent_run_id: string | null;
  created_at: string;
  expires_at: string;
}

export interface PolicyRuleInput {
  rule_id: string;
  type: "must_include" | "must_not_include" | "must_refer_to_human";
  rule: string;
  mode?: "literal" | "safe_pattern" | "natural_language";
  scope?: string;
}

export interface ValidationResult {
  valid: boolean;
  file_format: string;
  sha256: string;
  row_count: number;
  policy_count: number;
  columns_present: string[];
  columns_missing: string[];
  errors: { row: number | null; column: string | null; message: string }[];
  pii_warnings: {
    source: string;
    row_index: number;
    case_id?: string;
    rule_id?: string;
    field: string;
    pii_type: string;
    masked_preview: string;
    message: string;
  }[];
  eligibility: Record<string, { eligible: boolean; reason?: string; eligible_count?: number; total_rows?: number; possible_pairs?: number; planned_pairs?: number } | boolean>;
  notes: string[];
  preview_rows: Record<string, string | null>[];
  parsed_rules: PolicyRuleInput[];
}

export interface FindingItem {
  finding_key: string;
  check_name: string;
  rule_or_issue: string;
  title: string;
  severity: "low" | "medium" | "high";
  severity_weight: number;
  unit: string;
  affected_count: number;
  priority_score: number;
  affected_case_ids: string[];
  summary: string;
  recommended_fix: string;
  calculation: string;
}

export interface CheckSummaryItem {
  check_name: string;
  label: string;
  unit: string;
  passes: number;
  fails: number;
  skipped: number;
  errors: number;
  denominator: number;
  pass_rate: number | null;
  pass_rate_pct: number | null;
  threshold: number | null;
  status_label: string;
  note: string;
}

export interface ExposureSummary {
  available: boolean;
  reason: string | null;
  monthly_volume: number | null;
  cost_per_error_usd: number | null;
  distinct_evaluated_rows: number;
  distinct_failed_rows: number;
  failure_fraction: number | null;
  combined_estimated_monthly_usd: number | null;
  arithmetic: string | null;
  per_check_scenarios: Record<
    string,
    { label: string; evaluated: number; failed: number; failure_rate: number | null; estimated_monthly_usd: number | null }
  >;
  disclaimer: string;
}

export interface ReportSummary {
  run_id: string;
  title: string;
  is_demo: boolean;
  model_mode: string;
  row_count: number;
  checks: CheckSummaryItem[];
  contributing_check_count: number;
  total_non_disparity_checks: number;
  coverage_limited: boolean;
  unresolved_errors: number;
  grade: { letter: string; score_pct: number | null; reason: string };
  exposure: ExposureSummary;
  findings: FindingItem[];
  top_fix: FindingItem | null;
  contradiction_meta: Record<string, number>;
  disparity_meta: {
    min_segment_rows?: number;
    gap_threshold_pp?: number;
    small_segments?: Record<string, number>;
    comparisons?: Array<{
      check_name: string;
      eligible: boolean;
      gap_pp: number | null;
      flagged?: boolean;
      reason?: string;
      lowest_segment?: string;
      highest_segment?: string;
      segments: Record<
        string,
        { passes: number; evaluated: number; untested: number; pass_rate_pct: number | null; too_small: boolean; label: string }
      >;
    }>;
  };
  disclaimer: string;
  manifest?: Record<string, unknown>;
  config_fingerprint?: string;
  expires_at?: string;
  original_uploaded_at?: string;
  parent_run_id?: string | null;
  notes?: string[];
}

export interface EvidenceItem {
  id: string;
  check_name: string;
  unit: string;
  unit_key: string;
  case_ids: string[];
  repeat_group: string | null;
  segment: string | null;
  rule_id: string | null;
  status: "pass" | "fail" | "skipped" | "error";
  score: number | null;
  threshold: number | null;
  reason: string;
  evidence: Record<string, unknown>;
  cases: Array<{
    case_id: string;
    prompt: string;
    response: string;
    expected_answer: string | null;
    context: string | null;
    repeat_group: string | null;
    segment: string | null;
    outcome: string | null;
  }>;
  policy_rule?: { rule_id: string; type: string; rule: string; mode: string; scope: string | null };
}

const TOKEN_KEY = "veridex_access_token";

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore storage quota errors
  }
}

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers || {});
  const token = getStoredToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(path, {
    ...options,
    headers,
    credentials: "include",
  });

  if (!resp.ok) {
    let payload: unknown = null;
    try {
      payload = await resp.json();
    } catch {
      payload = await resp.text();
    }
    const detail = (payload as { detail?: unknown })?.detail ?? payload;
    const msg =
      typeof detail === "string"
        ? detail
        : (detail as { message?: string })?.message || `Request failed (${resp.status})`;
    throw new ApiError(resp.status, msg, detail);
  }

  return (await resp.json()) as T;
}

export async function downloadWithAuth(path: string, filename: string): Promise<void> {
  const headers = new Headers();
  const token = getStoredToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const resp = await fetch(path, { headers, credentials: "include" });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: `Download failed (${resp.status})` }));
    throw new ApiError(resp.status, String(err.detail || "Download failed"), err);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
