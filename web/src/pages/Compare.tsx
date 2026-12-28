import { useEffect, useState } from "react";
import { ApiError, apiFetch, RunListItem } from "../api";

interface CompareResult {
  left: { id: string; title: string; row_count: number; is_demo: boolean };
  right: { id: string; title: string; row_count: number; is_demo: boolean };
  counts: { fixed: number; new_failure: number; unchanged: number; unmatched: number; changed_input: number };
  config_diff: {
    fingerprint_match: boolean;
    model_drift: boolean;
    left_model: string;
    right_model: string;
  };
  details: Array<{
    case_id: string;
    bucket: string;
    input_changed?: boolean;
    left_checks?: Record<string, string>;
    right_checks?: Record<string, string>;
  }>;
}

export default function Compare() {
  const [runs, setRuns] = useState<RunListItem[]>([]);
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [data, setData] = useState<CompareResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ runs: RunListItem[] }>("/api/v1/runs")
      .then((res) => {
        setRuns(res.runs);
        if (res.runs.length >= 2) {
          setLeftId(res.runs[1].id);
          setRightId(res.runs[0].id);
        }
      })
      .catch(() => {});
  }, []);

  async function runCompare() {
    if (!leftId || !rightId) return;
    setError(null);
    try {
      const res = await apiFetch<CompareResult>(
        `/api/v1/compare?left_id=${encodeURIComponent(leftId)}&right_id=${encodeURIComponent(rightId)}`
      );
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Comparison failed.");
    }
  }

  return (
    <div className="container">
      <h1>Compare two runs</h1>
      <p className="muted">Track fixed cases, new failures, unchanged rows, unmatched IDs, changed inputs, and model drift side by side.</p>

      <div className="card">
        <div className="grid-3" style={{ alignItems: "end" }}>
          <div>
            <label htmlFor="cmp-left">Baseline run (left)</label>
            <select id="cmp-left" value={leftId} onChange={(e) => setLeftId(e.target.value)}>
              <option value="">Select run…</option>
              {runs.map((r) => (
                <option key={r.id} value={r.id}>{r.title} ({r.row_count} rows)</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="cmp-right">Comparison run (right)</label>
            <select id="cmp-right" value={rightId} onChange={(e) => setRightId(e.target.value)}>
              <option value="">Select run…</option>
              {runs.map((r) => (
                <option key={r.id} value={r.id}>{r.title} ({r.row_count} rows)</option>
              ))}
            </select>
          </div>
          <div>
            <button type="button" className="btn btn-primary" disabled={!leftId || !rightId} onClick={() => void runCompare()}>
              Compare
            </button>
          </div>
        </div>
      </div>

      {error && <div className="banner banner-fail">{error}</div>}

      {data && (
        <>
          {data.config_diff.model_drift && (
            <div className="banner banner-warn">
              <strong>Model drift detected:</strong> {data.config_diff.left_model} vs {data.config_diff.right_model}.
            </div>
          )}
          <div className="grid-4" style={{ marginBottom: 18 }}>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Fixed</div>
              <div className="kpi-value">{data.counts.fixed}</div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">New failures</div>
              <div className="kpi-value">{data.counts.new_failure}</div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Changed input</div>
              <div className="kpi-value">{data.counts.changed_input}</div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Unmatched</div>
              <div className="kpi-value">{data.counts.unmatched}</div>
            </div>
          </div>

          <div className="card">
            <h2>Case-by-case comparison</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>case_id</th><th>Change bucket</th><th>Left checks</th><th>Right checks</th></tr>
                </thead>
                <tbody>
                  {data.details.map((d) => (
                    <tr key={d.case_id}>
                      <td className="mono">{d.case_id}</td>
                      <td>
                        <span className={`badge ${d.bucket === "fixed" ? "badge-pass" : d.bucket === "new_failure" ? "badge-fail" : "badge-info"}`}>
                          {d.bucket.replace("_", " ")}
                        </span>
                      </td>
                      <td className="mono subtle">{JSON.stringify(d.left_checks || {})}</td>
                      <td className="mono subtle">{JSON.stringify(d.right_checks || {})}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
