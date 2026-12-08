import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.middleware import BodySizeLimitMiddleware
from app.core.storage import get_storage
from app.main import app
from app.models import AuditLog
from tests.conftest import auth, register
from tests.factories import make_pdf
from tests.fakes import FailingStorage


def url(ws, suffix=""):
    return f"/api/v1/workspaces/{ws}/documents{suffix}"


async def upload(client, who, name="policy.txt", data=b"Employees get 20 days of annual leave.", mime="text/plain", ws=None):
    return await client.post(
        url(ws or who["workspace_id"]), headers=who["headers"], files={"file": (name, data, mime)}
    )


async def add_member(client, owner, email, role):
    other = await register(client, email, org=f"{email} org")
    resp = await client.post(
        f"/api/v1/workspaces/{owner['workspace_id']}/members",
        headers=owner["headers"],
        json={"email": email, "role": role},
    )
    assert resp.status_code == 201
    return {"headers": auth(other["tokens"]), "user_id": other["user"]["id"]}


async def test_upload_returns_202_and_stores_original(client, alice, storage):
    resp = await upload(client, alice)
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "uploaded" and body["file_type"] == "txt" and body["chunk_count"] == 0
    async with SessionFactory() as s:
        key = (await s.execute(text("SELECT storage_key FROM documents"))).scalar_one()
    assert await storage.get(key) == b"Employees get 20 days of annual leave."
    assert "policy.txt" not in key  # user-supplied filename never reaches the storage key


async def test_duplicate_upload_conflicts_and_names_existing(client, alice, storage):
    first = (await upload(client, alice)).json()
    dup = await upload(client, alice, name="renamed.txt")
    assert dup.status_code == 409
    assert dup.json()["error"]["details"]["existing_document_id"] == first["id"]
    listing = (await client.get(url(alice["workspace_id"]), headers=alice["headers"])).json()
    assert listing["total"] == 1


async def test_same_file_allowed_in_different_workspaces(client, alice, bob, storage):
    assert (await upload(client, alice)).status_code == 202
    assert (await upload(client, bob)).status_code == 202


async def test_member_and_viewer_cannot_upload_delete_or_retry(client, alice, storage):
    doc = (await upload(client, alice)).json()
    for role in ("member", "viewer"):
        who = await add_member(client, alice, f"{role}@docs-corp.com", role)
        assert (await upload(client, {**who, "workspace_id": alice["workspace_id"]}, name="x.txt", data=b"other text here")).status_code == 403
        assert (await client.delete(url(alice["workspace_id"], f"/{doc['id']}"), headers=who["headers"])).status_code == 403
        assert (await client.post(url(alice["workspace_id"], f"/{doc['id']}/retry"), headers=who["headers"])).status_code == 403


async def test_viewer_can_list_and_read(client, alice, storage):
    doc = (await upload(client, alice)).json()
    viewer = await add_member(client, alice, "ro@docs-corp.com", "viewer")
    listing = await client.get(url(alice["workspace_id"]), headers=viewer["headers"])
    assert listing.status_code == 200 and listing.json()["total"] == 1
    assert (await client.get(url(alice["workspace_id"], f"/{doc['id']}"), headers=viewer["headers"])).status_code == 200


async def test_cross_tenant_documents_are_invisible(client, alice, bob, storage):
    doc = (await upload(client, alice)).json()
    ws = alice["workspace_id"]
    # Bob targeting Alice's workspace: indistinguishable from a workspace that does not exist.
    for method, path in [
        ("get", url(ws)),
        ("get", url(ws, f"/{doc['id']}")),
        ("delete", url(ws, f"/{doc['id']}")),
        ("post", url(ws, f"/{doc['id']}/retry")),
    ]:
        assert (await getattr(client, method)(path, headers=bob["headers"])).status_code == 404, path
    assert (await upload(client, bob, ws=ws, name="x.txt", data=b"intrusion attempt text")).status_code == 404
    # Bob targeting Alice's document id through his OWN workspace.
    for method, path in [
        ("get", url(bob["workspace_id"], f"/{doc['id']}")),
        ("delete", url(bob["workspace_id"], f"/{doc['id']}")),
        ("post", url(bob["workspace_id"], f"/{doc['id']}/retry")),
    ]:
        assert (await getattr(client, method)(path, headers=bob["headers"])).status_code == 404, path
    assert (await client.get(url(ws, f"/{doc['id']}"), headers=alice["headers"])).status_code == 200  # untouched


async def test_list_filters_search_and_pagination(client, alice, storage):
    await upload(client, alice, name="leave-policy.txt", data=b"leave policy text")
    await upload(client, alice, name="deploy.md", data=b"# Deploy\nsteps here", mime="text/markdown")
    await upload(client, alice, name="100%_report.csv", data=b"a,b\n1,2", mime="text/csv")
    h, base = alice["headers"], url(alice["workspace_id"])
    assert (await client.get(base, headers=h)).json()["total"] == 3
    assert (await client.get(base + "?file_type=md", headers=h)).json()["total"] == 1
    assert (await client.get(base + "?q=LEAVE", headers=h)).json()["items"][0]["filename"] == "leave-policy.txt"
    assert (await client.get(base + "?q=%25", headers=h)).json()["total"] == 1  # '%' is literal, not a wildcard
    assert (await client.get(base + "?status=indexed", headers=h)).json()["total"] == 0
    page = (await client.get(base + "?limit=2", headers=h)).json()
    assert len(page["items"]) == 2 and page["total"] == 3
    assert (await client.get(base + "?status=bogus", headers=h)).status_code == 422
    assert (await client.get(base + "?limit=500", headers=h)).status_code == 422


