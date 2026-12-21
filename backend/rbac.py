from fastapi import Depends, HTTPException

from auth import get_current_user
from schema import JWTPayload

ROLE_PERMISSIONS = {
    "admin": {"*"},
    "coordinator": {
        "tasks:read",
        "tasks:create",
        "tasks:assign",
        "tasks:update",
    },
    "member": {
        "tasks:read",
        "tasks:update",
    },
    "viewer": {
        "tasks:read",
    },
}

def has_permission(user, permission: str) -> bool:
    permissions = ROLE_PERMISSIONS.get(user.role, set())

    return "*" in permissions or permission in permissions

def require_permission(permission: str):

    async def permission_checker(
        current_user: JWTPayload=Depends(get_current_user)
    ):
        if not has_permission(current_user, permission):
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions"
            )

        return current_user

    return permission_checker