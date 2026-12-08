"""The single source of truth for what each role may do.

Routes and services ask `has_permission(role, Permission.X)`; nothing else decides access.
"""

from enum import StrEnum

from app.models.enums import Role


class Permission(StrEnum):
    VIEW_WORKSPACE = "workspace:view"
    MANAGE_WORKSPACE = "workspace:manage"
    MANAGE_MEMBERS = "members:manage"
    VIEW_MEMBERS = "members:view"
    VIEW_DOCUMENTS = "documents:view"
    UPLOAD_DOCUMENTS = "documents:upload"
    DELETE_DOCUMENTS = "documents:delete"
    SEARCH = "knowledge:search"  # read-only retrieval of passages
    QUERY = "knowledge:query"  # ask the assistant: creates conversations and spends LLM budget
    APPROVE_ACTIONS = "actions:approve"
    VIEW_ANALYTICS = "analytics:view"


_VIEWER = {Permission.VIEW_WORKSPACE, Permission.VIEW_MEMBERS, Permission.VIEW_DOCUMENTS, Permission.SEARCH}
_MEMBER = _VIEWER | {Permission.QUERY}
_ADMIN = _MEMBER | {
    Permission.MANAGE_MEMBERS,
    Permission.UPLOAD_DOCUMENTS,
    Permission.DELETE_DOCUMENTS,
    Permission.APPROVE_ACTIONS,
    Permission.VIEW_ANALYTICS,
}
_OWNER = _ADMIN | {Permission.MANAGE_WORKSPACE}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset(_VIEWER),
    Role.MEMBER: frozenset(_MEMBER),
    Role.ADMIN: frozenset(_ADMIN),
    Role.OWNER: frozenset(_OWNER),
}


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
