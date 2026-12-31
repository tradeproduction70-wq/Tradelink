"""
digital_skills/forms.py
=======================
Forms for the digital_skills app.
"""

from django import forms
from jobs.models import NIGERIAN_STATES
from .models import (
    CVUpload,
    DigitalSkillCategory,
    DigitalSubSkill,
    DigitalWorkerProfile,
    DigitalPortfolioItem,
    DigitalGig,
    DigitalApplication,
)


# ── Digital Worker Profile Setup Form ────────────────────────────────────────

class DigitalWorkerProfileForm(forms.ModelForm):
    """
    Used in the profile setup and edit views.
    sub_skills is handled separately via AJAX / multi-step widget.
    """

    class Meta:
        model  = DigitalWorkerProfile
        fields = [
            'primary_category',
            'headline',
            'bio',
            'experience_level',
            'years_experience',
            'hourly_rate',
            'project_rate',
            'state',
            'lga',
            'remote_ok',
            'availability',
            'employment_preference',
            'open_to_employment',
            'expected_monthly_salary',
            'notice_period',
            'whatsapp_number',
            'portfolio_url',
            'linkedin_url',
            'twitter_url',
        ]
        widgets = {
            'bio': forms.Textarea(attrs={
                'rows': 5,
                'placeholder': 'Describe your skills, experience, and what makes you stand out...',
                'class': 'form-control',
            }),
            'headline': forms.TextInput(attrs={
                'placeholder': 'e.g. Expert Graphic Designer | Branding Specialist | 5 yrs exp',
                'class': 'form-control',
            }),
            'primary_category': forms.Select(attrs={'class': 'form-select'}),
            'experience_level': forms.Select(attrs={'class': 'form-select'}),
            'availability': forms.Select(attrs={'class': 'form-select'}),
            'employment_preference': forms.Select(attrs={'class': 'form-select'}),
            'state': forms.Select(attrs={'class': 'form-select'}),
            'hourly_rate': forms.NumberInput(attrs={
                'placeholder': '0.00', 'class': 'form-control', 'min': '0',
            }),
            'project_rate': forms.NumberInput(attrs={
                'placeholder': '0.00', 'class': 'form-control', 'min': '0',
            }),
            'expected_monthly_salary': forms.NumberInput(attrs={
                'placeholder': '0.00', 'class': 'form-control', 'min': '0',
            }),
            'whatsapp_number': forms.TextInput(attrs={
                'placeholder': '+2348012345678', 'class': 'form-control',
            }),
            'portfolio_url': forms.URLInput(attrs={
                'placeholder': 'https://yourportfolio.com', 'class': 'form-control',
            }),
            'linkedin_url': forms.URLInput(attrs={
                'placeholder': 'https://linkedin.com/in/yourname', 'class': 'form-control',
            }),
            'twitter_url': forms.URLInput(attrs={
                'placeholder': 'https://twitter.com/yourhandle', 'class': 'form-control',
            }),
            'lga': forms.TextInput(attrs={
                'placeholder': 'e.g. Ikeja, Eti-Osa, Abuja Municipal', 'class': 'form-control',
            }),
            'years_experience': forms.NumberInput(attrs={
                'class': 'form-control', 'min': '0', 'max': '50', 'placeholder': '0',
            }),
            'notice_period': forms.TextInput(attrs={
                'placeholder': 'e.g. Immediately, 2 weeks notice', 'class': 'form-control',
            }),
            'remote_ok': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
            }),
            'open_to_employment': forms.CheckboxInput(attrs={
                'class': 'form-check-input', 'id': 'id_open_to_employment',
            }),
        }

    def clean_whatsapp_number(self):
        num = self.cleaned_data.get('whatsapp_number', '').strip()
        if num and not num.startswith('+'):
            # Normalise Nigerian numbers
            digits = num.lstrip('0')
            if len(digits) == 10 and digits.isdigit():
                num = f'+234{digits}'
        return num


# ── Portfolio Item Form ───────────────────────────────────────────────────────

