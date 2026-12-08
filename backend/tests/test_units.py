from app.models.enums import Role
from app.security.permissions import ROLE_PERMISSIONS, Permission, has_permission
from app.services.audit_service import redact


def test_permission_matrix():
    assert has_permission(Role.OWNER, Permission.MANAGE_WORKSPACE)
    assert not has_permission(Role.ADMIN, Permission.MANAGE_WORKSPACE)
    assert has_permission(Role.ADMIN, Permission.UPLOAD_DOCUMENTS)
    assert not has_permission(Role.MEMBER, Permission.UPLOAD_DOCUMENTS)
    assert has_permission(Role.MEMBER, Permission.QUERY)
    assert not has_permission(Role.VIEWER, Permission.MANAGE_MEMBERS)


def test_roles_are_strictly_nested():
    assert ROLE_PERMISSIONS[Role.VIEWER] <= ROLE_PERMISSIONS[Role.MEMBER] <= ROLE_PERMISSIONS[Role.ADMIN]
    assert ROLE_PERMISSIONS[Role.ADMIN] < ROLE_PERMISSIONS[Role.OWNER]


def test_audit_redaction_is_recursive_and_case_insensitive():
    out = redact({"Password": "x", "ok": 1, "nested": {"api_key": "k", "Authorization": "Bearer z", "keep": "v"}})
    assert out["Password"] == "[redacted]"
    assert out["nested"] == {"api_key": "[redacted]", "Authorization": "[redacted]", "keep": "v"}
    assert out["ok"] == 1
