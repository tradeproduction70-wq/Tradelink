"""
digital_skills/views.py
=======================
Views for the Digital Skills section of TradeLink NG.

URL namespace: 'digital'

View map
────────
  Public
    DigitalWorkerDirectoryView    GET  /digital/
    DigitalPublicProfileView      GET  /digital/profile/<username>/
    DigitalGigListView            GET  /digital/gigs/
    DigitalGigDetailView          GET  /digital/gigs/<uuid:pk>/

  Auth — digital_worker only
    DigitalProfileSetupView      GET/POST /digital/profile/setup/
    DigitalProfileEditView       GET/POST /digital/profile/edit/
    DigitalPortfolioView         GET/POST /digital/portfolio/
    DigitalPortfolioDeleteView   POST     /digital/portfolio/<uuid:pk>/delete/
    DigitalWorkerDashboardView   GET      /digital/dashboard/
    DigitalApplyView             POST     /digital/gigs/<uuid:pk>/apply/
    DigitalMyApplicationsView    GET      /digital/my-applications/
    DigitalToggleSaveGigView     POST     /digital/gigs/<uuid:pk>/save/

  Auth — employer only
    DigitalGigCreateView         GET/POST /digital/gigs/create/
    DigitalGigEditView           GET/POST /digital/gigs/<uuid:pk>/edit/
    DigitalGigDeleteView         POST     /digital/gigs/<uuid:pk>/delete/
    DigitalGigApplicantsView     GET      /digital/gigs/<uuid:pk>/applicants/
    DigitalApplicationActionView POST     /digital/applications/<uuid:pk>/action/
"""

import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import Avg, Case, Count, F, FloatField, Q, Value, When
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import ListView

from verification.decorators import EmployerVerificationRequiredMixin

from .models import (
    CVUpload,
    DigitalSkillCategory,
    DigitalSubSkill,
    DigitalWorkerProfile,
    DigitalPortfolioItem,
    DigitalGig,
    DigitalApplication,
    SavedDigitalGig,
    DigitalWorkerReview,
    DigitalMatchScore,
)
from .forms import (
    CVApplyProfileForm,
    CVUploadForm,
    DigitalWorkerProfileForm,
    DigitalPortfolioItemForm,
    DigitalGigForm,
    DigitalApplicationForm,
)

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
#  MIXINS
# ──────────────────────────────────────────────────────────────────────────────

class DigitalWorkerRequiredMixin(LoginRequiredMixin):
    """Only users with account_type == 'digital_worker' may access this view."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.user.account_type != 'digital_worker':
            messages.warning(
                request,
                'This section is only available to Digital Skilled Worker accounts.',
            )
            pk = kwargs.get('pk')
            if pk:
                return redirect('digital:gig_detail', pk=pk)
            return redirect('home')
        return super().dispatch(request, *args, **kwargs)

    @property
    def digital_profile(self) -> DigitalWorkerProfile:
        profile, _ = DigitalWorkerProfile.objects.get_or_create(
            user=self.request.user
        )
        return profile


class EmployerRequiredMixin(LoginRequiredMixin):
    """Only users with account_type == 'employer' may post/manage gigs."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.user.account_type != 'employer':
            messages.warning(request, 'Only employer accounts can post gigs.')
            return redirect('digital:gig_list')
        if not hasattr(request.user, 'employer_profile'):
            messages.warning(request, 'Please complete your employer profile first.')
            return redirect('marketplace:employer_profile_edit')
        return super().dispatch(request, *args, **kwargs)

    @property
    def employer_profile(self):
        return self.request.user.employer_profile


# ──────────────────────────────────────────────────────────────────────────────
#  PUBLIC VIEWS
# ──────────────────────────────────────────────────────────────────────────────

class DigitalWorkerDirectoryView(View):
    """
    Public directory of digital workers.
    Searchable by category, sub-skill, location, and free text.
    """
    template_name = 'digital_skills/directory.html'

    def get(self, request):
        qs = DigitalWorkerProfile.objects.select_related(
            'user', 'primary_category'
        ).prefetch_related('sub_skills').filter(
            profile_completion__gte=30,
        ).order_by('-is_featured', '-profile_completion', '-created')

        # ── Filters ──────────────────────────────────────────────────────
        category_slug = request.GET.get('category', '').strip()
        sub_skill_slug = request.GET.get('sub_skill', '').strip()
        state          = request.GET.get('state', '').strip()
        q              = request.GET.get('q', '').strip()
        availability   = request.GET.get('availability', '').strip()
        experience     = request.GET.get('experience', '').strip()

        if category_slug:
            qs = qs.filter(primary_category__slug=category_slug)
        if sub_skill_slug:
            qs = qs.filter(sub_skills__slug=sub_skill_slug)
        if state:
            qs = qs.filter(state=state)
        if availability:
            qs = qs.filter(availability=availability)
        if experience:
            qs = qs.filter(experience_level=experience)
        if q:
            qs = qs.filter(
                Q(headline__icontains=q) |
                Q(bio__icontains=q) |
                Q(user__username__icontains=q) |
                Q(primary_category__name__icontains=q) |
                Q(sub_skills__name__icontains=q)
            ).distinct()

        paginator = Paginator(qs, 20)
        page      = paginator.get_page(request.GET.get('page', 1))

        return render(request, self.template_name, {
            'page_obj':   page,
            'categories': DigitalSkillCategory.objects.filter(is_active=True).order_by('display_order'),
            'q':           q,
            'canonical_url': f'{request.scheme}://{request.get_host()}{request.path}',
            'is_search_filtered': bool(q or state or availability or experience),
            'filters': {
                'category_slug': category_slug,
                'sub_skill_slug': sub_skill_slug,
                'state':         state,
                'availability':  availability,
                'experience':    experience,
            },
        })


