"""
Management command: publish_how_to_use_post
===========================================
Idempotently inserts (or updates) the complete "How to Use TradeLink NG"
step-by-step pillar guide into the blog database.

Usage:
    python manage.py publish_how_to_use_post
"""

import textwrap
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify

from blog.models import Category, Post, Tag

User = get_user_model()

POST_SLUG = "how-to-use-tradelink-ng-complete-guide"
POST_TITLE = "How to Use TradeLink NG: The Complete Guide for Artisans, Employers & Digital Workers"
POST_EXCERPT = (
    "New to TradeLink NG? This step-by-step guide shows Nigerians how to hire "
    "verified artisans, find skilled trade jobs, offer digital services, buy "
    "and sell tools, verify with NIN/BVN/CAC, and stay protected with milestone "
    "escrow payments."
)
POST_IMAGE_FILENAME = "how-to-use-tradelink-ng.jpg"
POST_IMAGE_STATIC_PATH = Path(settings.BASE_DIR) / "static" / "blog" / POST_IMAGE_FILENAME
POST_BODY = textwrap.dedent("""\
    <figure style="margin:0 0 28px;">
      <img src="https://tradelinkng.com.ng/static/blog/how-to-use-tradelink-ng.jpg"
           alt="Skilled Nigerian electrician, carpenter, and digital specialist representing TradeLink NG"
           loading="eager"
           style="width:100%;max-height:520px;object-fit:cover;display:block;border-radius:16px;">
    </figure>
    <h2 id="what-is-tradelink-ng">What Is TradeLink NG?</h2>
    <p><strong><a href="https://tradelinkng.com.ng/">TradeLink NG</a></strong> is Nigeria's verified platform connecting <strong>skilled artisans</strong>, <strong>digital workers</strong>, <strong>employers</strong>, and <strong>tool buyers and sellers</strong> inside one trusted ecosystem.</p>
    <p>Instead of taking chances on unverified online classifieds or risky upfront cash deposits, TradeLink NG combines:</p>
    <ul>
      <li><strong>3-Tier Identity Verification:</strong> NIN (Blue Badge), BVN (Gold Badge), and CAC (Green Badge) checks.</li>
      <li><strong>AI-Powered Matching:</strong> Matches job descriptions, location (State &amp; LGA), and visual portfolios automatically.</li>
      <li><strong>Flutterwave Milestone Escrow:</strong> Funds are held securely until work is inspected and approved.</li>
      <li><strong>Web + WhatsApp Convenience:</strong> Coordinate jobs, leads, and updates from your phone or desktop.</li>
    </ul>

    <h2 id="step-1-create-your-account">Step 1: Create Your Free TradeLink NG Account</h2>
    <ol>
      <li>Visit <strong><a href="https://tradelinkng.com.ng/register/">tradelinkng.com.ng/register</a></strong>.</li>
      <li>Sign up with your email or supported social login, then pick the role that matches your goal (hiring, working as a skilled artisan, offering digital skills, or selling tools).</li>
      <li>Confirm your details and sign in anytime at <strong><a href="https://tradelinkng.com.ng/signin/">tradelinkng.com.ng/signin</a></strong>.</li>
    </ol>

    <h2 id="for-employers-and-homeowners">For Homeowners, Employers &amp; Real Estate Teams</h2>
    <p>Need a trusted electrician, plumber, solar installer, carpenter, painter, welder, or facility technician anywhere across Nigeria's 36 states and the FCT? Here is how to hire safely:</p>
    <ol>
      <li><strong>Post a Clear Job Brief:</strong> Describe what needs to be done, your state and LGA, preferred timeline, and budget. Clear details help our AI matching surface the best local talent.</li>
      <li><strong>Compare Verified Profiles:</strong> Check each applicant's verification badge, reviews, and past work photos. For high-value jobs, prioritize <strong>Gold (BVN)</strong> or <strong>Green (CAC)</strong> badge holders. See our full checklist in <a href="https://tradelinkng.com.ng/blog/how-to-hire-verified-artisans-tradelink-ng/">How to Hire Verified Artisans Safely</a>.</li>
      <li><strong>Chat Before Accepting:</strong> Ask questions, confirm materials, and agree on deliverables and milestones using built-in chat or WhatsApp messaging.</li>
      <li><strong>Fund Escrow (Never Pay Cash Upfront):</strong> Once you accept a quote, deposit the agreed amount into TradeLink NG's <strong>Flutterwave-powered escrow</strong>. For large projects, split payments across milestones.</li>
      <li><strong>Inspect Within 72 Hours &amp; Approve:</strong> When the job is marked complete, you have <strong>72 hours</strong> to inspect the work. Approve it to release payment — or raise a dispute if the job wasn't done as agreed.</li>
      <li><strong>Leave an Honest Review:</strong> Ratings protect the entire community and reward reliable Nigerian tradespeople.</li>
    </ol>

    <h2 id="for-artisans-and-technicians">For Skilled Artisans &amp; Technicians</h2>
    <p>Ready to stop chasing unreliable leads and unpaid balances? Set up your profile once and let verified employers find you:</p>
    <ol>
      <li><strong>Complete Your Profile:</strong> Add your primary trade, headline, bio, service area (state and LGA), and contact details. Read <a href="https://tradelinkng.com.ng/blog/build-winning-worker-profile-tradelink-ng/">How to Build a Winning Worker Profile</a> for tips that help you stand out.</li>
      <li><strong>Upload Real Work Photos:</strong> Add sharp before-and-after photos to your portfolio. TradeLink NG uses visual and semantic matching so strong portfolios rank higher for matching jobs.</li>
      <li><strong>Get Verified to Earn Badges:</strong>
        <ul>
          <li><strong>Level 1 — NIN Verification (Blue Badge):</strong> Required identity check via NIMC.</li>
          <li><strong>Level 2 — BVN Verification (Gold Badge):</strong> Bank-linked KYC via Dojah for higher trust.</li>
          <li><strong>Level 3 — CAC Verification (Green Badge):</strong> For registered trade businesses and contractors targeting corporate or real estate work.</li>
        </ul>
        Learn more in our <a href="https://tradelinkng.com.ng/blog/nin-bvn-cac-verification-guide-nigerian-artisans/">NIN, BVN &amp; CAC Verification Guide</a>.
      </li>
      <li><strong>Add Your Bank Account:</strong> Save your verified payout bank account so completed escrow milestones pay out smoothly.</li>
      <li><strong>Apply &amp; Receive Leads on Web or WhatsApp:</strong> Browse matching jobs, submit clear quotes, deliver quality work, and get paid automatically once the client approves your milestone (minus TradeLink NG's transparent 5% platform fee).</li>
    </ol>

    <h2 id="for-digital-workers-and-remote-gigs">For Digital Skilled Workers &amp; Remote Employers</h2>
    <p>TradeLink NG isn't only for on-site trades — our <strong><a href="https://tradelinkng.com.ng/digital/">Digital Skills Hub</a></strong> connects Nigerian freelancers, designers, developers, marketers, and remote specialists with verified clients.</p>
    <ul>
      <li><strong>Workers:</strong> Set up your digital profile, upload your CV to speed up onboarding, showcase portfolio samples, and apply for remote or hybrid opportunities on <strong><a href="https://tradelinkng.com.ng/digital/gigs/">Digital Gigs</a></strong>.</li>
      <li><strong>Employers:</strong> Browse categorized digital professionals by skill and state, post scoped gigs, and protect deliverables with the same milestone escrow workflow.</li>
    </ul>

    <h2 id="for-buying-and-selling-tools">For Buying &amp; Selling Tools on the Marketplace</h2>
    <p>Need genuine electrical testers, drills, welding gear, plumbing kits, or spare equipment? Visit the <strong><a href="https://tradelinkng.com.ng/marketplace/">TradeLink NG Tools &amp; Equipment Marketplace</a></strong>.</p>
    <ul>
      <li><strong>Buyers:</strong> Filter tools by category and condition (New, Used Good, Used Fair, For Parts), check seller details, and purchase with confidence instead of risking blind bank transfers.</li>
      <li><strong>Sellers:</strong> List your inventory with clear photos, honest condition notes, and accurate pricing so Nigerian artisans and site managers can buy directly from you.</li>
    </ul>

    <h2 id="how-escrow-protects-both-sides">How Escrow &amp; Dispute Resolution Work</h2>
    <p>Escrow is the heart of TradeLink NG's trust system. Here is the quick summary (read the full breakdown in <a href="https://tradelinkng.com.ng/blog/understanding-escrow-payments-tradelink-ng/">Understanding Escrow Payments</a>):</p>
    <ol>
      <li>The employer deposits the agreed amount into TradeLink NG's Flutterwave escrow before work starts.</li>
      <li>The artisan starts immediately knowing the money is already secured.</li>
      <li>After completion, the employer has <strong>72 hours</strong> to inspect and approve — or open a dispute with photos and message history.</li>
      <li>Once approved, TradeLink NG deducts the flat <strong>5% platform fee</strong> (no hidden charges) and releases 95% straight to the artisan's verified bank account.</li>
    </ol>

    <h2 id="quick-faq-and-tips">Quick Tips &amp; Frequently Asked Questions</h2>
    <h3>Do I have to pay upfront before verifying my work?</h3>
    <p>Never pay cash directly to a stranger outside the platform. Keeping communication and milestone deposits inside TradeLink NG ensures you stay protected by our dispute resolution team.</p>
    <h3>Can I use TradeLink NG for property and real estate projects?</h3>
    <p>Yes — homeowners, landlords, facility managers, and real estate companies use TradeLink NG for renovations, solar, CCTV, plumbing, electrical, and ongoing upkeep. Read about our <a href="https://tradelinkng.com.ng/blog/tradelink-ng-partners-with-nestova-property/">partnership with Nestova Property</a> to see how verified trades power modern real estate.</p>
    <h3>Where do I get help if I am stuck?</h3>
    <p>Reach out to our team directly on phone or WhatsApp at <strong><a href="https://wa.me/2348030824223" target="_blank" rel="noopener">08030824223 (+234 803 082 4223)</a></strong>, or visit <a href="https://tradelinkng.com.ng/about/">About TradeLink NG</a> to learn more about our mission.</p>

    <p><strong>Ready to start?</strong> <a href="https://tradelinkng.com.ng/register/">Create your free TradeLink NG account today</a> — <em>Verified Skills. Trusted Trades.</em></p>
""")

