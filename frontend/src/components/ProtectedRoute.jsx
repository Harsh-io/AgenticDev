import { Loader2, Sparkles } from "lucide-react";

import { useAuth } from "../context/AuthContext";
import AuthPage from "./AuthPage";

export default function ProtectedRoute({ children }) {
  const { isAuthenticated, loading } = useAuth();

  if (loading) {
    return (
      <div className="auth-loading-screen">
        <div className="brand-badge">
          <div className="brand-icon">
            <Sparkles size={14} />
          </div>
          <span>AgenticDev</span>
        </div>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            fontSize: "var(--font-sm)",
            color: "var(--text-muted)",
          }}
        >
          <Loader2 size={14} className="spin" />
          <span>Restoring session...</span>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <AuthPage />;
  }

  return children;
}
