import {
  AlertCircle,
  ArrowRight,
  Check,
  ChevronRight,
  FileCode2,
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
  ShieldCheck,
  Sparkles,
  Sun,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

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

const PREVIEW_TABS = [
  {
    id: "app",
    file: "src/App.jsx",
    code: [
      { cls: "hero-code-muted", text: "// Generated after plan approval" },
      { cls: "hero-code-bright", text: 'import { useState } from "react";' },
      { cls: "hero-code-bright", text: "" },
      { cls: "hero-code-accent", text: "export default function App() {" },
      { cls: "hero-code-bright", text: '  const [filter, setFilter] = useState("all");' },
      { cls: "hero-code-bright", text: "  return (" },
      { cls: "hero-code-bright", text: '    <main className="board">' },
      { cls: "hero-code-accent", text: '      <TaskToolbar value={filter} onChange={setFilter} />' },
      { cls: "hero-code-bright", text: "      <TaskGrid filter={filter} />" },
      { cls: "hero-code-bright", text: "    </main>" },
      { cls: "hero-code-bright", text: "  );" },
      { cls: "hero-code-accent", text: "}" },
    ],
  },
  {
    id: "validator",
    file: "validator.log",
    code: [
      { cls: "hero-code-muted", text: "$ static validation (auto-fix loop ready)" },
      { cls: "hero-code-accent", text: "✓ index.html      links verified" },
      { cls: "hero-code-accent", text: "✓ style.css       braces balanced" },
      { cls: "hero-code-accent", text: "✓ src/App.jsx     syntax & DOM IDs valid" },
      { cls: "hero-code-accent", text: "✓ package.json    scripts present" },
      { cls: "hero-code-bright", text: "" },
      { cls: "hero-code-muted", text: "Reviewer: approved · 0 blocking issues" },
      { cls: "hero-code-accent", text: "Status: PASSED  (ready for WebContainer preview)" },
    ],
  },
];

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
  const [projectQuery, setProjectQuery] = useState("");
  const [heroTab, setHeroTab] = useState("app");

  const startSectionRef = useRef(null);
  const nameInputRef = useRef(null);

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

  const scrollToStart = (focusCreate = false) => {
    startSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    if (focusCreate) {
      setShowNameInput(true);
      setTimeout(() => nameInputRef.current?.focus(), 250);
    }
  };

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

  const filteredProjects = useMemo(() => {
    const q = projectQuery.trim().toLowerCase();
    if (!q) return savedProjects;
    return savedProjects.filter((p) => (p.name || "").toLowerCase().includes(q));
  }, [savedProjects, projectQuery]);

  const activePreviewTab = PREVIEW_TABS.find((t) => t.id === heroTab) || PREVIEW_TABS[0];
  const userInitial = (userEmail || "U")[0].toUpperCase();

  return (
    <div className="home-shell">
      {/* ── Sticky Navigation ── */}
      <header className="home-nav">
        <div className="home-nav-inner">
          <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
            <div className="brand-badge">
              <div className="brand-icon">
                <Sparkles size={14} />
              </div>
              <span>AgenticDev</span>
              <span className="brand-tag">IDE</span>
            </div>

            <nav className="home-nav-links" aria-label="Workspace sections">
              <a className="home-nav-link" href="#start">New workspace</a>
              <a className="home-nav-link" href="#projects">Projects</a>
              <a className="home-nav-link" href="#history">Run history</a>
              <a className="home-nav-link" href="#workflow">Workflow</a>
            </nav>
          </div>

          <div className="home-nav-actions">
            <button
              type="button"
              className="theme-toggle-btn"
              onClick={onToggleTheme}
              title={`Switch to ${dark ? "Light" : "Dark"} Theme`}
              aria-label={`Switch to ${dark ? "Light" : "Dark"} Theme`}
            >
              {dark ? <Sun size={14} /> : <Moon size={14} />}
              <span>{dark ? "Light" : "Dark"}</span>
            </button>

            {userEmail && (
              <div className="user-chip" title={userEmail}>
                <span className="user-avatar-dot">{userInitial}</span>
                <span className="user-chip-email">{userEmail}</span>
              </div>
            )}

            {onSignOut && (
              <button
                type="button"
                className="btn-secondary btn-sm"
                onClick={onSignOut}
                title="Sign out"
              >
                <LogOut size={13} />
                <span>Sign out</span>
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="home-main">
        {/* ── Hero Section ── */}
        <section className="hero-section">
          <div className="hero-copy">
            <h1 className="hero-title">
              Plan, review, and ship web apps from one IDE.
            </h1>
            <p className="hero-subtitle">
              Describe what you want to build or import an existing repo. Approve the implementation plan before code streams, then validate and preview live in your browser.
            </p>

            <div className="hero-cta-row">
              <button
                type="button"
                className="btn-primary"
                onClick={() => scrollToStart(true)}
              >
                <FolderPlus size={16} />
                <span>Create project</span>
              </button>

              <button
                type="button"
                className="btn-secondary"
                onClick={onOpenSample}
              >
                <span>Open starter sample</span>
                <ArrowRight size={15} />
              </button>
            </div>

            <div className="hero-facts">
              <span className="hero-fact">
                <ShieldCheck size={14} color="var(--accent-primary)" />
                Human approval before coding
              </span>
              <span className="hero-fact">
                <Zap size={14} color="var(--accent-primary)" />
                Auto-fix validation loops
              </span>
            </div>
          </div>

          {/* Interactive Workbench Preview */}
          <div className="hero-preview" aria-label="AgenticDev IDE preview">
            <div className="hero-preview-bar">
              <div className="hero-preview-tabs" role="tablist">
                {PREVIEW_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={heroTab === tab.id}
                    className={`hero-preview-tab ${heroTab === tab.id ? "active" : ""}`}
                    onClick={() => setHeroTab(tab.id)}
                  >
                    {tab.file}
                  </button>
                ))}
              </div>
              <span>webcontainer ready</span>
            </div>

            <div className="hero-preview-grid">
              <div className="hero-preview-sidebar">
                <div className="hero-preview-file">
                  <FileCode2 size={12} />
                  <span>index.html</span>
                </div>
                <div className="hero-preview-file">
                  <FileCode2 size={12} />
                  <span>style.css</span>
                </div>
                <div className={`hero-preview-file ${heroTab === "app" ? "active" : ""}`}>
                  <FileCode2 size={12} />
                  <span>src/App.jsx</span>
                </div>
                <div className={`hero-preview-file ${heroTab === "validator" ? "active" : ""}`}>
                  <Check size={12} />
                  <span>validator.log</span>
                </div>
                <div className="hero-preview-file">
                  <FileCode2 size={12} />
                  <span>package.json</span>
                </div>
              </div>

              <div className="hero-preview-code">
                {activePreviewTab.code.map((line, idx) => (
                  <div key={idx} className={line.cls}>
                    {line.text || " "}
                  </div>
                ))}
              </div>
            </div>

            <div className="hero-preview-footer">
              <div className="hero-stage-list">
                <span className="hero-stage-pill done">Plan</span>
                <span className="hero-stage-pill done">Approve</span>
                <span className="hero-stage-pill done">Code</span>
                <span className="hero-stage-pill done">Validate</span>
                <span className="hero-stage-pill done">Review</span>
              </div>
              <span>Saved to Supabase</span>
            </div>
          </div>
        </section>

        {/* ── Start or Import a Workspace ── */}
        <section id="start" ref={startSectionRef} className="home-section">
          <div className="section-head">
            <div>
              <h2 className="section-title">Start a workspace</h2>
              <p className="section-subtitle">
                Create a blank project, upload local files, or connect your GitHub account.
              </p>
            </div>
          </div>

          <div className="start-grid">
            {/* 1. Create New Project */}
            <div className="start-pane">
              <div className="start-pane-head">
                <div className="start-pane-icon">
                  <FolderPlus size={18} />
                </div>
                <span className="status-badge success">Recommended</span>
              </div>

              <h3 className="start-pane-title">Create new project</h3>
              <p className="start-pane-desc">
                Launch a clean workspace and let the Planner and Coder generate your files from a prompt.
              </p>

              <div className="start-pane-actions">
                {showNameInput ? (
                  <form onSubmit={handleCreate} style={{ display: "flex", gap: 8 }}>
                    <input
                      ref={nameInputRef}
                      id="project-name-input"
                      type="text"
                      className="text-input"
                      value={projectName}
                      onChange={(e) => setProjectName(e.target.value)}
                      placeholder="my-web-app"
                      autoFocus
                    />
                    <button
                      type="submit"
                      className="btn-primary"
                      disabled={creatingProject}
                    >
                      {creatingProject && <Loader2 size={14} className="spin" />}
                      <span>{creatingProject ? "Creating" : "Launch"}</span>
                    </button>
                  </form>
                ) : (
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => setShowNameInput(true)}
                  >
                    <span>New project</span>
                    <ArrowRight size={14} />
                  </button>
                )}
              </div>
            </div>

            {/* 2. Upload Folder / ZIP */}
            <div className="start-pane">
              <div className="start-pane-head">
                <div className="start-pane-icon">
                  <FolderUp size={18} />
                </div>
                <span className="status-badge neutral">Local files</span>
              </div>

              <h3 className="start-pane-title">Upload folder or ZIP</h3>
              <p className="start-pane-desc">
                Import an existing project from your computer. Heavy folders like node_modules and .env secrets are skipped automatically.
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
                <div role="alert" className="inline-alert error">
                  <AlertCircle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{folderError}</span>
                </div>
              )}

              <div className="start-pane-actions">
                <div className="start-btn-row">
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={folderImporting}
                    onClick={() => {
                      setFolderError(null);
                      folderInputRef.current?.click();
                    }}
                  >
                    {folderImporting ? <Loader2 size={14} className="spin" /> : <FolderUp size={14} />}
                    <span>{folderImporting ? "Importing..." : "Choose folder"}</span>
                  </button>

                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={folderImporting}
                    onClick={() => {
                      setFolderError(null);
                      zipInputRef.current?.click();
                    }}
                  >
                    <span>Upload ZIP</span>
                  </button>
                </div>
              </div>
            </div>

            {/* 3. Connect GitHub Repo */}
            <div className="start-pane">
              <div className="start-pane-head">
                <div className="start-pane-icon">
                  <Github size={18} />
                </div>
                <span className={`status-badge ${githubConnected ? "success" : "neutral"}`}>
                  {githubConnected ? "Connected" : "OAuth"}
                </span>
              </div>

              <h3 className="start-pane-title">Import from GitHub</h3>
              <p className="start-pane-desc">
                {githubConnected
                  ? `Signed in as @${githubLogin}. Select any public or private repository to open.`
                  : "Connect your GitHub account to browse and import public or private repositories."}
              </p>

              {githubError && (
                <div role="alert" className="inline-alert error">
                  <AlertCircle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{githubError}</span>
                </div>
              )}

              <div className="start-pane-actions">
                {!githubConnected ? (
                  <>
                    <button
                      type="button"
                      className="btn-github"
                      onClick={handleConnectGithub}
                      disabled={githubConnecting}
                    >
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 9 }}>
                        {githubConnecting ? (
                          <Loader2 size={16} className="spin" />
                        ) : (
                          <Github size={16} />
                        )}
                        <span>
                          {githubConnecting ? "Redirecting to GitHub..." : "Continue with GitHub"}
                        </span>
                      </span>
                      <ChevronRight size={16} />
                    </button>

                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => setShowGithubUrlFallback((v) => !v)}
                      style={{ alignSelf: "flex-start", paddingLeft: 0 }}
                    >
                      {showGithubUrlFallback ? "Hide public URL input" : "Or paste a public repo URL"}
                    </button>

                    {showGithubUrlFallback && (
                      <form onSubmit={handleGithubSubmit} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        <input
                          type="url"
                          className="text-input"
                          value={githubUrl}
                          onChange={(e) => setGithubUrl(e.target.value)}
                          placeholder="https://github.com/owner/repo"
                          disabled={githubImporting}
                          required
                        />
                        <div style={{ display: "flex", gap: 8 }}>
                          <input
                            type="text"
                            className="text-input"
                            value={githubBranch}
                            onChange={(e) => setGithubBranch(e.target.value)}
                            placeholder="Branch (optional)"
                            disabled={githubImporting}
                          />
                          <button
                            type="submit"
                            className="btn-primary"
                            disabled={githubImporting}
                          >
                            {githubImporting && <Loader2 size={13} className="spin" />}
                            <span>Import</span>
                          </button>
                        </div>
                      </form>
                    )}
                  </>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        padding: "6px 10px",
                        borderRadius: "var(--radius-sm)",
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border-subtle)",
                        fontSize: "var(--font-xs)",
                      }}
                    >
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                        {githubAvatar && (
                          <img
                            src={githubAvatar}
                            alt={githubLogin || "GitHub"}
                            style={{ width: 18, height: 18, borderRadius: "50%" }}
                          />
                        )}
                        <strong style={{ color: "var(--text-primary)" }}>@{githubLogin}</strong>
                      </span>
                      <div style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <button
                          type="button"
                          className="icon-btn"
                          title="Refresh repositories"
                          onClick={loadGithubRepos}
                          disabled={githubReposLoading}
                        >
                          <RefreshCw size={12} className={githubReposLoading ? "spin" : ""} />
                        </button>
                        <button
                          type="button"
                          className="btn-ghost btn-sm"
                          onClick={handleDisconnectGithub}
                          style={{ color: "var(--error-color)", height: 26, padding: "0 6px" }}
                        >
                          Disconnect
                        </button>
                      </div>
                    </div>

                    <div className="auth-input-wrap">
                      <Search size={13} className="auth-input-icon" />
                      <input
                        type="text"
                        className="text-input"
                        value={githubSearch}
                        onChange={(e) => setGithubSearch(e.target.value)}
                        placeholder="Filter repositories..."
                        style={{ height: 32, fontSize: "var(--font-xs)" }}
                      />
                    </div>

                    <div className="repo-picker-list">
                      {githubReposLoading ? (
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                            padding: 12,
                            color: "var(--text-muted)",
                            fontSize: "var(--font-xs)",
                          }}
                        >
                          <Loader2 size={13} className="spin" />
                          <span>Loading repositories...</span>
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
                            <div key={repo.id} className="repo-picker-row">
                              <span className="repo-picker-name">
                                {repo.private && <Lock size={11} style={{ flexShrink: 0, opacity: 0.7 }} />}
                                <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                                  {repo.full_name || repo.name}
                                </span>
                              </span>
                              <button
                                type="button"
                                className="btn-secondary btn-sm"
                                disabled={githubImporting}
                                onClick={() => handleImportSelectedRepo(repo)}
                                style={{ height: 26, padding: "0 9px" }}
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
          </div>

          {/* Starter sample bar */}
          <div className="sample-strip" onClick={onOpenSample} role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") onOpenSample(); }}>
            <div className="sample-strip-left">
              <div className="sample-strip-icon">
                <Gamepad2 size={18} />
              </div>
              <div>
                <div className="sample-strip-title">Try the interactive Tic-Tac-Toe sample</div>
                <div className="sample-strip-desc">
                  Explore the Monaco editor, AI engineer chat, and live WebContainer preview with a pre-built app.
                </div>
              </div>
            </div>
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={(e) => {
                e.stopPropagation();
                onOpenSample();
              }}
            >
              <span>Open sample</span>
              <ArrowRight size={13} />
            </button>
          </div>
        </section>

        {/* ── Saved Projects ── */}
        <section id="projects" className="home-section">
          <div className="section-head">
            <div>
              <h2 className="section-title" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <FolderOpen size={18} color="var(--accent-primary)" />
                Saved projects
                <span className="panel-count">{savedProjects.length}</span>
              </h2>
              <p className="section-subtitle">
                Synced to your Supabase account with per-file storage and row-level isolation.
              </p>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {savedProjects.length > 0 && (
                <div className="auth-input-wrap" style={{ width: 210 }}>
                  <Search size={13} className="auth-input-icon" />
                  <input
                    type="text"
                    className="text-input"
                    value={projectQuery}
                    onChange={(e) => setProjectQuery(e.target.value)}
                    placeholder="Filter projects..."
                    style={{ height: 32, fontSize: "var(--font-xs)" }}
                  />
                </div>
              )}

              {onRefreshProjects && (
                <button
                  type="button"
                  className="btn-secondary btn-sm"
                  onClick={onRefreshProjects}
                  disabled={projectsLoading}
                  style={{ height: 32 }}
                >
                  <RefreshCw size={13} className={projectsLoading ? "spin" : ""} />
                  <span>Refresh</span>
                </button>
              )}
            </div>
          </div>

          {projectsError && (
            <div role="alert" className="inline-alert error" style={{ marginBottom: 14 }}>
              <AlertCircle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{projectsError}</span>
            </div>
          )}

          {projectsLoading ? (
            <div className="empty-state-box" style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 8 }}>
              <Loader2 size={14} className="spin" />
              <span>Loading your projects...</span>
            </div>
          ) : filteredProjects.length === 0 ? (
            <div className="empty-state-box">
              {projectQuery.trim()
                ? `No projects match "${projectQuery.trim()}".`
                : "No saved projects yet. Create a workspace or import a folder above."}
            </div>
          ) : (
            <div className="projects-table">
              <div className="projects-table-head">
                <span>Project</span>
                <span>Files</span>
                <span>Last updated</span>
                <span style={{ textAlign: "right" }}>Actions</span>
              </div>

              {filteredProjects.map((project) => (
                <div
                  key={project.id}
                  className="projects-table-row"
                  onClick={() => onOpenProject && onOpenProject(project)}
                >
                  <div className="project-row-name">
                    <FileCode2 size={15} color="var(--text-muted)" style={{ flexShrink: 0 }} />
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
                        style={{ display: "flex", alignItems: "center", gap: 4, flex: 1, minWidth: 0 }}
                      >
                        <input
                          type="text"
                          className="text-input"
                          value={renameDraft}
                          onChange={(e) => setRenameDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Escape") setRenamingId(null);
                          }}
                          autoFocus
                          style={{ height: 28, fontSize: "var(--font-xs)" }}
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
                      <span>{project.name}</span>
                    )}
                  </div>

                  <span className="project-row-meta">
                    {project.files?.length ?? 0} files
                  </span>

                  <span className="project-row-meta">
                    {formatRelativeDate(project.updatedAt || project.createdAt)}
                  </span>

                  <div className="project-row-actions">
                    {onRenameProject && renamingId !== project.id && (
                      <button
                        type="button"
                        className="icon-btn"
                        title={`Rename ${project.name}`}
                        aria-label={`Rename ${project.name}`}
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
                        className="icon-btn danger"
                        title={`Delete ${project.name}`}
                        aria-label={`Delete ${project.name}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onDeleteProject(project.id);
                        }}
                      >
                        <Trash2 size={14} />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* ── Recent Run History ── */}
        <section id="history" className="home-section">
          <div className="section-head">
            <div>
              <h2 className="section-title" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <History size={18} color="var(--accent-primary)" />
                Recent run history
                <span className="panel-count">{runHistory.length}</span>
              </h2>
              <p className="section-subtitle">
                Every workflow execution recorded with status, summary, and timestamps.
              </p>
            </div>
          </div>

          {runHistoryError && (
            <div role="alert" className="inline-alert error" style={{ marginBottom: 14 }}>
              <AlertCircle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{runHistoryError}</span>
            </div>
          )}

          {runHistoryLoading ? (
            <div className="empty-state-box" style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 8 }}>
              <Loader2 size={14} className="spin" />
              <span>Loading run history...</span>
            </div>
          ) : runHistory.length === 0 ? (
            <div className="empty-state-box">
              No agent runs recorded yet. Open a project and submit a prompt to track history here.
            </div>
          ) : (
            <div className="history-list">
              {runHistory.slice(0, 10).map((entry) => {
                const matchedProject = savedProjects.find((p) => p.id === entry.projectId);
                const badgeClass =
                  entry.status === "completed"
                    ? "success"
                    : entry.status === "failed" || entry.status === "rejected"
                      ? "error"
                      : "warning";
                const summaryText =
                  entry.errorMessage ||
                  entry.details?.prompt ||
                  entry.details?.summary ||
                  (typeof entry.output === "string" ? entry.output : "") ||
                  "Agent run recorded.";
                return (
                  <div key={entry.id} className="history-row">
                    <div>
                      <span className={`status-badge ${badgeClass}`}>
                        {entry.status}
                      </span>
                    </div>
                    <span className="history-project">
                      {matchedProject?.name || "Project"}
                    </span>
                    <span className="history-summary">{summaryText}</span>
                    <span className="history-time">{formatRelativeDate(entry.createdAt)}</span>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* ── How It Works (Architectural Columns, not card soup) ── */}
        <section id="workflow" className="home-section">
          <div className="section-head">
            <div>
              <h2 className="section-title">How the workflow runs</h2>
              <p className="section-subtitle">
                Four specialized agents coordinated by LangGraph with human review and bounded auto-fix retries.
              </p>
            </div>
          </div>

          <div className="workflow-columns">
            <div className="workflow-col">
              <div className="workflow-col-step">01 / Plan</div>
              <h3>Structured roadmap</h3>
              <p>Inspects your prompt and existing files, filters off-topic input with guardrails, and drafts an editable plan.</p>
            </div>
            <div className="workflow-col">
              <div className="workflow-col-step">02 / Approve</div>
              <h3>Human-in-the-loop gate</h3>
              <p>Approve, edit inline, request a re-think with feedback, or reject before a single file is overwritten.</p>
            </div>
            <div className="workflow-col">
              <div className="workflow-col-step">03 / Code</div>
              <h3>Streaming generation</h3>
              <p>Streams files live over SSE via LiteLLM smart routing, using cohesive single-pass or dynamic parallel workers.</p>
            </div>
            <div className="workflow-col">
              <div className="workflow-col-step">04 / Verify</div>
              <h3>Static checks &amp; review</h3>
              <p>Runs syntax, DOM ID, tsc, and eslint checks plus full-file LLM review, looping back to fix errors automatically.</p>
            </div>
          </div>
        </section>
      </main>

      <footer className="home-footer">
        <div className="home-footer-inner">
          <div className="brand-badge" style={{ fontSize: "var(--font-sm)" }}>
            <div className="brand-icon" style={{ width: 22, height: 22 }}>
              <Sparkles size={12} />
            </div>
            <span>AgenticDev</span>
          </div>
          <span>Powered by LangGraph, FastAPI, Supabase, and WebContainers.</span>
        </div>
      </footer>
    </div>
  );
}
