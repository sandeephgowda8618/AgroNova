"""Reset-token delivery through the development mail catcher (UC-IDN-06). No external messaging providers (C-04)."""
import asyncio
import smtplib
from email.message import EmailMessage

from agn_common.logging import get_logger

log = get_logger(__name__)


class Mailer:
    def __init__(self, host: str, port: int, sender: str) -> None:
        self.host, self.port, self.sender = host, port, sender
        self.outbox: list[EmailMessage] = []  # kept for tests and local inspection

    def _send(self, msg: EmailMessage) -> None:
        with smtplib.SMTP(self.host, self.port, timeout=3) as smtp:
            smtp.send_message(msg)

    async def send_reset(self, to: str, link: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, to, "Reset your AgroNova password"
        msg.set_content(f"Open this link within 30 minutes to set a new password:\n\n{link}\n\n"
                        "If you did not ask for this, ignore this message.")
        self.outbox.append(msg)
        try:
            await asyncio.to_thread(self._send, msg)
        except OSError as exc:  # never reveal delivery problems to the caller (no enumeration)
            log.warning("reset_mail_failed", error=repr(exc))