TAGS = [
    "guide",
    "tutorial",
    "TradeLink NG",
    "how to",
    "escrow",
    "verification",
    "artisans",
    "digital skills",
    "marketplace",
    "Nigeria",
]


class Command(BaseCommand):
    help = "Create or update the complete 'How to Use TradeLink NG' blog guide."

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
            slug="platform-guides",
            defaults={
                "name": "Platform Guides",
                "description": (
                    "Step-by-step tutorials on how to get the most out of "
                    "TradeLink NG — for both workers and employers."
                ),
                "icon_class": "fas fa-map-signs",
                "color": "#DB2777",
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
                    "Step-by-step guide on how to use TradeLink NG to hire verified "
                    "artisans, find trade jobs, use escrow, and buy tools in Nigeria"
                ),
                "meta_title": "How to Use TradeLink NG: Complete Step-by-Step Guide",
                "meta_description": (
                    "Learn how to use TradeLink NG to hire verified artisans, get "
                    "trade or digital jobs, verify with NIN/BVN/CAC, use escrow, "
                    "and buy tools safely in Nigeria."
                ),
                "focus_keyword": "how to use TradeLink NG",
                "schema_type": Post.SchemaType.HOW_TO,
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

        # Attach featured_image (uploads to Cloudinary in prod, local media in dev)
        # so blog listing cards and WhatsApp/Open Graph previews display the image.
        if POST_IMAGE_STATIC_PATH.is_file() and not post.featured_image:
            with POST_IMAGE_STATIC_PATH.open("rb") as img_file:
                post.featured_image.save(
                    POST_IMAGE_FILENAME,
                    File(img_file),
                    save=True,
                )

        verb = "Created" if created else "Updated"
        self.stdout.write(
            self.style.SUCCESS(f"{verb} post: {post.title} -> {post.get_absolute_url()}")
        )
