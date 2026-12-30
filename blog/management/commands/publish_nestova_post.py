"""
Management command: publish_nestova_post
========================================
Idempotently inserts (or updates) the TradeLink NG x Nestova Property
partnership announcement blog post directly into the database.

Usage:
    python manage.py publish_nestova_post
"""

import textwrap

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify

from blog.models import Category, Post, Tag

User = get_user_model()

POST_SLUG = "tradelink-ng-partners-with-nestova-property"
POST_TITLE = (
    "TradeLink NG Partners with Nestova Property to Connect Verified Artisans "
    "with Nigeria's Real Estate Sector"
)
POST_EXCERPT = (
    "TradeLink NG and Nestova Property (Nestova Groups Limited) have partnered "
    "to bring NIN-, BVN-, and CAC-verified artisans and milestone-locked escrow "
    "to modern real estate, SmartShield security, Valpaint finishing, and "
    "short-let projects across Nigeria."
)
POST_IMAGE_URL = (
    "https://res.cloudinary.com/dxmarjmnr/image/upload/v1/media/users_image/nestova_vrb9nn.jpg"
)
POST_BODY = textwrap.dedent("""\
    <figure style="margin:0 0 28px;">
      <img src="https://res.cloudinary.com/dxmarjmnr/image/upload/v1/media/users_image/nestova_vrb9nn.jpg"
           alt="TradeLink NG and Nestova Property partnership connecting verified Nigerian artisans with real estate projects"
           loading="eager"
           style="width:100%;max-height:520px;object-fit:cover;display:block;border-radius:16px;">
    </figure>
    <h2 id="a-new-chapter-for-skilled-trades-in-nigeria">A New Chapter for Skilled Trades in Nigeria</h2>
    <p>Across Nigeria, thousands of skilled electricians, plumbers, solar installers, painters, carpenters, and finishing specialists do exceptional work — yet struggle to access structured, high-trust corporate and real estate projects. At the same time, property developers and homeowners constantly battle abandoned jobs, unverified contractors, and upfront cash disputes.</p>
    <p>Today, <strong><a href="https://tradelinkng.com.ng/">TradeLink NG</a></strong> is proud to announce a strategic partnership with <strong><a href="https://nestovaproperty.com" target="_blank" rel="noopener">Nestova Property</a></strong> (<strong>Nestova Groups Limited</strong>) — connecting our network of verified Nigerian technicians and milestone-backed escrow platform with one of the country's most dynamic real estate and lifestyle ecosystems.</p>

    <blockquote>
      "When skilled tradespeople have verified credentials and guaranteed milestone payments, everyone wins — artisans earn fairly and on time, and property owners get world-class execution."
    </blockquote>

    <h2 id="why-we-partnered-with-nestova-property">Why We Partnered with Nestova Property</h2>
    <p>Headquartered at No. 78 Ogunlana Drive, Surulere, Lagos, <strong>Nestova Property</strong> has earned national recognition — including being named among <em>Crest Africa's Top 50 African Entrepreneurs Defining the Continent's Future in 2026</em>. Registered with the <strong>Nigerian Institution of Estate Surveyors and Valuers (NIESV)</strong> and operating under AML/CFT compliance standards, Nestova shares our core focus: eliminating guesswork and building trust where Nigerians need it most.</p>
    <p>Active across <strong>Lagos, Abuja, Port Harcourt, Enugu, and Owerri</strong> (plus listings in growth corridors including Ibadan, Anambra, and Delta State), Nestova operates an ecosystem built around:</p>
    <ul>
      <li><strong>Nestova Brokerage:</strong> Verified property sales, rentals, land acquisitions, commercial spaces, and luxury short-let management.</li>
      <li><strong>Nestova SmartShield:</strong> CCTV surveillance, smart door locks, access control, home automation, and solar installations.</li>
      <li><strong>Nestova Design &amp; Build (Official Valpaint Partner):</strong> Interior and exterior design, space planning, 3D visualization, property staging, and remodeling — featuring Italy's renowned <strong>Valpaint</strong> decorative finishes.</li>
      <li><strong>Nestova Signature Clean:</strong> Pre- and post-construction deep cleaning, pre-painting prep, post-painting cleanups, and fumigation.</li>
      <li><strong>Nestova Academy:</strong> Structured real estate training, certifications, entrepreneurship development, and youth mentorship.</li>
    </ul>

    <h2 id="what-this-means-for-tradelink-ng-artisans">What This Means for TradeLink NG Artisans</h2>
    <p>This partnership opens a direct bridge between verified blue-collar talent on TradeLink NG and structured real estate demand:</p>
    <h3 id="access-to-high-value-property-and-smart-home-jobs">1. Access to High-Value Property &amp; Smart-Home Jobs</h3>
    <p>Through TradeLink NG's AI-powered semantic and visual portfolio matching, verified artisans — especially electricians, solar installers, CCTV and access-control technicians, decorative painters, plumbers, tilers, and remodelers — can be matched to projects aligned with Nestova's brokerage, <strong>SmartShield</strong>, <strong>Design &amp; Build</strong>, and short-let operations.</p>
    <h3 id="guaranteed-payment-protection-via-escrow">2. Guaranteed Payment Protection via Milestone Escrow</h3>
    <p>No more chasing balances after a job is done. Every project run through TradeLink NG is funded upfront into our <strong>Flutterwave-powered escrow wallet</strong>. Once a milestone is completed and approved within the <strong>72-hour inspection window</strong>, payment (minus our transparent 5% platform fee) is released straight to the artisan's verified bank account.</p>
    <h3 id="credibility-through-3-tier-verification">3. Standing Out Through 3-Tier Verification</h3>
    <p>Real estate clients demand accountability. TradeLink NG helps serious tradespeople prove their trustworthiness with three clear tiers:</p>
    <ul>
      <li><strong>Level 1 — NIN Verification (Blue Badge):</strong> Confirmed Nigerian identity record via NIMC.</li>
      <li><strong>Level 2 — BVN Verification (Gold Badge):</strong> Dojah-powered KYC linking your profile to a verified bank identity.</li>
      <li><strong>Level 3 — CAC Verification (Green Badge):</strong> Registered business legitimacy for trade teams and contractors handling larger property scopes.</li>
    </ul>
    <p>Combined with TradeLink NG's <strong>web portal, <a href="https://tradelinkng.com.ng/marketplace/">tools marketplace</a>, and WhatsApp Business integration</strong>, technicians can receive leads, send quotes, share progress photos, and track payouts right from the field.</p>

    <h2 id="what-this-means-for-employers-and-developers">What This Means for Employers, Landlords &amp; Developers</h2>
    <p>If you are acquiring, renovating, or managing property across Nigeria, the partnership means fewer headaches between handover and occupancy. From smart-lock and solar retrofits to luxury paint finishes and recurring short-let maintenance, you can hire vetted professionals locally, pay by milestone through escrow, and count on structured dispute resolution if expectations aren't met.</p>

    <h2 id="how-to-get-involved">How to Get Involved Today</h2>
    <ol>
      <li><strong>Artisans &amp; Technicians:</strong> <a href="https://tradelinkng.com.ng/register/">Create your TradeLink NG account</a>, complete your NIN, BVN, or CAC verification, and upload clear before-and-after photos to your portfolio to qualify for upcoming property and smart-home opportunities.</li>
      <li><strong>Property Owners &amp; Developers:</strong> Post your renovation, installation, or maintenance brief on <a href="https://tradelinkng.com.ng/">TradeLink NG</a> (call/WhatsApp <a href="https://wa.me/2348030824223" target="_blank" rel="noopener">08030824223</a>) — and explore verified properties and smart-living solutions at <a href="https://nestovaproperty.com" target="_blank" rel="noopener">nestovaproperty.com</a>.</li>
      <li><strong>Reach Nestova Property Directly:</strong> Email <a href="mailto:nestovagroups@gmail.com">nestovagroups@gmail.com</a>, call or WhatsApp <a href="https://wa.me/2349014344271" target="_blank" rel="noopener">+234 901 434 4271</a>, or visit No. 78 Ogunlana Drive, Surulere, Lagos.</li>
    </ol>
    <p><strong>TradeLink NG &times; Nestova Property</strong> — <em>Verified Skills. Trusted Real Estate. Built for Nigeria.</em></p>
""")

