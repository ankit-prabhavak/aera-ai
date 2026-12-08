"""Plain, dependency-free email templates. All interpolated values are HTML-escaped."""

from html import escape

from app.email.sender import EmailMessage

PRODUCT = "AERA"


def _wrap(heading: str, body_html: str, link: str, button: str) -> str:
    return (
        f'<div style="font-family:system-ui,sans-serif;max-width:480px;margin:auto">'
        f"<h2>{escape(heading)}</h2>{body_html}"
        f'<p><a href="{escape(link, quote=True)}" style="display:inline-block;padding:10px 16px;'
        f'background:#111;color:#fff;border-radius:6px;text-decoration:none">{escape(button)}</a></p>'
        f'<p style="color:#666;font-size:13px">If the button does not work, copy this link into your browser:<br>'
        f"{escape(link)}</p></div>"
    )


def password_reset(to: str, link: str, minutes: int) -> EmailMessage:
    text = (
        f"Someone asked to reset the password for your {PRODUCT} account.\n\n"
        f"Reset it here (the link works once and expires in {minutes} minutes):\n{link}\n\n"
        "If you did not ask for this, ignore this email; your password has not changed."
    )
    html = _wrap(
        "Reset your password",
        f"<p>Someone asked to reset the password for your {PRODUCT} account. The link works once and expires in "
        f"{minutes} minutes.</p><p>If you did not ask for this, ignore this email; your password has not changed.</p>",
        link,
        "Reset password",
    )
    return EmailMessage(to, f"Reset your {PRODUCT} password", text, html)


def invitation(to: str, link: str, inviter: str, organization: str, role: str, days: int) -> EmailMessage:
    text = (
        f"{inviter} invited you to join {organization} on {PRODUCT} as {role}.\n\n"
        f"Accept the invitation (expires in {days} days):\n{link}\n\n"
        "If you were not expecting this, you can ignore it."
    )
    html = _wrap(
        f"Join {organization}",
        f"<p>{escape(inviter)} invited you to join <b>{escape(organization)}</b> on {PRODUCT} as "
        f"<b>{escape(role)}</b>. The invitation expires in {days} days.</p>"
        "<p>If you were not expecting this, you can ignore it.</p>",
        link,
        "Accept invitation",
    )
    return EmailMessage(to, f"{inviter} invited you to {organization} on {PRODUCT}", text, html)


def email_verification(to: str, link: str, hours: int) -> EmailMessage:
    text = (
        f"Confirm your email address for {PRODUCT}.\n\n"
        f"Open this link (it works once and expires in {hours} hours):\n{link}\n\n"
        "If you did not create an account, ignore this email."
    )
    html = _wrap(
        "Confirm your email",
        f"<p>Confirm your email address for {PRODUCT}. The link works once and expires in {hours} hours.</p>"
        "<p>If you did not create an account, ignore this email.</p>",
        link,
        "Confirm email",
    )
    return EmailMessage(to, f"Confirm your {PRODUCT} email", text, html)
