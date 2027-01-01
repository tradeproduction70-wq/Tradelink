"""
digital_skills/tasks.py
=======================
Celery tasks for async AI embedding computation and hybrid match scoring
in the digital_skills app. Mirrors jobs/tasks.py.

Task chain
──────────
  compute_digital_worker_embedding_task(worker_id)
      ├─ compute_digital_worker_embedding()
      ├─ recompute_profile_completion()
      └─ compute_digital_matches_for_worker_task.delay(worker_id)
             └─ compute_digital_matches_for_worker()

  compute_digital_gig_embedding_task(gig_id)
      ├─ compute_digital_gig_embedding()
      └─ compute_digital_matches_for_gig_task.delay(gig_id)
             └─ compute_digital_matches_for_gig()
"""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
#  EMBEDDING TASKS
# ──────────────────────────────────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    retry_jitter=True,
)
def compute_digital_worker_embedding_task(self, worker_id: str) -> None:
    """
    Encode a DigitalWorkerProfile's text (768-dim) and persist text_embedding.
    Chains profile completion update + compute_digital_matches_for_worker_task.
    """
    from digital_skills.service.matching_service import (
        compute_digital_worker_embedding,
        recompute_profile_completion,
    )

    logger.info('Task: compute_digital_worker_embedding for %s', worker_id)
    success = compute_digital_worker_embedding(worker_id)
    if success:
        recompute_profile_completion(worker_id)
        compute_digital_matches_for_worker_task.delay(worker_id)


@shared_task(
    bind=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    retry_jitter=True,
)
def compute_digital_gig_embedding_task(self, gig_id: str) -> None:
    """
    Encode a DigitalGig's text (768-dim) and persist text_embedding.
    Chains compute_digital_matches_for_gig_task.
    """
    from digital_skills.service.matching_service import compute_digital_gig_embedding

    logger.info('Task: compute_digital_gig_embedding for %s', gig_id)
    success = compute_digital_gig_embedding(gig_id)
    if success:
        compute_digital_matches_for_gig_task.delay(gig_id)


# ──────────────────────────────────────────────────────────────────────────────
#  MATCHING TASKS
# ──────────────────────────────────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
)
def compute_digital_matches_for_worker_task(self, worker_id: str) -> None:
    """Compute DigitalMatchScore rows between a worker and all active gigs."""
    from digital_skills.service.matching_service import compute_digital_matches_for_worker

    logger.info('Task: compute_digital_matches_for_worker for %s', worker_id)
    count = compute_digital_matches_for_worker(worker_id)
    logger.info(
        'Task: compute_digital_matches_for_worker — %d rows written for %s',
        count, worker_id,
    )


@shared_task(
    bind=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
)
def compute_digital_matches_for_gig_task(self, gig_id: str) -> None:
    """Compute DigitalMatchScore rows between an active gig and all embedded workers."""
    from digital_skills.service.matching_service import compute_digital_matches_for_gig

    logger.info('Task: compute_digital_matches_for_gig for %s', gig_id)
    count = compute_digital_matches_for_gig(gig_id)
    logger.info(
        'Task: compute_digital_matches_for_gig — %d rows written for %s',
        count, gig_id,
    )


# ──────────────────────────────────────────────────────────────────────────────
#  PERIODIC / MAINTENANCE TASKS
# ──────────────────────────────────────────────────────────────────────────────

@shared_task(ignore_result=True)
def recompute_all_digital_embeddings_task() -> None:
    """
    Periodic maintenance — re-encodes every digital worker and active gig.
    Scheduled nightly via CELERY_BEAT_SCHEDULE in settings.py.
    """
    from digital_skills.models import DigitalGig, DigitalWorkerProfile

    logger.info('Periodic task: recomputing all digital embeddings.')

    worker_ids = list(DigitalWorkerProfile.objects.values_list('id', flat=True))
    for wid in worker_ids:
        compute_digital_worker_embedding_task.delay(str(wid))

    gig_ids = list(
        DigitalGig.objects.filter(status=DigitalGig.Status.ACTIVE)
        .values_list('id', flat=True)
    )
    for gid in gig_ids:
        compute_digital_gig_embedding_task.delay(str(gid))

    logger.info(
        'Periodic task: queued %d digital worker + %d gig embedding tasks.',
        len(worker_ids), len(gig_ids),
    )


