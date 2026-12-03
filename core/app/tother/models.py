"""Tother API inputs and persisted records."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SecretStr,
    StringConstraints,
    field_validator,
)

RunStatus = Literal[
    "planning", "draft", "running", "completed", "partial", "failed", "interrupted", "discarded"
]
TaskStatus = Literal[
    "queued",
    "sending",
    "working",
    "completed",
    "failed",
    "waiting",
    "unknown",
    "interrupted",
    "blocked",
    "skipped",
    "canceled",
]
PlanMode = Literal["review", "quick"]
ReviewStatus = Literal["pending", "accepted", "rejected"]
FileState = Literal["pending", "applying", "applied", "restoring", "restored"]


def now() -> str:
    return datetime.now(UTC).isoformat()


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AgentInput(Input):
    name: str = Field(min_length=1, max_length=80)
    card_url: str = Field(min_length=1, max_length=2048)
    bearer_token: SecretStr | None = None

    @field_validator("bearer_token")
    @classmethod
    def valid_token(cls, secret: SecretStr | None) -> SecretStr | None:
        if not secret:
            return None
        value = secret.get_secret_value()
        if not value or len(value) > 4096 or any(not 33 <= ord(char) <= 126 for char in value):
            raise ValueError("Enter a bearer token without whitespace.")
        return secret


class Agent(BaseModel):
    id: str
    name: str
    card_url: str
    rpc_url: str
    tenant: str | None = None
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    revision: int = 1
    requires_token: bool = False
    local_profile: str | None = None
    candidate_id: str | None = None


class AgentView(Agent):
    credential_ready: bool


class AgentCandidate(BaseModel):
    id: str
    name: str
    source: Literal["a2a", "acp", "unsupported"]
    origin: Literal["builtin", "custom"] | None = None
    card_url: str | None = None
    detail: str | None = None
    install_required: bool = False
    connected_id: str | None = None
    unavailable_reason: str | None = None


class CustomAdapter(BaseModel):
    id: str
    name: str
    runner: Literal["exe", "node"]
    executable: str
    arguments: list[str] = Field(default_factory=list)
    created_at: str


class CustomAdapterInput(Input):
    name: str = Field(min_length=1, max_length=80)
    runner: Literal["exe", "node"] = "exe"
    executable: str = Field(min_length=1, max_length=1024)
    arguments: list[Annotated[str, StringConstraints(strip_whitespace=False)]] = Field(
        default_factory=list, max_length=8
    )


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str | None = Field(default=None, min_length=1, max_length=512)
    reasoning_effort: str | None = Field(default=None, min_length=1, max_length=512)


class AgentSettingValue(BaseModel):
    value: str
    name: str
    description: str | None = None
    group: str | None = None


class AgentSetting(BaseModel):
    id: str
    current_value: str | None
    options: list[AgentSettingValue]


class AgentOptions(BaseModel):
    model: AgentSetting | None = None
    reasoning_effort: AgentSetting | None = None


class ConnectInput(Input):
    install_adapter: bool = False


class SessionInput(Input):
    title: str = Field(min_length=1, max_length=100)
    workspace_id: str = Field(default="personal", min_length=1, max_length=128)


class RunInput(Input):
    objective: str = Field(min_length=1, max_length=6000)
    agent_ids: list[str] = Field(min_length=1, max_length=6)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    reasoning_effort: str | None = Field(default=None, min_length=1, max_length=128)
    acceptance: str = Field(default="", max_length=2500)
    mode: PlanMode = "review"
    file_changes: bool = False
    reference_files: list[str] = Field(default_factory=list, max_length=12)
    agent_settings: dict[str, AgentSettings] = Field(default_factory=dict, max_length=6)


class DraftInput(Input):
    revision: int = Field(ge=1)
    mode: PlanMode
    objective: str = Field(min_length=1, max_length=6000)
    acceptance: str = Field(default="", max_length=2500)
    agent_ids: list[str] = Field(min_length=1, max_length=6)
    tasks: list["ProposedTask"] | None = Field(default=None, min_length=1, max_length=6)


class ApproveInput(Input):
    revision: int = Field(ge=1)
    agent_settings: dict[str, AgentSettings] | None = Field(default=None, max_length=6)


class TaskActionInput(Input):
    action: Literal["accept", "reject", "retry", "skip", "check", "cancel", "apply", "restore"]
    attempt: str = Field(min_length=1, max_length=128)
    agent_id: str | None = Field(default=None, min_length=1, max_length=64)


class ProposedTask(Input):
    agent_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    instruction: str = Field(min_length=1, max_length=3500)
    key: str = Field(default="", max_length=64, pattern=r"^[a-zA-Z0-9_-]*$")
    depends_on: list[str] = Field(default_factory=list, max_length=5)
    deliverable: Literal["text", "files"] = "text"
    reference_files: list[str] | None = Field(default=None, max_length=12)


class Plan(Input):
    tasks: list[ProposedTask] = Field(min_length=1, max_length=6)


class UpstreamVersion(BaseModel):
    task_id: str
    attempt: str


class DispatchContext(BaseModel):
    global_info: dict[str, JsonValue]
    subtask_info: dict[str, JsonValue]
    upstream: list[UpstreamVersion]


class WorkspaceInput(BaseModel):
    path: str
    sha256: str
    content: str


class FileChange(Input):
    path: str = Field(min_length=1, max_length=260)
    content: str | None = Field(max_length=128_000)

    # File content can contain significant leading and trailing whitespace.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class FileProposal(Input):
    kind: Literal["slothy.workspace-changes.v1"]
    summary: str = Field(default="", max_length=8000)
    changes: list[FileChange] = Field(min_length=1, max_length=12)


class ChangedFile(BaseModel):
    path: str
    action: Literal["added", "modified", "deleted"]
    before: str | None
    after: str | None


class FilePreview(ChangedFile):
    diff: str


class ChangePreview(BaseModel):
    state: FileState
    files: list[FilePreview]


class Task(ProposedTask):
    id: str
    agent_name: str
    agent_revision: int
    status: TaskStatus = "queued"
    started_at: str | None = None
    finished_at: str | None = None
    remote_task_id: str | None = None
    remote_context_id: str | None = None
    remote_state: str | None = None
    result: str | None = None
    error: str | None = None
    attempt_id: str | None = None
    dispatch: DispatchContext | None = None
    review: ReviewStatus = "pending"
    stale: bool = False
    files: list[ChangedFile] = Field(default_factory=list)
    agent_settings: AgentSettings | None = None
    resume_local: bool = False

    @property
    def attempt(self) -> str:
        return self.attempt_id or self.id


class Run(BaseModel):
    id: str
    session_id: str
    objective: str
    agent_ids: list[str]
    model: str | None = None
    reasoning_effort: str | None = None
    status: RunStatus = "planning"
    created_at: str = Field(default_factory=now)
    planned_at: str | None = None
    approved_at: str | None = None
    finished_at: str | None = None
    tasks: list[Task] = Field(default_factory=list)
    result: str | None = None
    error: str | None = None
    acceptance: str = ""
    mode: PlanMode = "review"
    revision: int = 1
    planning_error: str | None = None
    file_changes: bool = False
    reference_files: list[str] = Field(default_factory=list)
    agent_settings: dict[str, AgentSettings] = Field(default_factory=dict)
    approved_agent_revisions: dict[str, int] = Field(default_factory=dict)


class Session(BaseModel):
    id: str
    title: str
    workspace_id: str
    created_at: str
    status: RunStatus | None = None


class SessionDetail(Session):
    runs: list[Run]


class TotherError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