class DigitalPublicProfileView(View):
    """Public profile page for a digital worker."""
    template_name = 'digital_skills/public_profile.html'

    def get(self, request, username):
        profile = get_object_or_404(
            DigitalWorkerProfile.objects.select_related(
                'user', 'primary_category'
            ).prefetch_related('sub_skills', 'portfolio_items'),
            user__username=username,
        )
        reviews = DigitalWorkerReview.objects.filter(
            worker=profile, is_public=True
        ).select_related('reviewer').order_by('-created')[:10]

        avg_rating = reviews.aggregate(avg=Avg('rating'))['avg']
        from core.seo import abs_url, breadcrumb_ld, get_base_url, worker_profile_ld
        base_url = get_base_url(request)
        canonical_url = abs_url(profile.get_absolute_url(), base_url)
        avg_val = round(avg_rating, 1) if avg_rating else None
        display_name = profile.user.get_full_name() or profile.user.username

        return render(request, self.template_name, {
            'profile':    profile,
            'reviews':    reviews,
            'avg_rating': avg_val,
            'can_contact': request.user.is_authenticated,
            'canonical_url': canonical_url,
            'structured_data': [
                worker_profile_ld(
                    profile, canonical_url, base_url,
                    avg_rating=avg_val, review_count=reviews.count(), is_digital=True,
                ),
                breadcrumb_ld([
                    ('Home', '/'),
                    ('Digital Skills', '/digital/'),
                    (display_name, profile.get_absolute_url()),
                ], base_url),
            ],
        })


class DigitalGigListView(View):
    """
    Public gig board — all active digital gigs.
    Uses semantic AI search when a text query `q` is entered, with automatic
    icontains fallback, and displays AI match badges for signed-in digital workers.
    """
    template_name = 'digital_skills/gigs/gig_list.html'

    def get(self, request):
        from digital_skills.service.search_service import (
            reorder_gigs_by_scores,
            semantic_digital_gig_search,
        )

        today = timezone.now().date()
        base_qs = (
            DigitalGig.objects.filter(status=DigitalGig.Status.ACTIVE)
            .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
            .select_related('employer', 'category')
            .prefetch_related('required_sub_skills')
        )

        category_slug = request.GET.get('category', '').strip()
        work_type     = request.GET.get('work_type', '').strip()
        state         = request.GET.get('state', '').strip()
        q             = request.GET.get('q', '').strip()

        filtered_qs = base_qs
        if category_slug:
            filtered_qs = filtered_qs.filter(category__slug=category_slug)
        if work_type:
            filtered_qs = filtered_qs.filter(work_type=work_type)
        if state:
            filtered_qs = filtered_qs.filter(state=state)

        used_semantic = False
        if q:
            filtered_pks = list(filtered_qs.values_list('pk', flat=True))
            ranked = semantic_digital_gig_search(query=q, gig_pks=filtered_pks)

            if ranked:
                used_semantic = True
                ranked_pks = {pk for pk, _ in ranked}
                semantic_qs = reorder_gigs_by_scores(filtered_qs, ranked)
                keyword_only_qs = (
                    filtered_qs
                    .exclude(pk__in=ranked_pks)
                    .filter(
                        Q(title__icontains=q) |
                        Q(description__icontains=q) |
                        Q(category__name__icontains=q) |
                        Q(required_sub_skills__name__icontains=q)
                    )
                    .order_by('-created')
                )
                ordered_pks = (
                    list(semantic_qs.values_list('pk', flat=True)) +
                    list(keyword_only_qs.values_list('pk', flat=True))
                )
                if ordered_pks:
                    ordering = Case(
                        *[When(pk=pk, then=Value(float(pos))) for pos, pk in enumerate(ordered_pks)],
                        default=Value(float(len(ordered_pks))),
                        output_field=FloatField(),
                    )
                    qs = (
                        base_qs.filter(pk__in=ordered_pks)
                        .annotate(final_rank=ordering)
                        .order_by('final_rank')
                    )
                else:
                    qs = filtered_qs.none()
            else:
                qs = filtered_qs.filter(
                    Q(title__icontains=q) |
                    Q(description__icontains=q) |
                    Q(category__name__icontains=q) |
                    Q(required_sub_skills__name__icontains=q)
                ).distinct().order_by('-created')
        else:
            qs = filtered_qs.order_by('-created')

        paginator = Paginator(qs, 15)
        page      = paginator.get_page(request.GET.get('page', 1))

        # Saved gig PKs for authenticated users
        saved_pks = set()
        if request.user.is_authenticated:
            saved_pks = set(
                SavedDigitalGig.objects.filter(user=request.user)
                .values_list('gig_id', flat=True)
            )

        # AI match scores for authenticated digital workers (>= 60%)
        match_scores = {}
        if request.user.is_authenticated and request.user.account_type == 'digital_worker':
            try:
                dwp = request.user.digital_worker_profile
                page_gig_ids = [g.pk for g in page.object_list]
                for ms in DigitalMatchScore.objects.filter(
                    worker=dwp, gig_id__in=page_gig_ids, score__gte=0.60,
                ).values('gig_id', 'score'):
                    match_scores[str(ms['gig_id'])] = round(ms['score'] * 100)
                for gig in page.object_list:
                    gig.ai_match_pct = match_scores.get(str(gig.pk))
            except Exception:
                pass

        return render(request, self.template_name, {
            'page_obj':          page,
            'categories':        DigitalSkillCategory.objects.filter(is_active=True),
            'saved_pks':         saved_pks,
            'match_scores':      match_scores,
            'used_semantic':     used_semantic,
            'q':                 q,
            'canonical_url':     f'{request.scheme}://{request.get_host()}{request.path}',
            'is_search_filtered': bool(q or work_type or state),
            'selected_category': category_slug,
            'work_type':         work_type,
            'filters': {
                'category_slug': category_slug,
                'work_type':     work_type,
                'state':         state,
            },
        })


