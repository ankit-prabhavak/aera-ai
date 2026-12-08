from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status

from app.api.deps import CurrentUser, SessionDep, client_ip
from app.api.limits import ip_limit
from app.core.config import get_settings
from app.core.errors import ServiceUnavailable
from app.email import templates
from app.email.sender import EmailSender, get_email_sender, send_safely
from app.schemas.auth import (
    AcceptedOut,
    AuthResponse,
    EmailVerificationConfirm,
    LoginRequest,
    LoginResponse,
    MfaCodeRequest,
    MfaDisableRequest,
    MfaEnableOut,
    MfaSetupOut,
    MfaVerifyRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.services import auth_service, mfa_service

router = APIRouter(prefix="/auth", tags=["auth"])
_limit = get_settings().auth_rate_limit


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ip_limit("register"))],
)
async def register(
    request: Request,
    body: RegisterRequest,
    session: SessionDep,
    background: BackgroundTasks,
    sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> AuthResponse:
    user, tokens = await auth_service.register(session, body, client_ip(request))
    if sender.enabled:
        _queue_verification_email(
            background, sender, user.email, await auth_service.create_email_verification(session, user)
        )
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post("/login", response_model=LoginResponse, dependencies=[Depends(ip_limit("login"))])
async def login(request: Request, body: LoginRequest, session: SessionDep) -> LoginResponse:
    user, tokens, mfa_token = await auth_service.login(session, body, client_ip(request))
    if tokens is None:
        return LoginResponse(mfa_required=True, mfa_token=mfa_token)
    return LoginResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post("/mfa/verify", response_model=AuthResponse, dependencies=[Depends(ip_limit("mfa_verify"))])
async def mfa_verify(request: Request, body: MfaVerifyRequest, session: SessionDep) -> AuthResponse:
    user, tokens = await mfa_service.verify_login(session, body.mfa_token, body.code, client_ip(request))
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post("/mfa/setup", response_model=MfaSetupOut, dependencies=[Depends(ip_limit("mfa_setup"))])
async def mfa_setup(user: CurrentUser, session: SessionDep) -> MfaSetupOut:
    secret, uri = await mfa_service.begin_setup(session, user)
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=MfaEnableOut, dependencies=[Depends(ip_limit("mfa_enable"))])
async def mfa_enable(request: Request, body: MfaCodeRequest, user: CurrentUser, session: SessionDep) -> MfaEnableOut:
    return MfaEnableOut(recovery_codes=await mfa_service.enable(session, user, body.code, client_ip(request)))


@router.post(
    "/mfa/disable", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(ip_limit("mfa_disable"))]
)
async def mfa_disable(request: Request, body: MfaDisableRequest, user: CurrentUser, session: SessionDep) -> Response:
    await mfa_service.disable(session, user, body.password, body.code, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/refresh", response_model=TokenPair, dependencies=[Depends(ip_limit("refresh"))])
async def refresh(request: Request, body: RefreshRequest, session: SessionDep) -> TokenPair:
    return await auth_service.refresh(session, body.refresh_token, client_ip(request))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(ip_limit("logout"))])
async def logout(request: Request, body: RefreshRequest, session: SessionDep) -> Response:
    await auth_service.logout(session, body.refresh_token, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/password-reset/request",
    response_model=AcceptedOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ip_limit("request_password_reset"))],
)
async def request_password_reset(
    request: Request,
    body: PasswordResetRequest,
    session: SessionDep,
    background: BackgroundTasks,
    sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> AcceptedOut:
    """Always answers 202 so it cannot reveal which emails have accounts. The email goes out after the
    response, so timing does not reveal it either."""
    issued = None
    if sender.enabled:
        issued = await auth_service.create_password_reset(session, body.email, client_ip(request))
    if issued is not None:
        settings = get_settings()
        user, raw = issued
        link = f"{settings.app_base_url.rstrip('/')}/reset-password?token={raw}"
        message = templates.password_reset(user.email, link, settings.password_reset_minutes)
        background.add_task(send_safely, sender, message)
    return AcceptedOut()


@router.post(
    "/password-reset/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ip_limit("confirm_password_reset"))],
)
async def confirm_password_reset(request: Request, body: PasswordResetConfirm, session: SessionDep) -> Response:
    await auth_service.confirm_password_reset(session, body.token, body.new_password, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _queue_verification_email(background: BackgroundTasks, sender: EmailSender, to: str, raw: str | None) -> None:
    if raw is None:
        return
    settings = get_settings()
    link = f"{settings.app_base_url.rstrip('/')}/verify-email?token={raw}"
    background.add_task(send_safely, sender, templates.email_verification(to, link, settings.email_verification_hours))


@router.post(
    "/email-verification/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ip_limit("confirm_email_verification"))],
)
async def confirm_email_verification(body: EmailVerificationConfirm, request: Request, session: SessionDep) -> Response:
    await auth_service.confirm_email_verification(session, body.token, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/email-verification/resend",
    response_model=AcceptedOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ip_limit("resend_email_verification"))],
)
async def resend_email_verification(
    user: CurrentUser,
    session: SessionDep,
    background: BackgroundTasks,
    sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> AcceptedOut:
    if not sender.enabled:
        raise ServiceUnavailable("Email is not configured on this server")
    _queue_verification_email(
        background, sender, user.email, await auth_service.create_email_verification(session, user)
    )
    return AcceptedOut()


@router.get("/features")
async def features(sender: Annotated[EmailSender, Depends(get_email_sender)]) -> dict[str, bool]:
    """What this deployment can do, so the UI does not offer flows that cannot work (e.g. email)."""
    return {"email": sender.enabled}
