"""
digital_skills/models.py
========================
TradeLink NG — Digital Skilled Worker models.

Mirrors the jobs app structure but for digital professionals:
  Graphic Designers, Web Developers, Social Media Managers,
  Content Writers, Virtual Assistants, etc.

Account-type rules
──────────────────
  digital_worker accounts:
    ✓ Build a full profile (no verification needed)
    ✓ Apply for DigitalGigs posted by employers
    ✓ Sell on the marketplace → NIN verification required AT THAT POINT
    ✗ BVN and CAC verification are BLOCKED for this account type
    ✗ Cannot apply for artisan (WorkerProfile) jobs

  employer accounts:
    ✓ Post DigitalGigs for digital workers to apply to
    ✗ Cannot list marketplace products

  worker (artisan) accounts:
    ✗ Cannot post/apply for digital gigs
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

# Re-use the Nigerian states list from the jobs app
from jobs.models import NIGERIAN_STATES


# ──────────────────────────────────────────────────────────────────────────────
#  1.  DIGITAL SKILL CATEGORY
#      Top-level taxonomy: Graphic Design, Web Dev, Digital Marketing, etc.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalSkillCategory(models.Model):
    """
    A broad digital discipline.

    Seeded via management command: seed_digital_skill_categories.
    Examples: Graphic Design, Web Development, Social Media Management,
              Content Writing, Video & Animation, Virtual Assistance
    """

    id            = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name          = models.CharField(max_length=120, unique=True)
    slug          = models.SlugField(max_length=120, unique=True)
    icon_class    = models.CharField(max_length=80, blank=True,
                                     help_text='FontAwesome class e.g. fas fa-paint-brush')
    description   = models.TextField(blank=True)
    # Short description fed to the AI matcher
    ai_context    = models.TextField(
        blank=True,
        help_text="Natural-language context for embedding (e.g. 'expert graphic designer Nigeria').",
    )
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active     = models.BooleanField(default=True)
    created       = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = 'Digital Skill Category'
        verbose_name_plural = 'Digital Skill Categories'
        ordering            = ['display_order', 'name']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse('digital:category_landing', kwargs={'category_slug': self.slug})


# ──────────────────────────────────────────────────────────────────────────────
#  2.  DIGITAL SUB-SKILL
#      Granular specialisations within a category.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalSubSkill(models.Model):
    """
    A specific sub-skill within a DigitalSkillCategory.

    Examples:
      Graphic Design    → { Logo Design, Flyer Design, Brand Identity, UI/UX }
      Web Development   → { Frontend, Backend, WordPress, Full-Stack }
      Digital Marketing → { SEO, Google Ads, Social Media Ads, Email Marketing }
    """

    id       = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.ForeignKey(
        DigitalSkillCategory,
        on_delete=models.CASCADE,
        related_name='sub_skills',
    )
    name     = models.CharField(max_length=120)
    slug     = models.SlugField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('category', 'slug')
        ordering        = ['category', 'name']

    def __str__(self):
        return f'{self.category.name} → {self.name}'


# ──────────────────────────────────────────────────────────────────────────────
#  3.  DIGITAL WORKER PROFILE
#      The rich profile a digital professional builds to get matched to gigs.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalWorkerProfile(models.Model):
    """
    One-to-one extension of User for account_type == 'digital_worker'.

    Auto-created by digital_skills/signals.py on User creation.

    Verification rules (enforced at view level):
      - Profile creation:    no verification needed.
      - Gig applications:    no verification needed.
      - Marketplace listing: NIN-only gate fires.
      - BVN / CAC:           BLOCKED entirely for this account type.
    """

    class Availability(models.TextChoices):
        AVAILABLE      = 'available',   'Available Now'
        AVAILABLE_SOON = 'soon',        'Available Soon'
        BUSY           = 'busy',        'Currently Busy'
        NOT_AVAILABLE  = 'unavailable', 'Not Available'

    class ExperienceLevel(models.TextChoices):
        ENTRY        = 'entry',        'Entry (0–2 years)'
        INTERMEDIATE = 'mid',          'Intermediate (3–5 years)'
        EXPERIENCED  = 'experienced',  'Experienced (6–10 years)'
        EXPERT       = 'expert',       'Expert (10+ years)'

    class EmploymentPreference(models.TextChoices):
        FULL_TIME = 'full_time', 'Full-Time Employment'
        PART_TIME = 'part_time', 'Part-Time Employment'
        EITHER    = 'either',    'Either Full or Part-Time'
        GIG_ONLY  = 'gig_only',  'Gig / Contract Work Only'

    id   = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='digital_worker_profile',
    )

    # ── Category & Skills ──────────────────────────────────────────────────
    primary_category = models.ForeignKey(
        DigitalSkillCategory,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='primary_workers',
        help_text='The main discipline this worker identifies with.',
    )
    sub_skills = models.ManyToManyField(
        DigitalSubSkill,
        through='DigitalWorkerSubSkill',
        related_name='workers',
        blank=True,
    )

    # ── Bio & Headline ─────────────────────────────────────────────────────
    headline = models.CharField(
        max_length=200, blank=True,
        help_text='One-line professional headline shown on the directory card, '
                  'e.g. "Expert React Developer | 5 yrs exp"',
    )
    bio = models.TextField(
        blank=True,
        help_text="Full profile bio — primary text encoded by the AI matcher.",
    )

    # ── Experience ────────────────────────────────────────────────────────
    experience_level  = models.CharField(
        max_length=20, choices=ExperienceLevel.choices, default=ExperienceLevel.ENTRY,
    )
    years_experience  = models.PositiveSmallIntegerField(default=0)

    # ── Rates ─────────────────────────────────────────────────────────────
    hourly_rate = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text='Hourly rate in NGN',
    )
    project_rate = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text='Starting fixed price per project in NGN',
    )

    # ── Location ──────────────────────────────────────────────────────────
    state     = models.CharField(max_length=40, choices=NIGERIAN_STATES, blank=True)
    lga       = models.CharField(max_length=120, blank=True, verbose_name='Local Government Area')
    remote_ok = models.BooleanField(default=True, help_text='Can work fully remotely.')

    # ── Availability & Employment ──────────────────────────────────────────
    availability           = models.CharField(
        max_length=20, choices=Availability.choices, default=Availability.AVAILABLE,
    )
    employment_preference  = models.CharField(
        max_length=20, choices=EmploymentPreference.choices, default=EmploymentPreference.GIG_ONLY,
    )
    open_to_employment     = models.BooleanField(
        default=False,
        help_text='Shows an "Open to Work" badge on the directory listing.',
    )
    expected_monthly_salary = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Expected monthly salary in NGN if seeking full-time employment.',
    )
    notice_period = models.CharField(
        max_length=100, blank=True,
        help_text='e.g. "Available immediately", "2 weeks notice".',
    )

    # ── Contact & Social Links ─────────────────────────────────────────────
    whatsapp_number = models.CharField(
        max_length=20, blank=True,
        help_text='WhatsApp number for direct contact (shown to verified employers).',
    )
    portfolio_url   = models.URLField(blank=True, help_text='External portfolio / Behance / GitHub')
    linkedin_url    = models.URLField(blank=True)
    twitter_url     = models.URLField(blank=True)

    # ── Status ────────────────────────────────────────────────────────────
    is_verified       = models.BooleanField(
        default=False,
        help_text='Admin-granted verified badge (blue checkmark).',
    )
    is_featured       = models.BooleanField(
        default=False,
        help_text='Featured workers appear at the top of search results.',
    )
    featured_until    = models.DateTimeField(
        null=True, blank=True,
        help_text='Expiry timestamp for active self-serve featured boost.',
    )
    profile_completion = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
        help_text='Percentage (0–100) calculated from filled profile fields.',
    )

    # ── AI Embedding ──────────────────────────────────────────────────────
    # Same pattern as WorkerProfile.text_embedding (jobs app).
    # Encoded from: headline + bio + category name + sub-skill names.
    text_embedding         = models.JSONField(
        null=True, blank=True,
        help_text='Sentence-transformer embedding. 768-dim float list. '
                  'Recomputed when headline, bio, or skills change.',
    )
    text_embedding_updated = models.DateTimeField(null=True, blank=True)

    slug                   = models.SlugField(max_length=160, unique=True, blank=True, null=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = 'Digital Worker Profile'
        verbose_name_plural = 'Digital Worker Profiles'

    def __str__(self):
        cat = self.primary_category.name if self.primary_category else 'No Category'
        return f'{self.user.username} — {cat}'

    def save(self, *args, **kwargs):
        if not self.slug and self.user_id:
            from core.utils import generate_unique_slug
            self.slug = generate_unique_slug(
                self,
                self.user.get_full_name() or self.user.username,
                max_length=160,
                include_short_id=False,
            )
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = list(set(kwargs['update_fields']) | {'slug'})
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse('digital:public_profile', kwargs={'username': self.user.username})

    # ── Verification gates ─────────────────────────────────────────────────

    def can_list_on_marketplace(self) -> bool:
        """
        Digital workers must verify NIN *only* when posting to the marketplace.
        BVN/CAC are never required or allowed for this account type.
        """
        try:
            return self.user.verification_profile.nin_verified
        except Exception:
            return False

    # ── Profile completion ─────────────────────────────────────────────────

    def compute_completion(self) -> int:
        """
        Returns a 0–100 completion score.
        Called by the signal after each profile save.
        """
        points = 0
        checks = [
            (bool(self.headline),          15),
            (bool(self.bio),               20),
            (self.primary_category_id is not None, 15),
            (self.sub_skills.exists(),     10),
            (bool(self.hourly_rate or self.project_rate), 10),
            (bool(self.state),             10),
            (bool(self.portfolio_url),     10),
            (bool(self.whatsapp_number or self.linkedin_url), 10),
        ]
        for condition, weight in checks:
            if condition:
                points += weight
        # Portfolio items add remaining 0 → already counted above via portfolio_url
        return min(points, 100)

    def get_ai_input_text(self) -> str:
        """
        Build the text sent to the sentence-transformer encoder for this worker.
        Combines category + sub-skills + headline + bio + experience + location.
        """
        parts = []
        if self.primary_category_id:
            cat_name = getattr(self.primary_category, 'name', None)
            if cat_name:
                parts.append(cat_name)
            ai_ctx = getattr(self.primary_category, 'ai_context', '')
            if ai_ctx:
                parts.append(ai_ctx)

        sub_skill_names = list(self.sub_skills.filter(is_active=True).values_list('name', flat=True))
        if sub_skill_names:
            parts.append(', '.join(sub_skill_names))

        if self.headline:
            parts.append(self.headline)
        if self.bio:
            parts.append(self.bio)

        exp_display = self.get_experience_level_display()
        if exp_display:
            parts.append(exp_display)
        if self.years_experience:
            parts.append(f'{self.years_experience} years experience')
        if self.state:
            parts.append(self.get_state_display())
        if self.remote_ok:
            parts.append('available for remote work')

        return '. '.join(filter(None, parts))


# ──────────────────────────────────────────────────────────────────────────────
#  4.  DIGITAL WORKER SUB-SKILL (through model)
# ──────────────────────────────────────────────────────────────────────────────

class DigitalWorkerSubSkill(models.Model):
    """Through model for DigitalWorkerProfile ↔ DigitalSubSkill."""
    worker    = models.ForeignKey(DigitalWorkerProfile, on_delete=models.CASCADE)
    sub_skill = models.ForeignKey(DigitalSubSkill, on_delete=models.CASCADE)
    years_exp = models.PositiveSmallIntegerField(default=0)

    class Meta:
        unique_together = ('worker', 'sub_skill')

    def __str__(self):
        return f'{self.worker.user.username} — {self.sub_skill.name}'


# ──────────────────────────────────────────────────────────────────────────────
#  5.  DIGITAL PORTFOLIO ITEM
#      Portfolio pieces: images, links, YouTube/Vimeo videos.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalPortfolioItem(models.Model):
    """
    A portfolio piece uploaded or linked by a digital worker.
    Displayed on the public profile page.
    """

    class ItemType(models.TextChoices):
        IMAGE = 'image', 'Image Upload'
        LINK  = 'link',  'External Link'
        VIDEO = 'video', 'Video Link (YouTube / Vimeo)'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker       = models.ForeignKey(
        DigitalWorkerProfile, on_delete=models.CASCADE, related_name='portfolio_items',
    )
    item_type    = models.CharField(max_length=10, choices=ItemType.choices, default=ItemType.IMAGE)
    title        = models.CharField(max_length=200)
    description  = models.TextField(blank=True)
    image        = models.ImageField(upload_to='digital_portfolio/', blank=True, null=True)
    external_url = models.URLField(blank=True, help_text='URL for LINK or VIDEO items.')
    display_order = models.PositiveSmallIntegerField(default=0)
    created      = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = 'Digital Portfolio Item'
        verbose_name_plural = 'Digital Portfolio Items'
        ordering            = ['display_order', '-created']

    def __str__(self):
        return f'{self.worker.user.username} — {self.title}'


# ──────────────────────────────────────────────────────────────────────────────
#  6.  DIGITAL GIG
#      A short-term digital project posted by an Employer.
#      Mirrors Job in jobs app but for digital work.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalGig(models.Model):
    """
    A digital project or gig posted by an Employer.
    Digital workers discover and apply to these.
    """

    class Status(models.TextChoices):
        DRAFT  = 'draft',  'Draft'
        ACTIVE = 'active', 'Active'
        PAUSED = 'paused', 'Paused'
        CLOSED = 'closed', 'Closed'
        FILLED = 'filled', 'Filled'

    class BudgetType(models.TextChoices):
        FIXED  = 'fixed',  'Fixed Price'
        HOURLY = 'hourly', 'Per Hour'

    class Currency(models.TextChoices):
        NGN = 'NGN', 'NGN (₦)'
        USD = 'USD', 'USD ($)'
        EUR = 'EUR', 'EUR (€)'
        GBP = 'GBP', 'GBP (£)'

    class WorkType(models.TextChoices):
        REMOTE   = 'remote',   'Fully Remote'
        ONSITE   = 'onsite',   'On-Site'
        HYBRID   = 'hybrid',   'Hybrid'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employer    = models.ForeignKey(
        'jobs.EmployerProfile',
        on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='digital_gigs',
        help_text='Optional for external jobs (leave blank if posted on behalf of an external company).',
    )
    title       = models.CharField(max_length=200)
    slug        = models.SlugField(max_length=240, unique=True, blank=True, null=True)
    description = models.TextField()
    image       = models.ImageField(
        upload_to='digital_gigs/%Y/%m/',
        blank=True, null=True,
        help_text='Optional banner or reference image for this gig.',
    )
    category    = models.ForeignKey(
        DigitalSkillCategory, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='gigs',
    )
    required_sub_skills = models.ManyToManyField(DigitalSubSkill, blank=True,
                                                  related_name='gigs')

    budget_currency = models.CharField(
        max_length=3, choices=Currency.choices,
        default=Currency.NGN,
        help_text='Currency for minimum and maximum budget (e.g. NGN, USD, EUR, GBP).',
    )
    budget_type = models.CharField(max_length=10, choices=BudgetType.choices,
                                    default=BudgetType.FIXED)
    budget_min  = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Minimum budget in the selected currency.',
    )
    budget_max  = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Maximum budget in the selected currency.',
    )

    work_type = models.CharField(max_length=10, choices=WorkType.choices, default=WorkType.REMOTE)
    state     = models.CharField(max_length=40, choices=NIGERIAN_STATES, blank=True,
                                  help_text='Required for on-site / hybrid gigs.')
    deadline  = models.DateField(null=True, blank=True, help_text='Application or project deadline.')

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT,
                               db_index=True)
    is_featured = models.BooleanField(
        default=False,
        help_text='Promoted gigs appear at the top of listings.',
    )
    featured_until = models.DateTimeField(
        null=True, blank=True,
        help_text='Expiry timestamp for active self-serve featured boost.',
    )

    # AI embedding — same approach as Job.text_embedding in jobs app
    text_embedding         = models.JSONField(null=True, blank=True)
    text_embedding_updated = models.DateTimeField(null=True, blank=True)

    # ── External URL (optional) ───────────────────────────────────────────
    # If set, applicants are redirected to this URL to apply externally.
    # If blank, the gig is internal and workers apply within the platform.
    external_url = models.URLField(
        blank=True, default='',
        help_text='External application URL. Leave blank for on-platform applications.',
    )

    # Tracking
    views_count        = models.PositiveIntegerField(default=0, editable=False)
    applications_count = models.PositiveIntegerField(default=0, editable=False)

    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Digital Gig'
        ordering     = ['-created']

    def __str__(self):
        return f'{self.title} — {self.employer_display}'

    @property
    def employer_display(self) -> str:
        """Human-readable employer label; safe when employer is blank (external gigs)."""
        if self.employer:
            return (
                self.employer.company_name
                or self.employer.user.get_full_name()
                or self.employer.user.username
            )
        return 'External Employer' if self.is_external else 'TradeLink NG'

    CURRENCY_SYMBOLS = {
        'NGN': '₦',
        'USD': '$',
        'EUR': '€',
        'GBP': '£',
    }

    @property
    def currency_symbol(self) -> str:
        """Symbol for the gig's selected budget currency."""
        return self.CURRENCY_SYMBOLS.get(self.budget_currency or 'NGN', '₦')

    def save(self, *args, **kwargs):
        if not self.slug and self.title:
            from core.utils import generate_unique_slug
            self.slug = generate_unique_slug(self, self.title, max_length=240, include_short_id=True)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = list(set(kwargs['update_fields']) | {'slug'})
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        from django.urls import reverse
        if self.slug:
            return reverse('digital:gig_detail_slug', kwargs={'slug': self.slug})
        return reverse('digital:gig_detail', kwargs={'pk': self.pk})

    @property
    def budget_display(self):
        """Human-readable budget range, e.g. '₦50,000 – ₦100,000' or '$2,000 – $5,000'."""
        sym = self.currency_symbol
        if self.budget_min and self.budget_max:
            return f'{sym}{self.budget_min:,.0f} – {sym}{self.budget_max:,.0f}'
        if self.budget_max:
            return f'Up to {sym}{self.budget_max:,.0f}'
        if self.budget_min:
            return f'From {sym}{self.budget_min:,.0f}'
        return 'Budget negotiable'

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE

    @property
    def is_external(self) -> bool:
        """True when applicants should be redirected to an external URL."""
        return bool(self.external_url)

    def get_ai_input_text(self) -> str:
        """
        Build the text sent to the sentence-transformer encoder for this gig.
        Combines title + category + required sub-skills + description + work type + budget.
        """
        parts = []
        if self.title:
            parts.append(self.title)
        if self.category_id:
            cat_name = getattr(self.category, 'name', None)
            if cat_name:
                parts.append(cat_name)

        sub_skill_names = list(
            self.required_sub_skills.filter(is_active=True).values_list('name', flat=True)
        )
        if sub_skill_names:
            parts.append(', '.join(sub_skill_names))
        if self.description:
            parts.append(self.description)

        work_type_display = self.get_work_type_display()
        if work_type_display:
            parts.append(work_type_display)
        if self.state:
            parts.append(self.get_state_display())
        if self.budget_min or self.budget_max:
            currency_code = self.budget_currency or 'NGN'
            budget_parts = []
            if self.budget_min:
                budget_parts.append(f'from {self.budget_min:.0f} {currency_code}')
            if self.budget_max:
                budget_parts.append(f'up to {self.budget_max:.0f} {currency_code}')
            if budget_parts:
                parts.append(' '.join(budget_parts))

        return '. '.join(filter(None, parts))


