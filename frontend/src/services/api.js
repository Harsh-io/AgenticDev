import { supabase } from "../lib/supabase";

const API_BASE = (
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  "http://localhost:8000"
).replace(/\/+$/, "");

let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = typeof handler === "function" ? handler : null;
}

async function getAuthHeaders(extraHeaders = {}) {
  const headers = { ...extraHeaders };

  if (supabase) {
    const { data } = await supabase.auth.getSession();
    const token = data?.session?.access_token;
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  return headers;
}

function handleUnauthorized(response) {
  if (response.status === 401 && unauthorizedHandler) {
    unauthorizedHandler("Your session has expired. Please sign in again.");
  }
}

export async function checkBackend() {
  const response = await fetch(`${API_BASE}/health`);

  if (!response.ok) {
    throw new Error("Backend is not available");
  }
}

export async function fetchCurrentUser() {
  const headers = await getAuthHeaders();
  const response = await fetch(`${API_BASE}/api/auth/me`, { headers });
  handleUnauthorized(response);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`Auth check failed: ${response.status} ${text}`);
  }
  return response.json();
}

export async function resolveApproval(
  runId,
  approvalType,
  approved,
  reason,
  editedPlan = null,
  rethink = false
) {
  const payload = {
    run_id: runId,
    approval_type: approvalType,
    approved,
    approved_by: "user",
    reason,
    rethink: Boolean(rethink),
  };

  if (typeof editedPlan === "string" && editedPlan.trim()) {
    payload.edited_plan = editedPlan;
  }

  const headers = await getAuthHeaders({
    "Content-Type": "application/json",
  });

  const response = await fetch(
    `${API_BASE}/api/agent/${runId}/approval`,
    {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    }
  );

  handleUnauthorized(response);

  if (!response.ok) {
    const text = await response.text();
    throw new Error(
      `Approval request failed: ${response.status} ${text}`
    );
  }
}

export async function streamAgent(
  request,
  onEvent,
  onComplete
) {
  const headers = await getAuthHeaders({
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  });

  const response = await fetch(
    `${API_BASE}/api/agent/run/stream`,
    {
      method: "POST",
      headers,
      body: JSON.stringify(request),
    }
  );

  handleUnauthorized(response);

  if (!response.ok) {
    const text = await response.text();
    throw new Error(
      `Agent request failed: ${response.status} ${text}`
    );
  }

  if (!response.body) {
    throw new Error("Backend returned no streaming body.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  let buffer = "";

  const handleMessage = (message) => {
    let eventName = "message";
    let data = "";

    for (const line of message.split("\n")) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      }

      if (line.startsWith("data:")) {
        data += line.slice(5).trim();
      }
    }

    if (!data) {
      return;
    }

    try {
      const parsed = JSON.parse(data);

      if (
        eventName === "agent_update" ||
        eventName === "error" ||
        parsed.agent ||
        parsed.type ||
        parsed.status === "failed"
      ) {
        onEvent(parsed);
      }

      if (
        eventName === "run_completed" ||
        (parsed.run_id && (parsed.project || parsed.data?.project))
      ) {
        onComplete(parsed);
      }
    } catch {
      console.warn("Could not parse SSE event:", data);
    }
  };

  while (true) {
    const { value, done } = await reader.read();

    if (done) {
      // Flush a final message that had no trailing blank line.
      buffer += decoder.decode();
      buffer = buffer.replace(/\r\n/g, "\n");

      if (buffer.trim()) {
        handleMessage(buffer);
      }

      break;
    }

    buffer += decoder.decode(value, {
      stream: true,
    });

    // SSE servers (e.g. sse-starlette) may use \r\n line endings.
    buffer = buffer.replace(/\r\n/g, "\n");

    const messages = buffer.split("\n\n");

    buffer = messages.pop() || "";

    for (const message of messages) {
      handleMessage(message);
    }
  }
}

export async function fetchSessionMemory(
  sessionId
) {
  try {
    const headers = await getAuthHeaders();
    const response = await fetch(
      `${API_BASE}/api/agent/session/${sessionId}/memory`,
      { headers }
    );
    handleUnauthorized(response);
    if (!response.ok) {
      return null;
    }
    return await response.json();
  } catch (err) {
    console.warn("Failed to fetch session memory:", err);
    return null;
  }
}
