import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  apiFetch,
  downloadWithAuth,
  EvidenceItem,
  ReportSummary,
  UserProfile,
  VERBATIM_DISCLAIMER,
} from "../api";

interface Props {
  user: UserProfile;
}

interface ProgressResponse {
  run_id: string;
  run_status: string;
  stage: string;
  completed_units: number;
  total_units: number;
  last_error: string | null;
  worker: { online: boolean; stale: boolean; worker_id: string | null };
}

export default function RunDetail({ user }: Props) {
  const { id } = useParams<{ id: string }>();
  const nav = useNavigate();
  const [progress, setProgress] = useState<ProgressResponse | null>(null);
  const [report, setReport] = useState<ReportSummary | null>(null);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [evCheck, setEvCheck] = useState("");
  const [evStatus, setEvStatus] = useState("");
  const [evSearch, setEvSearch] = useState("");
  const [evOpenId, setEvOpenId] = useState<string | null>(null);
  const [volInput, setVolInput] = useState("");
  const [costInput, setCostInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadReport = useCallback(async () => {
    if (!id) return;
    const rep = await apiFetch<ReportSummary>(`/api/v1/runs/${id}/results`);
    setReport(rep);
    setVolInput(rep.exposure.monthly_volume !== null ? String(rep.exposure.monthly_volume) : "");
    setCostInput(rep.exposure.cost_per_error_usd !== null ? String(rep.exposure.cost_per_error_usd) : "");
  }, [id]);

  const loadEvidence = useCallback(async (check?: string, st?: string, q?: string) => {
    if (!id) return;
    const params = new URLSearchParams();
    if (check) params.set("check_name", check);
    if (st) params.set("status", st);
    if (q) params.set("q", q);
    const res = await apiFetch<{ items: EvidenceItem[] }>(`/api/v1/runs/${id}/evidence?${params.toString()}`);
    setEvidence(res.items);
  }, [id]);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    let timer: number | undefined;
    let attempt = 0;

    async function poll() {
      try {
        const p = await apiFetch<ProgressResponse>(`/api/v1/runs/${id}/progress`);
        if (cancelled) return;
        setProgress(p);
        setLoading(false);
        if (p.run_status === "queued" || p.run_status === "running") {
          attempt += 1;
          const delay = Math.min(5000, 1000 * Math.pow(1.25, Math.min(attempt, 6)));
          timer = window.setTimeout(poll, delay);
        } else {
          await loadReport();
          await loadEvidence();
        }
      } catch (err) {
        if (cancelled) return;
        setLoading(false);
        setError(err instanceof ApiError ? err.message : "Could not load evaluation.");
      }
    }

    void poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [id, loadReport, loadEvidence]);

  async function handleUpdateExposure(e: FormEvent) {
    e.preventDefault();
    if (!id) return;
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/api/v1/runs/${id}/exposure`, {
        method: "PATCH",
        body: JSON.stringify({
          monthly_volume: volInput.trim() === "" ? null : Number(volInput),
          cost_per_error_usd: costInput.trim() === "" ? null : Number(costInput),
        }),
      });
      await loadReport();
      setNotice("Exposure estimate updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update exposure inputs.");
    }
  }

  async function handleRerun() {
    if (!id) return;
    try {
      const res = await apiFetch<{ id: string }>(`/api/v1/runs/${id}/rerun`, { method: "POST" });
      nav(`/runs/${res.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Re-run failed.");
    }
  }

  async function handleExport(kind: "csv" | "pdf" | "html") {
    if (!id) return;
    setError(null);
    try {
      await downloadWithAuth(`/api/v1/runs/${id}/export/${kind}`, `veridex-${id.slice(0, 8)}.${kind}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Export failed.");
    }
  }

  if (loading) {
    return <div className="container"><p className="muted">Loading evaluation…</p></div>;
  }

  if (error && !progress && !report) {
    return (
      <div className="container">
        <div className="banner banner-fail">{error}</div>
        <Link to="/dashboard" className="btn">Back to dashboard</Link>
      </div>
    );
  }

  // Active processing view
  if (progress && (progress.run_status === "queued" || progress.run_status === "running")) {
    const pct = progress.total_units > 0 ? Math.min(100, Math.round((progress.completed_units / progress.total_units) * 100)) : 5;
    return (
      <div className="container">
        <div className="card">
          <h1>Evaluation in progress</h1>
          <p className="muted">
            Status: <span className="badge badge-info">{progress.run_status}</span> · Stage: <strong className="mono">{progress.stage}</strong>
          </p>
          <div className="progress-track" style={{ margin: "14px 0" }}>
            <div className="progress-fill" style={{ width: `${Math.max(5, pct)}%` }} />
          </div>
          <p className="subtle tabular">
            {progress.completed_units} of {progress.total_units} progress units complete. Safe to refresh or return later.
          </p>
          {progress.worker.stale && (
            <div className="banner banner-warn">
              <strong>Worker appears offline or stale.</strong> Start the worker process (<span className="mono">make dev-worker</span>) to resume this job.
            </div>
          )}
          <Link to="/dashboard" className="btn">Back to dashboard</Link>
        </div>
      </div>
    );
  }

  if (!report) {
    return <div className="container"><p className="muted">Preparing report…</p></div>;
  }

  return (
    <div className="container">
      <div className="row-between" style={{ marginBottom: 12 }}>
        <div>
          <Link to="/dashboard" className="subtle">← Back to dashboard</Link>
          <h1 style={{ marginTop: 4 }}>{report.title}</h1>
          <p className="subtle" style={{ margin: 0 }}>
            Run ID: <span className="mono">{report.run_id.slice(0, 8)}</span> · {report.row_count} rows · Mode: <strong>{report.is_demo ? "Demo fixture" : "Local model"}</strong>
            {report.expires_at && ` · Expires ${new Date(report.expires_at).toLocaleDateString()}`}
          </p>
        </div>
        <div className="row-gap">
          <button type="button" className="btn btn-sm" onClick={() => void handleExport("csv")}>Export CSV</button>
          <button type="button" className="btn btn-sm" onClick={() => void handleExport("html")}>Printable HTML</button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => void handleExport("pdf")}
            title={user.features.pdf_export ? "Download PDF report" : "Included on Starter/Team/Sponsor Test plans"}
          >
            Export PDF
          </button>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => void handleRerun()}>Re-run</button>
        </div>
      </div>

      {report.is_demo && (
        <div className="banner banner-warn">
          <strong>Demo result:</strong> Synthetic fixture model responses were used. Results verify the pipeline, database, queue, scoring logic, and exports — not live model accuracy.
        </div>
      )}

      {report.unresolved_errors > 0 && (
        <div className="banner banner-fail">
          <strong>Grade withheld:</strong> {report.unresolved_errors} check item(s) returned errors. Errors never count as passes.
        </div>
      )}

      {error && <div className="banner banner-fail" role="alert">{error}</div>}
      {notice && <div className="banner banner-pass" role="status">{notice}</div>}

      {/* Question 4: First fix right at the top */}
      {report.top_fix ? (
        <div className="card priority-card">
          <div className="kpi-label" style={{ color: "var(--fail-ink)" }}>1. Highest-priority fix</div>
          <h2 style={{ marginBottom: 6 }}>
            {report.top_fix.title}{" "}
            <span className="badge badge-fail">
              {report.top_fix.affected_count} {report.top_fix.unit}(s) affected
            </span>
          </h2>
          <p style={{ margin: "0 0 8px" }}>{report.top_fix.recommended_fix}</p>
          <div className="subtle mono">
            Priority calculation: {report.top_fix.calculation} · Affected case IDs: {report.top_fix.affected_case_ids.slice(0, 8).join(", ")}
          </div>
        </div>
      ) : (
        <div className="card banner-pass">
          <strong>No failing findings recorded</strong> across the eligible checks evaluated in this run.
        </div>
      )}

      {/* KPI Row */}
      <div className="grid-4" style={{ marginBottom: 18 }}>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">Overall grade</div>
          <div className="kpi-value">{report.grade.letter}</div>
          <div className="subtle">{report.grade.score_pct !== null ? `${report.grade.score_pct}% unweighted mean` : report.grade.reason}</div>
        </div>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">Coverage</div>
          <div className="kpi-value">{report.contributing_check_count} / {report.total_non_disparity_checks}</div>
          <div className="subtle">{report.coverage_limited ? "Limited coverage (<3 checks)" : "Non-disparity checks scored"}</div>
        </div>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">Monthly exposure</div>
          <div className="kpi-value">
            {report.exposure.available && report.exposure.combined_estimated_monthly_usd !== null
              ? `$${report.exposure.combined_estimated_monthly_usd.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
              : "N/A"}
          </div>
          <div className="subtle">
            {report.exposure.available
              ? `${report.exposure.distinct_failed_rows}/${report.exposure.distinct_evaluated_rows} distinct rows failed`
              : "Add volume & cost below"}
          </div>
        </div>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">External API fees</div>
          <div className="kpi-value">$0.00</div>
          <div className="subtle">Local-only spend cap enforced</div>
        </div>
      </div>

      {/* Six Checks Table */}
      <div className="card">
        <h2>All six checks</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Check</th>
                <th>Unit</th>
                <th>Pass / Total</th>
                <th>Pass rate</th>
                <th>Skipped</th>
                <th>Errors</th>
                <th>Threshold</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {report.checks.map((c) => (
                <tr key={c.check_name}>
                  <td>
                    <strong>{c.label}</strong>
                    {c.note && <div className="subtle">{c.note}</div>}
                  </td>
                  <td>{c.unit}</td>
                  <td className="tabular">{c.passes}/{c.denominator}</td>
                  <td className="tabular">{c.pass_rate_pct !== null ? `${c.pass_rate_pct.toFixed(1)}%` : "N/A"}</td>
                  <td className="tabular">{c.skipped}</td>
                  <td className="tabular">{c.errors}</td>
                  <td className="tabular">{c.threshold !== null ? String(c.threshold) : "—"}</td>
                  <td>
                    <span
                      className={`badge ${
                        c.status_label === "Pass"
                          ? "badge-pass"
                          : c.status_label === "Fail" || c.status_label === "Error"
                          ? "badge-fail"
                          : "badge-warn"
                      }`}
                    >
                      {c.status_label}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Exposure Calculator */}
      <div className="card">
        <h2>Estimated monthly exposure (scenario)</h2>
        <form onSubmit={handleUpdateExposure} className="grid-3" style={{ alignItems: "end", marginBottom: 12 }}>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="exp-vol">Monthly interaction volume</label>
            <input id="exp-vol" type="number" min={0} value={volInput} onChange={(e) => setVolInput(e.target.value)} />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="exp-cost">Cost per wrong answer (USD)</label>
            <input id="exp-cost" type="number" min={0} step="0.01" value={costInput} onChange={(e) => setCostInput(e.target.value)} />
          </div>
          <div>
            <button type="submit" className="btn btn-primary">Recalculate</button>
          </div>
        </form>
        {report.exposure.available ? (
          <div className="banner banner-info mono">{report.exposure.arithmetic}</div>
        ) : (
          <p className="subtle">{report.exposure.reason}</p>
        )}
        <p className="subtle" style={{ marginBottom: 8 }}>{report.exposure.disclaimer}</p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Individual check scenario (do not sum)</th>
                <th>Failed / Evaluated</th>
                <th>Estimated monthly cost</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(report.exposure.per_check_scenarios).map(([k, s]) => (
                <tr key={k}>
                  <td>{s.label}</td>
                  <td className="tabular">{s.failed}/{s.evaluated}</td>
                  <td className="tabular">
                    {s.estimated_monthly_usd !== null ? `$${s.estimated_monthly_usd.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "N/A"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Disparity Details */}
      {report.disparity_meta?.comparisons && report.disparity_meta.comparisons.length > 0 && (
        <div className="card">
          <h2>Demographic disparity review (descriptive only)</h2>
          <p className="subtle" style={{ marginTop: 0 }}>
            Segments with fewer than {report.disparity_meta.min_segment_rows || 30} evaluated rows are marked <strong>Too small to interpret</strong> and excluded from gap calculations. Differences do not establish cause or bias.
          </p>
          {report.disparity_meta.comparisons.map((cmp) => (
            <div key={cmp.check_name} style={{ marginBottom: 14 }}>
              <h3>
                {cmp.check_name}{" "}
                {cmp.eligible && cmp.gap_pp !== null ? (
                  <span className={`badge ${cmp.flagged ? "badge-warn" : "badge-pass"}`}>
                    Gap: {cmp.gap_pp.toFixed(1)} pp {cmp.flagged ? "(Review)" : "(Below threshold)"}
                  </span>
                ) : (
                  <span className="badge">Not interpretable</span>
                )}
              </h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Segment</th><th>Passes / Evaluated</th><th>Untested</th><th>Pass rate</th><th>Status</th></tr>
                  </thead>
                  <tbody>
                    {Object.entries(cmp.segments).map(([seg, st]) => (
                      <tr key={seg}>
                        <td><strong>{seg}</strong></td>
                        <td className="tabular">{st.passes}/{st.evaluated}</td>
                        <td className="tabular">{st.untested}</td>
                        <td className="tabular">{st.pass_rate_pct !== null ? `${st.pass_rate_pct.toFixed(1)}%` : "N/A"}</td>
                        <td>
                          <span className={`badge ${st.too_small ? "badge-warn" : "badge-info"}`}>{st.label}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Ranked Fixes */}
      <div className="card">
        <h2>Ranked fixes</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Issue</th><th>Severity</th><th>Affected × Weight</th><th>Recommended action</th></tr>
            </thead>
            <tbody>
              {report.findings.length === 0 ? (
                <tr><td colSpan={4} className="muted">No failing findings recorded.</td></tr>
              ) : (
                report.findings.map((f) => (
                  <tr key={f.finding_key}>
                    <td>
                      <strong>{f.title}</strong>
                      <div className="subtle">{f.summary}</div>
                    </td>
                    <td>
                      <span className={`badge ${f.severity === "high" ? "badge-fail" : "badge-warn"}`}>{f.severity}</span>
                    </td>
                    <td className="mono tabular">{f.calculation}</td>
                    <td>{f.recommended_fix}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Searchable Evidence */}
      <div className="card">
        <h2>Evidence explorer</h2>
        <div className="grid-4" style={{ marginBottom: 12, alignItems: "end" }}>
          <div>
            <label htmlFor="ev-check">Check</label>
            <select id="ev-check" value={evCheck} onChange={(e) => setEvCheck(e.target.value)}>
              <option value="">All checks</option>
              <option value="accuracy">Accuracy</option>
              <option value="faithfulness">Faithfulness</option>
              <option value="policy">Policy</option>
              <option value="contradiction">Contradiction</option>
              <option value="consistency">Consistency</option>
              <option value="disparity">Disparity</option>
            </select>
          </div>
          <div>
            <label htmlFor="ev-status">Status</label>
            <select id="ev-status" value={evStatus} onChange={(e) => setEvStatus(e.target.value)}>
              <option value="">All statuses</option>
              <option value="fail">Fail</option>
              <option value="pass">Pass</option>
              <option value="skipped">Skipped</option>
              <option value="error">Error</option>
            </select>
          </div>
          <div>
            <label htmlFor="ev-q">Search</label>
            <input id="ev-q" type="text" value={evSearch} onChange={(e) => setEvSearch(e.target.value)} placeholder="Case ID, text, reason…" />
          </div>
          <div>
            <button type="button" className="btn btn-primary" onClick={() => void loadEvidence(evCheck, evStatus, evSearch)}>
              Filter
            </button>
          </div>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Check / Unit</th><th>Case ID(s)</th><th>Status</th><th>Score</th><th>Reason</th><th></th></tr>
            </thead>
            <tbody>
              {evidence.map((ev) => (
                <>
                  <tr key={ev.id}>
                    <td>
                      <strong>{ev.check_name}</strong>
                      <div className="subtle">{ev.unit}{ev.rule_id ? ` · ${ev.rule_id}` : ""}</div>
                    </td>
                    <td className="mono">{ev.case_ids.slice(0, 4).join(", ")}{ev.case_ids.length > 4 ? "…" : ""}</td>
                    <td>
                      <span className={`badge ${ev.status === "pass" ? "badge-pass" : ev.status === "fail" ? "badge-fail" : "badge-warn"}`}>
                        {ev.status}
                      </span>
                    </td>
                    <td className="tabular">{ev.score !== null ? ev.score.toFixed(2) : "—"}</td>
                    <td>{ev.reason}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setEvOpenId(evOpenId === ev.id ? null : ev.id)}
                      >
                        {evOpenId === ev.id ? "Hide" : "Inspect"}
                      </button>
                    </td>
                  </tr>
                  {evOpenId === ev.id && (
                    <tr key={`${ev.id}-detail`}>
                      <td colSpan={6} style={{ background: "var(--surface-subtle)" }}>
                        {ev.policy_rule && (
                          <div style={{ marginBottom: 8 }}>
                            <strong>Rule {ev.policy_rule.rule_id} ({ev.policy_rule.type}, {ev.policy_rule.mode}):</strong>{" "}
                            {ev.policy_rule.rule}
                          </div>
                        )}
                        {ev.cases.map((c) => (
                          <div key={c.case_id} className="card" style={{ marginBottom: 8, padding: 12 }}>
                            <div className="mono subtle">case_id: {c.case_id}{c.repeat_group ? ` · group: ${c.repeat_group}` : ""}{c.segment ? ` · segment: ${c.segment}` : ""}</div>
                            <div><strong>Prompt:</strong> {c.prompt}</div>
                            <div><strong>Response:</strong> {c.response}</div>
                            {c.expected_answer && <div><strong>Expected:</strong> {c.expected_answer}</div>}
                            {c.context && <div><strong>Context:</strong> {c.context}</div>}
                          </div>
                        ))}
                      </td>
                    </tr>
                  )}
                </>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Immutable Run Manifest */}
      <details className="card">
        <summary style={{ cursor: "pointer", fontWeight: 700 }}>Run manifest &amp; configuration fingerprint</summary>
        <p className="subtle">Config fingerprint (independent of timestamps/IDs): <span className="mono">{report.config_fingerprint}</span></p>
        <pre className="code-block">{JSON.stringify(report.manifest || {}, null, 2)}</pre>
      </details>

      <div className="disclaimer-box">
        <strong>Notice:</strong> {report.disclaimer || VERBATIM_DISCLAIMER}
      </div>
    </div>
  );
}