class DigitalGigDetailView(View):
    """Detail page for a single digital gig."""
    template_name = 'digital_skills/gigs/gig_detail.html'

    def get(self, request, pk=None, slug=None):
        lookup = {'pk': pk} if pk is not None else {'slug': slug}
        gig = get_object_or_404(
            DigitalGig.objects.select_related('employer', 'category')
                              .prefetch_related('required_sub_skills'),
            **lookup,
        )
        # Increment views
        DigitalGig.objects.filter(pk=gig.pk).update(views_count=F('views_count') + 1)

        has_applied    = False
        application    = None
        is_saved       = False
        ai_match_score = None   # int 0–100 when >= 60%, matching artisan behaviour
        match_obj      = None
        is_owner       = False

        if request.user.is_authenticated:
            if request.user.account_type == 'digital_worker':
                try:
                    dwp = request.user.digital_worker_profile
                    application = DigitalApplication.objects.filter(
                        gig=gig, worker=dwp
                    ).first()
                    has_applied = application is not None
                    match_obj = DigitalMatchScore.objects.filter(
                        worker=dwp, gig=gig
                    ).first()
                    if match_obj and match_obj.score >= 0.60:
                        ai_match_score = round(match_obj.score * 100)
                except DigitalWorkerProfile.DoesNotExist:
                    pass
            elif request.user.account_type == 'employer' and hasattr(request.user, 'employer_profile'):
                is_owner = (gig.employer_id == request.user.employer_profile.pk)
            is_saved = SavedDigitalGig.objects.filter(user=request.user, gig=gig).exists()

        # Employer-side preview: top workers by match score for gig owner
        top_workers = []
        if is_owner:
            top_workers = list(
                DigitalMatchScore.objects
                .filter(gig=gig, score__gte=0.60)
                .select_related('worker', 'worker__user', 'worker__primary_category')
                .order_by('-score')[:6]
            )

        from django.utils.html import strip_tags
        from django.utils.text import Truncator
        from core.seo import (
            abs_url,
            breadcrumb_ld,
            default_og_image_url,
            digital_gig_posting_ld,
            get_base_url,
        )
        base_url = get_base_url(request)
        canonical_url = abs_url(gig.get_absolute_url(), base_url)
        og_image_url = (
            abs_url(gig.image.url, base_url)
            if gig.image
            else default_og_image_url(base_url)
        )
        meta_parts = [gig.employer_display, gig.get_work_type_display()]
        if gig.budget_min or gig.budget_max:
            meta_parts.append(gig.budget_display)
        desc_snippet = Truncator(
            ' '.join(strip_tags(gig.description or '').split())
        ).chars(145)
        og_description = (
            f'{" · ".join(meta_parts)}. {desc_snippet}'
            if desc_snippet
            else ' · '.join(meta_parts)
        )
        share_text = f'{gig.title} ({gig.get_work_type_display()}'
        if gig.budget_min or gig.budget_max:
            share_text += f' · {gig.budget_display}'
        share_text += ') on TradeLink NG'

        crumbs = [('Home', '/'), ('Digital Gigs', '/digital/gigs/')]
        if gig.category:
            crumbs.append((gig.category.name, gig.category.get_absolute_url()))
        crumbs.append((gig.title, gig.get_absolute_url()))

        return render(request, self.template_name, {
            'canonical_url':  canonical_url,
            'og_image_url':   og_image_url,
            'og_description': og_description,
            'share_text':     share_text,
            'structured_data': [
                digital_gig_posting_ld(gig, canonical_url, base_url),
                breadcrumb_ld(crumbs, base_url),
            ],
            'gig':            gig,
            'has_applied':    has_applied,
            'application':    application,
            'is_saved':       is_saved,
            'ai_match_score': ai_match_score,
            'match_score':    ai_match_score,
            'match_obj':      match_obj if (match_obj and match_obj.score >= 0.60) else None,
            'is_owner':       is_owner,
            'top_workers':    top_workers,
            'apply_form':     DigitalApplicationForm() if not has_applied and not gig.is_external else None,
        })

    def post(self, request, pk=None, slug=None):
        """Allow submitting application form directly to the gig detail URL."""
        if pk is None and slug is not None:
            gig = get_object_or_404(DigitalGig, slug=slug)
            pk = gig.pk
        return DigitalApplyView.as_view()(request, pk=pk)


# ──────────────────────────────────────────────────────────────────────────────
#  DIGITAL WORKER VIEWS
# ──────────────────────────────────────────────────────────────────────────────

class DigitalWorkerDashboardView(DigitalWorkerRequiredMixin, View):
    """Dashboard for a logged-in digital worker."""
    template_name = 'digital_skills/dashboard.html'

    def get(self, request):
        from digital_skills.service.cv_recommender_service import (
            CV_RECOMMEND_MIN_SCORE,
            ensure_cv_matches_synced_from_parsed,
        )
        from digital_skills.service.matching_service import get_top_gigs_queryset_for_worker

        profile = self.digital_profile
        cv_upload = CVUpload.objects.filter(worker=profile).first()
        has_cv_done = bool(cv_upload and cv_upload.status == CVUpload.Status.DONE)
        effective_min_score = CV_RECOMMEND_MIN_SCORE if has_cv_done else 0.60

        cv_rec_gig_ids = set()
        if has_cv_done:
            parsed_recs = (cv_upload.parsed_data or {}).get('recommended_gigs') or []
            cv_rec_gig_ids = {
                str(r['gig_id'])
                for r in parsed_recs
                if isinstance(r, dict) and r.get('gig_id') and float(r.get('score', 0)) >= CV_RECOMMEND_MIN_SCORE
            }
            try:
                ensure_cv_matches_synced_from_parsed(profile, cv_upload, min_score=CV_RECOMMEND_MIN_SCORE)
            except Exception as exc:
                logger.warning('Could not backfill CV matches for worker %s: %s', profile.pk, exc)

        recent_apps = DigitalApplication.objects.filter(
            worker=profile
        ).select_related('gig', 'gig__category', 'gig__employer', 'gig__employer__user').order_by('-created')[:10]

        recent_gigs = list(
            DigitalGig.objects.filter(status=DigitalGig.Status.ACTIVE)
            .select_related('category', 'employer', 'employer__user')
            .prefetch_related('required_sub_skills')
            .order_by('-created')[:6]
        )

        # Attach match % badges onto Latest Digital Gigs cards
        if recent_gigs:
            recent_ids = [g.pk for g in recent_gigs]
            recent_scores = {
                str(ms['gig_id']): round(ms['score'] * 100)
                for ms in DigitalMatchScore.objects.filter(
                    worker=profile, gig_id__in=recent_ids, score__gte=effective_min_score,
                ).values('gig_id', 'score')
            }
            for gig in recent_gigs:
                gig.ai_match_pct = recent_scores.get(str(gig.pk))

        portfolio_items = profile.portfolio_items.all().order_by('display_order', '-created')[:6]

        saved_gigs = SavedDigitalGig.objects.filter(
            user=request.user
        ).select_related('gig', 'gig__category').order_by('-created')[:4]

        reviews = profile.reviews.filter(
            is_public=True
        ).select_related('reviewer').order_by('-created')[:5]
        rating_agg = reviews.aggregate(avg=Avg('rating'))
        avg_rating = round(rating_agg['avg'], 1) if rating_agg['avg'] else None
        review_count = reviews.count()

        # ── All AI-matched & CV OCR gigs above threshold (>= 70% when CV is scanned) ──
        top_matches = []
        total_matches_count = 0
        try:
            matches_qs = get_top_gigs_queryset_for_worker(profile, min_score=effective_min_score)
            top_matches = list(matches_qs)
            for match in top_matches:
                match.from_cv_ocr = str(match.gig_id) in cv_rec_gig_ids
            total_matches_count = len(top_matches)
        except Exception:
            pass

        unread_count = 0
        try:
            from jobs.models import Notification
            unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        except Exception:
            pass

        return render(request, self.template_name, {
            'profile':              profile,
            'recent_apps':          recent_apps,
            'recent_gigs':          recent_gigs,
            'top_matches':          top_matches,
            'ai_matches':           top_matches,
            'total_matches_count':  total_matches_count,
            'ai_ready':             (profile.text_embedding is not None) or has_cv_done,
            'ai_min_pct':           round(effective_min_score * 100),
            'has_cv_matches':       bool(cv_rec_gig_ids),
            'portfolio_items':      portfolio_items,
            'saved_gigs':           saved_gigs,
            'reviews':              reviews,
            'avg_rating':           avg_rating,
            'review_count':         review_count,
            'unread_count':         unread_count,
            'has_employer_profile': hasattr(request.user, 'employer_profile'),
            'verification_profile': getattr(request.user, 'verification_profile', None),
            'cv_upload':            cv_upload,
        })