# ──────────────────────────────────────────────────────────────────────────────
#  7.  DIGITAL APPLICATION
#      A digital worker applies to a DigitalGig.
#      Mirrors Application in jobs app.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalApplication(models.Model):
    """
    A digital worker's proposal / application to a DigitalGig.
    """

    class Status(models.TextChoices):
        PENDING     = 'pending',     'Pending Review'
        SHORTLISTED = 'shortlisted', 'Shortlisted'
        REJECTED    = 'rejected',    'Rejected'
        HIRED       = 'hired',       'Hired'
        WITHDRAWN   = 'withdrawn',   'Withdrawn'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gig         = models.ForeignKey(DigitalGig, on_delete=models.CASCADE,
                                     related_name='applications')
    worker      = models.ForeignKey(DigitalWorkerProfile, on_delete=models.CASCADE,
                                     related_name='applications')
    cover_note  = models.TextField(
        blank=True,
        help_text='Short pitch — why you are the best person for this gig.',
    )
    proposed_rate = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Your proposed fixed price or hourly rate in NGN.',
    )
    ai_match_score = models.FloatField(
        null=True, blank=True,
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
        help_text='Snapshot of the AI hybrid match score when the application was made.',
    )
    status        = models.CharField(max_length=15, choices=Status.choices,
                                      default=Status.PENDING, db_index=True)
    employer_note = models.TextField(
        blank=True,
        help_text='Private employer feedback on this application.',
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('gig', 'worker')
        verbose_name    = 'Digital Application'
        ordering        = ['-created']

    def __str__(self):
        return f'{self.worker.user.username} → {self.gig.title} [{self.status}]'

    @property
    def ai_match_pct(self):
        """AI match score snapshot as an integer percentage (0–100) or None."""
        return round(self.ai_match_score * 100) if self.ai_match_score is not None else None


# ──────────────────────────────────────────────────────────────────────────────
#  8.  DIGITAL GIG SAVED (Bookmark)
#      Digital workers can save / bookmark gigs they're interested in.
# ──────────────────────────────────────────────────────────────────────────────

class SavedDigitalGig(models.Model):
    id      = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user    = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name='saved_digital_gigs')
    gig     = models.ForeignKey(DigitalGig, on_delete=models.CASCADE,
                                 related_name='saved_by')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'gig')
        verbose_name    = 'Saved Digital Gig'

    def __str__(self):
        return f'{self.user.username} saved {self.gig.title}'


