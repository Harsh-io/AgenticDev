import { ArrowLeft, ExternalLink, Globe, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

const PREVIEW_STORAGE_KEY = "agenticdev_active_preview";

export default function PreviewPage() {
  const [previewUrl, setPreviewUrl] = useState(null);

  useEffect(() => {
    const savedTheme = localStorage.getItem("ai_studio_theme");
    const theme = savedTheme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", theme);
    setPreviewUrl(sessionStorage.getItem(PREVIEW_STORAGE_KEY));
  }, []);

  const handleBack = () => {
    window.location.href = "/";
  };

  const handleOpenRuntime = () => {
    if (!previewUrl) return;
    window.open(previewUrl, "_blank", "noopener,noreferrer");
  };

  if (!previewUrl) {
    return (
      <div className="preview-standalone-empty">
        <div className="preview-standalone-card">
          <div className="preview-empty-icon">
            <Globe size={22} />
          </div>
          <h2>Preview not available</h2>
          <p>
            No active generated project was found in this browser session. Launch a
            preview from the AgenticDev workspace to view it here.
          </p>
          <button
            type="button"
            className="btn-primary"
            onClick={handleBack}
            style={{ marginTop: 8 }}
          >
            <ArrowLeft size={14} />
            Back to AgenticDev
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="preview-standalone">
      <header className="topbar">
        <div className="brand-section">
          <button
            type="button"
            className="icon-btn"
            onClick={handleBack}
            title="Back to AgenticDev"
            aria-label="Back to AgenticDev"
          >
            <ArrowLeft size={16} />
          </button>

          <span className="brand-badge">
            <span className="brand-icon">
              <Sparkles size={14} />
            </span>
            <span>AgenticDev</span>
          </span>

          <span className="topbar-sep" aria-hidden="true">/</span>

          <span className="project-pill">
            <Globe size={13} color="var(--accent-primary)" />
            <strong>Live Preview</strong>
          </span>
        </div>

        <div className="topbar-actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={handleOpenRuntime}
          >
            <ExternalLink size={13} />
            <span>Open Runtime</span>
          </button>
        </div>
      </header>

      <main className="preview-standalone-main">
        <iframe
          title="AgenticDev Generated Application"
          src={previewUrl}
          className="preview-standalone-iframe"
          allow="fullscreen"
          sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups"
        />
      </main>
    </div>
  );
}
