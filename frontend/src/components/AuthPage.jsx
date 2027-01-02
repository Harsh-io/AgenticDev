import { AlertCircle, CheckCircle2, Loader2, Lock, Mail, Sparkles } from "lucide-react";
import React, { useState } from "react";

import { useAuth } from "../context/AuthContext";

const PIPELINE_STEPS = [
  {
    num: "01",
    title: "Plan with context",
    desc: "Drafts a concrete file roadmap and checks prompt scope before coding.",
  },
  {
    num: "02",
    title: "Approve or edit",
    desc: "Review, edit inline, request a re-think, or stop before any file is written.",
  },
  {
    num: "03",
    title: "Stream & validate",
    desc: "Streams files live with static checks, DOM ID verification, and auto-fix retries.",
  },
  {
    num: "04",
    title: "Preview & persist",
    desc: "Runs in-browser with WebContainers and syncs every file to your account.",
  },
];

export default function AuthPage() {
  const {
    signInWithEmail,
    signUpWithEmail,
    signInWithGoogle,
    authError,
    notice,
    clearAuthError,
    clearNotice,
    isSupabaseConfigured,
  } = useAuth();

  const [mode, setMode] = useState("login"); // "login" | "signup"
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [localError, setLocalError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [oauthLoading, setOauthLoading] = useState(false);

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setLocalError(null);
    clearAuthError();
    clearNotice();
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLocalError(null);
    clearAuthError();
    clearNotice();

    const cleanEmail = email.trim();
    if (!cleanEmail || !password) {
      setLocalError("Please enter both your email and password.");
      return;
    }

    if (mode === "signup") {
      if (password.length < 6) {
        setLocalError("Password must be at least 6 characters long.");
        return;
      }
      if (password !== confirmPassword) {
        setLocalError("Passwords do not match.");
        return;
      }
    }

    setSubmitting(true);
    try {
      if (mode === "login") {
        await signInWithEmail(cleanEmail, password);
      } else {
        const result = await signUpWithEmail(cleanEmail, password);
        if (!result.error && !result.data?.session) {
          setPassword("");
          setConfirmPassword("");
        }
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleGoogle = async () => {
    setLocalError(null);
    clearAuthError();
    setOauthLoading(true);
    try {
      const result = await signInWithGoogle();
      if (result.error) {
        setOauthLoading(false);
      }
    } catch {
      setOauthLoading(false);
    }
  };

  const displayError = localError || authError;

  return (
    <div className="auth-page">
      {/* Left: Brand & Product Positioning */}
      <aside className="auth-showcase">
        <div className="brand-badge">
          <div className="brand-icon">
            <Sparkles size={14} />
          </div>
          <span>AgenticDev</span>
          <span className="brand-tag">IDE</span>
        </div>

        <div className="auth-showcase-body">
          <h1 className="auth-display-title">
            Ship web apps from prompt to live preview.
          </h1>
          <p className="auth-display-copy">
            An AI coding workspace where every plan is reviewable, every file streams live, and static checks catch bugs before you hit run.
          </p>

          <div className="auth-pipeline-list">
            {PIPELINE_STEPS.map((step) => (
              <div key={step.num} className="auth-pipeline-row">
                <span className="auth-pipeline-num">{step.num}</span>
                <div>
                  <strong>{step.title}</strong>
                  <span>{step.desc}</span>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="auth-showcase-foot">
          <span>Supabase Auth &amp; PostgreSQL RLS</span>
          <span>LangGraph multi-agent pipeline</span>
          <span>WebContainers runtime</span>
        </div>
      </aside>

      {/* Right: Auth Form */}
      <main className="auth-form-side">
        <div className="auth-card">
          <div className="auth-mobile-brand brand-badge">
            <div className="brand-icon">
              <Sparkles size={14} />
            </div>
            <span>AgenticDev</span>
            <span className="brand-tag">IDE</span>
          </div>

          <h2 className="auth-card-title">
            {mode === "login" ? "Welcome back" : "Create your account"}
          </h2>
          <p className="auth-card-subtitle">
            {mode === "login"
              ? "Sign in to open your projects and run history."
              : "Start building and saving AI-assisted workspaces."}
          </p>

          <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
            {[
              { id: "login", label: "Sign in" },
              { id: "signup", label: "Sign up" },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={mode === tab.id}
                className={`auth-tab ${mode === tab.id ? "active" : ""}`}
                onClick={() => switchMode(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {displayError && (
            <div role="alert" className="inline-alert error" style={{ marginBottom: 14 }}>
              <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{displayError}</span>
            </div>
          )}

          {notice && (
            <div role="status" className="inline-alert success" style={{ marginBottom: 14 }}>
              <CheckCircle2 size={15} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{notice}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="auth-form">
            <label className="auth-field">
              Email address
              <div className="auth-input-wrap">
                <Mail size={15} className="auth-input-icon" />
                <input
                  type="email"
                  autoComplete="email"
                  className="text-input"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  disabled={submitting || oauthLoading || !isSupabaseConfigured}
                  required
                />
              </div>
            </label>

            <label className="auth-field">
              Password
              <div className="auth-input-wrap">
                <Lock size={15} className="auth-input-icon" />
                <input
                  type="password"
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  className="text-input"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 6 characters"
                  disabled={submitting || oauthLoading || !isSupabaseConfigured}
                  required
                />
              </div>
            </label>

            {mode === "signup" && (
              <label className="auth-field">
                Confirm password
                <div className="auth-input-wrap">
                  <Lock size={15} className="auth-input-icon" />
                  <input
                    type="password"
                    autoComplete="new-password"
                    className="text-input"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Repeat password"
                    disabled={submitting || oauthLoading || !isSupabaseConfigured}
                    required
                  />
                </div>
              </label>
            )}

            <button
              type="submit"
              className="btn-primary"
              disabled={submitting || oauthLoading || !isSupabaseConfigured}
              style={{ width: "100%", marginTop: 4 }}
            >
              {submitting && <Loader2 size={15} className="spin" />}
              <span>
                {mode === "login"
                  ? submitting
                    ? "Signing in..."
                    : "Sign in"
                  : submitting
                    ? "Creating account..."
                    : "Create account"}
              </span>
            </button>
          </form>

          <div className="auth-divider">or continue with</div>

          <button
            type="button"
            className="btn-secondary"
            onClick={handleGoogle}
            disabled={submitting || oauthLoading || !isSupabaseConfigured}
            style={{ width: "100%", fontWeight: 600 }}
          >
            {oauthLoading ? (
              <Loader2 size={15} className="spin" />
            ) : (
              <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                <path
                  fill="#4285F4"
                  d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z"
                />
                <path
                  fill="#34A853"
                  d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09C3.26 21.3 7.31 24 12 24z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.27 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.98-3.09z"
                />
                <path
                  fill="#EA4335"
                  d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z"
                />
              </svg>
            )}
            <span>{oauthLoading ? "Redirecting to Google..." : "Google"}</span>
          </button>
        </div>
      </main>
    </div>
  );
}
