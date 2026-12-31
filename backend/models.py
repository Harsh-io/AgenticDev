from pydantic import BaseModel, Field


# ============================================================
# PROJECT
# ============================================================


class ProjectFile(BaseModel):
    path: str
    content: str


class ProjectSnapshot(BaseModel):
    name: str = "workspace"

    framework: str = "unknown"

    entrypoint: str | None = None

    files: list[ProjectFile] = Field(
        default_factory=list
    )


# ============================================================
# AGENT REQUEST
# ============================================================


class AgentRunRequest(BaseModel):

    prompt: str = Field(
        min_length=1,
        description=(
            "Natural-language coding request"
        ),
    )

    project: ProjectSnapshot | None = None


# ============================================================
# CODER
# ============================================================


class GeneratedFile(BaseModel):

    path: str

    content: str


class CodingResult(BaseModel):

    summary: str

    files: list[GeneratedFile] = Field(
        default_factory=list
    )


# ============================================================
# VALIDATOR
# ============================================================


class ValidationResult(BaseModel):

    passed: bool = False

    status: str = "ERROR"

    reason: str | None = None

    validated_files: list[str] = Field(
        default_factory=list
    )

    command: str | None = None

    output: str = ""

    stdout: str = ""

    stderr: str = ""

    errors: list[str] = Field(
        default_factory=list
    )

    warnings: list[str] = Field(
        default_factory=list
    )

    exit_code: int | None = None

    duration_ms: float | None = None


# ============================================================
# REVIEWER
# ============================================================


class ReviewResult(BaseModel):

    approved: bool

    summary: str

    issues: list[str] = Field(
        default_factory=list
    )

    suggestions: list[str] = Field(
        default_factory=list
    )


# ============================================================
# HUMAN APPROVAL
# ============================================================


class ApprovalRequest(BaseModel):

    run_id: str

    approval_type: str

    message: str

    status: str = "pending"

    created_at: str | None = None

    resolved_at: str | None = None

    approved_by: str | None = None

    reason: str | None = None

    edited_plan: str | None = None


class ApprovalResponse(BaseModel):

    run_id: str

    approval_type: str

    approved: bool

    approved_by: str = "user"

    reason: str | None = None

    edited_plan: str | None = None

    rethink: bool = False


# ============================================================
# AGENT EVENTS
# ============================================================


class AgentEvent(BaseModel):

    id: str | None = None

    agent: str

    message: str

    status: str = "running"

    type: str = "agent"

    path: str | None = None

    data: dict | None = None


# ============================================================
# AGENT RUN RESPONSE
# ============================================================


class AgentRunResponse(BaseModel):

    run_id: str

    summary: str

    project: ProjectSnapshot

    events: list[AgentEvent] = Field(
        default_factory=list
    )

    validation: ValidationResult | None = None

    review: ReviewResult | None = None

    ready_for_preview: bool = False


# ============================================================
# API RUNTIME SCHEMAS
# ============================================================


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "agenticdev-backend"
    agent_framework: str = "langgraph"
    model_provider: str = "gemini"
    observability: dict | None = None


class FeedbackRequest(BaseModel):
    run_id: str = Field(min_length=1, description="LangSmith run/trace ID")
    key: str = Field(min_length=1, description="Feedback metric key (e.g. user_rating, plan_quality)")
    score: float | int | bool | None = None
    value: str | int | float | bool | None = None
    comment: str | None = None


class SessionMemoryEvent(BaseModel):
    author: str
    summary: str
    timestamp: str


class SessionMemoryResponse(BaseModel):
    session_id: str
    status: str
    events: list[SessionMemoryEvent] = Field(default_factory=list)
    events_count: int = 0
    state: dict = Field(default_factory=dict)
