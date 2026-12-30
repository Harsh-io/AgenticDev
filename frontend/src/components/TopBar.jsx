import {
  Download,
  FolderGit2,
  FolderPlus,
  LogOut,
  Moon,
  Play,
  Sparkles,
  Sun,
} from "lucide-react";

export default function TopBar({
  dark,
  onToggleTheme,
  projectName,
  onRunProject,
  onDownloadProject,
  onOpenLauncher,
  userEmail,
  onSignOut,
  saveStatus,
  saveError,
}) {
  const handleDownload = () => {
    console.log("DOWNLOAD BUTTON CLICKED");
    onDownloadProject();
  };

  return (
    <header className="topbar">
      <div className="brand-section">
        <div
          className="brand-badge"
          onClick={onOpenLauncher}
          style={{ cursor: "pointer" }}
          title="Back to Project Launcher"
        >
          <div className="brand-icon">
            <Sparkles size={16} />
          </div>

          <span>AgenticDev</span>
          <span className="brand-tag">IDE</span>
        </div>

        <div
          className="project-pill"
          title="Current Workspace Project"
        >
          <FolderGit2 size={13} />

          <span>Project:</span>

          <strong>
            {projectName || "Untitled Project"}
          </strong>

          {saveStatus && saveStatus !== "idle" && (
            <span
              title={saveError || undefined}
              style={{
                fontSize: "11px",
                fontWeight: 600,
                padding: "2px 7px",
                borderRadius: "9999px",
                background:
                  saveStatus === "error"
                    ? "var(--error-bg)"
                    : saveStatus === "saving"
                      ? "var(--warning-bg)"
                      : "var(--success-bg)",
                color:
                  saveStatus === "error"
                    ? "var(--error-color)"
                    : saveStatus === "saving"
                      ? "var(--warning-color)"
                      : "var(--success-color)",
              }}
            >
              {saveStatus === "saving"
                ? "Saving…"
                : saveStatus === "error"
                  ? "Save failed"
                  : "Saved"}
            </span>
          )}

          <button
            type="button"
            className="icon-btn"
            title="Download Project"
            onClick={handleDownload}
          >
            <Download size={15} />
          </button>
        </div>
      </div>

      <div className="topbar-actions">
        <button
          type="button"
          className="btn-secondary"
          onClick={onOpenLauncher}
          title="Create New Project or Switch Sample"
        >
          <FolderPlus size={13} />
          <span>New Project</span>
        </button>

        <button
          type="button"
          className="btn-primary"
          onClick={onRunProject}
          title="Run project and update preview"
        >
          <Play
            size={13}
            fill="currentColor"
          />
          <span>Run App</span>
        </button>

        <button
          type="button"
          className="theme-toggle-btn"
          onClick={onToggleTheme}
          title={`Switch to ${
            dark ? "Light" : "Dark"
          } Theme`}
        >
          {dark ? (
            <Sun size={14} />
          ) : (
            <Moon size={14} />
          )}

          <span>
            {dark
              ? "Light Mode"
              : "Dark Mode"}
          </span>
        </button>

        {userEmail && (
          <span
            className="project-pill"
            title={userEmail}
            style={{ maxWidth: 180, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
          >
            {userEmail}
          </span>
        )}

        {onSignOut && (
          <button
            type="button"
            className="btn-secondary"
            onClick={onSignOut}
            title="Sign out"
          >
            <LogOut size={13} />
            <span>Sign Out</span>
          </button>
        )}
      </div>
    </header>
  );
}