class DigitalWorkerMatchesView(DigitalWorkerRequiredMixin, View):
    """
    GET /digital/matches/
    Full paginated AI gig recommendations for the logged-in digital worker.
    Mirrors jobs.views.WorkerMatchesView.
    """
    template_name = 'digital_skills/matches.html'
    per_page      = 12

    def get(self, request):
        from digital_skills.service.cv_recommender_service import (
            CV_RECOMMEND_MIN_SCORE,
            ensure_cv_matches_synced_from_parsed,
        )
        from digital_skills.service.matching_service import get_top_gigs_queryset_for_worker

        worker = self.digital_profile
        cv_upload = CVUpload.objects.filter(worker=worker).first()
        has_cv_done = bool(cv_upload and cv_upload.status == CVUpload.Status.DONE)
        effective_min_score = CV_RECOMMEND_MIN_SCORE if has_cv_done else 0.60

        cv_rec_gig_ids = set()
        if has_cv_done:
            parsed_recs = (cv_upload.parsed_data or {}).get('recommended_gigs') or []
            cv_rec_gig_ids = {
                str(r['gig_id'])
                for r in parsed_recs
                if isinstance(r, dict) and r.get('gig_id') and float(r.get('score', 0)) >= CV_RECOMMEND_MIN_SCORE
            }
            try:
                ensure_cv_matches_synced_from_parsed(worker, cv_upload, min_score=CV_RECOMMEND_MIN_SCORE)
            except Exception as exc:
                logger.warning('Could not backfill CV matches for worker %s: %s', worker.pk, exc)

        matches_qs = get_top_gigs_queryset_for_worker(worker, min_score=effective_min_score)
        paginator = Paginator(matches_qs, self.per_page)
        page_obj = paginator.get_page(request.GET.get('page'))
        for match in page_obj.object_list:
            match.from_cv_ocr = str(match.gig_id) in cv_rec_gig_ids

        unread_count = 0
        try:
            from jobs.models import Notification
            unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        except Exception:
            pass

        return render(request, self.template_name, {
            'matches':      page_obj,
            'ai_ready':     (worker.text_embedding is not None) or has_cv_done,
            'ai_min_pct':   round(effective_min_score * 100),
            'worker':       worker,
            'profile':      worker,
            'unread_count': unread_count,
        })
        try:
            from jobs.models import Notification
            unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        except Exception:
            pass

        return render(request, self.template_name, {
            'profile':              profile,
            'recent_apps':          recent_apps,
            'recent_gigs':          recent_gigs,
            'ai_matches':           ai_matches,
            'portfolio_items':      portfolio_items,
            'saved_gigs':           saved_gigs,
            'reviews':              reviews,
            'avg_rating':           avg_rating,
            'review_count':         review_count,
            'unread_count':         unread_count,
            'has_employer_profile': hasattr(request.user, 'employer_profile'),
            'verification_profile': getattr(request.user, 'verification_profile', None),
            'cv_upload':            CVUpload.objects.filter(worker=profile).first(),
        })


class DigitalProfileSetupView(DigitalWorkerRequiredMixin, View):
    """Initial profile setup wizard for a new digital worker."""
    template_name = 'digital_skills/profile_setup.html'

    def get(self, request):
        profile = self.digital_profile
        form    = DigitalWorkerProfileForm(instance=profile)
        return render(request, self.template_name, {
            'form':       form,
            'profile':    profile,
            'categories': DigitalSkillCategory.objects.filter(is_active=True).prefetch_related('sub_skills'),
        })

    def post(self, request):
        profile = self.digital_profile
        form    = DigitalWorkerProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, '✅ Your profile has been saved!')
            return redirect('digital:dashboard')
        return render(request, self.template_name, {
            'form':       form,
            'profile':    profile,
            'categories': DigitalSkillCategory.objects.filter(is_active=True).prefetch_related('sub_skills'),
        })


