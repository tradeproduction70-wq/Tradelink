"""
core/email_backend.py
=====================
Django EmailBackend backed by the Resend HTTP API (port 443).

Used in production (DEBUG=False) so Django's built-in send_mail(),
password resets, and django-allauth emails go through Resend instead
of being silently dropped by dummy.EmailBackend or blocked on SMTP ports.
"""

from __future__ import annotations

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.utils.html import strip_tags

from core.email import _send_via_resend


class ResendEmailBackend(BaseEmailBackend):
    """Route Django email messages through the Resend HTTP API."""

    def send_messages(self, email_messages) -> int:
        if not email_messages:
            return 0

        sent_count = 0
        for msg in email_messages:
            to_list = list(msg.to or [])
            cc_list = list(msg.cc or [])
            bcc_list = list(msg.bcc or [])
            if not (to_list or cc_list or bcc_list):
                continue

            html_content: str | None = None
            text_content: str | None = None

            if getattr(msg, "content_subtype", "plain") == "html":
                html_content = msg.body
                text_content = strip_tags(msg.body)
            else:
                text_content = msg.body

            for content, mimetype in getattr(msg, "alternatives", []):
                if mimetype == "text/html" and isinstance(content, str):
                    html_content = content
                    break

            ok = _send_via_resend(
                subject=msg.subject or "",
                to=to_list,
                sender=msg.from_email or settings.DEFAULT_FROM_EMAIL,
                html_content=html_content,
                text_content=text_content,
                headers=dict(msg.extra_headers) if msg.extra_headers else None,
                cc=cc_list or None,
                bcc=bcc_list or None,
                reply_to=list(msg.reply_to) if msg.reply_to else None,
                raise_on_error=not self.fail_silently,
            )
            if ok:
                sent_count += 1

        return sent_count
