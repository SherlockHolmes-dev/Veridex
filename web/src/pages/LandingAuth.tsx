import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, apiFetch, setStoredToken, UserProfile } from "../api";

interface Props {
  user: UserProfile | null;
  onAuthChange: () => Promise<void>;
}

interface SampleEntry {
  filename: string;
  description: string;
  size_bytes: number;
}

export default function LandingAuth({ user, onAuthChange }: Props) {
  const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "signup" | "verify" | "forgot" | "reset">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [samples, setSamples] = useState<SampleEntry[]>([]);
  const [inboxHint, setInboxHint] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ samples: SampleEntry[] }>("/api/v1/samples")
      .then((d) => setSamples(d.samples))
      .catch(() => {});
  }, []);

  if (user) {
    return (
      <div className="container">
        <div className="card">
          <h1>Welcome back, {user.display_name || user.email}</h1>
          <p className="muted">
            Know whether your intelligent systems deserve your trust.
          </p>
          <div className="row-gap" style={{ marginTop: 14 }}>
            <Link to="/new" className="btn btn-primary">New evaluation</Link>
            <Link to="/dashboard" className="btn">Open dashboard</Link>
          </div>
        </div>
      </div>
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setInboxHint(null);
    setBusy(true);
    try {
      if (mode === "signup") {
        const res = await apiFetch<{ message: string }>("/api/v1/auth/signup", {
          method: "POST",
          body: JSON.stringify({ email, password, display_name: displayName }),
        });
        setMessage(res.message);
        setMode("verify");
        // In local development, conveniently surface test inbox status if available
        try {
          const inbox = await apiFetch<{ messages: Array<{ body_text: string; kind: string }> }>(
            `/api/v1/auth/test-inbox?email=${encodeURIComponent(email)}`
          );
          const verifyMsg = inbox.messages.find((m) => m.kind === "verify_email");
          if (verifyMsg) {
            const found = verifyMsg.body_text.match(/[A-Za-z0-9_-]{24,}/);
            if (found) setInboxHint(`Local dev test inbox token: ${found[0]}`);
          }
        } catch {
          // Disabled in production
        }
      } else if (mode === "verify") {
        await apiFetch("/api/v1/auth/verify-email", {
          method: "POST",
          body: JSON.stringify({ token }),
        });
        setMessage("Email verified. You can now sign in.");
        setToken("");
        setMode("login");
      } else if (mode === "login") {
        const res = await apiFetch<{ access_token: string }>("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
        setStoredToken(res.access_token);
        await onAuthChange();
        nav("/dashboard");
      } else if (mode === "forgot") {
        const res = await apiFetch<{ message: string }>("/api/v1/auth/forgot-password", {
          method: "POST",
          body: JSON.stringify({ email }),
        });
        setMessage(res.message);
        setMode("reset");
      } else if (mode === "reset") {
        await apiFetch("/api/v1/auth/reset-password", {
          method: "POST",
          body: JSON.stringify({ token, new_password: password }),
        });
        setMessage("Password reset. Sign in with your new password.");
        setToken("");
        setPassword("");
        setMode("login");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to reach server.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container">
      <div className="grid-2" style={{ alignItems: "start" }}>
        <div>
          <span className="badge badge-info" style={{ marginBottom: 12 }}>
            Chicago Education Advocacy Cooperative (ChiEAC)
          </span>
          <h1>Veridex</h1>
          <p style={{ fontSize: 17, fontWeight: 600, color: "var(--primary)", margin: "0 0 8px" }}>
            Intelligent Decision Reliability and Accountability Lab
          </p>
          <p style={{ fontSize: 16, margin: "0 0 20px" }}>
            <strong>Know whether your intelligent systems deserve your trust.</strong>{" "}
            Upload questions and answers your text Q&amp;A assistant has already produced.
            Get an evidence-backed report a director can act on in minutes.
          </p>

          <div className="card">
            <h2>Four questions every report answers</h2>
            <div className="grid-2" style={{ gap: 12 }}>
              <div>
                <h3>1. What failed?</h3>
                <p className="subtle" style={{ margin: 0 }}>
                  Wrong facts, unsupported claims, policy violations, contradictions, unstable repeats, and segment gaps.
                </p>
              </div>
              <div>
                <h3>2. How often?</h3>
                <p className="subtle" style={{ margin: 0 }}>
                  Transparent pass rates, exact denominators, skipped rows, and unresolved errors.
                </p>
              </div>
              <div>
                <h3>3. What might it cost?</h3>
                <p className="subtle" style={{ margin: 0 }}>
                  Monthly exposure scenarios using distinct failed rows with no double counting.
                </p>
              </div>
              <div>
                <h3>4. What should we fix first?</h3>
                <p className="subtle" style={{ margin: 0 }}>
                  Ranked issues weighted by severity and affected cases, each linked directly to row evidence.
                </p>
              </div>
            </div>
          </div>

          <div className="card card-muted">
            <h3>Public sample files</h3>
            <p className="subtle" style={{ marginTop: 0 }}>
              Synthetic test data only. Inspect the exact input format before uploading your own de-identified export.
            </p>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {samples.slice(0, 4).map((s) => (
                <li key={s.filename} style={{ marginBottom: 6, fontSize: 13.5 }}>
                  <a href={`/api/v1/samples/${encodeURIComponent(s.filename)}`} download>
                    <strong>{s.filename}</strong>
                  </a>{" "}
                  <span className="muted">— {s.description}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="card">
          <div className="row-gap" style={{ marginBottom: 16 }}>
            <button
              type="button"
              className={`btn btn-sm ${mode === "login" ? "btn-primary" : ""}`}
              onClick={() => { setMode("login"); setError(null); setMessage(null); }}
            >
              Sign in
            </button>
            <button
              type="button"
              className={`btn btn-sm ${mode === "signup" ? "btn-primary" : ""}`}
              onClick={() => { setMode("signup"); setError(null); setMessage(null); }}
            >
              Create account
            </button>
            <button
              type="button"
              className={`btn btn-sm ${mode === "verify" ? "btn-primary" : ""}`}
              onClick={() => { setMode("verify"); setError(null); setMessage(null); }}
            >
              Verify email
            </button>
            <button
              type="button"
              className={`btn btn-sm ${mode === "forgot" || mode === "reset" ? "btn-primary" : ""}`}
              onClick={() => { setMode("forgot"); setError(null); setMessage(null); }}
            >
              Recover
            </button>
          </div>

          <h2>
            {mode === "login" && "Sign in to your private workspace"}
            {mode === "signup" && "Create a Veridex account"}
            {mode === "verify" && "Confirm your email address"}
            {mode === "forgot" && "Password recovery"}
            {mode === "reset" && "Set a new password"}
          </h2>

          {error && <div className="banner banner-fail" role="alert">{error}</div>}
          {message && <div className="banner banner-pass" role="status">{message}</div>}
          {inboxHint && <div className="banner banner-info mono" style={{ wordBreak: "break-all" }}>{inboxHint}</div>}

          <form onSubmit={handleSubmit}>
            {(mode === "login" || mode === "signup" || mode === "forgot") && (
              <div className="field">
                <label htmlFor="auth-email">Email</label>
                <input
                  id="auth-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="email"
                />
              </div>
            )}

            {mode === "signup" && (
              <div className="field">
                <label htmlFor="auth-name">Name or organization</label>
                <input
                  id="auth-name"
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Optional"
                />
              </div>
            )}

            {(mode === "verify" || mode === "reset") && (
              <div className="field">
                <label htmlFor="auth-token">{mode === "verify" ? "Verification token" : "Reset token"}</label>
                <input
                  id="auth-token"
                  type="text"
                  required
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  className="mono"
                />
              </div>
            )}

            {(mode === "login" || mode === "signup" || mode === "reset") && (
              <div className="field">
                <label htmlFor="auth-password">{mode === "reset" ? "New password" : "Password"}</label>
                <input
                  id="auth-password"
                  type="password"
                  required
                  minLength={mode === "login" ? 1 : 8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                />
                {(mode === "signup" || mode === "reset") && (
                  <span className="subtle">Minimum 8 characters.</span>
                )}
              </div>
            )}

            <button type="submit" className="btn btn-primary" disabled={busy} style={{ width: "100%" }}>
              {busy
                ? "Working…"
                : mode === "login"
                ? "Sign in"
                : mode === "signup"
                ? "Create account"
                : mode === "verify"
                ? "Verify email"
                : mode === "forgot"
                ? "Send reset token"
                : "Reset password"}
            </button>
          </form>

          <p className="subtle" style={{ marginTop: 14, marginBottom: 0 }}>
            By using Veridex, you agree to the <Link to="/terms">Terms of Use &amp; Privacy Notice</Link>.
            Do not upload real student, family, or customer personal identifiers during development or demos.
          </p>
        </div>
      </div>
    </div>
  );
}