# ──────────────────────────────────────────────────────────────────────────────
#  9.  DIGITAL WORKER REVIEW
#      Employers leave reviews on workers after a gig is completed.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalWorkerReview(models.Model):
    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker      = models.ForeignKey(DigitalWorkerProfile, on_delete=models.CASCADE,
                                     related_name='reviews')
    reviewer    = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                     related_name='digital_reviews_given')
    gig         = models.ForeignKey(DigitalGig, on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='reviews')
    rating      = models.PositiveSmallIntegerField(
        help_text='1–5 stars.',
        choices=[(i, str(i)) for i in range(1, 6)],
    )
    comment     = models.TextField(blank=True)
    is_public   = models.BooleanField(default=True)
    created     = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('worker', 'reviewer', 'gig')
        verbose_name    = 'Digital Worker Review'
        ordering        = ['-created']

    def __str__(self):
        return f'{self.reviewer.username} → {self.worker.user.username} ({self.rating}★)'


# ──────────────────────────────────────────────────────────────────────────────
#  10.  DIGITAL MATCH SCORE
#       Cosine-similarity score between a DigitalWorkerProfile and a DigitalGig.
#       Mirrors the CLIPMatch model in jobs app but text-only (no CLIP images).
# ──────────────────────────────────────────────────────────────────────────────

