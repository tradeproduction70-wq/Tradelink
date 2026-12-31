"""
digital_skills/service/cv_recommender_service.py
================================================
Generates gig & career recommendations from a parsed CV at a strict 70%
confidence threshold and synchronises all qualified OCR matches into
DigitalMatchScore so they appear directly in the user's Dashboard AI Job Matches.
"""

import logging
from typing import Dict, List, Optional, Tuple

from django.db.models import Avg, Q
from django.utils import timezone

logger = logging.getLogger(__name__)

CV_RECOMMEND_MIN_SCORE = 0.70


def _build_cv_ai_text(parsed_data: dict, raw_text: str) -> str:
    """
    Build clean, high-signal semantic text from structured CV fields rather than
    raw OCR noise, preventing contact/referee boilerplate from diluting matches.
    """
    parts: List[str] = []
    if parsed_data.get('primary_category_name'):
        parts.append(parsed_data['primary_category_name'])
    skill_names = [s.get('name', '') for s in parsed_data.get('matched_sub_skills', []) if s.get('name')]
    skill_names.extend(parsed_data.get('unmatched_skills', []))
    if skill_names:
        parts.append(', '.join(skill_names))
    if parsed_data.get('headline'):
        parts.append(parsed_data['headline'])
    if parsed_data.get('bio'):
        parts.append(parsed_data['bio'])

    exp_roles = [e.get('role', '').strip() for e in parsed_data.get('experience', []) if e.get('role')]
    if exp_roles:
        parts.append('; '.join(exp_roles[:4]))

    edu_degrees = [e.get('degree', '').strip() for e in parsed_data.get('education', []) if e.get('degree')]
    if edu_degrees:
        parts.append('; '.join(edu_degrees[:2]))

    if not parts and raw_text:
        parts.append(' '.join(raw_text.split())[:800])
    return '. '.join(filter(None, parts))


def sync_cv_matches_to_dashboard(
    worker_profile,
    score_rows: List[Tuple[str, object, bool]],
    *,
    min_score: float = CV_RECOMMEND_MIN_SCORE,
) -> int:
    """
    Persist qualified OCR gig matches (>= 70%) into DigitalMatchScore so every
    CV recommendation surfaces in Dashboard AI Job Matches & /digital/matches/.
    """
    from digital_skills.models import DigitalMatchScore
    from digital_skills.service.matching_service import _upsert_match_scores

    matched_ids = [gid for gid, _res, _applied in score_rows]

    # Clean up unapplied stale CV matches below the 70% threshold (and replace older
    # CV-only matches when worker profile embedding is not yet built).
    stale_qs = DigitalMatchScore.objects.filter(worker=worker_profile, is_applied=False)
    if worker_profile.text_embedding is None:
        if matched_ids:
            stale_qs.exclude(gig_id__in=matched_ids).delete()
        else:
            stale_qs.delete()
    else:
        stale_qs.filter(score__lt=min_score).delete()

    if not score_rows:
        return 0

    return _upsert_match_scores(
        filter_kwargs={
            'worker_id': str(worker_profile.pk),
            'gig_id__in': matched_ids,
        },
        key_field='gig_id',
        rows_to_persist=score_rows,
    )


