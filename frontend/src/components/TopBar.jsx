import {
  Check,
  Download,
  FolderGit2,
  FolderPlus,
  LogOut,
  Moon,
  Pencil,
  Play,
  Sparkles,
  Sun,
  X,
} from "lucide-react";
import React, { useState } from "react";

export default function TopBar({
  dark,
  onToggleTheme,
  projectName,
  onRenameProject,
  onRunProject,
  onDownloadProject,
  onOpenLauncher,
  userEmail,
  onSignOut,
  saveStatus,
  saveError,
}) {
  const [editingName, setEditingName] = useState(false);
  const [draftName, setDraftName] = useState(projectName || "");

  const startRename = () => {
    setDraftName(projectName || "");
    setEditingName(true);
  };

  const commitRename = (e) => {
    if (e) e.preventDefault();
    const clean = draftName.trim();
    if (clean && clean !== projectName && onRenameProject) {
      onRenameProject(clean);
    }
    setEditingName(false);
  };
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

          {editingName ? (
            <form onSubmit={commitRename} style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
              <input
                type="text"
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setEditingName(false);
                }}
                autoFocus
                style={{
                  width: "140px",
                  padding: "2px 6px",
                  fontSize: "12px",
                  fontWeight: 600,
                  borderRadius: "4px",
                  border: "1px solid var(--border-color)",
                  background: "var(--bg-surface)",
                  color: "var(--text-primary)",
                }}
              />
              <button type="submit" className="icon-btn" title="Save name">
                <Check size={13} />
              </button>
              <button type="button" className="icon-btn" title="Cancel" onClick={() => setEditingName(false)}>
                <X size={13} />
              </button>
            </form>
          ) : (
            <>
              <strong>{projectName || "Untitled Project"}</strong>
              {onRenameProject && (
                <button
                  type="button"
                  className="icon-btn"
                  title="Rename Project"
                  onClick={startRename}
                >
                  <Pencil size={12} />
                </button>
              )}
            </>
          )}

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