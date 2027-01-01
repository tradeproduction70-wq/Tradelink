"""
digital_skills/tests.py
=======================
Tests for Digital Skills AI job matching:
  - Scoring engine weights and component calculations
  - Worker & gig text embedding generation + persistence
  - Hybrid match computation (worker-anchored & gig-anchored)
  - Signals firing on DigitalWorkerProfile, DigitalWorkerSubSkill, DigitalGig, M2M
  - Semantic gig search (NumPy fallback path) + queryset ordering
  - End-to-end views: /digital/dashboard/, /digital/matches/, /digital/gigs/,
    /digital/gigs/<pk>/, /digital/gigs/<pk>/apply/, /digital/gigs/<pk>/matches/,
    /digital/gigs/<pk>/applicants/, /digital/my-gigs/
"""

from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from digital_skills.forms import CVUploadForm
from digital_skills.models import (
    CVUpload,
    DigitalApplication,
    DigitalGig,
    DigitalMatchScore,
    DigitalSkillCategory,
    DigitalSubSkill,
    DigitalWorkerProfile,
    DigitalWorkerReview,
    DigitalWorkerSubSkill,
)
from digital_skills.service.matching_service import (
    compute_digital_gig_embedding,
    compute_digital_matches_for_gig,
    compute_digital_matches_for_worker,
    compute_digital_worker_embedding,
    get_top_gigs_for_worker,
    get_top_workers_for_gig,
)
from digital_skills.service.scoring_engine import (
    EXPERIENCE_WEIGHT,
    LOCATION_WEIGHT,
    RATING_WEIGHT,
    SKILL_WEIGHT,
    TEXT_WEIGHT,
    VERIFICATION_WEIGHT,
    DigitalScoringInputs,
    compute_digital_hybrid_score,
    score_experience,
    score_location,
    score_rating,
    score_skills,
    score_verification,
)
from digital_skills.service.search_service import (
    reorder_gigs_by_scores,
    semantic_digital_gig_search,
)
from jobs.models import EmployerProfile

User = get_user_model()
EMBEDDING_DIM = 768


class DigitalScoringEngineTests(TestCase):

    def test_weights_sum_to_one(self):
        total = (
            TEXT_WEIGHT
            + SKILL_WEIGHT
            + LOCATION_WEIGHT
            + EXPERIENCE_WEIGHT
            + RATING_WEIGHT
            + VERIFICATION_WEIGHT
        )
        self.assertAlmostEqual(total, 1.0, places=5)

    def test_score_skills_same_category_and_overlap(self):
        s = score_skills(
            'cat-1', 'cat-1',
            frozenset({'s1', 's2'}),
            frozenset({'s1', 's2'}),
        )
        self.assertAlmostEqual(s, 1.0)

        s_partial = score_skills(
            'cat-1', 'cat-2',
            frozenset({'s1'}),
            frozenset({'s1', 's2'}),
        )
        self.assertAlmostEqual(s_partial, 0.25)

    def test_score_location_modes(self):
        self.assertEqual(score_location('remote', True, 'lagos', 'abuja'), 1.0)
        self.assertEqual(score_location('remote', False, 'lagos', 'abuja'), 0.5)
        self.assertEqual(score_location('onsite', True, 'lagos', 'lagos'), 1.0)
        self.assertEqual(score_location('onsite', True, 'lagos', 'kano'), 0.0)
        self.assertEqual(score_location('hybrid', True, 'abuja', 'lagos'), 0.7)

    def test_score_experience_and_trust(self):
        self.assertGreater(score_experience('expert', 400_000, 'fixed'), 0.9)
        self.assertEqual(score_rating(None), 0.5)
        self.assertEqual(score_rating(5.0), 1.0)
        self.assertEqual(score_verification(True), 1.0)
        self.assertEqual(score_verification(False), 0.0)

    def test_compute_digital_hybrid_score_clamped(self):
        res = compute_digital_hybrid_score(DigitalScoringInputs(
            text_similarity=0.85,
            worker_category_id='c1',
            gig_category_id='c1',
            worker_subskill_ids=frozenset({'s1'}),
            gig_required_subskill_ids=frozenset({'s1'}),
            work_type='remote',
            worker_remote_ok=True,
            worker_experience_level='experienced',
            avg_rating=5.0,
            is_verified=True,
        ))
        self.assertTrue(0.85 <= res.score <= 1.0)
        self.assertEqual(res.skill_score, 1.0)
        self.assertEqual(res.location_score, 1.0)


