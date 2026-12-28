import { useCallback, useEffect, useState } from "react";
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { apiFetch, HealthInfo, QuotaInfo, setStoredToken, UserProfile, VERBATIM_DISCLAIMER } from "./api";
import Compare from "./pages/Compare";
import Dashboard from "./pages/Dashboard";
import LandingAuth from "./pages/LandingAuth";
import NewEvaluation from "./pages/NewEvaluation";
import { MethodsPage, OperatorPage, PricingPage, TermsPage } from "./pages/PublicPages";
import RunDetail from "./pages/RunDetail";

export default function App() {
  const location = useLocation();
  const nav = useNavigate();
  const [user, setUser] = useState<UserProfile | null>(null);
  const [quota, setQuota] = useState<QuotaInfo | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [booting, setBooting] = useState(true);

  const refreshAuth = useCallback(async () => {
    try {
      const me = await apiFetch<{ user: UserProfile; quota: QuotaInfo }>("/api/v1/auth/me");
      setUser(me.user);
      setQuota(me.quota);
    } catch {
      setUser(null);
      setQuota(null);
    }
  }, []);

  useEffect(() => {
    Promise.all([
      apiFetch<HealthInfo>("/health").then(setHealth).catch(() => {}),
      refreshAuth(),
    ]).finally(() => setBooting(false));
  }, [refreshAuth]);

  async function handleLogout() {
    await apiFetch("/api/v1/auth/logout", { method: "POST" }).catch(() => {});
    setStoredToken(null);
    setUser(null);
    setQuota(null);
    nav("/");
  }

  const navClass = (path: string) =>
    `nav-link ${location.pathname === path ? "active" : ""}`;

  return (
    <div>
      <a href="#main-content" className="skip-link">Skip to main content</a>
      <header className="site-header">
        <div className="header-inner">
          <Link to={user ? "/dashboard" : "/"} className="brand">
            <span className="brand-mark" aria-hidden="true">V</span>
            <span>
              Veridex
              <span className="brand-sub">Intelligent Decision Reliability and Accountability Lab</span>
            </span>
          </Link>

          <nav className="nav-links" aria-label="Primary">
            {user && (
              <>
                <Link to="/dashboard" className={navClass("/dashboard")}>Dashboard</Link>
                <Link to="/new" className={navClass("/new")}>New run</Link>
                <Link to="/compare" className={navClass("/compare")}>Compare</Link>
              </>
            )}
            <Link to="/methods" className={navClass("/methods")}>Methods</Link>
            <Link to="/pricing" className={navClass("/pricing")}>Pricing</Link>
            {user?.is_operator && (
              <Link to="/operator" className={navClass("/operator")}>Operator</Link>
            )}
            {user ? (
              <button type="button" className="btn btn-sm" onClick={() => void handleLogout()}>
                Sign out
              </button>
            ) : (
              <Link to="/" className="btn btn-sm btn-primary">Sign in</Link>
            )}
          </nav>
        </div>
      </header>

      <main id="main-content">
        {booting ? (
          <div className="container"><p className="muted">Loading Veridex…</p></div>
        ) : (
          <Routes>
            <Route path="/" element={<LandingAuth user={user} onAuthChange={refreshAuth} />} />
            <Route path="/methods" element={<MethodsPage />} />
            <Route path="/pricing" element={<PricingPage user={user} onRefresh={refreshAuth} />} />
            <Route path="/terms" element={<TermsPage />} />
            <Route
              path="/dashboard"
              element={
                user ? (
                  <Dashboard user={user} quota={quota} health={health} onRefresh={refreshAuth} />
                ) : (
                  <Navigate to="/" replace />
                )
              }
            />
            <Route
              path="/new"
              element={user ? <NewEvaluation user={user} /> : <Navigate to="/" replace />}
            />
            <Route
              path="/runs/:id"
              element={user ? <RunDetail user={user} /> : <Navigate to="/" replace />}
            />
            <Route
              path="/compare"
              element={user ? <Compare /> : <Navigate to="/" replace />}
            />
            <Route
              path="/operator"
              element={user?.is_operator ? <OperatorPage /> : <Navigate to="/dashboard" replace />}
            />
            <Route path="*" element={<Navigate to={user ? "/dashboard" : "/"} replace />} />
          </Routes>
        )}
      </main>

      <footer className="site-footer">
        <div className="container row-between">
          <div>
            <strong>Veridex</strong> · Chicago Education Advocacy Cooperative (ChiEAC) ·{" "}
            <Link to="/terms">Terms &amp; Privacy</Link> · <Link to="/methods">Methods</Link>
          </div>
          <div className="subtle">{VERBATIM_DISCLAIMER}</div>
        </div>
      </footer>
    </div>
  );
}