class DigitalProfileEditView(DigitalWorkerRequiredMixin, View):
    """Edit an existing digital worker profile."""
    template_name = 'digital_skills/profile_edit.html'

    def get(self, request):
        profile = self.digital_profile
        form    = DigitalWorkerProfileForm(instance=profile)
        current_sub_skill_ids = list(
            profile.digitalworkersubskill_set.values_list('sub_skill_id', flat=True)
        )
        return render(request, self.template_name, {
            'form':                  form,
            'profile':               profile,
            'categories':            DigitalSkillCategory.objects.filter(is_active=True).prefetch_related('sub_skills'),
            'current_sub_skill_ids': [str(sid) for sid in current_sub_skill_ids],
        })

    def post(self, request):
        profile = self.digital_profile
        form    = DigitalWorkerProfileForm(request.POST, instance=profile)
        if form.is_valid():
            saved_profile = form.save()

            # Sync sub-skills selection
            sub_skill_ids = request.POST.getlist('sub_skills')
            if sub_skill_ids:
                from .models import DigitalWorkerSubSkill, DigitalSubSkill
                valid_skills = DigitalSubSkill.objects.filter(id__in=sub_skill_ids)
                current_map = {str(ws.sub_skill_id): ws for ws in saved_profile.digitalworkersubskill_set.all()}
                selected_ids = {str(s.id) for s in valid_skills}

                # Remove unselected
                for sid, ws in list(current_map.items()):
                    if sid not in selected_ids:
                        ws.delete()

                # Add newly selected
                for skill in valid_skills:
                    if str(skill.id) not in current_map:
                        DigitalWorkerSubSkill.objects.create(worker=saved_profile, sub_skill=skill)
            else:
                # If cleared all
                saved_profile.digitalworkersubskill_set.all().delete()

            # Recalculate profile completion score
            saved_profile.profile_completion = saved_profile.compute_completion()
            saved_profile.save(update_fields=['profile_completion'])

            messages.success(request, '✅ Profile updated successfully.')
            return redirect('digital:public_profile', username=request.user.username)

        current_sub_skill_ids = request.POST.getlist('sub_skills')
        return render(request, self.template_name, {
            'form':                  form,
            'profile':               profile,
            'categories':            DigitalSkillCategory.objects.filter(is_active=True).prefetch_related('sub_skills'),
            'current_sub_skill_ids': [str(sid) for sid in current_sub_skill_ids],
        })


class DigitalSubSkillsAjaxView(View):
    """Returns sub-skills for a given category as JSON (for dynamic form dropdowns)."""

    def get(self, request):
        cat_query = request.GET.get('category', '').strip()
        sub_skills = DigitalSubSkill.objects.filter(is_active=True)
        if cat_query:
            import uuid
            try:
                cat_uuid = uuid.UUID(cat_query)
                sub_skills = sub_skills.filter(category_id=cat_uuid)
            except ValueError:
                sub_skills = sub_skills.filter(category__slug=cat_query)
        return JsonResponse({'sub_skills': list(sub_skills.values('id', 'name', 'slug'))})


class DigitalPortfolioView(DigitalWorkerRequiredMixin, View):
    """List and add portfolio items."""
    template_name = 'digital_skills/portfolio.html'

    def get(self, request):
        items = DigitalPortfolioItem.objects.filter(worker=self.digital_profile).order_by('display_order', '-created')
        form  = DigitalPortfolioItemForm()
        return render(request, self.template_name, {
            'items':           items,
            'portfolio_items': items,
            'form':            form,
            'profile':         self.digital_profile,
        })

    def post(self, request):
        profile = self.digital_profile
        form    = DigitalPortfolioItemForm(request.POST, request.FILES)
        if form.is_valid():
            item        = form.save(commit=False)
            item.worker = profile
            item.save()
            messages.success(request, '✅ Portfolio item added successfully!')
            return redirect('digital:portfolio')
        items = DigitalPortfolioItem.objects.filter(worker=profile).order_by('display_order', '-created')
        return render(request, self.template_name, {
            'items':           items,
            'portfolio_items': items,
            'form':            form,
            'profile':         profile,
        })


class DigitalPortfolioDeleteView(DigitalWorkerRequiredMixin, View):
    def post(self, request, pk):
        item = get_object_or_404(DigitalPortfolioItem, pk=pk, worker=self.digital_profile)
        item.delete()
        messages.success(request, 'Portfolio item removed.')
        return redirect('digital:portfolio')


class DigitalApplyView(DigitalWorkerRequiredMixin, View):
    """Submit an application to a digital gig."""

    def post(self, request, pk):
        gig = get_object_or_404(DigitalGig, pk=pk, status=DigitalGig.Status.ACTIVE)
        if gig.is_external:
            messages.warning(request, 'This is an external job. Please apply via the employer\'s website.')
            return redirect('digital:gig_detail', pk=pk)
        profile = self.digital_profile

        if DigitalApplication.objects.filter(gig=gig, worker=profile).exists():
            messages.warning(request, 'You have already applied to this gig.')
            return redirect('digital:gig_detail', pk=pk)

        form = DigitalApplicationForm(request.POST)
        if form.is_valid():
            match = DigitalMatchScore.objects.filter(gig=gig, worker=profile).first()
            app                = form.save(commit=False)
            app.gig            = gig
            app.worker         = profile
            app.ai_match_score = match.score if match else None
            app.save()

            if match:
                match.is_applied = True
                match.save(update_fields=['is_applied'])

            # Bump applications count
            DigitalGig.objects.filter(pk=pk).update(applications_count=F('applications_count') + 1)
            messages.success(request, '✅ Application submitted! The employer will be in touch.')
            return redirect('digital:gig_detail', pk=pk)

        messages.error(request, 'Please fix the errors in your proposal below.')
        match_obj = DigitalMatchScore.objects.filter(worker=profile, gig=gig).first()
        return render(request, 'digital_skills/gigs/gig_detail.html', {
            'gig':            gig,
            'has_applied':    False,
            'is_saved':       SavedDigitalGig.objects.filter(user=request.user, gig=gig).exists(),
            'ai_match_score': round(match_obj.score * 100) if (match_obj and match_obj.score >= 0.60) else None,
            'match_obj':      match_obj if (match_obj and match_obj.score >= 0.60) else None,
            'apply_form':     form,
        })


class DigitalMyApplicationsView(DigitalWorkerRequiredMixin, View):
    """List all applications submitted by this digital worker, with status filter + pagination."""
    template_name = 'digital_skills/my_applications.html'
    PAGE_SIZE = 10

    def get(self, request):
        status_filter = request.GET.get('status', '').strip()
        qs = DigitalApplication.objects.filter(
            worker=self.digital_profile
        ).select_related('gig', 'gig__category', 'gig__employer', 'gig__employer__user')

        if status_filter:
            qs = qs.filter(status=status_filter)

        qs = qs.order_by('-created')
        paginator   = Paginator(qs, self.PAGE_SIZE)
        page_number = request.GET.get('page', 1)
        page_obj    = paginator.get_page(page_number)

        return render(request, self.template_name, {
            'page_obj':       page_obj,
            'profile':        self.digital_profile,
            'current_status': status_filter,
        })