class DigitalMatchingFlowTests(TestCase):

    def setUp(self):
        self.cat_web = DigitalSkillCategory.objects.create(
            name='Web Development', slug='web-dev-test', ai_context='web developer',
        )
        self.skill_react = DigitalSubSkill.objects.create(
            category=self.cat_web, name='React / Next.js', slug='react-nextjs',
        )
        with patch('digital_skills.tasks.compute_digital_worker_embedding_task.delay'):
            with patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay'):
                self.worker_user = User.objects.create_user(
                    username='dw_test', email='dw@test.ng', password='pass',
                    account_type='digital_worker',
                )
                self.worker = self.worker_user.digital_worker_profile
                self.worker.primary_category = self.cat_web
                self.worker.headline = 'Senior React & Django Developer'
                self.worker.bio = '6 years building fintech dashboards and APIs in Nigeria.'
                self.worker.experience_level = DigitalWorkerProfile.ExperienceLevel.EXPERIENCED
                self.worker.years_experience = 6
                self.worker.state = 'lagos'
                self.worker.is_verified = True
                self.worker.save()
                DigitalWorkerSubSkill.objects.create(worker=self.worker, sub_skill=self.skill_react)

                self.emp_user = User.objects.create_user(
                    username='emp_test', email='emp@test.ng', password='pass',
                    account_type='employer',
                )
                self.employer, _ = EmployerProfile.objects.update_or_create(
                    user=self.emp_user,
                    defaults={'company_name': 'Lagos FinTech', 'state': 'lagos'},
                )
                self.gig = DigitalGig.objects.create(
                    employer=self.employer,
                    title='Build React Analytics Portal',
                    description='Looking for an experienced React developer for a dashboard.',
                    category=self.cat_web,
                    work_type=DigitalGig.WorkType.REMOTE,
                    budget_type=DigitalGig.BudgetType.FIXED,
                    budget_min=Decimal('150000.00'),
                    budget_max=Decimal('300000.00'),
                    status=DigitalGig.Status.ACTIVE,
                )
                self.gig.required_sub_skills.add(self.skill_react)

    @patch('jobs.service.text_encoder.text_encoder.encode', return_value=[0.2] * EMBEDDING_DIM)
    def test_embedding_and_bidirectional_matching(self, _):
        self.assertTrue(compute_digital_worker_embedding(str(self.worker.pk)))
        self.assertTrue(compute_digital_gig_embedding(str(self.gig.pk)))

        self.worker.refresh_from_db()
        self.gig.refresh_from_db()
        self.assertEqual(len(self.worker.text_embedding), EMBEDDING_DIM)
        self.assertEqual(len(self.gig.text_embedding), EMBEDDING_DIM)

        # Add review to verify rating aggregation
        DigitalWorkerReview.objects.create(
            worker=self.worker, reviewer=self.emp_user, gig=self.gig, rating=5,
        )

        w_count = compute_digital_matches_for_worker(str(self.worker.pk))
        self.assertGreaterEqual(w_count, 1)
        ms = DigitalMatchScore.objects.get(worker=self.worker, gig=self.gig)
        self.assertGreaterEqual(ms.score, 0.80)
        self.assertIsNotNone(ms.text_score)
        self.assertEqual(ms.skill_score, 1.0)
        self.assertEqual(ms.rating_score, 1.0)

        g_count = compute_digital_matches_for_gig(str(self.gig.pk))
        self.assertGreaterEqual(g_count, 1)

        top_gigs = get_top_gigs_for_worker(str(self.worker.pk), min_score=0.60)
        self.assertEqual(len(top_gigs), 1)
        top_workers = get_top_workers_for_gig(str(self.gig.pk), min_score=0.60)
        self.assertEqual(len(top_workers), 1)

    @patch('jobs.tasks.encode_search_query_task.apply_async', side_effect=RuntimeError('disabled in unit test'))
    @patch('jobs.service.pgvector_utils.pgvector_cosine_search', return_value=None)
    @patch('jobs.service.text_encoder.text_encoder.encode', return_value=[0.2] * EMBEDDING_DIM)
    def test_semantic_search_and_views(self, _, __, ___):
        unit_vec = [0.2] * EMBEDDING_DIM
        DigitalWorkerProfile.objects.filter(pk=self.worker.pk).update(text_embedding=unit_vec)
        DigitalGig.objects.filter(pk=self.gig.pk).update(text_embedding=unit_vec)
        compute_digital_matches_for_worker(str(self.worker.pk))

        ranked = semantic_digital_gig_search('React dashboard developer')
        self.assertTrue(ranked and ranked[0][0] == self.gig.pk)
        ordered = reorder_gigs_by_scores(DigitalGig.objects.all(), ranked)
        self.assertEqual(ordered.first().pk, self.gig.pk)

        client = Client(HTTP_HOST='127.0.0.1')
        client.force_login(self.worker_user)

        r_dash = client.get(reverse('digital:dashboard'))
        self.assertEqual(r_dash.status_code, 200)
        self.assertContains(r_dash, 'AI Job Matches')
        self.assertContains(r_dash, self.gig.title)

        r_matches = client.get(reverse('digital:worker_matches'))
        self.assertEqual(r_matches.status_code, 200)
        self.assertContains(r_matches, 'Score Breakdown')

        r_list = client.get(reverse('digital:gig_list') + '?q=React+developer')
        self.assertEqual(r_list.status_code, 200)
        self.assertContains(r_list, 'Match')

        r_detail = client.get(reverse('digital:gig_detail', kwargs={'pk': self.gig.pk}))
        self.assertEqual(r_detail.status_code, 200)
        self.assertContains(r_detail, 'Your AI Match')

        # Apply and verify snapshot + is_applied toggle
        r_apply = client.post(
            reverse('digital:apply', kwargs={'pk': self.gig.pk}),
            data={'cover_note': 'I have 6 years of React experience building SaaS apps.', 'proposed_rate': '200000'},
        )
        self.assertEqual(r_apply.status_code, 302)
        app = DigitalApplication.objects.get(gig=self.gig, worker=self.worker)
        self.assertIsNotNone(app.ai_match_score)
        self.assertTrue(DigitalMatchScore.objects.get(gig=self.gig, worker=self.worker).is_applied)

        # Employer views: gig_matches, gig_applicants, employer_gigs
        client.force_login(self.emp_user)
        self.assertEqual(client.get(reverse('digital:employer_gigs')).status_code, 200)
        r_gm = client.get(reverse('digital:gig_matches', kwargs={'pk': self.gig.pk}))
        self.assertEqual(r_gm.status_code, 200)
        self.assertContains(r_gm, 'Already applied')
        r_ga = client.get(reverse('digital:gig_applicants', kwargs={'pk': self.gig.pk}))
        self.assertEqual(r_ga.status_code, 200)
        self.assertContains(r_ga, 'AI Match')

        # Withdraw application and confirm is_applied resets to False
        client.force_login(self.worker_user)
        r_withdraw = client.post(reverse('digital:withdraw_application', kwargs={'pk': app.pk}))
        self.assertEqual(r_withdraw.status_code, 302)
        self.assertFalse(DigitalMatchScore.objects.get(gig=self.gig, worker=self.worker).is_applied)


