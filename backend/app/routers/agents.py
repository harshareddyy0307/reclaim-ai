"""Agent execution history and workflow summary endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_current_user, get_repo
from app.models.schemas import (
    AGENT_NAMES,
    AgentExecutionOut,
    AgentSummaryItem,
    AgentSummaryOut,
    PageOut,
    UserOut,
)
from app.security import redact_sensitive
from app.storage.base import Repository

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("/summary", response_model=AgentSummaryOut)
def get_agent_summary(
    workflowId: str = Query(default=""),
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> AgentSummaryOut:
    uid_scope = None if user.role == "admin" else user.id
    workflow_ids = repo.list_workflow_ids(org_id=user.orgId, user_id=uid_scope)
    rows = repo.summarize_executions(org_id=user.orgId, user_id=uid_scope, workflow_id=workflowId)

    agents_out: list[AgentSummaryItem] = []
    for name in AGENT_NAMES:
        agent_rows = [r for r in rows if r["agent"] == name]
        succ = sum(1 for r in agent_rows if r["status"] == "succeeded")
        fail = sum(1 for r in agent_rows if r["status"] == "failed")
        latest = agent_rows[0] if agent_rows else None
        agents_out.append(
            AgentSummaryItem(
                name=name,
                status=latest["status"] if latest else "waiting",
                task=redact_sensitive(latest["task"]) if latest else "",
                successful=succ,
                failed=fail,
            )
        )

    progress = None
    if workflowId:
        wf = repo.get_workflow(workflowId)
        if wf and wf.get("org_id", user.orgId) == user.orgId and (user.role == "admin" or wf["owner_user_id"] == user.id):
            progress = int(wf["progress"])
        elif rows:
            progress = int(round(sum(r["progress"] for r in rows) / len(rows)))

    return AgentSummaryOut(
        workflowIds=workflow_ids,
        agents=agents_out,
        progress=progress,
    )


@router.get("/executions", response_model=PageOut)
def list_executions(
    agent: str = Query(default=""),
    workflowId: str = Query(default=""),
    page: int = Query(default=1, ge=1, le=500),
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> PageOut:
    uid_scope = None if user.role == "admin" else user.id
    page_size = 12
    rows, total = repo.list_executions(
        org_id=user.orgId,
        user_id=uid_scope,
        agent=agent,
        workflow_id=workflowId,
        page=page,
        page_size=page_size,
    )
    items = [
        AgentExecutionOut(
            id=r["id"],
            agent=r["agent"],
            workflowId=r["workflow_id"],
            status=r["status"],
            task=redact_sensitive(r["task"]),
            startedAt=r["started_at"],
            durationMs=r.get("duration_ms"),
            retryStatus=r["retry_status"],
            progress=r["progress"],
        ).model_dump()
        for r in rows
    ]
    return PageOut(items=items, total=total, page=page, pageSize=page_size)