def ensure_cv_matches_synced_from_parsed(worker_profile, cv_upload, min_score: float = CV_RECOMMEND_MIN_SCORE) -> None:
    """
    Backfill DigitalMatchScore rows if a completed CVUpload already holds
    recommended_gigs (>= 70%) that are missing from DigitalMatchScore.
    """
    from digital_skills.models import DigitalApplication, DigitalGig, DigitalMatchScore
    from digital_skills.service.scoring_engine import DigitalHybridScoreResult

    if not cv_upload or not getattr(cv_upload, 'parsed_data', None):
        return
    recs = [
        r for r in (cv_upload.parsed_data.get('recommended_gigs') or [])
        if isinstance(r, dict) and r.get('gig_id') and float(r.get('score', 0.0)) >= min_score
    ]
    if not recs:
        return

    rec_gig_ids = [str(r['gig_id']) for r in recs]
    existing_ids = set(
        str(gid)
        for gid in DigitalMatchScore.objects.filter(
            worker=worker_profile, gig_id__in=rec_gig_ids,
        ).values_list('gig_id', flat=True)
    )
    missing = [r for r in recs if str(r['gig_id']) not in existing_ids]
    if not missing:
        return

    active_ids = set(
        str(gid)
        for gid in DigitalGig.objects.filter(
            pk__in=[r['gig_id'] for r in missing],
            status=DigitalGig.Status.ACTIVE,
        ).values_list('id', flat=True)
    )
    applied_ids = set(
        str(gid)
        for gid in DigitalApplication.objects.filter(
            worker=worker_profile, gig_id__in=list(active_ids),
        ).exclude(status=DigitalApplication.Status.WITHDRAWN).values_list('gig_id', flat=True)
    )

    rows_to_sync: List[Tuple[str, object, bool]] = []
    for r in missing:
        gid = str(r['gig_id'])
        if gid not in active_ids:
            continue
        score_val = max(min_score, min(1.0, float(r.get('score', min_score))))
        res = DigitalHybridScoreResult(
            score=round(score_val, 6),
            text_score=round(float(r.get('text_pct', 70)) / 100.0, 6),
            skill_score=round(float(r.get('skill_pct', 70)) / 100.0, 6),
            location_score=round(float(r.get('location_pct', 70)) / 100.0, 6),
            experience_score=0.80,
            rating_score=0.50,
            verification_bonus=0.0,
        )
        rows_to_sync.append((gid, res, gid in applied_ids))

    if rows_to_sync:
        sync_cv_matches_to_dashboard(worker_profile, rows_to_sync, min_score=min_score)