class DigitalMatchScore(models.Model):
    """
    Precomputed hybrid AI match score between a DigitalWorkerProfile and a DigitalGig.

    Mirrors CLIPMatch in the jobs app with signals tailored to digital work:
      - text_score         × 0.50  sentence-transformer semantic similarity
      - skill_score        × 0.15  category & sub-skills overlap
      - location_score     × 0.15  remote/hybrid/onsite & state compatibility
      - experience_score   × 0.10  worker seniority vs gig scope
      - rating_score       × 0.05  normalised worker avg rating
      - verification_bonus × 0.05  verified worker trust signal

    Rows are upserted (never duplicated) by the matching service every time
    a worker profile or gig embedding is recomputed.
    """

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker      = models.ForeignKey(
        DigitalWorkerProfile,
        on_delete=models.CASCADE,
        related_name='match_scores',
    )
    gig         = models.ForeignKey(
        DigitalGig,
        on_delete=models.CASCADE,
        related_name='match_scores',
    )
    score       = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
        help_text='Weighted hybrid match score [0..1]. Values >= 0.60 are surfaced.',
    )

    # ── Component scores (stored for explainability & dashboard bars) ────
    text_score          = models.FloatField(
        null=True, blank=True,
        help_text='Sentence-transformer cosine similarity (0–1).',
    )
    skill_score         = models.FloatField(
        null=True, blank=True,
        help_text='Category & required sub-skill overlap score (0–1).',
    )
    location_score      = models.FloatField(
        null=True, blank=True,
        help_text='Remote/hybrid/onsite work-mode & state compatibility (0–1).',
    )
    experience_score    = models.FloatField(
        null=True, blank=True,
        help_text='Experience level fit score (0–1).',
    )
    rating_score        = models.FloatField(
        null=True, blank=True,
        help_text='Normalised avg worker rating (avg-1)/4. Default 0.5 if no ratings.',
    )
    verification_bonus  = models.FloatField(
        null=True, blank=True,
        help_text='1.0 if worker is verified, 0.0 otherwise.',
    )

    # Flag set once the worker applies so the recommended feed hides it
    is_applied  = models.BooleanField(default=False)
    computed_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('worker', 'gig')
        indexes         = [
            models.Index(fields=['gig', '-score']),
            models.Index(fields=['worker', '-score']),
        ]
        ordering        = ['-score']
        verbose_name    = 'Digital Match Score'
        verbose_name_plural = 'Digital Match Scores'

    def __str__(self):
        return f'{self.worker.user.username} ↔ {self.gig.title} [score={self.score:.3f}]'

    @property
    def score_pct(self) -> int:
        """Score as an integer percentage (0–100)."""
        return round(self.score * 100)


