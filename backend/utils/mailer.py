import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from sqlalchemy.orm import Session

from backend import auth, models


logger = logging.getLogger(__name__)


class MailError(Exception):
    pass


def send_email(db: Session, to_email: str, subject: str, body: str) -> None:
    settings = db.get(models.EmailSettings, 1)
    if not settings:
        raise MailError("SMTP ist nicht eingerichtet.")
    if settings.security not in {"tls", "starttls"}:
        raise MailError("SMTP-Verschlüsselung ist ungültig.")
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    try:
        context = ssl.create_default_context()
        if settings.security == "tls":
            smtp = smtplib.SMTP_SSL(settings.host, settings.port, timeout=10, context=context)
        else:
            smtp = smtplib.SMTP(settings.host, settings.port, timeout=10)
        with smtp:
            if settings.security == "starttls":
                smtp.starttls(context=context)
            if settings.username:
                smtp.login(settings.username, settings.password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException, ssl.SSLError) as exc:
        logger.warning("SMTP delivery failed (%s)", type(exc).__name__)
        raise MailError("E-Mail konnte nicht versendet werden. Bitte SMTP-Einstellungen prüfen.") from exc


def try_send_email(db: Session, to_email: str, subject: str, body: str) -> str | None:
    try:
        send_email(db, to_email, subject, body)
    except MailError as exc:
        return str(exc)
    return None


def password_link(user: models.User) -> str:
    token = auth.create_password_reset_token(user.user_name)
    return f"{os.getenv('FRONTEND_URL', 'http://localhost:5173').rstrip('/')}/password_reset?token={token}"
