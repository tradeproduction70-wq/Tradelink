"""
core/email.py
=============
Centralised email dispatch layer for TradeLink NG.

Routing logic:
    DEBUG=True  → Gmail SMTP via Django's built-in EmailMultiAlternatives
                  (uses EMAIL_HOST / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD)
    DEBUG=False → Resend HTTP API via the official `resend` SDK
                  (uses RESEND_API_KEY; never touches SMTP ports)

Usage
-----
    from core.email import send_email

    send_email(
        subject="Your subject",
        to="user@example.com",          # str or list[str]
        html_content="<p>Hello</p>",
        text_content="Hello",           # optional plain-text fallback
    )

Returns True on success, False on failure (errors are always logged).
"""

from __future__ import annotations

import logging
from typing import Union

from django.conf import settings
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)


def send_email(
    *,
    subject: str,
    to: Union[str, list[str]],
    html_content: str,
    text_content: str | None = None,
    from_email: str | None = None,
    headers: dict[str, str] | None = None,
) -> bool:
    """
    Send a transactional or engagement email.

    Parameters
    ----------
    subject      : Email subject line.
    to           : Recipient address(es) — a single string or a list.
    html_content : HTML body of the email.
    text_content : Plain-text fallback. Auto-stripped from HTML when omitted.
    from_email   : Sender address. Defaults to settings.DEFAULT_FROM_EMAIL.
    headers      : Optional RFC headers (e.g. List-Unsubscribe).

    Returns
    -------
    True if the email was accepted by the provider, False otherwise.
    """
    if isinstance(to, str):
        to = [to]

    sender = from_email or settings.DEFAULT_FROM_EMAIL
    plain  = text_content or strip_tags(html_content)

    if settings.DEBUG:
        ok = _send_via_gmail(
            subject=subject,
            to=to,
            sender=sender,
            html_content=html_content,
            text_content=plain,
            headers=headers,
        )
        if ok:
            return True
        # Fallback to Resend HTTP API in local dev if Gmail SMTP fails/closes
        # and RESEND_API_KEY is configured.
        if getattr(settings, 'RESEND_API_KEY', ''):
            import os
            resend_sender = os.environ.get('EMAIL_FROM') or sender
            logger.warning(
                "Gmail SMTP failed in DEBUG mode; falling back to Resend API (from=%s).",
                resend_sender,
            )
            return _send_via_resend(
                subject=subject,
                to=to,
                sender=resend_sender,
                html_content=html_content,
                text_content=plain,
                headers=headers,
            )
        return False
    else:
        return _send_via_resend(subject=subject, to=to, sender=sender,
                                html_content=html_content, text_content=plain,
                                headers=headers)


# ── Private helpers ────────────────────────────────────────────────────────────

def _send_via_gmail(
    *,
    subject: str,
    to: list[str],
    sender: str,
    html_content: str,
    text_content: str,
    headers: dict[str, str] | None = None,
) -> bool:
    """Development path: Django SMTP backend → Gmail."""
    from django.core.mail import EmailMultiAlternatives

    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_content,
            from_email=sender,
            to=to,
            headers=headers or None,
        )
        msg.attach_alternative(html_content, "text/html")
        msg.send(fail_silently=False)

        logger.info("Email sent via Gmail SMTP to %s | subject: %r", to, subject)
        return True

    except Exception as exc:
        logger.exception("Gmail SMTP send failed to %s: %s", to, exc)
        return False


def _send_via_resend(
    *,
    subject: str,
    to: list[str],
    sender: str,
    html_content: str | None = None,
    text_content: str | None = None,
    headers: dict[str, str] | None = None,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    reply_to: list[str] | None = None,
    raise_on_error: bool = False,
) -> bool:
    """Production path: Resend HTTP API (port 443 — bypasses all SMTP blocks)."""
    import resend

    api_key = getattr(settings, 'RESEND_API_KEY', '')
    if not api_key:
        msg = (
            f"RESEND_API_KEY is not set — cannot send email to {to}. "
            "Add it to your production environment variables."
        )
        logger.error(msg)
        if raise_on_error:
            raise RuntimeError(msg)
        return False

    resend.api_key = api_key

    try:
        params: resend.Emails.SendParams = {
            "from":    sender,
            "to":      to,
            "subject": subject,
        }
        if html_content:
            params["html"] = html_content
        if text_content is not None:
            params["text"] = text_content
        if cc:
            params["cc"] = cc
        if bcc:
            params["bcc"] = bcc
        if reply_to:
            params["reply_to"] = reply_to
        if headers:
            params["headers"] = headers
        response = resend.Emails.send(params)
        email_id = response.get("id") if isinstance(response, dict) else getattr(response, "id", None)
        logger.info(
            "Email sent via Resend to %s | subject: %r | id: %s",
            to, subject, email_id,
        )
        return True

    except Exception as exc:
        logger.exception("Resend API send failed to %s: %s", to, exc)
        if raise_on_error:
            raise
        return False
