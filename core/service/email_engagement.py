"""
core/service/email_engagement.py
================================
Centralised lifecycle, AI-match, digest, and re-engagement email service for
TradeLink NG. Enforces EmailPreference opt-ins, global cooldown caps,
campaign deduplication via EmailCampaignLog, and RFC 8058 one-click unsubscribe
headers on every engagement send.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Dict, List, Optional, Tuple

from django.conf import settings
from django.core import signing
from django.db.models import Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from core.email import send_email
from core.models import EmailCampaignLog, EmailPreference

logger = logging.getLogger(__name__)

_UNSUBSCRIBE_SALT = 'tradelink-email-unsubscribe-v1'
MAX_ENGAGEMENT_EMAILS_PER_WEEK = 3
GLOBAL_MIN_GAP_HOURS = 24


def _site_url() -> str:
    return getattr(settings, 'SITE_BASE_URL', 'https://tradelinkng.com.ng').rstrip('/')


def make_unsubscribe_token(user_id, category: str = 'all') -> str:
    """Create a tamper-proof signed token encoding (user_id, category)."""
    signer = signing.TimestampSigner(salt=_UNSUBSCRIBE_SALT)
    return signer.sign_object({'u': str(user_id), 'c': category})


def parse_unsubscribe_token(token: str, max_age_seconds: int = 60 * 60 * 24 * 180) -> Optional[Tuple[str, str]]:
    """Validate and decode a signed unsubscribe token into (user_id, category)."""
    signer = signing.TimestampSigner(salt=_UNSUBSCRIBE_SALT)
    try:
        payload = signer.unsign_object(token, max_age=max_age_seconds)
        uid = str(payload.get('u', '')).strip()
        cat = str(payload.get('c', 'all')).strip() or 'all'
        return (uid, cat) if uid else None
    except Exception:
        return None


def build_unsubscribe_url(user, category: str = 'all') -> str:
    token = make_unsubscribe_token(user.pk, category=category)
    path = reverse('email_unsubscribe', kwargs={'token': token})
    return f'{_site_url()}{path}'


def build_preferences_url() -> str:
    return f'{_site_url()}{reverse("email_preferences")}'


def can_send_engagement_email(
    user,
    *,
    campaign_key: str,
    category: str,
    cooldown_days: Optional[int] = None,
    unique_once: bool = False,
    context_key: str = '',
    respect_global_cap: bool = True,
) -> bool:
    """
    Evaluate active status, EmailPreference, deduplication, and weekly send caps
    before sending any automated engagement email.
    """
    if not user or not getattr(user, 'is_active', False) or not getattr(user, 'email', ''):
        return False

    pref = EmailPreference.for_user(user)
    if not pref.allows(category):
        return False

    logs = EmailCampaignLog.objects.filter(user=user)
    if unique_once and logs.filter(campaign_key=campaign_key).exists():
        return False

    if context_key and logs.filter(campaign_key=campaign_key, context_key=context_key).exists():
        return False

    now = timezone.now()
    if cooldown_days is not None and cooldown_days > 0:
        since = now - timedelta(days=cooldown_days)
        if logs.filter(campaign_key=campaign_key, sent_at__gte=since).exists():
            return False

    if respect_global_cap:
        # Exclude instant Day 0 welcome from consuming the weekly batch quota check,
        # while guarding scheduled/triggered batches against over-emailing.
        non_welcome = logs.exclude(campaign_key='welcome_day0')
        if non_welcome.filter(sent_at__gte=now - timedelta(hours=GLOBAL_MIN_GAP_HOURS)).exists():
            return False
        if non_welcome.filter(sent_at__gte=now - timedelta(days=7)).count() >= MAX_ENGAGEMENT_EMAILS_PER_WEEK:
            return False

    return True


def dispatch_engagement_email(
    user,
    *,
    campaign_key: str,
    category: str,
    subject: str,
    template_name: str,
    context: dict,
    cooldown_days: Optional[int] = None,
    unique_once: bool = False,
    context_key: str = '',
    respect_global_cap: bool = True,
) -> bool:
    """
    Render `template_name`, attach unsubscribe URLs + RFC 8058 headers, send via
    `core.email.send_email`, and persist an `EmailCampaignLog` record on success.
    """
    if not can_send_engagement_email(
        user,
        campaign_key=campaign_key,
        category=category,
        cooldown_days=cooldown_days,
        unique_once=unique_once,
        context_key=context_key,
        respect_global_cap=respect_global_cap,
    ):
        return False

    site_url = _site_url()
    unsubscribe_url = build_unsubscribe_url(user, category='all')
    category_unsubscribe_url = build_unsubscribe_url(user, category=category)
    preferences_url = build_preferences_url()
    first_name = getattr(user, 'first_name', '') or getattr(user, 'username', '') or 'there'

    full_ctx = {
        'site_url': site_url,
        'user_name': first_name,
        'unsubscribe_url': unsubscribe_url,
        'category_unsubscribe_url': category_unsubscribe_url,
        'preferences_url': preferences_url,
        **context,
    }
    html_content = render_to_string(template_name, full_ctx)

    headers = {
        'List-Unsubscribe': f'<{unsubscribe_url}>',
        'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click',
    }

    sent = send_email(
        subject=subject,
        to=user.email,
        html_content=html_content,
        headers=headers,
    )
    if sent:
        EmailCampaignLog.objects.create(
            user=user,
            campaign_key=campaign_key,
            context_key=context_key[:120],
            subject=subject[:255],
        )
    return sent


# ──────────────────────────────────────────────────────────────────────────────
#  1. DAY 0 WELCOME ONBOARDING (Role-branched)
# ──────────────────────────────────────────────────────────────────────────────

def send_welcome_email(user) -> bool:
    """Send immediate role-tailored welcome email upon registration."""
    account_type = getattr(user, 'account_type', 'worker')
    site_url = _site_url()

    if account_type == 'digital_worker':
        subject = 'Welcome to TradeLink NG — Upload your CV for 70%+ AI Gig Matches'
        badge = 'Digital Talent'
        headline = 'Turn your skills & CV into matched remote and local gigs'
        intro = (
            'Your graduate & digital talent account is ready. Upload your CV once and our OCR '
            'and AI matching engine will populate your profile and surface gigs scoring 70%+.'
        )
        steps = [
            'Upload your CV (PDF, DOCX, or scan) to auto-extract your skills and bio.',
            'Review detected sub-skills and apply them to your digital profile.',
            'Browse AI Job Matches directly on your dashboard and send tailored proposals.',
        ]
        cta_label = 'Upload My CV Now'
        cta_url = f'{site_url}{reverse("digital:cv_upload")}'
        secondary_label = 'Open Digital Dashboard'
        secondary_url = f'{site_url}{reverse("digital:dashboard")}'
    elif account_type == 'employer':
        subject = 'Welcome to TradeLink NG — Post your first job & hire verified talent'
        badge = 'Employer Account'
        headline = 'Hire verified Nigerian technicians & digital specialists safely'
        intro = (
            'Welcome aboard! Whether you need an electrician in Lagos or a remote software developer, '
            'TradeLink NG matches your brief with vetted professionals and protects payments in escrow.'
        )
        steps = [
            'Post a trade job or digital gig in under 2 minutes (free to publish).',
            'Review AI-ranked applicants and verify credentials at a glance.',
            'Fund milestones securely — payouts release only when work is approved.',
        ]
        cta_label = 'Post Your First Job'
        cta_url = f'{site_url}{reverse("marketplace:job_create")}'
        secondary_label = 'Post a Digital Gig'
        secondary_url = f'{site_url}{reverse("digital:gig_create")}'
    else:
        subject = 'Welcome to TradeLink NG — Complete your trade profile for AI job matches'
        badge = 'Skilled Artisan'
        headline = 'Start getting matched with verified jobs near you'
        intro = (
            'Your skilled technician account is live. Workers with a complete trade profile, '
            'skills, and work photos get matched up to 3x faster by our AI engine.'
        )
        steps = [
            'Select your primary trade, state, LGA, and years of experience.',
            'Add your skills and at least 2 photos of past work to your portfolio.',
            'Apply to verified openings backed by milestone escrow protection.',
        ]
        cta_label = 'Complete My Profile'
        cta_url = f'{site_url}{reverse("marketplace:dashboard")}'
        secondary_label = 'Browse Open Jobs'
        secondary_url = f'{site_url}{reverse("marketplace:job_list")}'

    return dispatch_engagement_email(
        user,
        campaign_key='welcome_day0',
        category='onboarding_emails',
        subject=subject,
        template_name='emails/welcome_onboarding.html',
        context={
            'badge': badge,
            'headline': headline,
            'intro': intro,
            'steps': steps,
            'cta_label': cta_label,
            'cta_url': cta_url,
            'secondary_label': secondary_label,
            'secondary_url': secondary_url,
        },
        unique_once=True,
        respect_global_cap=False,
    )


# ──────────────────────────────────────────────────────────────────────────────
#  2. DAY 2 & DAY 5 ONBOARDING DRIP
# ──────────────────────────────────────────────────────────────────────────────

def _is_user_nin_verified(user) -> bool:
    vp = getattr(user, 'verification_profile', None)
    return bool(vp and getattr(vp, 'nin_verified', False))


def send_onboarding_nudge(user, *, step: str = 'day2') -> bool:
    """
    Send Day 2 activation nudge or Day 5 trust/discovery email, skipping users
    who already completed the milestone.
    """
    account_type = getattr(user, 'account_type', 'worker')
    site_url = _site_url()

    if step == 'day2':
        if account_type == 'digital_worker':
            profile = getattr(user, 'digital_worker_profile', None)
            if not profile:
                return False
            from digital_skills.models import CVUpload
            has_cv = CVUpload.objects.filter(worker=profile, status=CVUpload.Status.DONE).exists()
            if has_cv and profile.profile_completion >= 70:
                return False
            subject = 'Quick tip: Let our CV OCR find 70%+ digital gigs for you'
            headline = 'Save time — upload your CV in 30 seconds'
            body = (
                f'Your digital profile is currently {profile.profile_completion}% complete. '
                'Uploading a PDF, DOCX, or scan of your CV fills your skills automatically and unlocks '
                '70%+ AI gig recommendations directly on your dashboard.'
            )
            highlights = [
                'Supports PDF, Word (.docx), and clear CV photos.',
                'Only strong 70%+ matching gigs appear in your AI Job Matches.',
            ]
            cta_label = 'Upload CV Now'
            cta_url = f'{site_url}{reverse("digital:cv_upload")}'
        elif account_type == 'employer':
            employer = getattr(user, 'employer_profile', None)
            if not employer:
                return False
            has_posts = employer.jobs.exists() or employer.digital_gigs.exists()
            if has_posts:
                return False
            subject = 'Ready to hire? Post your first job in 2 minutes on TradeLink NG'
            headline = 'Get matched with verified Nigerian professionals today'
            body = (
                'You have not published a job or digital gig yet. Publish your project brief for free '
                'and let our AI rank qualified workers and digital specialists for you.'
            )
            highlights = [
                'Zero upfront posting fees.',
                'Escrow milestone protection ensures you only pay for approved work.',
            ]
            cta_label = 'Post a Job Now'
            cta_url = f'{site_url}{reverse("marketplace:job_create")}'
        else:
            profile = getattr(user, 'worker_profile', None)
            if not profile or profile.profile_completion >= 70:
                return False
            subject = f'Finish your profile ({profile.profile_completion}%) to unlock AI job matches'
            headline = 'Complete your technician profile so employers can find you'
            body = (
                f'Your profile is {profile.profile_completion}% complete. Adding your skills, bio, '
                'and location allows our matching engine to alert you whenever nearby jobs go live.'
            )
            highlights = [
                'Workers with complete profiles receive significantly more invites.',
                'Showcase up to 6 work photos in your portfolio.',
            ]
            cta_label = 'Finish My Profile'
            cta_url = f'{site_url}{reverse("marketplace:dashboard")}'

        return dispatch_engagement_email(
            user,
            campaign_key='onboarding_day2',
            category='onboarding_emails',
            subject=subject,
            template_name='emails/nudge_reengagement.html',
            context={
                'eyebrow': 'Getting Started · Day 2',
                'headline': headline,
                'body': body,
                'highlights': highlights,
                'cta_label': cta_label,
                'cta_url': cta_url,
            },
            unique_once=True,
        )

    # Day 5: Trust / Verification & Discovery
    is_verified = _is_user_nin_verified(user)
    if account_type == 'employer':
        from jobs.models import WorkerProfile
        worker_count = WorkerProfile.objects.filter(is_verified=True).count()
        subject = 'Hire faster: Explore verified technicians & digital talent on TradeLink NG'
        headline = 'Vetted professionals ready for your next project'
        body = (
            f'Browse {worker_count:,}+ verified technicians and skilled digital professionals across Nigeria. '
            'Shortlist candidates with transparent ratings, portfolios, and AI fit scores.'
        )
        highlights = [
            'Review verified trade artisans and digital freelancers in one place.',
            'Protect project budgets with TradeLink NG escrow milestones.',
        ]
        cta_label = 'Browse Digital Talent & Trades'
        cta_url = f'{site_url}{reverse("marketplace:trade_list")}'
    elif not is_verified:
        subject = 'Stand out to employers — Get your Verified Badge on TradeLink NG'
        headline = 'Verified profiles win trust and get hired faster'
        body = (
            'Completing identity verification earns you a Verified badge on your profile and applications, '
            'giving employers and clients confidence to hire you first.'
        )
        highlights = [
            'Verified status signals reliability in AI match rankings.',
            'Quick, secure verification flow from your dashboard.',
        ]
        cta_label = 'Verify My Account'
        cta_url = f'{site_url}{reverse("verification:status")}'
    else:
        subject = 'Fresh openings waiting for you on TradeLink NG'
        headline = 'Discover new jobs & gigs matching your skills'
        body = (
            'Your account is verified and ready! Check today’s newest active postings and send early '
            'applications before slots fill up.'
        )
        highlights = ['Early applicants are up to 2x more likely to be shortlisted.']
        target = reverse('digital:gig_list') if account_type == 'digital_worker' else reverse('marketplace:job_list')
        cta_label = 'Explore Open Roles'
        cta_url = f'{site_url}{target}'

    return dispatch_engagement_email(
        user,
        campaign_key='onboarding_day5',
        category='onboarding_emails',
        subject=subject,
        template_name='emails/nudge_reengagement.html',
        context={
            'eyebrow': 'Getting Started · Day 5',
            'headline': headline,
            'body': body,
            'highlights': highlights,
            'cta_label': cta_label,
            'cta_url': cta_url,
        },
        unique_once=True,
    )


# ──────────────────────────────────────────────────────────────────────────────
#  3. CV OCR RESULTS & DIGITAL AI GIG MATCH ALERTS (>= 70%)
# ──────────────────────────────────────────────────────────────────────────────

def send_cv_ocr_match_email(worker_profile, recommended_gigs: List[dict], *, cv_upload_id: str = '') -> bool:
    """Email digital worker immediately when CV OCR produces >= 70% gig matches."""
    if not recommended_gigs:
        return False

    qualified = [g for g in recommended_gigs if float(g.get('score', 0)) >= 0.70 or int(g.get('score_pct', 0)) >= 70]
    if not qualified:
        return False

    site_url = _site_url()
    top_items = [
        {
            **g,
            'gig_url': f'{site_url}/digital/gigs/{g["gig_id"]}/',
        }
        for g in qualified[:6]
    ]
    count = len(qualified)
    subject = f'CV Scanned: {count} digital gig{"s" if count != 1 else ""} matched at 70%+ on TradeLink NG'

    return dispatch_engagement_email(
        worker_profile.user,
        campaign_key='cv_ocr_matches',
        category='match_alerts',
        subject=subject,
        template_name='emails/cv_ocr_matches.html',
        context={
            'headline': f'We found {count} gig{"s" if count != 1 else ""} matching your CV at 70%+',
            'total_count': count,
            'gigs': top_items,
            'dashboard_url': f'{site_url}{reverse("digital:dashboard")}',
            'cv_url': f'{site_url}{reverse("digital:cv_upload")}',
        },
        cooldown_days=1,
        context_key=cv_upload_id or timezone.now().strftime('%Y-%m-%d'),
        respect_global_cap=False,
    )


def send_digital_match_email(worker_profile) -> bool:
    """Periodic digital gig AI match alert mirroring artisan CLIP match alerts (score >= 70%)."""
    from digital_skills.service.matching_service import get_top_gigs_queryset_for_worker

    matches = list(get_top_gigs_queryset_for_worker(worker_profile, min_score=0.70)[:5])
    if not matches:
        return False

    site_url = _site_url()
    gigs_payload = []
    for m in matches:
        g = m.gig
        gigs_payload.append({
            'gig_id': str(g.pk),
            'title': g.title,
            'employer_name': g.employer.company_name or g.employer.user.username,
            'category_name': g.category.name if g.category else '',
            'work_type_display': g.get_work_type_display(),
            'state_display': g.get_state_display() if g.state else '',
            'budget_display': g.budget_display,
            'score_pct': m.score_pct,
            'gig_url': f'{site_url}{g.get_absolute_url()}',
        })

    count = len(gigs_payload)
    subject = f'{count} new 70%+ AI digital gig match{"es" if count != 1 else ""} for you'

    return dispatch_engagement_email(
        worker_profile.user,
        campaign_key='digital_match_alert',
        category='match_alerts',
        subject=subject,
        template_name='emails/cv_ocr_matches.html',
        context={
            'headline': f'{count} top digital gig{"s" if count != 1 else ""} matched your skills',
            'total_count': count,
            'gigs': gigs_payload,
            'dashboard_url': f'{site_url}{reverse("digital:dashboard")}',
            'cv_url': f'{site_url}{reverse("digital:worker_matches")}',
        },
        cooldown_days=3,
    )


# ──────────────────────────────────────────────────────────────────────────────
#  4. EMPLOYER DAILY APPLICANT DIGEST
# ──────────────────────────────────────────────────────────────────────────────

def send_employer_applicant_digest(employer_profile) -> bool:
    """Batch unreviewed artisan & digital gig applications from the past 24 hours."""
    from digital_skills.models import DigitalApplication
    from jobs.models import JobApplication

    since = timezone.now() - timedelta(hours=24)
    trade_apps = (
        JobApplication.objects
        .filter(
            job__employer=employer_profile,
            status=JobApplication.Status.PENDING,
            applied_at__gte=since,
        )
        .select_related('job', 'worker__user')
        .order_by('-applied_at')
    )
    digital_apps = (
        DigitalApplication.objects
        .filter(
            gig__employer=employer_profile,
            status=DigitalApplication.Status.PENDING,
            created__gte=since,
        )
        .select_related('gig', 'worker__user')
        .order_by('-created')
    )

    site_url = _site_url()
    grouped: Dict[str, dict] = {}
    total_apps = 0

    for app in trade_apps:
        key = f'job:{app.job_id}'
        total_apps += 1
        entry = grouped.setdefault(key, {
            'title': app.job.title,
            'kind': 'Trade Job',
            'count': 0,
            'review_url': f'{site_url}{reverse("marketplace:employer_applicants", kwargs={"pk": app.job_id})}',
        })
        entry['count'] += 1

    for app in digital_apps:
        key = f'gig:{app.gig_id}'
        total_apps += 1
        entry = grouped.setdefault(key, {
            'title': app.gig.title,
            'kind': 'Digital Gig',
            'count': 0,
            'review_url': f'{site_url}{reverse("digital:gig_applicants", kwargs={"pk": app.gig_id})}',
        })
        entry['count'] += 1

    if total_apps == 0:
        return False

    day_key = timezone.now().strftime('%Y-%m-%d')
    subject = f'You have {total_apps} new applicant{"s" if total_apps != 1 else ""} awaiting review on TradeLink NG'

    return dispatch_engagement_email(
        employer_profile.user,
        campaign_key='employer_applicant_digest',
        category='employer_digests',
        subject=subject,
        template_name='emails/employer_applicant_digest.html',
        context={
            'total_apps': total_apps,
            'groups': list(grouped.values())[:10],
            'dashboard_url': f'{site_url}{reverse("marketplace:employer_dashboard")}',
        },
        cooldown_days=1,
        context_key=day_key,
        respect_global_cap=False,
    )


# ──────────────────────────────────────────────────────────────────────────────
#  5. WEEKLY PERSONALIZED DIGEST & WIN-BACK RE-ENGAGEMENT
# ──────────────────────────────────────────────────────────────────────────────

def _latest_blog_highlight(site_url: str) -> Optional[dict]:
    try:
        from blog.models import Post
        pub_status = getattr(Post.Status, 'PUBLISHED', 'published')
        post = Post.objects.filter(status=pub_status).order_by('-published_at', '-created').first()
        if post:
            return {
                'title': post.title,
                'excerpt': post.excerpt or '',
                'url': f'{site_url}{post.get_absolute_url()}',
            }
    except Exception:
        pass
    return None


def send_weekly_digest_for_user(user) -> bool:
    """Curate up to 5 active local jobs or digital gigs tailored to user role/location."""
    from digital_skills.models import DigitalGig
    from jobs.models import Job

    today = timezone.now().date()
    site_url = _site_url()
    account_type = getattr(user, 'account_type', 'worker')
    items: List[dict] = []
    heading = 'Top Active Opportunities This Week'
    browse_url = f'{site_url}{reverse("marketplace:job_list")}'

    if account_type == 'digital_worker':
        profile = getattr(user, 'digital_worker_profile', None)
        qs = (
            DigitalGig.objects.filter(status=DigitalGig.Status.ACTIVE)
            .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
            .select_related('category', 'employer')
        )
        if profile and profile.primary_category_id:
            cat_qs = qs.filter(category_id=profile.primary_category_id)
            if cat_qs.exists():
                qs = cat_qs
        if profile and profile.state:
            qs = qs.filter(Q(work_type=DigitalGig.WorkType.REMOTE) | Q(state=profile.state))
        for g in qs.order_by('-created')[:5]:
            items.append({
                'title': g.title,
                'meta': f'{g.get_work_type_display()} · {g.budget_display}',
                'url': f'{site_url}{g.get_absolute_url()}',
            })
        heading = 'This Week’s Top Digital Gigs For You'
        browse_url = f'{site_url}{reverse("digital:gig_list")}'
    elif account_type == 'employer':
        employer = getattr(user, 'employer_profile', None)
        qs = Job.objects.filter(status=Job.Status.ACTIVE).filter(
            Q(deadline__isnull=True) | Q(deadline__gte=today)
        )
        if employer and employer.state:
            st_qs = qs.filter(state=employer.state)
            if st_qs.exists():
                qs = st_qs
        for j in qs.order_by('-created')[:5]:
            items.append({
                'title': j.title,
                'meta': f'{j.get_state_display()} · {j.get_job_type_display()}',
                'url': f'{site_url}{j.get_absolute_url()}',
            })
        heading = 'Hiring Market Snapshot & Active Projects Near You'
        browse_url = f'{site_url}{reverse("marketplace:job_create")}'
    else:
        profile = getattr(user, 'worker_profile', None)
        qs = (
            Job.objects.filter(status=Job.Status.ACTIVE)
            .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
            .select_related('trade_category', 'employer')
        )
        if profile and profile.trade_category_id:
            cat_qs = qs.filter(trade_category_id=profile.trade_category_id)
            if cat_qs.exists():
                qs = cat_qs
        if profile and profile.state:
            st_qs = qs.filter(state=profile.state)
            if st_qs.exists():
                qs = st_qs
        for j in qs.order_by('-created')[:5]:
            loc = ', '.join(filter(None, [j.lga, j.get_state_display()])) or 'Nigeria'
            items.append({
                'title': j.title,
                'meta': f'{loc} · {j.get_pay_type_display()}',
                'url': f'{site_url}{j.get_absolute_url()}',
            })
        heading = 'This Week’s Top Skilled Trade Jobs'

    if not items:
        return False

    iso = timezone.now().isocalendar()
    week_key = f'{iso.year}-W{iso.week:02d}'
    subject = f'Your TradeLink NG Weekly Digest ({len(items)} fresh picks)'

    return dispatch_engagement_email(
        user,
        campaign_key='weekly_digest',
        category='weekly_digest',
        subject=subject,
        template_name='emails/weekly_digest.html',
        context={
            'heading': heading,
            'items': items,
            'browse_url': browse_url,
            'blog_post': _latest_blog_highlight(site_url),
        },
        cooldown_days=6,
        context_key=week_key,
    )


def send_winback_email(user, *, tier: str = '14d') -> bool:
    """Re-engage inactive users (14+ or 30+ days since last_login) with real counts."""
    from digital_skills.models import DigitalGig
    from jobs.models import Job

    campaign_key = f'winback_{tier}'
    anchor = user.last_login or user.date_joined
    account_type = getattr(user, 'account_type', 'worker')
    site_url = _site_url()

    if account_type == 'digital_worker':
        new_count = DigitalGig.objects.filter(
            status=DigitalGig.Status.ACTIVE,
            created__gte=anchor,
        ).count()
        if new_count == 0:
            return False
        subject = f'{new_count} new digital gig{"s" if new_count != 1 else ""} posted since your last visit'
        headline = 'Digital clients are hiring right now on TradeLink NG'
        body = (
            f'Since your last visit, {new_count} new digital gig{"s" if new_count != 1 else ""} '
            'have gone live. Check your AI Job Matches or upload an updated CV to stay ranked.'
        )
        cta_label = 'View AI Job Matches'
        cta_url = f'{site_url}{reverse("digital:dashboard")}'
    elif account_type == 'employer':
        from jobs.models import WorkerProfile
        verified_count = WorkerProfile.objects.filter(is_verified=True).count()
        subject = 'Need skilled hands for your next project? Verified talent is ready'
        headline = 'Hire verified artisans & digital experts with escrow safety'
        body = (
            f'TradeLink NG now connects you with {verified_count:,}+ verified technicians and vetted '
            'digital workers ready to deliver quality work across Nigeria.'
        )
        cta_label = 'Post a New Job'
        cta_url = f'{site_url}{reverse("marketplace:job_create")}'
    else:
        new_count = Job.objects.filter(
            status=Job.Status.ACTIVE,
            created__gte=anchor,
        ).count()
        if new_count == 0:
            return False
        subject = f'{new_count} new skilled trade job{"s" if new_count != 1 else ""} posted on TradeLink NG'
        headline = 'New trade opportunities are open in your region'
        body = (
            f'{new_count} new job{"s" if new_count != 1 else ""} went live since you were last here. '
            'Sign in to view matched openings and apply directly.'
        )
        cta_label = 'Check Open Jobs'
        cta_url = f'{site_url}{reverse("marketplace:job_list")}'

    return dispatch_engagement_email(
        user,
        campaign_key=campaign_key,
        category='reengagement_emails',
        subject=subject,
        template_name='emails/nudge_reengagement.html',
        context={
            'eyebrow': 'We Missed You · TradeLink NG',
            'headline': headline,
            'body': body,
            'highlights': [
                'Safe milestone-based escrow payments.',
                'AI matching ranks active profiles higher in employer searches.',
            ],
            'cta_label': cta_label,
            'cta_url': cta_url,
        },
        cooldown_days=28 if tier == '30d' else 13,
    )
