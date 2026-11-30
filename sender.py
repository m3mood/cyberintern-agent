from __future__ import annotations

import smtplib
from email.message import EmailMessage
from pathlib import Path

import config
import database


def get_remaining_daily_quota(db_path: Path | None = None) -> tuple[int, int, int]:
    """Return (sent_today, daily_limit, remaining)."""
    sent_today = database.get_sent_today_count(db_path=db_path)
    limit = max(0, config.DAILY_SEND_LIMIT)
    remaining = max(0, limit - sent_today)
    return sent_today, limit, remaining


def can_send_today(db_path: Path | None = None) -> bool:
    _, _, remaining = get_remaining_daily_quota(db_path=db_path)
    return remaining > 0


def _validate_smtp_config() -> tuple[bool, str]:
    if not config.GMAIL_ADDRESS or "your.email@" in config.GMAIL_ADDRESS:
        return False, "GMAIL_ADDRESS is not configured in .env."
    if not config.GMAIL_APP_PASSWORD or "xxxx" in config.GMAIL_APP_PASSWORD:
        return False, "GMAIL_APP_PASSWORD is not configured in .env."
    return True, ""


def send_email(
    to_email: str,
    subject: str,
    body: str,
    cv_path: Path | None = None,
    require_cv: bool = True,
    db_path: Path | None = None,
) -> tuple[bool, str]:
    """
    Send a single email via Gmail SMTP with optional PDF CV attachment.
    Strictly enforces DAILY_SEND_LIMIT.
    """
    sent_today, limit, remaining = get_remaining_daily_quota(db_path=db_path)
    if remaining <= 0:
        return False, f"Daily send limit reached ({sent_today}/{limit}). Try again tomorrow."

    ok_cfg, cfg_err = _validate_smtp_config()
    if not ok_cfg:
        return False, cfg_err

    recipient = (to_email or "").strip()
    if not recipient or "@" not in recipient:
        return False, f"Invalid recipient email address: '{to_email}'."

    if not subject.strip() or not body.strip():
        return False, "Email subject and body must not be empty."

    attachment_path = cv_path if cv_path is not None else config.CV_PATH
    attach_bytes: bytes | None = None
    attach_name: str | None = None

    if attachment_path:
        if attachment_path.exists() and attachment_path.is_file():
            if attachment_path.suffix.lower() != ".pdf":
                return False, f"CV attachment must be a PDF file: {attachment_path}"
            attach_bytes = attachment_path.read_bytes()
            attach_name = attachment_path.name
        elif require_cv:
            return (
                False,
                f"CV file not found at '{attachment_path}'. Place your PDF CV there or update CV_PATH in .env.",
            )

    msg = EmailMessage()
    sender_header = (
        f"{config.CANDIDATE_NAME} <{config.GMAIL_ADDRESS}>"
        if config.CANDIDATE_NAME
        else config.GMAIL_ADDRESS
    )
    msg["From"] = sender_header
    msg["To"] = recipient
    msg["Subject"] = subject.strip()
    msg.set_content(body.strip())

    if attach_bytes is not None and attach_name is not None:
        msg.add_attachment(
            attach_bytes,
            maintype="application",
            subtype="pdf",
            filename=attach_name,
        )

    try:
        if config.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
                smtp.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
                smtp.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
                smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        return (
            False,
            "Gmail authentication failed. Ensure 2FA is enabled and you are using a Gmail App Password.",
        )
    except (smtplib.SMTPException, OSError) as exc:
        return False, f"SMTP error while sending to {recipient}: {exc}"

    return True, f"Email sent to {recipient}" + (f" (with {attach_name})" if attach_name else "")