class DigitalPortfolioItemForm(forms.ModelForm):
    class Meta:
        model  = DigitalPortfolioItem
        fields = ['item_type', 'title', 'description', 'image', 'external_url', 'display_order']
        widgets = {
            'item_type':    forms.Select(attrs={'class': 'form-select', 'id': 'id_item_type'}),
            'title':        forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Fintech Mobile App UI/UX Design'}),
            'description':  forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Briefly describe what you built, your role, tools used, and key outcomes.'}),
            'external_url': forms.URLInput(attrs={'class': 'form-control', 'id': 'id_external_url', 'placeholder': 'https://behance.net/..., https://github.com/..., https://youtu.be/...'}),
            'display_order': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'placeholder': '0'}),
        }

    def clean(self):
        cleaned = super().clean()
        item_type = cleaned.get('item_type')
        image = cleaned.get('image')
        external_url = cleaned.get('external_url')

        if item_type == DigitalPortfolioItem.ItemType.IMAGE and not image and not external_url:
            self.add_error('image', 'Please upload an image file or provide an external link.')
        elif item_type in [DigitalPortfolioItem.ItemType.LINK, DigitalPortfolioItem.ItemType.VIDEO] and not external_url and not image:
            self.add_error('external_url', 'Please provide a valid URL for your project link or video.')

        return cleaned


# ── Digital Gig Create / Edit Form (Employer) ─────────────────────────────────

