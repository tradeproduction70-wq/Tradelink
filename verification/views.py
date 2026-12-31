"""
verification/views.py
=====================
All views for the TradeLink NG verification system.

Account-type gating rules:
  - worker (artisan):   full access — NIN → BVN → CAC (sequential)
  - digital_worker:     NIN ONLY — BVN and CAC are BLOCKED with a clear message
  - employer:           full access (CAC used for corporate job postings)
"""

import logging
from decimal import Decimal
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView, FormView
from django.http import JsonResponse

from .forms import NINForm, BVNForm, CACForm
from .models import VerificationProfile, VerificationAttempt
from .service.dojah_client import dojah
from billing.models import PaymentTransaction, VerificationCredit
from billing.services import (
    PREFIX_KYC,
    create_and_initialize_billing_payment,
    get_kyc_fee_ngn,
)
from core.ratelimit import rate_limit

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_profile(user) -> VerificationProfile:
    profile, _ = VerificationProfile.objects.get_or_create(user=user)
    return profile


def _get_available_credit(user, ver_type: str):
    return VerificationCredit.objects.filter(
        user=user, ver_type=ver_type, is_used=False,
    ).order_by('created_at').first()


def _consume_credit(credit) -> None:
    if credit and not credit.is_used:
        credit.is_used = True
        credit.used_at = timezone.now()
        credit.save(update_fields=['is_used', 'used_at'])


def _kyc_payment_context(user, ver_type: str) -> dict:
    fee = get_kyc_fee_ngn(ver_type, user)
    credit = _get_available_credit(user, ver_type)
    return {
        'fee_ngn': fee,
        'has_credit': credit is not None,
        'needs_payment': fee > Decimal('0.00') and credit is None,
    }


# ─────────────────────────────────────────────────────────────────────────────
#  Dashboard
# ─────────────────────────────────────────────────────────────────────────────

class VerificationDashboardView(LoginRequiredMixin, TemplateView):
    template_name = 'verification/dashboard.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['vp'] = _get_profile(self.request.user)
        ctx['recent_attempts'] = VerificationAttempt.objects.filter(
            user=self.request.user
        ).order_by('-created')[:10]
        # Pass account type so the template can show/hide BVN & CAC options
        ctx['is_digital_worker'] = (self.request.user.account_type == 'digital_worker')
        ctx['is_employer'] = (self.request.user.account_type == 'employer')
        ctx['can_post_job'] = ctx['vp'].can_post_job()
        ctx['kyc_nin'] = _kyc_payment_context(self.request.user, 'nin')
        ctx['kyc_bvn'] = _kyc_payment_context(self.request.user, 'bvn')
        ctx['kyc_cac'] = _kyc_payment_context(self.request.user, 'cac')
        return ctx


# ─────────────────────────────────────────────────────────────────────────────
#  Level 1 — NIN  (available to ALL account types)
# ─────────────────────────────────────────────────────────────────────────────

class NINVerifyView(LoginRequiredMixin, FormView):
    template_name  = 'verification/nin_verify.html'
    form_class     = NINForm
    success_url    = reverse_lazy('verify:dashboard')

    @rate_limit(key='nin:{user}', limit=3, window=86400, message='Daily NIN verification limit reached (3 attempts). Please try again tomorrow.')
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            vp = _get_profile(request.user)
            if vp.nin_verified:
                messages.info(request, 'Your NIN has already been verified.')
                return redirect('verify:dashboard')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['vp'] = _get_profile(self.request.user)
        ctx.update(_kyc_payment_context(self.request.user, 'nin'))
        return ctx

    def form_valid(self, form):
        nin  = form.cleaned_data['nin']
        user = self.request.user

        pay_ctx = _kyc_payment_context(user, 'nin')
        if pay_ctx['needs_payment']:
            messages.warning(
                self.request,
                f'NIN verification requires a fee of ₦{pay_ctx["fee_ngn"]:,.0f}. Please pay first to proceed.',
            )
            return redirect('verify:dashboard')
        credit = _get_available_credit(user, 'nin')

        # Log the attempt
        attempt = VerificationAttempt.objects.create(
            user            = user,
            ver_type        = VerificationAttempt.VerType.NIN,
            status          = VerificationAttempt.Status.PENDING,
            identifier_hint = nin[-4:],
        )

        # Call Dojah
        result = dojah.verify_nin(nin)
        if credit and (result.get('success') or result.get('ref')):
            _consume_credit(credit)

        if result['success']:
            attempt.status     = VerificationAttempt.Status.SUCCESS
            attempt.dojah_ref  = result['ref']
            attempt.save(update_fields=['status', 'dojah_ref'])

            vp = _get_profile(user)
            vp.nin_verified    = True
            vp.nin_verified_at = timezone.now()
            vp.nin_last4       = nin[-4:]
            vp.nin_dojah_ref   = result['ref']
            vp.save(update_fields=[
                'nin_verified', 'nin_verified_at', 'nin_last4',
                'nin_dojah_ref', 'updated',
            ])
            vp.recompute_level()

            messages.success(
                self.request,
                '✅ Identity verified! You now hold a Level 1 (Identity Verified) badge.',
            )
            return redirect(self.success_url)
        else:
            attempt.status        = VerificationAttempt.Status.FAILED
            attempt.error_message = result['error']
            attempt.dojah_ref     = result['ref']
            attempt.save(update_fields=['status', 'error_message', 'dojah_ref'])

            form.add_error(None, result['error'])
            return self.form_invalid(form)