def recommend_gigs_from_cv(
    worker_profile,
    parsed_data: dict,
    raw_text: str,
    limit: Optional[int] = None,
    min_score: float = CV_RECOMMEND_MIN_SCORE,
    sync_to_dashboard: bool = True,
) -> List[dict]:
    """
    Score all active, non-expired DigitalGigs against the CV's extracted skills,
    category, location, experience level, and semantic text, retaining every gig
    at or above `min_score` (default 70%) and syncing them to Dashboard AI Job Matches.
    """
    from digital_skills.models import (
        DigitalApplication,
        DigitalGig,
        DigitalWorkerReview,
    )
    from digital_skills.service.matching_service import (
        _compute_text_similarities,
        _get_gig_subskill_map,
        _get_nin_verified_user_ids,
    )
    from digital_skills.service.scoring_engine import (
        DigitalScoringInputs,
        compute_digital_hybrid_score,
    )
    from jobs.service.text_encoder import text_encoder

    ai_text = _build_cv_ai_text(parsed_data, raw_text)
    if not ai_text.strip():
        if sync_to_dashboard:
            sync_cv_matches_to_dashboard(worker_profile, [], min_score=min_score)
        return []

    today = timezone.now().date()
    active_qs = (
        DigitalGig.objects
        .filter(status=DigitalGig.Status.ACTIVE)
        .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
        .select_related('category', 'employer', 'employer__user')
        .prefetch_related('required_sub_skills')
    )

    cv_vec = text_encoder.encode(ai_text)

    # Score embedded gigs efficiently, AND include any unembedded active gigs via batch encoding
    embedded_qs = active_qs.filter(text_embedding__isnull=False)
    embedded_rows = list(embedded_qs.values(
        'id', 'title', 'text_embedding', 'category_id',
        'work_type', 'state', 'budget_max', 'budget_type',
        'budget_min', 'external_url',
    ))
    unembedded_objs = list(active_qs.filter(text_embedding__isnull=True)[:100])

    gigs: List[dict] = []
    text_scores: List[float] = []

    if embedded_rows:
        gigs.extend(embedded_rows)
        text_scores.extend(_compute_text_similarities(embedded_qs, cv_vec, embedded_rows))

    if unembedded_objs:
        gig_texts = [g.get_ai_input_text() for g in unembedded_objs]
        gig_vecs = text_encoder.encode_batch(gig_texts)
        unembedded_scores = [float(s) for s in text_encoder.batch_cosine_similarity(cv_vec, gig_vecs)]
        gigs.extend([
            {
                'id': g.id,
                'title': g.title,
                'category_id': g.category_id,
                'work_type': g.work_type,
                'state': g.state,
                'budget_max': g.budget_max,
                'budget_min': g.budget_min,
                'budget_type': g.budget_type,
                'external_url': g.external_url,
            }
            for g in unembedded_objs
        ])
        text_scores.extend(unembedded_scores)

    if not gigs:
        if sync_to_dashboard:
            sync_cv_matches_to_dashboard(worker_profile, [], min_score=min_score)
        return []

    gig_ids = [str(g['id']) for g in gigs]
    gig_obj_map = {
        str(g.id): g
        for g in active_qs.filter(pk__in=gig_ids)
    }
    gig_subskills_map = _get_gig_subskill_map(gig_ids)

    cv_subskill_ids = frozenset(str(sid) for sid in parsed_data.get('matched_sub_skill_ids', []))
    profile_subskill_ids = frozenset(
        str(sid) for sid in worker_profile.sub_skills.values_list('id', flat=True)
    )
    effective_subskills = cv_subskill_ids | profile_subskill_ids
    effective_cat_id = parsed_data.get('primary_category_id') or (
        str(worker_profile.primary_category_id) if worker_profile.primary_category_id else None
    )
    effective_state = parsed_data.get('state') or worker_profile.state or ''
    effective_exp = parsed_data.get('experience_level') or worker_profile.experience_level or 'entry'

    avg_rating = (
        DigitalWorkerReview.objects
        .filter(worker=worker_profile, is_public=True)
        .aggregate(avg=Avg('rating'))
        .get('avg')
    )
    is_verified = worker_profile.is_verified or (
        str(worker_profile.user_id) in _get_nin_verified_user_ids([str(worker_profile.user_id)])
    )
    applied_gig_ids = frozenset(
        str(gid)
        for gid in DigitalApplication.objects
        .filter(worker=worker_profile)
        .exclude(status=DigitalApplication.Status.WITHDRAWN)
        .values_list('gig_id', flat=True)
    )

    scored: List[dict] = []
    score_rows_for_db: List[Tuple[str, object, bool]] = []

    for gig_data, text_score in zip(gigs, text_scores):
        gid = str(gig_data['id'])
        if gid in applied_gig_ids:
            continue

        gig_obj = gig_obj_map.get(gid)
        if not gig_obj:
            continue

        inputs = DigitalScoringInputs(
            text_similarity=text_score,
            worker_category_id=str(effective_cat_id) if effective_cat_id else None,
            gig_category_id=str(gig_data['category_id']) if gig_data['category_id'] else None,
            worker_subskill_ids=effective_subskills,
            gig_required_subskill_ids=gig_subskills_map.get(gid, frozenset()),
            work_type=gig_data['work_type'] or 'remote',
            worker_remote_ok=worker_profile.remote_ok,
            worker_state=effective_state,
            gig_state=gig_data['state'] or '',
            worker_experience_level=effective_exp,
            gig_budget_max=float(gig_data['budget_max']) if gig_data['budget_max'] is not None else None,
            gig_budget_type=gig_data['budget_type'] or 'fixed',
            avg_rating=avg_rating,
            is_verified=is_verified,
        )
        res = compute_digital_hybrid_score(inputs)
        if res.score < min_score:
            continue

        matched_gig_skills = [
            ss.name
            for ss in gig_obj.required_sub_skills.all()
            if str(ss.id) in effective_subskills
        ]

        score_rows_for_db.append((gid, res, False))
        scored.append({
            'gig_id': gid,
            'title': gig_obj.title,
            'employer_name': gig_obj.employer_display,
            'category_name': gig_obj.category.name if gig_obj.category else '',
            'work_type_display': gig_obj.get_work_type_display(),
            'state_display': gig_obj.get_state_display() if gig_obj.state else '',
            'budget_display': gig_obj.budget_display,
            'is_external': gig_obj.is_external,
            'score': res.score,
            'score_pct': round(res.score * 100),
            'text_pct': round(res.text_score * 100),
            'skill_pct': round(res.skill_score * 100),
            'location_pct': round(res.location_score * 100),
            'matched_skills': matched_gig_skills,
        })

    scored.sort(key=lambda item: item['score'], reverse=True)
    if limit is not None:
        scored = scored[:limit]
        keep_ids = {item['gig_id'] for item in scored}
        score_rows_for_db = [row for row in score_rows_for_db if row[0] in keep_ids]

    if sync_to_dashboard:
        sync_cv_matches_to_dashboard(worker_profile, score_rows_for_db, min_score=min_score)

    return scored


