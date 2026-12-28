import { useEffect, useState } from "react";
import { ApiError, apiFetch, UserProfile, VERBATIM_DISCLAIMER } from "../api";

export function MethodsPage() {
  const [data, setData] = useState<{
    status: string;
    thresholds: Record<string, number>;
    grade_bands: Array<{ grade: string; min_pct: number }>;
    frameworks: Array<{ name: string; url: string; relevance: string }>;
    validation_artifact: { status: string; note?: string; checks?: Record<string, { status: string; sample_count: number; agreement: number | null; false_pass_rate: number | null; false_fail_rate: number | null }> };
  } | null>(null);

  useEffect(() => {
    apiFetch<NonNullable<typeof data>>("/api/v1/methods").then(setData).catch(() => {});
  }, []);

  return (
    <div className="container">
      <h1>Methods &amp; Validation</h1>
      <p className="muted">
        Transparent scoring rules, provisional defaults, and validation status against held-out human-reviewed benchmarks.
      </p>

      <div className="banner banner-warn">
        <strong>Validation status:</strong> {data?.status || "Pending validation"}. Missing live validation against human-reviewed held-out references blocks launch.
      </div>

      <div className="grid-2">
        <div className="card">
          <h2>Provisional thresholds</h2>
          <table>
            <tbody>
              <tr><td>Factual accuracy pass threshold</td><td className="mono">{data?.thresholds.accuracy ?? 0.8}</td></tr>
              <tr><td>Faithfulness pass threshold</td><td className="mono">{data?.thresholds.faithfulness ?? 1.0}</td></tr>
              <tr><td>Consistency pass threshold</td><td className="mono">{data?.thresholds.consistency ?? 0.85}</td></tr>
              <tr><td>Demographic disparity review gap</td><td className="mono">{data?.thresholds.disparity_pp ?? 10} pp</td></tr>
              <tr><td>Minimum segment size</td><td className="mono">{data?.thresholds.min_segment_rows ?? 30} evaluated rows</td></tr>
              <tr><td>Contradiction pair cap</td><td className="mono">{data?.thresholds.contradiction_pair_cap ?? 10} pairs/group</td></tr>
            </tbody>
          </table>
        </div>

        <div className="card">
          <h2>Grade bands</h2>
          <p className="subtle" style={{ marginTop: 0 }}>
            Unweighted mean of available pass rates across the 5 non-disparity checks. Disparity is kept as a separate review indicator.
          </p>
          <table>
            <tbody>
              {(data?.grade_bands || []).map((g) => (
                <tr key={g.grade}>
                  <td><strong>{g.grade}</strong></td>
                  <td className="tabular">{g.min_pct}% and above</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h2>Held-out benchmark validation</h2>
        <p className="subtle" style={{ marginTop: 0 }}>
          {data?.validation_artifact.note || "Agreement = matches / decided labeled examples. False-pass and false-fail rates display N/A for zero denominators."}
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Check</th><th>Status</th><th>Samples</th><th>Agreement</th><th>False-pass rate</th><th>False-fail rate</th></tr>
            </thead>
            <tbody>
              {Object.entries(data?.validation_artifact.checks || {}).map(([name, c]) => (
                <tr key={name}>
                  <td style={{ textTransform: "capitalize" }}><strong>{name}</strong></td>
                  <td><span className="badge badge-warn">{c.status}</span></td>
                  <td className="tabular">{c.sample_count}</td>
                  <td className="tabular">{c.agreement !== null ? `${(c.agreement * 100).toFixed(1)}%` : "N/A"}</td>
                  <td className="tabular">{c.false_pass_rate !== null ? `${(c.false_pass_rate * 100).toFixed(1)}%` : "N/A"}</td>
                  <td className="tabular">{c.false_fail_rate !== null ? `${(c.false_fail_rate * 100).toFixed(1)}%` : "N/A"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h2>Standards &amp; security frameworks cited</h2>
        <ul style={{ marginBottom: 0 }}>
          {(data?.frameworks || []).map((fw) => (
            <li key={fw.name} style={{ marginBottom: 8 }}>
              <a href={fw.url} target="_blank" rel="noreferrer"><strong>{fw.name}</strong></a> — {fw.relevance}
            </li>
          ))}
        </ul>
      </div>

      <div className="disclaimer-box"><strong>Notice:</strong> {VERBATIM_DISCLAIMER}</div>
    </div>
  );
}

export function PricingPage({ user, onRefresh }: { user: UserProfile | null; onRefresh: () => Promise<void> }) {
  const [data, setData] = useState<{
    note: string;
    local_simulation_enabled: boolean;
    plans: Array<{ id: string; name: string; price_display: string; cadence: string; limits: string; note: string; stripe_test_link: string | null }>;
    addons: Array<{ name: string; price_display: string }>;
  } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<NonNullable<typeof data>>("/api/v1/pricing").then(setData).catch(() => {});
  }, []);

  async function simulate(plan: string) {
    setMsg(null);
    setErr(null);
    try {
      const res = await apiFetch<{ notice: string }>("/api/v1/billing/simulate-plan", {
        method: "POST",
        body: JSON.stringify({ plan }),
      });
      setMsg(res.notice);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Simulation unavailable.");
    }
  }

  return (
    <div className="container">
      <h1>Plans &amp; pricing</h1>
      <div className="banner banner-info">
        {data?.note || "These prices describe future customer plans only. Sandbox test mode only — no live payments enabled."}
      </div>
      {msg && <div className="banner banner-pass">{msg}</div>}
      {err && <div className="banner banner-fail">{err}</div>}

      <div className="grid-3" style={{ marginBottom: 18 }}>
        {(data?.plans || []).map((p) => (
          <div key={p.id} className="card" style={{ marginBottom: 0, display: "flex", flexDirection: "column" }}>
            <h2 style={{ marginBottom: 4 }}>{p.name}</h2>
            <div className="kpi-value" style={{ marginBottom: 4 }}>{p.price_display}</div>
            <div className="subtle" style={{ marginBottom: 12 }}>{p.cadence}</div>
            <p style={{ flex: 1 }}>{p.limits}</p>
            <p className="subtle">{p.note}</p>
            {user && data?.local_simulation_enabled && (
              <button
                type="button"
                className={`btn btn-sm ${user.plan === p.id ? "" : "btn-primary"}`}
                onClick={() => void simulate(p.id)}
                disabled={user.plan === p.id}
              >
                {user.plan === p.id ? "Current plan" : `Simulate ${p.name} (UI test)`}
              </button>
            )}
            {p.stripe_test_link && (
              <a href={p.stripe_test_link} target="_blank" rel="noreferrer" className="btn btn-sm" style={{ marginTop: 8 }}>
                Stripe sandbox link
              </a>
            )}
          </div>
        ))}
      </div>

      <div className="card">
        <h2>Additional options</h2>
        <ul style={{ marginBottom: 0 }}>
          {(data?.addons || []).map((a) => (
            <li key={a.name}><strong>{a.name}:</strong> {a.price_display}</li>
          ))}
        </ul>
      </div>

      <div className="disclaimer-box"><strong>Notice:</strong> {VERBATIM_DISCLAIMER}</div>
    </div>
  );
}

export function TermsPage() {
  return (
    <div className="container">
      <h1>Terms of Use &amp; Privacy Notice</h1>
      <div className="disclaimer-box" style={{ marginBottom: 16 }}>
        <strong>Mandatory Notice:</strong> {VERBATIM_DISCLAIMER}
      </div>
      <div className="card">
        <h2>Data retention &amp; deletion</h2>
        <p>
          Uploaded files and content-bearing derivatives (cases, policy rules, check results, findings, and evidence) expire automatically <strong>30 days</strong> after original upload. Re-running an evaluation does not extend the original expiry date.
        </p>
        <p>
          You may remove all of your uploaded data at any time using <strong>Delete my data</strong> on your dashboard. Pending jobs are cancelled immediately and cannot resurrect deleted content. Non-content audit metadata (timestamps and action codes) may be retained.
        </p>
        <h2>Data processing &amp; local inference</h2>
        <p>
          In local worker mode, model evaluation and embeddings run locally on the worker host with zero external inference API calls. Never upload real student, family, or customer personal identifiers during development or public demos.
        </p>
      </div>
    </div>
  );
}

export function OperatorPage() {
  const [data, setData] = useState<{
    external_spend_cap_usd: number;
    total_external_fee_usd: number;
    daily_job_cap: number;
    model_mode: string;
    note: string;
    worker: { online: boolean; stale: boolean; worker_id: string | null; age_seconds?: number };
    runs: Array<{ run_id: string; calls: number; input_tokens: number; output_tokens: number; latency_ms: number; compute_seconds: number; external_fee_usd: number; is_demo: boolean; models: string[] }>;
  } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<NonNullable<typeof data>>("/api/v1/operator/usage")
      .then(setData)
      .catch((e) => setErr(e instanceof ApiError ? e.message : "Operator access required."));
  }, []);

  return (
    <div className="container">
      <h1>Operator Usage &amp; Resource Monitor</h1>
      {err && <div className="banner banner-fail">{err}</div>}
      {data && (
        <>
          <div className="banner banner-info">{data.note}</div>
          <div className="grid-4" style={{ marginBottom: 18 }}>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">External Spend Cap</div>
              <div className="kpi-value">${data.external_spend_cap_usd.toFixed(2)}</div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Actual External Fees</div>
              <div className="kpi-value">${data.total_external_fee_usd.toFixed(2)}</div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Daily Job Cap</div>
              <div className="kpi-value">{data.daily_job_cap}</div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Worker</div>
              <div className="kpi-value" style={{ fontSize: 20 }}>
                {data.worker.stale ? "Stale / Offline" : "Online"}
              </div>
              <div className="subtle mono">{data.worker.worker_id || "none"}</div>
            </div>
          </div>

          <div className="card">
            <h2>Per-run model call metrics (no raw text)</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Run ID</th><th>Mode</th><th>Calls</th><th>In / Out tokens</th><th>Compute (s)</th><th>External fee</th><th>Models</th></tr>
                </thead>
                <tbody>
                  {data.runs.length === 0 ? (
                    <tr><td colSpan={7} className="muted">No model call events recorded yet.</td></tr>
                  ) : (
                    data.runs.map((r) => (
                      <tr key={r.run_id}>
                        <td className="mono">{r.run_id.slice(0, 8)}</td>
                        <td><span className={`badge ${r.is_demo ? "badge-warn" : "badge-pass"}`}>{r.is_demo ? "Demo" : "Local"}</span></td>
                        <td className="tabular">{r.calls}</td>
                        <td className="tabular">{r.input_tokens} / {r.output_tokens}</td>
                        <td className="tabular">{r.compute_seconds.toFixed(3)}</td>
                        <td className="tabular">${r.external_fee_usd.toFixed(2)}</td>
                        <td className="mono subtle">{r.models.join(", ")}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
