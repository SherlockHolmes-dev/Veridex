import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, apiFetch, HealthInfo, QuotaInfo, RunListItem, UserProfile } from "../api";

interface Props {
  user: UserProfile;
  quota: QuotaInfo | null;
  health: HealthInfo | null;
  onRefresh: () => Promise<void>;
}

interface SampleEntry {
  filename: string;
  description: string;
}

export default function Dashboard({ user, quota, health, onRefresh }: Props) {
  const [runs, setRuns] = useState<RunListItem[]>([]);
  const [samples, setSamples] = useState<SampleEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [deleteMsg, setDeleteMsg] = useState<string | null>(null);

  async function loadRuns() {
    setLoading(true);
    setError(null);
    try {
      const [r, s] = await Promise.all([
        apiFetch<{ runs: RunListItem[] }>("/api/v1/runs"),
        apiFetch<{ samples: SampleEntry[] }>("/api/v1/samples"),
      ]);
      setRuns(r.runs);
      setSamples(s.samples);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load dashboard.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadRuns();
  }, []);

  async function handleDeleteRun(id: string) {
    if (!window.confirm("Delete this evaluation and its stored file permanently?")) return;
    try {
      await apiFetch(`/api/v1/runs/${id}`, { method: "DELETE" });
      await loadRuns();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed.");
    }
  }

  async function handleDeleteAllData() {
    setDeleteMsg(null);
    setError(null);
    try {
      const res = await apiFetch<{ runs_deleted: number; retained_metadata: string }>(
        "/api/v1/account/data",
        {
          method: "DELETE",
          body: JSON.stringify({ confirmation: deleteConfirm }),
        }
      );
      setDeleteConfirm("");
      setDeleteMsg(`Deleted ${res.runs_deleted} run(s). ${res.retained_metadata}`);
      await loadRuns();
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Deletion failed.");
    }
  }

  return (
    <div className="container">
      <div className="row-between" style={{ marginBottom: 16 }}>
        <div>
          <h1>Evaluation Dashboard</h1>
          <p className="muted" style={{ margin: 0 }}>
            {user.display_name || user.email} · Plan: <strong>{user.plan_label}</strong>
            {!user.email_verified && (
              <span className="badge badge-warn" style={{ marginLeft: 8 }}>Email unverified</span>
            )}
          </p>
        </div>
        <div className="row-gap">
          <Link to="/compare" className="btn">Compare runs</Link>
          <Link to="/new" className="btn btn-primary">New evaluation</Link>
        </div>
      </div>

      {health?.is_demo_mode && (
        <div className="banner banner-warn">
          <strong>Demo Fixture Mode active:</strong> Evaluations substitute local model calls with synthetic deterministic fixtures and are labeled <strong>Demo</strong>. Database, job queue, scoring logic, and exports are real.
        </div>
      )}

      {health?.worker.stale && (
        <div className="banner banner-warn">
          <strong>Worker heartbeat stale or offline:</strong> Start the worker process (<span className="mono">make dev-worker</span>) to process queued jobs.
        </div>
      )}

      {error && <div className="banner banner-fail" role="alert">{error}</div>}
      {deleteMsg && <div className="banner banner-pass" role="status">{deleteMsg}</div>}

      <div className="grid-3" style={{ marginBottom: 18 }}>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">Monthly Runs ({quota?.month || "UTC"})</div>
          <div className="kpi-value">
            {quota ? `${quota.runs_used} / ${quota.runs_limit}` : "—"}
          </div>
          <div className="subtle">
            {quota ? `${quota.runs_remaining} remaining this month` : ""}
          </div>
        </div>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">Row Limit Per Run</div>
          <div className="kpi-value">{user.row_limit}</div>
          <div className="subtle">Global max 500 rows · 5 MiB file cap</div>
        </div>
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="kpi-label">External Inference Fees</div>
          <div className="kpi-value">$0.00</div>
          <div className="subtle">Hard $0 external spend cap enforced</div>
        </div>
      </div>

      <div className="card">
        <div className="row-between" style={{ marginBottom: 10 }}>
          <h2>Previous runs</h2>
          <button type="button" className="btn btn-sm" onClick={() => void loadRuns()}>Refresh</button>
        </div>

        {loading ? (
          <p className="muted">Loading evaluations…</p>
        ) : runs.length === 0 ? (
          <div className="card-muted" style={{ padding: 18, borderRadius: 6 }}>
            <p style={{ margin: "0 0 8px" }}><strong>No evaluations yet.</strong></p>
            <p className="subtle" style={{ margin: "0 0 12px" }}>
              Download one of the synthetic sample files below, then click <strong>New evaluation</strong> to see the full workflow.
            </p>
            <Link to="/new" className="btn btn-primary btn-sm">Start your first evaluation</Link>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Status</th>
                  <th>Grade</th>
                  <th>Coverage</th>
                  <th>Rows</th>
                  <th>Uploaded</th>
                  <th>Expires</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link to={`/runs/${r.id}`}><strong>{r.title}</strong></Link>
                      <div className="subtle mono">{r.source_filename}</div>
                    </td>
                    <td>
                      <span
                        className={`badge ${
                          r.status === "complete"
                            ? "badge-pass"
                            : r.status === "failed"
                            ? "badge-fail"
                            : r.status === "partial" || r.status === "awaiting_review"
                            ? "badge-warn"
                            : "badge-info"
                        }`}
                      >
                        {r.status.replace("_", " ")}
                      </span>
                      {r.is_demo && (
                        <span className="badge badge-warn" style={{ marginLeft: 4 }}>Demo</span>
                      )}
                    </td>
                    <td className="tabular"><strong>{r.grade || "—"}</strong></td>
                    <td className="tabular">{r.contributing_check_count}/5 checks</td>
                    <td className="tabular">{r.row_count}</td>
                    <td className="subtle">{new Date(r.created_at).toLocaleDateString()}</td>
                    <td className="subtle">{new Date(r.expires_at).toLocaleDateString()}</td>
                    <td>
                      <div className="row-gap">
                        <Link to={`/runs/${r.id}`} className="btn btn-sm">Open</Link>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          onClick={() => void handleDeleteRun(r.id)}
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <h2>Sample downloads</h2>
          <p className="subtle" style={{ marginTop: 0 }}>
            Public synthetic fixtures matching the exact input specification.
          </p>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {samples.map((s) => (
              <li key={s.filename} style={{ marginBottom: 6, fontSize: 13.5 }}>
                <a href={`/api/v1/samples/${encodeURIComponent(s.filename)}`} download>
                  <strong>{s.filename}</strong>
                </a>{" "}
                <span className="muted">— {s.description}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="card">
          <h2>Privacy &amp; data deletion</h2>
          <p className="subtle" style={{ marginTop: 0 }}>
            Uploads and derived reports expire automatically <strong>30 days</strong> from original upload.
            Re-running does not reset expiry. To remove everything immediately, type <span className="mono">DELETE MY DATA</span> below.
          </p>
          <div className="field">
            <label htmlFor="delete-confirm">Confirmation phrase</label>
            <input
              id="delete-confirm"
              type="text"
              value={deleteConfirm}
              onChange={(e) => setDeleteConfirm(e.target.value)}
              placeholder="DELETE MY DATA"
            />
          </div>
          <button
            type="button"
            className="btn btn-danger"
            disabled={deleteConfirm.trim().toUpperCase() !== "DELETE MY DATA"}
            onClick={() => void handleDeleteAllData()}
          >
            Delete my data
          </button>
        </div>
      </div>
    </div>
  );
}
