"""
core/seo.py
===========
Canonical URL helpers and Schema.org JSON-LD builders for Google Rich Results.
"""

from typing import Iterable, List, Optional, Tuple
from django.templatetags.static import static


def get_base_url(request=None) -> str:
    """Return scheme + host without trailing slash."""
    if request is not None:
        return f'{request.scheme}://{request.get_host()}'.rstrip('/')
    from django.conf import settings
    return getattr(settings, 'SITE_BASE_URL', 'https://tradelinkng.com.ng').rstrip('/')


def abs_url(path_or_url: str, base_url: str) -> str:
    """Convert a relative path to an absolute URL using base_url."""
    if not path_or_url:
        return ''
    if path_or_url.startswith(('http://', 'https://')):
        return path_or_url
    if not path_or_url.startswith('/'):
        path_or_url = '/' + path_or_url
    return f'{base_url}{path_or_url}'


def default_og_image_url(base_url: str) -> str:
    """Return absolute URL to the branded 1200x630 Open Graph fallback image."""
    return abs_url(static('icons/og-default.webp'), base_url)


def organization_and_website_ld(base_url: str) -> List[dict]:
    """Return Organization + WebSite (with SearchAction) JSON-LD objects."""
    logo_url = abs_url(static('icons/icon-512.png'), base_url)
    org = {
        '@context': 'https://schema.org',
        '@type': 'Organization',
        'name': 'TradeLink NG',
        'url': base_url,
        'logo': logo_url,
        'description': (
            'Nigeria’s AI-powered platform connecting verified skilled artisans, '
            'digital workers, and employers with escrow-protected payments and a tool marketplace.'
        ),
        'areaServed': {
            '@type': 'Country',
            'name': 'Nigeria',
        },
    }
    website = {
        '@context': 'https://schema.org',
        '@type': 'WebSite',
        'name': 'TradeLink NG',
        'url': base_url,
        'potentialAction': {
            '@type': 'SearchAction',
            'target': {
                '@type': 'EntryPoint',
                'urlTemplate': f'{base_url}/jobs/?q={{search_term_string}}',
            },
            'query-input': 'required name=search_term_string',
        },
    }
    return [org, website]


def breadcrumb_ld(items: Iterable[Tuple[str, str]], base_url: str) -> dict:
    """Build a BreadcrumbList JSON-LD object from [(name, path_or_url), ...]."""
    elements = []
    for idx, (name, url) in enumerate(items, start=1):
        elements.append({
            '@type': 'ListItem',
            'position': idx,
            'name': str(name),
            'item': abs_url(url, base_url),
        })
    return {
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        'itemListElement': elements,
    }


def faq_ld(qa_pairs: Iterable[Tuple[str, str]]) -> dict:
    """Build an FAQPage JSON-LD object from [(question, answer), ...]."""
    return {
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': [
            {
                '@type': 'Question',
                'name': q,
                'acceptedAnswer': {
                    '@type': 'Answer',
                    'text': a,
                },
            }
            for q, a in qa_pairs
        ],
    }


def job_posting_ld(job, canonical_url: str, base_url: str) -> dict:
    """Build Google JobPosting JSON-LD for an artisan Job."""
    emp_type_map = {
        'full_time': 'FULL_TIME',
        'part_time': 'PART_TIME',
        'contract': 'CONTRACTOR',
        'once_off': 'CONTRACTOR',
        'internship': 'INTERN',
    }
    unit_map = {
        'hourly': 'HOUR',
        'daily': 'DAY',
        'weekly': 'WEEK',
        'monthly': 'MONTH',
        'fixed': 'MONTH',
    }

    employer_name = (
        getattr(job.employer, 'company_name', '')
        or job.employer.user.get_full_name()
        or job.employer.user.username
    )
    org = {
        '@type': 'Organization',
        'name': employer_name,
    }
    if getattr(job.employer, 'website', ''):
        org['sameAs'] = job.employer.website

    data = {
        '@context': 'https://schema.org',
        '@type': 'JobPosting',
        'title': job.title,
        'description': job.description,
        'datePosted': job.created.date().isoformat(),
        'employmentType': emp_type_map.get(job.job_type, 'CONTRACTOR'),
        'hiringOrganization': org,
        'url': canonical_url,
        'identifier': {
            '@type': 'PropertyValue',
            'name': 'TradeLink NG',
            'value': str(job.pk),
        },
        'jobLocation': {
            '@type': 'Place',
            'address': {
                '@type': 'PostalAddress',
                'addressLocality': job.lga or job.get_state_display() or 'Nigeria',
                'addressRegion': job.get_state_display() or 'Nigeria',
                'addressCountry': 'NG',
            },
        },
    }

    if job.deadline:
        data['validThrough'] = job.deadline.isoformat()
    if job.is_remote:
        data['jobLocationType'] = 'TELECOMMUTE'
    if getattr(job, 'image', None):
        data['image'] = abs_url(job.image.url, base_url)
    if job.pay_min or job.pay_max:
        value_obj = {'@type': 'QuantitativeValue', 'unitText': unit_map.get(job.pay_type, 'MONTH')}
        if job.pay_min and job.pay_max:
            value_obj['minValue'] = float(job.pay_min)
            value_obj['maxValue'] = float(job.pay_max)
        elif job.pay_min:
            value_obj['value'] = float(job.pay_min)
        else:
            value_obj['value'] = float(job.pay_max)
        data['baseSalary'] = {
            '@type': 'MonetaryAmount',
            'currency': 'NGN',
            'value': value_obj,
        }
    return data