# ─────────────────────────────────────────────────────────────────────────────
#  Level 2 — BVN  (BLOCKED for digital_worker accounts)
# ─────────────────────────────────────────────────────────────────────────────

class BVNVerifyView(LoginRequiredMixin, FormView):
    template_name  = 'verification/bvn_verify.html'
    form_class     = BVNForm
    success_url    = reverse_lazy('verify:dashboard')

    @rate_limit(key='bvn:{user}', limit=3, window=86400, message='Daily BVN verification limit reached (3 attempts). Please try again tomorrow.')
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            # ── Digital workers cannot do BVN verification ───────────────────
            if request.user.account_type == 'digital_worker':
                messages.warning(
                    request,
                    'BVN verification is not available for Digital Skilled Worker accounts. '
                    'You only need to verify your NIN when posting on the marketplace.',
                )
                return redirect('verify:dashboard')

            vp = _get_profile(request.user)
            if vp.bvn_verified:
                messages.info(request, 'Your BVN has already been verified.')
                return redirect('verify:dashboard')
            if request.user.account_type != 'employer' and not vp.nin_verified:
                messages.warning(request, 'Please complete NIN verification first.')
                return redirect('verify:nin')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['vp'] = _get_profile(self.request.user)
        ctx.update(_kyc_payment_context(self.request.user, 'bvn'))
        return ctx

    def form_valid(self, form):
        bvn  = form.cleaned_data['bvn']
        user = self.request.user

        pay_ctx = _kyc_payment_context(user, 'bvn')
        if pay_ctx['needs_payment']:
            messages.warning(
                self.request,
                f'BVN verification requires a fee of ₦{pay_ctx["fee_ngn"]:,.0f}. Please pay first to proceed.',
            )
            return redirect('verify:dashboard')
        credit = _get_available_credit(user, 'bvn')

        attempt = VerificationAttempt.objects.create(
            user            = user,
            ver_type        = VerificationAttempt.VerType.BVN,
            status          = VerificationAttempt.Status.PENDING,
            identifier_hint = bvn[-4:],
        )

        result = dojah.verify_bvn(bvn)
        if credit and (result.get('success') or result.get('ref')):
            _consume_credit(credit)

        if result['success']:
            attempt.status    = VerificationAttempt.Status.SUCCESS
            attempt.dojah_ref = result['ref']
            attempt.save(update_fields=['status', 'dojah_ref'])

            vp = _get_profile(user)
            vp.bvn_verified    = True
            vp.bvn_verified_at = timezone.now()
            vp.bvn_last4       = bvn[-4:]
            vp.bvn_dojah_ref   = result['ref']
            vp.save(update_fields=[
                'bvn_verified', 'bvn_verified_at', 'bvn_last4',
                'bvn_dojah_ref', 'updated',
            ])
            vp.recompute_level()

            messages.success(
                self.request,
                '✅ BVN verified! You now hold a Level 2 (Enhanced) badge.',
            )
            return redirect(self.success_url)
        else:
            attempt.status        = VerificationAttempt.Status.FAILED
            attempt.error_message = result['error']
            attempt.dojah_ref     = result['ref']
            attempt.save(update_fields=['status', 'error_message', 'dojah_ref'])

            form.add_error(None, result['error'])
            return self.form_invalid(form)


# ─────────────────────────────────────────────────────────────────────────────
#  Level 3 — CAC  (BLOCKED for digital_worker accounts)
# ─────────────────────────────────────────────────────────────────────────────