# ──────────────────────────────────────────────────────────────────────────────
#  11.  CV UPLOAD & OCR EXTRACTION
#       Stores a graduate / digital worker's CV, OCR text, and parsed fields.
# ──────────────────────────────────────────────────────────────────────────────

def get_cv_storage():
    """Return raw Cloudinary storage in production when enabled, else default storage."""
    if 'cloudinary_storage' in settings.INSTALLED_APPS:
        try:
            from cloudinary_storage.storage import RawMediaCloudinaryStorage
            return RawMediaCloudinaryStorage()
        except Exception:
            pass
    from django.core.files.storage import default_storage
    return default_storage


class CVUpload(models.Model):
    """
    Stores an uploaded CV (PDF, DOCX, or scanned image) for a DigitalWorkerProfile,
    its OCR-extracted text, structured parsed attributes, and processing state.
    """

    class Status(models.TextChoices):
        PENDING    = 'pending',    'Pending'
        PROCESSING = 'processing', 'Processing'
        DONE       = 'done',       'Done'
        FAILED     = 'failed',     'Failed'

    id                = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker            = models.OneToOneField(
        DigitalWorkerProfile,
        on_delete=models.CASCADE,
        related_name='cv_upload',
    )
    cv_file           = models.FileField(
        upload_to='cv_uploads/',
        storage=get_cv_storage,
        help_text='Supported formats: PDF, DOCX, PNG, JPG (max 5 MB).',
    )
    original_filename = models.CharField(max_length=255, blank=True)
    extraction_method = models.CharField(
        max_length=40, blank=True,
        help_text='Extraction route used: pdf_text, ocr, docx, gemini_vision, etc.',
    )
    status            = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    raw_text          = models.TextField(blank=True, help_text='Full OCR / extracted CV text.')
    parsed_data       = models.JSONField(default=dict, blank=True, help_text='Structured CV fields & recommendations.')
    applied_to_profile = models.BooleanField(
        default=False,
        help_text='True once the worker has confirmed applying parsed CV fields to their profile.',
    )
    uploaded_at       = models.DateTimeField(auto_now_add=True)
    updated_at        = models.DateTimeField(auto_now=True)
    parsed_at         = models.DateTimeField(null=True, blank=True)
    error_msg         = models.TextField(blank=True)

    class Meta:
        verbose_name        = 'CV Upload'
        verbose_name_plural = 'CV Uploads'
        ordering            = ['-uploaded_at']

    def __str__(self):
        return f'{self.worker.user.username} CV [{self.status}]'


