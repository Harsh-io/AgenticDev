import { Loader2, Sparkles } from "lucide-react";

import { useAuth } from "../context/AuthContext";
import AuthPage from "./AuthPage";

export default function ProtectedRoute({ children }) {
  const { isAuthenticated, loading } = useAuth();

  if (loading) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: "12px",
          background: "var(--bg-app)",
          color: "var(--text-primary)",
          fontFamily: "var(--font-sans)",
        }}
      >
        <div className="brand-icon">
          <Sparkles size={16} />
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "var(--font-sm)", color: "var(--text-muted)" }}>
          <Loader2 size={15} className="spin" />
          <span>Restoring your session...</span>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <AuthPage />;
  }

  return children;
}
