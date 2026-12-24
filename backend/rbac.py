from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException
from sqlmodel import Session, select

from auth import get_current_user
from models import Workspace, WorkspaceMembers, WorkspaceRole, WorkspaceRoleStatus
from schema import JWTPayload, UserRole


# Tenant-wide permissions. Workspace permissions are checked against the active
# WorkspaceMembers row in authorize_workspace below.
ROLE_PERMISSIONS = {
    UserRole.ADMIN: {
        "tenant:members:read",
        "tenant:members:invite",
        "tenant:members:resend",
        "tenant:members:revoke",
        "tenant:members:disable",
        "tenant:members:enable",
        "tenant:members:role:update",
        "tenant:members:password-reset",
        "tenant:settings:update",
        "system:email:read",
        "system:email:retry",
        "system:health:read",
        "notifications:read",
        "notifications:preferences:update",
    },
    UserRole.COORDINATOR: {
        "workspace:create",
        "notifications:read",
        "notifications:preferences:update",
    },
    UserRole.MEMBER: {
        "notifications:read",
        "notifications:preferences:update",
    },
    UserRole.VIEWER: {
        "notifications:read",
        "notifications:preferences:update",
    },
}

WORKSPACE_ROLE_PERMISSIONS = {
    WorkspaceRole.COORDINATOR: {
        "workspace:read", "workspace:update", "workspace:archive", "workspace:members:manage",
        "link:read", "link:create", "link:manage", "link:share", "link:restore",
        "clicks:read", "reports:create", "reports:read",
    },
    WorkspaceRole.MEMBER: {
        "workspace:read", "link:read", "link:create", "link:manage", "link:share",
        "link:restore", "clicks:read", "reports:create", "reports:read",
    },
    WorkspaceRole.VIEWER: {
        "workspace:read", "link:read", "clicks:read", "reports:create", "reports:read",
    },
}


@dataclass(frozen=True)
class WorkspaceAccess:
    workspace: Workspace
    membership: WorkspaceMembers


def has_permission(user: JWTPayload, permission: str) -> bool:
    role = user.role if isinstance(user.role, UserRole) else UserRole(user.role)
    return permission in ROLE_PERMISSIONS.get(role, set())


def require_permission(permission: str):
    async def permission_checker(current_user: JWTPayload = Depends(get_current_user)) -> JWTPayload:
        if not has_permission(current_user, permission):
            raise HTTPException(status_code=403, detail="Insufficient permissions.")
        return current_user

    return permission_checker


def authorize_workspace(
    session: Session,
    workspace_id: UUID,
    user: JWTPayload,
    permission: str,
    resource_owner_id: UUID | None = None,
) -> WorkspaceAccess:
    if user.role == UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Company admins do not have workspace access.")
    workspace = session.get(Workspace, workspace_id)
    if not workspace or workspace.deleted_at or workspace.tenant_id != UUID(user.tenant_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")

    membership = session.exec(select(WorkspaceMembers).where(
        WorkspaceMembers.workspace_id == workspace_id,
        WorkspaceMembers.user_id == UUID(user.id),
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
    )).first()
    if not membership:
        raise HTTPException(status_code=403, detail="You are not an active member of this workspace.")

    role_permissions = WORKSPACE_ROLE_PERMISSIONS.get(membership.role, set())
    allowed = permission in role_permissions
    if permission in {"link:manage", "link:share", "link:restore"}:
        allowed = (
            permission in role_permissions
            and (
                membership.role == WorkspaceRole.COORDINATOR
                or (membership.role == WorkspaceRole.MEMBER and resource_owner_id == UUID(user.id))
            )
        )
    if not allowed:
        raise HTTPException(status_code=403, detail="Insufficient workspace permissions.")
    return WorkspaceAccess(workspace=workspace, membership=membership)
