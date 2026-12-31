import asyncio
from contextlib import asynccontextmanager
import json
import logging
import os
import sys
import time
from uuid import uuid4

# Ensure backend directory is in sys.path regardless of execution working directory
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from auth.security import (
    AuthenticatedUser,
    cleanup_expired_run_owners,
    get_current_user,
    register_run_owner,
    require_run_owner,
)
from github_import import fetch_github_repository
from github_oauth import (
    build_github_authorize_url,
    disconnect_github,
    get_github_connection_status,
    get_github_token,
    handle_github_callback,
    list_user_github_repos,
)
from rate_limit import enforce_agent_rate_limit
from config import (
    APPROVAL_TTL_SECONDS,
    FRONTEND_ORIGIN,
    LOG_LEVEL,
    SESSION_TTL_SECONDS,
)

from models import (
    AgentEvent,
    AgentRunRequest,
    AgentRunResponse,
    ApprovalResponse,
    FeedbackRequest,
    ProjectFile,
    ProjectSnapshot,
)

from observability.langsmith import (
    configure_langsmith,
    get_langsmith_status,
    log_feedback,
)

from langgraph_app.workflow.runner import (
    cleanup_expired_sessions,
    get_run_events_after,
    run_adk_workflow,
    get_session_memory,
)
from langgraph_app.agents.llm import format_gemini_error

from adk_app.workflow.approval import (
    cleanup_expired_approvals,
    get_approval,
    resolve_approval,
    approval_to_dict,
)


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format=(
        "%(asctime)s | "
        "%(levelname)s | "
        "%(name)s | "
        "%(message)s"
    ),
)

logger = logging.getLogger("agenticdev")

# Configure LangSmith observability on startup (safe no-op when unconfigured)
configure_langsmith()


# ============================================================
# FASTAPI LIFESPAN & PERIODIC MEMORY CLEANUP
# ============================================================

_MEMORY_SWEEP_INTERVAL_SECONDS = 300


async def _periodic_memory_cleanup():
    while True:
        await asyncio.sleep(_MEMORY_SWEEP_INTERVAL_SECONDS)
        try:
            cleanup_expired_sessions(ttl_seconds=SESSION_TTL_SECONDS)
            cleanup_expired_approvals(ttl_seconds=APPROVAL_TTL_SECONDS, force=True)
            cleanup_expired_run_owners(ttl_seconds=SESSION_TTL_SECONDS)
        except Exception:
            logger.exception("Periodic memory cleanup encountered an error.")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    cleanup_task = asyncio.create_task(_periodic_memory_cleanup())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="AgenticDev.ai",
    version="1.0.0",
    description=(
        "Production-style AI coding agent "
        "using LangChain + LangGraph with Gemini models"
    ),
    lifespan=_lifespan,
)

@app.get("/")
async def root():
    return {
        "status": "ok",
        "message": "AgenticDev API is running",
        "docs": "/docs"
    }




# ============================================================
# CORS
# ============================================================

ALLOWED_ORIGINS = [
    FRONTEND_ORIGIN,
    "https://www.agenticdev.live",
    "https://agenticdev.live",
    "https://vibe-web-ai.vercel.app",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:5175",
    "http://127.0.0.1:5175",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# REQUEST LOGGING
# ============================================================

@app.middleware("http")
async def request_logger(
    request: Request,
    call_next,
):
    start_time = time.perf_counter()

    logger.info(
        "REQUEST START | method=%s | path=%s",
        request.method,
        request.url.path,
    )

    try:
        response = await call_next(request)

        duration = (
            time.perf_counter()
            - start_time
        )

        logger.info(
            "REQUEST END | method=%s | "
            "path=%s | status=%s | "
            "duration=%.3fs",
            request.method,
            request.url.path,
            response.status_code,
            duration,
        )

        return response

    except Exception:
        duration = (
            time.perf_counter()
            - start_time
        )

        logger.exception(
            "REQUEST FAILED | method=%s | "
            "path=%s | duration=%.3fs",
            request.method,
            request.url.path,
            duration,
        )

        raise


# ============================================================
# GLOBAL ERROR HANDLER
# ============================================================

@app.exception_handler(HTTPException)
async def http_exception_handler(
    request: Request,
    exc: HTTPException,
):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail,
            "status_code": exc.status_code,
        },
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def global_exception_handler(
    request: Request,
    exc: Exception,
):
    logger.exception(
        "UNHANDLED EXCEPTION | method=%s | path=%s",
        request.method,
        request.url.path,
    )

    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "detail": str(exc),
            "status_code": 500,
        },
    )


