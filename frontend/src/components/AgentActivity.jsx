import {
  AlertCircle,
  CheckCircle2,
  CircleAlert,
  CircleDot,
  FileEdit,
  ListTodo,
  Loader2,
  Sparkles,
  Terminal,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

const defaultIcons = {
  status: CircleDot,
  analysis: Sparkles,
  plan: ListTodo,
  tool: Terminal,
  change: FileEdit,
  success: CheckCircle2,
  error: AlertCircle,
  agent_started: Loader2,
  agent_completed: CheckCircle2,
  file_created: FileEdit,
  approval_required: CircleAlert,
  approval_waiting: Loader2,
  validation: CheckCircle2,
  run_completed: CheckCircle2,
};

function formatEventMessage(event) {
  const msg = event.message || "";
  // If the message is a raw dump of code or JSON or very long markdown
  if (msg.includes("```") || msg.includes('{"files"') || msg.length > 140) {
    if (event.agent === "Planner") {
      return "Formulated project implementation plan and file roadmap.";
    }
    if (event.agent === "Supervisor") {
      return "Analyzed user requirements and system architecture.";
    }
    if (event.agent === "Analyst") {
      return "Reviewed existing project structure and dependencies.";
    }
    if (event.agent === "Coder") {
      return "Generated application source files.";
    }
    // Truncate cleanly
    const firstLine = msg.split("\n")[0].trim();
    if (firstLine.length > 0 && firstLine.length < 120) {
      return firstLine;
    }
    return msg.slice(0, 110) + "...";
  }
  return msg;
}


/**
 * Work out which events are *genuinely* still in progress.
 *
 * Previously every event with status "running" / type "agent_started" spun
 * forever, because nothing ever marked it finished. Now an event only spins
 * when:
 *   - the overall run is still active, AND
 *   - it is the latest "started/waiting" event of its agent, AND
 *   - nothing afterwards has completed, failed or superseded it.
 */
function computeActiveIndexes(
  events,
  running
) {
  const active = new Set();
  if (!running) return active;

  const openByAgent = new Map();

  const closeAll = () => {
    openByAgent.forEach((idx) => active.delete(idx));
    openByAgent.clear();
  };

  events.forEach((event, idx) => {
    const agent = event.agent || "System";
    const status = String(event.status ?? "").toLowerCase();

    const isDoneStatus = [
      "completed",
      "complete",
      "done",
      "success",
      "failed",
      "error",
      "rejected",
      "approved",
      "skipped",
    ].includes(status);

    // Run finished or failed -> nothing can still be working.
    if (event.type === "run_completed" || event.type === "error") {
      closeAll();
      return;
    }

    const isStart =
      !isDoneStatus &&
      (event.type === "agent_started" ||
        event.type === "approval_waiting" ||
        (status === "running" && agent !== "System"));

    if (isStart) {
      // Agents run one after another: a new start closes everyone else.
      openByAgent.forEach((openIdx, openAgent) => {
        if (openAgent !== agent) {
          active.delete(openIdx);
          openByAgent.delete(openAgent);
        }
      });
      // A repeated start for the same agent replaces the older one.
      const previous = openByAgent.get(agent);
      if (previous !== undefined) active.delete(previous);

      openByAgent.set(agent, idx);
      active.add(idx);
      return;
    }

    // Completion-style events close the agent's open item.
    if (
      event.type === "agent_completed" ||
      event.type === "success" ||
      event.type === "file_created" ||
      event.type === "validation" ||
      event.type === "approval_required" ||
      isDoneStatus
    ) {
      const open = openByAgent.get(agent);
      if (open !== undefined) {
        active.delete(open);
        openByAgent.delete(agent);
      }
    }

    // Once the human has answered, an approval wait is over.
    if (event.agent === "System" && /Human (approved|rejected)/i.test(event.message)) {
      closeAll();
    }
  });

  return active;
}

export default function AgentActivity({
  events,
  running,
  onClearEvents,
}) {
  const feedRef = useRef(null);
  const bottomRef = useRef(null);

  const activeIndexes = useMemo(
    () => computeActiveIndexes(events, running),
    [events, running]
  );

  // Automatically scroll down when new events arrive
  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: "smooth",
      block: "end",
    });
  }, [events.length]);

  return (
    <div className="subpanel">
      {/* HEADER */}
      <div className="panel-header">
        <div className="panel-header-left">
          <span className="panel-title">
            <Sparkles size={14} color="var(--accent-primary)" />
            AI Activity
          </span>

          <span className="panel-count">{events.length}</span>

          {running && (
            <span className="status-badge success">
              <Loader2 className="spin" size={11} />
              Active
            </span>
          )}
        </div>

        <div className="panel-header-actions">
          {events.length > 0 && (
            <button
              type="button"
              className="icon-btn"
              title="Clear Activities"
              aria-label="Clear Activities"
              onClick={onClearEvents}
            >
              <Trash2 size={13} />
            </button>
          )}
        </div>
      </div>

      {/* ACTIVITY FEED */}
      <div ref={feedRef} className="activity-feed">
        {events.length === 0 ? (
          <div className="activity-empty">
            <div className="activity-empty-icon">
              <Sparkles size={18} />
            </div>

            <strong>No activities yet</strong>

            <p>
              When you prompt the AI, actions, planned steps, and file
              modifications will appear live in this feed.
            </p>
          </div>
        ) : (
          <>
            {events.map((event, idx) => {
              const isRunning = activeIndexes.has(idx);

              const valStatus = String(event.data?.status ?? "").toUpperCase();
              const isValidation = event.type === "validation";
              const isValidationSkipped =
                isValidation &&
                (event.status === "skipped" || valStatus === "SKIPPED");
              const isValidationFailed =
                isValidation &&
                !isValidationSkipped &&
                (event.status === "failed" ||
                  valStatus === "FAILED" ||
                  valStatus === "ERROR" ||
                  event.data?.passed === false);

              const isCompleted =
                !isRunning &&
                !isValidationSkipped &&
                !isValidationFailed &&
                (event.status === "completed" ||
                  event.type === "agent_completed" ||
                  event.type === "success" ||
                  event.type === "run_completed");

              const Icon = isRunning
                ? Loader2
                : isValidationFailed
                ? AlertCircle
                : isValidationSkipped
                ? CircleAlert
                : isCompleted
                ? CheckCircle2
                : event.type === "agent_started" ||
                  event.type === "approval_waiting"
                ? CircleDot
                : defaultIcons[event.type] ?? Sparkles;

              const cleanMsg = formatEventMessage(event);

              return (
                <div key={event.id || idx} className="activity-card">
                  <div className={`activity-icon-badge ${event.type}`}>
                    <Icon
                      size={14}
                      className={isRunning ? "spin" : undefined}
                      color={
                        isRunning
                          ? "var(--accent-primary)"
                          : isValidationFailed
                          ? "var(--error-color)"
                          : isValidationSkipped
                          ? "var(--warning-color)"
                          : isCompleted
                          ? "var(--success-color)"
                          : undefined
                      }
                    />
                  </div>

                  <div className="activity-content">
                    <div className="activity-head-row">
                      {event.agent && (
                        <span className="activity-agent-name">{event.agent}</span>
                      )}

                      {isRunning && (
                        <span className="status-badge success">
                          <Loader2 size={10} className="spin" />
                          Working
                        </span>
                      )}

                      {isCompleted && (
                        <span className="status-badge success">Done</span>
                      )}

                      {isValidationSkipped && (
                        <span className="status-badge warning">Skipped</span>
                      )}

                      {isValidationFailed && (
                        <span className="status-badge error">
                          {valStatus === "ERROR" ? "Error" : "Failed"}
                        </span>
                      )}
                    </div>

                    <div className="activity-msg">{cleanMsg}</div>

                    {event.path && (
                      <div className="activity-path">{event.path}</div>
                    )}

                    <div className="activity-time">
                      {new Date(event.timestamp).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                        second: "2-digit",
                      })}
                    </div>
                  </div>
                </div>
              );
            })}

            <div ref={bottomRef} style={{ height: 1, width: "100%" }} />
          </>
        )}
      </div>
    </div>
  );
}