class DigitalSignalsTests(TestCase):

    def setUp(self):
        self.cat = DigitalSkillCategory.objects.create(name='Design', slug='design-sig-test')
        self.skill = DigitalSubSkill.objects.create(category=self.cat, name='Figma', slug='figma-sig')

    @patch('digital_skills.tasks.compute_digital_worker_embedding_task.delay')
    def test_worker_profile_and_subskill_signals_queue_task(self, mock_delay):
        user = User.objects.create_user(
            username='sig_dw', email='sig_dw@test.ng', password='pass', account_type='digital_worker',
        )
        profile = user.digital_worker_profile
        mock_delay.reset_mock()

        profile.headline = 'Product Designer'
        profile.save()
        self.assertTrue(mock_delay.called)

        mock_delay.reset_mock()
        link = DigitalWorkerSubSkill.objects.create(worker=profile, sub_skill=self.skill)
        mock_delay.assert_called_with(str(profile.pk))

        mock_delay.reset_mock()
        link.delete()
        mock_delay.assert_called_with(str(profile.pk))

    @patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay')
    def test_gig_and_m2m_signals_queue_task(self, mock_delay):
        emp_user = User.objects.create_user(
            username='sig_emp', email='sig_emp@test.ng', password='pass', account_type='employer',
        )
        employer, _ = EmployerProfile.objects.update_or_create(
            user=emp_user,
            defaults={'company_name': 'Signal Co'},
        )

        # Draft gig should not trigger embedding
        gig = DigitalGig.objects.create(
            employer=employer,
            title='Mobile App UI',
            description='Design Figma screens for fintech.',
            category=self.cat,
            status=DigitalGig.Status.DRAFT,
        )
        self.assertFalse(mock_delay.called)

        # Becoming active triggers embedding
        gig.status = DigitalGig.Status.ACTIVE
        gig.save()
        mock_delay.assert_called_with(str(gig.pk))

        # M2M add triggers embedding
        mock_delay.reset_mock()
        gig.required_sub_skills.add(self.skill)
        mock_delay.assert_called_with(str(gig.pk))


