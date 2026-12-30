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
    <div
      className="subpanel"
      style={{
        height: "100%",
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
      }}
    >
      <div className="panel-header">
        <div className="panel-header-left">
          <span className="panel-title">
            <MessageSquare size={14} />
            AI Engineer
          </span>
        </div>

        <button
          className="icon-button"
          onClick={onClearChat}
          title="Clear chat"
          type="button"
        >
          Clear
        </button>
      </div>

      <div
        style={{
          flex: 1,
          minHeight: 0,
          overflowY: "auto",
          padding: 14,
        }}
      >
        {messages.map((message) => (
          <div
            key={message.id}
            style={{
              marginBottom: 14,
              display: "flex",
              flexDirection: "column",
              alignItems:
                message.sender === "user"
                  ? "flex-end"
                  : "flex-start",
            }}
          >
            <div
              style={{
                maxWidth: "90%",
                padding: "10px 12px",
                borderRadius: 12,
                background:
                  message.sender === "user"
                    ? "var(--purple-color)"
                    : "var(--panel-bg)",
                border:
                  message.sender === "assistant"
                    ? "1px solid var(--border-color)"
                    : "none",
                whiteSpace: "pre-wrap",
                fontSize: 13,
                lineHeight: 1.5,
              }}
            >
              {message.content}
            </div>

            {message.modifiedFiles &&
              message.modifiedFiles.length > 0 && (
                <div
                  style={{
                    marginTop: 6,
                    display: "flex",
                    flexWrap: "wrap",
                    gap: 5,
                    maxWidth: "90%",
                  }}
                >
                  {message.modifiedFiles.map((file) => (
                    <button
                      key={file}
                      type="button"
                      onClick={() => onSelectFile?.(file)}
                      style={{
                        fontSize: 10,
                        padding: "3px 7px",
                        borderRadius: 5,
                        cursor: "pointer",
                        background:
                          "var(--surface-color)",
                        border:
                          "1px solid var(--border-color)",
                        color:
                          "var(--text-secondary)",
                      }}
                    >
                      {file}
                    </button>
                  ))}
                </div>
              )}
          </div>
        ))}

        {running && !approval && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              fontSize: 12,
              color: "var(--text-secondary)",
              padding: "8px 4px",
            }}
          >
            <Loader2
              size={14}
              className="spin"
            />
            AI is analyzing and coding...
          </div>
        )}

        {approval && (
          <div
            style={{
              marginTop: 12,
              border: "1px solid var(--purple-color)",
              borderRadius: 12,
              padding: 14,
              background:
                "color-mix(in srgb, var(--purple-color) 8%, var(--panel-bg))",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontWeight: 700,
                fontSize: 13,
                marginBottom: 8,
              }}
            >
              <CircleAlert
                size={16}
                color="var(--purple-color)"
              />

              {isPlanApproval
                ? "Plan approval required"
                : isBuildApproval
                  ? "Build & preview approval required"
                  : "Your approval is required"}
            </div>

            <div
              style={{
                fontSize: 12,
                lineHeight: 1.5,
                color: "var(--text-secondary)",
                marginBottom: 12,
                whiteSpace: "pre-wrap",
              }}
            >
              {approval.message}
            </div>

            {hasPlanText && (
              <div style={{ marginBottom: 10 }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    marginBottom: 6,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      fontSize: 11,
                      fontWeight: 700,
                      color: "var(--text-secondary)",
                    }}
                  >
                    <span>Implementation Plan</span>
                    {isPlanModified && (
                      <span
                        style={{
                          fontSize: 10,
                          padding: "1px 6px",
                          borderRadius: 999,
                          background:
                            "color-mix(in srgb, var(--purple-color) 20%, transparent)",
                          color: "var(--purple-color)",
                          fontWeight: 600,
                        }}
                      >
                        Edited
                      </span>
                    )}
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    {isPlanModified && (
                      <button
                        type="button"
                        disabled={approvalLoading}
                        onClick={() => setEditedPlan(originalPlan)}
                        title="Reset to original planner output"
                        style={{
                          fontSize: 10,
                          padding: "3px 7px",
                          borderRadius: 6,
                          cursor: approvalLoading ? "default" : "pointer",
                          background: "var(--surface-color)",
                          border: "1px solid var(--border-color)",
                          color: "var(--text-secondary)",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 4,
                        }}
                      >
                        <RotateCcw size={11} />
                        Reset
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={approvalLoading}
                      onClick={() => setIsEditingPlan((v) => !v)}
                      style={{
                        fontSize: 10,
                        padding: "3px 8px",
                        borderRadius: 6,
                        cursor: approvalLoading ? "default" : "pointer",
                        background: isEditingPlan
                          ? "var(--purple-color)"
                          : "var(--surface-color)",
                        border: isEditingPlan
                          ? "1px solid var(--purple-color)"
                          : "1px solid var(--border-color)",
                        color: isEditingPlan ? "#fff" : "var(--text-primary)",
                        fontWeight: 600,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 4,
                      }}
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
                      value={editedPlan}
                      disabled={approvalLoading}
                      onChange={(e) => setEditedPlan(e.target.value)}
                      rows={9}
                      style={{
                        width: "100%",
                        boxSizing: "border-box",
                        fontSize: 11,
                        lineHeight: 1.5,
                        padding: "8px 10px",
                        borderRadius: 6,
                        background: "var(--surface-color)",
                        border: isEditedPlanEmpty
                          ? "1px solid var(--error-color, #ef4444)"
                          : "1px solid var(--purple-color)",
                        color: "var(--text-primary)",
                        fontFamily: "inherit",
                        resize: "vertical",
                        outline: "none",
                      }}
                    />
                    {isEditedPlanEmpty && (
                      <div
                        style={{
                          marginTop: 4,
                          fontSize: 10,
                          color: "var(--error-color, #ef4444)",
                        }}
                      >
                        Plan cannot be empty when approving.
                      </div>
                    )}
                  </div>
                ) : (
                  <div
                    style={{
                      fontSize: 11,
                      lineHeight: 1.5,
                      padding: "8px 10px",
                      borderRadius: 6,
                      background: "var(--surface-color)",
                      border: "1px solid var(--border-color)",
                      maxHeight: 160,
                      overflowY: "auto",
                      whiteSpace: "pre-wrap",
                      color: "var(--text-primary)",
                    }}
                  >
                    {editedPlan}
                  </div>
                )}
              </div>
            )}


            {Array.isArray(
              approval.data?.files_to_create
            ) && (
              <div style={{ marginBottom: 10 }}>
                <div
                  style={{
                    fontSize: 11,
                    fontWeight: 700,
                    marginBottom: 5,
                  }}
                >
                  Files to create
                </div>

                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    gap: 5,
                  }}
                >
                  {(
                    approval.data
                      ?.files_to_create
                  ).map((file) => (
                    <span
                      key={file}
                      style={{
                        fontSize: 10,
                        padding: "3px 7px",
                        borderRadius: 5,
                        background:
                          "var(--surface-color)",
                        border:
                          "1px solid var(--border-color)",
                      }}
                    >
                      {file}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {Array.isArray(
              approval.data?.files_to_modify
            ) && (
              <div style={{ marginBottom: 12 }}>
                <div
                  style={{
                    fontSize: 11,
                    fontWeight: 700,
                    marginBottom: 5,
                  }}
                >
                  Files to modify
                </div>

                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    gap: 5,
                  }}
                >
                  {(
                    approval.data
                      ?.files_to_modify
                  ).map((file) => (
                    <span
                      key={file}
                      style={{
                        fontSize: 10,
                        padding: "3px 7px",
                        borderRadius: 5,
                        background:
                          "var(--surface-color)",
                        border:
                          "1px solid var(--border-color)",
                      }}
                    >
                      {file}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {isPlanApproval && (
              <div style={{ marginBottom: 10 }}>
                <input
                  type="text"
                  value={approvalFeedback}
                  disabled={approvalLoading}
                  onChange={(e) => setApprovalFeedback(e.target.value)}
                  placeholder="Optional feedback, re-think guidance, or rejection reason..."
                  style={{
                    width: "100%",
                    boxSizing: "border-box",
                    fontSize: 11,
                    padding: "6px 9px",
                    borderRadius: 6,
                    background: "var(--surface-color)",
                    border: "1px solid var(--border-color)",
                    color: "var(--text-primary)",
                    outline: "none",
                  }}
                />
              </div>
            )}

            <div
              style={{
                display: "flex",
                gap: 8,
              }}
            >
              <button
                type="button"
                disabled={approvalLoading || isEditedPlanEmpty}
                onClick={() =>
                  onApproval?.(
                    true,
                    approvalFeedback.trim() || undefined,
                    isPlanModified ? editedPlan.trim() : null
                  )
                }
                style={{
                  flex: 1,
                  border: "none",
                  borderRadius: 8,
                  padding: "9px 10px",
                  cursor:
                    approvalLoading || isEditedPlanEmpty
                      ? "default"
                      : "pointer",
                  background:
                    "var(--purple-color)",
                  color: "#fff",
                  fontWeight: 700,
                  fontSize: 12,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 6,
                  opacity:
                    approvalLoading || isEditedPlanEmpty
                      ? 0.6
                      : 1,
                }}
              >
                {approvalLoading ? (
                  <Loader2
                    size={13}
                    className="spin"
                  />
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
                  style={{
                    padding: "9px 11px",
                    borderRadius: 8,
                    cursor: approvalLoading ? "default" : "pointer",
                    background: "var(--surface-color)",
                    border: "1px solid var(--purple-color)",
                    color: "var(--purple-color)",
                    fontWeight: 600,
                    fontSize: 12,
                    display: "flex",
                    alignItems: "center",
                    gap: 5,
                    opacity: approvalLoading ? 0.6 : 1,
                  }}
                >
                  <RefreshCw size={13} />
                  Re-think Plan
                </button>
              )}

              <button
                type="button"
                disabled={approvalLoading}
                onClick={() =>
                  onApproval?.(
                    false,
                    approvalFeedback.trim() || "User rejected this step.",
                    isPlanModified ? editedPlan.trim() : null
                  )
                }
                style={{
                  padding: "9px 12px",
                  borderRadius: 8,
                  cursor: approvalLoading
                    ? "default"
                    : "pointer",
                  background:
                    "var(--surface-color)",
                  border:
                    "1px solid var(--border-color)",
                  color:
                    "var(--text-secondary)",
                  fontWeight: 600,
                  fontSize: 12,
                  display: "flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                <X size={13} />
                Reject
              </button>
            </div>
          </div>
        )}
      </div>

      <div
        style={{
          borderTop:
            "1px solid var(--border-color)",
          padding: 10,
        }}
      >
        <div
          style={{
            display: "flex",
            gap: 8,
          }}
        >
          <input
            value={input}
            disabled={running || !!approval}
            onChange={(e) =>
              setInput(e.target.value)
            }
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey
              ) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder={
              approval
                ? "Waiting for your approval..."
                : "Tell the AI what to build..."
            }
            style={{
              flex: 1,
              minWidth: 0,
              border:
                "1px solid var(--border-color)",
              borderRadius: 8,
              padding: "9px 10px",
              background:
                "var(--surface-color)",
              color: "var(--text-primary)",
              outline: "none",
              fontSize: 12,
            }}
          />

          <button
            type="button"
            disabled={
              running ||
              !!approval ||
              !input.trim()
            }
            onClick={submit}
            style={{
              width: 38,
              border: "none",
              borderRadius: 8,
              background:
                "var(--purple-color)",
              color: "#fff",
              cursor: "pointer",
              opacity:
                running ||
                !!approval ||
                !input.trim()
                  ? 0.5
                  : 1,
            }}
          >
            <ChevronRight size={17} />
          </button>
        </div>
      </div>
    </div>
  );
}