def build_career_recommendations(worker_profile, parsed_data: dict, recommended_gigs: List[dict]) -> List[dict]:
    """
    Build tailored actionable next steps for a graduate or digital worker
    based on gaps between their CV and platform profile.
    """
    tips: List[dict] = []

    if parsed_data.get('is_graduate') and parsed_data.get('experience_level') == 'entry':
        tips.append({
            'icon': 'fas fa-graduation-cap',
            'title': 'Graduate Launch Tip',
            'text': 'Your CV highlights academic/graduate training. Pair it with 1–2 sample portfolio projects to win entry-level and junior gigs faster.',
        })

    if not worker_profile.portfolio_url and not (parsed_data.get('links') or {}).get('portfolio_url'):
        tips.append({
            'icon': 'fas fa-folder-open',
            'title': 'Add a Portfolio Link',
            'text': 'No GitHub, Behance, or live portfolio URL was detected. Adding work samples boosts employer trust and profile completion.',
        })

    if parsed_data.get('unmatched_skills'):
        extra = ', '.join(parsed_data['unmatched_skills'][:4])
        tips.append({
            'icon': 'fas fa-tags',
            'title': 'Highlight Niche Tools in Your Bio',
            'text': f'Your CV mentions {extra}. Applying your CV bio ensures our semantic AI engine matches you on those tools too.',
        })

    if not recommended_gigs:
        tips.append({
            'icon': 'fas fa-compass',
            'title': 'No 70%+ Gig Match Yet',
            'text': 'Only strong 70%+ CV matches are recommended here. Review your extracted skills and apply your CV to your profile to catch new gigs as they go live.',
        })

    return tips[:3]


def apply_cv_data_to_profile(worker_profile, cleaned_data: Dict) -> None:
    """
    Persist worker-confirmed CV fields onto DigitalWorkerProfile, sync sub-skills,
    and trigger AI embedding + match recomputation.
    """
    from digital_skills.models import DigitalSubSkill, DigitalWorkerSubSkill
    from digital_skills.service.matching_service import (
        compute_digital_matches_for_worker,
        compute_digital_worker_embedding,
    )

    update_fields = []

    for field in (
        'headline',
        'bio',
        'primary_category',
        'experience_level',
        'years_experience',
        'state',
        'portfolio_url',
        'linkedin_url',
        'twitter_url',
        'whatsapp_number',
    ):
        if field in cleaned_data:
            val = cleaned_data[field]
            if val not in (None, ''):
                setattr(worker_profile, field, val)
                update_fields.append(field)

    if update_fields:
        worker_profile.save(update_fields=update_fields + ['updated'])

    sub_skill_ids = cleaned_data.get('sub_skills')
    if sub_skill_ids:
        valid_skills = DigitalSubSkill.objects.filter(id__in=sub_skill_ids, is_active=True)
        for skill in valid_skills:
            DigitalWorkerSubSkill.objects.get_or_create(worker=worker_profile, sub_skill=skill)

    worker_profile.profile_completion = worker_profile.compute_completion()
    worker_profile.save(update_fields=['profile_completion'])

    # Recompute AI embedding and match scores (prefer Celery if worker is active, else inline)
    try:
        from technicians.celery import app as celery_app
        from digital_skills.tasks import compute_digital_worker_embedding_task
        workers_alive = False
        try:
            workers_alive = bool(celery_app.control.inspect(timeout=0.35).ping())
        except Exception:
            workers_alive = False

        if workers_alive:
            compute_digital_worker_embedding_task.delay(str(worker_profile.pk))
        else:
            if compute_digital_worker_embedding(str(worker_profile.pk)):
                compute_digital_matches_for_worker(str(worker_profile.pk))
    except Exception as exc:
        logger.warning('Inline AI match refresh after CV apply failed: %s', exc)
