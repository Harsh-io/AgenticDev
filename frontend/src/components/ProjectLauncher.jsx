import {
  AlertCircle,
  ArrowRight,
  Clock,
  FolderOpen,
  FolderPlus,
  FolderUp,
  Gamepad2,
  Github,
  History,
  Loader2,
  LogOut,
  Moon,
  RefreshCw,
  Sparkles,
  Sun,
  Trash2,
} from "lucide-react";
import React, { useState } from "react";

function formatRelativeDate(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString([], {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export default function ProjectLauncher({
  onCreateProject,
  onOpenSample,
  dark,
  onToggleTheme,
  userEmail,
  onSignOut,
  savedProjects = [],
  projectsLoading = false,
  projectsError = null,
  onOpenProject,
  onDeleteProject,
  onRefreshProjects,
  runHistory = [],
  runHistoryLoading = false,
  runHistoryError = null,
  creatingProject = false,
}) {
  const [projectName, setProjectName] = useState("my-web-app");
  const [showNameInput, setShowNameInput] = useState(false);

  function handleCreate(e) {
    if (e) e.preventDefault();
    const name = projectName.trim() || "my-web-app";
    onCreateProject(name);
  }

  return (
    <div className="launcher-stage">
      <header className="launcher-topbar">
        <div className="brand-badge">
          <div className="brand-icon">
            <Sparkles size={16} />
          </div>
          <span>AgenticDev</span>
          <span className="brand-tag">IDE</span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <button
            className="theme-toggle-btn"
            onClick={onToggleTheme}
            title={`Switch to ${dark ? "Light" : "Dark"} Theme`}
          >
            {dark ? <Sun size={14} /> : <Moon size={14} />}
            <span>{dark ? "Light Mode" : "Dark Mode"}</span>
          </button>

          {userEmail && (
            <span
              className="project-pill"
              title={userEmail}
              style={{ maxWidth: 190, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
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

      <main className="launcher-content">
        <div className="launcher-hero">
          <div className="launcher-pill">
            <Sparkles size={13} />
            <span>AUTONOMOUS AI WEB IDE</span>
          </div>

          <h1 className="launcher-title">
            Build, edit and run web apps with <span>AgenticDev</span>
          </h1>

          <p className="launcher-subtitle">
            Create a fresh project from scratch or test drive the IDE with our
            interactive sample.
          </p>
        </div>

        {/* Primary 3 Options Grid */}
        <div className="launcher-grid">
          {/* 1. Create Folder / Project (ACTIVE) */}
          <div
            className={`launcher-card active-card ${
              showNameInput ? "expanded" : ""
            }`}
            onClick={() => {
              if (!showNameInput) setShowNameInput(true);
            }}
          >
            <div className="card-top">
              <div className="card-icon active-icon">
                <FolderPlus size={22} />
              </div>
              <span className="card-badge active-badge">Ready to Create</span>
            </div>

            <h3 className="card-heading">Create Folder / Project</h3>
            <p className="card-desc">
              Start a clean, brand new workspace from scratch. The AI agent will
              generate code, files, and styles based on your prompts.
            </p>

            {showNameInput ? (
              <form onSubmit={handleCreate} className="create-form" onClick={(e) => e.stopPropagation()}>
                <label className="form-label" htmlFor="project-name-input">
                  Project Folder Name:
                </label>
                <div className="form-row">
                  <input
                    id="project-name-input"
                    type="text"
                    className="project-name-input"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    placeholder="my-web-app"
                    autoFocus
                  />
                  <button
                    type="submit"
                    className="btn-primary"
                    disabled={creatingProject}
                    style={{ padding: "8px 16px" }}
                  >
                    {creatingProject ? (
                      <Loader2 size={14} className="spin" />
                    ) : null}
                    <span>{creatingProject ? "Creating..." : "Launch"}</span>
                    {!creatingProject && <ArrowRight size={14} />}
                  </button>
                </div>
              </form>
            ) : (
              <div className="card-action">
                <button
                  type="button"
                  className="btn-primary"
                  onClick={(e) => {
                    e.stopPropagation();
                    setShowNameInput(true);
                  }}
                >
                  <span>Start New Project</span>
                  <ArrowRight size={14} />
                </button>
              </div>
            )}
          </div>

          {/* 2. Upload Folder (Disabled) */}
          <div className="launcher-card disabled-card">
            <div className="card-top">
              <div className="card-icon muted-icon">
                <FolderUp size={22} />
              </div>
              <span className="card-badge disabled-badge">Coming Soon</span>
            </div>

            <h3 className="card-heading">Upload Folder</h3>
            <p className="card-desc">
              Import a local folder or ZIP archive from your computer directly into
              the in-browser workspace.
            </p>
          </div>

          {/* 3. Upload GitHub Link (Disabled) */}
          <div className="launcher-card disabled-card">
            <div className="card-top">
              <div className="card-icon muted-icon">
                <Github size={22} />
              </div>
              <span className="card-badge disabled-badge">Coming Soon</span>
            </div>

            <h3 className="card-heading">Upload GitHub Link</h3>
            <p className="card-desc">
              Clone any public or private repository using its Git URL into the
              development environment.
            </p>
          </div>
        </div>

        {/* Below Option for Testing Purpose: Tic-Tac-Toe */}
        <div className="sample-test-section">
          <div className="sample-card" onClick={onOpenSample}>
            <div className="sample-left">
              <div className="sample-icon">
                <Gamepad2 size={24} />
              </div>
              <div>
                <div className="sample-tag">TESTING PURPOSE SAMPLE</div>
                <h4 className="sample-title">Interactive Tic-Tac-Toe Game</h4>
                <p className="sample-desc">
                  Load a pre-configured Tic-Tac-Toe game with 2-player mode, scores,
                  and animations to test the 3-column layout, Monaco editor, and live
                  preview.
                </p>
              </div>
            </div>

            <button className="btn-secondary sample-btn" onClick={onOpenSample}>
              <span>Open Tic-Tac-Toe Sample</span>
              <ArrowRight size={14} />
            </button>
          </div>
        </div>

        {/* Saved Projects (Supabase PostgreSQL) */}
        <section
          className="sample-test-section"
          style={{ marginTop: "24px", textAlign: "left" }}
        >
          <div
            style={{
              padding: "20px",
              borderRadius: "var(--radius-lg)",
              background: "var(--bg-panel)",
              border: "1px solid var(--border-color)",
              boxShadow: "var(--shadow-sm)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                marginBottom: "14px",
                gap: "12px",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <FolderOpen size={17} style={{ color: "var(--accent-primary)" }} />
                <h3 style={{ margin: 0, fontSize: "15px", fontWeight: 700, color: "var(--text-primary)" }}>
                  Your Saved Projects
                </h3>
              </div>

              {onRefreshProjects && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={onRefreshProjects}
                  disabled={projectsLoading}
                  title="Refresh projects and run history"
                  style={{ padding: "6px 10px", fontSize: "12px" }}
                >
                  <RefreshCw size={13} className={projectsLoading ? "spin" : ""} />
                  <span>Refresh</span>
                </button>
              )}
            </div>

            {projectsError && (
              <div
                role="alert"
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  padding: "10px 12px",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--error-bg)",
                  color: "var(--error-color)",
                  fontSize: "12px",
                  marginBottom: "12px",
                }}
              >
                <AlertCircle size={14} />
                <span>{projectsError}</span>
              </div>
            )}

            {projectsLoading ? (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  color: "var(--text-muted)",
                  fontSize: "13px",
                  padding: "12px 0",
                }}
              >
                <Loader2 size={14} className="spin" />
                <span>Loading your projects from Supabase...</span>
              </div>
            ) : savedProjects.length === 0 ? (
              <p style={{ margin: 0, fontSize: "13px", color: "var(--text-muted)" }}>
                No saved projects yet. Create a new project above to save it to your account.
              </p>
            ) : (
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
                  gap: "12px",
                }}
              >
                {savedProjects.map((project) => (
                  <div
                    key={project.id}
                    onClick={() => onOpenProject && onOpenProject(project)}
                    style={{
                      padding: "14px",
                      borderRadius: "var(--radius-md)",
                      background: "var(--bg-surface)",
                      border: "1px solid var(--border-subtle)",
                      cursor: "pointer",
                      display: "flex",
                      flexDirection: "column",
                      gap: "8px",
                      transition: "border-color 0.15s ease",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "8px",
                      }}
                    >
                      <strong
                        style={{
                          fontSize: "14px",
                          color: "var(--text-primary)",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {project.name}
                      </strong>
                      {onDeleteProject && (
                        <button
                          type="button"
                          className="icon-btn"
                          title={`Delete ${project.name}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onDeleteProject(project.id);
                          }}
                        >
                          <Trash2 size={14} />
                        </button>
                      )}
                    </div>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        fontSize: "12px",
                        color: "var(--text-muted)",
                      }}
                    >
                      <span>{project.files?.length ?? 0} files</span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                        <Clock size={11} />
                        {formatRelativeDate(project.updatedAt || project.createdAt)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Recent Run History (Supabase PostgreSQL) */}
        <section
          className="sample-test-section"
          style={{ marginTop: "16px", textAlign: "left" }}
        >
          <div
            style={{
              padding: "20px",
              borderRadius: "var(--radius-lg)",
              background: "var(--bg-panel)",
              border: "1px solid var(--border-color)",
              boxShadow: "var(--shadow-sm)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "8px",
                marginBottom: "14px",
              }}
            >
              <History size={17} style={{ color: "var(--accent-primary)" }} />
              <h3 style={{ margin: 0, fontSize: "15px", fontWeight: 700, color: "var(--text-primary)" }}>
                Recent Run History
              </h3>
            </div>

            {runHistoryError && (
              <div
                role="alert"
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  padding: "10px 12px",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--error-bg)",
                  color: "var(--error-color)",
                  fontSize: "12px",
                  marginBottom: "12px",
                }}
              >
                <AlertCircle size={14} />
                <span>{runHistoryError}</span>
              </div>
            )}

            {runHistoryLoading ? (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  color: "var(--text-muted)",
                  fontSize: "13px",
                  padding: "8px 0",
                }}
              >
                <Loader2 size={14} className="spin" />
                <span>Loading run history...</span>
              </div>
            ) : runHistory.length === 0 ? (
              <p style={{ margin: 0, fontSize: "13px", color: "var(--text-muted)" }}>
                No agent runs recorded yet. Run a prompt inside any project to see history here.
              </p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {runHistory.slice(0, 10).map((entry) => {
                  const matchedProject = savedProjects.find(
                    (p) => p.id === entry.projectId
                  );
                  const isSuccess = entry.status === "completed";
                  const isFail = entry.status === "failed" || entry.status === "rejected";
                  const summaryText =
                    entry.errorMessage ||
                    entry.details?.prompt ||
                    entry.details?.summary ||
                    (typeof entry.output === "string" ? entry.output : "") ||
                    "Agent run recorded.";
                  return (
                    <div
                      key={entry.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "12px",
                        padding: "10px 12px",
                        borderRadius: "var(--radius-sm)",
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border-subtle)",
                        fontSize: "12px",
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "2px" }}>
                          <span
                            style={{
                              padding: "1px 7px",
                              borderRadius: "9999px",
                              fontWeight: 600,
                              fontSize: "11px",
                              textTransform: "uppercase",
                              background: isSuccess
                                ? "var(--success-bg)"
                                : isFail
                                  ? "var(--error-bg)"
                                  : "var(--warning-bg)",
                              color: isSuccess
                                ? "var(--success-color)"
                                : isFail
                                  ? "var(--error-color)"
                                  : "var(--warning-color)",
                            }}
                          >
                            {entry.status}
                          </span>
                          <strong style={{ color: "var(--text-primary)" }}>
                            {matchedProject?.name || "Project"}
                          </strong>
                        </div>
                        <div
                          style={{
                            color: "var(--text-muted)",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {summaryText}
                        </div>
                      </div>
                      <span style={{ color: "var(--text-muted)", whiteSpace: "nowrap", fontSize: "11px" }}>
                        {formatRelativeDate(entry.createdAt)}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