class DigitalWithdrawApplicationView(DigitalWorkerRequiredMixin, View):
    """Digital worker withdraws a pending application."""

    def post(self, request, pk):
        app = get_object_or_404(
            DigitalApplication,
            pk=pk,
            worker=self.digital_profile,
            status=DigitalApplication.Status.PENDING,
        )
        app.status = DigitalApplication.Status.WITHDRAWN
        app.save(update_fields=['status', 'updated'])
        # Re-open the match row so this gig can re-appear in AI recommendations
        DigitalMatchScore.objects.filter(
            gig=app.gig, worker=self.digital_profile
        ).update(is_applied=False)
        messages.success(request, 'Application withdrawn successfully.')
        return redirect('digital:my_applications')


class DigitalToggleSaveGigView(LoginRequiredMixin, View):
    """AJAX: save / unsave a digital gig."""

    def post(self, request, pk):
        gig  = get_object_or_404(DigitalGig, pk=pk)
        obj, created = SavedDigitalGig.objects.get_or_create(user=request.user, gig=gig)
        if not created:
            obj.delete()
            return JsonResponse({'saved': False})
        return JsonResponse({'saved': True})


# ──────────────────────────────────────────────────────────────────────────────
#  CV UPLOAD, OCR & RECOMMENDATION VIEWS (Digital Worker)
# ──────────────────────────────────────────────────────────────────────────────

def _build_cv_apply_form(profile: DigitalWorkerProfile, cv_upload) -> CVApplyProfileForm:
    """Pre-fill CVApplyProfileForm from parsed_data with safe fallbacks."""
    parsed = (cv_upload.parsed_data if cv_upload else None) or {}
    links = parsed.get('links') or {}
    initial = {
        'headline': parsed.get('headline') or profile.headline,
        'bio': parsed.get('bio') or profile.bio,
        'primary_category': parsed.get('primary_category_id') or profile.primary_category_id,
        'sub_skills': parsed.get('matched_sub_skill_ids') or list(
            profile.sub_skills.values_list('id', flat=True)
        ),
        'experience_level': parsed.get('experience_level') or profile.experience_level,
        'years_experience': parsed.get('years_experience') if parsed.get('years_experience') is not None else profile.years_experience,
        'state': parsed.get('state') or profile.state,
        'portfolio_url': links.get('portfolio_url') or profile.portfolio_url,
        'linkedin_url': links.get('linkedin_url') or profile.linkedin_url,
        'twitter_url': links.get('twitter_url') or profile.twitter_url,
        'whatsapp_number': links.get('whatsapp_number') or profile.whatsapp_number,
    }
    return CVApplyProfileForm(initial=initial)


def _dispatch_cv_processing(
    cv_upload_id: str,
    file_bytes: bytes = None,
    filename: str = None,
) -> bool:
    """
    Queue CV OCR & recommendation in Celery when a worker is listening;
    otherwise run synchronously in-process using the already-uploaded bytes
    (avoiding a redundant remote storage download) so uploads never hang
    in pending state or fail on restricted Cloudinary delivery URLs.
    Returns True if queued asynchronously, False if executed inline.
    """
    from digital_skills.tasks import parse_cv_and_recommend_task, process_cv_upload

    try:
        from technicians.celery import app as celery_app
        if celery_app.control.inspect(timeout=0.35).ping():
            parse_cv_and_recommend_task.delay(cv_upload_id)
            return True
    except Exception as exc:
        logger.info('Celery worker unreachable (%s); processing CV inline.', exc)

    process_cv_upload(cv_upload_id, file_bytes=file_bytes, filename=filename)
    return False


class CVUploadView(DigitalWorkerRequiredMixin, View):
    """GET/POST /digital/cv/upload/ — Upload CV, view OCR extraction & gig recommendations."""
    template_name = 'digital_skills/cv_upload.html'

    def _render_page(self, request, profile, form, apply_form=None):
        cv_upload = CVUpload.objects.filter(worker=profile).first()
        parsed_data = (cv_upload.parsed_data if cv_upload else None) or {}
        recommended_gigs = parsed_data.get('recommended_gigs', [])
        career_tips = parsed_data.get('career_tips', [])
        if cv_upload and cv_upload.status == CVUpload.Status.DONE and apply_form is None:
            apply_form = _build_cv_apply_form(profile, cv_upload)

        return render(request, self.template_name, {
            'profile':          profile,
            'cv_upload':        cv_upload,
            'form':             form,
            'apply_form':       apply_form,
            'parsed_data':      parsed_data,
            'recommended_gigs': recommended_gigs,
            'career_tips':      career_tips,
        })

    def get(self, request):
        return self._render_page(request, self.digital_profile, CVUploadForm())

    def post(self, request):
        profile = self.digital_profile
        form = CVUploadForm(request.POST, request.FILES)
        if not form.is_valid():
            return self._render_page(request, profile, form)

        uploaded = form.cleaned_data['cv_file']
        file_bytes = None
        try:
            file_bytes = uploaded.read()
        except Exception as exc:
            logger.info('Could not pre-read uploaded CV bytes (%s).', exc)
        finally:
            if hasattr(uploaded, 'seek'):
                try:
                    uploaded.seek(0)
                except Exception:
                    pass

        cv_obj, created = CVUpload.objects.get_or_create(
            worker=profile,
            defaults={
                'cv_file': uploaded,
                'original_filename': uploaded.name[:255],
                'status': CVUpload.Status.PENDING,
            },
        )
        if not created:
            old_file = cv_obj.cv_file
            cv_obj.cv_file = uploaded
            cv_obj.original_filename = uploaded.name[:255]
            cv_obj.extraction_method = ''
            cv_obj.status = CVUpload.Status.PENDING
            cv_obj.raw_text = ''
            cv_obj.parsed_data = {}
            cv_obj.applied_to_profile = False
            cv_obj.parsed_at = None
            cv_obj.error_msg = ''
            cv_obj.save()
            if old_file and old_file.name and old_file.name != cv_obj.cv_file.name:
                try:
                    old_file.delete(save=False)
                except Exception:
                    pass

        queued_async = _dispatch_cv_processing(
            str(cv_obj.pk),
            file_bytes=file_bytes,
            filename=uploaded.name,
        )
        if queued_async:
            messages.info(request, 'CV uploaded! Scanning with OCR and generating recommendations...')
        else:
            cv_obj.refresh_from_db()
            if cv_obj.status == CVUpload.Status.DONE:
                messages.success(request, '✅ CV scanned! Review your extracted profile & recommended gigs below.')
            else:
                messages.warning(request, cv_obj.error_msg or 'CV uploaded, but text extraction encountered an issue.')

        return redirect('digital:cv_upload')