class CACVerifyView(LoginRequiredMixin, FormView):
    template_name  = 'verification/cac_verify.html'
    form_class     = CACForm
    success_url    = reverse_lazy('verify:dashboard')

    @rate_limit(key='cac:{user}', limit=5, window=86400, message='Daily CAC verification limit reached (5 attempts). Please try again tomorrow.')
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            # ── Digital workers cannot do CAC verification ───────────────────
            if request.user.account_type == 'digital_worker':
                messages.warning(
                    request,
                    'CAC (business) verification is not available for Digital Skilled Worker accounts. '
                    'Only Artisan accounts can register a business on TradeLink.',
                )
                return redirect('verify:dashboard')

            vp = _get_profile(request.user)
            if vp.cac_verified:
                messages.info(request, 'Your CAC number has already been verified.')
                return redirect('verify:dashboard')
            if request.user.account_type != 'employer' and not vp.bvn_verified:
                messages.warning(request, 'Please complete BVN verification first.')
                return redirect('verify:bvn')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['vp'] = _get_profile(self.request.user)
        ctx.update(_kyc_payment_context(self.request.user, 'cac'))
        return ctx

    def form_valid(self, form):
        rc_number    = form.cleaned_data['rc_number']
        company_name = form.cleaned_data['company_name']
        user         = self.request.user

        pay_ctx = _kyc_payment_context(user, 'cac')
        if pay_ctx['needs_payment']:
            messages.warning(
                self.request,
                f'CAC verification requires a fee of ₦{pay_ctx["fee_ngn"]:,.0f}. Please pay first to proceed.',
            )
            return redirect('verify:dashboard')
        credit = _get_available_credit(user, 'cac')

        attempt = VerificationAttempt.objects.create(
            user            = user,
            ver_type        = VerificationAttempt.VerType.CAC,
            status          = VerificationAttempt.Status.PENDING,
            identifier_hint = rc_number[-4:],
        )

        result = dojah.verify_cac(rc_number)
        if credit and (result.get('success') or result.get('ref')):
            _consume_credit(credit)

        if result['success']:
            attempt.status    = VerificationAttempt.Status.SUCCESS
            attempt.dojah_ref = result['ref']
            attempt.save(update_fields=['status', 'dojah_ref'])

            vp = _get_profile(user)
            vp.cac_verified    = True
            vp.cac_verified_at = timezone.now()
            vp.cac_rc_number   = rc_number
            vp.cac_company_name = company_name
            vp.cac_dojah_ref   = result['ref']
            vp.save(update_fields=[
                'cac_verified', 'cac_verified_at', 'cac_rc_number',
                'cac_company_name', 'cac_dojah_ref', 'updated',
            ])
            vp.recompute_level()

            messages.success(
                self.request,
                '✅ Business verified! You now hold a Level 3 (Trusted Business) badge.',
            )
            return redirect(self.success_url)
        else:
            attempt.status        = VerificationAttempt.Status.FAILED
            attempt.error_message = result['error']
            attempt.dojah_ref     = result['ref']
            attempt.save(update_fields=['status', 'error_message', 'dojah_ref'])

            form.add_error(None, result['error'])
            return self.form_invalid(form)


# ─────────────────────────────────────────────────────────────────────────────
#  KYC Fee Payment Checkout
# ─────────────────────────────────────────────────────────────────────────────

class VerificationPayView(LoginRequiredMixin, View):
    """POST /verify/pay/<str:ver_type>/ — Pay Dojah KYC fee via Flutterwave."""

    def post(self, request, ver_type):
        ver_type = (ver_type or '').lower()
        if ver_type not in ('nin', 'bvn', 'cac'):
            messages.error(request, 'Invalid verification tier.')
            return redirect('verify:dashboard')

        if ver_type in ('bvn', 'cac') and request.user.account_type == 'digital_worker':
            messages.warning(request, 'This verification tier is not available for Digital Worker accounts.')
            return redirect('verify:dashboard')

        vp = _get_profile(request.user)
        if getattr(vp, f'{ver_type}_verified', False):
            messages.info(request, f'Your {ver_type.upper()} is already verified.')
            return redirect('verify:dashboard')

        if _get_available_credit(request.user, ver_type):
            return redirect(f'verify:{ver_type}')

        fee = get_kyc_fee_ngn(ver_type, request.user)
        if fee <= Decimal('0.00'):
            return redirect(f'verify:{ver_type}')

        payment, init = create_and_initialize_billing_payment(
            user=request.user,
            purpose=PaymentTransaction.Purpose.KYC_FEE,
            prefix=PREFIX_KYC,
            amount_ngn=fee,
            title=f'TradeLink {ver_type.upper()} Verification',
            description=f'Identity verification fee ({ver_type.upper()})',
            metadata={'ver_type': ver_type},
        )
        if not init.get('authorization_url'):
            messages.error(request, 'Could not start Flutterwave payment. Please try again.')
            return redirect('verify:dashboard')

        return redirect(init['authorization_url'])


# ─────────────────────────────────────────────────────────────────────────────
#  Status API (JSON) — for AJAX polling from templates
# ─────────────────────────────────────────────────────────────────────────────

class VerificationStatusView(LoginRequiredMixin, TemplateView):
    """Returns the current verification level as JSON."""

    @rate_limit(key='ver_status:{user}', limit=60, window=60, message='Too many status checks.', json=True)
    def get(self, request, *args, **kwargs):
        vp = _get_profile(request.user)
        return JsonResponse({
            'level':            vp.level,
            'label':            vp.badge_label,
            'colour':           vp.badge_colour,
            'nin_verified':     vp.nin_verified,
            'bvn_verified':     vp.bvn_verified,
            'cac_verified':     vp.cac_verified,
            'is_digital_worker': request.user.account_type == 'digital_worker',
        })