class CVUploadOCRAndRecommendationTests(TestCase):

    def setUp(self):
        self.cat_web = DigitalSkillCategory.objects.create(
            name='Web Development', slug='web-dev-cv-test', ai_context='web developer Nigeria',
        )
        self.skill_django = DigitalSubSkill.objects.create(
            category=self.cat_web, name='Django / Python', slug='django-python-cv',
        )
        self.skill_react = DigitalSubSkill.objects.create(
            category=self.cat_web, name='React / Next.js', slug='react-nextjs-cv',
        )
        with patch('digital_skills.tasks.compute_digital_worker_embedding_task.delay'):
            with patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay'):
                self.worker_user = User.objects.create_user(
                    username='cv_grad', email='cv_grad@test.ng', password='pass',
                    account_type='digital_worker',
                )
                self.worker = self.worker_user.digital_worker_profile

                self.emp_user = User.objects.create_user(
                    username='cv_emp', email='cv_emp@test.ng', password='pass',
                    account_type='employer',
                )
                self.employer, _ = EmployerProfile.objects.update_or_create(
                    user=self.emp_user,
                    defaults={'company_name': 'Abuja Labs', 'state': 'fct'},
                )
                self.gig = DigitalGig.objects.create(
                    employer=self.employer,
                    title='Junior Django & React Developer',
                    description='Remote backend & frontend role using Python, Django, and React.',
                    category=self.cat_web,
                    work_type=DigitalGig.WorkType.REMOTE,
                    budget_type=DigitalGig.BudgetType.FIXED,
                    budget_min=Decimal('100000.00'),
                    budget_max=Decimal('200000.00'),
                    status=DigitalGig.Status.ACTIVE,
                    text_embedding=[0.2] * EMBEDDING_DIM,
                )
                self.gig.required_sub_skills.add(self.skill_django, self.skill_react)

    def test_cv_upload_form_validation(self):
        bad_ext = SimpleUploadedFile('resume.txt', b'hello world', content_type='text/plain')
        self.assertFalse(CVUploadForm(files={'cv_file': bad_ext}).is_valid())

        too_big = SimpleUploadedFile('big.pdf', b'0' * (5 * 1024 * 1024 + 1), content_type='application/pdf')
        self.assertFalse(CVUploadForm(files={'cv_file': too_big}).is_valid())

        ok_pdf = SimpleUploadedFile('cv.pdf', b'%PDF-1.4 fake pdf bytes', content_type='application/pdf')
        self.assertTrue(CVUploadForm(files={'cv_file': ok_pdf}).is_valid())

    def test_cv_parser_extracts_graduate_skills_and_location(self):
        from digital_skills.service.cv_parser_service import parse_cv_text

        sample_cv = (
            'Adaobi Okafor — Lagos, Nigeria\n'
            'LinkedIn: https://linkedin.com/in/adaobi-dev\n'
            'GitHub: https://github.com/adaobi-dev\n'
            'Phone: +2348012345678\n\n'
            'Summary:\n'
            'B.Sc Computer Science graduate with 2 years of experience building web apps '
            'with Python, Django, React, and PostgreSQL.\n\n'
            'Education:\n'
            'B.Sc. Computer Science, University of Lagos (2024)\n'
            'NYSC Discharge Certificate (2025)\n'
        )
        with patch('digital_skills.service.cv_parser_service._parse_with_gemini', return_value=None):
            parsed = parse_cv_text(sample_cv)

        self.assertTrue(parsed['is_graduate'])
        self.assertEqual(parsed['state'], 'lagos')
        self.assertEqual(parsed['years_experience'], 2)
        self.assertEqual(parsed['experience_level'], 'entry')
        self.assertEqual(parsed['primary_category_name'], 'Web Development')
        self.assertIn(str(self.skill_django.id), parsed['matched_sub_skill_ids'])
        self.assertEqual(parsed['links']['linkedin_url'], 'https://linkedin.com/in/adaobi-dev')
        self.assertEqual(parsed['links']['portfolio_url'], 'https://github.com/adaobi-dev')

    @patch('jobs.service.text_encoder.text_encoder.encode', return_value=[0.2] * EMBEDDING_DIM)
    @patch('digital_skills.service.cv_parser_service._parse_with_gemini', return_value=None)
    @patch(
        'digital_skills.service.cv_ocr_service.extract_text_from_cv_bytes',
        return_value=(
            'B.Sc Graduate Software Developer in Lagos with 3 years experience in Python, Django, and React. '
            'Portfolio: https://github.com/cvgrad',
            'ocr_rapidocr',
        ),
    )
    def test_cv_upload_view_process_status_and_apply(self, _, __, ___):
        client = Client(HTTP_HOST='127.0.0.1')

        # Employer is blocked from digital worker CV upload
        client.force_login(self.emp_user)
        self.assertEqual(client.get(reverse('digital:cv_upload')).status_code, 302)

        client.force_login(self.worker_user)
        r_get = client.get(reverse('digital:cv_upload'))
        self.assertEqual(r_get.status_code, 200)

        fake_scan = SimpleUploadedFile('scan_cv.png', b'\x89PNG\r\n\x1a\nfake', content_type='image/png')
        with patch('digital_skills.views._dispatch_cv_processing') as mock_dispatch:
            from digital_skills.tasks import process_cv_upload
            mock_dispatch.side_effect = (
                lambda pk, file_bytes=None, filename=None:
                process_cv_upload(pk, file_bytes=file_bytes, filename=filename) and False
            )
            r_post = client.post(reverse('digital:cv_upload'), data={'cv_file': fake_scan})

        self.assertEqual(r_post.status_code, 302)
        cv_obj = CVUpload.objects.get(worker=self.worker)
        self.assertEqual(cv_obj.status, CVUpload.Status.DONE)
        self.assertEqual(cv_obj.extraction_method, 'ocr_rapidocr')
        self.assertTrue(cv_obj.parsed_data.get('recommended_gigs'))

        # Status AJAX endpoint returns JSON with recommendations
        r_status = client.get(reverse('digital:cv_status'))
        self.assertEqual(r_status.status_code, 200)
        payload = r_status.json()
        self.assertEqual(payload['status'], 'done')
        self.assertTrue(len(payload['recommended_gigs']) >= 1)

        # Apply extracted CV details to DigitalWorkerProfile
        with patch('digital_skills.tasks.compute_digital_worker_embedding_task.delay'):
            r_apply = client.post(
                reverse('digital:cv_apply'),
                data={
                    'headline': 'Django & React Developer',
                    'bio': 'Computer Science graduate skilled in Python, Django, and React.',
                    'primary_category': str(self.cat_web.pk),
                    'sub_skills': [str(self.skill_django.pk), str(self.skill_react.pk)],
                    'experience_level': 'mid',
                    'years_experience': '3',
                    'state': 'lagos',
                    'portfolio_url': 'https://github.com/cvgrad',
                },
            )
        self.assertEqual(r_apply.status_code, 302)
        self.worker.refresh_from_db()
        cv_obj.refresh_from_db()
        self.assertTrue(cv_obj.applied_to_profile)
        self.assertEqual(self.worker.headline, 'Django & React Developer')
        self.assertEqual(self.worker.sub_skills.count(), 2)

    def test_ocr_text_cleanup_and_box_confidence_filtering(self):
        from digital_skills.service.cv_ocr_service import (
            _sort_ocr_boxes_reading_order,
            clean_extracted_cv_text,
        )

        noisy = 'Full-\nstack develop-\nment ﬁnancial |\n~ _ *\n• Python & Django'
        cleaned = clean_extracted_cv_text(noisy)
        self.assertIn('Fullstack', cleaned)
        self.assertIn('development', cleaned)
        self.assertIn('financial', cleaned)
        self.assertIn('- Python & Django', cleaned)
        self.assertNotIn('~ _ *', cleaned)

        # Low-confidence box (< 0.58) is dropped; high-confidence boxes keep reading order
        mock_boxes = [
            ([[10, 10], [200, 10], [200, 30], [10, 30]], 'ADAOBI OKAFOR', 0.96),
            ([[10, 60], [200, 60], [200, 80], [10, 80]], '||| ###', 0.31),
            ([[10, 90], [250, 90], [250, 110], [10, 110]], 'Python Developer', 0.92),
        ]
        lines, _ = _sort_ocr_boxes_reading_order(mock_boxes, img_width=800)
        joined = '\n'.join(lines)
        self.assertIn('ADAOBI OKAFOR', joined)
        self.assertIn('Python Developer', joined)
        self.assertNotIn('||| ###', joined)

    def test_cv_parser_ignores_referees_and_social_handle_false_positives(self):
        from digital_skills.service.cv_parser_service import parse_cv_text

        cat_acc = DigitalSkillCategory.objects.create(
            name='Accounting & Finance', slug='acc-fin-cv-test', ai_context='accountant bookkeeper',
        )
        DigitalSubSkill.objects.create(category=cat_acc, name='Bookkeeping', slug='bookkeeping-cv')
        cat_smm = DigitalSkillCategory.objects.create(
            name='Social Media Management', slug='smm-cv-test', ai_context='instagram twitter social media',
        )
        DigitalSubSkill.objects.create(category=cat_smm, name='Twitter / X Management', slug='twitter-x-cv')
        DigitalSubSkill.objects.create(category=cat_smm, name='Instagram Management', slug='instagram-mgmt-cv')

        cv_with_noise = (
            'Chinedu Eze\n'
            'Ibadan, Oyo State\n'
            'Email: chinedu@gmail.com | Twitter: https://twitter.com/chinedu\n'
            'Instagram: https://instagram.com/chinedu | Portfolio: https://github.com/chinedu\n'
            'School Portal: https://futa.edu.ng\n\n'
            'Education:\n'
            'B.Tech Computer Science, Federal University of Technology (2024)\n\n'
            'Skills:\n'
            'Python, Django, React\n\n'
            'Referees:\n'
            'Dr. Musa Danjuma, Head of Accounting & Finance, Bookkeeping Unit\n'
        )
        with patch('digital_skills.service.cv_parser_service._parse_with_gemini', return_value=None):
            parsed = parse_cv_text(cv_with_noise)

        self.assertEqual(parsed['state'], 'oyo')
        self.assertEqual(parsed['primary_category_name'], 'Web Development')
        self.assertEqual(parsed['links']['portfolio_url'], 'https://github.com/chinedu')
        matched_names = {s['name'] for s in parsed['matched_sub_skills']}
        self.assertIn('Django / Python', matched_names)
        self.assertNotIn('Bookkeeping', matched_names)
        self.assertNotIn('Twitter / X Management', matched_names)
        self.assertNotIn('Instagram Management', matched_names)

    def test_cv_ocr_70_percent_threshold_and_all_synced_to_dashboard(self):
        from digital_skills.models import DigitalMatchScore
        from digital_skills.service.cv_recommender_service import CV_RECOMMEND_MIN_SCORE
        from digital_skills.tasks import process_cv_upload

        self.assertEqual(CV_RECOMMEND_MIN_SCORE, 0.70)

        # Add an unrelated low-scoring gig (< 70%) plus 6 more high-match Web gigs (7 total >= 70%)
        cat_other = DigitalSkillCategory.objects.create(
            name='Bookkeeping & Tax', slug='tax-cv-test', ai_context='payroll tax accounting',
        )
        low_vec = [-0.2] * EMBEDDING_DIM
        with patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay'):
            low_gig = DigitalGig.objects.create(
                employer=self.employer,
                title='Corporate Tax Audit Officer',
                description='Prepare statutory payroll and audit filings.',
                category=cat_other,
                work_type=DigitalGig.WorkType.ONSITE,
                state='kano',
                budget_type=DigitalGig.BudgetType.FIXED,
                budget_min=Decimal('300000.00'),
                budget_max=Decimal('500000.00'),
                status=DigitalGig.Status.ACTIVE,
                text_embedding=low_vec,
            )
            extra_high_gigs = []
            for idx in range(2, 8):
                g = DigitalGig.objects.create(
                    employer=self.employer,
                    title=f'Python Django Engineer Role #{idx}',
                    description='Remote Django & React web platform role.',
                    category=self.cat_web,
                    work_type=DigitalGig.WorkType.REMOTE,
                    budget_type=DigitalGig.BudgetType.FIXED,
                    budget_min=Decimal('120000.00'),
                    budget_max=Decimal('180000.00'),
                    status=DigitalGig.Status.ACTIVE,
                    text_embedding=[0.2] * EMBEDDING_DIM,
                )
                g.required_sub_skills.add(self.skill_django, self.skill_react)
                extra_high_gigs.append(g)

        cv_obj = CVUpload.objects.create(
            worker=self.worker,
            cv_file=SimpleUploadedFile('cv.pdf', b'%PDF-1.4 sample', content_type='application/pdf'),
            original_filename='cv.pdf',
        )
        sample_ocr = (
            'Lagos, Nigeria\n'
            'Skills: Python, Django, React\n'
            'Summary: B.Sc Graduate Full-Stack Software Developer building Django & React APIs.'
        )

        with patch('digital_skills.service.cv_ocr_service.extract_text_from_cv_bytes', return_value=(sample_ocr, 'pdf_ocr_rapidocr')):
            with patch('digital_skills.service.cv_parser_service._parse_with_gemini', return_value=None):
                with patch('jobs.service.text_encoder.text_encoder.encode', return_value=[0.2] * EMBEDDING_DIM):
                    ok = process_cv_upload(str(cv_obj.pk))

        self.assertTrue(ok)
        cv_obj.refresh_from_db()
        recs = cv_obj.parsed_data.get('recommended_gigs', [])
        rec_ids = {r['gig_id'] for r in recs}

        # Strict 70% threshold & no artificial 5-item cap: all 7 qualifying gigs included, low gig excluded
        self.assertEqual(len(recs), 7)
        self.assertNotIn(str(low_gig.pk), rec_ids)
        self.assertTrue(all(r['score_pct'] >= 70 for r in recs))

        # Synced into DigitalMatchScore automatically
        db_scores = DigitalMatchScore.objects.filter(worker=self.worker)
        self.assertEqual(db_scores.count(), 7)
        self.assertTrue(all(m.score >= 0.70 for m in db_scores))

        # All 7 OCR recommendations render inside the worker's Dashboard AI Job Matches
        client = Client(HTTP_HOST='127.0.0.1')
        client.force_login(self.worker_user)
        dash = client.get(reverse('digital:dashboard'))
        self.assertEqual(dash.status_code, 200)
        dash_html = dash.content.decode('utf-8')
        self.assertIn(self.gig.title, dash_html)
        for g in extra_high_gigs:
            self.assertIn(g.title, dash_html)
        self.assertNotIn(low_gig.title, dash_html)
        self.assertIn('CV OCR', dash_html)


