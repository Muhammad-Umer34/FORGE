"""
Sends the studio's two emails: confirm your address, and reset your password. SMTP with STARTTLS (port 587) or TLS
(port 465), from the SMTP_* settings. Without them the studio works as before: accounts need no confirmation, and
"Forgot password?" says that this studio cannot send email. Tests replace `deliver`.
"""
import html
import logging
import smtplib
import ssl
from email.message import EmailMessage

from lib import settings


def ready() -> bool:
    return bool(settings.SMTP_HOST)


def deliver(mail: EmailMessage) -> None:
    context = ssl.create_default_context()
    if settings.SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, 465, timeout=20, context=context)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20)
    with server:
        if settings.SMTP_PORT != 465:
            server.starttls(context=context)
        server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        server.send_message(mail)


def _send(user: dict, subject: str, intro: str, button: str, url: str, footer: str) -> None:
    """Runs after the answer went out, so a failure is logged; the person can ask for another email."""
    mail = EmailMessage()
    mail["From"] = settings.MAIL_FROM or settings.SMTP_USERNAME
    mail["To"] = user["email"]
    mail["Subject"] = subject
    mail.set_content(f"Hello {user['name']},\n\n{intro}\n\n{button}: {url}\n\n{footer}\n\nForge")
    name, link = html.escape(user["name"]), html.escape(url, quote=True)
    mail.add_alternative(f"""<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;color:#15181e">
<p style="font-size:20px;font-weight:bold">Forge</p>
<p>Hello {name},</p>
<p>{html.escape(intro)}</p>
<p><a href="{link}" style="display:inline-block;background:#c2410c;color:#ffffff;padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:bold">{html.escape(button)}</a></p>
<p style="font-size:13px;color:#59616e">If the button does not work, copy this link into your browser:<br>{link}</p>
<p style="font-size:13px;color:#59616e">{html.escape(footer)}</p>
</div>""", subtype="html")
    try:
        deliver(mail)
    except Exception:
        logging.getLogger("builder.mail").exception("Could not send the email '%s'", subject)


def send_confirm(user: dict, token: str) -> None:
    _send(user, "Confirm your email for Forge", "Please confirm your email address to start building websites with Forge.",
          "Confirm my email", f"{settings.WEB_ORIGIN}/confirm#{token}",
          "This link works once and stops working after 24 hours. If you did not create a Forge account, ignore this email.")


def send_reset(user: dict, token: str) -> None:
    _send(user, "Reset your Forge password", "We received a request to reset your Forge password.",
          "Choose a new password", f"{settings.WEB_ORIGIN}/reset#{token}",
          "This link works once and stops working after 30 minutes. If you did not ask for it, ignore this email: your "
          "password stays the same.")