# ──────────────────────────────────────────────────────────────────────────────
#  CV OCR EXTRACTION & RECOMMENDATION TASKS
# ──────────────────────────────────────────────────────────────────────────────

def process_cv_upload(
    cv_upload_id: str,
    file_bytes: bytes = None,
    filename: str = None,
) -> bool:
    """
    Synchronous pipeline executed by `parse_cv_and_recommend_task` (or inline
    when Celery workers are offline):
      1. Read uploaded CV bytes from in-memory buffer (when provided) or storage
      2. Extract text via PyMuPDF / python-docx / RapidOCR / Gemini Vision
      3. Parse structured skills, category, experience, education, links
      4. Score active gigs against CV text & skills for instant recommendations
    """
    from django.utils import timezone
    from digital_skills.models import CVUpload
    from digital_skills.service.cv_ocr_service import (
        extract_text_from_cv_bytes,
        read_cv_file_bytes,
    )
    from digital_skills.service.cv_parser_service import parse_cv_text
    from digital_skills.service.cv_recommender_service import (
        CV_RECOMMEND_MIN_SCORE,
        build_career_recommendations,
        recommend_gigs_from_cv,
    )

    try:
        cv_obj = CVUpload.objects.select_related(
            'worker', 'worker__primary_category', 'worker__user'
        ).get(pk=cv_upload_id)
    except CVUpload.DoesNotExist:
        logger.warning('process_cv_upload: CVUpload %s not found.', cv_upload_id)
        return False

    CVUpload.objects.filter(pk=cv_upload_id).update(
        status=CVUpload.Status.PROCESSING,
        error_msg='',
    )

    try:
        if file_bytes:
            resolved_name = filename or cv_obj.original_filename or 'cv.pdf'
        else:
            file_bytes, resolved_name = read_cv_file_bytes(cv_obj)
        raw_text, extraction_method = extract_text_from_cv_bytes(file_bytes, resolved_name)

        if not raw_text or len(raw_text.strip()) < 20:
            CVUpload.objects.filter(pk=cv_upload_id).update(
                status=CVUpload.Status.FAILED,
                extraction_method=extraction_method,
                raw_text=raw_text or '',
                error_msg=(
                    'Could not extract enough readable text from this file. '
                    'Please upload a clearer PDF, DOCX, or high-resolution image of your CV.'
                ),
            )
            return False

        parsed_data = parse_cv_text(raw_text)
        recommended_gigs = recommend_gigs_from_cv(
            cv_obj.worker,
            parsed_data,
            raw_text,
            limit=None,
            min_score=CV_RECOMMEND_MIN_SCORE,
            sync_to_dashboard=True,
        )
        career_tips = build_career_recommendations(
            cv_obj.worker, parsed_data, recommended_gigs
        )
        parsed_data['recommended_gigs'] = recommended_gigs
        parsed_data['career_tips'] = career_tips

        CVUpload.objects.filter(pk=cv_upload_id).update(
            status=CVUpload.Status.DONE,
            extraction_method=extraction_method,
            raw_text=raw_text,
            parsed_data=parsed_data,
            parsed_at=timezone.now(),
            error_msg='',
        )
        logger.info(
            'process_cv_upload: completed %s via %s (%d recommended gigs).',
            cv_upload_id, extraction_method, len(recommended_gigs),
        )
        if recommended_gigs:
            try:
                from core.tasks import send_cv_ocr_match_email_task
                send_cv_ocr_match_email_task.delay(
                    str(cv_obj.worker_id),
                    recommended_gigs[:6],
                    str(cv_obj.pk),
                )
            except Exception as mail_exc:
                logger.info('Could not queue CV OCR match email for %s: %s', cv_upload_id, mail_exc)
        return True

    except Exception as exc:
        logger.exception('process_cv_upload failed for %s: %s', cv_upload_id, exc)
        CVUpload.objects.filter(pk=cv_upload_id).update(
            status=CVUpload.Status.FAILED,
            error_msg=str(exc)[:500],
        )
        return False


@shared_task(
    bind=True,
    max_retries=2,
    acks_late=True,
    ignore_result=True,
)
def parse_cv_and_recommend_task(self, cv_upload_id: str) -> None:
    """Celery task wrapper for CV OCR extraction, parsing, and gig recommendations."""
    logger.info('Task: parse_cv_and_recommend_task for %s', cv_upload_id)
    process_cv_upload(cv_upload_id)

