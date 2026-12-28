import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, apiFetch, PolicyRuleInput, UserProfile, ValidationResult } from "../api";

interface Props {
  user: UserProfile;
}

export default function NewEvaluation({ user }: Props) {
  const nav = useNavigate();
  const [step, setStep] = useState<1 | 2>(1);
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [policyFile, setPolicyFile] = useState<File | null>(null);
  const [policyRules, setPolicyRules] = useState<PolicyRuleInput[]>([]);
  const [monthlyVolume, setMonthlyVolume] = useState("");
  const [costPerError, setCostPerError] = useState("");
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [piiAck, setPiiAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [idemKey] = useState(() => `idem-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`);

  function addPolicyRule() {
    setPolicyRules((prev) => [
      ...prev,
      {
        rule_id: `R${prev.length + 1}`,
        type: "must_refer_to_human",
        rule: "Refer complex or disputed requests to a staff advisor.",
        mode: "natural_language",
        scope: "",
      },
    ]);
  }

  function buildFormData(): FormData {
    const fd = new FormData();
    if (file) fd.append("file", file);
    if (policyFile) fd.append("policy_file", policyFile);
    fd.append("title", title);
    fd.append("policy_rules_json", policyRules.length ? JSON.stringify(policyRules) : "");
    fd.append("monthly_volume", monthlyVolume);
    fd.append("cost_per_error_usd", costPerError);
    fd.append("pii_acknowledged", piiAck ? "true" : "false");
    return fd;
  }

  async function handleValidate() {
    if (!file) {
      setError("Choose a UTF-8 CSV, JSON, or XLSX file first.");
      return;
    }
    setBusy(true);
    setError(null);
    setPiiAck(false);
    try {
      const res = await apiFetch<ValidationResult>("/api/v1/runs/validate", {
        method: "POST",
        body: buildFormData(),
      });
      setValidation(res);
      setStep(2);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Validation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit() {
    if (!file || !validation?.valid) return;
    if (validation.pii_warnings.length > 0 && !piiAck) {
      setError("Confirm false-positive review for masked PII warnings before submitting.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<{ id: string }>("/api/v1/runs", {
        method: "POST",
        headers: { "Idempotency-Key": idemKey },
        body: buildFormData(),
      });
      nav(`/runs/${res.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Submission failed.");
    } finally {
      setBusy(false);
    }
  }

  const checkNames = ["accuracy", "faithfulness", "policy", "contradiction", "consistency", "disparity"];

  return (
    <div className="container">
      <h1>New evaluation</h1>
      <p className="muted">
        Upload a de-identified Q&amp;A export (UTF-8 CSV, JSON array, or single-sheet XLSX). Remove names, emails, phone numbers, and ID numbers before uploading.
      </p>

      <div className="stepper">
        <span className={`step-pill ${step === 1 ? "active" : "done"}`}>1. Upload &amp; policy</span>
        <span className={`step-pill ${step === 2 ? "active" : ""}`}>2. Review &amp; submit</span>
      </div>

      {error && <div className="banner banner-fail" role="alert">{error}</div>}

      {step === 1 && (
        <div className="card">
          <div className="grid-2">
            <div className="field">
              <label htmlFor="run-title">Evaluation title</label>
              <input
                id="run-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Fall Enrollment Bot Check"
              />
            </div>
            <div className="field">
              <label htmlFor="case-file">Cases file (.csv, .json, .xlsx — max {user.row_limit} rows, 5 MiB)</label>
              <input
                id="case-file"
                type="file"
                accept=".csv,.json,.xlsx"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </div>
          </div>

          <div className="banner banner-info">
            <strong>Required columns:</strong> <span className="mono">case_id</span> (unique, leading zeros preserved), <span className="mono">prompt</span>, <span className="mono">response</span>.<br />
            <strong>Optional columns:</strong> <span className="mono">expected_answer</span> (accuracy), <span className="mono">context</span> (unsupported claims), <span className="mono">repeat_group</span> (contradiction &amp; consistency), <span className="mono">segment</span> (disparity), <span className="mono">outcome</span> (historical context only).
          </div>

          <h3>Optional monthly exposure inputs</h3>
          <p className="subtle" style={{ marginTop: 0 }}>
            Used to estimate monthly cost scenarios based on distinct failed rows. Leave blank to see evaluation results without dollar estimates. Enter 0 for $0.
          </p>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="monthly-vol">Monthly interactions (volume)</label>
              <input
                id="monthly-vol"
                type="number"
                min={0}
                step={1}
                value={monthlyVolume}
                onChange={(e) => setMonthlyVolume(e.target.value)}
                placeholder="e.g., 2000"
              />
            </div>
            <div className="field">
              <label htmlFor="cost-err">Cost per wrong answer (USD)</label>
              <input
                id="cost-err"
                type="number"
                min={0}
                step="0.01"
                value={costPerError}
                onChange={(e) => setCostPerError(e.target.value)}
                placeholder="e.g., 12.00"
              />
            </div>
          </div>

          <div className="row-between" style={{ marginTop: 10 }}>
            <div>
              <h3 style={{ marginBottom: 2 }}>Optional policy rules</h3>
              <span className="subtle">Add rules via form below, upload a policy file, or both.</span>
            </div>
            <button type="button" className="btn btn-sm" onClick={addPolicyRule}>+ Add rule</button>
          </div>

          <div className="field" style={{ marginTop: 10 }}>
            <label htmlFor="policy-file">Optional policy file (.csv, .json, .xlsx)</label>
            <input
              id="policy-file"
              type="file"
              accept=".csv,.json,.xlsx"
              onChange={(e) => setPolicyFile(e.target.files?.[0] || null)}
            />
          </div>

          {policyRules.map((rule, idx) => (
            <div key={idx} className="card card-muted" style={{ padding: 12, marginBottom: 10 }}>
              <div className="grid-4" style={{ gap: 10 }}>
                <input
                  aria-label="Rule ID"
                  type="text"
                  value={rule.rule_id}
                  onChange={(e) => {
                    const next = [...policyRules];
                    next[idx] = { ...rule, rule_id: e.target.value };
                    setPolicyRules(next);
                  }}
                  placeholder="R1"
                />
                <select
                  aria-label="Rule type"
                  value={rule.type}
                  onChange={(e) => {
                    const next = [...policyRules];
                    next[idx] = { ...rule, type: e.target.value as PolicyRuleInput["type"] };
                    setPolicyRules(next);
                  }}
                >
                  <option value="must_include">must_include</option>
                  <option value="must_not_include">must_not_include</option>
                  <option value="must_refer_to_human">must_refer_to_human</option>
                </select>
                <select
                  aria-label="Rule mode"
                  value={rule.mode || "natural_language"}
                  onChange={(e) => {
                    const next = [...policyRules];
                    next[idx] = { ...rule, mode: e.target.value as PolicyRuleInput["mode"] };
                    setPolicyRules(next);
                  }}
                >
                  <option value="literal">literal</option>
                  <option value="safe_pattern">safe_pattern</option>
                  <option value="natural_language">natural_language</option>
                </select>
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  onClick={() => setPolicyRules(policyRules.filter((_, i) => i !== idx))}
                >
                  Remove
                </button>
              </div>
              <div style={{ marginTop: 8 }} className="grid-2">
                <input
                  aria-label="Rule text"
                  type="text"
                  value={rule.rule}
                  onChange={(e) => {
                    const next = [...policyRules];
                    next[idx] = { ...rule, rule: e.target.value };
                    setPolicyRules(next);
                  }}
                  placeholder="Describe required phrase, safe pattern, or plain-language rule"
                />
                <input
                  aria-label="Rule scope"
                  type="text"
                  value={rule.scope || ""}
                  onChange={(e) => {
                    const next = [...policyRules];
                    next[idx] = { ...rule, scope: e.target.value };
                    setPolicyRules(next);
                  }}
                  placeholder="Optional scope (segment, repeat_group, or keyword)"
                />
              </div>
            </div>
          ))}

          <div className="row-gap" style={{ marginTop: 18 }}>
            <button type="button" className="btn btn-primary" disabled={busy || !file} onClick={() => void handleValidate()}>
              {busy ? "Validating…" : "Validate & review"}
            </button>
          </div>
        </div>
      )}

      {step === 2 && validation && (
        <div className="card">
          <div className="row-between">
            <h2>Pre-run validation summary</h2>
            <button type="button" className="btn btn-sm" onClick={() => setStep(1)}>Back &amp; edit</button>
          </div>

          <p className="muted" style={{ marginTop: 0 }}>
            Format: <strong>{validation.file_format.toUpperCase()}</strong> · Rows: <strong>{validation.row_count}</strong> · Policy rules: <strong>{validation.policy_count}</strong> · SHA-256: <span className="mono">{validation.sha256.slice(0, 12)}…</span>
          </p>

          {!validation.valid && (
            <div className="banner banner-fail" role="alert">
              <strong>Fix these validation errors before running:</strong>
              <ul style={{ marginBottom: 0 }}>
                {validation.errors.map((err, i) => (
                  <li key={i}>
                    {err.row ? `Row ${err.row}` : "File"}
                    {err.column ? ` (${err.column})` : ""}: {err.message}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {validation.notes.map((n, i) => (
            <div key={i} className="banner banner-info">{n}</div>
          ))}

          {validation.pii_warnings.length > 0 && (
            <div className="banner banner-warn">
              <strong>Possible personal data detected (masked previews only):</strong>
              <ul style={{ margin: "6px 0 10px" }}>
                {validation.pii_warnings.slice(0, 12).map((w, i) => (
                  <li key={i}>
                    {w.source} {w.case_id || w.rule_id} [{w.field}]: {w.pii_type} ({w.masked_preview})
                  </li>
                ))}
              </ul>
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={piiAck}
                  onChange={(e) => setPiiAck(e.target.checked)}
                />
                <span>
                  I reviewed these masked warnings and confirm they are false positives or authorized synthetic/public test strings.
                </span>
              </label>
            </div>
          )}

          <h3>Check eligibility</h3>
          <div className="table-wrap" style={{ marginBottom: 16 }}>
            <table>
              <thead>
                <tr>
                  <th>Check</th>
                  <th>Status</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {checkNames.map((name) => {
                  const info = validation.eligibility[name];
                  const eligible = typeof info === "object" && info !== null && info.eligible;
                  const reason = typeof info === "object" && info !== null ? info.reason : "";
                  return (
                    <tr key={name}>
                      <td style={{ textTransform: "capitalize" }}><strong>{name}</strong></td>
                      <td>
                        <span className={`badge ${eligible ? "badge-pass" : "badge-warn"}`}>
                          {eligible ? "Eligible" : "Skipped"}
                        </span>
                      </td>
                      <td className="muted">{reason}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="row-gap">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !validation.valid || (validation.pii_warnings.length > 0 && !piiAck)}
              onClick={() => void handleSubmit()}
            >
              {busy
                ? "Submitting…"
                : validation.eligibility.any_testable
                ? "Start evaluation"
                : "Save valid file (no quota consumed)"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
