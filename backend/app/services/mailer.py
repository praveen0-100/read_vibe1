"""Account emails: password reset and address confirmation. Sent through Brevo's HTTPS API, or SMTP where the host allows it."""
from __future__ import annotations

import html
import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from ..config import get_settings

log = logging.getLogger("readvibe.mail")
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
SENDER = "ReadVibe"


def enabled() -> bool:
    s = get_settings()
    return bool(s.email_from and (s.brevo_api_key or s.smtp_host)) or (s.email_to_log and s.environment != "production")


def send(to: str, subject: str, lines: list[str], button: str, link: str, footer: str) -> bool:
    """Send one message with one button. False (and a log entry without the link) when it could not be sent."""
    s = get_settings()
    text = "\n\n".join([*lines, f"{button}: {link}", footer])
    body = "".join(f'<p style="margin:0 0 16px">{html.escape(line)}</p>' for line in lines)
    page = (
        '<div style="font:16px/1.6 -apple-system,Segoe UI,Roboto,sans-serif;color:#2b2723;max-width:480px;margin:0 auto;padding:32px 20px">'
        f'<p style="font-size:20px;font-weight:600;margin:0 0 24px">{SENDER}</p>{body}'
        f'<p style="margin:24px 0"><a href="{html.escape(link)}" style="background:#2b2723;color:#fff;text-decoration:none;padding:12px 22px;border-radius:10px;display:inline-block">{html.escape(button)}</a></p>'
        f'<p style="font-size:13px;color:#6d655c;word-break:break-all">If the button doesn’t work, open this address: {html.escape(link)}</p>'
        f'<p style="font-size:13px;color:#6d655c">{html.escape(footer)}</p></div>'
    )
    try:
        if s.email_from and s.brevo_api_key:
            r = httpx.post(BREVO_URL, headers={"api-key": s.brevo_api_key}, timeout=20,
                           json={"sender": {"name": SENDER, "email": s.email_from}, "to": [{"email": to}], "subject": subject, "htmlContent": page})
            if r.status_code >= 300:
                raise RuntimeError(f"Brevo answered {r.status_code}: {r.text[:200]}")
        elif s.email_from and s.smtp_host:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = f"{SENDER} <{s.email_from}>", to, subject
            msg.set_content(text)
            msg.add_alternative(page, subtype="html")
            tls = ssl.create_default_context()
            with (smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=20, context=tls) if s.smtp_port == 465 else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)) as smtp:
                if s.smtp_port != 465:
                    smtp.starttls(context=tls)
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password or "")
                smtp.send_message(msg)
        elif enabled():
            log.warning("EMAIL (not sent, READVIBE_EMAIL_TO_LOG is on) to %s: %s\n%s", to, subject, text)
        else:
            return False
        return True
    except Exception as exc:  # noqa: BLE001 - runs after the response; the person can ask for another link
        log.error("email %r could not be sent: %s", subject, exc)
        return False