class DigitalGigFormViewTests(TestCase):

    def setUp(self):
        self.cat_design = DigitalSkillCategory.objects.create(
            name='UI/UX Design', slug='uiux-form-test',
        )
        self.skill_figma = DigitalSubSkill.objects.create(
            category=self.cat_design, name='Figma', slug='figma-form-test',
        )
        self.skill_proto = DigitalSubSkill.objects.create(
            category=self.cat_design, name='Prototyping', slug='proto-form-test',
        )
        self.emp_user = User.objects.create_user(
            username='form_emp', email='form_emp@test.ng', password='pass',
            account_type='employer',
        )
        self.employer, _ = EmployerProfile.objects.update_or_create(
            user=self.emp_user,
            defaults={'company_name': 'Design Studio NG', 'state': 'lagos'},
        )
        vp = self.emp_user.verification_profile
        vp.nin_verified = True
        vp.save(update_fields=['nin_verified'])
        vp.recompute_level()
        self.client = Client(HTTP_HOST='127.0.0.1')
        self.client.force_login(self.emp_user)

    @patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay')
    def test_gig_create_get_and_post_valid(self, _):
        url = reverse('digital:gig_create')
        r_get = self.client.get(url)
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, 'Post a Digital Gig')
        self.assertContains(r_get, 'Live Preview')
        self.assertContains(r_get, 'Figma')
        self.assertContains(r_get, 'dg-gf-actionbar')

        r_post = self.client.post(url, data={
            'title': 'Redesign Mobile Banking App',
            'description': 'Need a senior product designer to redesign 15 mobile banking screens in Figma with interactive prototypes.',
            'category': str(self.cat_design.pk),
            'required_sub_skills': [str(self.skill_figma.pk), str(self.skill_proto.pk)],
            'work_type': DigitalGig.WorkType.HYBRID,
            'state': 'lagos',
            'budget_currency': DigitalGig.Currency.NGN,
            'budget_type': DigitalGig.BudgetType.FIXED,
            'budget_min': '150000',
            'budget_max': '300000',
            'deadline': '2027-02-28',
            'status': DigitalGig.Status.ACTIVE,
            'external_url': '',
        })
        self.assertEqual(r_post.status_code, 302)
        gig = DigitalGig.objects.get(title='Redesign Mobile Banking App')
        self.assertEqual(gig.work_type, DigitalGig.WorkType.HYBRID)
        self.assertEqual(gig.state, 'lagos')
        self.assertEqual(gig.required_sub_skills.count(), 2)
        self.assertEqual(gig.status, DigitalGig.Status.ACTIVE)

    def test_gig_create_invalid_budget_preserves_skills_and_shows_error(self):
        url = reverse('digital:gig_create')
        r_post = self.client.post(url, data={
            'title': 'Invalid Budget Gig',
            'description': 'Description long enough for validation check on budget range.',
            'category': str(self.cat_design.pk),
            'required_sub_skills': [str(self.skill_figma.pk)],
            'work_type': DigitalGig.WorkType.REMOTE,
            'budget_currency': DigitalGig.Currency.NGN,
            'budget_type': DigitalGig.BudgetType.FIXED,
            'budget_min': '500000',
            'budget_max': '100000',
            'status': DigitalGig.Status.ACTIVE,
        })
        self.assertEqual(r_post.status_code, 200)
        self.assertContains(r_post, 'gfErrorSummary')
        self.assertContains(r_post, 'Maximum budget must be greater than or equal to minimum budget.')
        self.assertIn(str(self.skill_figma.pk), r_post.context['selected_sub_skill_ids'])

    @patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay')
    def test_gig_edit_get_and_post_updates_gig(self, _):
        gig = DigitalGig.objects.create(
            employer=self.employer,
            title='Original Gig Title',
            description='Original description for testing the edit gig template.',
            category=self.cat_design,
            work_type=DigitalGig.WorkType.REMOTE,
            budget_type=DigitalGig.BudgetType.FIXED,
            status=DigitalGig.Status.DRAFT,
        )
        gig.required_sub_skills.add(self.skill_figma)

        url = reverse('digital:gig_edit', kwargs={'pk': gig.pk})
        r_get = self.client.get(url)
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, 'Edit Digital Gig')
        self.assertContains(r_get, 'Save Changes')
        self.assertContains(r_get, 'Paused')
        self.assertIn(str(self.skill_figma.pk), r_get.context['selected_sub_skill_ids'])

        r_post = self.client.post(url, data={
            'title': 'Updated Gig Title',
            'description': 'Updated description with clear deliverables and Figma specs.',
            'category': str(self.cat_design.pk),
            'required_sub_skills': [str(self.skill_proto.pk)],
            'work_type': DigitalGig.WorkType.ONSITE,
            'state': 'fct',
            'budget_currency': DigitalGig.Currency.USD,
            'budget_type': DigitalGig.BudgetType.HOURLY,
            'budget_min': '15000',
            'budget_max': '25000',
            'status': DigitalGig.Status.PAUSED,
            'external_url': 'https://example.com/apply',
        })
        self.assertEqual(r_post.status_code, 302)
        gig.refresh_from_db()
        self.assertEqual(gig.title, 'Updated Gig Title')
        self.assertEqual(gig.status, DigitalGig.Status.PAUSED)
        self.assertEqual(gig.budget_currency, DigitalGig.Currency.USD)
        self.assertEqual(gig.budget_type, DigitalGig.BudgetType.HOURLY)
        self.assertEqual(gig.external_url, 'https://example.com/apply')
        self.assertEqual(list(gig.required_sub_skills.values_list('slug', flat=True)), ['proto-form-test'])


