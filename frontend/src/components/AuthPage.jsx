import { AlertCircle, CheckCircle2, Loader2, Lock, Mail, Sparkles } from "lucide-react";
import React, { useState } from "react";

import { useAuth } from "../context/AuthContext";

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
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "24px",
        background: "var(--bg-app)",
        fontFamily: "var(--font-sans)",
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: "420px",
          padding: "32px",
          borderRadius: "var(--radius-lg)",
          background: "var(--bg-panel)",
          backdropFilter: "var(--glass-blur)",
          border: "1px solid var(--border-color)",
          boxShadow: "var(--shadow-lg)",
          color: "var(--text-primary)",
        }}
      >
        {/* Brand */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: "10px",
            marginBottom: "8px",
          }}
        >
          <div className="brand-icon">
            <Sparkles size={16} />
          </div>
          <span style={{ fontSize: "20px", fontWeight: 700 }}>AgenticDev</span>
          <span className="brand-tag">IDE</span>
        </div>

        <p
          style={{
            textAlign: "center",
            color: "var(--text-muted)",
            fontSize: "var(--font-sm)",
            marginBottom: "24px",
          }}
        >
          {mode === "login"
            ? "Sign in to access your AI workspaces and run history."
            : "Create an account to save projects and run history."}
        </p>

        {/* Mode toggle */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: "6px",
            padding: "4px",
            borderRadius: "var(--radius-md)",
            background: "var(--bg-surface)",
            border: "1px solid var(--border-subtle)",
            marginBottom: "20px",
          }}
        >
          {["login", "signup"].map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => switchMode(tab)}
              style={{
                padding: "8px 12px",
                borderRadius: "var(--radius-sm)",
                border: "none",
                cursor: "pointer",
                fontWeight: 600,
                fontSize: "var(--font-sm)",
                background:
                  mode === tab ? "var(--accent-primary)" : "transparent",
                color: mode === tab ? "#ffffff" : "var(--text-secondary)",
                transition: "all 0.15s ease",
              }}
            >
              {tab === "login" ? "Sign In" : "Sign Up"}
            </button>
          ))}
        </div>

        {displayError && (
          <div
            role="alert"
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: "8px",
              padding: "10px 12px",
              borderRadius: "var(--radius-sm)",
              background: "var(--error-bg)",
              color: "var(--error-color)",
              fontSize: "var(--font-xs)",
              marginBottom: "16px",
              lineHeight: 1.45,
            }}
          >
            <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>{displayError}</span>
          </div>
        )}

        {notice && (
          <div
            role="status"
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: "8px",
              padding: "10px 12px",
              borderRadius: "var(--radius-sm)",
              background: "var(--success-bg)",
              color: "var(--success-color)",
              fontSize: "var(--font-xs)",
              marginBottom: "16px",
              lineHeight: 1.45,
            }}
          >
            <CheckCircle2 size={15} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>{notice}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
          <label style={{ display: "flex", flexDirection: "column", gap: "6px", fontSize: "var(--font-xs)", fontWeight: 600, color: "var(--text-secondary)" }}>
            Email
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <Mail
                size={15}
                style={{
                  position: "absolute",
                  left: "12px",
                  color: "var(--text-muted)",
                  pointerEvents: "none",
                }}
              />
              <input
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                disabled={submitting || oauthLoading || !isSupabaseConfigured}
                style={{
                  width: "100%",
                  padding: "10px 12px 10px 36px",
                  borderRadius: "var(--radius-sm)",
                  border: "1px solid var(--border-color)",
                  background: "var(--bg-surface)",
                  color: "var(--text-primary)",
                  fontSize: "var(--font-sm)",
                  outline: "none",
                }}
                required
              />
            </div>
          </label>

          <label style={{ display: "flex", flexDirection: "column", gap: "6px", fontSize: "var(--font-xs)", fontWeight: 600, color: "var(--text-secondary)" }}>
            Password
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <Lock
                size={15}
                style={{
                  position: "absolute",
                  left: "12px",
                  color: "var(--text-muted)",
                  pointerEvents: "none",
                }}
              />
              <input
                type="password"
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                disabled={submitting || oauthLoading || !isSupabaseConfigured}
                style={{
                  width: "100%",
                  padding: "10px 12px 10px 36px",
                  borderRadius: "var(--radius-sm)",
                  border: "1px solid var(--border-color)",
                  background: "var(--bg-surface)",
                  color: "var(--text-primary)",
                  fontSize: "var(--font-sm)",
                  outline: "none",
                }}
                required
              />
            </div>
          </label>

          {mode === "signup" && (
            <label style={{ display: "flex", flexDirection: "column", gap: "6px", fontSize: "var(--font-xs)", fontWeight: 600, color: "var(--text-secondary)" }}>
              Confirm Password
              <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
                <Lock
                  size={15}
                  style={{
                    position: "absolute",
                    left: "12px",
                    color: "var(--text-muted)",
                    pointerEvents: "none",
                  }}
                />
                <input
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="••••••••"
                  disabled={submitting || oauthLoading || !isSupabaseConfigured}
                  style={{
                    width: "100%",
                    padding: "10px 12px 10px 36px",
                    borderRadius: "var(--radius-sm)",
                    border: "1px solid var(--border-color)",
                    background: "var(--bg-surface)",
                    color: "var(--text-primary)",
                    fontSize: "var(--font-sm)",
                    outline: "none",
                  }}
                  required
                />
              </div>
            </label>
          )}

          <button
            type="submit"
            className="btn-primary"
            disabled={submitting || oauthLoading || !isSupabaseConfigured}
            style={{
              width: "100%",
              justifyContent: "center",
              padding: "10px 16px",
              marginTop: "4px",
              fontSize: "var(--font-sm)",
            }}
          >
            {submitting && <Loader2 size={15} className="spin" />}
            <span>
              {mode === "login"
                ? submitting
                  ? "Signing in..."
                  : "Sign In"
                : submitting
                  ? "Creating account..."
                  : "Create Account"}
            </span>
          </button>
        </form>

        {/* Divider */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "12px",
            margin: "20px 0",
            color: "var(--text-muted)",
            fontSize: "var(--font-xs)",
          }}
        >
          <span style={{ flex: 1, height: "1px", background: "var(--border-subtle)" }} />
          <span>OR</span>
          <span style={{ flex: 1, height: "1px", background: "var(--border-subtle)" }} />
        </div>

        {/* Google OAuth */}
        <button
          type="button"
          className="btn-secondary"
          onClick={handleGoogle}
          disabled={submitting || oauthLoading || !isSupabaseConfigured}
          style={{
            width: "100%",
            justifyContent: "center",
            padding: "10px 16px",
            gap: "10px",
            fontSize: "var(--font-sm)",
            fontWeight: 600,
          }}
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
          <span>{oauthLoading ? "Redirecting to Google..." : "Continue with Google"}</span>
        </button>
      </div>
    </div>
  );
}