class CVUploadStatusView(DigitalWorkerRequiredMixin, View):
    """GET /digital/cv/status/ — AJAX polling endpoint for CV OCR processing progress."""

    def get(self, request):
        cv_upload = CVUpload.objects.filter(worker=self.digital_profile).first()
        if not cv_upload:
            return JsonResponse({'exists': False, 'status': None})

        parsed = cv_upload.parsed_data or {}
        return JsonResponse({
            'exists':             True,
            'status':             cv_upload.status,
            'original_filename':  cv_upload.original_filename,
            'extraction_method':  cv_upload.extraction_method,
            'applied_to_profile': cv_upload.applied_to_profile,
            'error_msg':          cv_upload.error_msg,
            'parsed_data':        parsed,
            'recommended_gigs':   parsed.get('recommended_gigs', []),
        })


class CVApplyProfileView(DigitalWorkerRequiredMixin, View):
    """POST /digital/cv/apply/ — Apply worker-confirmed CV fields to DigitalWorkerProfile."""

    def post(self, request):
        profile = self.digital_profile
        cv_upload = CVUpload.objects.filter(worker=profile).first()
        if not cv_upload or cv_upload.status != CVUpload.Status.DONE:
            messages.warning(request, 'Please upload and process a CV before applying it to your profile.')
            return redirect('digital:cv_upload')

        form = CVApplyProfileForm(request.POST)
        if form.is_valid():
            from digital_skills.service.cv_recommender_service import apply_cv_data_to_profile
            apply_cv_data_to_profile(profile, form.cleaned_data)
            CVUpload.objects.filter(pk=cv_upload.pk).update(applied_to_profile=True)
            messages.success(
                request,
                '✅ Your digital profile has been updated from your CV and AI gig matches refreshed!',
            )
            return redirect('digital:cv_upload')

        messages.error(request, 'Please review the highlighted fields before applying your CV.')
        return CVUploadView()._render_page(request, profile, CVUploadForm(), apply_form=form)


# ──────────────────────────────────────────────────────────────────────────────
#  EMPLOYER VIEWS
# ──────────────────────────────────────────────────────────────────────────────

def _gig_form_context(form, action: str, gig=None, selected_sub_skill_ids=None):
    """Shared context for DigitalGigCreateView and DigitalGigEditView."""
    from django.db.models import Prefetch

    categories = DigitalSkillCategory.objects.filter(is_active=True).order_by(
        'display_order', 'name'
    ).prefetch_related(
        Prefetch(
            'sub_skills',
            queryset=DigitalSubSkill.objects.filter(is_active=True).order_by('name'),
        )
    )
    if selected_sub_skill_ids is None:
        if form.is_bound:
            selected_sub_skill_ids = [str(x) for x in form.data.getlist('required_sub_skills')]
        elif gig is not None:
            selected_sub_skill_ids = [
                str(x) for x in gig.required_sub_skills.values_list('id', flat=True)
            ]
        else:
            selected_sub_skill_ids = []

    return {
        'form':                   form,
        'gig':                    gig,
        'action':                 action,
        'categories':             categories,
        'selected_sub_skill_ids': set(selected_sub_skill_ids),
        'today_iso':              timezone.now().date().isoformat(),
    }


class DigitalGigCreateView(EmployerRequiredMixin, EmployerVerificationRequiredMixin, View):
    """Employer posts a new digital gig."""
    template_name = 'digital_skills/gigs/gig_form.html'

    def get(self, request):
        form = DigitalGigForm()
        return render(request, self.template_name, _gig_form_context(form, 'Create'))

    def post(self, request):
        form = DigitalGigForm(request.POST, request.FILES)
        if form.is_valid():
            gig          = form.save(commit=False)
            gig.employer = self.employer_profile
            gig.save()
            form.save_m2m()
            messages.success(request, '✅ Gig posted! Digital workers can now discover and apply.')
            return redirect('digital:gig_detail', pk=gig.pk)
        return render(request, self.template_name, _gig_form_context(form, 'Create'))


class DigitalGigEditView(EmployerRequiredMixin, View):
    """Employer edits their gig."""
    template_name = 'digital_skills/gigs/gig_form.html'

    def get_gig(self, pk):
        return get_object_or_404(DigitalGig, pk=pk, employer=self.employer_profile)

    def get(self, request, pk):
        gig  = self.get_gig(pk)
        form = DigitalGigForm(instance=gig)
        return render(request, self.template_name, _gig_form_context(form, 'Edit', gig=gig))

    def post(self, request, pk):
        gig  = self.get_gig(pk)
        form = DigitalGigForm(request.POST, request.FILES, instance=gig)
        if form.is_valid():
            form.save()
            messages.success(request, '✅ Gig updated.')
            return redirect('digital:gig_detail', pk=pk)
        return render(request, self.template_name, _gig_form_context(form, 'Edit', gig=gig))


class DigitalGigDeleteView(EmployerRequiredMixin, View):
    def post(self, request, pk):
        gig = get_object_or_404(DigitalGig, pk=pk, employer=self.employer_profile)
        gig.delete()
        messages.success(request, 'Gig deleted.')
        return redirect('digital:gig_list')


class DigitalGigApplicantsView(EmployerRequiredMixin, View):
    """Employer reviews applications for their gig."""
    template_name = 'digital_skills/gigs/gig_applicants.html'

    def get(self, request, pk):
        gig  = get_object_or_404(DigitalGig, pk=pk, employer=self.employer_profile)
        apps = list(
            DigitalApplication.objects.filter(gig=gig).select_related(
                'worker', 'worker__user', 'worker__primary_category'
            ).order_by('-created')
        )

        # Build a map of worker_id → live match_score_pct (>= 60% or snapshot)
        worker_ids = [a.worker_id for a in apps]
        score_map  = {}
        if worker_ids:
            for ms in DigitalMatchScore.objects.filter(
                gig=gig, worker_id__in=worker_ids
            ).values('worker_id', 'score'):
                if ms['score'] is not None and ms['score'] >= 0.60:
                    score_map[str(ms['worker_id'])] = round(ms['score'] * 100)

        for app in apps:
            snap = app.ai_match_pct if (app.ai_match_score is not None and app.ai_match_score >= 0.60) else None
            app.match_pct = snap if snap is not None else score_map.get(str(app.worker_id))

        return render(request, self.template_name, {
            'gig':          gig,
            'applications': apps,
            'score_map':    score_map,
        })


