"""Tother HTTP routes, independent of chat threads and connector APIs."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.routing import APIRoute

from .models import (
    AgentCandidate,
    AgentInput,
    AgentOptions,
    AgentSettings,
    AgentView,
    ApproveInput,
    ChangePreview,
    ConnectInput,
    CustomAdapterInput,
    DraftInput,
    Run,
    RunInput,
    Session,
    SessionDetail,
    SessionInput,
    Task,
    TaskActionInput,
    TotherError,
)
from .service import Tother


class TotherRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except TotherError as error:
                raise HTTPException(
                    error.status, detail={"code": error.code, "message": str(error)}
                ) from None

        return handle


router = APIRouter(prefix="/tother", tags=["tother"], route_class=TotherRoute)


def get_tother(request: Request) -> Tother:
    service = getattr(request.app.state, "tother", None)
    if service is None:
        raise TotherError(503, "TOTHER_UNAVAILABLE", "Tother storage is unavailable.")
    return service


Runtime = Annotated[Tother, Depends(get_tother)]


async def scoped_session(service: Tother, session_id: str) -> Session:
    session = await service.store.session_summary(session_id)
    await service.require_workspace(session.workspace_id)
    return session


@router.get("/agents")
async def list_agents(service: Runtime) -> list[AgentView]:
    return [service.view(agent) for agent in await service.store.agents()]


@router.post("/agents", status_code=201)
async def add_agent(form: AgentInput, service: Runtime) -> AgentView:
    return await service.upsert_agent(form)


@router.get("/agents/local")
async def discover_local_agents(service: Runtime) -> list[AgentCandidate]:
    return await service.local_candidates()


@router.post("/agents/local/{candidate_id}/connect")
async def connect_local_agent(candidate_id: str, form: ConnectInput, service: Runtime) -> AgentView:
    return await service.connect_local(candidate_id, form)


@router.post("/agents/custom", status_code=201)
async def add_custom_agent(form: CustomAdapterInput, service: Runtime) -> AgentCandidate:
    return await service.add_custom_agent(form)


@router.delete("/agents/custom/{candidate_id}", status_code=204)
async def delete_custom_agent(candidate_id: str, service: Runtime) -> Response:
    await service.delete_custom_agent(candidate_id)
    return Response(status_code=204)


@router.post("/agents/{agent_id}/options")
async def agent_options(agent_id: str, form: AgentSettings, service: Runtime) -> AgentOptions:
    return await service.agent_options(agent_id, form)


@router.put("/agents/{agent_id}")
async def update_agent(agent_id: str, form: AgentInput, service: Runtime) -> AgentView:
    return await service.upsert_agent(form, agent_id)


@router.delete("/agents/{agent_id}", status_code=204)
async def remove_agent(agent_id: str, service: Runtime) -> Response:
    await service.delete_agent(agent_id)
    return Response(status_code=204)


@router.get("/sessions")
async def list_sessions(
    service: Runtime,
    workspace_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> list[Session]:
    if workspace_id is not None:
        await service.require_workspace(workspace_id)
        return await service.store.sessions(workspace_id)
    sessions = await service.store.sessions()
    available = {
        workspace: await service.workspace_exists(workspace)
        for workspace in {session.workspace_id for session in sessions}
    }
    return [session for session in sessions if available[session.workspace_id]]


@router.post("/sessions", status_code=201)
async def create_session(form: SessionInput, service: Runtime) -> Session:
    async with service.workspace_lock:
        await service.require_workspace(form.workspace_id)
        return await service.store.create_session(form.title, form.workspace_id)


@router.get("/sessions/{session_id}")
async def read_session(session_id: str, service: Runtime) -> SessionDetail:
    return await service.store.session(await scoped_session(service, session_id))


@router.post("/sessions/{session_id}/runs", status_code=202)
async def publish(session_id: str, form: RunInput, service: Runtime) -> Run:
    async with service.workspace_lock:
        await scoped_session(service, session_id)
        return await service.publish(session_id, form)


@router.get("/sessions/{session_id}/runs/{run_id}")
async def read_run(session_id: str, run_id: str, service: Runtime) -> Run:
    await scoped_session(service, session_id)
    return await service.store.run(session_id, run_id)


@router.post("/sessions/{session_id}/runs/{run_id}/approve", status_code=202)
async def approve(
    session_id: str, run_id: str, service: Runtime, form: ApproveInput | None = None
) -> Run:
    async with service.workspace_lock:
        await scoped_session(service, session_id)
        return await service.approve(
            session_id,
            run_id,
            form.revision if form else None,
            agent_settings=form.agent_settings if form else None,
        )


@router.put("/sessions/{session_id}/runs/{run_id}/draft")
async def update_draft(session_id: str, run_id: str, form: DraftInput, service: Runtime) -> Run:
    async with service.workspace_lock:
        await scoped_session(service, session_id)
        return await service.update_draft(session_id, run_id, form)


@router.post("/sessions/{session_id}/runs/{run_id}/resume", status_code=202)
async def resume(session_id: str, run_id: str, service: Runtime) -> Run:
    async with service.workspace_lock:
        await scoped_session(service, session_id)
        return await service.resume(session_id, run_id)


@router.post("/sessions/{session_id}/runs/{run_id}/discard")
async def discard(session_id: str, run_id: str, service: Runtime) -> Run:
    async with service.workspace_lock:
        await scoped_session(service, session_id)
        return await service.discard(session_id, run_id)


@router.get("/sessions/{session_id}/runs/{run_id}/tasks/{task_id}/changes")
async def preview_changes(
    session_id: str, run_id: str, task_id: str, service: Runtime
) -> ChangePreview:
    await scoped_session(service, session_id)
    return await service.preview(session_id, run_id, task_id)


@router.get("/sessions/{session_id}/runs/{run_id}/tasks/{task_id}/attempts")
async def task_attempts(session_id: str, run_id: str, task_id: str, service: Runtime) -> list[Task]:
    await scoped_session(service, session_id)
    return await service.attempts(session_id, run_id, task_id)


@router.post("/sessions/{session_id}/runs/{run_id}/tasks/{task_id}/action")
async def task_action(
    session_id: str, run_id: str, task_id: str, form: TaskActionInput, service: Runtime
) -> Run:
    async with service.workspace_lock:
        await scoped_session(service, session_id)
        return await service.task_action(session_id, run_id, task_id, form)