async def test_delete_removes_row_chunks_and_object(client, alice, storage, embedder):
    from app.workers.ingest import run_one

    doc = (await upload(client, alice, data=b"Annual leave is twenty days per year for all staff.")).json()
    assert await run_one(storage, embedder)
    async with SessionFactory() as s:
        assert (await s.execute(text("SELECT count(*) FROM document_chunks"))).scalar_one() >= 1
        key = (await s.execute(text("SELECT storage_key FROM documents"))).scalar_one()
    assert (await client.delete(url(alice["workspace_id"], f"/{doc['id']}"), headers=alice["headers"])).status_code == 204
    async with SessionFactory() as s:
        assert (await s.execute(text("SELECT count(*) FROM documents"))).scalar_one() == 0
        assert (await s.execute(text("SELECT count(*) FROM document_chunks"))).scalar_one() == 0
    with pytest.raises(Exception, match="not found"):
        await storage.get(key)
    assert (await client.get(url(alice["workspace_id"], f"/{doc['id']}"), headers=alice["headers"])).status_code == 404


async def test_retry_only_allowed_for_failed_documents(client, alice, storage):
    doc = (await upload(client, alice)).json()
    resp = await client.post(url(alice["workspace_id"], f"/{doc['id']}/retry"), headers=alice["headers"])
    assert resp.status_code == 409


async def test_rejected_uploads_are_audited_and_leave_no_trace(client, alice, storage):
    resp = await upload(client, alice, name="notes.txt", data=b"MZ\x90\x00" + b"\x00" * 64)
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "upload_rejected"
    async with SessionFactory() as s:
        assert (await s.execute(text("SELECT count(*) FROM documents"))).scalar_one() == 0
        rows = (await s.execute(select(AuditLog).where(AuditLog.action == "document.upload"))).scalars().all()
    assert rows and rows[0].outcome == "denied"


@pytest.mark.parametrize(
    ("name", "data", "mime", "status_code"),
    [
        ("virus.exe", b"MZ\x90\x00", "application/x-msdownload", 415),
        ("fake.pdf", b"<html>not a pdf</html>", "application/pdf", 422),
        ("empty.txt", b"", "text/plain", 422),
        ("image.pdf", make_pdf(["text on page"]), "image/png", 422),
    ],
)
async def test_malicious_or_invalid_uploads_rejected(client, alice, storage, name, data, mime, status_code):
    assert (await upload(client, alice, name=name, data=data, mime=mime)).status_code == status_code


async def test_oversized_file_rejected_with_413(client, alice, storage):
    settings = get_settings().model_copy(update={"max_upload_bytes": 2048})
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        resp = await upload(client, alice, data=b"x" * 5000)
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert resp.status_code == 413 and resp.json()["error"]["code"] == "file_too_large"


async def test_storage_outage_returns_503_and_leaves_no_document(client, alice):
    app.dependency_overrides[get_storage] = lambda: FailingStorage()
    try:
        resp = await upload(client, alice)
    finally:
        app.dependency_overrides.pop(get_storage, None)
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "storage_unavailable"
    async with SessionFactory() as s:
        assert (await s.execute(text("SELECT count(*) FROM documents"))).scalar_one() == 0


async def test_unauthenticated_access_rejected(client, alice, storage):
    assert (await client.get(url(alice["workspace_id"]))).status_code == 401
    assert (await client.post(url(alice["workspace_id"]), files={"file": ("a.txt", b"hello there", "text/plain")})).status_code == 401


async def test_document_access_is_audited(client, alice, storage):
    doc = (await upload(client, alice)).json()
    await client.get(url(alice["workspace_id"], f"/{doc['id']}"), headers=alice["headers"])
    async with SessionFactory() as s:
        actions = set((await s.execute(select(AuditLog.action))).scalars().all())
    assert {"document.upload", "document.access"} <= actions


# ---- Body size middleware (rejects before the body is buffered) -----------------


async def _drive(app_under_test, headers, chunks):
    sent = []

    async def receive():
        if chunks:
            body = chunks.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/api/v1/workspaces/x/documents", "headers": headers}
    await app_under_test(scope, receive, send)
    return sent


def _echo_app():
    async def inner(scope, receive, send):
        total = 0
        while True:
            message = await receive()
            total += len(message.get("body", b""))
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": str(total).encode()})

    return BodySizeLimitMiddleware(inner, default_limit=100, upload_limit=1000, upload_path_marker="/documents")


async def test_middleware_rejects_by_content_length():
    sent = await _drive(_echo_app(), [(b"content-length", b"5000")], [b"x"])
    assert sent[0]["status"] == 413


async def test_middleware_rejects_chunked_body_that_grows_past_limit():
    sent = await _drive(_echo_app(), [], [b"x" * 600, b"x" * 600])
    assert sent[0]["status"] == 413


async def test_middleware_allows_body_within_limit():
    sent = await _drive(_echo_app(), [(b"content-length", b"500")], [b"x" * 500])
    assert sent[0]["status"] == 200 and sent[1]["body"] == b"500"
