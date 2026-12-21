from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from auth import get_current_user
from db import get_session
from models import (
    Status, User, UserRole, Workspace, WorkspaceMembers, WorkspaceRole,
    WorkspaceRoleStatus,
)
from schema import AddMember, CreateWorkspace, JWTPayload, UpdateWorkspace

router = APIRouter(prefix="/workspace", tags=["workspace"])


def _workspace_member(session: Session, workspace: Workspace, user_id: UUID):
    return session.exec(select(WorkspaceMembers).where(
        WorkspaceMembers.workspace_id == workspace.id,
        WorkspaceMembers.user_id == user_id,
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
    )).first()


def _editable_workspace(session: Session, workspace_id: UUID, payload: JWTPayload):
    workspace = session.get(Workspace, workspace_id)
    if not workspace or workspace.deleted_at or str(workspace.tenant_id) != payload.tenant_id:
        raise HTTPException(404, "Workspace not found.")
    if payload.role != UserRole.COORDINATOR or str(workspace.coordinator_id) != payload.id:
        raise HTTPException(403, "Only this workspace's coordinator can manage it.")
    return workspace


def _validate_members(session: Session, tenant_id: UUID, members):
    checked = []
    seen = set()
    for item in members:
        if item.user_id in seen:
            raise HTTPException(422, "A member can only be listed once.")
        seen.add(item.user_id)
        user = session.get(User, item.user_id)
        if not user or user.status != Status.ACTIVE or user.tenant_id != tenant_id:
            raise HTTPException(404, "An active company member was not found.")
        if user.role == UserRole.ADMIN or item.role == WorkspaceRole.COORDINATOR:
            raise HTTPException(403, "Only company coordinators can assign workspace coordinator access.")
        checked.append((user, item.role))
    return checked


def _workspace_data(session: Session, workspace: Workspace, membership: WorkspaceMembers | None = None):
    coordinator = session.get(User, workspace.coordinator_id)
    members = session.exec(select(WorkspaceMembers).where(
        WorkspaceMembers.workspace_id == workspace.id,
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
    )).all()
    return {
        "id": str(workspace.id),
        "name": workspace.workspace_name,
        "description": workspace.description,
        "coordinatorId": str(workspace.coordinator_id),
        "coordinatorName": coordinator.name if coordinator else "",
        "myRole": membership.role.value if membership else None,
        "members": [
            {"userId": str(m.user_id), "name": (session.get(User, m.user_id).name),
             "email": session.get(User, m.user_id).email, "role": m.role.value}
            for m in members if session.get(User, m.user_id)
        ],
    }


@router.get("/eligible-members")
def get_eligible_members(session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    if payload.role != UserRole.COORDINATOR:
        raise HTTPException(403, "Only coordinators can add workspace members.")
    users = session.exec(select(User).where(
        User.tenant_id == UUID(payload.tenant_id), User.status == Status.ACTIVE,
        User.id != UUID(payload.id), User.role != UserRole.ADMIN,
    ).order_by(User.name)).all()
    return [{"id": str(u.id), "name": u.name, "email": u.email} for u in users]


@router.post("/create")
def create_workspace(req: CreateWorkspace, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    if payload.role != UserRole.COORDINATOR:
        raise HTTPException(403, "Only coordinators can create workspaces.")
    tenant_id = UUID(payload.tenant_id)
    coordinator_id = UUID(payload.id)
    members = _validate_members(session, tenant_id, req.member)
    workspace = Workspace(
        tenant_id=tenant_id, coordinator_id=coordinator_id,
        workspace_name=req.name.strip(), description=req.description.strip(),
    )
    session.add(workspace)
    session.flush()
    session.add(WorkspaceMembers(user_id=coordinator_id, workspace_id=workspace.id, role=WorkspaceRole.COORDINATOR))
    for user, role in members:
        session.add(WorkspaceMembers(user_id=user.id, workspace_id=workspace.id, role=role))
    session.commit()
    session.refresh(workspace)
    return {"message": "Workspace created.", "data": _workspace_data(session, workspace, _workspace_member(session, workspace, coordinator_id))}


@router.get("/")
def get_workspaces(session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    query = select(Workspace, WorkspaceMembers).join(
        WorkspaceMembers, Workspace.id == WorkspaceMembers.workspace_id
    ).where(
        WorkspaceMembers.user_id == UUID(payload.id),
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
        Workspace.deleted_at == None,
        Workspace.tenant_id == UUID(payload.tenant_id),
    ).order_by(Workspace.created_at.desc())
    return [_workspace_data(session, workspace, membership) for workspace, membership in session.exec(query).all()]


@router.get("/{workspace_id}")
def get_workspace(workspace_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    workspace = session.get(Workspace, workspace_id)
    if not workspace or workspace.deleted_at or workspace.tenant_id != UUID(payload.tenant_id):
        raise HTTPException(404, "Workspace not found.")
    membership = _workspace_member(session, workspace, UUID(payload.id))
    if not membership:
        raise HTTPException(403, "You are not a member of this workspace.")
    return _workspace_data(session, workspace, membership)


@router.patch("/{workspace_id}")
def update_workspace(workspace_id: UUID, req: UpdateWorkspace, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    workspace = _editable_workspace(session, workspace_id, payload)
    if not req.name.strip():
        raise HTTPException(422, "Workspace name cannot be empty.")
    workspace.workspace_name = req.name.strip()
    workspace.description = req.description.strip()
    session.add(workspace)
    session.commit()
    session.refresh(workspace)
    return {"message": "Workspace updated.", "data": _workspace_data(session, workspace, _workspace_member(session, workspace, UUID(payload.id)))}


@router.post("/{workspace_id}/members")
def add_members(workspace_id: UUID, req: AddMember, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    workspace = _editable_workspace(session, workspace_id, payload)
    members = _validate_members(session, workspace.tenant_id, req.member)
    existing = {m.user_id for m in session.exec(select(WorkspaceMembers).where(WorkspaceMembers.workspace_id == workspace.id)).all()}
    for user, role in members:
        if user.id in existing:
            raise HTTPException(409, f"{user.email} is already associated with this workspace.")
    rows = [WorkspaceMembers(user_id=user.id, workspace_id=workspace.id, role=role) for user, role in members]
    session.add_all(rows)
    session.commit()
    return {"message": "Members added.", "data": _workspace_data(session, workspace, _workspace_member(session, workspace, UUID(payload.id)))}


@router.delete("/{workspace_id}/members/{user_id}")
def remove_member(workspace_id: UUID, user_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    workspace = _editable_workspace(session, workspace_id, payload)
    if user_id == workspace.coordinator_id:
        raise HTTPException(409, "The workspace coordinator cannot remove themselves.")
    membership = session.exec(select(WorkspaceMembers).where(
        WorkspaceMembers.workspace_id == workspace.id, WorkspaceMembers.user_id == user_id,
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
    )).first()
    if not membership:
        raise HTTPException(404, "Workspace member not found.")
    membership.status = WorkspaceRoleStatus.REVOKED
    session.add(membership)
    session.commit()
    return {"message": "Member removed."}


@router.delete("/{workspace_id}")
def delete_workspace(workspace_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    workspace = _editable_workspace(session, workspace_id, payload)
    workspace.deleted_at = datetime.now(timezone.utc)
    session.add(workspace)
    session.commit()
    return {"message": "Workspace deleted."}
