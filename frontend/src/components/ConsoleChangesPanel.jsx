import {
  Brain,
  CheckCircle2,
  Database,
  FileEdit,
  RefreshCw,
  SquareTerminal,
  Trash2,
} from "lucide-react";
import React, { useEffect, useRef, useState } from "react";

export default function ConsoleChangesPanel({
  logs,
  changes,
  sessionMemory,
  sessionId,
  onRefreshMemory,
  onClearLogs,
  onSelectFile,
}) {
  const [activeTab, setActiveTab] = useState("console");
  const consoleBottomRef = useRef(null);

  useEffect(() => {
    if (activeTab === "console") {
      consoleBottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [logs.length, activeTab]);

  return (
    <div className="console-changes-panel">
      {/* PANEL TABS */}
      <div className="panel-tabs-header">
        <div className="panel-tab-btns">
          <button
            className={`panel-tab-btn ${activeTab === "console" ? "active" : ""}`}
            onClick={() => setActiveTab("console")}
            type="button"
          >
            <SquareTerminal size={13} />
            <span>Console</span>
            <span className="tab-counter">{logs.length}</span>
          </button>

          <button
            className={`panel-tab-btn ${activeTab === "changes" ? "active" : ""}`}
            onClick={() => setActiveTab("changes")}
            type="button"
          >
            <FileEdit size={13} />
            <span>AI Changes</span>
            <span className="tab-counter">{changes.length}</span>
          </button>

          <button
            className={`panel-tab-btn ${activeTab === "memory" ? "active" : ""}`}
            onClick={() => {
              setActiveTab("memory");
              onRefreshMemory?.();
            }}
            type="button"
          >
            <Brain size={13} color="var(--accent-primary)" />
            <span>Session Memory</span>
            {sessionId && (
              <span className="status-badge success">Live</span>
            )}
          </button>
        </div>

        <div className="panel-header-actions">
          {activeTab === "console" && logs.length > 0 && (
            <button
              className="icon-btn"
              title="Clear Console Logs"
              onClick={onClearLogs}
              type="button"
            >
              <Trash2 size={13} />
            </button>
          )}

          {activeTab === "memory" && (
            <button
              className="icon-btn"
              title="Refresh Session Memory"
              onClick={onRefreshMemory}
              type="button"
            >
              <RefreshCw size={12} />
            </button>
          )}
        </div>
      </div>

      {/* CONSOLE TAB */}
      {activeTab === "console" && (
        <div className="console-terminal">
          {logs.length === 0 ? (
            <div className="console-empty">
              $ WebContainer console ready. Logs and build messages will appear here.
            </div>
          ) : (
            logs.map((log, index) => {
              // Sanitize log line to avoid gigantic blocks in terminal
              const line =
                log.length > 250 ? log.slice(0, 240) + "..." : log;
              return (
                <div key={`${log}-${index}`} className="console-line">
                  <span className="console-prompt">$</span>
                  <span>{line}</span>
                </div>
              );
            })
          )}
          <div ref={consoleBottomRef} />
        </div>
      )}

      {/* AI CHANGES TAB */}
      {activeTab === "changes" && (
        <div className="changes-list">
          {changes.length === 0 ? (
            <div className="panel-empty-copy">
              No file changes recorded yet. When the AI edits code, affected files will be tracked here.
            </div>
          ) : (
            changes.map((item, idx) => (
              <div
                key={`${item.path}-${idx}`}
                className="change-item"
                onClick={() => onSelectFile(item.path)}
                title="Click to view file in editor"
              >
                <span className="change-path">
                  <FileEdit size={13} color="var(--accent-primary)" />
                  {item.path}
                </span>

                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className={`change-badge ${item.action}`}>
                    {item.action}
                  </span>
                  <span
                    style={{
                      fontSize: "var(--font-2xs)",
                      color: "var(--text-muted)",
                    }}
                  >
                    {new Date(item.timestamp).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* SESSION MEMORY TAB */}
      {activeTab === "memory" && (
        <div className="memory-container">
          {/* SESSION OVERVIEW CARD */}
          <div className="memory-card">
            <div className="memory-header">
              <div className="memory-title">
                <Database size={14} />
                <span>Workflow Session Memory</span>
              </div>
              <span className="memory-badge">
                {sessionId ? `Session: ${sessionId.slice(0, 10)}...` : "Active"}
              </span>
            </div>

            <div className="memory-item">
              <span className="memory-key">Orchestrator:</span>
              <span className="memory-value">LangGraph StateGraph</span>
            </div>

            <div className="memory-item">
              <span className="memory-key">State Store:</span>
              <span className="memory-value">Supabase + Memory Runtime</span>
            </div>

            <div className="memory-item">
              <span className="memory-key">Event Replay:</span>
              <span className="memory-value">SSE Sequence Buffer</span>
            </div>

            <div className="memory-item">
              <span className="memory-key">Session ID:</span>
              <span className="memory-value" style={{ fontFamily: "var(--font-mono)", fontSize: "11px" }}>
                {sessionId || "Initialized / Ready"}
              </span>
            </div>

            <div className="memory-item">
              <span className="memory-key">Retained Events:</span>
              <span className="memory-value">
                {sessionMemory?.events_count ?? sessionMemory?.events?.length ?? 0} workflow events tracked
              </span>
            </div>
          </div>

          {/* SESSION EVENTS LOG */}
          <div className="memory-card">
            <div className="memory-header">
              <div className="memory-title">
                <Brain size={14} />
                <span>Retained Agent Transitions &amp; Memory</span>
              </div>
            </div>

            {sessionMemory?.events && sessionMemory.events.length > 0 ? (
              <div className="memory-event-list">
                {sessionMemory.events.map((evt, i) => (
                  <div key={i} className="memory-event-row">
                    <div className="memory-event-meta">
                      <strong style={{ color: "var(--accent-primary)" }}>{evt.author}</strong>
                      <span style={{ color: "var(--text-muted)", fontSize: "10px" }}>{evt.timestamp}</span>
                    </div>
                    <div style={{ color: "var(--text-secondary)" }}>{evt.summary}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="panel-empty-copy" style={{ textAlign: "left", padding: "6px 0" }}>
                No past session memory stored yet. Trigger an agent workflow to record session memory.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