# ──────────────────────────────────────────────────────────────────────────────
#  12. DIGITAL CONTRACT & ESCROW MILESTONES
#      Brings TradeLink's milestone escrow monetization (10% fee) to digital gigs.
# ──────────────────────────────────────────────────────────────────────────────

class DigitalContract(models.Model):
    """Formal escrow-backed engagement created when an employer hires a digital worker."""

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        ACTIVE    = 'active',    'Active'
        COMPLETED = 'completed', 'Completed'
        DISPUTED  = 'disputed',  'Disputed'
        CANCELLED = 'cancelled', 'Cancelled'

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gig              = models.ForeignKey(
        DigitalGig, on_delete=models.PROTECT, related_name='contracts',
    )
    application      = models.OneToOneField(
        DigitalApplication, on_delete=models.PROTECT, related_name='contract',
    )
    employer         = models.ForeignKey(
        'jobs.EmployerProfile', on_delete=models.PROTECT, related_name='digital_contracts',
    )
    worker           = models.ForeignKey(
        DigitalWorkerProfile, on_delete=models.PROTECT, related_name='contracts',
    )
    title            = models.CharField(max_length=256)
    status           = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE,
    )
    platform_fee_pct = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('10.00'),
        help_text='Percentage deducted from digital worker payout on release.',
    )
    created_at       = models.DateTimeField(auto_now_add=True)
    updated_at       = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Digital Contract'
        verbose_name_plural = 'Digital Contracts'

    def __str__(self):
        return f'DigitalContract: {self.title} — {self.employer} ↔ {self.worker.user.username}'

    def save(self, *args, **kwargs):
        if not self.title and self.gig_id:
            self.title = self.gig.title
        super().save(*args, **kwargs)