class EmployerVerificationGateTests(TestCase):

    def setUp(self):
        self.emp_user = User.objects.create_user(
            username='gate_emp', email='gate_emp@test.ng', password='pass',
            account_type='employer',
        )
        EmployerProfile.objects.update_or_create(
            user=self.emp_user,
            defaults={'company_name': 'Gate Test Co', 'state': 'lagos'},
        )
        self.client = Client(HTTP_HOST='127.0.0.1')
        self.client.force_login(self.emp_user)

    def _reset_verification(self):
        vp = self.emp_user.verification_profile
        vp.nin_verified = False
        vp.bvn_verified = False
        vp.cac_verified = False
        vp.level = 0
        vp.save()

    def test_unverified_employer_blocked_from_job_and_gig_create(self):
        self._reset_verification()
        verify_url = reverse('verify:dashboard')

        for url_name in ('digital:gig_create', 'marketplace:job_create'):
            r_get = self.client.get(reverse(url_name))
            self.assertRedirects(r_get, verify_url, fetch_redirect_response=False)

            r_post = self.client.post(reverse(url_name), data={'title': 'Blocked Post'})
            self.assertRedirects(r_post, verify_url, fetch_redirect_response=False)

    def test_employer_can_access_any_verification_option_first(self):
        self._reset_verification()
        r_dash = self.client.get(reverse('verify:dashboard'))
        self.assertEqual(r_dash.status_code, 200)
        self.assertContains(r_dash, 'Verification required to post jobs')
        self.assertNotContains(r_dash, 'Requires NIN verification first.')
        self.assertNotContains(r_dash, 'Requires BVN verification first.')
        self.assertNotContains(r_dash, 'class="btn-verify btn-verify-locked"')
        self.assertContains(r_dash, 'Verify NIN')
        self.assertContains(r_dash, 'Verify BVN')
        self.assertContains(r_dash, 'Verify CAC')

        # Employers can visit NIN, BVN, and CAC verification directly without sequential lock
        self.assertEqual(self.client.get(reverse('verify:nin')).status_code, 200)
        self.assertEqual(self.client.get(reverse('verify:bvn')).status_code, 200)
        self.assertEqual(self.client.get(reverse('verify:cac')).status_code, 200)

    def test_any_single_verification_unlocks_job_and_gig_create(self):
        for flag in ('nin_verified', 'bvn_verified', 'cac_verified'):
            self._reset_verification()
            vp = self.emp_user.verification_profile
            setattr(vp, flag, True)
            vp.recompute_level()
            vp.save(update_fields=[flag, 'level'])

            self.assertEqual(self.client.get(reverse('digital:gig_create')).status_code, 200, msg=flag)
            self.assertEqual(self.client.get(reverse('marketplace:job_create')).status_code, 200, msg=flag)

    def test_worker_still_requires_sequential_verification(self):
        worker_user = User.objects.create_user(
            username='seq_worker', email='seq_worker@test.ng', password='pass',
            account_type='worker',
        )
        client = Client(HTTP_HOST='127.0.0.1')
        client.force_login(worker_user)
        self.assertRedirects(
            client.get(reverse('verify:bvn')),
            reverse('verify:nin'),
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            client.get(reverse('verify:cac')),
            reverse('verify:bvn'),
            fetch_redirect_response=False,
        )


