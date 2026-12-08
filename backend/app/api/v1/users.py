from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.models import Organization, OrganizationMember
from app.schemas.auth import MeOut, OrganizationMembershipOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, session: SessionDep) -> MeOut:
    rows = (
        await session.execute(
            select(Organization.id, Organization.name, OrganizationMember.role)
            .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
            .where(OrganizationMember.user_id == user.id)
            .order_by(Organization.name)
        )
    ).all()
    return MeOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        email_verified_at=user.email_verified_at,
        mfa_enabled_at=user.mfa_enabled_at,
        organizations=[OrganizationMembershipOut(organization_id=i, name=n, role=r) for i, n, r in rows],
    )
