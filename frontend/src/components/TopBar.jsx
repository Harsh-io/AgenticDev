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

  const saveBadgeClass =
    saveStatus === "error"
      ? "error"
      : saveStatus === "saving"
        ? "warning"
        : "success";

  return (
    <header className="topbar">
      <div className="brand-section">
        <button
          type="button"
          className="brand-badge"
          onClick={onOpenLauncher}
          title="Back to Home"
        >
          <span className="brand-icon">
            <Sparkles size={14} />
          </span>
          <span>AgenticDev</span>
          <span className="brand-tag">IDE</span>
        </button>

        <span className="topbar-sep" aria-hidden="true">/</span>

        <div className="project-pill" title="Current Workspace Project">
          <FolderGit2 size={13} />

          {editingName ? (
            <form onSubmit={commitRename} className="topbar-rename-form">
              <input
                type="text"
                className="topbar-rename-input"
                aria-label="Project name"
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setEditingName(false);
                }}
                autoFocus
              />
              <button type="submit" className="icon-btn" title="Save name" aria-label="Save name">
                <Check size={13} />
              </button>
              <button
                type="button"
                className="icon-btn"
                title="Cancel"
                aria-label="Cancel rename"
                onClick={() => setEditingName(false)}
              >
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
                  aria-label="Rename Project"
                  onClick={startRename}
                >
                  <Pencil size={12} />
                </button>
              )}
            </>
          )}

          {saveStatus && saveStatus !== "idle" && (
            <span className={`status-badge ${saveBadgeClass}`} title={saveError || undefined}>
              {saveStatus === "saving"
                ? "Saving..."
                : saveStatus === "error"
                  ? "Save failed"
                  : "Saved"}
            </span>
          )}

          <button
            type="button"
            className="icon-btn"
            title="Download Project ZIP"
            aria-label="Download Project ZIP"
            onClick={handleDownload}
          >
            <Download size={14} />
          </button>
        </div>
      </div>

      <div className="topbar-actions">
        <button
          type="button"
          className="btn-secondary"
          onClick={onOpenLauncher}
          title="Open Home / Switch Project"
        >
          <FolderPlus size={13} />
          <span>New</span>
        </button>

        <button
          type="button"
          className="btn-primary"
          onClick={onRunProject}
          title="Run project and update preview"
        >
          <Play size={12} fill="currentColor" />
          <span>Run</span>
        </button>

        <button
          type="button"
          className="theme-toggle-btn"
          onClick={onToggleTheme}
          title={`Switch to ${dark ? "Light" : "Dark"} Theme`}
          aria-label={`Switch to ${dark ? "Light" : "Dark"} Theme`}
        >
          {dark ? <Sun size={14} /> : <Moon size={14} />}
        </button>

        {userEmail && (
          <span className="topbar-user-email" title={userEmail}>
            {userEmail}
          </span>
        )}

        {onSignOut && (
          <button
            type="button"
            className="btn-secondary"
            onClick={onSignOut}
            title="Sign out"
            aria-label="Sign out"
          >
            <LogOut size={13} />
            <span>Sign out</span>
          </button>
        )}
      </div>
    </header>
  );
}