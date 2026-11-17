from __future__ import annotations
import smtplib
from email.message import EmailMessage
from app.core.config import settings

class DeliveryFailure(Exception):
    """SMTP failure with explicit certainty about whether automatic retry is safe."""
    def __init__(self, detail: str, *, safe_to_retry: bool):
        super().__init__(detail)
        self.safe_to_retry = safe_to_retry

def send_marketing_email(recipient: str, subject: str, body: str) -> None:
    if not settings.smtp_configured:
        raise DeliveryFailure("SMTP não configurado", safe_to_retry=True)
    message = EmailMessage()
    message["From"] = settings.smtp_from or settings.smtp_username
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    handoff_started = False
    try:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds)
        with smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(settings.smtp_username, settings.smtp_password)
            handoff_started = True
            try:
                refused = smtp.send_message(message)
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as exc:
                # The SMTP server explicitly rejected this one-recipient message.
                raise DeliveryFailure(type(exc).__name__, safe_to_retry=True) from exc
            except Exception as exc:
                # The server may have accepted the message before the connection failed.
                raise DeliveryFailure(type(exc).__name__, safe_to_retry=False) from exc
            if refused:
                raise DeliveryFailure("Destinatário recusado pelo servidor SMTP", safe_to_retry=True)
    except DeliveryFailure:
        raise
    except Exception as exc:
        # Connect/TLS/auth failures happen before message handoff; a QUIT error afterwards is ambiguous.
        raise DeliveryFailure(type(exc).__name__, safe_to_retry=not handoff_started) from exc