# ============================================================
# HEALTH
# ============================================================

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "agenticdev-backend",
        "agent_framework": "langgraph",
        "model_provider": "gemini",
        "observability": get_langsmith_status(),
    }


# ============================================================
# AUTHENTICATION
# ============================================================

@app.get("/api/auth/me")
async def get_auth_me(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Return the verified Supabase user profile for the current JWT."""
    return {
        "id": current_user.id,
        "email": current_user.email,
        "role": current_user.role,
        "user_metadata": current_user.user_metadata,
    }


# ============================================================
# GITHUB OAUTH & REPOSITORY IMPORT
# ============================================================

@app.get("/api/github/oauth/url")
async def github_oauth_url(
    request: Request,
    return_to: str | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Return the GitHub OAuth authorize URL for connecting the user's account."""
    default_callback = str(request.url_for("github_oauth_callback"))
    try:
        authorize_url = build_github_authorize_url(
            current_user.id,
            return_to=return_to,
            default_callback_url=default_callback,
        )
        return {"url": authorize_url}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/github/oauth/callback", name="github_oauth_callback")
async def github_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    """Handle GitHub OAuth callback and redirect back to the frontend."""
    redirect_url = await handle_github_callback(code=code, state=state, error=error)
    return RedirectResponse(url=redirect_url, status_code=302)


@app.get("/api/github/status")
async def github_status(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Return whether the current user has connected their GitHub account."""
    return get_github_connection_status(current_user.id)


@app.get("/api/github/repos")
async def github_repos(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """List public & private repositories accessible to the connected GitHub account."""
    try:
        repos = await list_user_github_repos(current_user.id)
        return {"repos": repos}
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/github/disconnect")
async def github_disconnect(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Disconnect the current user's GitHub OAuth session."""
    disconnect_github(current_user.id)
    return {"connected": False}


class GitHubImportRequest(BaseModel):
    url: str = Field(min_length=1, description="GitHub repository URL")
    branch: str | None = Field(default=None, description="Optional branch or tag name")
    token: str | None = Field(
        default=None,
        description="Optional GitHub PAT for private repos (used once, never stored)",
    )


@app.post("/api/projects/import/github")
async def import_github_project(
    request: GitHubImportRequest,
    current_user: AuthenticatedUser = Depends(enforce_agent_rate_limit),
):
    """Import a public or private GitHub repository into the workspace."""
    token_to_use = request.token or get_github_token(current_user.id)
    try:
        return await fetch_github_repository(
            request.url,
            branch=request.branch,
            token=token_to_use,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ============================================================
# OBSERVABILITY (LANGSMITH)
# ============================================================

@app.get("/api/observability/status")
async def observability_status():
    """
    Returns safe, secret-redacted LangSmith observability configuration status.
    """
    return get_langsmith_status()


@app.post("/api/observability/feedback")
async def submit_observability_feedback(
    request: FeedbackRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """
    Logs debugging or evaluation feedback for a LangSmith trace.
    """
    require_run_owner(request.run_id, current_user)
    result = log_feedback(
        request.run_id,
        key=request.key,
        score=request.score,
        value=request.value,
        comment=request.comment,
    )
    return result


# ============================================================
# STREAMING AGENT ENDPOINT
# ============================================================

@app.post("/api/agent/run/stream")
async def run_agent_stream(
    request: AgentRunRequest,
    current_user: AuthenticatedUser = Depends(enforce_agent_rate_limit),
):
    run_id = f"run_{uuid4().hex[:12]}"
    register_run_owner(run_id, current_user.id)

    logger.info("=" * 70)

    logger.info(
        "LANGGRAPH RUN START | run_id=%s | user_id=%s",
        run_id,
        current_user.id,
    )

    logger.info(
        "PROMPT | %s",
        request.prompt,
    )

    if request.project:
        logger.info(
            "PROJECT | name=%s | framework=%s | files=%s",
            request.project.name,
            request.project.framework,
            len(request.project.files),
        )

    async def event_generator():

        # ----------------------------------------------------
        # RUN STARTED
        # ----------------------------------------------------

        yield (
            "event: run_started\n"
            f"data:{json.dumps({
                'run_id': run_id,
                'message': 'LangGraph workflow started',
            })}\n\n"
        )

        try:

            # ------------------------------------------------
            # LANGGRAPH WORKFLOW
            # ------------------------------------------------

            async for event in run_adk_workflow(
                prompt=request.prompt,
                session_id=run_id,
                project=request.project,
            ):

                payload = {
                    "run_id": run_id,
                    **event,
                }

                if event.get("type") == "run_completed" and "data" in event:
                    data = event.get("data") or {}
                    if "project" in data:
                        payload["project"] = data["project"]
                    if "ready_for_preview" in data:
                        payload["ready_for_preview"] = data["ready_for_preview"]
                    if "summary" in data:
                        payload["summary"] = data["summary"]

                event_type = (
                    "run_completed"
                    if event.get("type") == "run_completed"
                    else "agent_update"
                )

                yield (
                    f"event: {event_type}\n"
                    f"data: {json.dumps(payload)}\n\n"
                )

        except Exception as exc:

            logger.exception(
                "LANGGRAPH RUN FAILED | run_id=%s",
                run_id,
            )
            friendly_err = format_gemini_error(exc)

            yield (
                "event: error\n"
                f"data: {json.dumps({
                    'run_id': run_id,
                    'message': friendly_err,
                    'status': 'failed',
                    'type': 'error',
                })}\n\n"
            )

        logger.info(
            "LANGGRAPH RUN COMPLETE | run_id=%s",
            run_id,
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ============================================================
# NON-STREAMING AGENT ENDPOINT
# ============================================================

@app.post(
    "/api/agent/run",
    response_model=AgentRunResponse,
)
async def run_agent(
    request: AgentRunRequest,
    current_user: AuthenticatedUser = Depends(enforce_agent_rate_limit),
):

    run_id = f"run_{uuid4().hex[:12]}"
    register_run_owner(run_id, current_user.id)

    events: list[AgentEvent] = []
    final_project = None
    final_summary = "LangGraph workflow completed."
    ready_for_preview = False

    try:

        async for event in run_adk_workflow(
            prompt=request.prompt,
            session_id=run_id,
            project=request.project,
        ):

            if event.get("type") == "run_completed" and "data" in event:
                data = event.get("data") or {}
                if data.get("project"):
                    proj_dict = data["project"]
                    files_list = [
                        ProjectFile(path=f["path"], content=f["content"])
                        for f in proj_dict.get("files", [])
                        if isinstance(f, dict) and "path" in f and "content" in f
                    ]
                    final_project = ProjectSnapshot(
                        name=proj_dict.get("name", "generated-project"),
                        framework=proj_dict.get("framework", "vanilla"),
                        entrypoint=proj_dict.get("entrypoint", "index.html"),
                        files=files_list,
                    )
                ready_for_preview = bool(data.get("ready_for_preview", False))
                final_summary = data.get("summary", final_summary)

            events.append(
                AgentEvent(
                    agent=event.get(
                        "agent",
                        "system",
                    ),
                    message=event.get(
                        "message",
                        "",
                    ),
                    status=event.get(
                        "status",
                        "running",
                    ),
                    type=event.get(
                        "type",
                        "agent",
                    ),
                    path=event.get(
                        "path"
                    ),
                    data=event.get(
                        "data"
                    ),
                )
            )

        if final_project is None:
            final_project = (
                request.project
                or ProjectSnapshot(
                    name="generated-project",
                    framework="vanilla",
                    entrypoint="index.html",
                    files=[],
                )
            )

        return AgentRunResponse(
            run_id=run_id,
            summary=final_summary,
            project=final_project,
            events=events,
            ready_for_preview=ready_for_preview,
        )

    except Exception:

        logger.exception(
            "LANGGRAPH RUN FAILED | run_id=%s",
            run_id,
        )

        raise


# ============================================================
# GET APPROVAL STATUS
# ============================================================

@app.get(
    "/api/agent/{run_id}/approval"
)
async def get_agent_approval(
    run_id: str,
    approval_type: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    require_run_owner(run_id, current_user)

    approval = get_approval(
        run_id=run_id,
        approval_type=approval_type,
    )

    if approval is None:

        return JSONResponse(
            status_code=404,
            content={
                "error": (
                    "Approval request not found"
                ),
                "run_id": run_id,
                "approval_type": approval_type,
            },
        )

    return approval_to_dict(
        approval
    )


# ============================================================
# RESOLVE HUMAN APPROVAL
# ============================================================

@app.post(
    "/api/agent/{run_id}/approval"
)
async def submit_approval(
    run_id: str,
    request: ApprovalResponse,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    require_run_owner(run_id, current_user)

    logger.info(
        "APPROVAL REQUEST | run_id=%s | user_id=%s | "
        "type=%s | approved=%s",
        run_id,
        current_user.id,
        request.approval_type,
        request.approved,
    )

    # --------------------------------------------------------
    # Verify run ID
    # --------------------------------------------------------

    if request.run_id != run_id:

        raise HTTPException(
            status_code=400,
            detail=(
                "run_id in URL and request body "
                "do not match."
            ),
        )

    # --------------------------------------------------------
    # Find pending approval
    # --------------------------------------------------------

    approval = get_approval(
        run_id=run_id,
        approval_type=request.approval_type,
    )

    if approval is None:

        raise HTTPException(
            status_code=404,
            detail=(
                f"No pending approval found for "
                f"run_id={run_id}, "
                f"approval_type={request.approval_type}"
            ),
        )

    if (
        request.approved
        and request.edited_plan is not None
        and not request.edited_plan.strip()
    ):
        raise HTTPException(
            status_code=400,
            detail="edited_plan cannot be empty when approving.",
        )

    # --------------------------------------------------------
    # Resolve approval
    # --------------------------------------------------------

    resolve_approval(
        run_id=run_id,
        approval_type=request.approval_type,
        approved=request.approved,
        approved_by=request.approved_by,
        reason=request.reason,
        edited_plan=request.edited_plan,
        rethink=request.rethink,
    )

    logger.info(
        "APPROVAL RESOLVED | run_id=%s | "
        "type=%s | approved=%s | rethink=%s | plan_edited=%s",
        run_id,
        request.approval_type,
        request.approved,
        request.rethink,
        bool(request.edited_plan and request.edited_plan.strip()),
    )

    return {
        "success": True,
        "run_id": run_id,
        "approval_type": request.approval_type,
        "approved": request.approved,
        "rethink": request.rethink,
        "plan_edited": bool(request.edited_plan and request.edited_plan.strip()),
    }


# ============================================================
# SESSION MEMORY ENDPOINT
# ============================================================

@app.get("/api/agent/{run_id}/events")
async def replay_agent_events(
    run_id: str,
    after: int = 0,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Replay missed workflow events after sequence ID `after` (for reconnect/refresh)."""
    require_run_owner(run_id, current_user)
    events = get_run_events_after(run_id, after_id=after)
    pending_approval = get_approval(run_id, "plan_approval")
    approval_payload = (
        approval_to_dict(pending_approval)
        if pending_approval and pending_approval.status == "pending"
        else None
    )
    return {
        "run_id": run_id,
        "after": after,
        "events": events,
        "pending_approval": approval_payload,
    }


@app.get("/api/agent/session/{session_id}/memory")
async def get_session_memory_route(
    session_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """
    Returns the LangGraph session memory & event history.
    """
    require_run_owner(session_id, current_user)
    return await get_session_memory(session_id)