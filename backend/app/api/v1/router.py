from fastapi import APIRouter

from app.api.v1 import analysis, analytics, audit, auth, chat, documents, invitations, users, workflows, workspaces

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(workspaces.router)
api_router.include_router(documents.router)
api_router.include_router(chat.router)
api_router.include_router(workflows.router)
api_router.include_router(analysis.router)
api_router.include_router(audit.router)
api_router.include_router(invitations.workspace_router)
api_router.include_router(invitations.public_router)
api_router.include_router(analytics.router)