class DigitalGigMatchesView(EmployerRequiredMixin, View):
    """
    GET /digital/gigs/<uuid:pk>/matches/
    Shows AI-recommended digital workers for a specific gig, ordered by score.
    Mirrors jobs.views.JobMatchesView.
    """
    template_name = 'digital_skills/gigs/gig_matches.html'
    per_page      = 12

    def get(self, request, pk):
        gig = get_object_or_404(
            DigitalGig.objects.select_related('category'),
            pk=pk,
            employer=self.employer_profile,
        )
        matches = (
            DigitalMatchScore.objects.filter(gig=gig, score__gte=0.60)
            .select_related('worker__user', 'worker__primary_category')
            .prefetch_related('worker__sub_skills')
            .order_by('-score')
        )
        paginator = Paginator(matches, self.per_page)

        unread_count = 0
        try:
            from jobs.models import Notification
            unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        except Exception:
            pass

        return render(request, self.template_name, {
            'gig':          gig,
            'matches':      paginator.get_page(request.GET.get('page')),
            'ai_ready':     gig.text_embedding is not None,
            'unread_count': unread_count,
        })


class DigitalEmployerGigsView(EmployerRequiredMixin, View):
    """
    GET /digital/my-gigs/
    Employer's digital gigs management hub with links to Applicants and AI Matches.
    """
    template_name = 'digital_skills/gigs/employer_gigs.html'

    def get(self, request):
        gigs = (
            DigitalGig.objects.filter(employer=self.employer_profile)
            .select_related('category')
            .annotate(
                matched_workers_count=Count(
                    'match_scores',
                    filter=Q(match_scores__score__gte=0.60),
                    distinct=True,
                )
            )
            .order_by('-created')
        )
        paginator = Paginator(gigs, 12)
        return render(request, self.template_name, {
            'page_obj': paginator.get_page(request.GET.get('page')),
        })


class DigitalApplicationActionView(EmployerRequiredMixin, View):
    """Employer shortlists / rejects / hires an applicant."""

    def post(self, request, pk):
        app    = get_object_or_404(DigitalApplication, pk=pk,
                                    gig__employer=self.employer_profile)
        action = request.POST.get('action', '').strip()
        note   = request.POST.get('employer_note', '').strip()

        status_map = {
            'shortlist': DigitalApplication.Status.SHORTLISTED,
            'reject':    DigitalApplication.Status.REJECTED,
            'hire':      DigitalApplication.Status.HIRED,
        }

        if action not in status_map:
            messages.error(request, 'Invalid action.')
            return redirect('digital:gig_applicants', pk=app.gig.pk)

        app.status        = status_map[action]
        app.employer_note = note
        app.save(update_fields=['status', 'employer_note', 'updated'])

        if action == 'hire':
            from .models import DigitalContract
            contract, created = DigitalContract.objects.get_or_create(
                application=app,
                defaults={
                    'gig': app.gig,
                    'employer': self.employer_profile,
                    'worker': app.worker,
                    'title': app.gig.title,
                    'status': DigitalContract.Status.ACTIVE,
                },
            )
            messages.success(
                request,
                f'Hired! An escrow contract has been opened for "{app.gig.title}".',
            )
            return redirect('digital:contract_detail', pk=contract.pk)

        messages.success(request, f'Application marked as {app.get_status_display()}.')
        return redirect('digital:gig_applicants', pk=app.gig.pk)


class DigitalCategoryLandingView(View):
    """
    GET /digital/hire/<slug:category_slug>/
    GET /digital/hire/<slug:category_slug>/<slug:state_slug>/
    Programmatic SEO landing page for hiring digital workers & browsing gigs
    in a specific digital discipline (and optional Nigerian state).
    """
    template_name = 'digital_skills/category_landing.html'

    def get(self, request, category_slug, state_slug=None):
        from django.http import Http404
        from jobs.models import NIGERIAN_STATES
        from core.seo import abs_url, breadcrumb_ld, get_base_url

        category = get_object_or_404(DigitalSkillCategory, slug=category_slug, is_active=True)
        state_map = dict(NIGERIAN_STATES)
        state_name = ''
        if state_slug:
            if state_slug not in state_map:
                raise Http404('State not found')
            state_name = state_map[state_slug]

        today = timezone.now().date()
        workers_qs = (
            DigitalWorkerProfile.objects.filter(
                primary_category=category,
                profile_completion__gte=30,
            )
            .select_related('user', 'primary_category')
            .prefetch_related('sub_skills')
        )
        gigs_qs = (
            DigitalGig.objects.filter(
                category=category,
                status=DigitalGig.Status.ACTIVE,
            )
            .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
            .select_related('employer', 'category')
            .prefetch_related('required_sub_skills')
        )
        if state_slug:
            workers_qs = workers_qs.filter(Q(state=state_slug) | Q(remote_ok=True))
            gigs_qs = gigs_qs.filter(Q(state=state_slug) | Q(work_type=DigitalGig.WorkType.REMOTE))

        workers = list(workers_qs.order_by('-is_featured', '-profile_completion')[:12])
        gigs = list(gigs_qs.order_by('-created')[:12])
        sub_skills = list(category.sub_skills.filter(is_active=True).order_by('name'))

        is_thin = not workers and not gigs
        base_url = get_base_url(request)
        canonical_url = abs_url(request.path, base_url)
        crumbs = [
            ('Home', '/'),
            ('Digital Skills', '/digital/'),
            (category.name, category.get_absolute_url()),
        ]
        if state_slug:
            crumbs.append((state_name, request.path))

        return render(request, self.template_name, {
            'category':      category,
            'state_slug':    state_slug or '',
            'state_name':    state_name,
            'workers':       workers,
            'gigs':          gigs,
            'sub_skills':    sub_skills,
            'is_thin':       is_thin,
            'top_states':    NIGERIAN_STATES[:12],
            'canonical_url': canonical_url,
            'structured_data': [breadcrumb_ld(crumbs, base_url)],
        })