class DigitalMilestone(models.Model):
    """Single escrowed deliverable under a DigitalContract."""

    class Status(models.TextChoices):
        UNFUNDED  = 'unfunded',  'Unfunded'
        FUNDED    = 'funded',    'Funded (In Escrow)'
        IN_REVIEW = 'in_review', 'In Review'
        APPROVED  = 'approved',  'Approved'
        RELEASED  = 'released',  'Released'
        DISPUTED  = 'disputed',  'Disputed'
        REFUNDED  = 'refunded',  'Refunded'

    id                       = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract                 = models.ForeignKey(
        DigitalContract, on_delete=models.PROTECT, related_name='milestones',
    )
    title                    = models.CharField(max_length=200)
    description              = models.TextField(blank=True)
    amount                   = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal('1.00'))],
        help_text='Gross amount funded into escrow (NGN).',
    )
    status                   = models.CharField(
        max_length=20, choices=Status.choices, default=Status.UNFUNDED, db_index=True,
    )
    due_date                 = models.DateField(null=True, blank=True)
    submission_note          = models.TextField(blank=True)
    flutterwave_payment_ref  = models.CharField(max_length=120, unique=True, null=True, blank=True)
    flutterwave_transfer_ref = models.CharField(max_length=120, null=True, blank=True)
    platform_fee_amount      = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    worker_amount            = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    funded_at                = models.DateTimeField(null=True, blank=True)
    submitted_at             = models.DateTimeField(null=True, blank=True)
    approved_at              = models.DateTimeField(null=True, blank=True)
    released_at              = models.DateTimeField(null=True, blank=True)
    display_order            = models.PositiveIntegerField(default=0)
    created_at               = models.DateTimeField(auto_now_add=True)
    updated_at               = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['contract', 'display_order', 'created_at']
        verbose_name = 'Digital Milestone'
        verbose_name_plural = 'Digital Milestones'

    def __str__(self):
        return f'{self.title} — ₦{self.amount:,.0f} [{self.status}]'

    def compute_payout(self) -> tuple[Decimal, Decimal]:
        pct = Decimal(str(self.contract.platform_fee_pct or Decimal('10.00')))
        fee = (self.amount * pct / Decimal('100')).quantize(Decimal('0.01'))
        worker_amt = (self.amount - fee).quantize(Decimal('0.01'))
        return fee, worker_amt


