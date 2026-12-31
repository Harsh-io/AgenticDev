# AgenticDev

AgenticDev is a web-based AI coding agent that turns natural-language development requests into complete, previewable projects. It analyzes your prompt and optional project snapshot, drafts an implementation plan, pauses for human review (approve, edit, re-think, or reject), generates code, validates the output statically, reviews quality, and streams everything live to an interactive browser workspace.

---

## Table of Contents

- [Key Features](#key-features)
- [System Architecture](#system-architecture)
- [Agentic Workflow](#agentic-workflow)
- [Real-Time Request Flow](#real-time-request-flow)
- [Tech Stack](#tech-stack)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Project Structure](#project-structure)
- [Testing & Verification](#testing--verification)

---

## Key Features

- **Multi-Agent LangGraph Pipeline** — Dedicated **Planner**, **Coder**, **Validator**, and **Reviewer** agents coordinated via a stateful `StateGraph`.
- **Human-in-the-Loop Approval Gate** — Pause before coding begins to **approve**, **edit the plan**, **request a re-think with feedback**, or **reject** the run.
- **Off-Topic Guardrail** — The Planner detects non-coding/off-topic prompts and exits cleanly without generating unnecessary code.
- **Real-Time SSE Streaming & Replay** — FastAPI streams agent progress, approval prompts, generated files (incrementally via LangChain `astream()` or parallel file workers), validation results, and final summaries over SSE, with `GET /api/agent/{run_id}/events?after=N` replay on page refresh.
- **Dynamic Parallel Coder & LiteLLM Gateway** — Spawns 1 worker per planned file (`asyncio.gather()` + semaphore) routed through a unified LiteLLM gateway with **Smart Routing** (`gemini-3.5-flash-lite` for simple files, `gemini-3.8-flash` for logic), **Least-Busy Load Balancing**, and **In-Memory TTL Caching**.
- **Guardrails & Per-User Rate Limiting** — Blocks prompt injection and secret exfiltration before LLM calls, redacts output secrets, and enforces per-user sliding-window rate limits (`429` + `Retry-After`).
- **Supabase Auth, Persistent Storage & Durable State** — Email/password + Google OAuth, FastAPI JWKS JWT verification, normalized `project_files` + `run_history` tables with RLS, and optional durable runtime state (`workflow_runs`, `workflow_approvals`, `workflow_events`, `github_connections`).
- **Automated Fix Loop** — Bounded auto-fix retries (`validator` / `reviewer` → `coder`, max 2 retries) with full file contents passed to the Reviewer and static checks across `.py`, `.js`, `.ts`, `.tsx`, `.jsx`, `.json`, `.css`, `.html`, and `.yaml`.
- **Gemini Inference with Resilience** — Configured for `gemini-3.8-flash` by default with `gemini-3.5-flash-lite` fallback, configurable timeouts, and retries.
- **Interactive Browser IDE** — React + Vite frontend with Monaco Editor, file explorer, agent activity timeline, console/changes view, and downloadable ZIP exports.
- **In-Browser Execution** — Live project execution and preview powered by WebContainers (with fallback preview support).
- **Optional LangSmith Observability** — Built-in tracing, status endpoint, and feedback logging when configured.

---

## System Architecture

![AgenticDev System Architecture and Workflow](./docs/agenticdev-architecture.jpg)

The FastAPI server bridges the asynchronous LangGraph execution to the browser using an `asyncio.Queue`. Every state transition, approval prompt, and generated file is emitted immediately as an SSE event and recorded in lightweight session memory.

---

## Agentic Workflow

The workflow is defined in [graph.py](./backend/langgraph_app/workflow/graph.py) as a compiled LangGraph `StateGraph`:

![AgenticDev Agent Workflow Architecture](./docs/workflow.jpg)

### Step-by-Step Breakdown

1. **Planner (`planner_node`)**
   - Inspects the prompt and optional `ProjectSnapshot` (existing files, framework, entrypoint).
   - Filters out off-topic requests and routes them to `off_topic_node`.
   - Produces a structured implementation plan. If re-thinking, incorporates the previous plan, optional edits, and user feedback.
2. **Plan Approval (`plan_approval_node`)**
   - Extracts planned files to create/modify and emits an `approval_required` SSE event.
   - Waits asynchronously (`asyncio.Event`, bounded by `approval_timeout_seconds`, default `300s`) for one of three human decisions:
     - **Approve** (optionally with an `edited_plan`): forwards the final plan to the **Coder**.
     - **Re-think**: loops back to the **Planner** with feedback and increments the plan attempt counter.
     - **Reject** (or error/timeout): halts cleanly via `rejected_node` without generating files.
3. **Coder (`coder_node`)**
   - Streams the implementation incrementally via LangChain `astream()` and `IncrementalFileExtractor`, emitting `file_created` SSE events as soon as each file finishes generating (deduplicated against the final `parse_coding_result()` pass).
   - Supports **automated fix passes** when triggered by the Validator or Reviewer.
   - If the output is unparseable or an error occurs, generates a minimal fallback project so the run finishes explicitly.
4. **Validator (`validator_node`)**
   - Runs static checks (no LLM) on `.py`, `.js`/`.mjs`/`.cjs`, `.ts`/`.tsx`/`.jsx` (balanced delimiters + `tsc`/`eslint` when available), `.json`, `.css`, `.html`, and `.yml`/`.yaml`, plus path safety checks.
   - If status is `FAILED` with errors and retries remain (max `2` auto-fix attempts), loops back to the **Coder** with exact error feedback.
   - Enforces strict status reporting:

   | Status | `passed` | Meaning |
   | --- | --- | --- |
   | `PASSED` | `true` | All static checks succeeded |
   | `FAILED` | `false` | Validation detected errors in the generated files |
   | `SKIPPED` | `false` | Validation could not be executed |
   | `ERROR` | `false` | Unexpected validator exception or invalid payload |

5. **Reviewer (`reviewer_node`)**
   - Evaluates **full generated file contents** against the original prompt, approved plan, and validation results.
   - If `approved: false` with non-empty `issues` and retries remain (max `2` auto-fix attempts), loops back to the **Coder** with review feedback; otherwise produces the final summary.
6. **Completion (`end_node`)**
   - Emits `run_completed` with `ready_for_preview: true`, the generated project files, validation payload, and review summary.

---

## Real-Time Request Flow

```mermaid
sequenceDiagram
    actor User
    participant FE as React Frontend
    participant API as FastAPI (SSE)
    participant LG as LangGraph Workflow

    User->>FE: Enter coding prompt
    FE->>API: POST /api/agent/run/stream
    API->>LG: Start graph in background task
    LG-->>API: agent_started / status (Planner)
    API-->>FE: SSE events (live activity)
    LG-->>API: approval_required (plan + planned files)
    API-->>FE: SSE approval prompt
    Note over LG: Graph pauses on asyncio.Event
    User->>FE: Approve / Edit / Re-think / Reject
    FE->>API: POST /api/agent/{run_id}/approval
    API->>LG: Resolve pending approval event
    LG-->>API: file_created (Coder), validation, review
    API-->>FE: SSE events (files appear in editor)
    LG-->>API: run_completed (ready_for_preview: true)
    API-->>FE: Final project snapshot
    FE->>User: Live WebContainer preview & ZIP download
```

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Backend** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2, PyYAML |
| **Agent Orchestration** | LangChain, LangGraph, `langchain-google-genai` (Gemini) |
| **Observability** | LangSmith (optional tracing & feedback) |
| **Frontend** | React 18, Vite 6, JavaScript (ES Modules), Lucide React |
| **IDE & Runtime** | Monaco Editor (`@monaco-editor/react`), WebContainers (`@webcontainer/api`), JSZip |
| **Tooling** | `uv`, pytest, Ruff |

---

## Quick Start

### Prerequisites

- **Python 3.12+** (with [`uv`](https://docs.astral.sh/uv/) recommended)
- **Node.js 18+** and `npm`
- A **Gemini API key** (`GEMINI_API_KEY`)

### 1. Start the Backend
use an activated virtual environment:

```powershell
& .\backend\.venv\Scripts\Activate.ps1
uvicorn main:app --app-dir backend --reload --port 8000
```
### 3. Start the Frontend

```powershell
cd frontend
npm run dev
```

Open the URL printed by Vite (default: `http://localhost:5173`).


### 4. Production Build

```powershell
cd frontend
npm run build
npm run preview
```

---

## Configuration

Application defaults live in [config.yaml](./config.yaml) and can be overridden with environment variables. Never commit API keys or secrets.

| Section | Key | Default | Description |
| --- | --- | --- | --- |
| `model` | `provider` | `gemini` | LLM inference provider |
| `model` | `name` | `gemini-3.8-flash` | Primary model used by agents |
| `model` | `fallback_name` | `gemini-3.5-flash-lite` | Fallback model for resilience |
| `model` | `timeout_seconds` | `60` | Request timeout per LLM call |
| `model` | `max_retries` | `3` | Retry attempts on transient failures |
| `workflow` | `framework` | `langgraph` | Agent orchestration framework |
| `workflow` | `require_plan_approval` | `true` | Pause after planning for human review |
| `workflow` | `require_build_approval` | `false` | Optional build approval flag |
| `workflow` | `approval_timeout_seconds` | `300` | Max wait time for human approval (env: `APPROVAL_TIMEOUT_SECONDS`) |
| `memory` *(env)* | `APPROVAL_TTL_SECONDS` / `SESSION_TTL_SECONDS` | `900` / `1800` | TTL for evicting resolved approvals, finished sessions, and run ownership entries |
| `rate_limit` *(env)* | `AGENT_RATE_LIMIT_MAX_REQUESTS` / `WINDOW_SECONDS` | `10` / `60` | Per-user sliding-window rate limit for AI runs and GitHub imports |
| `durable` *(env)* | `SUPABASE_SERVICE_ROLE_KEY` | *(unset)* | Optional backend-only key enabling durable DB state & SSE event replay |
| `observability` | `provider` | `langsmith` | Tracing provider |
| `observability` | `enabled` | `true` | Enabled automatically only if an API key is present |
| `observability` | `project` | `agenticdev` | LangSmith project name |
| `frontend` | `origin` | `http://localhost:5173` | Allowed frontend origin for CORS |

> Legacy `LANGCHAIN_TRACING_V2`, `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT`, and `LANGCHAIN_ENDPOINT` variables are also supported automatically. When no LangSmith API key is set, tracing is safely disabled.

---

## API Reference

Default base URL: `http://localhost:8000`

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Root status check and link to `/docs` |
| `GET` | `/health` | Backend health, framework, model provider, and observability status |
| `GET` | `/api/auth/me` | Return verified Supabase user profile for the current JWT |
| `POST` | `/api/agent/run` | Run the full workflow and return a non-streaming response |
| `POST` | `/api/agent/run/stream` | Run the workflow and stream SSE events in real time |
| `GET` | `/api/agent/{run_id}/events` | Replay missed SSE events (`?after=N`) and pending approval state |
| `GET` | `/api/agent/{run_id}/approval` | Retrieve a pending approval request |
| `POST` | `/api/agent/{run_id}/approval` | Approve, edit & approve, re-think, or reject a plan |
| `GET` | `/api/agent/session/{session_id}/memory` | Retrieve recent session event history (last 15 events) |
| `POST` | `/api/projects/import/github` | Import a public or private GitHub repository into the workspace |
| `GET` | `/api/observability/status` | Check redacted LangSmith configuration status |
| `POST` | `/api/observability/feedback` | Submit evaluation or debugging feedback for a LangSmith run |

### Example: Start a Workflow Run

`POST /api/agent/run/stream`

```json
{
  "prompt": "Create a modern task dashboard with filters and dark mode",
  "project": {
    "name": "my-project",
    "framework": "react",
    "entrypoint": "src/main.jsx",
    "files": []
  }
}
```

### Example: Submit a Plan Decision

`POST /api/agent/{run_id}/approval`

```json
{
  "run_id": "run_123456",
  "approval_type": "plan_approval",
  "approved": true,
  "rethink": false,
  "edited_plan": null,
  "reason": null
}
```

- Set `"rethink": true` (and optional `"reason"`) to send the plan back to the **Planner** for revision.
- Provide `"edited_plan"` with `"approved": true` to customize the plan before the **Coder** runs.
- Set `"approved": false` and `"rethink": false` to stop the workflow.

---

## Project Structure

```text
AgenticDev/
├── backend/
│   ├── main.py                      # FastAPI app, middleware, CORS, REST & SSE routes
│   ├── config.py                    # YAML + environment variable loader
│   ├── models.py                    # Pydantic request/response/event schemas
│   ├── rate_limit.py                # Per-user sliding-window rate limiter
│   ├── runtime_state.py             # Optional Supabase durable state & event replay
│   ├── Dockerfile                   # Python 3.12 + Node.js 20 + tsc + eslint image
│   ├── langgraph_app/
│   │   ├── agents/
│   │   │   ├── planner.py           # Context analysis, off-topic filter & planning
│   │   │   ├── coder.py             # Parallel & streaming code generation
│   │   │   ├── validator.py         # Static validation (.py/.js/.ts/.tsx/.jsx)
│   │   │   ├── reviewer.py          # Full-file quality review & summary
│   │   │   ├── gateway.py           # LiteLLM unified gateway, routing, LB & cache
│   │   │   ├── guardrails.py        # Prompt-injection blocking & secret redaction
│   │   │   └── llm.py               # Gemini client setup, streaming & retries
│   │   └── workflow/
│   │       ├── graph.py             # LangGraph StateGraph nodes & conditional edges
│   │       ├── runner.py            # Async SSE event bridge & session memory
│   │       ├── session_memory.py    # Session state helpers
│   │       └── task_context.py      # Task context utilities
│   ├── adk_app/workflow/
│   │   ├── approval.py              # Async human approval primitives
│   │   └── file_events.py           # Structured coding output parser
│   └── observability/
│       ├── langsmith.py             # LangSmith tracing & feedback integration
│       └── evaluation.py            # Evaluation helpers
├── frontend/
│   └── src/
│       ├── components/              # Chat, Agent panel, Editor, Explorer, Preview UI
│       ├── runtime/                 # WebContainer execution & preview fallback
│       └── services/                # REST, SSE, Supabase storage & project import
├── supabase/migrations/             # PostgreSQL schema migrations (project_files, runtime_state)
├── docs/
│   ├── agenticdev-architecture.jpg  # System architecture & stack infographic
│   └── workflow.jpg                 # Detailed LangGraph agent workflow diagram
├── tests/                           # Backend unit & workflow tests
├── config.yaml                      # Default model, workflow & observability config
├── pyproject.toml                   # Python metadata, dependencies & uv config
└── requirements.txt                 # Pip-compatible dependency list
```

---

## Testing & Verification

Run the backend test suite:

```powershell
uv run pytest
```

Lint backend code with Ruff:

```powershell
uv run ruff check backend tests
```

Verify the frontend production build:

```powershell
cd frontend
npm run build
```