TAGS = [
    "partnership",
    "Nestova Property",
    "real estate",
    "verified artisans",
    "escrow",
    "SmartShield",
    "Valpaint",
    "Nigeria",
]


class Command(BaseCommand):
    help = "Create or update the TradeLink NG x Nestova Property partnership blog post."

    def handle(self, *args, **options):
        author = (
            User.objects.filter(username="edehchetachukwu23").first()
            or User.objects.filter(is_superuser=True).order_by("id").first()
            or User.objects.filter(is_staff=True).order_by("id").first()
        )
        if not author:
            self.stderr.write(self.style.ERROR("No admin/staff user found to assign as author."))
            return

        category, _ = Category.objects.get_or_create(
            slug="nigerian-artisan-economy",
            defaults={
                "name": "Nigerian Artisan Economy",
                "description": (
                    "Data, analysis, and stories about the multi-billion naira "
                    "informal trades economy powering Nigeria's development."
                ),
                "icon_class": "fas fa-chart-line",
                "color": "#0EA5E9",
            },
        )

        post, created = Post.objects.update_or_create(
            slug=POST_SLUG,
            defaults={
                "author": author,
                "category": category,
                "title": POST_TITLE,
                "excerpt": POST_EXCERPT,
                "body": POST_BODY,
                "featured_image_alt": (
                    "TradeLink NG and Nestova Property partnership connecting "
                    "verified Nigerian artisans with real estate projects"
                ),
                "meta_title": "TradeLink NG × Nestova Property Partnership Announcement",
                "meta_description": (
                    "TradeLink NG partners with Nestova Property to connect "
                    "verified Nigerian artisans and milestone escrow with real "
                    "estate, SmartShield, and Valpaint projects."
                ),
                "focus_keyword": "TradeLink NG Nestova Property partnership",
                "schema_type": Post.SchemaType.NEWS,
                "status": Post.Status.PUBLISHED,
                "published_at": timezone.now(),
                "is_featured": True,
                "allow_comments": True,
                "is_sponsored": False,
            },
        )

        for tag_name in TAGS:
            tag, _ = Tag.objects.get_or_create(
                slug=slugify(tag_name),
                defaults={"name": tag_name},
            )
            post.tags.add(tag)

        verb = "Created" if created else "Updated"
        self.stdout.write(
            self.style.SUCCESS(f"{verb} post: {post.title} -> {post.get_absolute_url()}")
        )
