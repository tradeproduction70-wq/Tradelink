"""
digital_skills/admin.py
=======================
Django Admin registration for the digital_skills app.
"""

from django.contrib import admin
from django.utils.html import format_html

from .models import (
    CVUpload,
    DigitalApplication,
    DigitalGig,
    DigitalMatchScore,
    DigitalPortfolioItem,
    DigitalSkillCategory,
    DigitalSubSkill,
    DigitalWorkerProfile,
    DigitalWorkerReview,
    DigitalWorkerSubSkill,
    SavedDigitalGig,
    DigitalContract,
    DigitalMilestone,
    DigitalWorkerBankAccount,
    DigitalDispute,
)


# ── Inlines ──────────────────────────────────────────────────────────────────

class DigitalSubSkillInline(admin.TabularInline):
    model  = DigitalSubSkill
    extra  = 2
    fields = ('name', 'slug', 'is_active')
    prepopulated_fields = {'slug': ('name',)}


class DigitalWorkerSubSkillInline(admin.TabularInline):
    model  = DigitalWorkerSubSkill
    extra  = 1
    fields = ('sub_skill', 'years_exp')


class DigitalPortfolioItemInline(admin.TabularInline):
    model  = DigitalPortfolioItem
    extra  = 0
    fields = ('item_type', 'title', 'image', 'external_url', 'display_order')


# ── Category ─────────────────────────────────────────────────────────────────

@admin.register(DigitalSkillCategory)
class DigitalSkillCategoryAdmin(admin.ModelAdmin):
    list_display   = ('name', 'slug', 'icon_class', 'display_order', 'is_active')
    list_editable  = ('display_order', 'is_active')
    prepopulated_fields = {'slug': ('name',)}
    search_fields  = ('name',)
    inlines        = [DigitalSubSkillInline]


@admin.register(DigitalSubSkill)
class DigitalSubSkillAdmin(admin.ModelAdmin):
    list_display   = ('name', 'category', 'slug', 'is_active')
    list_filter    = ('category', 'is_active')
    search_fields  = ('name', 'category__name')
    prepopulated_fields = {'slug': ('name',)}


# ── Worker Profile ────────────────────────────────────────────────────────────

@admin.register(DigitalWorkerProfile)
class DigitalWorkerProfileAdmin(admin.ModelAdmin):
    list_display   = ('user', 'primary_category', 'experience_level', 'availability',
                       'profile_completion', 'is_verified', 'is_featured', 'created')
    list_filter    = ('primary_category', 'experience_level', 'availability',
                       'is_verified', 'is_featured', 'remote_ok')
    search_fields  = ('user__username', 'user__email', 'headline', 'bio')
    list_editable  = ('is_verified', 'is_featured')
    readonly_fields = ('profile_completion', 'text_embedding_updated', 'created', 'updated')
    inlines        = [DigitalWorkerSubSkillInline, DigitalPortfolioItemInline]

    fieldsets = (
        ('User', {'fields': ('user',)}),
        ('Skills', {'fields': ('primary_category', 'experience_level', 'years_experience')}),
        ('Bio', {'fields': ('headline', 'bio')}),
        ('Rates', {'fields': ('hourly_rate', 'project_rate')}),
        ('Location', {'fields': ('state', 'lga', 'remote_ok')}),
        ('Employment', {'fields': ('availability', 'employment_preference', 'open_to_employment',
                                    'expected_monthly_salary', 'notice_period')}),
        ('Contact', {'fields': ('whatsapp_number', 'portfolio_url', 'linkedin_url', 'twitter_url')}),
        ('Status', {'fields': ('is_verified', 'is_featured', 'profile_completion')}),
        ('AI Embedding', {'fields': ('text_embedding_updated',), 'classes': ('collapse',)}),
        ('Timestamps', {'fields': ('created', 'updated'), 'classes': ('collapse',)}),
    )


# ── Digital Gig ───────────────────────────────────────────────────────────────

