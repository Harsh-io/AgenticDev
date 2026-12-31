import {
  AlertCircle,
  ArrowRight,
  Check,
  ChevronRight,
  Clock,
  FolderOpen,
  FolderPlus,
  FolderUp,
  Gamepad2,
  Github,
  History,
  Loader2,
  Lock,
  LogOut,
  Moon,
  Pencil,
  RefreshCw,
  Search,
  Sparkles,
  Sun,
  Trash2,
  X,
} from "lucide-react";
import React, { useCallback, useEffect, useRef, useState } from "react";

import {
  disconnectGithub,
  getGithubOAuthUrl,
  getGithubStatus,
  importGithubRepo,
  listGithubRepos,
} from "../services/api";
import { importLocalFolder, importZipArchive } from "../services/projectImport";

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
  onImportProject,
  onOpenSample,
  dark,
  onToggleTheme,
  userEmail,
  onSignOut,
  savedProjects = [],
  projectsLoading = false,
  projectsError = null,
  onOpenProject,
  onRenameProject,
  onDeleteProject,
  onRefreshProjects,
  runHistory = [],
  runHistoryLoading = false,
  runHistoryError = null,
  creatingProject = false,
}) {
  const [projectName, setProjectName] = useState("my-web-app");
  const [showNameInput, setShowNameInput] = useState(false);
  const [renamingId, setRenamingId] = useState(null);
  const [renameDraft, setRenameDraft] = useState("");

  // Upload Folder / ZIP state
  const folderInputRef = useRef(null);
  const zipInputRef = useRef(null);
  const [folderImporting, setFolderImporting] = useState(false);
  const [folderError, setFolderError] = useState(null);

  // GitHub OAuth & Import state
  const [githubConnected, setGithubConnected] = useState(false);
  const [githubLogin, setGithubLogin] = useState(null);
  const [githubAvatar, setGithubAvatar] = useState(null);
  const [githubConnecting, setGithubConnecting] = useState(false);
  const [githubRepos, setGithubRepos] = useState([]);
  const [githubReposLoading, setGithubReposLoading] = useState(false);
  const [githubSearch, setGithubSearch] = useState("");
  const [showGithubUrlFallback, setShowGithubUrlFallback] = useState(false);
  const [githubUrl, setGithubUrl] = useState("");
  const [githubBranch, setGithubBranch] = useState("");
  const [githubImporting, setGithubImporting] = useState(false);
  const [importingRepoId, setImportingRepoId] = useState(null);
  const [githubError, setGithubError] = useState(null);

  const loadGithubRepos = useCallback(async () => {
    setGithubReposLoading(true);
    setGithubError(null);
    try {
      const data = await listGithubRepos();
      setGithubRepos(data.repos || []);
    } catch (err) {
      setGithubError(err instanceof Error ? err.message : String(err));
    } finally {
      setGithubReposLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;

    const params = new URLSearchParams(window.location.search);
    const connectedFlag = params.get("github_connected");
    const oauthErr = params.get("github_error");

    if (oauthErr && active) {
      setGithubError(oauthErr);
      params.delete("github_error");
      const next = `${window.location.pathname}${params.toString() ? `?${params.toString()}` : ""}`;
      window.history.replaceState({}, "", next);
    } else if (connectedFlag && active) {
      params.delete("github_connected");
      const next = `${window.location.pathname}${params.toString() ? `?${params.toString()}` : ""}`;
      window.history.replaceState({}, "", next);
    }

    const syncGithub = async () => {
      try {
        const status = await getGithubStatus();
        if (!active) return;
        setGithubConnected(Boolean(status.connected));
        setGithubLogin(status.login || null);
        setGithubAvatar(status.avatar_url || null);
        if (status.connected) {
          await loadGithubRepos();
        }
      } catch {
        // Leave disconnected silently if backend is unreachable.
      }
    };

    void syncGithub();
    return () => {
      active = false;
    };
  }, [loadGithubRepos]);

  async function handleConnectGithub() {
    setGithubError(null);
    setGithubConnecting(true);
    try {
      const data = await getGithubOAuthUrl(window.location.origin);
      if (data?.url) {
        window.location.href = data.url;
        return;
      }
      throw new Error("Could not generate GitHub authorization URL.");
    } catch (err) {
      setGithubError(err instanceof Error ? err.message : String(err));
      setGithubConnecting(false);
    }
  }

  async function handleDisconnectGithub() {
    setGithubError(null);
    try {
      await disconnectGithub();
      setGithubConnected(false);
      setGithubLogin(null);
      setGithubAvatar(null);
      setGithubRepos([]);
      setGithubSearch("");
    } catch (err) {
      setGithubError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleImportSelectedRepo(repo) {
    setGithubError(null);
    setImportingRepoId(repo.id);
    setGithubImporting(true);
    try {
      const result = await importGithubRepo({
        url: repo.html_url,
        branch: repo.default_branch || "",
      });
      await onImportProject?.({
        name: result.name,
        files: result.files,
        source: `github:${result.owner}/${result.name}`,
        skippedCount: result.skipped_count || 0,
      });
    } catch (err) {
      setGithubError(err instanceof Error ? err.message : String(err));
    } finally {
      setGithubImporting(false);
      setImportingRepoId(null);
    }
  }

  function handleCreate(e) {
    if (e) e.preventDefault();
    const name = projectName.trim() || "my-web-app";
    onCreateProject(name);
  }

  async function handleFolderChange(e) {
    const fileList = e.target.files;
    if (!fileList || fileList.length === 0) return;
    setFolderError(null);
    setFolderImporting(true);
    try {
      const result = await importLocalFolder(fileList);
      await onImportProject?.({
        name: result.name,
        files: result.files,
        source: "folder",
        skippedCount: result.skippedCount,
      });
    } catch (err) {
      setFolderError(err instanceof Error ? err.message : String(err));
    } finally {
      setFolderImporting(false);
      e.target.value = "";
    }
  }

  async function handleZipChange(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setFolderError(null);
    setFolderImporting(true);
    try {
      const result = await importZipArchive(file);
      await onImportProject?.({
        name: result.name,
        files: result.files,
        source: "zip",
        skippedCount: result.skippedCount,
      });
    } catch (err) {
      setFolderError(err instanceof Error ? err.message : String(err));
    } finally {
      setFolderImporting(false);
      e.target.value = "";
    }
  }

  async function handleGithubSubmit(e) {
    e.preventDefault();
    const trimmedUrl = githubUrl.trim();
    if (!trimmedUrl) {
      setGithubError("Please enter a GitHub repository URL.");
      return;
    }
    setGithubError(null);
    setGithubImporting(true);
    try {
      const result = await importGithubRepo({
        url: trimmedUrl,
        branch: githubBranch.trim(),
      });
      await onImportProject?.({
        name: result.name,
        files: result.files,
        source: `github:${result.owner}/${result.name}`,
        skippedCount: result.skipped_count || 0,
      });
    } catch (err) {
      setGithubError(err instanceof Error ? err.message : String(err));
    } finally {
      setGithubImporting(false);
    }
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

          {/* 2. Upload Folder / ZIP (ACTIVE) */}
          <div className="launcher-card active-card">
            <div className="card-top">
              <div className="card-icon active-icon">
                <FolderUp size={22} />
              </div>
              <span className="card-badge active-badge">Ready to Import</span>
            </div>

            <h3 className="card-heading">Upload Folder</h3>
            <p className="card-desc">
              Import a local folder or ZIP archive from your computer directly into
              the in-browser workspace.
            </p>

            <input
              ref={folderInputRef}
              type="file"
              webkitdirectory=""
              directory=""
              multiple
              style={{ display: "none" }}
              onChange={handleFolderChange}
            />
            <input
              ref={zipInputRef}
              type="file"
              accept=".zip,application/zip"
              style={{ display: "none" }}
              onChange={handleZipChange}
            />

            {folderError && (
              <div
                role="alert"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "6px",
                  padding: "8px 10px",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--error-bg)",
                  color: "var(--error-color)",
                  fontSize: "12px",
                  marginBottom: "10px",
                }}
              >
                <AlertCircle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>{folderError}</span>
              </div>
            )}

            <div className="card-action" style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn-primary"
                disabled={folderImporting}
                onClick={(e) => {
                  e.stopPropagation();
                  setFolderError(null);
                  folderInputRef.current?.click();
                }}
              >
                {folderImporting ? <Loader2 size={14} className="spin" /> : <FolderUp size={14} />}
                <span>{folderImporting ? "Importing..." : "Choose Folder"}</span>
              </button>

              <button
                type="button"
                className="btn-secondary"
                disabled={folderImporting}
                onClick={(e) => {
                  e.stopPropagation();
                  setFolderError(null);
                  zipInputRef.current?.click();
                }}
              >
                <span>Upload ZIP</span>
              </button>
            </div>
          </div>

          {/* 3. Upload GitHub Link (GitHub OAuth + Repo Picker) */}
          <div className={`launcher-card active-card ${githubConnected || showGithubUrlFallback ? "expanded" : ""}`}>
            <div className="card-top">
              <div className="card-icon active-icon">
                <Github size={22} />
              </div>
              <span className="card-badge active-badge">
                {githubConnected ? "Connected" : "OAuth Connect"}
              </span>
            </div>

            <h3 className="card-heading">Upload GitHub Link</h3>
            <p className="card-desc">
              {githubConnected
                ? `Connected as @${githubLogin}. Pick a public or private repository to import.`
                : "Connect your GitHub account to import public or private repositories into the workspace."}
            </p>

            {githubError && (
              <div
                role="alert"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "6px",
                  padding: "8px 10px",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--error-bg)",
                  color: "var(--error-color)",
                  fontSize: "12px",
                  marginBottom: "10px",
                }}
              >
                <AlertCircle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>{githubError}</span>
              </div>
            )}

            {!githubConnected ? (
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                {/* Pill-style Continue with GitHub button */}
                <button
                  type="button"
                  onClick={handleConnectGithub}
                  disabled={githubConnecting}
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "12px",
                    padding: "10px 18px",
                    borderRadius: "9999px",
                    border: "1px solid var(--border-color)",
                    background: "#f8fafc",
                    color: "#0f172a",
                    fontSize: "14px",
                    fontWeight: 600,
                    cursor: githubConnecting ? "not-allowed" : "pointer",
                    boxShadow: "var(--shadow-sm)",
                    transition: "transform 0.12s ease, box-shadow 0.12s ease",
                  }}
                >
                  <span style={{ display: "inline-flex", alignItems: "center", gap: "10px" }}>
                    {githubConnecting ? (
                      <Loader2 size={18} className="spin" />
                    ) : (
                      <Github size={19} />
                    )}
                    <span>
                      {githubConnecting ? "Redirecting to GitHub..." : "Continue with GitHub"}
                    </span>
                  </span>
                  <ChevronRight size={17} />
                </button>

                <button
                  type="button"
                  onClick={() => setShowGithubUrlFallback((v) => !v)}
                  style={{
                    background: "none",
                    border: "none",
                    padding: 0,
                    color: "var(--text-muted)",
                    fontSize: "12px",
                    cursor: "pointer",
                    textAlign: "left",
                    textDecoration: "underline",
                  }}
                >
                  {showGithubUrlFallback ? "Hide public URL input" : "Or import a public repo URL"}
                </button>

                {showGithubUrlFallback && (
                  <form
                    onSubmit={handleGithubSubmit}
                    style={{ display: "flex", flexDirection: "column", gap: "8px" }}
                  >
                    <input
                      type="url"
                      className="project-name-input"
                      value={githubUrl}
                      onChange={(e) => setGithubUrl(e.target.value)}
                      placeholder="https://github.com/owner/repo"
                      disabled={githubImporting}
                      required
                    />
                    <div style={{ display: "flex", gap: "8px" }}>
                      <input
                        type="text"
                        className="project-name-input"
                        value={githubBranch}
                        onChange={(e) => setGithubBranch(e.target.value)}
                        placeholder="Branch (optional)"
                        disabled={githubImporting}
                      />
                      <button
                        type="submit"
                        className="btn-primary"
                        disabled={githubImporting}
                        style={{ whiteSpace: "nowrap" }}
                      >
                        {githubImporting ? <Loader2 size={14} className="spin" /> : null}
                        <span>Import</span>
                      </button>
                    </div>
                  </form>
                )}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {/* Connected header */}
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "8px",
                    padding: "6px 10px",
                    borderRadius: "var(--radius-sm)",
                    background: "var(--bg-surface)",
                    border: "1px solid var(--border-subtle)",
                    fontSize: "12px",
                  }}
                >
                  <span style={{ display: "inline-flex", alignItems: "center", gap: "8px", minWidth: 0 }}>
                    {githubAvatar && (
                      <img
                        src={githubAvatar}
                        alt={githubLogin || "GitHub"}
                        style={{ width: 20, height: 20, borderRadius: "50%" }}
                      />
                    )}
                    <strong style={{ color: "var(--text-primary)" }}>@{githubLogin}</strong>
                  </span>
                  <div style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                    <button
                      type="button"
                      className="icon-btn"
                      title="Refresh repositories"
                      onClick={loadGithubRepos}
                      disabled={githubReposLoading}
                    >
                      <RefreshCw size={13} className={githubReposLoading ? "spin" : ""} />
                    </button>
                    <button
                      type="button"
                      onClick={handleDisconnectGithub}
                      style={{
                        background: "none",
                        border: "none",
                        color: "var(--error-color)",
                        fontSize: "11px",
                        fontWeight: 600,
                        cursor: "pointer",
                      }}
                    >
                      Disconnect
                    </button>
                  </div>
                </div>

                {/* Search */}
                <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
                  <Search
                    size={13}
                    style={{ position: "absolute", left: 10, color: "var(--text-muted)", pointerEvents: "none" }}
                  />
                  <input
                    type="text"
                    className="project-name-input"
                    value={githubSearch}
                    onChange={(e) => setGithubSearch(e.target.value)}
                    placeholder="Filter repositories..."
                    style={{ paddingLeft: 30, fontSize: "12px" }}
                  />
                </div>

                {/* Repo list */}
                <div
                  style={{
                    maxHeight: "180px",
                    overflowY: "auto",
                    display: "flex",
                    flexDirection: "column",
                    gap: "6px",
                    paddingRight: "2px",
                  }}
                >
                  {githubReposLoading ? (
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "6px",
                        color: "var(--text-muted)",
                        fontSize: "12px",
                        padding: "8px 0",
                      }}
                    >
                      <Loader2 size={13} className="spin" />
                      <span>Loading your repositories...</span>
                    </div>
                  ) : (
                    githubRepos
                      .filter((r) =>
                        (r.full_name || r.name || "")
                          .toLowerCase()
                          .includes(githubSearch.trim().toLowerCase())
                      )
                      .slice(0, 30)
                      .map((repo) => (
                        <div
                          key={repo.id}
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "8px",
                            padding: "6px 10px",
                            borderRadius: "var(--radius-sm)",
                            background: "var(--bg-surface)",
                            border: "1px solid var(--border-subtle)",
                            fontSize: "12px",
                          }}
                        >
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "5px",
                                color: "var(--text-primary)",
                                fontWeight: 600,
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                                whiteSpace: "nowrap",
                              }}
                            >
                              {repo.private && <Lock size={11} style={{ flexShrink: 0, opacity: 0.7 }} />}
                              <span>{repo.full_name || repo.name}</span>
                            </div>
                          </div>
                          <button
                            type="button"
                            className="btn-primary"
                            disabled={githubImporting}
                            onClick={() => handleImportSelectedRepo(repo)}
                            style={{ padding: "4px 10px", fontSize: "11px" }}
                          >
                            {importingRepoId === repo.id ? (
                              <Loader2 size={11} className="spin" />
                            ) : (
                              <span>Import</span>
                            )}
                          </button>
                        </div>
                      ))
                  )}
                </div>
              </div>
            )}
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
                      {renamingId === project.id ? (
                        <form
                          onClick={(e) => e.stopPropagation()}
                          onSubmit={async (e) => {
                            e.preventDefault();
                            const clean = renameDraft.trim();
                            if (clean && onRenameProject) {
                              await onRenameProject(project.id, clean);
                            }
                            setRenamingId(null);
                          }}
                          style={{ display: "flex", alignItems: "center", gap: "4px", flex: 1, minWidth: 0 }}
                        >
                          <input
                            type="text"
                            value={renameDraft}
                            onChange={(e) => setRenameDraft(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Escape") setRenamingId(null);
                            }}
                            autoFocus
                            style={{
                              flex: 1,
                              minWidth: 0,
                              padding: "3px 6px",
                              fontSize: "13px",
                              fontWeight: 600,
                              borderRadius: "4px",
                              border: "1px solid var(--border-color)",
                              background: "var(--bg-panel)",
                              color: "var(--text-primary)",
                            }}
                          />
                          <button type="submit" className="icon-btn" title="Save name">
                            <Check size={14} />
                          </button>
                          <button
                            type="button"
                            className="icon-btn"
                            title="Cancel"
                            onClick={() => setRenamingId(null)}
                          >
                            <X size={14} />
                          </button>
                        </form>
                      ) : (
                        <>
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
                          <div style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                            {onRenameProject && (
                              <button
                                type="button"
                                className="icon-btn"
                                title={`Rename ${project.name}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setRenamingId(project.id);
                                  setRenameDraft(project.name || "");
                                }}
                              >
                                <Pencil size={13} />
                              </button>
                            )}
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
                        </>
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
