import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

import certifi
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
SMTP_HOST = os.environ.get("QINNDY_SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = os.environ.get("QINNDY_SMTP_PORT", "465")
SMTP_USER = os.environ.get("QINNDY_SMTP_USER")
SMTP_PASSWORD = os.environ.get("QINNDY_SMTP_PASSWORD")
SMTP_FROM = os.environ.get("QINNDY_SMTP_FROM") or SMTP_USER


def is_configured():
    import resend_mailer
    return resend_mailer.is_configured() or _smtp_configured()


def _smtp_configured():
    return bool(SMTP_HOST and SMTP_USER and SMTP_PASSWORD and SMTP_PORT in ("465", "587"))


def _send_code(to_email, code, subject, introduction):
    if not _smtp_configured():
        return False, "Отправка писем не настроена."
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = SMTP_FROM
        msg["To"] = to_email
        msg.set_content(f"{introduction}\n\nКод подтверждения: {code}\n\n"
                        "Код действует 15 минут. Никому не сообщайте его.\n"
                        "Если вы не отправляли запрос, проигнорируйте письмо.")
        context = ssl.create_default_context(cafile=certifi.where())
        port = int(SMTP_PORT)
        if port == 465:
            server = smtplib.SMTP_SSL(SMTP_HOST, port, context=context, timeout=15)
        else:
            server = smtplib.SMTP(SMTP_HOST, port, timeout=15)
        with server:
            if port == 587:
                server.starttls(context=context)
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        return True, "Письмо отправлено."
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        logging.getLogger(__name__).warning("SMTP delivery failed: %s", type(exc).__name__)
        return False, "Не удалось отправить письмо. Попробуйте позже."


def send_password_reset_email(to_email, code, *, challenge_id=None, language=None):
    if _use_resend():
        return _send_resend(to_email, code, "reset", challenge_id, language)
    return _send_code(to_email, code, "Восстановление пароля — Учёт расходов",
                      "Запрошено восстановление пароля в приложении «Учёт расходов».")


def send_registration_email(to_email, code, *, challenge_id=None, language=None):
    if _use_resend():
        return _send_resend(to_email, code, "registration", challenge_id, language)
    return _send_code(to_email, code, "Код подтверждения регистрации",
                      "Добро пожаловать в приложение «Учёт расходов»!")


def _use_resend():
    import resend_mailer
    return resend_mailer.is_configured()


def _send_resend(to_email, code, kind, challenge_id, language=None):
    import resend_mailer
    import email_links
    from email_templates import render_email
    try:
        # Streamlit keeps its existing code-based flow; API additionally gets a link.
        url = email_links.create_link(kind, challenge_id) if challenge_id else None
        sent = resend_mailer.send_email(to_email, render_email(kind, url=url, code=code, language=language))
    except Exception:
        sent = False
    return sent, "Письмо отправлено." if sent else "Не удалось отправить письмо. Попробуйте позже."