class DigitalGigForm(forms.ModelForm):
    class Meta:
        model  = DigitalGig
        fields = [
            'title', 'description', 'image', 'category', 'required_sub_skills',
            'budget_currency', 'budget_type', 'budget_min', 'budget_max',
            'work_type', 'state', 'deadline', 'status',
            'external_url',
        ]
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'dg-input',
                'placeholder': 'e.g. Design a modern logo and brand kit for my fintech startup',
                'maxlength': '200',
            }),
            'description': forms.Textarea(attrs={
                'class': 'dg-input',
                'rows': 6,
                'placeholder': 'Outline deliverables, goals, timeline, and what makes a great fit...',
            }),
            'image': forms.ClearableFileInput(attrs={
                'accept': 'image/*',
                'class': 'dg-gf-file-native',
            }),
            'category': forms.Select(attrs={'class': 'dg-select'}),
            'required_sub_skills': forms.CheckboxSelectMultiple(),
            'budget_currency': forms.Select(attrs={'class': 'dg-select'}),
            'budget_type': forms.Select(attrs={'class': 'dg-select'}),
            'budget_min': forms.NumberInput(attrs={
                'class': 'dg-input',
                'placeholder': 'e.g. 50000',
                'min': '0',
                'step': 'any',
                'inputmode': 'decimal',
            }),
            'budget_max': forms.NumberInput(attrs={
                'class': 'dg-input',
                'placeholder': 'e.g. 150000',
                'min': '0',
                'step': 'any',
                'inputmode': 'decimal',
            }),
            'work_type': forms.Select(attrs={'class': 'dg-select'}),
            'state': forms.Select(attrs={'class': 'dg-select'}),
            'deadline': forms.DateInput(attrs={
                'class': 'dg-input',
                'type': 'date',
            }),
            'status': forms.Select(attrs={'class': 'dg-select'}),
            'external_url': forms.URLInput(attrs={
                'class': 'dg-input',
                'placeholder': 'https://company.com/careers/apply',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].empty_label = '— Select a skill category —'
        self.fields['category'].queryset = DigitalSkillCategory.objects.filter(
            is_active=True
        ).order_by('display_order', 'name')
        self.fields['required_sub_skills'].queryset = DigitalSubSkill.objects.filter(
            is_active=True
        ).select_related('category').order_by('category__display_order', 'category__name', 'name')
        if not self.is_bound and not self.instance.pk:
            self.fields['status'].initial = DigitalGig.Status.ACTIVE

    def clean_budget_min(self):
        val = self.cleaned_data.get('budget_min')
        if val is not None and val < 0:
            raise forms.ValidationError('Minimum budget cannot be negative.')
        return val

    def clean_budget_max(self):
        val = self.cleaned_data.get('budget_max')
        if val is not None and val < 0:
            raise forms.ValidationError('Maximum budget cannot be negative.')
        return val

    def clean(self):
        cleaned = super().clean()
        bmin = cleaned.get('budget_min')
        bmax = cleaned.get('budget_max')
        if bmin is not None and bmax is not None and bmin > bmax:
            self.add_error('budget_max', 'Maximum budget must be greater than or equal to minimum budget.')
        return cleaned


# ── Digital Application Form (Digital Worker) ────────────────────────────────

class DigitalApplicationForm(forms.ModelForm):
    class Meta:
        model  = DigitalApplication
        fields = ['cover_note', 'proposed_rate']
        widgets = {
            'cover_note':    forms.Textarea(attrs={
                'class': 'form-control', 'rows': 5,
                'placeholder': 'Tell the employer why you are perfect for this gig...',
            }),
            'proposed_rate': forms.NumberInput(attrs={
                'class': 'form-control', 'placeholder': '0.00', 'min': '0',
            }),
        }

    def clean_cover_note(self):
        note = self.cleaned_data.get('cover_note', '').strip()
        if len(note) < 30:
            raise forms.ValidationError(
                'Cover note must be at least 30 characters. Tell the employer about yourself!'
            )
        return note


# ── CV Upload Form (Graduate / Digital Worker) ────────────────────────────────

class CVUploadForm(forms.ModelForm):
    """Upload a CV (PDF, DOCX, or image scan) up to 5 MB for OCR & matching."""

    MAX_FILE_BYTES = 5 * 1024 * 1024
    ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.png', '.jpg', '.jpeg', '.webp'}

    class Meta:
        model  = CVUpload
        fields = ['cv_file']
        widgets = {
            'cv_file': forms.ClearableFileInput(attrs={
                'accept': '.pdf,.docx,.png,.jpg,.jpeg,.webp',
                'class': 'cv-file-input',
                'id': 'id_cv_file',
            }),
        }

    def clean_cv_file(self):
        import os
        uploaded = self.cleaned_data.get('cv_file')
        if not uploaded:
            raise forms.ValidationError('Please select a CV file to upload.')
        ext = os.path.splitext((uploaded.name or '').lower())[1]
        if ext not in self.ALLOWED_EXTENSIONS:
            raise forms.ValidationError(
                'Unsupported file format. Upload a PDF, DOCX, PNG, or JPG file.'
            )
        if getattr(uploaded, 'size', 0) > self.MAX_FILE_BYTES:
            raise forms.ValidationError('CV file size must not exceed 5 MB.')
        return uploaded


class CVApplyProfileForm(forms.Form):
    """
    Confirmation form allowing the worker to review/adjust OCR-extracted CV
    fields before applying them to their DigitalWorkerProfile.
    """

    headline = forms.CharField(
        max_length=200, required=False,
        widget=forms.TextInput(attrs={'class': 'dg-input', 'placeholder': 'Professional headline'}),
    )
    bio = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'dg-input', 'rows': 4, 'placeholder': 'Professional bio'}),
    )
    primary_category = forms.ModelChoiceField(
        queryset=DigitalSkillCategory.objects.filter(is_active=True).order_by('display_order', 'name'),
        required=False,
        empty_label='— Keep current / Choose category —',
        widget=forms.Select(attrs={'class': 'dg-select'}),
    )
    sub_skills = forms.ModelMultipleChoiceField(
        queryset=DigitalSubSkill.objects.filter(is_active=True).select_related('category'),
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )
    experience_level = forms.ChoiceField(
        choices=DigitalWorkerProfile.ExperienceLevel.choices,
        required=False,
        widget=forms.Select(attrs={'class': 'dg-select'}),
    )
    years_experience = forms.IntegerField(
        min_value=0, max_value=50, required=False,
        widget=forms.NumberInput(attrs={'class': 'dg-input', 'min': '0', 'max': '50'}),
    )
    state = forms.ChoiceField(
        choices=[('', '— Keep current / Select state —')] + list(NIGERIAN_STATES),
        required=False,
        widget=forms.Select(attrs={'class': 'dg-select'}),
    )
    portfolio_url = forms.URLField(
        required=False,
        widget=forms.URLInput(attrs={'class': 'dg-input', 'placeholder': 'https://github.com/... or portfolio'}),
    )
    linkedin_url = forms.URLField(
        required=False,
        widget=forms.URLInput(attrs={'class': 'dg-input', 'placeholder': 'https://linkedin.com/in/...'}),
    )
    twitter_url = forms.URLField(
        required=False,
        widget=forms.URLInput(attrs={'class': 'dg-input', 'placeholder': 'https://x.com/...'}),
    )
    whatsapp_number = forms.CharField(
        max_length=20, required=False,
        widget=forms.TextInput(attrs={'class': 'dg-input', 'placeholder': '+2348012345678'}),
    )