class DigitalWorkerBankAccount(models.Model):
    """NUBAN bank account for Flutterwave payouts to a digital worker."""

    id             = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    worker         = models.OneToOneField(
        DigitalWorkerProfile, on_delete=models.CASCADE, related_name='bank_account',
    )
    account_name   = models.CharField(max_length=200)
    account_number = models.CharField(max_length=10)
    bank_code      = models.CharField(max_length=10)
    bank_name      = models.CharField(max_length=120)
    created_at     = models.DateTimeField(auto_now_add=True)
    updated_at     = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Digital Worker Bank Account'

    def __str__(self):
        masked = f'****{self.account_number[-4:]}' if len(self.account_number) >= 4 else '****'
        return f'{self.worker.user.username} — {self.bank_name} {masked}'


class DigitalDispute(models.Model):
    """Dispute raised on a funded/in-review DigitalMilestone."""

    class Resolution(models.TextChoices):
        PENDING              = 'pending',              'Pending'
        RELEASED_TO_WORKER   = 'released_to_worker',   'Released to Worker'
        REFUNDED_TO_EMPLOYER = 'refunded_to_employer', 'Refunded to Employer'

    id              = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    milestone       = models.OneToOneField(
        DigitalMilestone, on_delete=models.PROTECT, related_name='dispute',
    )
    raised_by       = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='digital_disputes_raised',
    )
    reason          = models.TextField()
    resolution      = models.CharField(
        max_length=30, choices=Resolution.choices, default=Resolution.PENDING,
    )
    resolution_note = models.TextField(blank=True)
    resolved_by     = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='digital_disputes_resolved',
    )
    resolved_at     = models.DateTimeField(null=True, blank=True)
    created_at      = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Digital Dispute'

    def __str__(self):
        return f'DigitalDispute: {self.milestone.title} [{self.resolution}]'


