import {
  Check,
  ChevronRight,
  CircleAlert,
  Loader2,
  MessageSquare,
  Pencil,
  RefreshCw,
  RotateCcw,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";

export default function ChatPanel({
  messages,
  running,
  onSubmit,
  onClearChat,
  onSelectFile,
  approval,
  approvalLoading = false,
  onApproval,
}) {
  const [input, setInput] = useState("");
  const [isEditingPlan, setIsEditingPlan] = useState(false);
  const [editedPlan, setEditedPlan] = useState("");
  const [approvalFeedback, setApprovalFeedback] = useState("");

  useEffect(() => {
    setEditedPlan(
      typeof approval?.data?.plan === "string" ? approval.data.plan : ""
    );
    setIsEditingPlan(false);
    setApprovalFeedback("");
  }, [approval]);

  const submit = () => {
    const value = input.trim();

    if (!value || running || approval) {
      return;
    }

    onSubmit(value);
    setInput("");
  };

  const isPlanApproval =
    approval?.approval_type === "plan_approval";

  const isBuildApproval =
    approval?.approval_type === "build_approval";

  const originalPlan =
    typeof approval?.data?.plan === "string" ? approval.data.plan : "";
  const hasPlanText = isPlanApproval && Boolean(originalPlan);
  const isPlanModified =
    hasPlanText && editedPlan.trim() !== originalPlan.trim();
  const isEditedPlanEmpty = hasPlanText && !editedPlan.trim();

  return (
    <div className="subpanel">
      <div className="panel-header">
        <div className="panel-header-left">
          <span className="panel-title">
            <MessageSquare size={14} color="var(--accent-primary)" />
            AI Engineer
          </span>
        </div>

        <button
          className="approval-mini-btn"
          onClick={onClearChat}
          title="Clear chat"
          type="button"
        >
          Clear
        </button>
      </div>

      <div className="chat-messages-scroll">
        {messages.map((message) => (
          <div
            key={message.id}
            className={`chat-row ${message.sender === "user" ? "user" : "assistant"}`}
          >
            <div className="chat-msg-bubble">{message.content}</div>

            {message.modifiedFiles && message.modifiedFiles.length > 0 && (
              <div className="chat-file-chips">
                {message.modifiedFiles.map((file) => (
                  <button
                    key={file}
                    type="button"
                    className="chat-file-chip"
                    onClick={() => onSelectFile?.(file)}
                  >
                    {file}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}

        {running && !approval && (
          <div className="chat-status-line">
            <Loader2 size={14} className="spin" color="var(--accent-primary)" />
            AI is analyzing and coding...
          </div>
        )}

        {approval && (
          <div className="approval-card">
            <div className="approval-card-header">
              <CircleAlert size={15} color="var(--accent-primary)" />
              {isPlanApproval
                ? "Plan approval required"
                : isBuildApproval
                  ? "Build & preview approval required"
                  : "Your approval is required"}
            </div>

            <div className="approval-card-message">{approval.message}</div>

            {hasPlanText && (
              <div className="approval-section">
                <div className="approval-section-head">
                  <div className="approval-section-label">
                    <span>Implementation Plan</span>
                    {isPlanModified && (
                      <span className="status-badge success">Edited</span>
                    )}
                  </div>

                  <div className="preview-device-group">
                    {isPlanModified && (
                      <button
                        type="button"
                        className="approval-mini-btn"
                        disabled={approvalLoading}
                        onClick={() => setEditedPlan(originalPlan)}
                        title="Reset to original planner output"
                      >
                        <RotateCcw size={11} />
                        Reset
                      </button>
                    )}

                    <button
                      type="button"
                      className={`approval-mini-btn ${isEditingPlan ? "active" : ""}`}
                      disabled={approvalLoading}
                      onClick={() => setIsEditingPlan((v) => !v)}
                    >
                      {isEditingPlan ? (
                        <>
                          <Check size={11} />
                          Done Editing
                        </>
                      ) : (
                        <>
                          <Pencil size={11} />
                          Edit Plan
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {isEditingPlan ? (
                  <div>
                    <textarea
                      aria-label="Edit implementation plan"
                      className={`approval-plan-textarea ${isEditedPlanEmpty ? "error" : ""}`}
                      value={editedPlan}
                      disabled={approvalLoading}
                      onChange={(e) => setEditedPlan(e.target.value)}
                      rows={9}
                    />
                    {isEditedPlanEmpty && (
                      <div className="approval-error-text">
                        Plan cannot be empty when approving.
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="approval-plan-view">{editedPlan}</div>
                )}
              </div>
            )}

            {Array.isArray(approval.data?.files_to_create) && (
              <div className="approval-section">
                <div className="approval-section-label" style={{ marginBottom: 5 }}>
                  Files to create
                </div>
                <div className="approval-chip-list">
                  {approval.data.files_to_create.map((file) => (
                    <span key={file} className="approval-file-tag">
                      {file}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {Array.isArray(approval.data?.files_to_modify) && (
              <div className="approval-section" style={{ marginBottom: 12 }}>
                <div className="approval-section-label" style={{ marginBottom: 5 }}>
                  Files to modify
                </div>
                <div className="approval-chip-list">
                  {approval.data.files_to_modify.map((file) => (
                    <span key={file} className="approval-file-tag">
                      {file}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {isPlanApproval && (
              <div className="approval-section">
                <input
                  type="text"
                  className="text-input"
                  value={approvalFeedback}
                  disabled={approvalLoading}
                  onChange={(e) => setApprovalFeedback(e.target.value)}
                  placeholder="Optional feedback, re-think guidance, or rejection reason..."
                />
              </div>
            )}

            <div className="approval-actions">
              <button
                type="button"
                className="btn-primary"
                disabled={approvalLoading || isEditedPlanEmpty}
                onClick={() =>
                  onApproval?.(
                    true,
                    approvalFeedback.trim() || undefined,
                    isPlanModified ? editedPlan.trim() : null
                  )
                }
              >
                {approvalLoading ? (
                  <Loader2 size={13} className="spin" />
                ) : (
                  <Check size={13} />
                )}
                {isPlanApproval
                  ? isPlanModified
                    ? "Save Plan & Build"
                    : "Approve & Build"
                  : "Approve & Preview"}
              </button>

              {isPlanApproval && (
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={approvalLoading}
                  onClick={() =>
                    onApproval?.(
                      false,
                      approvalFeedback.trim() || undefined,
                      isPlanModified ? editedPlan.trim() : null,
                      true
                    )
                  }
                  title="Ask the Planner to re-think your request and generate a better plan"
                >
                  <RefreshCw size={13} />
                  Re-think
                </button>
              )}

              <button
                type="button"
                className="btn-secondary"
                disabled={approvalLoading}
                onClick={() =>
                  onApproval?.(
                    false,
                    approvalFeedback.trim() || "User rejected this step.",
                    isPlanModified ? editedPlan.trim() : null
                  )
                }
              >
                <X size={13} />
                Reject
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="chat-composer">
        <div className="chat-composer-row">
          <input
            className="text-input"
            aria-label="Prompt AI Engineer"
            value={input}
            disabled={running || !!approval}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder={
              approval
                ? "Waiting for your approval..."
                : "Tell the AI what to build..."
            }
          />

          <button
            type="button"
            className="btn-primary chat-send-btn"
            aria-label="Send prompt"
            disabled={running || !!approval || !input.trim()}
            onClick={submit}
          >
            <ChevronRight size={17} />
          </button>
        </div>
      </div>
    </div>
  );
}