@admin.register(DigitalGig)
class DigitalGigAdmin(admin.ModelAdmin):
    list_display   = ('title', 'employer_display_col', 'category', 'status', 'budget_currency',
                       'budget_type', 'budget_min', 'budget_max', 'work_type', 'created')
    list_filter    = ('status', 'budget_currency', 'budget_type', 'work_type', 'category')
    search_fields  = ('title', 'description', 'employer__company_name', 'external_url')
    list_editable  = ('status',)
    readonly_fields = ('views_count', 'applications_count', 'text_embedding_updated', 'created', 'updated')

    fieldsets = (
        ('Gig Details', {
            'fields': ('title', 'slug', 'employer', 'category', 'required_sub_skills', 'description', 'image'),
            'description': 'Leave Employer blank for external jobs and provide an External URL below.',
        }),
        ('Budget & Currency', {
            'fields': ('budget_currency', 'budget_type', 'budget_min', 'budget_max'),
        }),
        ('Work Mode & Schedule', {
            'fields': ('work_type', 'state', 'deadline'),
        }),
        ('Publishing & External Link', {
            'fields': ('status', 'is_featured', 'featured_until', 'external_url'),
        }),
        ('Tracking & AI', {
            'fields': ('views_count', 'applications_count', 'text_embedding_updated', 'created', 'updated'),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='Employer', ordering='employer__company_name')
    def employer_display_col(self, obj):
        return obj.employer_display


# ── AI Match Score ────────────────────────────────────────────────────────────

@admin.register(DigitalMatchScore)
class DigitalMatchScoreAdmin(admin.ModelAdmin):
    list_display    = ('worker', 'gig', 'score_bar', 'is_applied', 'computed_at')
    list_filter     = ('is_applied', 'gig__category', 'gig__status')
    search_fields   = ('worker__user__username', 'gig__title')
    readonly_fields = (
        'worker', 'gig', 'score', 'text_score', 'skill_score',
        'location_score', 'experience_score', 'rating_score',
        'verification_bonus', 'is_applied', 'computed_at',
    )
    ordering        = ('-score',)

    def has_add_permission(self, request):
        return False

    @admin.display(description='Score')
    def score_bar(self, obj):
        pct   = int(obj.score * 100)
        color = '#10B981' if pct >= 80 else '#4F46E5' if pct >= 60 else '#EF4444'
        return format_html(
            '<div style="width:80px;background:#1E293B;border-radius:4px;display:inline-block;">'
            '<div style="width:{pct}%;background:{color};height:8px;border-radius:4px;"></div>'
            '</div> {pct}%',
            pct=pct, color=color,
        )


# ── Application ───────────────────────────────────────────────────────────────

@admin.register(DigitalApplication)
class DigitalApplicationAdmin(admin.ModelAdmin):
    list_display    = ('worker', 'gig', 'status', 'ai_match_score', 'proposed_rate', 'created')
    list_filter     = ('status',)
    search_fields   = ('worker__user__username', 'gig__title')
    list_editable   = ('status',)
    readonly_fields = ('ai_match_score', 'created', 'updated')


# ── Review ────────────────────────────────────────────────────────────────────

@admin.register(DigitalWorkerReview)
class DigitalWorkerReviewAdmin(admin.ModelAdmin):
    list_display  = ('worker', 'reviewer', 'rating', 'is_public', 'created')
    list_filter   = ('rating', 'is_public')
    search_fields = ('worker__user__username', 'reviewer__username')


# ── CV Upload & OCR ───────────────────────────────────────────────────────────

@admin.register(CVUpload)
class CVUploadAdmin(admin.ModelAdmin):
    list_display    = ('worker', 'original_filename', 'extraction_method', 'status',
                       'applied_to_profile', 'uploaded_at', 'parsed_at')
    list_filter     = ('status', 'extraction_method', 'applied_to_profile')
    search_fields   = ('worker__user__username', 'worker__user__email', 'original_filename')
    readonly_fields = ('extraction_method', 'raw_text', 'parsed_data',
                       'uploaded_at', 'updated_at', 'parsed_at', 'error_msg')
    actions         = ['rerun_cv_parsing']

    @admin.action(description='Re-run OCR & CV parsing for selected uploads')
    def rerun_cv_parsing(self, request, queryset):
        from digital_skills.tasks import process_cv_upload
        ok = 0
        for cv in queryset:
            if process_cv_upload(str(cv.pk)):
                ok += 1
        self.message_user(request, f'Re-processed {ok} of {queryset.count()} CV uploads.')


# ── Digital Escrow ────────────────────────────────────────────────────────────

@admin.register(DigitalContract)
class DigitalContractAdmin(admin.ModelAdmin):
    list_display = ('title', 'employer', 'worker', 'status', 'platform_fee_pct', 'created_at')
    list_filter = ('status',)
    search_fields = ('title', 'employer__company_name', 'worker__user__username')


@admin.register(DigitalMilestone)
class DigitalMilestoneAdmin(admin.ModelAdmin):
    list_display = ('title', 'contract', 'amount', 'platform_fee_amount', 'worker_amount', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('title', 'flutterwave_payment_ref', 'contract__title')


@admin.register(DigitalWorkerBankAccount)
class DigitalWorkerBankAccountAdmin(admin.ModelAdmin):
    list_display = ('worker', 'bank_name', 'account_name', 'updated_at')
    search_fields = ('worker__user__username', 'account_name')


@admin.register(DigitalDispute)
class DigitalDisputeAdmin(admin.ModelAdmin):
    list_display = ('milestone', 'raised_by', 'resolution', 'created_at', 'resolved_at')
    list_filter = ('resolution',)