def digital_gig_posting_ld(gig, canonical_url: str, base_url: str) -> dict:
    """Build Google JobPosting JSON-LD for a DigitalGig."""
    employer_name = (
        getattr(gig.employer, 'company_name', '')
        or gig.employer.user.get_full_name()
        or gig.employer.user.username
    )
    data = {
        '@context': 'https://schema.org',
        '@type': 'JobPosting',
        'title': gig.title,
        'description': gig.description,
        'datePosted': gig.created.date().isoformat(),
        'employmentType': 'CONTRACTOR',
        'hiringOrganization': {'@type': 'Organization', 'name': employer_name},
        'url': canonical_url,
        'identifier': {
            '@type': 'PropertyValue',
            'name': 'TradeLink NG Digital',
            'value': str(gig.pk),
        },
    }
    if gig.deadline:
        data['validThrough'] = gig.deadline.isoformat()
    if gig.work_type == 'remote':
        data['jobLocationType'] = 'TELECOMMUTE'
        data['applicantLocationRequirements'] = {'@type': 'Country', 'name': 'Nigeria'}
    else:
        data['jobLocation'] = {
            '@type': 'Place',
            'address': {
                '@type': 'PostalAddress',
                'addressRegion': gig.get_state_display() or 'Nigeria',
                'addressCountry': 'NG',
            },
        }
    if getattr(gig, 'image', None):
        data['image'] = abs_url(gig.image.url, base_url)
    if gig.budget_min or gig.budget_max:
        val = {
            '@type': 'QuantitativeValue',
            'unitText': 'HOUR' if gig.budget_type == 'hourly' else 'MONTH',
        }
        if gig.budget_min and gig.budget_max:
            val['minValue'] = float(gig.budget_min)
            val['maxValue'] = float(gig.budget_max)
        elif gig.budget_min:
            val['value'] = float(gig.budget_min)
        else:
            val['value'] = float(gig.budget_max)
        data['baseSalary'] = {'@type': 'MonetaryAmount', 'currency': 'NGN', 'value': val}
    return data


def product_ld(product, canonical_url: str, base_url: str, avg_rating: Optional[float] = None, review_count: int = 0) -> dict:
    """Build Schema.org Product + Offer JSON-LD for a marketplace equipment listing."""
    images = [abs_url(img.image.url, base_url) for img in product.images.all()[:4] if img.image]
    if not images:
        images = [default_og_image_url(base_url)]

    availability = (
        'https://schema.org/OutOfStock'
        if product.status == 'sold'
        else 'https://schema.org/InStock'
    )
    condition_map = {
        'new': 'https://schema.org/NewCondition',
        'used_good': 'https://schema.org/UsedCondition',
        'used_fair': 'https://schema.org/UsedCondition',
        'for_parts': 'https://schema.org/DamagedCondition',
    }
    seller_name = product.seller.user.get_full_name() or product.seller.user.username

    data = {
        '@context': 'https://schema.org',
        '@type': 'Product',
        'name': product.title,
        'description': product.description[:600],
        'image': images,
        'brand': {'@type': 'Brand', 'name': product.brand or 'TradeLink Seller'},
        'sku': str(product.pk),
        'offers': {
            '@type': 'Offer',
            'url': canonical_url,
            'priceCurrency': 'NGN',
            'price': str(product.price),
            'availability': availability,
            'itemCondition': condition_map.get(product.condition, 'https://schema.org/UsedCondition'),
            'seller': {'@type': 'Person', 'name': seller_name},
        },
    }
    if avg_rating and review_count > 0:
        data['aggregateRating'] = {
            '@type': 'AggregateRating',
            'ratingValue': str(avg_rating),
            'reviewCount': int(review_count),
        }
    return data


def worker_profile_ld(
    profile,
    canonical_url: str,
    base_url: str,
    *,
    avg_rating: Optional[float] = None,
    review_count: int = 0,
    is_digital: bool = False,
) -> dict:
    """Build ProfilePage + Person JSON-LD for artisan or digital worker profiles."""
    user = profile.user
    name = user.get_full_name() or user.username
    cat = (
        profile.primary_category.name
        if is_digital and getattr(profile, 'primary_category', None)
        else getattr(getattr(profile, 'trade_category', None), 'name', 'Skilled Professional')
    )
    person = {
        '@type': 'Person',
        'name': name,
        'url': canonical_url,
        'jobTitle': getattr(profile, 'headline', '') or cat,
        'description': (profile.bio or '')[:400],
        'address': {
            '@type': 'PostalAddress',
            'addressRegion': profile.get_state_display() if profile.state else 'Nigeria',
            'addressCountry': 'NG',
        },
    }
    if getattr(user, 'image', None):
        person['image'] = abs_url(user.image.url, base_url)
    if avg_rating and review_count > 0:
        person['aggregateRating'] = {
            '@type': 'AggregateRating',
            'ratingValue': str(avg_rating),
            'reviewCount': int(review_count),
        }
    return {
        '@context': 'https://schema.org',
        '@type': 'ProfilePage',
        'mainEntity': person,
    }
