"""
core/tasks.py
=============
Celery tasks & periodic Celery Beat runners for TradeLink NG lifecycle,
AI-match, CV OCR, employer applicant digest, weekly digest, and win-back emails.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, acks_late=True, ignore_result=True, retry_backoff=True)
def send_welcome_email_task(self, user_id: str) -> None:
    """Send Day 0 role-specific welcome onboarding email to a newly registered user."""
    from core.service.email_engagement import can_send_engagement_email, send_welcome_email

    User = get_user_model()
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if not user or not user.email:
        return
    if not can_send_engagement_email(
        user,
        campaign_key='welcome_day0',
        category='onboarding_emails',
        unique_once=True,
        respect_global_cap=False,
    ):
        logger.info('send_welcome_email_task skipped for %s (already sent or opted out)', user.email)
        return
    try:
        sent = send_welcome_email(user)
        if sent:
            logger.info('send_welcome_email_task sent to %s', user.email)
        else:
            raise RuntimeError(f'send_welcome_email returned False for {user.email}')
    except Exception as exc:
        logger.warning('send_welcome_email_task failed for %s: %s', user_id, exc)
        raise self.retry(exc=exc)


@shared_task(bind=True, max_retries=2, acks_late=True, ignore_result=True, retry_backoff=True)
def send_cv_ocr_match_email_task(self, worker_id: str, recommended_gigs: list, cv_upload_id: str = '') -> None:
    """Email digital worker immediately when CV OCR yields 70%+ matching gigs."""
    from core.service.email_engagement import send_cv_ocr_match_email
    from digital_skills.models import DigitalWorkerProfile

    worker = (
        DigitalWorkerProfile.objects
        .select_related('user')
        .filter(pk=worker_id)
        .first()
    )
    if not worker:
        return
    try:
        send_cv_ocr_match_email(worker, recommended_gigs, cv_upload_id=cv_upload_id)
    except Exception as exc:
        logger.warning('send_cv_ocr_match_email_task failed for %s: %s', worker_id, exc)
        raise self.retry(exc=exc)


@shared_task(ignore_result=True)
def run_onboarding_drip_task() -> int:
    """Daily Beat task sending Day 2 activation nudges and Day 5 trust/discovery emails."""
    from core.service.email_engagement import send_onboarding_nudge

    User = get_user_model()
    now = timezone.now()
    sent_count = 0

    day2_start = now - timedelta(days=3)
    day2_end = now - timedelta(days=2)
    day2_users = (
        User.objects.filter(is_active=True, date_joined__gte=day2_start, date_joined__lt=day2_end)
        .exclude(email='')
        .exclude(email_preference__unsubscribed_all=True)
        .select_related('worker_profile', 'digital_worker_profile', 'employer_profile')
    )
    for user in day2_users.iterator():
        try:
            if send_onboarding_nudge(user, step='day2'):
                sent_count += 1
        except Exception as exc:
            logger.warning('Day 2 nudge error for user %s: %s', user.pk, exc)

    day5_start = now - timedelta(days=6)
    day5_end = now - timedelta(days=5)
    day5_users = (
        User.objects.filter(is_active=True, date_joined__gte=day5_start, date_joined__lt=day5_end)
        .exclude(email='')
        .exclude(email_preference__unsubscribed_all=True)
        .select_related('verification_profile')
    )
    for user in day5_users.iterator():
        try:
            if send_onboarding_nudge(user, step='day5'):
                sent_count += 1
        except Exception as exc:
            logger.warning('Day 5 nudge error for user %s: %s', user.pk, exc)

    logger.info('run_onboarding_drip_task sent %d onboarding emails.', sent_count)
    return sent_count


@shared_task(ignore_result=True)
def run_employer_applicant_digest_task() -> int:
    """Daily Beat task summarising new pending applications from the past 24h for employers."""
    from core.service.email_engagement import send_employer_applicant_digest
    from jobs.models import EmployerProfile

    employers = (
        EmployerProfile.objects
        .filter(user__is_active=True)
        .exclude(user__email='')
        .exclude(user__email_preference__unsubscribed_all=True)
        .select_related('user')
    )
    sent_count = 0
    for emp in employers.iterator():
        try:
            if send_employer_applicant_digest(emp):
                sent_count += 1
        except Exception as exc:
            logger.warning('Employer digest error for %s: %s', emp.pk, exc)

    logger.info('run_employer_applicant_digest_task sent %d digests.', sent_count)
    return sent_count


@shared_task(ignore_result=True)
def run_digital_match_alerts_task() -> int:
    """Bi-weekly Beat task emailing digital workers with 70%+ unapplied AI gig matches."""
    from core.service.email_engagement import send_digital_match_email
    from digital_skills.models import DigitalWorkerProfile

    workers = (
        DigitalWorkerProfile.objects
        .filter(user__is_active=True)
        .exclude(user__email='')
        .exclude(user__email_preference__unsubscribed_all=True)
        .select_related('user')
    )
    sent_count = 0
    for wp in workers.iterator():
        try:
            if send_digital_match_email(wp):
                sent_count += 1
        except Exception as exc:
            logger.warning('Digital match alert error for %s: %s', wp.pk, exc)

    logger.info('run_digital_match_alerts_task sent %d match alerts.', sent_count)
    return sent_count


@shared_task(ignore_result=True)
def run_weekly_digest_task() -> int:
    """Weekly Monday digest of active tailored trade jobs & digital gigs."""
    from core.service.email_engagement import send_weekly_digest_for_user

    User = get_user_model()
    users = (
        User.objects.filter(is_active=True)
        .exclude(email='')
        .exclude(email_preference__unsubscribed_all=True)
        .exclude(email_preference__weekly_digest=False)
        .select_related('worker_profile', 'digital_worker_profile', 'employer_profile')
    )
    sent_count = 0
    for user in users.iterator():
        try:
            if send_weekly_digest_for_user(user):
                sent_count += 1
        except Exception as exc:
            logger.warning('Weekly digest error for user %s: %s', user.pk, exc)

    logger.info('run_weekly_digest_task sent %d weekly digests.', sent_count)
    return sent_count


@shared_task(ignore_result=True)
def run_winback_campaigns_task() -> int:
    """Daily Beat task sending 14-day and 30-day inactivity re-engagement emails."""
    from core.service.email_engagement import send_winback_email

    User = get_user_model()
    now = timezone.now()
    sent_count = 0

    # 14-day cohort (inactive 14-16 days)
    w14_start, w14_end = now - timedelta(days=16), now - timedelta(days=14)
    cohort_14 = (
        User.objects.filter(is_active=True)
        .exclude(email='')
        .exclude(email_preference__unsubscribed_all=True)
        .filter(
            Q(last_login__gte=w14_start, last_login__lt=w14_end)
            | Q(last_login__isnull=True, date_joined__gte=w14_start, date_joined__lt=w14_end)
        )
    )
    for user in cohort_14.iterator():
        try:
            if send_winback_email(user, tier='14d'):
                sent_count += 1
        except Exception as exc:
            logger.warning('14d winback error for user %s: %s', user.pk, exc)

    # 30-day cohort (inactive 30-33 days)
    w30_start, w30_end = now - timedelta(days=33), now - timedelta(days=30)
    cohort_30 = (
        User.objects.filter(is_active=True)
        .exclude(email='')
        .exclude(email_preference__unsubscribed_all=True)
        .filter(
            Q(last_login__gte=w30_start, last_login__lt=w30_end)
            | Q(last_login__isnull=True, date_joined__gte=w30_start, date_joined__lt=w30_end)
        )
    )
    for user in cohort_30.iterator():
        try:
            if send_winback_email(user, tier='30d'):
                sent_count += 1
        except Exception as exc:
            logger.warning('30d winback error for user %s: %s', user.pk, exc)

    logger.info('run_winback_campaigns_task sent %d re-engagement emails.', sent_count)
    return sent_count


@shared_task(bind=True, max_retries=3, acks_late=True, ignore_result=True, retry_backoff=True)
def send_early_user_welcome_email_task(self, subscriber_id: str) -> None:
    """
    Send the Early User & Job Alerts welcome email (with live artisan jobs and
    digital gigs) asynchronously via Celery using core.email.send_email().
    """
    from urllib.parse import quote
    from django.conf import settings
    from django.core import signing
    from django.template.loader import render_to_string
    from django.urls import reverse

    from core.email import send_email
    from core.models import EarlyUserSubscriber
    from jobs.models import Job
    from digital_skills.models import DigitalGig

    sub = EarlyUserSubscriber.objects.filter(pk=subscriber_id, is_active=True).first()
    if not sub:
        return

    site_url = getattr(settings, 'SITE_BASE_URL', 'https://tradelinkng.com.ng').rstrip('/')
    signer = signing.TimestampSigner(salt='tradelink-early-user-unsub-v1')
    unsub_token = signer.sign_object({'s': str(sub.pk)})
    unsubscribe_url = f"{site_url}{reverse('early_user_unsubscribe', kwargs={'token': unsub_token})}"

    latest_jobs = list(
        Job.objects.filter(status=Job.Status.ACTIVE)
        .select_related('employer')
        .order_by('-is_featured', '-created')[:3]
    )
    latest_gigs = list(
        DigitalGig.objects.filter(status=DigitalGig.Status.ACTIVE)
        .order_by('-is_featured', '-created')[:3]
    )

    register_url = f"{site_url}{reverse('register')}?email={quote(sub.email)}"
    jobs_url = f"{site_url}{reverse('marketplace:job_list')}"
    digital_url = f"{site_url}{reverse('digital:gig_list')}"
    pricing_url = f"{site_url}{reverse('hiring:pricing')}"

    ctx = {
        'site_url': site_url,
        'subscriber': sub,
        'latest_jobs': latest_jobs,
        'latest_gigs': latest_gigs,
        'register_url': register_url,
        'jobs_url': jobs_url,
        'digital_url': digital_url,
        'pricing_url': pricing_url,
        'preferences_url': register_url,
        'unsubscribe_url': unsubscribe_url,
    }

    subject = "Welcome to TradeLink NG — You're Subscribed to Job Alerts!"
    html_content = render_to_string('emails/early_user_welcome.html', ctx)
    text_content = (
        "Welcome to TradeLink NG Early Users!\n\n"
        "You're subscribed to job alerts covering verified artisan jobs and remote digital gigs across Nigeria.\n\n"
        f"Create your free account: {register_url}\n"
        f"Browse trade jobs: {jobs_url}\n"
        f"Browse digital gigs: {digital_url}\n"
        f"Employer pricing: {pricing_url}\n\n"
        f"Unsubscribe: {unsubscribe_url}\n"
    )
    headers = {
        'List-Unsubscribe': f'<{unsubscribe_url}>',
        'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click',
    }

    try:
        sent = send_email(
            subject=subject,
            to=sub.email,
            html_content=html_content,
            text_content=text_content,
            headers=headers,
        )
        if sent:
            sub.welcome_sent = True
            sub.save(update_fields=['welcome_sent'])
            logger.info('send_early_user_welcome_email_task sent to %s', sub.email)
        else:
            raise RuntimeError(f'send_email returned False for {sub.email}')
    except Exception as exc:
        logger.warning('send_early_user_welcome_email_task failed for %s: %s', sub.email, exc)
        raise self.retry(exc=exc)