class ExternalDigitalGigAndCurrencyTests(TestCase):

    @patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay')
    def test_external_gig_allows_blank_employer_and_usd_currency(self, _):
        cat = DigitalSkillCategory.objects.create(
            name='Software Engineering', slug='swe-ext-test',
        )
        gig = DigitalGig.objects.create(
            employer=None,
            title='Software Engineer at Resend',
            description='Build developer email infrastructure remotely.',
            category=cat,
            work_type=DigitalGig.WorkType.REMOTE,
            budget_currency=DigitalGig.Currency.USD,
            budget_type=DigitalGig.BudgetType.FIXED,
            budget_min=Decimal('80000.00'),
            budget_max=Decimal('120000.00'),
            external_url='https://resend.com/careers',
            status=DigitalGig.Status.ACTIVE,
        )
        self.assertIsNone(gig.employer)
        self.assertEqual(gig.employer_display, 'External Employer')
        self.assertEqual(gig.currency_symbol, '$')
        self.assertEqual(gig.budget_display, '$80,000 – $120,000')
        self.assertIn('USD', gig.get_ai_input_text())

        from core.seo import digital_gig_posting_ld
        ld = digital_gig_posting_ld(gig, 'https://tradelinkng.com.ng/digital/gigs/test/', 'https://tradelinkng.com.ng')
        self.assertEqual(ld['hiringOrganization']['name'], 'External Employer')
        self.assertEqual(ld['baseSalary']['currency'], 'USD')

        client = Client(HTTP_HOST='127.0.0.1')
        from django.core.cache import cache
        cache.clear()
        r_home = client.get('/')
        self.assertEqual(r_home.status_code, 200)
        self.assertContains(r_home, 'Software Engineer at Resend')
        self.assertContains(r_home, 'External Employer')
        self.assertContains(r_home, '$80,000 – $120,000')

        r_list = client.get(reverse('digital:gig_list'))
        self.assertEqual(r_list.status_code, 200)
        self.assertContains(r_list, 'Software Engineer at Resend')
        self.assertContains(r_list, '$80,000 – $120,000')
        self.assertContains(r_list, 'External Employer')

        r_detail = client.get(reverse('digital:gig_detail', kwargs={'pk': gig.pk}))
        self.assertEqual(r_detail.status_code, 200)
        self.assertContains(r_detail, '$80,000 – $120,000')
        self.assertContains(r_detail, 'External Employer')
        # Share button & social preview meta tags
        self.assertContains(r_detail, 'id="shareGigBtn"')
        self.assertContains(r_detail, 'https://wa.me/?text=')
        self.assertContains(r_detail, 'https://www.linkedin.com/sharing/share-offsite/?url=')
        self.assertContains(r_detail, 'property="og:image:secure_url"')
        self.assertContains(r_detail, 'name="twitter:image"')
        self.assertContains(r_detail, '$80,000 – $120,000')
        self.assertNotContains(r_detail, 'http://127.0.0.1http')

    @patch('digital_skills.tasks.compute_digital_gig_embedding_task.delay')
    def test_gig_detail_og_image_does_not_double_prefix_cloudinary_url(self, _):
        cat = DigitalSkillCategory.objects.create(name='Design OG', slug='design-og-test')
        gig = DigitalGig.objects.create(
            employer=None,
            title='Brand Designer Needed',
            description='Create visual identity assets and social media templates.',
            category=cat,
            work_type=DigitalGig.WorkType.REMOTE,
            budget_currency=DigitalGig.Currency.USD,
            budget_min=Decimal('500.00'),
            external_url='https://example.com/design-role',
            status=DigitalGig.Status.ACTIVE,
        )
        # Simulate Cloudinary returning a full HTTPS URL from image.url
        from unittest.mock import PropertyMock
        gig_img_url = 'https://res.cloudinary.com/demo/image/upload/v1/media/digital_gigs/banner.jpg'
        with patch('django.db.models.fields.files.FieldFile.url', new_callable=PropertyMock, return_value=gig_img_url):
            DigitalGig.objects.filter(pk=gig.pk).update(image='digital_gigs/banner.jpg')
            client = Client(HTTP_HOST='127.0.0.1')
            resp = client.get(reverse('digital:gig_detail', kwargs={'pk': gig.pk}))

        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'<meta property="og:image" content="{gig_img_url}">')
        self.assertContains(resp, f'<meta property="og:image:secure_url" content="{gig_img_url}">')
        self.assertContains(resp, f'<meta name="twitter:image" content="{gig_img_url}">')
        self.assertContains(resp, 'Create visual identity assets')
        self.assertNotContains(resp, '127.0.0.1https://')



